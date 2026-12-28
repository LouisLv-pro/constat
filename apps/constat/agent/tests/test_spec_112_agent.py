"""Spec 112 (tableaux de bord) et décision 0037, côté agent : l'outil `composer_tableau_de_bord`, les clés
d'état `tableaux_de_bord` et `tableau_ouvert`, la queue du tour, le contexte fixe et les traces. Faux
modèle, ni réseau ni clé. Les règles de `composer` et de `lire` ont leurs propres tests.

Hypothèses de ces tests, au-delà de la spec :
- un onglet de l'outil est `{titre, vignettes, grille?}`, un filtre `{libelle, colonnes, defaut?}` avec
  `colonnes` en liste, et `defaut` une des périodes de la lecture (`12_mois`) ;
- `tableau_ouvert` est l'id du tableau, `None` quand le panneau est fermé ;
- `graphique` a la forme de celui de `lire_affichage` (`composition`, `encodage`) ;
- dans la queue, l'id et le titre d'un tableau, ou d'une vignette, sont sur la même ligne, et une trame
  proposée tient sur une ligne qui porte son nom ;
- la section « Tableau de bord » du prompt nomme l'outil.

Les montants ont au moins sept chiffres et les zones un suffixe inventé : aucun ne se trouve par hasard
dans un identifiant.
"""

import csv
import hashlib
import io
import itertools
import json
import re
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from constat import agents, config, contrats, projets, requetes, traces
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet
from constat.prompts import SYSTEM_PROMPT
from constat.tools import creer_outils

OUTIL = "composer_tableau_de_bord"
DOSSIER = "tableaux-de-bord"
OUVERTURE_QUEUE = "<contexte_tour>"

VENTES = ("jour", "zone", "produit", "montant", "objectif")
ZONES = ("Nordqx", "Sudqx", "Estqx")
PRODUITS = ("Alphaqx", "Betaqx")
LIGNES = [
    (f"2026-{mois:02d}-15", zone, produit, 1511937 + 10007 * i, 1498765 + 9001 * i)
    for i, (mois, zone, produit) in enumerate(itertools.product(range(1, 7), ZONES, PRODUITS))
]
VALEURS = [*ZONES, *(str(sum(li[3] for li in LIGNES if li[1] == zone)) for zone in ZONES)]

PAR_ZONE = "SELECT zone, sum(montant) AS montant FROM ventes GROUP BY 1 ORDER BY 1"
MENSUEL = (
    "SELECT date_trunc('month', jour) AS mois, sum(montant) AS montant FROM ventes "
    "GROUP BY 1 ORDER BY 1"
)
ANALYSES = {
    "par-zone": PAR_ZONE,
    "mensuel": MENSUEL,
    "par-produit": PAR_ZONE.replace("zone", "produit"),
    "deux-mesures": (
        "SELECT zone, sum(montant) AS montant, sum(objectif) AS objectif FROM ventes "
        "GROUP BY 1 ORDER BY 1"
    ),
}


# --- Projet et conversation ----------------------------------------------------------------------


