"""Spec 85 (le moteur choisit la mise en scène) : schéma réduit de `composer_support`, gabarits
déduits du contenu, synthèse construite ou envoyée au niveau du support, forme lue dans les mots de
l'utilisateur, refus groupé, encadrés, années et points, versions d'avant, contexte fixe.

Par `supports.composer`, `lire_support`, `automatisations` et l'agent de `build_agent` (faux
modèle, faux Jev). Ni réseau ni clé.

Formes que la spec ne fixe pas et que ces tests fixent :
- la demande passée à `supports.composer` porte `synthese` au premier niveau, comme `titre`
  (mêmes noms que les arguments de `composer_support`) ;
- les demandes de ces tests n'envoient pas `polarite` : la spec la retire du schéma ;
- l'origine d'un gabarit se lit dans `rejeu.json`, `origines_gabarits[<chemin>]`, pour chaque
  diapositive de contenu ;
- la synthèse construite se trouve par son gabarit (`synthese`), pas par son chemin ;
- le journal d'un refus (`refus_support`) porte la liste des familles sous `familles` ;
- la forme demandée par l'utilisateur et la forme retenue sont nommées sur une même ligne du
  retour de l'outil (`anneau` ou `camembert`, puis le nom de la composition retenue) ;
- une ligne `ENCADRES_RETIRES` porte le chemin `<chemin de la diapositive>.encadres` ; une ligne
  `TRANSFORMATION_IGNOREE` dit la raison avec le mot « dimension » (top_n sans dimension texte) et
  les transformations possibles après le mot « possibles ».
"""

import copy
import csv
import io
import json
import re
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_typesafe import ChoiceAnswer, ClassifierResponse
from langgraph.checkpoint.memory import InMemorySaver

from constat import automatisations, config, contrats, projets, requetes, supports
from constat.graph import build_agent
from constat.prompts import SYSTEM_PROMPT
from constat.tools import creer_outils

GABARITS = ("synthese", "chiffre_heros", "preuve", "comparaison", "recommandation")
STRUCTURE = ("couverture", "sommaire", "intercalaire", "conclusion")
PLAFOND_CONTEXTE_FIXE = 10_800  # décision 0041 (spec 115)
PLAFOND_CONTEXTE_FIXE_MESURE = 11_600  # mesure compilée active (décision 0041, spec 115)
MOTEUR = "gabarits et graphiques sont choisis par le moteur"
LIGNE_ZERO = "ligne commence à 1 : ligne 0 n'existe pas"
COLONNES = ("zone_qzx", "ville_qzx", "mois_qzx", "montant_qzx", "taux_qzx", "marge_qzx")
# Séparateur de milliers qu'un refus peut écrire : espace, insécable ou fine insécable.
BLANC = "[ " + chr(0xA0) + chr(0x202F) + "]?"

# (zone, ville, mois, montant, taux, marge). Montant par zone : Nordqx 3200, Sudqx 2422, Estqx
# 1673 (total 7295). Par mois : 1748, 1893, 1565, 2089. Nordqx par mois : 772, 824, 711, 893.
# Marge par zone (rendue sensible dans `ps`) : Nordqx 344, Sudqx 392, Estqx 440.
LIGNES: list[tuple[str, str, str, int, float, int]] = [
    ("Nordqx", "Vaqx", "2026-01", 410, 10, 40),
    ("Nordqx", "Vaqx", "2026-02", 436, 10.5, 41),
    ("Nordqx", "Vaqx", "2026-03", 385, 11, 42),
    ("Nordqx", "Vaqx", "2026-04", 476, 11.5, 43),
    ("Nordqx", "Vbqx", "2026-01", 362, 11, 43),
    ("Nordqx", "Vbqx", "2026-02", 388, 11.5, 44),
    ("Nordqx", "Vbqx", "2026-03", 326, 12, 45),
    ("Nordqx", "Vbqx", "2026-04", 417, 12.5, 46),
    ("Sudqx", "Vcqx", "2026-01", 308, 12, 46),
    ("Sudqx", "Vcqx", "2026-02", 334, 12.5, 47),
    ("Sudqx", "Vcqx", "2026-03", 283, 13, 48),
    ("Sudqx", "Vcqx", "2026-04", 363, 13.5, 49),
    ("Sudqx", "Vdqx", "2026-01", 275, 13, 49),
    ("Sudqx", "Vdqx", "2026-02", 290, 13.5, 50),
    ("Sudqx", "Vdqx", "2026-03", 239, 14, 51),
    ("Sudqx", "Vdqx", "2026-04", 330, 14.5, 52),
    ("Estqx", "Veqx", "2026-01", 221, 14, 52),
    ("Estqx", "Veqx", "2026-02", 247, 14.5, 53),
    ("Estqx", "Veqx", "2026-03", 185, 15, 54),
    ("Estqx", "Veqx", "2026-04", 276, 15.5, 55),
    ("Estqx", "Vfqx", "2026-01", 172, 15, 55),
    ("Estqx", "Vfqx", "2026-02", 198, 15.5, 56),
    ("Estqx", "Vfqx", "2026-03", 147, 16, 57),
    ("Estqx", "Vfqx", "2026-04", 227, 16.5, 58),
]

PAR_ZONE = "SELECT zone_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 2 DESC"
ANALYSES = {
    "par-zone": PAR_ZONE,
    "par-ville": (
        "SELECT ville_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 2 DESC"
    ),
    "mensuel": "SELECT mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 1",
    "mensuel-nord": (
        "SELECT mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes "
        "WHERE zone_qzx = 'Nordqx' GROUP BY 1 ORDER BY 1"
    ),
    "taux-mensuel": (
        "SELECT mois_qzx, avg(taux_qzx) AS taux_qzx FROM ventes GROUP BY 1 ORDER BY 1"
    ),
    "total": "SELECT sum(montant_qzx) AS montant_qzx FROM ventes",
    "kpi-total": "SELECT sum(montant_qzx) AS montant_qzx FROM ventes",
}

D0 = "sections[0].diapositives[0]"
D1 = "sections[0].diapositives[1]"
G0 = f"{D0}.graphiques[0]"


# --- Projet ------------------------------------------------------------------------------------


