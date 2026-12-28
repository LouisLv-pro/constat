"""Spec 115 (l'agent relit une analyse déjà calculée) et décision 0041, côté agent : l'outil `relire`,
les refus d'`interroger` et d'`afficher` qui y renvoient, et les règles qui suivent une relecture (chiffres,
carte, élagage, agents de l'utilisateur). Faux modèle, ni réseau ni clé.

Hypothèses de ces tests, au-delà de la spec :
- un refus de `relire` commence par « Refusé » ; un recalcul qui échoue rend le texte d'`interroger`, qui
  peut être une « Erreur SQL » ;
- la date de calcul est `calculee_le` de la méta (spec 29), écrite en ISO, en chiffres ou en lettres ;
- « illisible » : le CSV de l'analyse ne se décode pas ;
- un recalcul se dit avec « recalcul », « refait », « relanc » ou « à nouveau ».

Une « autre conversation » est `requetes.interroger`, ou un second fil du même point de reprise. Les
montants ont sept chiffres et les zones un suffixe inventé : aucun ne se trouve par hasard ailleurs.
"""

import csv
import io
import json
import re
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from constat import (
    agents,
    compaction,
    config,
    contrats,
    decomposition,
    evenements,
    projets,
    requetes,
)
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet

VENTES = ("jour", "zone", "montant")
LIGNES = [
    ("2026-01-15", "Nordqx", 1511937),
    ("2026-02-15", "Nordqx", 1689252),
    ("2026-01-15", "Sudqx", 1203418),
    ("2026-02-15", "Sudqx", 1219573),
    ("2026-01-15", "Estqx", 1812644),
    ("2026-02-15", "Estqx", 1861795),
    ("2026-01-15", "Ouestqx", 1407286),
    ("2026-02-15", "Ouestqx", 1433659),
]
# La même source, redéposée avec d'autres zones et d'autres montants.
LIGNES_REFAITES = [
    (jour, zone.replace("qx", "wk"), montant + 7000003) for jour, zone, montant in LIGNES
]
RELEVES = [(f"releve-{i:03}", 3000000 + 7 * i) for i in range(200)]

PAR_ZONE = (
    "SELECT zone, sum(montant) AS montant FROM ventes WHERE zone <> 'Ouestqx' "
    "GROUP BY 1 ORDER BY 2 DESC"
)
MENSUEL = (
    "SELECT date_trunc('month', jour) AS mois, sum(montant) AS montant FROM ventes "
    "GROUP BY 1 ORDER BY 1"
)
TOUS_LES_RELEVES = "SELECT code, valeur FROM releves ORDER BY 1"
ANALYSES = {
    "par-zone": (PAR_ZONE, "Montant par zone, dont Nordqx"),
    "mensuel": (MENSUEL, "Montant par mois"),
    # Le nom d'une analyse et celui d'une source à la fois.
    "releves": (TOUS_LES_RELEVES, "Tous les relevés"),
}
ZONES = ["Nordqx", "Sudqx", "Estqx", "Ouestqx"]
MONTANTS_PAR_ZONE = ["3674439", "3201189", "2422991"]
MONTANTS_PAR_ZONE_REFAITS = ["17674445", "17201195", "16422997"]
MONTANTS_MENSUELS = ["5935285", "6204279"]

SOLDES = {"debut": "2026-01-20", "titre": "Soldes qzx", "description": "Tout le catalogue."}
PANNE = {"debut": "2026-03-12", "titre": "panne de paiement", "description": "Prestataire coupé."}

DIT_LE_RECALCUL = re.compile(r"recalcul|refait|relanc|à nouveau", re.IGNORECASE)


# --- Projet et conversation ----------------------------------------------------------------------