class Projet112:
    """Un projet construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path, id_projet: str | None = None) -> None:
        self.racine = racine
        # Un nom de projet qui n'est pas aussi celui d'une trame.
        self.id = id_projet or projets.creer_projet(racine, "Essai qzx")["id"]

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, colonnes: Sequence[str], lignes: Sequence[Sequence[Any]]) -> None:
        f = io.StringIO()
        csv.writer(f).writerows([colonnes, *lignes])
        projets.ajouter_source(self.racine, self.id, "ventes.csv", f.getvalue().encode("utf-8"))

    def marquer_sensible(self, nom: str) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, "ventes")
        for colonne in contrat["colonnes"]:
            colonne["sensible"] = colonne["nom"] == nom
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat)

    def versions(self) -> set[str]:
        """Les versions écrites, `<tableau>/v<N>.json`."""
        return {nom for nom in self.tableaux() if re.search(r"/v\d+\.json$", nom)}

    def tableaux(self) -> dict[str, str]:
        """L'empreinte de chaque fichier de `tableaux-de-bord/`, fichiers de travail compris."""
        dossier = self.dossier / DOSSIER
        return {
            str(f.relative_to(dossier)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in dossier.rglob("*")
            if f.is_file()
        }

    def file(self, action: str, **arguments: Any) -> Any:
        """Le résultat d'une action du graphe `projet`, tel que l'interface le reçoit (en JSON)."""
        sortie = build_graphe_projet(self.racine).invoke(
            {"action": action, "projet": self.id, **arguments}  # type: ignore[arg-type]
        )
        assert sortie["ok"] is True, sortie
        return json.loads(json.dumps(sortie["resultat"]))

    def lire(self, tableau: str, **arguments: Any) -> dict[str, Any]:
        lu = self.file("lire_tableau_de_bord", tableau=tableau, **arguments)
        return lu["tableau_de_bord"]

    def vignettes(self, tableau: str) -> dict[str, list[dict[str, Any]]]:
        """Les vignettes de chaque onglet, par titre d'onglet."""
        return {
            o["titre"]: self.lire(tableau, onglet=o["id"])["vignettes"]
            for o in self.lire(tableau)["onglets"]
        }

    def structure(self, tableau: str) -> Any:
        """Ce qui doit être pareil entre deux tableaux composés de la même façon."""
        onglets = {
            titre: [(v["titre"], v["sql"], v["graphique"]["composition"]) for v in vignettes]
            for titre, vignettes in self.vignettes(tableau).items()
        }
        return onglets, [(f["libelle"], f["genre"]) for f in self.lire(tableau)["filtres"]]


@pytest.fixture(scope="module")
def base_figee(tmp_path_factory: pytest.TempPathFactory) -> Projet112:
    p = Projet112(tmp_path_factory.mktemp("base112") / "donnees")
    p.deposer(VENTES, LIGNES)
    for id_analyse, sql in ANALYSES.items():
        resultat = requetes.interroger(p.racine, p.id, sql, id_analyse, f"Calcul {id_analyse}")
        assert resultat.ok, resultat.texte
    return p


@pytest.fixture
def p(base_figee: Projet112, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Projet112:
    racine = tmp_path / "donnees"
    shutil.copytree(base_figee.racine, racine)
    monkeypatch.setattr(config, "DATA_DIR", racine)
    return Projet112(racine, id_projet=base_figee.id)


Appel = tuple[str, dict[str, Any]]


def vignette(analyse: str, titre: str, **champs: Any) -> dict[str, Any]:
    return {"analyse": analyse, "titre": titre, **champs}


def onglet(titre: str, *vignettes: dict[str, Any], **champs: Any) -> dict[str, Any]:
    return {"titre": titre, "vignettes": list(vignettes), **champs}


def composer(titre: str, onglets: Any, **facultatifs: Any) -> Appel:
    return OUTIL, {"titre": titre, "onglets": onglets, **facultatifs}


def interroger(id_analyse: str, sql: str) -> Appel:
    return "interroger", {"sql": sql, "id": id_analyse, "description": "Montant"}


ZONES_ET_MOIS = [
    onglet("Zones", vignette("par-zone", "Montant par zone")),
    onglet("Mois", vignette("mensuel", "Montant par mois")),
]
FILTRES = [
    {"libelle": "Secteur", "colonnes": ["ventes.zone"]},
    {"libelle": "Période", "colonnes": ["ventes.jour"], "defaut": "12_mois"},
]


def message(**appels: Appel) -> AIMessage:
    """Une réponse du modèle qui fait ces appels, dans l'ordre : `message(v1=composer(...))`."""
    return AIMessage(
        content="",
        tool_calls=[
            {"name": nom, "args": args, "id": id_appel, "type": "tool_call"}
            for id_appel, (nom, args) in appels.items()
        ],
    )


def fil(nom: str = "fil-112") -> Any:
    return {"configurable": {"thread_id": nom}}


def entree(
    p: Projet112,
    texte: str = "Fais ce qu'on a dit.",
    analyses: Sequence[str] = tuple(ANALYSES),
    **etat: Any,
) -> Any:
    """Une demande dans une conversation qui a déjà calculé `analyses`."""
    return {
        "messages": [HumanMessage(content=texte)],
        "projet": p.id,
        "analyses_du_fil": list(analyses),
        **etat,
    }


Converser = Callable[..., dict[str, Any]]


@pytest.fixture
def reprise() -> InMemorySaver:
    """Le point de reprise que partagent les conversations d'un test."""
    return InMemorySaver()


@pytest.fixture
def converser(p: Projet112, faux_modele: Any, reprise: InMemorySaver) -> Converser:
    """`converser(message(...), message(...))` : le faux modèle fait ces appels puis conclut ; rend
    l'état final."""

    def mener(
        *messages: AIMessage, nom: str = "fil-112", analyses: Sequence[str] = tuple(ANALYSES)
    ) -> dict[str, Any]:
        modele = faux_modele(*messages, AIMessage(content="Voici."))
        agent = build_agent(modele, reprise, racine=p.racine)
        return agent.invoke(entree(p, analyses=analyses), fil(nom))

    return mener


Publier = Callable[..., str]


@pytest.fixture
def publier(converser: Converser) -> Publier:
    """`publier("Suivi", onglets, filtres=...)` : l'id du tableau, créé dans une autre conversation."""
    rang = itertools.count(1)

    def creer(titre: str, onglets: Any, **facultatifs: Any) -> str:
        appel = f"p{next(rang)}"
        etat = converser(
            message(**{appel: composer(titre, onglets, **facultatifs)}), nom="ailleurs"
        )
        return reference(etat, appel)["tableau"]

    return creer


def retour(etat: dict[str, Any], id_appel: str = "v1") -> ToolMessage:
    (trouve,) = [
        m for m in etat["messages"] if isinstance(m, ToolMessage) and m.tool_call_id == id_appel
    ]
    return trouve


def reference(etat: dict[str, Any], id_appel: str = "v1") -> dict[str, Any]:
    """Ce que l'état garde d'un appel réussi."""
    outil = retour(etat, id_appel)
    assert outil.status == "success", outil.content
    return etat["tableaux_de_bord"][id_appel]


def refuse(etat: dict[str, Any], id_appel: str = "v1") -> bool:
    """L'outil a refusé, et ce n'est pas LangGraph pour un outil qui n'existe pas."""
    outil = retour(etat, id_appel)
    assert "not a valid tool" not in str(outil.content)
    return outil.status == "error" and id_appel not in (etat.get("tableaux_de_bord") or {})


def fuites(donnees: Any, valeurs: Sequence[str] = VALEURS) -> list[str]:
    """Celles de `valeurs` que `donnees` contient, un nombre écrit par milliers compris."""
    texte = json.dumps(donnees, ensure_ascii=False, default=str)
    texte = re.sub(r"(?<=\d)\s(?=\d{3})", "", texte)
    return [v for v in valeurs if v in texte]


# --- L'outil : réussite ----------------------------------------------------------------------------


def test_un_tableau_compose_dans_la_conversation_laisse_une_reference_et_se_lit(
    p: Projet112, converser: Converser
) -> None:
    # Bug attrapé : l'analyse que le tour vient de calculer n'arrive pas à l'outil ; une carte de
    # validation qui arrête le tour ; une référence incomplète, que « Ouvrir » ne sait pas suivre.
    etat = converser(
        message(c1=interroger("zones", PAR_ZONE)),
        message(v1=composer("Suivi des montants", [onglet("Zones", vignette("zones", "Montant"))])),
        analyses=(),
    )

    posee = reference(etat)
    assert etat["messages"][-1].content == "Voici."
    assert etat["tableaux_de_bord"] == {
        "v1": {"tableau": posee["tableau"], "version": 1, "titre": "Suivi des montants"}
    }
    assert p.versions() == {f"{posee['tableau']}/v1.json"}
    lu = p.lire(posee["tableau"])
    assert (lu["titre"], lu["version"]) == ("Suivi des montants", 1)
    assert [(v["id"], v["titre"], v["sql"]) for v in lu["vignettes"]] == [
        ("v1", "Montant", PAR_ZONE)
    ]


def test_la_reponse_de_l_outil_donne_l_id_du_tableau_et_de_chaque_vignette_sans_aucune_valeur(
    converser: Converser,
) -> None:
    # Bug attrapé : sans les ids, le modèle ne peut rien garder au tour suivant et refait tout ; ou
    # des données dans la réponse ou l'état, qui partent dans les traces.
    etat = converser(message(v1=composer("Suivi", ZONES_ET_MOIS, filtres=FILTRES)))

    posee, outil = reference(etat), retour(etat)
    mots = set(re.findall(r"[\w-]+", str(outil.content)))
    assert mots >= {posee["tableau"], "v1", "v2"}
    assert fuites(outil.model_dump()) == []
    assert fuites(etat["tableaux_de_bord"]) == []


def test_les_champs_facultatifs_de_l_outil_arrivent_au_tableau(
    p: Projet112, converser: Converser
) -> None:
    # Bug attrapé : `grille`, `forme`, `mesures` ou `defaut` acceptés par le schéma puis perdus.
    (grille,) = [
        g["id"] for g in p.file("lire_trames")["grilles"] if g["nom"] == "Classement et détail"
    ]
    formes = onglet(
        "Zones",
        vignette("par-zone", "Part du montant", forme="camembert"),
        vignette("deux-mesures", "Objectif par zone", forme="barres", mesures=["objectif"]),
        grille=grille,
    )
    etat = converser(message(v1=composer("Suivi", [formes], filtres=FILTRES)))

    lu = p.lire(reference(etat)["tableau"])
    assert lu["onglets"][0]["grille"] == grille
    part, objectif = (v["graphique"] for v in lu["vignettes"])
    assert part["composition"] == "anneau"
    assert objectif["composition"] == "barres"
    assert objectif["encodage"]["valeurs"] == ["objectif"]
    secteur, periode = lu["filtres"]
    assert (secteur["libelle"], secteur["genre"]) == ("Secteur", "valeurs")
    assert (periode["libelle"], periode["genre"], periode["periode"]) == (
        "Période",
        "periode",
        "12_mois",
    )


def en_chaine(valeur: Any) -> str:
    return json.dumps(valeur, ensure_ascii=False)


def onglets_en_chaines(onglets: list[dict[str, Any]]) -> str:
    """Chaque liste rendue en chaîne JSON, à chaque niveau."""
    return en_chaine([{**o, "vignettes": en_chaine(o["vignettes"])} for o in onglets])


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param({"onglets": en_chaine(ZONES_ET_MOIS), "filtres": FILTRES}, id="onglets"),
        pytest.param({"onglets": ZONES_ET_MOIS, "filtres": en_chaine(FILTRES)}, id="filtres"),
        pytest.param(
            {
                "onglets": onglets_en_chaines(ZONES_ET_MOIS),
                "filtres": en_chaine(
                    [{**f, "colonnes": en_chaine(f["colonnes"])} for f in FILTRES]
                ),
            },
            id="a-chaque-niveau",
        ),
    ],
)
def test_des_listes_rendues_en_chaine_json_donnent_le_meme_tableau(
    p: Projet112, converser: Converser, arguments: dict[str, Any]
) -> None:
    # Bug attrapé (vu chez Haiku, spec 80) : la chaîne refusée par le schéma, et l'agent qui rejoue le
    # même appel jusqu'au plafond ; ou les filtres perdus sans un mot.
    etat = converser(
        message(v1=composer("Suivi", ZONES_ET_MOIS, filtres=FILTRES)),
        message(v2=(OUTIL, {"titre": "Suivi", **arguments})),
    )

    attendu, lu = (p.structure(reference(etat, i)["tableau"]) for i in ("v1", "v2"))
    assert lu == attendu
    assert [titre for titre, _ in lu[1]] == ["Secteur", "Période"]