class Projet85:
    """Un projet `ventes` construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path, id_projet: str | None = None) -> None:
        self.racine = racine
        self.id = id_projet or projets.creer_projet(racine, "Ventes")["id"]

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, lignes: Sequence[Sequence[Any]]) -> None:
        f = io.StringIO()
        ecrivain = csv.writer(f)
        ecrivain.writerow(COLONNES)
        ecrivain.writerows(lignes)
        projets.ajouter_source(self.racine, self.id, "ventes.csv", f.getvalue().encode("utf-8"))

    def sensible(self, *noms: str) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, "ventes")
        for colonne in contrat["colonnes"]:
            if colonne["nom"] in noms:
                colonne["sensible"] = True
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat)

    def interroger(self, id_analyse: str, sql: str, description: str | None = None) -> None:
        resultat = requetes.interroger(
            self.racine, self.id, sql, id_analyse, description or f"Analyse {id_analyse}"
        )
        assert resultat.ok, resultat.texte

    def composer(self, demande: dict[str, Any], **options: Any) -> Any:
        return supports.composer(self.racine, self.id, copy.deepcopy(demande), **options)

    def publier(self, demande: dict[str, Any], **options: Any) -> dict[str, Any]:
        resultat = self.composer(demande, **options)
        assert resultat.ok is True, resultat.texte
        assert resultat.fiche is not None
        return resultat.fiche

    def version(self, support: str, n: int) -> Path:
        return self.dossier / "supports" / support / f"v{n}"

    def json_de(self, fiche: dict[str, Any], nom: str) -> dict[str, Any]:
        dossier = self.version(fiche["support"], fiche["version"])
        return json.loads((dossier / nom).read_text(encoding="utf-8"))

    def lire(self, fiche: dict[str, Any]) -> dict[str, Any]:
        return supports.lire_support(self.racine, self.id, fiche["support"], fiche["version"])[
            "support"
        ]

    def dernier_support_json(self) -> dict[str, Any]:
        versions = list((self.dossier / "supports").glob("*/v*/support.json"))
        assert versions, "aucune version publiée"
        derniere = max(versions, key=lambda chemin: chemin.stat().st_mtime_ns)
        return json.loads(derniere.read_text(encoding="utf-8"))

    def effacer_supports(self) -> None:
        shutil.rmtree(self.dossier / "supports", ignore_errors=True)
        (self.dossier / "journal.jsonl").unlink(missing_ok=True)

    def rien_de_publie(self) -> bool:
        return list((self.dossier / "supports").glob("*/v*")) == []

    def refus_du_journal(self) -> list[dict[str, Any]]:
        chemin = self.dossier / "journal.jsonl"
        if not chemin.is_file():
            return []
        evenements = map(json.loads, chemin.read_text(encoding="utf-8").splitlines())
        return [e["details"] for e in evenements if e.get("type") == "refus_support"]


def construire(racine: Path) -> Projet85:
    p = Projet85(racine)
    p.deposer(LIGNES)
    for id_analyse, sql in ANALYSES.items():
        p.interroger(id_analyse, sql)
    return p


def copie(source: Projet85, tmp_path: Path) -> Projet85:
    racine = tmp_path / "donnees"
    shutil.copytree(source.racine, racine)
    return Projet85(racine, id_projet=source.id)


@pytest.fixture(scope="module")
def base_fige(tmp_path_factory: pytest.TempPathFactory) -> Projet85:
    return construire(tmp_path_factory.mktemp("base85") / "donnees")


@pytest.fixture
def p(base_fige: Projet85, tmp_path: Path) -> Projet85:
    return copie(base_fige, tmp_path)


@pytest.fixture(scope="module")
def sensible_fige(tmp_path_factory: pytest.TempPathFactory) -> Projet85:
    """`marge_qzx` sensible au contrat, puis la marge par zone (valeurs 344, 392, 440)."""
    p = construire(tmp_path_factory.mktemp("sensible85") / "donnees")
    p.sensible("marge_qzx")
    p.interroger(
        "marge-sensible",
        "SELECT zone_qzx, sum(marge_qzx) AS marge_qzx FROM ventes GROUP BY 1 ORDER BY 1",
    )
    return p


@pytest.fixture
def ps(sensible_fige: Projet85, tmp_path: Path) -> Projet85:
    return copie(sensible_fige, tmp_path)


def diapositive(
    analyse: str | list[str], titre: str = "Les ventes changent", **champs: Any
) -> dict[str, Any]:
    source = {"analyses": analyse} if isinstance(analyse, list) else {"analyse": analyse}
    return {**source, "titre": titre, **champs}


def demande_de(*diapositives: dict[str, Any], **support: Any) -> dict[str, Any]:
    return {
        "titre": "Bilan des zones",
        "sections": [{"titre": "Activité", "diapositives": list(diapositives)}],
        "conclusion": ["Suivre les ventes"],
        **support,
    }


def encadre(
    colonne: str = "montant_qzx", ligne: int | None = 1, analyse: str | None = None
) -> dict[str, Any]:
    sortie: dict[str, Any] = {"colonne": colonne}
    if ligne is not None:
        sortie["ligne"] = ligne
    if analyse is not None:
        sortie["analyse"] = analyse
    return sortie


def par_chemin(support: dict[str, Any], chemin: str) -> dict[str, Any]:
    (d,) = [d for d in support["diapositives"] if d.get("chemin") == chemin]
    return d


def contenu(support: dict[str, Any]) -> list[dict[str, Any]]:
    """Les diapositives lues, sans couverture, sommaire, intercalaires ni conclusion."""
    return [d for d in support["diapositives"] if d.get("gabarit") not in STRUCTURE]


def gabarit_et_origine(p: Projet85, fiche: dict[str, Any], chemin: str) -> tuple[str, Any]:
    d = par_chemin(p.json_de(fiche, "support.json"), chemin)
    origines = p.json_de(fiche, "rejeu.json").get("origines_gabarits") or {}
    return d.get("gabarit", "preuve"), origines.get(chemin)


def nombre(n: int) -> str:
    """Motif d'un entier tel qu'un refus peut l'écrire : 3200, ou groupé par milliers."""
    chiffres = str(n)
    tete = len(chiffres) % 3 or 3
    groupes = [chiffres[:tete], *(chiffres[k : k + 3] for k in range(tete, len(chiffres), 3))]
    return r"(?<![\d,.])" + BLANC.join(groupes) + r"(?![\d]|[,.]\d)"


def cite(texte: str, n: int) -> bool:
    return re.search(nombre(n), texte) is not None


# --- Faux Jev ----------------------------------------------------------------------------------


class ClassifieurGabarit(Runnable[dict, ClassifierResponse]):
    """Faux Jev : une question dont les options sont des gabarits reçoit `gabarit` (sinon la
    première option) ; toute autre question, sa première option."""

    def __init__(self, gabarit: str = "chiffre_heros", confiance: float = 0.9) -> None:
        self.gabarit = gabarit
        self.confiance = confiance
        self.requetes: list[dict[str, Any]] = []

    @staticmethod
    def options(question: Any) -> list[str]:
        criteres = question.get("criteria") if isinstance(question, dict) else question.criteria
        return list(dict(criteres or {}))

    def questions_gabarit(self) -> list[Any]:
        return [
            q
            for r in self.requetes
            for q in dict(r["questions"]).values()
            if self.options(q) and set(self.options(q)) <= set(GABARITS)
        ]

    def invoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        self.requetes.append(input)
        reponses: dict[str, Any] = {}
        for id_question, question in dict(input["questions"]).items():
            options = self.options(question)
            assert options, f"Question inattendue {id_question!r}."
            choix = self.gabarit if self.gabarit in options else options[0]
            reste = (1 - self.confiance) / max(len(options) - 1, 1)
            reponses[id_question] = ChoiceAnswer(
                type="choice",
                choice=choix,
                probabilities={o: self.confiance if o == choix else reste for o in options},
                confidence=self.confiance,
            )
        return ClassifierResponse(model="faux-jev-85", answers=reponses)

    async def ainvoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        return self.invoke(input, config, **kwargs)


# --- Agent ---------------------------------------------------------------------------------------


def echange(
    p: Projet85,
    faux_modele: Any,
    appel_outil: Any,
    messages: Sequence[Any],
    args: dict[str, Any],
) -> ToolMessage:
    """Le faux modèle appelle `composer_support` avec `args` après `messages` ; rend le retour
    de l'outil."""
    modele = faux_modele(appel_outil("composer_support", args), AIMessage(content="Fait."))
    agent = build_agent(modele, InMemorySaver(), racine=p.racine)
    resultat = agent.invoke(
        {"messages": list(messages), "projet": p.id},
        {"configurable": {"thread_id": "fil-85"}},
    )
    (retour,) = [
        m
        for m in resultat["messages"]
        if isinstance(m, ToolMessage) and m.name == "composer_support"
    ]
    return retour


def de_l_utilisateur(texte: str) -> list[Any]:
    return [HumanMessage(content=texte)]


def graphiques_publies(p: Projet85) -> list[dict[str, Any]]:
    return [g for d in p.dernier_support_json()["diapositives"] for g in d.get("graphiques") or []]


def compositions_publiees(p: Projet85) -> list[str]:
    return [str(g["composition"]) for g in graphiques_publies(p)]


# --- Ce que le modèle envoie ---------------------------------------------------------------------


def _proprietes_des_diapositives(schema: Any) -> list[dict[str, Any]]:
    trouvees: list[dict[str, Any]] = []
    if isinstance(schema, dict):
        proprietes = schema.get("properties")
        if isinstance(proprietes, dict) and {"titre", "analyse", "analyses"} <= set(proprietes):
            trouvees.append(proprietes)
        for valeur in schema.values():
            trouvees.extend(_proprietes_des_diapositives(valeur))
    elif isinstance(schema, list):
        for valeur in schema:
            trouvees.extend(_proprietes_des_diapositives(valeur))
    return trouvees


def test_le_schema_de_composer_support_n_a_ni_gabarit_ni_composition_ni_polarite_et_porte_synthese(
    tmp_path: Path,
) -> None:
    # Bug attrapé : un champ laissé au schéma (le modèle continue de nommer une mise en page à
    # l'aveugle), ou la synthèse restée une diapositive au lieu d'un champ du support.
    schemas = [convert_to_openai_tool(o) for o in creer_outils(tmp_path)]
    (composer_support,) = [s for s in schemas if s["function"]["name"] == "composer_support"]

    (proprietes,) = _proprietes_des_diapositives(composer_support)
    assert not {"gabarit", "composition", "polarite"} & set(proprietes), sorted(proprietes)
    assert {"encadres", "points", "mesure", "transformation", "repeter_par"} <= set(proprietes)
    haut = composer_support["function"]["parameters"]["properties"]
    assert {"titre", "sections", "conclusion", "synthese"} <= set(haut)
    synthese = json.dumps(haut["synthese"], ensure_ascii=False)
    assert "encadres" in synthese and "points" in synthese