class Projet115:
    """Un projet construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path, id_projet: str | None = None) -> None:
        self.racine = racine
        self.id = id_projet or projets.creer_projet(racine, "Essai")["id"]

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, table: str, colonnes: Sequence[str], lignes: Sequence[Sequence[Any]]) -> None:
        f = io.StringIO()
        csv.writer(f).writerows([colonnes, *lignes])
        projets.ajouter_source(self.racine, self.id, f"{table}.csv", f.getvalue().encode("utf-8"))

    def interroger(self, id_analyse: str, sql: str, description: str = "Montant") -> None:
        """Une analyse calculée dans une autre conversation."""
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte

    def marquer_sensible(self, nom: str) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, "ventes")
        for colonne in contrat["colonnes"]:
            colonne["sensible"] = colonne["nom"] == nom
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat)

    def archiver(self, table: str, archive: bool = True) -> None:
        demande = {"action": "etat_source", "projet": self.id, "table": table, "archive": archive}
        sortie = build_graphe_projet(self.racine).invoke(demande)  # type: ignore[arg-type]
        assert sortie["ok"] is True, sortie

    def fichier(self, id_analyse: str, extension: str = "csv") -> Path:
        return self.dossier / "analyses" / f"{id_analyse}.{extension}"

    def analyses(self) -> dict[str, tuple[bytes, int]]:
        """Contenu et date de chaque fichier d'analyse : la date range la liste donnée à l'agent."""
        dossier = self.dossier / "analyses"
        return {f.name: (f.read_bytes(), f.stat().st_mtime_ns) for f in dossier.iterdir()}


@pytest.fixture(scope="module")
def base_figee(tmp_path_factory: pytest.TempPathFactory) -> Projet115:
    p = Projet115(tmp_path_factory.mktemp("base115") / "donnees")
    p.deposer("ventes", VENTES, LIGNES)
    p.deposer("releves", ("code", "valeur"), RELEVES)
    for id_analyse, (sql, description) in ANALYSES.items():
        p.interroger(id_analyse, sql, description)
    return p


@pytest.fixture
def p(base_figee: Projet115, tmp_path: Path) -> Projet115:
    racine = tmp_path / "donnees"
    shutil.copytree(base_figee.racine, racine)
    return Projet115(racine, id_projet=base_figee.id)


Appel = tuple[str, dict[str, Any]]


def relire(analyse: str) -> Appel:
    return "relire", {"analyse": analyse}


def interroger(id_analyse: str, sql: str) -> Appel:
    return "interroger", {"sql": sql, "id": id_analyse, "description": "Montant"}


def afficher(analyse: str) -> Appel:
    return "afficher", {"analyse": analyse}


def composer_tableau(analyse: str) -> Appel:
    vignette = {"analyse": analyse, "titre": "Montant"}
    onglets = [{"titre": "Suivi", "vignettes": [vignette]}]
    return "composer_tableau_de_bord", {"titre": "Suivi", "onglets": onglets}


def message(**appels: Appel) -> AIMessage:
    """Une réponse du modèle qui fait ces appels, dans l'ordre : `message(r1=relire("mensuel"))`."""
    return AIMessage(
        content="",
        tool_calls=[
            {"name": nom, "args": args, "id": id_appel, "type": "tool_call"}
            for id_appel, (nom, args) in appels.items()
        ],
    )


def fil(nom: str = "fil-115") -> Any:
    return {"configurable": {"thread_id": nom}}


def entree(p: Projet115, texte: str = "Où en sont les montants ?", **etat: Any) -> Any:
    """Une demande. Le fil n'a rien calculé : toute analyse vient d'une autre conversation."""
    return {"messages": [HumanMessage(content=texte)], "projet": p.id, **etat}


Converser = Callable[..., dict[str, Any]]


@pytest.fixture
def converser(p: Projet115, faux_modele: Any) -> Converser:
    """`converser(message(...), message(...), fin="...")` : le faux modèle fait ces appels puis
    conclut ; rend l'état final. Les conversations d'un test (`nom`) partagent leur point de reprise."""
    reprise = InMemorySaver()

    def mener(
        *messages: AIMessage, nom: str = "fil-115", fin: str = "Voici.", **etat: Any
    ) -> dict[str, Any]:
        modele = faux_modele(*messages, AIMessage(content=fin))
        agent = build_agent(modele, reprise, racine=p.racine)
        return agent.invoke(entree(p, **etat), fil(nom))

    return mener


def retour(etat: dict[str, Any], id_appel: str = "r1") -> ToolMessage:
    (trouve,) = [
        m for m in etat["messages"] if isinstance(m, ToolMessage) and m.tool_call_id == id_appel
    ]
    return trouve


def reussite(etat: dict[str, Any], id_appel: str = "r1") -> str:
    outil = retour(etat, id_appel)
    assert outil.status == "success", outil.content
    return str(outil.content)


def refus(etat: dict[str, Any], id_appel: str = "r1") -> str:
    """Le texte d'un refus, jamais celui de LangGraph pour un outil qui n'existe pas."""
    outil = retour(etat, id_appel)
    assert outil.status == "error", outil.content
    assert "not a valid tool" not in str(outil.content)
    return str(outil.content)


