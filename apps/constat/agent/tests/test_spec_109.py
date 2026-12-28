"""Spec 109 (un graphique ou un tableau dans la conversation) et décision 0036 : l'outil `afficher`, la
clé d'état `affichages`, la copie figée de `<projet>/affichages/`, l'action `lire_affichage` et le geste
`forme_affichage` du graphe `projet`, par la file et par les routes. Ni réseau ni clé.

Hypothèses de ces tests, au-delà de la spec :
- `lignes` et `colonnes` d'un affichage lu ont la forme de `lire_analyse` : cellules du CSV en textes,
  noms des colonnes de la requête ;
- une forme inconnue demandée par l'agent est traitée comme une forme impossible (la meilleure est
  dessinée) ; demandée par l'utilisateur, elle est refusée ;
- l'id d'un affichage est opaque : lu dans l'état, jamais fabriqué.

Les montants ont sept chiffres : aucun ne se trouve par hasard dans un identifiant.
"""

import csv
import hashlib
import io
import json
import re
import shutil
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field
from starlette.testclient import TestClient

from constat import agents, config, contrats, projets, requetes, routes, traces
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet

ORIGINE = {"Origin": "http://localhost:1420"}
LECTURE = "/constat/projet/lecture"
GESTE = "/constat/projet/geste"
MASQUE = requetes.MASQUE

VENTES = ("zone", "mois", "montant", "panier")
LIGNES = [
    ("Nordqx", "2026-01", 1511937, 17.31),
    ("Nordqx", "2026-02", 1689252, 18.42),
    ("Sudqx", "2026-01", 1203418, 21.53),
    ("Sudqx", "2026-02", 1219573, 22.64),
    ("Estqx", "2026-01", 1812644, 31.75),
    ("Estqx", "2026-02", 1861795, 33.86),
    ("Ouestqx", "2026-01", 1407286, 41.97),
    ("Ouestqx", "2026-02", 1433659, 44.18),
]
# La même source, redéposée avec d'autres zones et d'autres montants.
LIGNES_REFAITES = [
    (zone.replace("qx", "wk"), mois, montant + 7000003, panier)
    for zone, mois, montant, panier in LIGNES
]
RELEVES = [(f"releve-{i:03}", 3000000 + 7 * i) for i in range(200)]

PAR_ZONE = "SELECT zone, sum(montant) AS montant FROM ventes GROUP BY 1 ORDER BY 2 DESC"
PAR_ZONE_FEVRIER = PAR_ZONE.replace("GROUP BY", "WHERE mois = '2026-02' GROUP BY")
MENSUEL = "SELECT mois, sum(montant) AS montant FROM ventes GROUP BY 1 ORDER BY 1"
ANALYSES = {
    "par-zone": PAR_ZONE,
    "mensuel": MENSUEL,
    "zone-mois": "SELECT zone, mois, sum(montant) AS montant FROM ventes GROUP BY 1, 2 ORDER BY 1, 2",
    "deux-mesures": (
        "SELECT zone, sum(montant) AS montant, avg(panier) AS panier FROM ventes "
        "GROUP BY 1 ORDER BY 1"
    ),
    "nord": "SELECT mois, montant FROM ventes WHERE zone = 'Nordqx' ORDER BY 1",
    "total": "SELECT sum(montant) AS montant FROM ventes",
    "releves": "SELECT code, valeur FROM releves ORDER BY 1",
}
DESCRIPTION = "Montant par zone"
LIGNES_PAR_ZONE = [
    ["Estqx", "3674439"],
    ["Nordqx", "3201189"],
    ["Ouestqx", "2840945"],
    ["Sudqx", "2422991"],
]
LIGNES_PAR_ZONE_MASQUEES = [[MASQUE, montant] for _, montant in LIGNES_PAR_ZONE]
LIGNES_FEVRIER = [
    ["Estqx", "1861795"],
    ["Nordqx", "1689252"],
    ["Ouestqx", "1433659"],
    ["Sudqx", "1219573"],
]
FORMES_PAR_ZONE = {"barres", "barres_classees", "anneau", "tableau"}
VALEURS_PAR_ZONE = [cellule for ligne in LIGNES_PAR_ZONE for cellule in ligne]
VALEURS_MENSUEL = ["2026-01", "2026-02", "5935285", "6204279"]


# --- Projet et conversation ----------------------------------------------------------------------