def test_un_gabarit_et_une_composition_envoyes_sont_ignores_et_le_retour_de_l_outil_le_dit(
    p: Projet85, faux_modele: Any, appel_outil: Any
) -> None:
    # Bug attrapé : un ancien argument refusé (un aller-retour pour rien), appliqué malgré tout
    # (comparaison sur une seule analyse, anneau sur des mois), ou ignoré en silence.
    args = demande_de(
        diapositive(
            "mensuel", titre="Le dernier mois remonte", gabarit="comparaison", composition="anneau"
        )
    )

    retour = echange(p, faux_modele, appel_outil, de_l_utilisateur("Un support."), args)

    assert retour.status == "success", retour.content
    assert MOTEUR in str(retour.content).lower()
    ecrit = par_chemin(p.dernier_support_json(), D0)
    assert ecrit.get("gabarit", "preuve") != "comparaison"
    assert [g["composition"] for g in ecrit["graphiques"]] == ["courbe"]


# --- Le gabarit : déduit du contenu ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("diapo", "attendu", "graphiques"),
    [
        pytest.param(
            diapositive(["mensuel", "mensuel-nord"], titre="Le Nord suit le réseau"),
            "comparaison",
            2,
            id="deux-analyses-comparables",
        ),
        pytest.param(
            diapositive(["par-zone", "mensuel"], titre="Nordqx mène et le mois remonte"),
            "preuve",
            2,
            id="deux-analyses-de-compositions-differentes",
        ),
        pytest.param(
            diapositive(["mensuel", "taux-mensuel"], titre="Le montant et le taux montent"),
            "preuve",
            2,
            id="deux-analyses-d-unites-differentes",
        ),
        pytest.param(
            diapositive(
                "par-zone",
                titre="Deux actions pour le réseau",
                points=["Renforcer Nordqx", "Relancer Estqx"],
                encadres=[encadre(ligne=1), encadre(ligne=3)],
            ),
            "recommandation",
            None,
            id="points-et-autant-d-encadres",
        ),
        pytest.param(
            diapositive("par-zone", titre="Nordqx mène les zones", encadres=[encadre(ligne=1)]),
            "preuve",
            1,
            id="encadre-sans-point",
        ),
        pytest.param(
            diapositive("par-zone", titre="Nordqx mène les zones"), "preuve", 1, id="classement"
        ),
    ],
)
def test_la_table_des_gabarits_deduit_le_gabarit_du_contenu_sans_jev(
    p: Projet85, diapo: dict[str, Any], attendu: str, graphiques: int | None
) -> None:
    # Bug attrapé : une règle de la table dans le mauvais ordre (deux analyses de mesures
    # différentes sur une échelle commune), une recommandation sans actions chiffrées, ou le
    # choix du moteur non écrit dans `rejeu.json`.
    fiche = p.publier(demande_de(diapo))

    assert gabarit_et_origine(p, fiche, D0) == (attendu, "moteur")
    if graphiques is not None:
        assert len(par_chemin(p.json_de(fiche, "support.json"), D0)["graphiques"]) == graphiques


@pytest.mark.parametrize(
    ("jev", "attendu"),
    [
        pytest.param(True, ("chiffre_heros", "jev"), id="jev-choisit-le-heros"),
        pytest.param(False, ("preuve", "moteur"), id="sans-jev-preuve"),
    ],
)
def test_un_total_devient_chiffre_heros_si_jev_le_choisit_et_preuve_sans_jev(
    p: Projet85, monkeypatch: pytest.MonkeyPatch, jev: bool, attendu: tuple[str, str]
) -> None:
    # Bug attrapé : un héros publié sans Jev (la règle tranche à sa place), Jev ignoré en actif,
    # ou une question posée avec d'autres options que héros et preuve.
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)
    classifieur = ClassifieurGabarit("chiffre_heros", 0.9) if jev else None

    fiche = p.publier(
        demande_de(diapositive("total", titre="Le total tient")), classifieur=classifieur
    )

    assert gabarit_et_origine(p, fiche, D0) == attendu
    if classifieur is not None:
        (question,) = classifieur.questions_gabarit()
        assert set(classifieur.options(question)) == {"chiffre_heros", "preuve"}


def test_un_total_avec_un_encadre_reste_une_preuve_sans_question_a_jev(
    p: Projet85, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : Jev consulté (et un héros publié) alors que la table exclut le héros dès
    # qu'un encadré est demandé.
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)
    jev = ClassifieurGabarit("chiffre_heros", 0.95)

    fiche = p.publier(
        demande_de(diapositive("total", titre="Le total tient", encadres=[encadre()])),
        classifieur=jev,
    )

    assert gabarit_et_origine(p, fiche, D0) == ("preuve", "moteur")
    assert jev.questions_gabarit() == []


# --- La synthèse ----------------------------------------------------------------------------------

QUATRE = [
    ("par-zone", "Nordqx mène les zones"),
    ("mensuel", "Le dernier mois remonte"),
    ("total", "Le total tient"),
    ("par-ville", "Vaqx mène les villes"),
]


def _quatre(cles: Sequence[int]) -> dict[str, Any]:
    diapos = [
        diapositive(analyse, titre=titre, **({"cle": True} if k in cles else {}))
        for k, (analyse, titre) in enumerate(QUATRE)
    ]
    return demande_de(*diapos)


def _synthese_lue(p: Projet85, fiche: dict[str, Any]) -> dict[str, Any]:
    lues = contenu(p.lire(fiche))
    assert lues[0]["gabarit"] == "synthese", [d.get("gabarit") for d in lues]
    assert [d["gabarit"] for d in lues].count("synthese") == 1
    return lues[0]


def test_quatre_diapositives_sans_synthese_ouvrent_sur_une_synthese_construite_des_cles(
    p: Projet85,
) -> None:
    # Bug attrapé : aucune synthèse sans demande du modèle (9 supports sur 21 en avaient une),
    # des points qui ne sont pas les titres des diapositives clés, ou des encadrés sur des
    # cellules d'autres analyses (non vérifiées).
    fiche = p.publier(_quatre(cles=(1, 2, 3)))

    synthese = _synthese_lue(p, fiche)
    assert synthese["points"] == [titre for _, titre in QUATRE[1:]]
    encadres = synthese["encadres"]
    assert [e["analyse"] for e in encadres] == ["mensuel", "total", "par-ville"]
    assert [e["valeur"] for e in encadres] == [2089, 7295, 1707]


def test_sans_diapositive_cle_la_synthese_construite_reprend_les_trois_premieres(
    p: Projet85,
) -> None:
    # Bug attrapé : une synthèse vide (aucune clé) ou qui reprend la dernière diapositive.
    fiche = p.publier(_quatre(cles=()))

    synthese = _synthese_lue(p, fiche)
    assert synthese["points"] == [titre for _, titre in QUATRE[:3]]
    assert [e["analyse"] for e in synthese["encadres"]] == ["par-zone", "mensuel", "total"]
    assert [e["valeur"] for e in synthese["encadres"]] == [3200, 2089, 7295]


def test_deux_diapositives_de_contenu_ne_recoivent_pas_de_synthese_construite(
    p: Projet85,
) -> None:
    # Bug attrapé : une synthèse construite sous le seuil de trois diapositives (elle répète
    # les deux titres qui suivent).
    fiche = p.publier(
        demande_de(
            diapositive("par-zone", titre="Nordqx mène les zones", cle=True),
            diapositive("mensuel", titre="Le dernier mois remonte", cle=True),
        )
    )

    assert "synthese" not in [d.get("gabarit") for d in p.lire(fiche)["diapositives"]]