def refus_de_l_outil(etat: dict[str, Any], id_appel: str = "r1") -> str:
    texte = refus(etat, id_appel)
    assert texte.startswith("Refusé"), texte
    return texte


def presents(donnees: Any, valeurs: Sequence[str]) -> list[str]:
    """Celles de `valeurs` que `donnees` contient, un nombre écrit par milliers compris."""
    texte = json.dumps(donnees, ensure_ascii=False, default=str)
    texte = re.sub(r"(?<=\d)\s(?=\d{3})", "", texte)
    return [v for v in valeurs if v in texte]


# --- Relire --------------------------------------------------------------------------------------


def test_une_analyse_d_une_autre_conversation_se_relit_sans_rien_recalculer(
    p: Projet115, converser: Converser
) -> None:
    # Bug attrapé : `relire` relance la requête à chaque fois (fichiers réécrits, date d'aujourd'hui),
    # oublie la description ou les filtres, ou ne pose pas l'analyse dans l'état du fil.
    fiche = p.fichier("par-zone", "json")
    meta = {**json.loads(fiche.read_text("utf-8")), "calculee_le": "2026-03-04T12:00:00+00:00"}
    fiche.write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
    avant = p.analyses()

    etat = converser(message(r1=relire("par-zone")))

    texte = reussite(etat)
    assert presents(texte, MONTANTS_PAR_ZONE) == MONTANTS_PAR_ZONE
    assert re.search(r"2026-03-04|04/03/2026|\b4 mars 2026", texte), texte
    assert "Montant par zone, dont Nordqx" in texte
    assert "Ouestqx" in texte  # la zone écartée ne se lit que dans les filtres
    assert not DIT_LE_RECALCUL.search(texte)
    assert etat["analyses_du_fil"] == ["par-zone"]
    assert p.analyses() == avant


def test_la_description_et_les_filtres_precedent_l_apercu_relu(converser: Converser) -> None:
    # Bug attrapé : l'agent lit les chiffres avant de savoir ce qu'ils mesurent et ce qui est écarté.
    texte = reussite(converser(message(r1=relire("par-zone"))))

    avant_les_chiffres = texte.split("3674439", 1)[0]
    assert "Montant par zone, dont Nordqx" in avant_les_chiffres
    assert "Ouestqx" in avant_les_chiffres


@pytest.mark.parametrize(
    ("reglage", "valeur"),
    [("MAX_LIGNES_APERCU", 7), ("MAX_CARACTERES_APERCU", 300)],
    ids=["lignes", "caracteres"],
)
def test_l_apercu_relu_ne_depasse_pas_celui_d_interroger(
    converser: Converser, monkeypatch: pytest.MonkeyPatch, reglage: str, valeur: int
) -> None:
    # Bug attrapé : les 200 lignes de l'analyse envoyées au modèle, ou un seul des deux plafonds.
    monkeypatch.setattr(config, reglage, valeur)

    etat = converser(message(c1=interroger("temoin", TOUS_LES_RELEVES), r1=relire("releves")))

    lus, temoin = (re.findall(r"releve-\d{3}", reussite(etat, i)) for i in ("r1", "c1"))
    if reglage == "MAX_LIGNES_APERCU":
        assert lus == temoin == [code for code, _ in RELEVES[:valeur]]
    else:
        # La spec ne dit pas si la date et la description comptent dans le plafond : pas d'égalité.
        assert lus and lus == temoin[: len(lus)]
        assert len(temoin) < config.MAX_LIGNES_APERCU


def test_avertissements_evenements_et_graphiques_suivent_l_apercu_comme_apres_une_requete(
    p: Projet115, converser: Converser
) -> None:
    # Bug attrapé : la relecture rend un tableau nu ; l'agent ne sait plus qu'il manque des valeurs, et
    # l'interface, qui lit `avertissements_outils`, montre l'étape sans son avertissement.
    evenements.definir(p.racine, p.id, [SOLDES])
    trouees = [(jour, zone, "" if zone == "Sudqx" else montant) for jour, zone, montant in LIGNES]
    p.deposer("ventes", VENTES, trouees)
    fait = converser(message(c1=interroger("par-mois", MENSUEL)), nom="ailleurs")
    attendus = fait["avertissements_outils"]["c1"]
    assert attendus
    assert "Soldes qzx" in reussite(fait, "c1")

    etat = converser(message(r1=relire("par-mois")))

    texte = reussite(etat)
    assert etat["avertissements_outils"]["r1"] == attendus
    assert "Soldes qzx" in texte
    (graphiques,) = [
        ligne
        for ligne in reussite(fait, "c1").splitlines()
        if ligne.startswith("Graphiques possibles")
    ]
    assert graphiques in texte.splitlines()