def test_deux_tableaux_du_meme_titre_dans_un_message_sont_distincts_et_restent_dans_l_etat(
    p: Projet112, converser: Converser
) -> None:
    # Bug attrapé : les outils d'un même message tournent ensemble et prennent le même id : le second
    # écrase le premier. Ou une clé d'état sans réducteur, qui oublie les tableaux des tours passés.
    converser(
        message(
            v1=composer("Suivi", [ZONES_ET_MOIS[0]]),
            v2=composer("Suivi", [ZONES_ET_MOIS[1]]),
        )
    )
    etat = converser(message(v3=composer("Suivi", [ZONES_ET_MOIS[0]])))

    posees = [reference(etat, i) for i in ("v1", "v2", "v3")]
    assert len({r["tableau"] for r in posees}) == 3
    assert [r["version"] for r in posees] == [1, 1, 1]
    assert [list(p.vignettes(r["tableau"])) for r in posees] == [["Zones"], ["Mois"], ["Zones"]]


def test_modifier_un_tableau_d_une_autre_conversation_garde_ses_requetes_et_fait_une_version(
    p: Projet112, publier: Publier, converser: Converser
) -> None:
    # Bug attrapé : `{vignette: "v1"}` refusé par le schéma faute d'`analyse`, un tableau d'un autre fil
    # introuvable, ou un second tableau créé à côté de celui qu'on modifie.
    tableau = publier("Suivi", ZONES_ET_MOIS)
    avant = {v["id"]: v["sql"] for vs in p.vignettes(tableau).values() for v in vs}
    regroupe = onglet("Tout", {"vignette": "v2", "forme": "barres"}, {"vignette": "v1"})

    etat = converser(
        message(v1=composer("Suivi", [regroupe], tableau=tableau)), nom="nouveau", analyses=()
    )

    assert reference(etat) == {"tableau": tableau, "version": 2, "titre": "Suivi"}
    lues = p.vignettes(tableau)["Tout"]
    assert [v["id"] for v in lues] == ["v2", "v1"]
    assert {v["id"]: v["sql"] for v in lues} == avant == {"v1": PAR_ZONE, "v2": MENSUEL}
    assert lues[0]["graphique"]["composition"] == "barres"
    assert p.versions() == {f"{tableau}/v1.json", f"{tableau}/v2.json"}