def test_une_synthese_envoyee_est_placee_apres_couverture_et_sommaire_et_cite_une_analyse_dediee(
    p: Projet85,
) -> None:
    # Bug attrapé (cause 1 du diagnostic) : une synthèse refusée parce qu'un encadré cite une
    # analyse dédiée (`kpi-total`) montrée nulle part ailleurs, ou laissée en fin de support.
    synthese = {
        "encadres": [
            encadre(analyse="kpi-total"),
            encadre(analyse="par-zone", ligne=1),
            encadre(analyse="mensuel", ligne=4),
        ],
        "points": ["Nordqx mène le réseau", "Le dernier mois remonte"],
    }

    fiche = p.publier(
        demande_de(
            diapositive("par-zone", titre="Nordqx mène les zones"),
            diapositive("mensuel", titre="Le dernier mois remonte"),
            synthese=synthese,
        )
    )

    lues = p.lire(fiche)["diapositives"]
    assert lues[0]["gabarit"] == "couverture"
    suite = [d for d in lues[1:] if d.get("gabarit") != "sommaire"]
    assert suite[0]["gabarit"] == "synthese"
    assert suite[0]["points"] == synthese["points"]
    assert [e["valeur"] for e in suite[0]["encadres"]] == [7295, 3200, 2089]
    assert [d.get("gabarit") for d in lues].count("synthese") == 1


# --- La composition : les mots de l'utilisateur ---------------------------------------------------


def test_un_camembert_du_ca_par_zone_demande_par_l_utilisateur_donne_un_anneau(
    p: Projet85, faux_modele: Any, appel_outil: Any
) -> None:
    # Bug attrapé : la forme nommée par l'utilisateur ignorée (le moteur garde ses barres par
    # défaut), ou cherchée dans les arguments du modèle au lieu de la demande.
    args = demande_de(diapositive("par-zone", titre="Nordqx mène les zones"))
    temoin = echange(p, faux_modele, appel_outil, de_l_utilisateur("Un support."), args)
    assert temoin.status == "success", temoin.content
    assert compositions_publiees(p) != ["anneau"]

    retour = echange(
        p,
        faux_modele,
        appel_outil,
        de_l_utilisateur("Un camembert du CA par zone, dans un support."),
        args,
    )

    assert retour.status == "success", retour.content
    assert compositions_publiees(p) == ["anneau"]


def test_un_camembert_du_ca_par_mois_dessine_la_candidate_la_plus_proche_et_le_dit(
    p: Projet85, faux_modele: Any, appel_outil: Any
) -> None:
    # Bug attrapé (retour « camembert refusé ») : un refus pour une forme, l'anneau dessiné sur
    # des mois, ou un changement de forme que le modèle ne peut pas annoncer à l'utilisateur.
    args = demande_de(diapositive("mensuel", titre="Le dernier mois remonte"))

    retour = echange(
        p,
        faux_modele,
        appel_outil,
        de_l_utilisateur("Un camembert du CA par mois, dans un support."),
        args,
    )

    assert retour.status == "success", retour.content
    (graphique,) = graphiques_publies(p)
    retenue = graphique["composition"]
    assert retenue != "anneau"
    assert retenue in graphique["candidates"]
    lignes = [
        ligne
        for ligne in str(retour.content).splitlines()
        if ("anneau" in ligne or "camembert" in ligne.lower()) and retenue in ligne
    ]
    assert len(lignes) == 1, retour.content


def test_seule_la_derniere_demande_de_l_utilisateur_nomme_la_forme(
    p: Projet85, faux_modele: Any, appel_outil: Any
) -> None:
    # Bug attrapé : un camembert demandé plusieurs tours plus tôt imposé à un support qui ne
    # l'a pas demandé.
    messages = [
        HumanMessage(content="Fais-moi un camembert du CA par zone."),
        AIMessage(content="Voici la répartition par zone."),
        HumanMessage(content="Merci. Maintenant un support du CA par zone."),
    ]
    args = demande_de(diapositive("par-zone", titre="Nordqx mène les zones"))

    retour = echange(p, faux_modele, appel_outil, messages, args)

    assert retour.status == "success", retour.content
    assert compositions_publiees(p) == ["barres"]


# --- Un refus dit tout ----------------------------------------------------------------------------

ACTION_LONGUE = " ".join(["Renforcer"] + ["les ventes du réseau"] * 9)


def test_un_support_qui_cumule_trois_familles_de_fautes_est_refuse_une_fois_avec_tous_les_chemins(
    p: Projet85,
) -> None:
    # Bug attrapé (cause 3 du diagnostic) : le refus s'arrête à la première famille ; le modèle
    # corrige le nombre, puis découvre l'encadré, puis l'action : trois allers-retours.
    temoin = demande_de(
        diapositive(
            "par-zone",
            titre="Nordqx mène les zones",
            commentaire="Nordqx fait 3200.",
            encadres=[encadre(ligne=3)],
        )
    )
    assert p.composer(temoin).ok
    p.effacer_supports()
    fautive = copy.deepcopy(temoin)
    diapo = fautive["sections"][0]["diapositives"][0]
    diapo["commentaire"] = "Nordqx fait 9871."
    diapo["encadres"] = [encadre(ligne=9)]
    fautive["conclusion"] = [ACTION_LONGUE]

    resultat = p.composer(fautive)

    assert resultat.ok is False
    for chemin in (f"{D0}.commentaire", f"{D0}.encadres[0]", "conclusion[0]"):
        assert chemin in resultat.texte, (chemin, resultat.texte)
    assert p.rien_de_publie()
    (refus,) = p.refus_du_journal()
    familles = refus.get("familles")
    assert isinstance(familles, list) and len(set(familles)) == 3, refus


# --- Encadrés et nombres --------------------------------------------------------------------------


@pytest.mark.parametrize("ligne", [0, 1, None], ids=["ligne-0", "ligne-1", "sans-ligne"])
def test_sur_une_analyse_d_une_ligne_l_encadre_designe_cette_ligne(
    p: Projet85, ligne: int | None
) -> None:
    # Bug attrapé (69 encadrés refusés dans la série) : `ligne: 0` refusé sur une analyse qui
    # n'a qu'une ligne, ou lu hors de l'analyse.
    fiche = p.publier(
        demande_de(diapositive("total", titre="Le total tient", encadres=[encadre(ligne=ligne)]))
    )

    (lu,) = par_chemin(p.lire(fiche), D0)["encadres"]
    assert (lu["analyse"], lu["colonne"], lu["valeur"]) == ("total", "montant_qzx", 7295)


def test_sur_une_analyse_de_trois_lignes_ligne_0_est_refusee_avec_ligne_commence_a_1(
    p: Projet85,
) -> None:
    # Bug attrapé : `ligne: 0` lu comme la première ligne (ou la dernière, par indice négatif)
    # d'un classement, ou refusé sans dire que la numérotation commence à 1.
    resultat = p.composer(
        demande_de(diapositive("par-zone", titre="Nordqx mène", encadres=[encadre(ligne=0)]))
    )

    assert resultat.ok is False
    (ligne,) = [x for x in resultat.texte.splitlines() if f"{D0}.encadres[0]" in x]
    assert LIGNE_ZERO in ligne
    assert p.rien_de_publie()


def test_un_titre_qui_cite_deux_jours_est_publie_au_premier_essai(p: Projet85) -> None:
    # Bug attrapé (spec 100) : « le nombre 12 du titre ne se retrouve pas » refuse le support.
    resultat = p.composer(
        demande_de(diapositive("par-zone", titre="Nordqx mène les 12 et 13 mars 2026"))
    )

    assert resultat.ok, resultat.texte


def test_le_schema_montre_au_modele_dit_d_ou_se_compte_la_ligne_d_un_encadre(
    tmp_path: Path,
) -> None:
    # Bug attrapé (spec 100) : la synthèse ne le disait pas, le modèle comptait à partir de 0.
    outils = {o.name: convert_to_openai_tool(o) for o in creer_outils(tmp_path)}
    proprietes = outils["composer_support"]["function"]["parameters"]["properties"]
    diapositives = proprietes["sections"]["items"]["properties"]["diapositives"]
    synthese = proprietes["synthese"]
    if "anyOf" in synthese:
        synthese = next(s for s in synthese["anyOf"] if s.get("type") != "null")

    for porteur in (diapositives["items"], synthese):
        ligne = porteur["properties"]["encadres"]["items"]["properties"]["ligne"]
        assert ligne["minimum"] == 1


def _recommandation(analyse: str, point: str) -> dict[str, Any]:
    return demande_de(
        diapositive(
            analyse,
            titre="Deux actions pour le réseau",
            points=[point, "Relancer Estqx"],
            encadres=[encadre(ligne=1), encadre(ligne=3)],
        )
    )