@pytest.mark.parametrize("redeposee", [False, True], ids=["a-jour", "perimee"])
def test_une_colonne_devenue_sensible_apres_le_calcul_est_masquee_a_la_relecture(
    p: Projet115, converser: Converser, redeposee: bool
) -> None:
    # Bug attrapé : le CSV du jour du calcul rendu tel quel ; une zone laissée dans la description, dans
    # les filtres ou dans le SQL joint au message ; après un redépôt, l'ancienne valeur citée par la
    # description n'est plus dans la source et revient en clair.
    p.marquer_sensible("zone")
    if redeposee:
        p.deposer("ventes", VENTES, LIGNES_REFAITES)

    etat = converser(message(r1=relire("par-zone")))

    reussite(etat)
    rendu = retour(etat).model_dump()
    montants = MONTANTS_PAR_ZONE_REFAITS if redeposee else MONTANTS_PAR_ZONE
    assert presents(rendu, montants) == montants
    assert presents(rendu, [*ZONES, *(zone.replace("qx", "wk") for zone in ZONES)]) == []


def test_une_analyse_perimee_est_recalculee_sous_le_meme_id_et_la_reponse_le_dit(
    p: Projet115, converser: Converser
) -> None:
    # Bug attrapé : des chiffres que la source ne dit plus, un refus qui demande à l'agent de relancer
    # une requête qu'il ne voit pas, ou un recalcul rangé sous un autre id ou passé sous silence.
    p.deposer("ventes", VENTES, LIGNES_REFAITES)
    fichiers = set(p.analyses())
    sql = json.loads(p.fichier("par-zone", "json").read_text("utf-8"))["sql"]
    assert "par-zone" in requetes.perimees(p.dossier)

    etat = converser(message(r1=relire("par-zone")))

    texte = reussite(etat)
    assert presents(texte, MONTANTS_PAR_ZONE_REFAITS) == MONTANTS_PAR_ZONE_REFAITS
    assert presents(texte, MONTANTS_PAR_ZONE) == []
    assert DIT_LE_RECALCUL.search(texte), texte
    # Un recalcul dit aussi ce qu'il mesure et ce qu'il écarte : ce fil n'a pas vu la requête.
    assert "Montant par zone" in texte
    assert "Ouestqx" in texte
    assert set(p.analyses()) == fichiers
    assert json.loads(p.fichier("par-zone", "json").read_text("utf-8"))["sql"] == sql
    assert "par-zone" not in requetes.perimees(p.dossier)
    assert etat["analyses_du_fil"] == ["par-zone"]


# --- Refus de `relire` ---------------------------------------------------------------------------


def test_un_recalcul_qui_echoue_est_refuse_sans_citer_la_requete(
    p: Projet115, converser: Converser
) -> None:
    # Bug attrapé : l'ancien résultat rendu comme s'il était à jour, et l'analyse prouve des chiffres
    # dépassés ; ou l'erreur de DuckDB, qui cite la constante d'un SQL que ce fil n'a pas écrit.
    p.interroger("nord", "SELECT sum(montant) AS m FROM ventes WHERE zone = 'Nordqx'")
    p.deposer("ventes", ("jour", "secteur", "montant"), LIGNES_REFAITES)
    brute = requetes.interroger(
        p.racine, p.id, "SELECT sum(montant) AS m FROM ventes WHERE zone = 'Nordqx'", "t", "M"
    )
    assert "Nordqx" in brute.texte  # l'erreur brute la montrerait

    etat = converser(message(r1=relire("nord")))

    texte = refus_de_l_outil(etat)
    assert "nord" in texte
    assert "interroger" in texte
    assert "Nordqx" not in texte
    assert not etat.get("analyses_du_fil")


def test_une_analyse_d_une_source_archivee_ne_se_relit_qu_apres_desarchivage(
    p: Projet115, converser: Converser
) -> None:
    # Bug attrapé : `relire` rend ce que `interroger` refuse, et l'archive ne retire rien à l'agent.
    p.archiver("ventes")

    texte = refus_de_l_outil(converser(message(r1=relire("par-zone")), nom="archivee"))
    assert "ventes" in texte
    assert "archivée" in texte
    assert presents(texte, MONTANTS_PAR_ZONE) == []

    p.archiver("ventes", archive=False)
    assert presents(
        reussite(converser(message(r1=relire("par-zone")), nom="rendue")), MONTANTS_PAR_ZONE
    )