def test_rejouer_le_meme_appel_retrouve_le_meme_tableau_sans_nouvelle_version(
    p: Projet112, faux_modele: Any
) -> None:
    # Bug attrapé : un tour repris au point de reprise crée un second tableau, car l'id de l'appel
    # n'est pas donné à l'écriture.
    modele = faux_modele(
        message(v1=composer("Suivi", ZONES_ET_MOIS)),
        AIMessage(content="Voici."),
        AIMessage(content="Voici."),
    )
    agent = build_agent(modele, InMemorySaver(), racine=p.racine)
    posee = reference(agent.invoke(entree(p), fil()))
    avant = p.tableaux()
    point = next(e for e in agent.get_state_history(fil()) if e.next == ("tools",))

    rejouee = reference(agent.invoke(None, point.config))

    assert rejouee == posee
    assert p.tableaux() == avant


# --- L'outil : refus -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("analyse", "du_fil", "redeposee"),
    [
        # Dans le fil mais absente du disque : l'erreur du système ne doit pas sortir.
        pytest.param("jamais-calculee", ("jamais-calculee",), False, id="inconnue"),
        pytest.param("par-zone", ("mensuel",), False, id="d-une-autre-conversation"),
        pytest.param("par-zone", tuple(ANALYSES), True, id="source-redeposee-depuis"),
    ],
)
def test_une_analyse_que_la_conversation_n_a_pas_sous_les_yeux_est_refusee_sans_rien_ecrire(
    p: Projet112, converser: Converser, analyse: str, du_fil: tuple[str, ...], redeposee: bool
) -> None:
    # Bug attrapé : le fichier trouvé sur le disque suffit, et l'agent met dans un tableau une requête
    # dont il n'a jamais vu le résultat ; ou une exception qui arrête le tour.
    if redeposee:
        p.deposer(VENTES, [(*li[:3], li[3] + 7000003, li[4]) for li in LIGNES])

    etat = converser(
        message(v1=composer("Suivi", [onglet("Zones", vignette(analyse, "Montant"))])),
        analyses=du_fil,
    )

    assert refuse(etat)
    assert str(p.racine) not in str(retour(etat).content)
    assert etat["messages"][-1].content == "Voici."
    assert p.tableaux() == {}