@pytest.mark.parametrize(
    ("id_analyse", "sql", "description"),
    [
        pytest.param("ca-zones-2024", PAR_ZONE, None, id="annee-dans-l-id"),
        pytest.param(
            "ca-zones",
            "SELECT zone_qzx, sum(montant_qzx) AS montant_qzx FROM ventes "
            "WHERE mois_qzx >= '2024-01' GROUP BY 1 ORDER BY 2 DESC",
            None,
            id="annee-dans-le-sql",
        ),
        pytest.param("ca-zones", PAR_ZONE, "Montant par zone, exercice 2024", id="annee-decrite"),
    ],
)
def test_une_annee_portee_par_l_analyse_de_la_diapositive_passe_dans_un_point(
    p: Projet85, id_analyse: str, sql: str, description: str | None
) -> None:
    # Bug attrapé (34 nombres refusés dans la série) : « en 2024 » refusé dans un point alors
    # que l'analyse de la diapositive porte l'année.
    p.interroger(id_analyse, sql, description)

    resultat = p.composer(_recommandation(id_analyse, "Renforcer Nordqx en 2024"))

    assert resultat.ok is True, resultat.texte


def test_une_annee_qu_aucune_analyse_ne_porte_reste_refusee_dans_un_point(p: Projet85) -> None:
    # Bug attrapé : toute année admise dans un point (« en 2089 » publié sans preuve).
    p.interroger("ca-zones-2024", PAR_ZONE)

    resultat = p.composer(_recommandation("ca-zones-2024", "Renforcer Nordqx en 2089"))

    assert resultat.ok is False
    assert "2089" in resultat.texte
    assert f"{D0}.points[0]" in resultat.texte
    assert p.rien_de_publie()


# Taux moyen de Nordqx : 11,25 ; moins 5,35 : 5,9 (une cellule calculée sur la source, pas une
# constante, qui ne prouverait rien).
ECART_EN_POURCENTAGE = "round(avg(taux_qzx) - 5.35, 1)"
ECART_EN_FRACTION = "round((avg(taux_qzx) - 5.35) / 100, 3)"


def _ecart(p: Projet85, expression: str, commentaire: str) -> Any:
    p.interroger(
        "ecart-taux",
        f"SELECT zone_qzx, {expression} AS ecart_qzx FROM ventes "
        "WHERE zone_qzx = 'Nordqx' GROUP BY 1",
    )
    return p.composer(
        demande_de(
            diapositive("ecart-taux", titre="Nordqx creuse l'écart", commentaire=commentaire)
        )
    )


@pytest.mark.parametrize("unite", ["points", "pt", "pts", "pp"])
@pytest.mark.parametrize(
    "expression",
    [ECART_EN_FRACTION, ECART_EN_POURCENTAGE],
    ids=["contre-0,059", "contre-5,9"],
)
def test_un_ecart_en_points_se_retrouve_dans_les_deux_echelles_du_pourcentage(
    p: Projet85, unite: str, expression: str
) -> None:
    # Bug attrapé : « 5,9 points » refusé contre un taux stocké en fraction
    # (0,059), parce que « points » n'ouvre pas l'échelle « fois 100 » du « % ».
    resultat = _ecart(p, expression, f"Nordqx gagne 5,9 {unite} de taux.")

    assert resultat.ok is True, resultat.texte


def test_un_nombre_nu_ne_s_ouvre_pas_a_l_echelle_du_pourcentage(p: Projet85) -> None:
    # Bug attrapé : l'échelle « fois 100 » ouverte à tout nombre (« 5,9 » prouvé par 0,059 sans unité :
    # un ordre de grandeur faux passerait).
    resultat = _ecart(p, ECART_EN_FRACTION, "Nordqx atteint 5,9 de taux.")

    assert resultat.ok is False
    assert "5,9" in resultat.texte
    assert p.rien_de_publie()


def test_le_refus_d_un_nombre_nomme_les_deux_valeurs_les_plus_proches_de_la_diapositive(
    p: Projet85,
) -> None:
    # Bug attrapé : un refus qui dit seulement « interroger » ; le modèle élargit son analyse au
    # lieu de reprendre la valeur voisine (3200) qu'il voulait citer.
    resultat = p.composer(
        demande_de(
            diapositive("par-zone", titre="Nordqx mène les zones", commentaire="Nordqx fait 3150.")
        )
    )

    assert resultat.ok is False
    assert cite(resultat.texte, 3150)
    assert cite(resultat.texte, 3200) and cite(resultat.texte, 2422), resultat.texte
    assert not cite(resultat.texte, 1673), resultat.texte


def test_le_refus_d_un_nombre_ne_propose_jamais_une_valeur_sensible(ps: Projet85) -> None:
    # Bug attrapé : la marge sensible (392, 440) rendue au modèle comme « valeur proche » d'un
    # nombre refusé : une fuite par le message d'erreur.
    resultat = ps.composer(
        demande_de(
            diapositive(
                ["par-zone", "marge-sensible"],
                titre="La marge suit le montant",
                commentaire="La marge atteint 400.",
            )
        )
    )

    assert resultat.ok is False
    assert cite(resultat.texte, 400)
    for secret in (344, 392, 440):
        assert not cite(resultat.texte, secret), (secret, resultat.texte)
    assert cite(resultat.texte, 1673) and cite(resultat.texte, 2422), resultat.texte


# --- Versions d'avant la spec -------------------------------------------------------------------


def test_une_version_publiee_avant_la_spec_se_rejoue_avec_ses_gabarits_et_compositions(
    p: Projet85,
) -> None:
    # Bug attrapé : le rejeu d'une automatisation recalcule la mise en scène (le héros et le
    # tableau choisis par le modèle disparaissent), ou s'arrête sur `gabarit` dans la demande.
    # La v1 est publiée comme avant la spec (avec `polarite`), puis son `rejeu.json` reçoit les
    # choix qu'un modèle nommait alors.
    avant = {"polarite": "HIGHER_IS_BETTER"}
    fiche = p.publier(
        demande_de(
            diapositive("par-zone", titre="Nordqx mène les zones", **avant),
            diapositive("mensuel", titre="Le dernier mois remonte", **avant),
        )
    )
    support = fiche["support"]
    dossier = p.version(support, 1)
    rejeu = json.loads((dossier / "rejeu.json").read_text(encoding="utf-8"))
    zones, mois = rejeu["demande"]["sections"][0]["diapositives"]
    zones["composition"] = "tableau"
    mois["gabarit"] = "chiffre_heros"
    rejeu.setdefault("compositions", {})[G0] = "tableau"
    rejeu.setdefault("origines", {})[G0] = "modele"
    rejeu.setdefault("gabarits", {})[D1] = "chiffre_heros"
    rejeu.setdefault("origines_gabarits", {})[D1] = "modele"
    (dossier / "rejeu.json").write_text(json.dumps(rejeu, ensure_ascii=False), encoding="utf-8")
    automatisation = automatisations.creer(p.racine, p.id, support, version=1, titre="Bilan")

    rejoue = automatisations.rejouer(p.racine, p.id, automatisation["id"])

    assert rejoue["etat"] == "publie", rejoue
    ecrit = p.json_de(rejoue["fiche"], "support.json")
    (graphique,) = par_chemin(ecrit, D0)["graphiques"]
    assert (graphique["composition"], graphique["choisie_par"]) == ("tableau", "modele")
    assert par_chemin(ecrit, D1)["gabarit"] == "chiffre_heros"
    assert p.json_de(rejoue["fiche"], "rejeu.json")["origines_gabarits"][D1] == "modele"


# --- Contexte fixe --------------------------------------------------------------------------------


@pytest.mark.parametrize("mesure_compilee", [False, True], ids=["mesure-coupee", "mesure-active"])
def test_le_contexte_fixe_reste_sous_son_plafond_caracteres(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mesure_compilee: bool
) -> None:
    # Bug attrapé : le bloc « Forme du support » réécrit plus long qu'avant, ou `synthese`
    # décrite au long dans le schéma, au-delà du plafond (mesure compilée active surtout).
    monkeypatch.setattr(config, "MESURE_COMPILEE", mesure_compilee, raising=False)
    schemas = [convert_to_openai_tool(o) for o in creer_outils(tmp_path)]

    taille = len(SYSTEM_PROMPT) + len(json.dumps(schemas, ensure_ascii=False))

    plafond = PLAFOND_CONTEXTE_FIXE_MESURE if mesure_compilee else PLAFOND_CONTEXTE_FIXE
    assert taille <= plafond, taille