class Projet109:
    """Un projet construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path, id_projet: str | None = None) -> None:
        self.racine = racine
        self.id = id_projet or projets.creer_projet(racine, "Ventes")["id"]

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, table: str, colonnes: Sequence[str], lignes: Sequence[Sequence[Any]]) -> None:
        f = io.StringIO()
        ecrivain = csv.writer(f)
        ecrivain.writerow(colonnes)
        ecrivain.writerows(lignes)
        projets.ajouter_source(self.racine, self.id, f"{table}.csv", f.getvalue().encode("utf-8"))

    def interroger(self, id_analyse: str, sql: str, description: str = DESCRIPTION) -> None:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte

    def marquer_sensible(self, *noms: str) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, "ventes")
        for colonne in contrat["colonnes"]:
            colonne["sensible"] = colonne["nom"] in noms
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat)

    def affichages(self) -> list[str]:
        """Tout ce que contient `affichages/`, dossiers de travail oubliés compris."""
        dossier = self.dossier / "affichages"
        return sorted(f.name for f in dossier.iterdir()) if dossier.exists() else []

    def demande(self, action: str, affichage: str, **arguments: Any) -> dict[str, Any]:
        return {"action": action, "projet": self.id, "affichage": affichage, **arguments}

    def file(self, demande: dict[str, Any]) -> dict[str, Any]:
        """Ce que rend le graphe `projet`, tel que l'interface le reçoit (en JSON)."""
        sortie = build_graphe_projet(self.racine).invoke(demande)  # type: ignore[arg-type]
        return json.loads(json.dumps(sortie))

    def lire(self, affichage: str) -> dict[str, Any]:
        sortie = self.file(self.demande("lire_affichage", affichage))
        assert sortie["ok"] is True, sortie
        return sortie["resultat"]["affichage"]

    def changer_forme(self, affichage: str, forme: str) -> dict[str, Any]:
        return self.file(self.demande("forme_affichage", affichage, forme=forme))

    def photo(self) -> dict[str, str]:
        """L'empreinte de chaque fichier du dossier des données."""
        return {
            str(f.relative_to(self.racine)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in self.racine.rglob("*")
            if f.is_file()
        }


@pytest.fixture(scope="module")
def base_figee(tmp_path_factory: pytest.TempPathFactory) -> Projet109:
    p = Projet109(tmp_path_factory.mktemp("base109") / "donnees")
    p.deposer("ventes", VENTES, LIGNES)
    p.deposer("releves", ("code", "valeur"), RELEVES)
    for id_analyse, sql in ANALYSES.items():
        p.interroger(id_analyse, sql)
    return p


@pytest.fixture
def p(base_figee: Projet109, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Projet109:
    racine = tmp_path / "donnees"
    shutil.copytree(base_figee.racine, racine)
    monkeypatch.setattr(config, "DATA_DIR", racine)  # lu par les routes
    return Projet109(racine, id_projet=base_figee.id)


@pytest.fixture
def client(p: Projet109) -> TestClient:
    return TestClient(routes.app, base_url="http://localhost:2024")


Appel = tuple[str, dict[str, Any]]


def afficher(analyse: str, forme: str | None = None, mesure: str | None = None) -> Appel:
    facultatifs = {"forme": forme, "mesures": [mesure] if mesure else None}
    donnes = {nom: valeur for nom, valeur in facultatifs.items() if valeur is not None}
    return "afficher", {"analyse": analyse, **donnes}


def interroger(id_analyse: str, sql: str, description: str = DESCRIPTION) -> Appel:
    return "interroger", {"sql": sql, "id": id_analyse, "description": description}


def message(**appels: Appel) -> AIMessage:
    """Une réponse du modèle qui fait ces appels, dans l'ordre : `message(v1=afficher("total"))`."""
    return AIMessage(
        content="",
        tool_calls=[
            {"name": nom, "args": args, "id": id_appel, "type": "tool_call"}
            for id_appel, (nom, args) in appels.items()
        ],
    )


def fil(nom: str = "fil-109") -> Any:
    return {"configurable": {"thread_id": nom}}


def entree(p: Projet109, analyses: Sequence[str] = tuple(ANALYSES), **etat: Any) -> Any:
    """Une demande dans une conversation qui a déjà calculé `analyses`."""
    return {
        "messages": [HumanMessage(content="Montre-moi les ventes.")],
        "projet": p.id,
        "analyses_du_fil": list(analyses),
        **etat,
    }


Converser = Callable[..., dict[str, Any]]


@pytest.fixture
def converser(p: Projet109, faux_modele: Any) -> Converser:
    """`converser(message(...), message(...))` : le faux modèle fait ces appels puis conclut ; rend
    l'état final. Les conversations d'un test (`nom`) partagent leur point de reprise."""
    reprise = InMemorySaver()

    def mener(
        *messages: AIMessage, nom: str = "fil-109", analyses: Sequence[str] = tuple(ANALYSES)
    ) -> dict[str, Any]:
        modele = faux_modele(*messages, AIMessage(content="Voici."))
        return build_agent(modele, reprise, racine=p.racine).invoke(entree(p, analyses), fil(nom))

    return mener


Montrer = Callable[..., str]


@pytest.fixture
def montrer(converser: Converser) -> Montrer:
    """`montrer("par-zone", "anneau")` : l'agent affiche cette analyse ; rend l'id de l'affichage."""

    def appeler(analyse: str, forme: str | None = None, mesure: str | None = None) -> str:
        etat = converser(message(v1=afficher(analyse, forme, mesure)))
        return reference(etat)["affichage"]

    return appeler


def retour(etat: dict[str, Any], id_appel: str = "v1") -> ToolMessage:
    (trouve,) = [
        m for m in etat["messages"] if isinstance(m, ToolMessage) and m.tool_call_id == id_appel
    ]
    return trouve


def reference(etat: dict[str, Any], id_appel: str = "v1") -> dict[str, Any]:
    """Ce que l'état garde d'un appel réussi à `afficher`."""
    outil = retour(etat, id_appel)
    assert outil.status == "success", outil.content
    return etat["affichages"][id_appel]


def refus(etat: dict[str, Any], id_appel: str = "v1") -> str:
    """Le texte d'un refus d'`afficher`, jamais celui de LangGraph pour un outil qui n'existe pas."""
    outil = retour(etat, id_appel)
    assert outil.status == "error", outil.content
    assert "not a valid tool" not in str(outil.content)
    return str(outil.content)


def mots(texte: object) -> set[str]:
    """Les mots d'un texte ; `barres_classees` n'y compte pas pour `barres`."""
    return set(re.findall(r"\w+", str(texte)))


def fuites(donnees: Any, valeurs: Sequence[str]) -> list[str]:
    """Celles de `valeurs` que `donnees` contient, un nombre écrit par milliers compris."""
    texte = json.dumps(donnees, ensure_ascii=False, default=str)
    texte = re.sub(r"(?<=\d)\s(?=\d{3})", "", texte)
    return [v for v in valeurs if v in texte]


# --- L'outil `afficher` --------------------------------------------------------------------------


def test_une_analyse_calculee_dans_la_conversation_s_affiche_par_une_reference_et_une_copie(
    p: Projet109, converser: Converser
) -> None:
    # Bug attrapé : `interroger` ne donne pas à `afficher` l'analyse qu'il vient de calculer ; une
    # référence incomplète ; un dossier de travail oublié à côté de la copie.
    etat = converser(
        message(c1=interroger("zones", PAR_ZONE, "Montant de chaque zone")),
        message(v1=afficher("zones")),
        analyses=(),
    )

    posee = reference(etat)
    id_affichage = posee["affichage"]
    assert etat["affichages"] == {
        "v1": {"affichage": id_affichage, "analyse": "zones", "forme": "barres", "lignes": 4}
    }
    assert p.affichages() == [id_affichage]
    copie = p.dossier / "affichages" / id_affichage
    assert {f.name for f in copie.iterdir()} == {"affichage.json", "donnees.csv"}
    lu = p.lire(id_affichage)
    graphique = lu.pop("graphique")
    assert set(lu) == {"id", "analyse", "libelle", "polarite", "colonnes", "lignes"}
    assert (lu["id"], lu["analyse"], lu["libelle"]) == (
        id_affichage,
        "zones",
        "Montant de chaque zone",
    )
    assert (lu["colonnes"], lu["lignes"]) == (["zone", "montant"], LIGNES_PAR_ZONE)
    donnees = graphique["donnees"]
    assert donnees["categories"] == [zone for zone, _ in LIGNES_PAR_ZONE]
    assert [s["valeurs"] for s in donnees["series"]] == [[int(m) for _, m in LIGNES_PAR_ZONE]]


def test_ni_la_reference_ni_la_reponse_de_l_outil_ne_portent_une_valeur(
    converser: Converser,
) -> None:
    # Bug attrapé : les données rendues au modèle ou posées dans l'état ou l'artefact ; elles
    # partiraient dans les traces et resteraient en clair après un changement de contrat.
    etat = converser(message(v1=afficher("par-zone"), v2=afficher("par-zone", "courbe")))

    for id_appel in ("v1", "v2"):
        assert fuites(reference(etat, id_appel), VALEURS_PAR_ZONE) == []
        assert fuites(retour(etat, id_appel).model_dump(), VALEURS_PAR_ZONE) == []


@pytest.mark.parametrize(
    ("analyse", "demandee", "retenue"),
    [
        pytest.param("par-zone", None, "barres", id="sans-demande-la-meilleure"),
        pytest.param("mensuel", "barres", "barres", id="possible-mais-pas-la-meilleure"),
        pytest.param("par-zone", "camembert", "anneau", id="alias"),
        # Spec 85 : l'anneau ne s'ouvre que pour l'une des deux mesures.
        pytest.param("deux-mesures", "camembert", "anneau", id="une-seule-des-mesures"),
        # Le moteur ne propose qu'un chiffre clé pour une seule valeur.
        pytest.param("total", "tableau", "tableau", id="tableau-toujours-possible"),
    ],
)
def test_la_forme_demandee_est_retenue_quand_les_donnees_la_permettent(
    p: Projet109, converser: Converser, analyse: str, demandee: str | None, retenue: str
) -> None:
    # Bug attrapé : la forme demandée ignorée ou refusée, l'alias gardé tel quel dans l'état, ou une
    # forme annoncée au modèle qui n'est pas celle dessinée.
    etat = converser(message(v1=afficher(analyse, demandee)))

    posee = reference(etat)
    assert posee["forme"] == retenue
    assert p.lire(posee["affichage"])["graphique"]["composition"] == retenue
    assert retenue in mots(retour(etat).content)


@pytest.mark.parametrize(
    ("demandee", "nommees"),
    [
        # La réponse dit aussi quelle forme n'a pas pu être dessinée.
        pytest.param("courbe", FORMES_PAR_ZONE | {"courbe"}, id="impossible"),
        pytest.param("hologramme", FORMES_PAR_ZONE, id="inconnue"),
    ],
)
def test_une_forme_impossible_laisse_la_meilleure_et_nomme_celles_qui_sont_possibles(
    p: Projet109, converser: Converser, demandee: str, nommees: set[str]
) -> None:
    # Bug attrapé : une courbe tracée entre des zones, un refus pour une forme, ou un remplacement
    # que l'agent ne peut pas expliquer à l'utilisateur.
    etat = converser(message(v1=afficher("par-zone", demandee)))

    posee = reference(etat)
    assert posee["forme"] == "barres"
    assert p.lire(posee["affichage"])["graphique"]["composition"] == "barres"
    assert mots(retour(etat).content) >= nommees


def test_la_mesure_demandee_est_celle_que_le_graphique_dessine(
    p: Projet109, montrer: Montrer
) -> None:
    # Bug attrapé : `mesure` acceptée puis oubliée, la première mesure dessinée à sa place.
    affichage = montrer("deux-mesures", "barres", "panier")

    assert p.lire(affichage)["graphique"]["encodage"]["valeurs"] == ["panier"]


def test_un_affichage_garde_toutes_les_lignes_de_l_analyse(
    p: Projet109, converser: Converser
) -> None:
    # Bug attrapé : le tableau coupé à la longueur de l'aperçu du modèle ou d'une diapositive.
    posee = reference(converser(message(v1=afficher("releves", "tableau"))))

    assert posee["lignes"] == 200
    assert p.lire(posee["affichage"])["lignes"] == [[code, str(v)] for code, v in RELEVES]


# --- Refus ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("analyse", "du_fil", "redeposee"),
    [
        # Dans le fil mais absente du disque : l'erreur du système ne doit pas sortir.
        pytest.param("jamais-calculee", ("jamais-calculee",), False, id="inconnue"),
        pytest.param("par-zone", (), False, id="d-une-autre-conversation"),
        pytest.param("par-zone", ("par-zone",), True, id="source-redeposee-depuis"),
    ],
)
def test_seule_une_analyse_de_la_conversation_et_a_jour_s_affiche(
    p: Projet109, converser: Converser, analyse: str, du_fil: tuple[str, ...], redeposee: bool
) -> None:
    # Bug attrapé : le fichier trouvé sur le disque suffit, et l'agent montre le résultat d'une autre
    # conversation, ou des chiffres que la source ne dit plus.
    converser(message(c1=interroger("par-zone", PAR_ZONE)), nom="autre-fil", analyses=())
    if redeposee:
        p.deposer("ventes", VENTES, LIGNES_REFAITES)

    etat = converser(message(v1=afficher(analyse)), analyses=du_fil)

    assert re.search(r"interroger|relire", refus(etat), re.IGNORECASE)
    assert not etat.get("affichages")
    assert p.affichages() == []


@pytest.mark.parametrize("ordre", [("c1", "v1"), ("v1", "c1")], ids=["apres", "avant"])
def test_une_analyse_recalculee_dans_le_meme_message_n_est_pas_affichee(
    p: Projet109, converser: Converser, ordre: tuple[str, str]
) -> None:
    # Bug attrapé : les deux outils tournent en même temps, la copie prend l'ancienne version, ou les
    # données de l'une avec le SQL de l'autre. Recalculer une autre analyse ne gêne pas.
    appels = {"c1": interroger("par-zone", PAR_ZONE_FEVRIER), "v1": afficher("par-zone")}

    etat = converser(
        message(c0=interroger("autre", MENSUEL), v0=afficher("mensuel")),
        message(**{i: appels[i] for i in ordre}),
    )

    assert retour(etat, "c1").status == "success"
    assert refus(etat, "v1")
    assert list(etat["affichages"]) == ["v0"]
    assert p.affichages() == [reference(etat, "v0")["affichage"]]


def test_une_analyse_refaite_autrement_par_une_autre_conversation_n_est_pas_affichee(
    p: Projet109, converser: Converser
) -> None:
    # Bug attrapé : les ids sont partagés par le projet ; la première conversation commente ses
    # chiffres au-dessus du graphique d'une autre.
    converser(message(c1=interroger("tri", PAR_ZONE)), nom="a")
    converser(message(c2=interroger("tri", MENSUEL)), nom="b")

    etat = converser(message(v1=afficher("tri")), nom="a")

    assert retour(etat).status == "error"
    assert "autre conversation" in str(retour(etat).content)
    assert p.affichages() == []


def test_deux_colonnes_du_meme_nom_ne_se_dessinent_pas(p: Projet109, converser: Converser) -> None:
    # Bug attrapé : le moteur lit une colonne par son nom ; les deux séries montrent la seconde.
    p.interroger(
        "doubles", "SELECT zone, sum(montant) AS m, avg(montant) AS m FROM ventes GROUP BY 1"
    )
    etat = converser(message(v1=afficher("doubles")), analyses=["doubles"])

    assert retour(etat).status == "error"
    assert "alias différent" in str(retour(etat).content)


def test_un_appel_mal_forme_a_cote_d_un_affichage_n_arrete_pas_le_tour(
    p: Projet109, converser: Converser
) -> None:
    # Bug attrapé : `unhashable type: 'list'` levé par `afficher`, et tout le tour échoue.
    casse: Appel = ("interroger", {"sql": PAR_ZONE, "id": ["par-zone"], "description": "x"})
    etat = converser(message(c1=casse, v1=afficher("mensuel")))

    assert retour(etat).status == "success"
    assert etat["messages"][-1].content == "Voici."


@pytest.mark.parametrize(
    ("mesure", "colonnes"),
    [
        pytest.param("montant", ["montant"], id="nom-exact-seul"),
        pytest.param("Montant objectif", ["montant_objectif"], id="par-ses-mots"),
        pytest.param("de la", None, id="mots-vides"),
        pytest.param("marge", None, id="inconnue"),
    ],
)
@pytest.mark.parametrize("lignes", ["une", "plusieurs"])
def test_mesure_dessine_ses_colonnes_et_elles_seules(
    p: Projet109, converser: Converser, mesure: str, colonnes: list[str] | None, lignes: str
) -> None:
    # Bug attrapé : « montant » dessine aussi l'objectif, une analyse d'une ligne ignore `mesure`, ou
    # une mesure inconnue est remplacée en silence.
    axe, groupe = ("zone, ", " GROUP BY 1") if lignes == "plusieurs" else ("", "")
    p.interroger(
        "objectifs",
        f"SELECT {axe}sum(montant) AS montant, 2 * sum(montant) AS montant_objectif, "
        f"avg(panier) AS panier FROM ventes{groupe}",
    )
    etat = converser(message(v1=afficher("objectifs", mesure=mesure)), analyses=["objectifs"])

    if colonnes is None:
        assert retour(etat).status == "error"
        return
    lu = p.lire(reference(etat)["affichage"])
    assert lu["graphique"]["encodage"]["valeurs"] == colonnes
    # Les données restent entières pour « Copier en CSV ».
    assert "panier" in lu["colonnes"]


REALISE_ET_OBJECTIF = (
    "SELECT mois, sum(montant) AS ca_realise_eur, 0.8 * sum(montant) AS objectif_eur, "
    "125.0 AS atteinte_pct FROM ventes GROUP BY 1 ORDER BY 1"
)


@pytest.mark.parametrize(
    "mesures",
    [
        None,
        ["ca_realise_eur", "objectif_eur"],
        '["ca_realise_eur", "objectif_eur"]',
        "ca_realise_eur, objectif_eur",
        ["ca_realise_eur", "objectif_eur", "atteinte_pct"],
    ],
    ids=["sans-mesures", "liste", "liste-en-json", "virgules", "avec-le-taux"],
)
def test_le_realise_et_l_objectif_vont_sur_un_seul_graphique(
    p: Projet109, converser: Converser, mesures: Any
) -> None:
    # Bug attrapé : à côté d'un taux, seule la première mesure
    # était dessinée ; l'agent faisait deux graphiques pour « le CA vs l'objectif ».
    p.interroger("suivi", REALISE_ET_OBJECTIF)
    appel: Appel = ("afficher", {"analyse": "suivi", "forme": "courbe", "mesures": mesures})
    etat = converser(message(v1=appel), analyses=["suivi"])

    # Le taux absent est annoncé, sauf quand l'agent n'a nommé que les deux montants.
    taux_attendu = mesures is None or "atteinte_pct" in mesures
    assert ("ne montre pas toutes les mesures" in str(retour(etat).content)) == taux_attendu
    affichage = reference(etat)["affichage"]
    premiere = p.lire(affichage)
    p.changer_forme(affichage, "tableau")
    for lu in (premiere, p.changer_forme(affichage, "courbe")["resultat"]["affichage"]):
        assert lu["graphique"]["encodage"]["valeurs"] == ["ca_realise_eur", "objectif_eur"]
        assert len(lu["graphique"]["donnees"]["series"]) == 2


def test_une_forme_qui_oublierait_une_mesure_nommee_cede_a_celle_qui_les_montre_toutes(
    p: Projet109, converser: Converser
) -> None:
    # Bug attrapé (eval du 2026-12-25) : des barres par mois n'ont qu'une série ; l'objectif demandé
    # disparaissait sans un mot, à la demande comme dans le menu « Forme ».
    p.interroger("suivi", REALISE_ET_OBJECTIF)
    nommees = ["ca_realise_eur", "objectif_eur"]
    appel: Appel = ("afficher", {"analyse": "suivi", "forme": "barres", "mesures": nommees})
    etat = converser(message(v1=appel), analyses=["suivi"])

    lu = p.lire(reference(etat)["affichage"])["graphique"]
    assert (lu["composition"], lu["encodage"]["valeurs"]) == ("courbe", nommees)
    assert "La forme demandée n'est pas possible" in str(retour(etat).content)
    assert "barres" not in lu["candidates"]
    assert lu["candidates"][-1] == "tableau"


def test_un_affichage_d_avant_a_une_seule_mesure_change_encore_de_forme(
    p: Projet109, montrer: Montrer
) -> None:
    # Bug attrapé : la clé `mesure` des premières copies oubliée ; changer de forme redessine alors
    # une autre colonne.
    affichage = montrer("deux-mesures", "barres", "panier")
    fichier = p.dossier / "affichages" / affichage / "affichage.json"
    fiche = json.loads(fichier.read_text("utf-8"))
    fiche["mesure"] = fiche.pop("mesures")[0]
    fichier.write_text(json.dumps(fiche), "utf-8")

    lu = p.changer_forme(affichage, "barres_classees")["resultat"]["affichage"]

    assert lu["graphique"]["encodage"]["valeurs"] == ["panier"]


def test_sans_forme_demandee_le_meilleur_graphique_l_emporte_sur_le_tableau(
    p: Projet109, converser: Converser
) -> None:
    # Bug attrapé : deux dimensions et deux mesures donnent un tableau, alors que le menu propose une
    # courbe ; ni l'agent ni l'utilisateur ne l'apprennent.
    p.interroger(
        "croisee",
        "SELECT mois, zone, sum(montant) AS montant, avg(panier) AS panier FROM ventes GROUP BY 1, 2",
    )
    etat = converser(message(v1=afficher("croisee")), analyses=["croisee"])

    posee = reference(etat)
    assert posee["forme"] == p.lire(posee["affichage"])["graphique"]["candidates"][0] != "tableau"
    assert "ne montre pas toutes les mesures" in str(retour(etat).content)
    # Une invitation à rappeler l'outil donnerait un second graphique pour la même demande.
    assert "rappelle" not in str(retour(etat).content)


def test_un_mois_tire_par_date_trunc_se_dessine_en_courbe(
    p: Projet109, converser: Converser
) -> None:
    # Bug attrapé (échange réel) : DuckDB rend un horodatage à minuit ; le moteur n'y voyait pas une
    # période et montrait un tableau. Une vraie heure, elle, reste écrite.
    p.deposer("jours", ("jour", "montant"), [(f"2026-{m:02d}-15", 10 * m) for m in range(1, 7)])
    p.interroger(
        "par-mois",
        "SELECT date_trunc('month', jour) AS mois, sum(montant) AS montant FROM jours GROUP BY 1",
    )
    p.interroger("a-midi", "SELECT jour + INTERVAL 12 HOUR AS moment FROM jours ORDER BY 1")
    etat = converser(message(v1=afficher("par-mois")), analyses=["par-mois"])

    posee = reference(etat)
    assert posee["forme"] == "courbe"
    assert p.lire(posee["affichage"])["graphique"]["donnees"]["categories"][0] == "2026-01-01"
    assert "2026-01-15T12:00:00" in (p.dossier / "analyses" / "a-midi.csv").read_text("utf-8")


def test_une_date_sensible_d_une_analyse_d_avant_reste_masquee(p: Projet109) -> None:
    # Bug attrapé : les valeurs sensibles prennent la nouvelle écriture de minuit, le CSV déjà sur le
    # disque garde l'ancienne ; elles ne se correspondent plus.
    p.deposer("ventes", ("jour", "montant"), [("2026-01-15", 10), ("2026-02-15", 20)])
    p.interroger("anciens", "SELECT jour, montant FROM ventes ORDER BY 1")
    fichier = p.dossier / "analyses" / "anciens.csv"
    fichier.write_text("jour,montant\n2026-01-15T00:00:00,10\n2026-02-15,20\n", "utf-8")
    p.marquer_sensible("jour")

    lues = requetes.lire_analyse(p.racine, p.id, "anciens")["lignes"]

    assert lues == [[MASQUE, "10"], [MASQUE, "20"]]


def test_un_graphique_demande_quand_rien_ne_se_dessine_est_refuse_sans_laisser_de_tableau(
    p: Projet109, converser: Converser
) -> None:
    # Bug attrapé (échange réel) : le tableau affiché à la place reste dans la conversation, au-dessus
    # de la courbe que l'agent obtient ensuite.
    p.interroger("codes", "SELECT DISTINCT zone FROM ventes ORDER BY 1")
    etat = converser(
        message(v1=afficher("codes", "courbe"), v2=afficher("codes", "tableau")),
        analyses=["codes"],
    )

    assert retour(etat, "v1").status == "error"
    assert "courbe demande une période" in str(retour(etat, "v1").content)
    assert list(etat["affichages"]) == ["v2"]


def test_la_reference_compte_les_rangees_dessinees_mois_manquant_compris(
    p: Projet109, converser: Converser
) -> None:
    # Bug attrapé : la place réservée d'après les lignes du CSV ; la carte s'allonge à la lecture.
    p.deposer(
        "trous",
        ("mois", "zone", "montant"),
        [(f"2026-{m:02d}", z, 10 * m) for m in (1, 2, 4) for z in ("a", "b", "c")],
    )
    p.interroger("trous", "SELECT mois, zone, sum(montant) AS montant FROM trous GROUP BY 1, 2")
    etat = converser(message(v1=afficher("trous", "carte_chaleur")), analyses=["trous"])

    posee = reference(etat)
    donnees = p.lire(posee["affichage"])["graphique"]["donnees"]
    assert posee["lignes"] == len(donnees["lignes"]) == 4


# --- Une copie figée -----------------------------------------------------------------------------


def test_refaire_la_requete_sous_le_meme_id_laisse_a_chaque_affichage_ses_donnees(
    p: Projet109, converser: Converser
) -> None:
    # Bug attrapé : l'affichage lit `analyses/` : un graphique des messages passés change quand
    # l'agent reprend l'id, son titre compris.
    etat = converser(
        message(v1=afficher("par-zone")),
        message(c1=interroger("par-zone", PAR_ZONE_FEVRIER, "Montant de février")),
        message(v2=afficher("par-zone")),
    )

    premier, second = (p.lire(reference(etat, i)["affichage"]) for i in ("v1", "v2"))
    assert (premier["libelle"], premier["lignes"]) == (DESCRIPTION, LIGNES_PAR_ZONE)
    assert (second["libelle"], second["lignes"]) == ("Montant de février", LIGNES_FEVRIER)


@pytest.mark.parametrize("sensible", [False, True], ids=["lisible", "deja-sensible"])
@pytest.mark.parametrize("geste", ["redeposer", "supprimer"])
def test_toucher_a_la_source_ne_change_pas_un_affichage_deja_montre(
    p: Projet109, montrer: Montrer, geste: str, sensible: bool
) -> None:
    # Bug attrapé : la lecture refuse un affichage dont l'analyse est périmée, ou relit la source ;
    # une cellule sensible revient en clair quand ses valeurs ou son contrat quittent le projet.
    if sensible:
        p.marquer_sensible("zone")
    affichage = montrer("par-zone", "tableau" if sensible else "anneau")
    avant = p.lire(affichage)
    assert avant["lignes"] == (LIGNES_PAR_ZONE_MASQUEES if sensible else LIGNES_PAR_ZONE)

    if geste == "redeposer":
        p.deposer("ventes", VENTES, LIGNES_REFAITES)
    else:
        projets.supprimer_source(p.racine, p.id, "ventes")

    apres = p.lire(affichage)
    assert apres["lignes"] == avant["lignes"]
    assert apres["graphique"] == avant["graphique"]


@pytest.mark.parametrize("geste", ["redeposer", "renommer-la-colonne", "supprimer"])
def test_une_colonne_devenue_sensible_reste_masquee_quand_sa_source_change_ensuite(
    p: Projet109, converser: Converser, geste: str
) -> None:
    # Bug attrapé : le masquage cherche les valeurs sensibles dans la source d'aujourd'hui ; celles
    # d'avant n'y sont plus et reviennent en clair, titre compris. Ou, à l'inverse, un affichage qui
    # ne touche pas cette colonne masqué à tort.
    p.interroger("par-zone", ANALYSES["par-zone"], "Montant, dont Nordqx")
    etat = converser(message(v1=afficher("par-zone"), v2=afficher("mensuel")))
    touche, sans_zone = (reference(etat, i)["affichage"] for i in ("v1", "v2"))
    avant = p.lire(sans_zone)
    p.marquer_sensible("zone")

    if geste == "redeposer":
        p.deposer("ventes", VENTES, LIGNES_REFAITES)
    elif geste == "renommer-la-colonne":
        # Deux dépôts et un contrat enregistré : la colonne retirée n'est pas oubliée en route.
        for nom in ("secteur", "secteur_2"):
            p.deposer("ventes", [nom if c == "zone" else c for c in VENTES], LIGNES_REFAITES)
        p.marquer_sensible()
    else:
        projets.supprimer_source(p.racine, p.id, "ventes")

    lu = p.lire(touche)
    assert fuites(lu, ["Nordqx", "Sudqx", "Estqx", "Ouestqx"]) == []
    assert lu["graphique"]["composition"] == "tableau"
    assert p.changer_forme(touche, "barres")["ok"] is False
    assert p.lire(sans_zone) == avant


def test_une_colonne_renommee_puis_marquee_sensible_masque_son_ancien_affichage(
    p: Projet109, montrer: Montrer
) -> None:
    # Bug attrapé : la requête cite l'ancien nom, le contrat le nouveau ; une valeur qui n'est plus
    # dans le fichier revient en clair.
    affichage = montrer("par-zone")
    p.deposer("ventes", ["secteur" if c == "zone" else c for c in VENTES], LIGNES_REFAITES)
    p.marquer_sensible("secteur")

    assert fuites(p.lire(affichage), ["Nordqx", "Sudqx", "Estqx", "Ouestqx"]) == []


def test_une_colonne_sensible_retiree_puis_revenue_masque_l_affichage_fait_entre_temps(
    p: Projet109, converser: Converser
) -> None:
    # Bug attrapé : la copie faite pendant que la colonne était revenue sans sa marque passe pour
    # déjà masquée ; ses valeurs restent en clair après le dépôt suivant.
    p.marquer_sensible("zone")
    p.deposer("ventes", ["secteur" if c == "zone" else c for c in VENTES], LIGNES)
    p.deposer("ventes", VENTES, LIGNES)
    p.marquer_sensible()
    p.interroger("revenue", PAR_ZONE)
    etat = converser(message(v1=afficher("revenue")), analyses=["revenue"])
    affichage = reference(etat)["affichage"]
    assert p.lire(affichage)["lignes"] == LIGNES_PAR_ZONE

    p.marquer_sensible("zone")
    p.deposer("ventes", VENTES, LIGNES_REFAITES)

    assert fuites(p.lire(affichage), ["Nordqx", "Sudqx", "Estqx", "Ouestqx"]) == []


@pytest.mark.parametrize("retiree_encore", [False, True], ids=["revenue", "retiree-de-nouveau"])
def test_une_colonne_qui_reprend_son_ancien_nom_sensible_masque_l_affichage_sous_l_autre_nom(
    p: Projet109, converser: Converser, retiree_encore: bool
) -> None:
    # Bug attrapé : `zone` était déjà retirée à la copie, donc ignorée ; `secteur`, que la requête
    # cite, n'est alors plus pris pour elle.
    renommees = ["secteur" if c == "zone" else c for c in VENTES]
    p.marquer_sensible("zone")
    p.deposer("ventes", renommees, LIGNES)
    p.interroger("secteurs", PAR_ZONE.replace("zone", "secteur"))
    etat = converser(message(v1=afficher("secteurs")), analyses=["secteurs"])
    affichage = reference(etat)["affichage"]
    assert p.lire(affichage)["lignes"] == LIGNES_PAR_ZONE

    p.deposer("ventes", VENTES, LIGNES_REFAITES)
    p.marquer_sensible("zone")
    if retiree_encore:
        p.deposer("ventes", ["region" if c == "zone" else c for c in VENTES], LIGNES_REFAITES)

    assert fuites(p.lire(affichage), ["Nordqx", "Sudqx", "Estqx", "Ouestqx"]) == []


def test_les_valeurs_sensibles_gardees_en_memoire_suivent_le_contrat_et_la_source(
    p: Projet109, converser: Converser
) -> None:
    # Bug attrapé : la seconde lecture masque avec les valeurs d'avant le changement.
    etat = converser(message(v1=afficher("par-zone"), v2=afficher("deux-mesures")))
    premier, second = (reference(etat, i)["affichage"] for i in ("v1", "v2"))
    assert p.lire(premier)["lignes"] == LIGNES_PAR_ZONE
    p.marquer_sensible("zone")
    assert p.lire(premier)["lignes"] == LIGNES_PAR_ZONE_MASQUEES
    assert fuites(p.lire(second), ["Nordqx"]) == []
    p.marquer_sensible()
    assert p.lire(premier)["lignes"] == LIGNES_PAR_ZONE


def test_deux_appels_pour_la_meme_analyse_font_deux_copies_independantes(
    p: Projet109, converser: Converser
) -> None:
    # Bug attrapé : l'id tiré du seul contenu et de la demande : changer la forme d'un graphique
    # change aussi l'autre, plus haut dans la conversation. Ou une clé d'état sans réducteur.
    etat = converser(message(v1=afficher("par-zone"), v2=afficher("par-zone")))
    premier, second = (reference(etat, i)["affichage"] for i in ("v1", "v2"))
    assert premier != second
    assert p.affichages() == sorted([premier, second])

    assert p.changer_forme(premier, "anneau")["ok"] is True

    formes = [p.lire(i)["graphique"]["composition"] for i in (premier, second)]
    assert formes == ["anneau", "barres"]


def test_rejouer_le_meme_appel_retrouve_la_meme_copie_et_la_forme_choisie(
    p: Projet109, faux_modele: Any
) -> None:
    # Bug attrapé : un tour repris au point de reprise écrit une seconde copie, échoue parce que le
    # dossier existe, ou efface la forme que l'utilisateur a choisie entre-temps.
    modele = faux_modele(
        message(v1=afficher("par-zone")), AIMessage(content="Voici."), AIMessage(content="Voici.")
    )
    agent = build_agent(modele, InMemorySaver(), racine=p.racine)
    posee = reference(agent.invoke(entree(p), fil()))
    assert p.changer_forme(posee["affichage"], "anneau")["ok"] is True
    avant = p.photo()
    point = next(e for e in agent.get_state_history(fil()) if e.next == ("tools",))

    rejouee = reference(agent.invoke(None, point.config))

    assert rejouee["affichage"] == posee["affichage"]
    dossier = f"projets/{p.id}/affichages/"
    copies = [
        {nom: empreinte for nom, empreinte in photo.items() if nom.startswith(dossier)}
        for photo in (avant, p.photo())
    ]
    assert copies[0] == copies[1]


# --- Lire un affichage et changer sa forme -------------------------------------------------------


@pytest.mark.parametrize(
    ("analyse", "colonne", "secrets", "lignes"),
    [
        pytest.param(
            "par-zone",
            "zone",
            ["Nordqx", "Sudqx", "Estqx", "Ouestqx"],
            LIGNES_PAR_ZONE_MASQUEES,
            id="categorie",
        ),
        pytest.param(
            "nord",
            "montant",
            ["1511937", "1689252"],
            [["2026-01", MASQUE], ["2026-02", MASQUE]],
            id="mesure",
        ),
    ],
)
def test_une_colonne_devenue_sensible_est_masquee_et_son_graphique_devient_un_tableau(
    p: Projet109,
    montrer: Montrer,
    analyse: str,
    colonne: str,
    secrets: list[str],
    lignes: list[list[str]],
) -> None:
    # Bug attrapé : le masquage figé avec la copie, une valeur laissée sur un axe ou dans le titre,
    # ou un menu qui permet de redessiner la colonne masquée.
    p.interroger(analyse, ANALYSES[analyse], f"Montant, dont {secrets[0]}")
    affichage = montrer(analyse)
    assert p.lire(affichage)["graphique"]["composition"] != "tableau"

    p.marquer_sensible(colonne)

    lu = p.lire(affichage)
    assert lu["lignes"] == lignes
    assert (lu["graphique"]["composition"], lu["graphique"]["candidates"]) == (
        "tableau",
        ["tableau"],
    )
    assert fuites(lu, secrets) == []
    assert p.changer_forme(affichage, "barres")["ok"] is False


def test_lire_un_affichage_rend_la_meme_reponse_par_la_route_et_par_la_file_sans_rien_ecrire(
    p: Projet109, client: TestClient, montrer: Montrer
) -> None:
    # Bug attrapé : l'action absente de `LECTURES` (l'affichage attend la fin du tour), ou une
    # lecture qui écrit hors de la file.
    demande = p.demande("lire_affichage", montrer("par-zone", "anneau"))
    avant = p.photo()

    reponse = client.post(LECTURE, json=demande, headers=ORIGINE)

    assert reponse.status_code == 200, reponse.text
    assert reponse.json()["resultat"]["affichage"]["lignes"] == LIGNES_PAR_ZONE
    assert reponse.json() == p.file(demande)
    assert p.photo() == avant


def test_un_affichage_se_lit_et_change_de_forme_pendant_que_la_reponse_s_ecrit(
    p: Projet109, client: TestClient, faux_modele: Any
) -> None:
    # Bug attrapé : la copie n'est complète qu'en fin de tour, le geste absent de `GESTES` attend la
    # file, ou la fin du tour remet la forme de l'agent.
    pendant: list[Any] = []

    def tour() -> Iterator[AIMessage]:
        yield message(v1=afficher("par-zone"))
        # Second appel au modèle : l'outil a répondu, le tour n'est pas fini.
        (affichage,) = p.affichages()
        for route, demande in (
            (LECTURE, p.demande("lire_affichage", affichage)),
            (GESTE, p.demande("forme_affichage", affichage, forme="anneau")),
        ):
            pendant.append(client.post(route, json=demande, headers=ORIGINE).json())
        yield AIMessage(content="Voici.")

    agent = build_agent(faux_modele(tour()), InMemorySaver(), racine=p.racine)
    posee = reference(agent.invoke(entree(p), fil()))

    assert [r.get("ok") for r in pendant] == [True, True], pendant
    lu, change = (r["resultat"]["affichage"] for r in pendant)
    assert (lu["graphique"]["composition"], lu["lignes"]) == ("barres", LIGNES_PAR_ZONE)
    assert change["graphique"]["composition"] == "anneau"
    assert p.lire(posee["affichage"]) == change


@pytest.mark.parametrize(
    ("analyse", "demandee"),
    [
        pytest.param("zone-mois", None, id="deux-dimensions"),
        # Les formes de l'analyse entière et celles d'une seule mesure, dans le même menu.
        pytest.param("deux-mesures", "camembert", id="deux-mesures"),
    ],
)
def test_chaque_forme_du_menu_se_choisit_et_reste_apres_une_relecture(
    p: Projet109, montrer: Montrer, analyse: str, demandee: str | None
) -> None:
    # Bug attrapé : une forme proposée puis refusée, une forme perdue au rechargement, ou un menu
    # qui se réduit après un choix et ne permet plus d'en revenir.
    affichage = montrer(analyse, demandee)
    formes = p.lire(affichage)["graphique"]["candidates"]
    assert "tableau" in formes and len(formes) > 2

    for forme in formes:
        rendu = p.changer_forme(affichage, forme)

        assert rendu["ok"] is True, (forme, rendu)
        assert rendu["resultat"]["affichage"]["graphique"]["composition"] == forme
        assert p.lire(affichage) == rendu["resultat"]["affichage"]
        assert set(p.lire(affichage)["graphique"]["candidates"]) == set(formes)


@pytest.mark.parametrize("forme", ["courbe", "hologramme", ""])
def test_une_forme_impossible_ou_inconnue_est_refusee_sans_rien_changer(
    p: Projet109, montrer: Montrer, forme: str
) -> None:
    # Bug attrapé : la forme écrite avant d'être contrôlée, ou remplacée en silence par une autre.
    affichage = montrer("par-zone", "anneau")
    avant = p.photo()

    sortie = p.changer_forme(affichage, forme)

    assert sortie["ok"] is False and sortie["erreur"]
    assert p.photo() == avant


@pytest.mark.parametrize(
    "piege",
    [
        pytest.param("../affichages/{id}", id="remonte"),
        pytest.param("{dossier}/affichages/{id}", id="absolu"),
        pytest.param("inconnu-0000", id="inconnu"),
    ],
)
def test_un_id_d_affichage_piege_est_refuse_sans_montrer_un_chemin_du_poste(
    p: Projet109, montrer: Montrer, piege: str
) -> None:
    # Bug attrapé : l'id collé à un chemin sans contrôle (les deux premiers mènent à une vraie
    # copie), ou une erreur du système rendue telle quelle.
    affichage = piege.format(id=montrer("par-zone"), dossier=p.dossier)
    avant = p.photo()

    for sortie in (
        p.file(p.demande("lire_affichage", affichage)),
        p.changer_forme(affichage, "anneau"),
    ):
        assert sortie["ok"] is False and sortie["erreur"]
        for chemin in (p.racine, p.racine.resolve(), Path.home()):
            assert str(chemin) not in sortie["erreur"]
    assert p.photo() == avant


@pytest.mark.parametrize(
    ("analyse", "forme", "valeurs"),
    [
        pytest.param("par-zone", "barres", VALEURS_PAR_ZONE, id="graphique"),
        pytest.param("mensuel", "tableau", VALEURS_MENSUEL, id="tableau"),
    ],
)
def test_les_traces_ne_portent_aucune_valeur_d_un_affichage_lu(
    p: Projet109, montrer: Montrer, analyse: str, forme: str, valeurs: list[str]
) -> None:
    # Bug attrapé : `lignes` masquées mais pas les données du graphique (axes et séries), ou le geste
    # oublié alors qu'il rend le même affichage.
    affichage = montrer(analyse, forme)

    for sortie in (
        p.file(p.demande("lire_affichage", affichage)),
        p.changer_forme(affichage, forme),
    ):
        assert fuites(sortie, valeurs) == valeurs  # l'interface, elle, les reçoit
        assert fuites(traces.masquer(sortie), valeurs) == []


# --- Agents de l'utilisateur ---------------------------------------------------------------------


class ModeleEspion(GenericFakeChatModel):
    """Le faux modèle, qui garde en plus le nom des outils donnés à chaque appel."""

    offerts: list[set[str]] = Field(default_factory=list)

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ModeleEspion":
        self.offerts.append({convert_to_openai_tool(o)["function"]["name"] for o in tools})
        return self


@pytest.mark.parametrize(
    ("outils", "offerts", "statut"),
    [
        pytest.param(
            ["interroger"], {"interroger", "relire", "afficher"}, "success", id="qui-interroge"
        ),
        # Spec 112 : `composer_tableau_de_bord` suit `composer_support`.
        pytest.param(
            ["composer_support"],
            {"composer_support", "composer_tableau_de_bord"},
            "error",
            id="qui-n-interroge-pas",
        ),
    ],
)
def test_un_agent_de_l_utilisateur_affiche_si_et_seulement_s_il_peut_interroger(
    p: Projet109, outils: list[str], offerts: set[str], statut: str
) -> None:
    # Bug attrapé : `afficher` retiré à un agent enregistré avant la spec (sa liste ne le nomme pas),
    # offert au modèle puis refusé à l'exécution, ou donné à tous les agents.
    skill = p.dossier / "skills" / "methode.md"
    skill.parent.mkdir(exist_ok=True)
    skill.write_text("---\nname: methode\ndescription: Méthode.\n---\nConsigne.\n", "utf-8")
    agents.definir(p.racine, "projet", p.id, "sobre", "Agent de test.", "methode", outils)
    modele = ModeleEspion(
        messages=iter([message(v1=afficher("par-zone")), AIMessage(content="Voici.")])
    )

    etat = build_agent(modele, InMemorySaver(), racine=p.racine).invoke(
        entree(p, agent_utilisateur="sobre"), fil()
    )

    assert modele.offerts[0] == offerts
    assert retour(etat).status == statut
    assert len(p.affichages()) == (1 if statut == "success" else 0)