@pytest.mark.parametrize(
    ("ordre", "requete"),
    [
        pytest.param(("c1", "v1"), f"{PAR_ZONE} DESC", id="apres"),
        pytest.param(("v1", "c1"), f"{PAR_ZONE} DESC", id="avant"),
        # Comparer les requêtes ne suffit pas : celle-ci est la même, son résultat n'est pas encore lu.
        pytest.param(("c1", "v1"), PAR_ZONE, id="a-l-identique"),
    ],
)
def test_une_analyse_recalculee_dans_le_meme_message_est_refusee(
    p: Projet112, converser: Converser, ordre: tuple[str, str], requete: str
) -> None:
    # Bug attrapé : les deux outils tournent ensemble ; le tableau copie l'ancienne requête, ou celle
    # dont l'agent n'a pas encore vu le résultat. Recalculer une autre analyse ne gêne pas.
    appels = {
        "c1": interroger("par-zone", requete),
        "v1": composer("Refusé", ZONES_ET_MOIS),
    }

    etat = converser(
        message(c0=interroger("autre", MENSUEL), v0=composer("Accepté", [ZONES_ET_MOIS[1]])),
        message(**{i: appels[i] for i in ordre}),
    )

    assert retour(etat, "c1").status == "success"
    assert refuse(etat, "v1")
    assert list(etat["tableaux_de_bord"]) == ["v0"]
    assert p.versions() == {f"{reference(etat, 'v0')['tableau']}/v1.json"}


def test_une_analyse_refaite_autrement_par_une_autre_conversation_est_refusee(
    p: Projet112, converser: Converser
) -> None:
    # Bug attrapé : les ids d'analyses sont partagés par le projet ; seule la première vignette est
    # comparée à ce que la conversation a lancé, et la seconde prend la requête d'une autre.
    converser(message(c1=interroger("tri", PAR_ZONE)), nom="a")
    converser(message(c2=interroger("tri", MENSUEL)), nom="b")
    demande = composer(
        "Suivi",
        [ZONES_ET_MOIS[0], onglet("Tri", vignette("tri", "Montant trié"))],
    )

    refusee = converser(message(v1=demande), nom="a")
    assert refuse(refusee)
    assert p.tableaux() == {}

    # La conversation qui a lancé la requête du disque, elle, peut s'en servir.
    acceptee = converser(message(v2=demande), nom="b")
    assert p.vignettes(reference(acceptee, "v2")["tableau"])["Tri"][0]["sql"] == MENSUEL


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param({}, id="sans-onglets"),
        pytest.param({"onglets": "pas du json"}, id="chaine-illisible"),
        pytest.param({"onglets": []}, id="aucun-onglet"),
        pytest.param({"onglets": [{"titre": "Zones"}]}, id="onglet-sans-vignettes"),
        pytest.param({"onglets": [onglet("Zones", {"titre": "Montant"})]}, id="vignette-sans-id"),
    ],
)
def test_un_appel_mal_forme_est_refuse_sans_arreter_le_tour_ni_rien_ecrire(
    p: Projet112, converser: Converser, arguments: dict[str, Any]
) -> None:
    # Bug attrapé : un `KeyError` ou une erreur de décodage levés par l'outil : tout le tour échoue, au
    # lieu d'un refus que le modèle peut corriger. Ou un tableau vide, écrit quand même.
    etat = converser(message(v1=(OUTIL, {"titre": "Suivi", **arguments})))

    assert refuse(etat)
    assert etat["messages"][-1].content == "Voici."
    assert p.tableaux() == {}


# --- Agents de l'utilisateur -------------------------------------------------------------------------


class ModeleEspion(GenericFakeChatModel):
    """Le faux modèle, qui garde en plus le nom des outils donnés à chaque appel."""

    offerts: list[set[str]] = Field(default_factory=list)

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ModeleEspion":
        self.offerts.append({convert_to_openai_tool(o)["function"]["name"] for o in tools})
        return self