# --- Revue : frontière de l'outil, avertissements de la synthèse, valeurs citées ------------------


def test_une_composition_inconnue_et_une_polarite_invalide_envoyees_a_l_outil_ne_refusent_rien(
    p: Projet85, faux_modele: Any, appel_outil: Any
) -> None:
    # Bug attrapé : la validation des arguments de l'outil (avant `supports.composer`) refuse
    # « radar » ou une polarité inventée, contre « jamais un refus ».
    args = demande_de(
        diapositive(
            "par-zone", titre="Nordqx mène les zones", composition="radar", polarite="TRES_BIEN"
        )
    )

    retour = echange(p, faux_modele, appel_outil, de_l_utilisateur("Un support."), args)

    assert retour.status == "success", retour.content
    assert MOTEUR in str(retour.content).lower()
    assert par_chemin(p.dernier_support_json(), D0)["polarite"] == "NEUTRAL_CATEGORICAL"


def test_la_synthese_construite_n_ajoute_aucun_avertissement(p: Projet85) -> None:
    # Bug attrapé : le titre fixe de la synthèse averti `TITRE_SUJET`, ou un titre repris en point
    # averti une seconde fois comme action trop longue.
    long = "Le dernier mois remonte nettement et porte la croissance de toutes les zones du réseau"
    demande = _quatre(cles=(1, 2, 3))
    demande["sections"][0]["diapositives"][1]["titre"] = long

    fiche = p.publier(demande)

    synthese = _synthese_lue(p, fiche)
    assert long in synthese["points"]
    assert not [a for a in fiche["avertissements"] if synthese["chemin"] in a], fiche[
        "avertissements"
    ]


def test_une_analyse_perimee_ne_cite_aucune_valeur_dans_le_refus(p: Projet85) -> None:
    # Bug attrapé (revue de sécurité) : le refus groupé évalue les chiffres d'une analyse dont la
    # source a été remplacée et propose ses valeurs, alors que sa colonne est devenue sensible et
    # que l'alias échappe au masquage.
    p.interroger(
        "marge-alias",
        "SELECT zone_qzx, sum(marge_qzx) AS total_qzx FROM ventes GROUP BY 1 ORDER BY 1",
    )
    p.deposer([(*ligne[:5], ligne[5] + 1) for ligne in LIGNES])
    p.sensible("marge_qzx")

    resultat = p.composer(
        demande_de(
            diapositive("marge-alias", titre="La marge varie", commentaire="La marge fait 400.")
        )
    )

    assert resultat.ok is False
    assert "périmée" in resultat.texte
    # Marges avant (344, 392, 440) et après le remplacement de la source (348, 396, 444).
    for secret in (344, 392, 440, 348, 396, 444):
        assert not cite(resultat.texte, secret), (secret, resultat.texte)
    assert "Valeurs les plus proches" not in resultat.texte


def test_une_synthese_ecrite_en_diapositive_empeche_la_synthese_construite(p: Projet85) -> None:
    # Bug attrapé (relecture) : deux synthèses dans le même support, celle du modèle écrite en
    # diapositive (habitude, compositeur) et celle du moteur.
    demande = _quatre(cles=())
    demande["sections"][0]["diapositives"].insert(
        0,
        {
            "titre": "Les chiffres clés",
            "gabarit": "synthese",
            "analyse": "total",
            "encadres": [encadre(), encadre(analyse="par-zone"), encadre(analyse="mensuel")],
            "points": ["Nordqx mène", "Le dernier mois remonte"],
        },
    )

    fiche = p.publier(demande)

    assert [d.get("gabarit") for d in p.lire(fiche)["diapositives"]].count("synthese") == 1


def test_une_annee_portee_par_l_analyse_d_un_encadre_de_la_synthese_passe_dans_un_point(
    p: Projet85,
) -> None:
    # Bug attrapé (relecture) : l'année de l'analyse d'un encadré de la synthèse ignorée, « en
    # 2026 » refusé.
    p.interroger("total-2026", ANALYSES["total"])
    synthese = {
        "encadres": [
            encadre(analyse="total-2026"),
            encadre(analyse="par-zone"),
            encadre(analyse="mensuel", ligne=4),
        ],
        "points": ["Le réseau progresse en 2026", "Le dernier mois remonte"],
    }

    resultat = p.composer(
        demande_de(diapositive("par-zone", titre="Nordqx mène les zones"), synthese=synthese)
    )

    assert resultat.ok is True, resultat.texte


def test_une_synthese_en_chaine_json_passe_l_outil(
    p: Projet85, faux_modele: Any, appel_outil: Any
) -> None:
    # Bug attrapé (relecture) : la synthèse rendue en chaîne JSON refusée par la validation de
    # l'outil, en anglais, avant le code de la spec.
    synthese = {
        "encadres": [
            encadre(analyse="kpi-total"),
            encadre(analyse="par-zone"),
            encadre(analyse="mensuel", ligne=4),
        ],
        "points": ["Nordqx mène le réseau", "Le dernier mois remonte"],
    }
    args = demande_de(
        diapositive("par-zone", titre="Nordqx mène les zones"),
        synthese=json.dumps(synthese, ensure_ascii=False),
    )

    retour = echange(p, faux_modele, appel_outil, de_l_utilisateur("Un support."), args)

    assert retour.status == "success", retour.content
    assert [d.get("gabarit") for d in p.dernier_support_json()["diapositives"]].count(
        "synthese"
    ) == 1


def test_une_analyse_inconnue_est_dite_avec_les_regles_d_ecriture(p: Projet85) -> None:
    # Bug attrapé (relecture) : l'analyse inconnue cache l'action trop longue (deux allers-retours).
    demande = demande_de(diapositive("inconnue-qzx", titre="Rien"))
    demande["conclusion"] = [ACTION_LONGUE]

    resultat = p.composer(demande)

    assert resultat.ok is False
    assert "inconnue-qzx" in resultat.texte and "conclusion[0]" in resultat.texte
    (refus,) = p.refus_du_journal()
    assert refus["familles"] == ["analyse", "regle"]


def test_une_section_qui_ne_porte_que_la_synthese_n_a_ni_sommaire_ni_intercalaire(
    p: Projet85,
) -> None:
    # Bug attrapé (preuve navigateur) : la synthèse écrite seule dans une section « Synthèse »
    # part en tête, et laisse au sommaire une entrée et un intercalaire vides.
    demande = demande_de(diapositive("par-zone", titre="Nordqx mène les zones"))
    demande["sections"] = [
        {
            "titre": "Synthèse",
            "diapositives": [
                {
                    "titre": "Les chiffres clés",
                    "gabarit": "synthese",
                    "encadres": [
                        encadre(analyse="total"),
                        encadre(analyse="par-zone"),
                        encadre(analyse="mensuel", ligne=4),
                    ],
                    "points": ["Nordqx mène", "Le dernier mois remonte"],
                }
            ],
        },
        {"titre": "Les zones", "diapositives": [diapositive("par-zone", titre="Nordqx mène")]},
        {"titre": "Les mois", "diapositives": [diapositive("mensuel", titre="Le mois remonte")]},
    ]

    lues = p.lire(p.publier(demande))["diapositives"]

    (sommaire,) = [d for d in lues if d.get("gabarit") == "sommaire"]
    assert sommaire["sections"] == ["Les zones", "Les mois"]
    assert [d["titre"] for d in lues if d.get("gabarit") == "intercalaire"] == [
        "Les zones",
        "Les mois",
    ]
    assert [d.get("gabarit") for d in lues][:3] == ["couverture", "sommaire", "synthese"]


# --- Amendement du 2026-12-18 : encadrés et transformations que la forme ne permet pas ---------

ENCADRES_RETIRES = "ENCADRES_RETIRES"
TRANSFORMATION_IGNOREE = "TRANSFORMATION_IGNOREE"
DIS_LE = "Dis-le à l'utilisateur."
# Même série mensuelle que `mensuel`, mais la période est une vraie date : aucune dimension texte.
MENSUEL_DATE = (
    "SELECT CAST(mois_qzx || '-01' AS DATE) AS mois_qzx, sum(montant_qzx) AS montant_qzx "
    "FROM ventes GROUP BY 1 ORDER BY 1"
)
# La même forme sur la marge sensible, verrouillée par le calcul (`sum / count`, spec 08).
MARGE_DATE_VERROUILLEE = (
    "SELECT CAST(mois_qzx || '-01' AS DATE) AS mois_qzx, "
    "sum(marge_qzx) / count(*) AS marge_qzx FROM ventes GROUP BY 1 ORDER BY 1"
)