@pytest.mark.parametrize("redeposee", [False, True], ids=["a-jour", "perimee"])
def test_un_nom_de_colonne_devenu_sensible_est_masque_a_la_relecture_et_une_fois_elague(
    p: Projet115, converser: Converser, redeposee: bool
) -> None:
    # Bug attrapé : seules les cellules sont masquées ; une colonne nommée d'après une valeur la dit,
    # tout de suite, après un recalcul, ou dans la ligne qui remplace l'aperçu élagué.
    # `repere` : la même valeur, recopiée par la requête dans une cellule.
    p.interroger(
        "pivot",
        "SELECT sum(montant) FILTER (WHERE zone = 'Nordqx') AS \"Nordqx\", 'Nordqx' AS repere, "
        "count(*) AS n FROM ventes",
    )
    p.marquer_sensible("zone")
    if not redeposee:
        assert presents(compaction.ligne_elaguee(p.dossier, "pivot"), ZONES) == []
    else:
        p.deposer("ventes", VENTES, LIGNES_REFAITES)

    etat = converser(message(r1=relire("pivot")))

    assert presents(reussite(etat), ZONES) == []


def test_une_decomposition_relue_puis_refaite_par_pourquoi_s_affiche_toujours(
    p: Projet115, converser: Converser
) -> None:
    # Bug attrapé : `/pourquoi` réécrit l'analyse sans appel d'outil ; comparée à sa relecture, elle
    # passait pour refaite par une autre conversation, et `interroger` refuse ses ids.
    decomposition.decomposer(p.racine, p.id, "montant", "2026-01", "2026-02", dimensions=["zone"])
    (id_analyse,) = [f.stem for f in (p.dossier / "analyses").glob("pourquoi-*.csv")]
    reussite(converser(message(r1=relire(id_analyse))))
    decomposition.decomposer(p.racine, p.id, "montant", "2026-02", "2026-01", dimensions=["zone"])

    etat = converser(message(v1=afficher(id_analyse)))

    reussite(etat, "v1")


def test_le_detail_du_tour_garde_les_avertissements_d_une_analyse_relue(
    p: Projet115, converser: Converser
) -> None:
    # Bug attrapé : l'étape montre une réserve, et le détail du tour dit qu'il n'y en a aucune.
    p.interroger("constante", "SELECT 1 AS ok, sum(montant) AS montant FROM ventes")
    meta = json.loads(p.fichier("constante", "json").read_text("utf-8"))
    codes = [a["code"] for a in meta["avertissements"]]
    assert codes

    etat = converser(message(r1=relire("constante")))

    (outil,) = etat["detail_du_tour"]["appels"]["outils"]
    assert outil["nom"] == "relire"
    assert [a["code"] for a in outil["avertissements"]] == codes


@pytest.mark.parametrize(
    ("analyse", "dit"),
    [
        # Celui-ci mène à une vraie analyse. L'agent doit donner un id, pas un chemin.
        pytest.param("../analyses/mensuel", {"id", "relire"}, id="id-invalide"),
        pytest.param("jamais-calculee", {"jamais", "calculee", "interroger"}, id="inconnue"),
        pytest.param("mensuel", {"mensuel", "interroger"}, id="illisible"),
    ],
)
def test_une_analyse_que_l_on_ne_peut_pas_lire_est_refusee_avec_la_marche_a_suivre(
    p: Projet115, converser: Converser, analyse: str, dit: set[str]
) -> None:
    # Bug attrapé : l'id collé à un chemin sans contrôle, l'erreur du système ou de décodage qui arrête
    # le tour ou montre un chemin du poste, ou un refus qui ne dit pas quoi faire.
    if analyse in ANALYSES:
        p.fichier(analyse).write_bytes(b"mois,montant\n\xff\xfe\x80\x81,1\n")

    etat = converser(message(r1=relire(analyse)))

    texte = refus_de_l_outil(etat)
    assert dit <= set(re.findall(r"\w+", texte)), texte
    assert str(p.racine) not in texte
    assert not etat.get("analyses_du_fil")
    assert etat["messages"][-1].content == "Voici."