@pytest.mark.parametrize(
    ("outils", "offert"),
    [
        pytest.param(["interroger"], False, id="qui-interroge-seulement"),
        pytest.param(["composer_support"], True, id="qui-compose-des-supports"),
    ],
)
def test_un_agent_de_l_utilisateur_compose_un_tableau_si_et_seulement_s_il_compose_un_support(
    p: Projet112, outils: list[str], offert: bool
) -> None:
    # Bug attrapé : l'outil retiré à un agent enregistré avant la spec (sa liste ne le nomme pas),
    # offert au modèle puis refusé à l'exécution, ou donné à un agent qui ne fait que lire.
    skill = p.dossier / "skills" / "methode.md"
    skill.parent.mkdir(exist_ok=True)
    skill.write_text("---\nname: methode\ndescription: Méthode.\n---\nConsigne.\n", "utf-8")
    agents.definir(p.racine, "projet", p.id, "sobre", "Agent de test.", "methode", outils)
    modele = ModeleEspion(
        messages=iter([message(v1=composer("Suivi", ZONES_ET_MOIS)), AIMessage(content="Voici.")])
    )

    etat = build_agent(modele, InMemorySaver(), racine=p.racine).invoke(
        entree(p, agent_utilisateur="sobre"), fil()
    )

    # L'outil existe et n'est pas une case de plus dans l'écran des agents.
    assert OUTIL in {o.name for o in creer_outils(p.racine)}
    assert OUTIL not in agents.OUTILS
    assert (OUTIL in modele.offerts[0]) is offert
    assert retour(etat).status == ("success" if offert else "error")
    assert len(p.versions()) == (1 if offert else 0)


# --- La queue du tour : les tableaux du projet ---------------------------------------------------------


class Recu(NamedTuple):
    """Ce que le modèle a reçu au dernier appel : la queue du tour, et tout le reste."""

    queue: str
    reste: str


Demander = Callable[..., Recu]


@pytest.fixture
def demander(p: Projet112, faux_modele: Any, reprise: InMemorySaver) -> Demander:
    """`demander("Ajoute un onglet", tableau_ouvert="suivi")` : un tour sans outil."""

    def poser(
        texte: str, projet: Projet112 | None = None, nom: str = "fil-112", **etat: Any
    ) -> Recu:
        modele = faux_modele(AIMessage(content="Entendu."))
        demande = entree(projet or p, texte, analyses=(), **etat)
        build_agent(modele, reprise, racine=p.racine).invoke(demande, fil(nom))
        recus = modele.recus[-1]
        queues = [
            str(m.content)
            for m in recus
            if not isinstance(m, SystemMessage) and str(m.content).startswith(OUVERTURE_QUEUE)
        ]
        assert len(queues) == 1, queues
        reste = "\n".join(str(m.content) for m in recus if str(m.content) != queues[0])
        return Recu(queues[0], reste)

    return poser


def ensemble(texte: str, *morceaux: str) -> bool:
    """Une ligne de `texte` porte tous ces morceaux, chacun en mot entier."""
    motifs = [re.compile(rf"(?<![\w-]){re.escape(m)}(?![\w-])") for m in morceaux]
    return any(all(m.search(ligne) for m in motifs) for ligne in texte.splitlines())


def test_la_queue_donne_les_tableaux_du_projet_et_la_structure_de_celui_qui_est_ouvert(
    publier: Publier, demander: Demander
) -> None:
    # Bug attrapé : « mets-le en courbe » sans que le modèle sache quel tableau est ouvert ni quels ids
    # garder ; la requête ou les données recopiées dans la queue ; ou un bloc écrit dans la tête, qui
    # fait perdre le cache à chaque modification.
    ouvert = publier("Suivi qzx", ZONES_ET_MOIS, filtres=FILTRES)
    produits = vignette("par-produit", "Montant par produit")
    autre = publier("Réseau qzx", [onglet("Gammes", produits)])

    recu = demander("Mets le montant par mois en courbe.", tableau_ouvert=ouvert)

    assert ensemble(recu.queue, ouvert, "Suivi qzx")
    assert ensemble(recu.queue, autre, "Réseau qzx")
    assert ensemble(recu.queue, "v1", "Montant par zone")
    assert ensemble(recu.queue, "v2", "Montant par mois")
    assert [t for t in ("Zones", "Mois", "Secteur", "Période") if t not in recu.queue] == []
    assert [t for t in ("Gammes", "Montant par produit") if t in recu.queue] == []
    assert "SELECT" not in recu.queue
    assert "sum(" not in recu.queue
    assert fuites(recu.queue) == []
    assert "qzx" not in recu.reste.replace("Essai qzx", "").replace("essai-qzx", "")


def test_fermer_le_tableau_retire_sa_structure_au_message_suivant(
    publier: Publier, demander: Demander
) -> None:
    # Bug attrapé : `tableau_ouvert` gardé d'un tour à l'autre quand l'interface envoie `None` ; l'agent
    # modifie un tableau que l'utilisateur ne regarde plus.
    tableau = publier("Suivi qzx", ZONES_ET_MOIS)

    ouvert = demander("Mets-le en courbe.", tableau_ouvert=tableau)
    ferme = demander("Et le total ?", tableau_ouvert=None)

    assert "Montant par zone" in ouvert.queue
    assert "Montant par zone" not in ferme.queue