def brut(p: Projet85, fiche: dict[str, Any], nom: str) -> str:
    return (p.version(fiche["support"], fiche["version"]) / nom).read_text(encoding="utf-8")


def lignes_du_code(texte: str, code: str) -> list[str]:
    return [ligne for ligne in texte.splitlines() if code in ligne]


def _trop_d_encadres() -> dict[str, Any]:
    return demande_de(
        diapositive(
            "par-zone",
            titre="Nordqx mène les zones",
            encadres=[encadre(ligne=1), encadre(ligne=2), encadre(ligne=3)],
        ),
        diapositive(
            ["mensuel", "mensuel-nord"],
            titre="Le Nord suit le réseau",
            encadres=[encadre(ligne=4, analyse="mensuel")],
        ),
    )


def test_les_encadres_que_la_diapositive_ne_dessine_pas_sont_retires_et_le_support_publie(
    p: Projet85,
) -> None:
    # Bug attrapé (13 refus de la série du 2026-12-18) : un refus « 2 encadrés au plus » pour une
    # faute de forme ; les derniers encadrés gardés au lieu des premiers ; le retrait fait après la
    # table des gabarits (les deux analyses restent en preuve) ; les retirés gardés dans
    # `rejeu.json` (le rejeu refuse) ; un retrait muet, ou la consigne écrite dans la fiche.
    resultat = p.composer(_trop_d_encadres())

    assert resultat.ok is True, resultat.texte
    lignes = lignes_du_code(resultat.texte, ENCADRES_RETIRES)
    assert len(lignes) == 2, resultat.texte
    for chemin in (D0, D1):
        (ligne,) = [x for x in lignes if f"{chemin}.encadres" in x]
        assert "synthese" in ligne and ligne.rstrip().endswith(DIS_LE), ligne
        for interdit in (*COLONNES, "Nordqx", "Sudqx", "Estqx", "2026-04"):
            assert interdit not in ligne, (interdit, ligne)
        for valeur in (3200, 2422, 1673, 2089):
            assert not cite(ligne, valeur), (valeur, ligne)
    fiche = resultat.fiche
    assert fiche is not None
    ecrit = p.json_de(fiche, "support.json")
    gardes = par_chemin(ecrit, D0)["encadres"]
    assert [(e["colonne"], e["ligne"]) for e in gardes] == [("montant_qzx", 1), ("montant_qzx", 2)]
    assert not par_chemin(ecrit, D1).get("encadres")
    assert gabarit_et_origine(p, fiche, D1) == ("comparaison", "moteur")
    zones, mois = p.json_de(fiche, "rejeu.json")["demande"]["sections"][0]["diapositives"]
    assert len(zones["encadres"]) == 2
    assert not mois.get("encadres")
    for nom in ("fiche.json", "support.json"):
        assert ENCADRES_RETIRES not in brut(p, fiche, nom), nom


def test_un_encadre_garde_sur_une_colonne_sensible_reste_refuse(ps: Projet85) -> None:
    # Bug attrapé : les contrôles sautés sur une diapositive allégée (le moteur retire puis publie
    # sans vérifier les encadrés gardés) : la marge sensible dessinée en chiffre clé.
    fautive = demande_de(
        diapositive(
            "marge-sensible",
            titre="La marge varie",
            encadres=[encadre("marge_qzx", 1), encadre("marge_qzx", 2), encadre("marge_qzx", 3)],
        )
    )

    resultat = ps.composer(fautive)

    assert resultat.ok is False
    assert f"{D0}.encadres[0]" in resultat.texte, resultat.texte
    assert ps.rien_de_publie()
    assert ps.composer(demande_de(diapositive("marge-sensible", titre="La marge varie"))).ok


def test_un_top_n_sans_dimension_texte_est_ignore_et_le_support_publie_sans_lui(
    p: Projet85,
) -> None:
    # Bug attrapé (6 refus de la série du 2026-12-18) : un refus pour une transformation que la
    # forme ne permet pas ; `n` gardé sans sa transformation ; une ligne muette (sans raison ni
    # possibles) ou qui cite une colonne ou une valeur ; la consigne écrite dans la fiche.
    p.interroger("mensuel-date", MENSUEL_DATE)

    resultat = p.composer(
        demande_de(
            diapositive(
                "mensuel-date", titre="Le dernier mois remonte", transformation="top_n", n=2
            )
        )
    )

    assert resultat.ok is True, resultat.texte
    (ligne,) = lignes_du_code(resultat.texte, TRANSFORMATION_IGNOREE)
    assert D0 in ligne and "top_n" in ligne, ligne
    assert "dimension" in ligne, ligne
    assert "possibles" in ligne and "cumul" in ligne and "base_100" in ligne, ligne
    assert ligne.rstrip().endswith(DIS_LE), ligne
    for interdit in (*COLONNES, "Nordqx", "2026-01", "2026-04"):
        assert interdit not in ligne, (interdit, ligne)
    for valeur in (1748, 1893, 1565, 2089, 7295):
        assert not cite(ligne, valeur), (valeur, ligne)
    fiche = resultat.fiche
    assert fiche is not None
    graphiques = par_chemin(p.json_de(fiche, "support.json"), D0)["graphiques"]
    assert graphiques and all(not {"transformation", "n"} & set(g) for g in graphiques), graphiques
    for nom in ("fiche.json", "support.json"):
        assert TRANSFORMATION_IGNOREE not in brut(p, fiche, nom), nom


def test_un_top_n_sur_une_analyse_verrouillee_reste_refuse(ps: Projet85) -> None:
    # Bug attrapé : l'exigence non tenue (pas de dimension texte) testée avant le verrou, et la
    # transformation ignorée en silence sur une analyse verrouillée au lieu d'un refus de sécurité.
    ps.interroger("marge-date-verrouillee", MARGE_DATE_VERROUILLEE)

    resultat = ps.composer(
        demande_de(
            diapositive(
                "marge-date-verrouillee", titre="La marge varie", transformation="top_n", n=2
            )
        )
    )

    assert resultat.ok is False
    assert D0 in resultat.texte and "top_n" in resultat.texte, resultat.texte
    assert "verrouill" in resultat.texte, resultat.texte
    assert TRANSFORMATION_IGNOREE not in resultat.texte
    assert ps.rien_de_publie()
    temoin = demande_de(diapositive("marge-date-verrouillee", titre="La marge varie"))
    assert ps.composer(temoin).ok


def test_une_annexe_a_points_garde_deux_encadres_et_non_autant_que_de_points(p: Projet85) -> None:
    # Bug attrapé (relecture) : la règle « autant d'encadrés que de points » appliquée à une
    # annexe, qui reste une preuve : un seul chiffre clé gardé là où la preuve en dessine deux.
    resultat = p.composer(
        demande_de(
            diapositive(
                "par-zone",
                titre="Nordqx mène les zones",
                annexe=True,
                points=["Renforcer le Sud"],
                encadres=[encadre(ligne=1), encadre(ligne=2), encadre(ligne=3)],
            )
        )
    )

    assert resultat.ok is True, resultat.texte
    (ligne,) = lignes_du_code(resultat.texte, ENCADRES_RETIRES)
    assert "1 encadré retiré" in ligne and "en dessine 2" in ligne, ligne
    fiche = resultat.fiche
    assert fiche is not None
    gardes = par_chemin(p.json_de(fiche, "support.json"), D0)["encadres"]
    assert [e["ligne"] for e in gardes] == [1, 2]


def test_un_refus_pour_une_autre_faute_dit_aussi_la_transformation_ignoree(p: Projet85) -> None:
    # Bug attrapé (relecture) : la transformation retirée en silence quand une autre faute refuse
    # le support ; le modèle croit le top_n passé et renvoie la même demande.
    p.interroger("mensuel-date", MENSUEL_DATE)

    resultat = p.composer(
        demande_de(
            diapositive(
                "mensuel-date",
                titre="Le dernier mois remonte",
                commentaire="Le mois atteint 98765 euros.",
                transformation="top_n",
            )
        )
    )

    assert resultat.ok is False
    assert "98765" in resultat.texte, resultat.texte
    (ligne,) = lignes_du_code(resultat.texte, TRANSFORMATION_IGNOREE)
    assert D0 in ligne and "top_n" in ligne, ligne
    assert "Déjà réparé par le moteur" in resultat.texte
    assert p.rien_de_publie()