def test_une_decomposition_se_relit_tant_qu_elle_est_a_jour_puis_renvoie_a_pourquoi(
    p: Projet115, converser: Converser
) -> None:
    # Bug attrapé : une décomposition n'a pas de requête à relancer ; ses anciens effets rendus après un
    # redépôt, ou son SQL de façade relancé. À l'inverse, toute décomposition refusée.
    decomposition.decomposer(p.racine, p.id, "montant", "2026-01", "2026-02", dimensions=["zone"])
    (id_analyse,) = [f.stem for f in (p.dossier / "analyses").glob("pourquoi-*.csv")]
    assert "Nordqx" in reussite(converser(message(r1=relire(id_analyse)), nom="avant"))
    p.deposer("ventes", VENTES, LIGNES_REFAITES)
    assert id_analyse in requetes.perimees(p.dossier)

    etat = converser(message(r1=relire(id_analyse)))

    texte = refus_de_l_outil(etat)
    assert id_analyse in texte
    assert "/pourquoi" in texte
    assert not etat.get("analyses_du_fil")


@pytest.mark.parametrize("ordre", [("c1", "r1"), ("r1", "c1")], ids=["apres", "avant"])
def test_une_analyse_recalculee_dans_le_meme_message_ne_se_relit_pas(
    converser: Converser, ordre: tuple[str, str]
) -> None:
    # Bug attrapé : les deux outils tournent en même temps ; l'agent lit l'ancien résultat, ou le
    # nouveau avec l'ancienne description. Relire une autre analyse à côté ne gêne pas.
    appels = {"c1": interroger("par-zone", MENSUEL), "r1": relire("par-zone")}

    etat = converser(message(**{i: appels[i] for i in ordre}, r2=relire("mensuel")))

    reussite(etat, "c1")
    reussite(etat, "r2")
    assert "par-zone" in refus_de_l_outil(etat, "r1")


# --- Ce qu'une relecture permet ------------------------------------------------------------------


@pytest.mark.parametrize(("relue", "attendu"), [(True, "retrouve"), (False, "absent")])
def test_une_analyse_relue_prouve_les_chiffres_de_la_reponse(
    converser: Converser, relue: bool, attendu: str
) -> None:
    # Bug attrapé : le nombre juste souligné « ne vient d'aucune analyse », faute d'entrer dans
    # `analyses_du_fil` ; ou, à l'inverse, toutes les analyses du projet qui prouvent.
    appels = [message(r1=relire("par-zone"))] if relue else []

    etat = converser(*appels, fin="Estqx fait 3 674 439.")

    (nombre,) = etat["chiffres_du_tour"]["nombres"]
    assert nombre["etat"] == attendu
    assert [c["analyse"] for c in nombre["cellules"]] == (["par-zone"] if relue else [])


@pytest.mark.parametrize("outil", [afficher, composer_tableau], ids=["afficher", "tableau"])
@pytest.mark.parametrize(
    ("refaite", "statut"),
    [
        pytest.param(None, "success", id="telle-quelle"),
        pytest.param(PAR_ZONE, "success", id="refaite-pareil"),
        pytest.param(MENSUEL, "error", id="refaite-autrement"),
    ],
)
def test_une_analyse_relue_se_montre_sauf_si_une_autre_conversation_l_a_refaite_autrement(
    converser: Converser, outil: Callable[[str], Appel], refaite: str | None, statut: str
) -> None:
    # Bug attrapé : la relecture ne vaut pas calcul, et l'agent doit relancer la requête pour montrer
    # un graphique ; ou rien n'est gardé de la requête relue, et il commente ses chiffres au-dessus du
    # graphique d'une autre conversation.
    reussite(converser(message(r1=relire("par-zone")), nom="a"))
    if refaite:
        reussite(converser(message(c1=interroger("par-zone", refaite)), nom="b"), "c1")

    etat = converser(message(v1=outil("par-zone")), nom="a")

    assert retour(etat, "v1").status == statut, retour(etat, "v1").content


@pytest.mark.parametrize("d_abord", ["relue", "calculee"])
def test_relire_a_nouveau_une_analyse_refaite_ailleurs_permet_de_la_montrer(
    converser: Converser, d_abord: str
) -> None:
    # Bug attrapé : la première requête du fil fait foi pour toujours ; le refus d'`afficher` devient une
    # impasse, même quand l'agent vient de lire le résultat du moment.
    premier = relire("par-zone") if d_abord == "relue" else interroger("par-zone", PAR_ZONE)
    reussite(converser(message(x1=premier), nom="a"), "x1")
    reussite(converser(message(c1=interroger("par-zone", MENSUEL)), nom="b"), "c1")

    etat = converser(message(r2=relire("par-zone")), message(v1=afficher("par-zone")), nom="a")

    assert presents(reussite(etat, "r2"), MONTANTS_MENSUELS) == MONTANTS_MENSUELS
    reussite(etat, "v1")