@pytest.mark.parametrize("cas", ["supprime", "remonte", "absolu"])
def test_un_tableau_ouvert_introuvable_n_arrete_pas_le_tour(
    p: Projet112, publier: Publier, demander: Demander, cas: str
) -> None:
    # Bug attrapé : un tableau supprimé dans un autre onglet du navigateur fait échouer chaque message ;
    # ou l'id collé à un chemin sans contrôle (les deux derniers mènent au vrai tableau).
    tableau = publier("Suivi qzx", ZONES_ET_MOIS)
    temoin = publier("Réseau qzx", [ZONES_ET_MOIS[1]])
    ouvert = {
        "supprime": tableau,
        "remonte": f"../{DOSSIER}/{tableau}",
        "absolu": str(p.dossier / DOSSIER / tableau),
    }[cas]
    if cas == "supprime":
        p.file("supprimer_tableau_de_bord", tableau=tableau)

    recu = demander("Ajoute un onglet au tableau de bord.", tableau_ouvert=ouvert)

    assert ensemble(recu.queue, temoin, "Réseau qzx")
    assert "Montant par zone" not in recu.queue


def test_une_valeur_devenue_sensible_est_masquee_dans_la_queue_partout_ou_elle_etait_ecrite(
    p: Projet112, publier: Publier, demander: Demander
) -> None:
    # Bug attrapé : le contrat appliqué au tableau ouvert mais pas à la liste, ou aux titres des
    # vignettes mais pas à ceux des onglets ni aux libellés des filtres (spec 111).
    onglets = [onglet("Zone Estqx", vignette("par-zone", "Montant de Sudqx"))]
    filtres = [{"libelle": "Hors Nordqx", "colonnes": ["ventes.produit"]}]
    ouvert = publier("Suivi Nordqx", onglets, filtres=filtres)
    publier("Réseau Sudqx", [ZONES_ET_MOIS[1]])
    demande = "Change le tableau de bord."
    assert fuites(demander(demande, tableau_ouvert=ouvert).queue, ZONES) == list(ZONES)

    p.marquer_sensible("zone")

    queue = demander(demande, tableau_ouvert=ouvert).queue
    assert fuites(queue, ZONES) == []
    assert ensemble(queue, "v1")  # la structure est toujours là, masquée


# --- La queue du tour : les trames ---------------------------------------------------------------------

SUIVIS = {"Suivi mensuel", "Suivi hebdomadaire", "Année contre année", "Saisonnalité"}


def plat(texte: str) -> str:
    """Un texte comparable : ni retours à la ligne, ni apostrophe courbe."""
    return " ".join(texte.replace(chr(0x2019), "'").split())


def trames_de(p: Projet112) -> list[dict[str, Any]]:
    return p.file("lire_trames")["trames"]


def lignes_de_trames(p: Projet112, queue: str) -> list[str]:
    """Les lignes de la queue qui portent le nom d'une trame, écrit comme au catalogue."""
    noms = [plat(t["nom"]) for t in trames_de(p)]
    return [li for li in queue.splitlines() if any(ensemble(plat(li), nom) for nom in noms)]


def test_chaque_trame_permise_nommee_arrive_en_entier_au_modele(
    p: Projet112, demander: Demander
) -> None:
    # Bug attrapé : seul le nom de la trame est donné, ou la plus longue est coupée par le budget de la
    # queue : l'agent invente les onglets et les filtres qu'il ne voit pas.
    permises = [t for t in trames_de(p) if t["possible"]]
    assert permises
    manques = {}
    for trame in permises:
        demande = f"Crée un tableau de bord avec la trame {trame['nom']}."
        queue = plat(demander(demande, nom=trame["id"]).queue)
        montres = [v["montre"] for o in trame["onglets"] for v in o["vignettes"]]
        attendus = [*(o["titre"] for o in trame["onglets"]), *montres, *trame["filtres"]]
        if absents := [t for t in attendus if plat(t) not in queue]:
            manques[trame["nom"]] = absents

    assert manques == {}


def test_nommer_une_trame_suffit_et_les_autres_ne_sont_pas_proposees(demander: Demander) -> None:
    # Bug attrapé : la trame nommée ignorée parce que la phrase ne dit pas « tableau de bord », ou la
    # liste des trames ajoutée à côté : l'agent hésite entre elles.
    queue = demander("Utilise la trame Palmarès sur ces données.").queue

    assert "Palmarès" in queue
    assert [nom for nom in SUIVIS if nom in queue] == []


@pytest.mark.parametrize(
    "demande",
    [
        "Fais-moi un tableau de bord des montants.",
        "Prépare un DASHBOARD par zone",
        "Je veux un suivi à filtrer par zone.",
    ],
)
def test_sans_trame_nommee_la_queue_propose_douze_trames_au_plus_une_par_ligne(
    p: Projet112, demander: Demander, demande: str
) -> None:
    # Bug attrapé : les trente-six trames envoyées à chaque demande, le mot « dashboard » oublié du
    # lexique, ou une seule trame proposée, qui décide à la place de l'agent.
    assert sum(t["possible"] for t in trames_de(p)) > 12  # sinon le plafond ne se voit pas

    assert len(lignes_de_trames(p, demander(demande).queue)) == 12