# --- Forme nommée : colonnes constantes et mesures en trop (eval du 2026-12-18) -----------------

MESURE_OMISE = "MESURE_OMISE"
IMPOSSIBLE = "n'est pas possible"
ZONE_ET_MARGE = (
    "SELECT zone_qzx, sum(montant_qzx) AS montant_qzx, sum(marge_qzx) AS marge_qzx "
    "FROM ventes GROUP BY 1 ORDER BY 2 DESC"
)


@pytest.mark.parametrize(
    "constante",
    ["2026 AS annee", "'Toutes' AS gamme_qzx"],
    ids=["annee-unique", "texte-constant"],
)
def test_une_colonne_a_une_seule_valeur_ne_compte_pas_comme_dimension(
    p: Projet85, constante: str
) -> None:
    # Bug attrapé (eval du 2026-12-18) : une année ou un texte constant ajouté par le modèle compte
    # comme une seconde dimension ; le classement demandé retombe en tableau et le top_n est ignoré.
    p.interroger(
        "zones-annee",
        f"SELECT {constante}, zone_qzx, sum(montant_qzx) AS montant_qzx FROM ventes "
        "GROUP BY 1, 2 ORDER BY 3 DESC",
    )
    classement = p.composer(
        demande_de(diapositive("zones-annee", titre="Nordqx mène les zones")),
        forme_demandee="barres_classees",
    )

    assert classement.ok is True, classement.texte
    assert IMPOSSIBLE not in classement.texte, classement.texte
    (graphique,) = graphiques_publies(p)
    assert graphique["composition"] == "barres_classees"
    assert graphique["encodage"]["categorie"] == "zone_qzx"

    top = p.composer(
        demande_de(
            diapositive("zones-annee", titre="Nordqx mène les zones", transformation="top_n", n=2)
        )
    )

    assert top.ok is True, top.texte
    assert TRANSFORMATION_IGNOREE not in top.texte, top.texte
    (graphique,) = graphiques_publies(p)
    assert graphique.get("transformation") == "top_n", graphique


@pytest.mark.parametrize(
    ("mesure", "dessinee", "omise"),
    [(None, "montant_qzx", "marge_qzx"), ("Marge", "marge_qzx", "montant_qzx")],
    ids=["premiere-mesure", "mesure-de-la-diapositive"],
)
def test_des_barres_demandees_sur_deux_mesures_dessinent_la_mesure_de_la_diapositive(
    p: Projet85, mesure: str | None, dessinee: str, omise: str
) -> None:
    # Bug attrapé (eval du 2026-12-18, « le CA par ville en barres ») : une seconde mesure fait
    # retomber la forme demandée sur barres_courbe ou barres_groupees, et le retour dit
    # « impossible » ; ou la mesure omise disparaît sans être nommée.
    p.interroger("zones-marge", ZONE_ET_MARGE)
    champs = {"mesure": mesure} if mesure else {}

    resultat = p.composer(
        demande_de(diapositive("zones-marge", titre="Nordqx mène les zones", **champs)),
        forme_demandee="barres",
    )

    assert resultat.ok is True, resultat.texte
    assert IMPOSSIBLE not in resultat.texte, resultat.texte
    (graphique,) = graphiques_publies(p)
    assert graphique["composition"] == "barres"
    assert graphique["encodage"]["valeurs"] == [dessinee]
    (ligne,) = lignes_du_code(resultat.texte, MESURE_OMISE)
    assert D0 in ligne and omise in ligne, ligne
    assert resultat.fiche is not None
    assert any(MESURE_OMISE in a for a in resultat.fiche["avertissements"])


def test_un_taux_en_trop_devient_l_etiquette_de_la_forme_demandee_sans_mesure_omise(
    p: Projet85,
) -> None:
    # Bug attrapé : un taux jeté avec la mesure omise alors que la spec 86 en fait l'étiquette.
    p.interroger(
        "zones-taux",
        "SELECT zone_qzx, sum(montant_qzx) AS montant_qzx, avg(taux_qzx) AS taux_pct "
        "FROM ventes GROUP BY 1 ORDER BY 2 DESC",
    )

    resultat = p.composer(
        demande_de(diapositive("zones-taux", titre="Nordqx mène les zones")),
        forme_demandee="barres",
    )

    assert resultat.ok is True, resultat.texte
    (graphique,) = graphiques_publies(p)
    assert graphique["composition"] == "barres"
    assert graphique["encodage"]["valeurs"] == ["montant_qzx"]
    assert graphique["encodage"].get("etiquette") == "taux_pct"
    assert MESURE_OMISE not in resultat.texte, resultat.texte


def test_apres_des_barres_demandees_l_edition_garde_les_compositions_de_l_analyse_entiere(
    p: Projet85,
) -> None:
    # Bug attrapé (relecture) : les candidates écrites sont celles de l'analyse réduite ; passer
    # aux barres groupées des deux mesures est refusé. Une forme de repli ne dit pas MESURE_OMISE.
    p.interroger("zones-marge", ZONE_ET_MARGE)
    fiche = p.publier(
        demande_de(diapositive("zones-marge", titre="Nordqx mène les zones")),
        forme_demandee="barres",
    )
    (graphique,) = graphiques_publies(p)
    assert "barres_groupees" in graphique["candidates"], graphique["candidates"]

    edite = supports.changer_composition(p.racine, p.id, fiche["support"], G0, "barres_groupees")

    (graphique,) = graphiques_publies(p)
    assert graphique["composition"] == "barres_groupees"
    assert graphique["encodage"]["valeurs"] == ["montant_qzx", "marge_qzx"]
    assert not any(MESURE_OMISE in a for a in edite["avertissements"]), edite

    repli = p.composer(
        demande_de(diapositive("zones-marge", titre="Nordqx mène les zones")),
        forme_demandee="courbe",
    )

    assert repli.ok is True, repli.texte
    assert MESURE_OMISE not in repli.texte, repli.texte


def test_un_classement_demande_sur_une_ville_et_sa_zone_classe_les_villes(p: Projet85) -> None:
    # Bug attrapé (eval du 2026-12-18, « le classement des villes ») : la zone de chaque ville et
    # une seconde mesure font un tableau ; le classement demandé n'est jamais dessiné.
    p.interroger(
        "villes-zones",
        "SELECT ville_qzx, zone_qzx, sum(montant_qzx) AS montant_qzx, "
        "sum(marge_qzx) AS marge_qzx FROM ventes GROUP BY 1, 2 ORDER BY 3 DESC",
    )

    resultat = p.composer(
        demande_de(diapositive("villes-zones", titre="Vaqx mène les villes")),
        forme_demandee="barres_classees",
    )

    assert resultat.ok is True, resultat.texte
    assert IMPOSSIBLE not in resultat.texte, resultat.texte
    (graphique,) = graphiques_publies(p)
    assert graphique["composition"] == "barres_classees"
    assert graphique["encodage"]["categorie"] == "ville_qzx"
    assert graphique["encodage"]["valeurs"] == ["montant_qzx"]


def test_des_barres_demandees_sur_deux_mesures_se_rejouent_en_barres(p: Projet85) -> None:
    # Bug attrapé : le rejeu reprend la forme de l'utilisateur sans la mesure réduite ; la règle de
    # l'analyse entière la trouve impossible et redessine barres_groupees.
    p.interroger("zones-marge", ZONE_ET_MARGE)
    fiche = p.publier(
        demande_de(diapositive("zones-marge", titre="Nordqx mène les zones")),
        forme_demandee="barres",
    )
    automatisation = automatisations.creer(
        p.racine, p.id, fiche["support"], version=fiche["version"], titre="Bilan"
    )

    rejoue = automatisations.rejouer(p.racine, p.id, automatisation["id"])

    assert rejoue["etat"] == "publie", rejoue
    (graphique,) = par_chemin(p.json_de(rejoue["fiche"], "support.json"), D0)["graphiques"]
    assert graphique["composition"] == "barres"
    assert graphique["encodage"]["valeurs"] == ["montant_qzx"]