# --- Les refus qui renvoient à `relire` ----------------------------------------------------------


def test_afficher_une_analyse_ni_calculee_ni_relue_dit_de_la_relire(converser: Converser) -> None:
    # Bug attrapé : le refus demande de relancer la requête, que l'agent ne voit pas en entier.
    texte = refus(converser(message(v1=afficher("par-zone"))), "v1")

    assert "par-zone" in texte
    assert re.search(r"\brelire\b", texte)


@pytest.mark.parametrize(
    ("sql", "sensible"),
    [
        pytest.param('SELECT * FROM "par-zone"', False, id="tirets"),
        pytest.param("SELECT * FROM par_zone", False, id="tirets-bas"),
        pytest.param(
            'SELECT v.jour, a.montant FROM ventes v JOIN "par-zone" a USING (zone)',
            False,
            id="croisee-avec-une-source",
        ),
        # L'erreur de DuckDB est tue dans un projet qui a une colonne sensible.
        pytest.param('SELECT * FROM "par-zone"', True, id="projet-sensible"),
    ],
)
def test_interroger_une_analyse_comme_une_table_dit_de_la_relire(
    p: Projet115, converser: Converser, sql: str, sensible: bool
) -> None:
    # Bug attrapé (20 des 29 erreurs SQL relevées) : « Did you mean "pg_constraint"? » envoie l'agent
    # chercher une table qui n'existe pas.
    if sensible:
        p.marquer_sensible("zone")

    texte = refus_de_l_outil(converser(message(c1=interroger("essai", sql))), "c1")

    assert "par-zone" in texte
    assert re.search(r"\brelire\b", texte)
    assert "source" in texte  # pour filtrer ou croiser
    assert "Did you mean" not in texte


@pytest.mark.parametrize(
    ("sql", "valeurs"),
    [
        pytest.param(
            f'WITH "par-zone" AS ({MENSUEL}) SELECT * FROM "par-zone"',
            MONTANTS_MENSUELS,
            id="with-tirets",
        ),
        pytest.param(
            f"WITH par_zone AS ({MENSUEL}) SELECT * FROM par_zone",
            MONTANTS_MENSUELS,
            id="with-tirets-bas",
        ),
        pytest.param("SELECT max(valeur) AS haut FROM releves", ["3001393"], id="source-homonyme"),
    ],
)
def test_un_with_ou_une_source_du_meme_nom_qu_une_analyse_s_interroge_toujours(
    converser: Converser, sql: str, valeurs: list[str]
) -> None:
    # Bug attrapé : le nom cherché dans le texte du SQL avant de l'exécuter ; une requête juste refusée.
    texte = reussite(converser(message(c1=interroger("essai", sql))), "c1")

    assert presents(texte, valeurs) == valeurs


@pytest.mark.parametrize("sensible", [False, True], ids=["ordinaire", "projet-sensible"])
def test_interroger_une_table_inconnue_donne_les_tables_actives_du_projet(
    p: Projet115, converser: Converser, sensible: bool
) -> None:
    # Bug attrapé : la suggestion de DuckDB, prise dans ses tables internes ; ou la liste des fichiers
    # du dossier, source archivée comprise.
    p.deposer("inventaire_qzx", ("code", "reste"), [("a", 1), ("b", 2)])
    p.archiver("inventaire_qzx")
    if sensible:
        p.marquer_sensible("zone")

    # DuckDB propose ici « sqlite_temp_master ».
    texte = refus_de_l_outil(
        converser(message(c1=interroger("essai", "SELECT * FROM clientele_qzy"))), "c1"
    )

    assert {"ventes", "releves"} <= set(re.findall(r"\w+", texte)), texte
    assert "inventaire_qzx" not in texte
    assert "Did you mean" not in texte