def test_une_trame_que_les_donnees_ne_permettent_pas_n_est_pas_proposee(
    p: Projet112, demander: Demander
) -> None:
    # Bug attrapé : les douze premières du catalogue proposées sans regarder les données ; l'agent
    # commence un suivi mensuel sur un fichier sans date.
    sans_date = Projet112(p.racine)
    sans_date.deposer(VENTES[1:4], [li[1:4] for li in LIGNES])
    permises = {plat(t["nom"]) for t in trames_de(sans_date) if t["possible"]}

    queue = demander("Fais-moi un tableau de bord des montants.", projet=sans_date).queue

    proposees = lignes_de_trames(sans_date, queue)
    assert 1 <= len(proposees) <= 12
    assert [li for li in proposees if not any(ensemble(plat(li), nom) for nom in permises)] == []
    assert [nom for nom in SUIVIS if nom in queue] == []


@pytest.mark.parametrize(
    "demande",
    [
        "Affiche un tableau du montant par zone.",
        "Fais un tableau croisé des zones et des produits.",
        "Comment évolue le montant au fil des mois ?",
        "Prépare une présentation des montants pour le comité.",
        "Montre-moi le montant par mois en courbe.",
    ],
)
def test_une_demande_qui_ne_parle_pas_d_un_tableau_de_bord_ne_recoit_aucune_trame(
    p: Projet112, demander: Demander, demande: str
) -> None:
    # Bug attrapé : le mot « tableau » suffit et pousse l'agent vers un tableau de bord pour un simple
    # affichage ; ou la première demande du fil relue à chaque tour, au lieu de la dernière.
    premiere = demander("Fais-moi un tableau de bord des montants.")
    suivante = demander(demande)

    assert lignes_de_trames(p, premiere.queue) != []
    assert lignes_de_trames(p, suivante.queue) == []


# --- Contexte fixe ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(("mesure_compilee", "plafond"), [(False, 10_800), (True, 11_600)])
def test_le_nouvel_outil_et_sa_consigne_tiennent_sous_le_plafond_sans_le_catalogue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mesure_compilee: bool, plafond: int
) -> None:
    # Bug attrapé : une docstring rallongée, ou les trames et les grilles énumérées dans le schéma : elles
    # seraient payées à chaque appel, même pour une question à un chiffre.
    monkeypatch.setattr(config, "MESURE_COMPILEE", mesure_compilee)
    schemas = {o.name: convert_to_openai_tool(o) for o in creer_outils(tmp_path)}

    assert OUTIL in schemas
    parametres = schemas[OUTIL]["function"]["parameters"]
    assert set(parametres["properties"]) == {"titre", "onglets", "filtres", "tableau"}
    assert set(parametres["required"]) == {"titre", "onglets"}
    taille = sum(len(json.dumps(s, ensure_ascii=False)) for s in schemas.values())
    assert len(SYSTEM_PROMPT) + taille <= plafond
    fixe = SYSTEM_PROMPT + json.dumps(schemas, ensure_ascii=False)
    assert [nom for nom in (*SUIVIS, "Tour de contrôle", "suivi_mensuel") if nom in fixe] == []


def test_le_prompt_a_une_section_tableau_de_bord_de_quatre_lignes_au_plus() -> None:
    # Bug attrapé : l'outil ajouté sans dire quand s'en servir, ou une section qui s'allonge.
    assert "\nTableau de bord\n" in SYSTEM_PROMPT
    section = SYSTEM_PROMPT.split("\nTableau de bord\n")[1].split("\n\n")[0]

    assert 1 <= len(section.strip().splitlines()) <= 4
    assert OUTIL in section


# --- Traces LangSmith --------------------------------------------------------------------------------------


def test_les_traces_ne_portent_ni_le_tableau_lu_ni_les_valeurs_choisies(
    p: Projet112, publier: Publier
) -> None:
    # Bug attrapé : `lignes` masquées mais pas les séries du graphique, ni les options d'un filtre, qui
    # listent toutes les valeurs d'une colonne ; ou le choix de l'utilisateur, dans l'entrée du graphe.
    tableau = publier("Suivi", ZONES_ET_MOIS, filtres=FILTRES)
    (secteur,) = [f["id"] for f in p.lire(tableau)["filtres"] if f["libelle"] == "Secteur"]
    demande = {"action": "lire_tableau_de_bord", "projet": p.id, "tableau": tableau}

    sortie = build_graphe_projet(p.racine).invoke(demande)  # type: ignore[arg-type]
    assert fuites(sortie) == VALEURS  # l'interface, elle, les reçoit
    assert fuites(traces.masquer(sortie)) == []

    choix = {**demande, "filtres": {secteur: {"valeurs": ["Nordqx"]}}}
    sortie = build_graphe_projet(p.racine).invoke(choix)  # type: ignore[arg-type]
    assert sortie["ok"] is True, sortie
    for trace in (choix, sortie):
        assert "Nordqx" in fuites(trace)
        assert fuites(traces.masquer(trace)) == []