@pytest.mark.parametrize(
    ("sql", "dit", "tait"),
    [
        # Le catalogue de DuckDB est vide pour le modèle : « aucune ligne » le faisait chercher encore.
        ("SELECT table_name FROM information_schema.tables", "Tables du projet", "aucune ligne"),
        ("SELECT table_name FROM duckdb_tables()", "Tables du projet", "aucune ligne"),
        # Une requête récursive juste et vide n'est pas une table inconnue.
        (
            "WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM t WHERE n < 3) "
            "SELECT n FROM t WHERE n > 9",
            "aucune ligne",
            "source du projet",
        ),
        # Un WITH dans le désordre : l'erreur nomme `b`, que la requête définit elle-même.
        (
            "WITH a AS (SELECT * FROM b), b AS (SELECT * FROM ventes) SELECT * FROM a",
            "Table with name b",
            "source du projet",
        ),
    ],
    ids=["information-schema", "duckdb-tables", "recursive-vide", "with-dans-le-desordre"],
)
def test_un_refus_ne_parle_de_table_inconnue_que_si_c_en_est_une(
    converser: Converser, sql: str, dit: str, tait: str
) -> None:
    texte = refus(converser(message(c1=interroger("essai", sql))), "c1")

    assert dit in texte
    assert tait not in texte


# --- Règles qui suivent `interroger` -------------------------------------------------------------


@pytest.mark.parametrize(
    ("outils", "statut"),
    [
        pytest.param(["interroger"], "success", id="qui-interroge"),
        pytest.param(["composer_support"], "error", id="qui-n-interroge-pas"),
    ],
)
def test_un_agent_de_l_utilisateur_relit_si_et_seulement_s_il_peut_interroger(
    p: Projet115, converser: Converser, outils: list[str], statut: str
) -> None:
    # Bug attrapé : `relire` retiré à un agent enregistré avant la spec (sa liste ne le nomme pas), offert
    # au modèle puis refusé à l'exécution, ou donné à tous les agents.
    skill = p.dossier / "skills" / "methode.md"
    skill.parent.mkdir(exist_ok=True)
    skill.write_text("---\nname: methode\ndescription: Méthode.\n---\nConsigne.\n", "utf-8")
    agents.definir(p.racine, "projet", p.id, "sobre", "Agent de test.", "methode", outils)
    permis = agents.outils_permis(agents.lire(p.racine, p.id, "sobre"))
    assert ("relire" in permis) == (statut == "success")

    etat = converser(message(r1=relire("par-zone")), agent_utilisateur="sobre")

    assert retour(etat).status == statut, retour(etat).content


def test_un_enregistrement_apres_une_relecture_dans_le_tour_demande_une_carte(
    p: Projet115, faux_modele: Any
) -> None:
    # Bug attrapé : une cellule piégée, relue par l'agent, dicte un événement écrit sans être vu.
    modele = faux_modele(
        message(r1=relire("par-zone")),
        message(e1=("enregistrer", {"objet": "evenement", "contenu": PANNE})),
        "Noté.",
    )
    agent = build_agent(modele, InMemorySaver(), racine=p.racine)

    agent.invoke(entree(p, "Le 12 mars, panne de paiement."), fil())

    etat = agent.get_state(fil())
    reussite(etat.values)
    (interruption,) = etat.interrupts
    assert [a["name"] for a in interruption.value["action_requests"]] == ["enregistrer"]
    assert evenements.lire(p.racine, p.id) == []


def test_un_apercu_relu_s_elague_et_sa_ligne_nomme_l_analyse_relue(
    p: Projet115, faux_modele: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : seuls les aperçus d'`interroger` s'élaguent, et une longue conversation garde tous
    # les tableaux relus ; ou la ligne cherche l'id dans `id`, que `relire` n'a pas.
    monkeypatch.setattr(config, "SEUIL_ELAGAGE_TOKENS", 1)
    monkeypatch.setattr(config, "GARDER_APERCUS", 1)
    monkeypatch.setattr(config, "PALIER_ELAGAGE", 1)
    modele = faux_modele(
        message(r1=relire("par-zone")),
        "Un.",
        message(c1=interroger("autre-calcul", MENSUEL)),
        "Deux.",
        "Trois.",
    )
    agent = build_agent(modele, InMemorySaver(), racine=p.racine)

    for texte in ("Par zone ?", "Par mois ?"):
        agent.invoke(entree(p, texte), fil())
    etat = agent.invoke(entree(p, "Et donc ?"), fil())

    reussite(etat)
    assert etat["elagues"] == ["r1"]
    envoyes = {m.tool_call_id: m.content for m in modele.recus[-1] if isinstance(m, ToolMessage)}
    assert "par-zone" in envoyes["r1"]
    assert "autre-calcul" not in envoyes["r1"]
    assert presents(envoyes["r1"], MONTANTS_PAR_ZONE) == []
    assert presents(envoyes["c1"], MONTANTS_MENSUELS) == MONTANTS_MENSUELS
