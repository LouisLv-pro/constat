"""Spec 78 (gabarits narratifs) : contrats des gabarits, encadrés, synthèse, points,
comparaison, disposition, Jev qui choisit le gabarit, batterie du tour, variété et contexte
fixe. Par `supports.composer`, `lire_support`, `lire_textes`, `modifier_textes`, le graphe
du projet (`build_graphe_projet`) et l'agent de `build_agent` (faux modèle, faux Jev). Ni
réseau ni clé.

Formes que la spec ne fixe pas et que ces tests fixent :
- un encadré se demande `{colonne, ligne, analyse?}` ; `support.json` l'écrit
  `{analyse, colonne, ligne}` (analyse toujours remplie) ; `lire_support` y ajoute `valeur`
  (nombre, ou `null` masqué) et `libelle` ;
- `lire_support` rend la diapositive `chiffre_heros` avec `heros` : `{valeur, periode, ecart,
  evolution_pct}` (noms de `kpi_tendance`) ;
- `lire_support` rend la diapositive `comparaison` avec `echelle` : `{min, max}`, commune aux
  deux graphiques ;
- spec 85 : le gabarit vient de la table du moteur (ou de Jev pour héros ou preuve), jamais du
  modèle ; un `gabarit` envoyé est ignoré ; l'origine écrite est `moteur` ou `jev` ; la synthèse
  se demande au niveau du support (`synthese`) ;
- `etiquettes` peut être porté par la diapositive ou par chaque graphique (la spec dit l'un et
  le calcul dépend de l'autre) : les deux places sont acceptées ;
- les questions de la batterie du tour ont pour id `composition_demandee` et
  `repetition_demandee` ; une question de gabarit se reconnaît à ses options (des gabarits).
"""

import copy
import csv
import importlib.util
import io
import json
import os
import re
import shutil
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from langchain_core.messages import BaseMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_typesafe import ChoiceAnswer, ClassifierResponse, NoulAnswer

from constat import (
    automatisations,
    config,
    contrats,
    decisions,
    journal,
    projets,
    requetes,
    supports,
)
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet
from constat.prompts import SYSTEM_PROMPT
from constat.tools import creer_outils

GABARITS = ("synthese", "chiffre_heros", "preuve", "comparaison", "recommandation")
DISPOSITIONS = (
    "rangee",
    "heros",
    "graphique",
    "graphique_commentaire",
    "graphique_encadres",
    "deux_graphiques",
    "pleine_largeur",
    "actions_leviers",
)
PLAFOND_CONTEXTE_FIXE = 10_400  # décision 0037 (spec 112)
PLAFOND_CONTEXTE_FIXE_MESURE = 11_200  # mesure compilée active (décision 0037, spec 112)
COLONNES = ("zone_qzx", "ville_qzx", "mois_qzx", "montant_qzx", "taux_qzx", "marge_qzx")
NOMS_DE_COLONNES = ("zone_qzx", "ville_qzx", "mois_qzx", "montant_qzx", "taux_qzx", "marge_qzx")

# (zone, ville, mois, montant, taux, marge). Montant par zone : Nordqx 3200, Sudqx 2422, Estqx
# 1673 (total 7295). Par mois : 1748, 1893, 1565, 2089 (dernier écart 524, + 33,5 %). Nordqx
# par mois : 772, 824, 711, 893. Taux moyen par mois : 12,5 ; 13 ; 13,5 ; 14.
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
CELLULES = (
    "Nordqx",
    "Sudqx",
    "Estqx",
    "Vaqx",
    "2026-01",
    "2026-04",
    "3200",
    "1748",
    "2089",
    "7295",
)

ANALYSES = {
    "par-zone": (
        "SELECT zone_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 2 DESC"
    ),
    "par-ville": (
        "SELECT ville_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 2 DESC"
    ),
    "taux-par-zone": (
        "SELECT zone_qzx, avg(taux_qzx) AS taux_qzx FROM ventes GROUP BY 1 ORDER BY 1"
    ),
    "marge-par-zone": (
        "SELECT zone_qzx, sum(marge_qzx) AS marge_qzx FROM ventes GROUP BY 1 ORDER BY 1"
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
    "zone-mois": (
        "SELECT zone_qzx, mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes "
        "GROUP BY 1, 2 ORDER BY 1, 2"
    ),
    "ville-mois": (
        "SELECT ville_qzx, mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes "
        "WHERE zone_qzx <> 'Estqx' GROUP BY 1, 2 ORDER BY 1, 2"
    ),
}

D0 = "sections[0].diapositives[0]"
D1 = "sections[0].diapositives[1]"
D2 = "sections[0].diapositives[2]"


# --- Projet ------------------------------------------------------------------------------------


class Projet78:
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

    def interroger(self, id_analyse: str, sql: str) -> None:
        resultat = requetes.interroger(
            self.racine, self.id, sql, id_analyse, f"Analyse {id_analyse}"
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

    def brut(self, fiche: dict[str, Any], nom: str) -> str:
        return (self.version(fiche["support"], fiche["version"]) / nom).read_text(encoding="utf-8")

    def json_de(self, fiche: dict[str, Any], nom: str) -> dict[str, Any]:
        return json.loads(self.brut(fiche, nom))

    def lire(self, fiche: dict[str, Any]) -> dict[str, Any]:
        return supports.lire_support(self.racine, self.id, fiche["support"], fiche["version"])[
            "support"
        ]

    def rien_de_publie(self) -> bool:
        return list((self.dossier / "supports").glob("*/v*")) == []

    def effacer_supports(self) -> None:
        shutil.rmtree(self.dossier / "supports", ignore_errors=True)

    def evenements_gabarit(self) -> list[dict[str, Any]]:
        chemin = self.dossier / "journal.jsonl"
        if not chemin.is_file():
            return []
        lignes = chemin.read_text(encoding="utf-8").splitlines()
        return [
            e["details"]
            for e in map(json.loads, lignes)
            if e.get("type") == "jev" and e["details"].get("decision") == "gabarit"
        ]


def construire(racine: Path) -> Projet78:
    p = Projet78(racine)
    p.deposer(LIGNES)
    for id_analyse, sql in ANALYSES.items():
        p.interroger(id_analyse, sql)
    return p


def copie(source: Projet78, tmp_path: Path) -> Projet78:
    racine = tmp_path / "donnees"
    shutil.copytree(source.racine, racine)
    return Projet78(racine, id_projet=source.id)


@pytest.fixture(scope="module")
def base_fige(tmp_path_factory: pytest.TempPathFactory) -> Projet78:
    return construire(tmp_path_factory.mktemp("base78") / "donnees")


@pytest.fixture
def p(base_fige: Projet78, tmp_path: Path) -> Projet78:
    return copie(base_fige, tmp_path)


@pytest.fixture(scope="module")
def sensible_fige(tmp_path_factory: pytest.TempPathFactory) -> Projet78:
    """`ville_qzx` et `marge_qzx` sensibles au contrat, puis deux analyses : la marge par zone
    (colonne sensible) et le montant par ville passée par une fonction (analyse verrouillée)."""
    p = construire(tmp_path_factory.mktemp("sensible78") / "donnees")
    p.sensible("ville_qzx", "marge_qzx")
    p.interroger(
        "marge-sensible",
        "SELECT zone_qzx, sum(marge_qzx) AS marge_qzx FROM ventes GROUP BY 1 ORDER BY 1",
    )
    p.interroger(
        "ville-verrouillee",
        "SELECT upper(ville_qzx) AS v, sum(montant_qzx) AS montant_qzx FROM ventes "
        "GROUP BY 1 ORDER BY 1",
    )
    return p


@pytest.fixture
def ps(sensible_fige: Projet78, tmp_path: Path) -> Projet78:
    return copie(sensible_fige, tmp_path)


@pytest.fixture(autouse=True)
def modes_jev_coupes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Les trois décisions de la spec 78 sont `ombre` par défaut ; la fixture commune ne les
    coupe pas encore. Coupées ici, chaque test de Jev pose les siennes."""
    for decision in ("GABARIT", "COMPOSITION", "COMPOSITION_DEMANDEE", "REPETITION_DEMANDEE"):
        monkeypatch.setattr(config, f"JEV_{decision}", "coupe", raising=False)


def diapositive(analyse: str | list[str] | None, titre: str = "Les ventes changent", **champs: Any):
    if analyse is None:
        source: dict[str, Any] = {}
    elif isinstance(analyse, list):
        source = {"analyses": analyse}
    else:
        source = {"analyse": analyse}
    return {**source, "titre": titre, "polarite": "HIGHER_IS_BETTER", **champs}


def demande_de(*diapositives: dict[str, Any], titre: str = "Bilan des zones") -> dict[str, Any]:
    return {
        "titre": titre,
        "sections": [{"titre": "Activité", "diapositives": list(diapositives)}],
        "conclusion": ["Suivre les ventes"],
    }


def encadre(colonne: str = "montant_qzx", ligne: int = 1, analyse: str | None = None):
    sortie: dict[str, Any] = {"colonne": colonne, "ligne": ligne}
    if analyse is not None:
        sortie["analyse"] = analyse
    return sortie


def heros() -> dict[str, Any]:
    """Le total. Spec 85 : son gabarit vient de la table (preuve) ou de Jev, plus du modèle."""
    return diapositive("total", titre="Le montant total tient")


def synthese() -> dict[str, Any]:
    """Spec 85 : la synthèse demandée au niveau du support (`synthese` de la demande)."""
    return {
        "encadres": [
            encadre(analyse="par-zone"),
            encadre(analyse="mensuel", ligne=4),
            encadre(analyse="total"),
        ],
        "points": ["Nordqx mène le réseau", "Le dernier mois remonte"],
    }


def par_chemin(support: dict[str, Any], chemin: str) -> dict[str, Any]:
    (d,) = [d for d in support["diapositives"] if d.get("chemin") == chemin]
    return d


def assert_refuse(p: Projet78, resultat: Any, chemin: str) -> None:
    assert resultat.ok is False
    assert "champ inconnu" not in resultat.texte, resultat.texte
    assert "extra" not in resultat.texte.lower(), resultat.texte
    assert re.search(rf"{re.escape(chemin)}(?![\[\d])", resultat.texte), resultat.texte
    assert p.rien_de_publie()


# --- Le modèle demande un gabarit ---------------------------------------------------------------


def test_un_chiffre_heros_sur_une_periode_est_publie_en_format_2_avec_valeur_variation_et_periode(
    p: Projet78, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : le héros lu sur la première ligne (1748), une variation contre la moyenne,
    # la période perdue, ou le support resté au format 1 (le web le dessinerait en preuve).
    # Spec 85 : le héros vient de Jev, que la table consulte pour héros ou preuve.
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)
    fiche = p.publier(
        demande_de(
            diapositive("par-zone", titre="Nordqx mène les zones"),
            diapositive("mensuel", titre="Le dernier mois remonte"),
        ),
        classifieur=ClassifieurGabarit("chiffre_heros", 0.9),
    )

    assert p.json_de(fiche, "support.json")["format"] == 2
    rejeu = p.json_de(fiche, "rejeu.json")
    assert rejeu["gabarits"][D1] == "chiffre_heros"
    assert rejeu["origines_gabarits"][D1] == "jev"
    d = par_chemin(p.lire(fiche), D1)
    assert d["gabarit"] == "chiffre_heros"
    h = d["heros"]
    assert (h["valeur"], h["periode"], h["ecart"]) == (2089, "2026-04", 524)
    assert h["evolution_pct"] == pytest.approx(33.5, abs=0.05)


@pytest.mark.parametrize(
    ("analyse", "demande"),
    [
        pytest.param("mensuel", "comparaison", id="comparaison-sur-une-analyse"),
        pytest.param("par-zone", "chiffre_heros", id="heros-sur-trois-lignes"),
    ],
)
def test_un_gabarit_envoye_hors_contrat_est_ignore_et_la_table_publie_une_preuve(
    p: Projet78, analyse: str, demande: str
) -> None:
    # Bug attrapé (spec 85) : un chiffre héros publié sur un classement de trois zones parce que
    # le modèle l'a nommé, un refus pour une forme, ou un retour qui cite la mesure ou une zone.
    resultat = p.composer(demande_de(diapositive(analyse, gabarit=demande)))

    assert resultat.ok is True, resultat.texte
    assert gabarit_publie(p, resultat.fiche, D0) == ("preuve", "moteur")
    for interdit in (*NOMS_DE_COLONNES, *CELLULES):
        assert interdit not in resultat.texte, interdit


def test_un_support_sans_gabarit_ni_encadre_ni_point_garde_le_support_json_du_format_1(
    p: Projet78,
) -> None:
    # Bug attrapé : `disposition`, `etiquettes`, `encadres` ou `format: 2` ajoutés à tout
    # support : le web et les versions déjà écrites changent de forme sans raison.
    fiche = p.publier(
        demande_de(
            diapositive("par-zone", titre="Nordqx mène les zones", commentaire="Nordqx fait 3200."),
            diapositive("mensuel", titre="Le montant remonte"),
        )
    )

    ecrit = p.json_de(fiche, "support.json")
    assert ecrit["format"] == 1
    assert ecrit["diapositives"] == ATTENDU_FORMAT_1
    rejeu = p.json_de(fiche, "rejeu.json")
    for diapo in rejeu["demande"]["sections"][0]["diapositives"]:
        assert not {"gabarit", "encadres", "points"} & set(diapo), diapo


def _graphique_format_1(chemin: str, analyse: str, composition: str, candidates, cat, mise):
    return {
        "chemin": f"{chemin}.graphiques[0]",
        "analyse": analyse,
        "composition": composition,
        "candidates": candidates,
        "choisie_par": "regle",
        "encodage": {
            "categorie": cat,
            "valeurs": ["montant_qzx"],
            "serie": None,
            "unites": {"montant_qzx": None},
            # Spec 87 : l'encodage porte le libellé de chaque colonne dessinée.
            "libelles": {"montant_qzx": "Montant qzx"},
            # Spec 86 : Python écrit les décimales de chaque mesure dessinée.
            "decimales": {"montant_qzx": 0},
        },
        "mise_en_avant": mise,
    }


def _preuve_format_1(chemin: str, titre: str, commentaire: str | None, graphique: dict) -> dict:
    return {
        "gabarit": "preuve",
        "chemin": chemin,
        "titre": titre,
        "sous_titre": None,
        "commentaire": commentaire,
        "cle": False,
        "annexe": False,
        # Spec 85 : la polarité vient du projet (aucune ici), plus de la demande : neutre.
        "polarite": "NEUTRAL_CATEGORICAL",
        "mesure": None,
        "graphiques": [graphique],
    }


# Relevé le 2026-12-15 sur le moteur des specs 55 à 76, avant la spec 78.
ATTENDU_FORMAT_1 = [
    # Spec 88 : la couverture porte la période des analyses datées (ici `mensuel`).
    {
        "gabarit": "couverture",
        "chemin": "couverture",
        "periode": "janvier 2026 à avril 2026",
        "periode_analyses": ["par-zone", "mensuel"],
    },
    _preuve_format_1(
        D0,
        "Nordqx mène les zones",
        "Nordqx fait 3200.",
        _graphique_format_1(
            D0,
            "par-zone",
            "barres",
            ["barres", "barres_classees", "anneau", "tableau"],
            "zone_qzx",
            "Nordqx",
        ),
    ),
    _preuve_format_1(
        D1,
        "Le montant remonte",
        None,
        _graphique_format_1(
            D1,
            "mensuel",
            "courbe",
            ["courbe", "barres", "aire", "kpi_tendance", "tableau"],
            "mois_qzx",
            None,
        ),
    ),
    {"gabarit": "conclusion", "chemin": "conclusion", "actions": ["Suivre les ventes"]},
]


# --- Encadrés -----------------------------------------------------------------------------------


def test_support_json_ne_porte_que_la_designation_et_lire_support_rend_la_valeur_puis_null_masquee(
    p: Projet78,
) -> None:
    # Bug attrapé : la valeur écrite dans `support.json` (elle survit au masquage), lue sur la
    # mauvaise ligne, sans libellé, ou une erreur de lecture quand la colonne devient sensible.
    fiche = p.publier(
        demande_de(diapositive("par-zone", titre="Nordqx mène les zones", encadres=[encadre()]))
    )

    ecrit = p.brut(fiche, "support.json")
    assert "3200" not in ecrit
    assert par_chemin(json.loads(ecrit), D0)["encadres"] == [
        {"analyse": "par-zone", "colonne": "montant_qzx", "ligne": 1}
    ]
    (lu,) = par_chemin(p.lire(fiche), D0)["encadres"]
    assert (lu["analyse"], lu["colonne"], lu["ligne"], lu["valeur"]) == (
        "par-zone",
        "montant_qzx",
        1,
        3200,
    )
    assert "Nordqx" in lu["libelle"]

    p.sensible("montant_qzx")

    support = p.lire(fiche)
    (masque,) = par_chemin(support, D0)["encadres"]
    assert masque["valeur"] is None
    assert "3200" not in json.dumps(support, ensure_ascii=False)


@pytest.mark.parametrize(
    ("analyse", "cadre"),
    [
        pytest.param("par-zone", encadre(ligne=4), id="ligne-absente"),
        pytest.param("par-zone", encadre(ligne=0), id="ligne-zero"),
        pytest.param("par-zone", encadre(colonne="zone_qzx"), id="cellule-texte"),
        pytest.param("par-zone", encadre(colonne="inconnue_qzx"), id="colonne-absente"),
        pytest.param("par-zone", encadre(analyse="mensuel"), id="analyse-hors-du-support"),
        pytest.param("marge-sensible", encadre(colonne="marge_qzx"), id="colonne-sensible"),
        pytest.param("ville-verrouillee", encadre(), id="analyse-verrouillee"),
    ],
)
def test_un_encadre_impropre_est_refuse_avec_son_chemin(
    ps: Projet78, analyse: str, cadre: dict[str, Any]
) -> None:
    # Bug attrapé : un encadré qui lit hors de l'analyse (IndexError ou cellule voisine), un
    # « chiffre » qui est un nom de zone, ou une valeur sensible désignée puis lue en clair.
    assert ps.composer(demande_de(diapositive("par-zone", encadres=[encadre(ligne=3)]))).ok
    ps.effacer_supports()
    assert ps.composer(demande_de(diapositive(analyse))).ok
    ps.effacer_supports()

    resultat = ps.composer(demande_de(diapositive(analyse, encadres=[cadre])))

    assert_refuse(ps, resultat, D0)
    for secret in ("Vaqx", "VAQX", "40", "344"):
        assert secret not in resultat.texte, secret


def test_la_cellule_d_un_encadre_figure_dans_les_preuves_de_la_fiche(p: Projet78) -> None:
    # Bug attrapé : l'encadré montré sans preuve : le lecteur ne retrouve pas d'où vient 3200.
    fiche = p.publier(
        demande_de(
            diapositive("par-zone", titre="Nordqx mène les zones", encadres=[encadre(ligne=2)])
        )
    )

    cellules = [
        {k: c.get(k) for k in ("analyse", "colonne", "ligne")}
        for e in p.json_de(fiche, "fiche.json")["preuves"]
        for n in e["nombres"]
        for c in n.get("cellules") or []
    ]
    assert {"analyse": "par-zone", "colonne": "montant_qzx", "ligne": 2} in cellules


# --- Synthèse, points, comparaison, recommandation ---------------------------------------------


def test_une_synthese_envoyee_est_placee_apres_couverture_et_sommaire_sans_seconde_synthese(
    p: Projet78,
) -> None:
    # Bug attrapé : la synthèse envoyée laissée en fin de support, ou doublée par la synthèse
    # que le moteur construit dès trois diapositives (spec 85).
    d = {
        "titre": "Bilan des zones",
        "sections": [
            {"titre": "Zones", "diapositives": [diapositive("par-zone"), diapositive("mensuel")]},
            {"titre": "Total", "diapositives": [diapositive("total")]},
        ],
        "synthese": synthese(),
        "conclusion": ["Suivre les ventes"],
    }

    fiche = p.publier(d)

    lues = p.lire(fiche)["diapositives"]
    assert lues[0]["gabarit"] == "couverture"
    suite = [x for x in lues[1:] if x["gabarit"] != "sommaire"]
    assert suite[0]["gabarit"] == "synthese"
    assert suite[0]["points"] == synthese()["points"]
    assert [x["gabarit"] for x in lues].count("synthese") == 1


def test_un_nombre_d_un_point_absent_des_analyses_de_sa_diapositive_bloque(p: Projet78) -> None:
    # Bug attrapé : les points contrôlés contre tout le support (2089 est dans l'analyse
    # mensuelle, pas dans celle de la recommandation), ou pas contrôlés du tout.
    def recommandation(nombre: str) -> dict[str, Any]:
        return diapositive(
            "par-zone",
            gabarit="recommandation",
            points=[f"Renforcer Nordqx, à {nombre}", "Relancer Estqx"],
            encadres=[encadre(ligne=1), encadre(ligne=3)],
        )

    contexte = diapositive("mensuel", titre="Le montant remonte")
    assert p.composer(demande_de(recommandation("3200"), contexte)).ok
    p.effacer_supports()

    resultat = p.composer(demande_de(recommandation("2089"), contexte))

    assert resultat.ok is False
    assert "2089" in resultat.texte
    assert f"{D0}.points[0]" in resultat.texte
    assert p.rien_de_publie()


def test_un_point_se_modifie_par_modifier_textes_a_son_chemin(p: Projet78) -> None:
    # Bug attrapé : `points[k]` absent de `RE_CHEMIN` ou de `_entrees` : l'édition refuse le
    # chemin, ou modifie le mauvais point.
    fiche = p.publier(
        demande_de(
            diapositive(
                "par-zone",
                gabarit="recommandation",
                points=["Renforcer Nordqx", "Relancer Estqx"],
                encadres=[encadre(ligne=1), encadre(ligne=3)],
            )
        )
    )
    support, n = fiche["support"], fiche["version"]
    chemins = [t["chemin"] for t in supports.lire_textes(p.racine, p.id, support, n)["textes"]]
    assert {f"{D0}.points[0]", f"{D0}.points[1]"} <= set(chemins)

    suivante = supports.modifier_textes(
        p.racine, p.id, support, n, [{"chemin": f"{D0}.points[1]", "texte": "Relancer le Sud"}]
    )

    assert suivante["version"] == n + 1
    assert par_chemin(p.lire(suivante), D0)["points"] == ["Renforcer Nordqx", "Relancer le Sud"]


def test_une_comparaison_de_meme_unite_porte_des_bornes_communes_a_la_lecture(p: Projet78) -> None:
    # Bug attrapé : chaque graphique garde son axe (711 à 893 face à 1565 à 2089 : deux barres
    # de même hauteur pour des montants du simple au double), ou des bornes écrites au disque.
    fiche = p.publier(demande_de(diapositive(["mensuel", "mensuel-nord"]), heros()))

    assert "echelle" not in par_chemin(p.json_de(fiche, "support.json"), D0)
    d = par_chemin(p.lire(fiche), D0)
    assert d["gabarit"] == "comparaison"
    assert len(d["graphiques"]) == 2
    assert 0 <= d["echelle"]["min"] <= 711
    assert 2089 <= d["echelle"]["max"] <= 1.5 * 2089


def test_deux_analyses_d_unites_differentes_donnent_une_preuve_a_deux_graphiques(
    p: Projet78,
) -> None:
    # Bug attrapé : un montant et un pourcentage sur une échelle commune (comparaison), ou un
    # refus (spec 85 : la table choisit une preuve à deux graphiques).
    fiche = p.publier(demande_de(diapositive(["mensuel", "taux-mensuel"])))

    d = par_chemin(p.json_de(fiche, "support.json"), D0)
    assert d.get("gabarit", "preuve") == "preuve"
    assert len(d["graphiques"]) == 2
    assert par_chemin(p.lire(fiche), D0).get("echelle") is None


def test_des_points_sans_autant_d_encadres_ne_donnent_pas_une_recommandation(
    p: Projet78,
) -> None:
    # Bug attrapé : une action sans levier, ou un levier sans action, dessinés face à face parce
    # que le modèle a nommé `recommandation` (spec 85 : la table exige autant d'encadrés).
    def recommandation(*lignes: int) -> dict[str, Any]:
        return diapositive(
            "par-zone",
            gabarit="recommandation",
            points=["Renforcer Nordqx", "Relancer Estqx"],
            encadres=[encadre(ligne=k) for k in lignes],
        )

    temoin = p.publier(demande_de(recommandation(1, 3)))
    assert gabarit_publie(p, temoin, D0)[0] == "recommandation"
    p.effacer_supports()

    fiche = p.publier(demande_de(recommandation(1)))

    assert gabarit_publie(p, fiche, D0) == ("preuve", "moteur")


# --- Disposition et étiquettes ------------------------------------------------------------------


def _etiquettes(d: dict[str, Any]) -> list[str]:
    graphiques = d.get("graphiques") or []
    if "etiquettes" in d:
        return [d["etiquettes"]] * len(graphiques)
    return [g.get("etiquettes") for g in graphiques]


CAS_DISPOSITION = [
    pytest.param(diapositive("par-zone"), "graphique", ["directes"], id="preuve-seule"),
    pytest.param(
        diapositive("par-zone", commentaire="Nordqx fait 3200."),
        "graphique_commentaire",
        ["directes"],
        id="preuve-commentaire",
    ),
    pytest.param(
        diapositive("par-zone", commentaire="Nordqx fait 3200.", encadres=[encadre()]),
        "graphique_encadres",
        ["directes"],
        id="preuve-encadres",
    ),
    pytest.param(diapositive("zone-mois"), "graphique", ["directes"], id="trois-series"),
    pytest.param(diapositive("ville-mois"), "graphique", ["legende"], id="quatre-series"),
    pytest.param(
        diapositive(["mensuel", "mensuel-nord"]),
        "deux_graphiques",
        ["directes", "directes"],
        id="comparaison",
    ),
    pytest.param(
        diapositive(
            "par-zone",
            points=["Renforcer Nordqx", "Relancer Estqx"],
            encadres=[encadre(ligne=1), encadre(ligne=3)],
        ),
        "actions_leviers",
        None,
        id="recommandation",
    ),
]


@pytest.mark.parametrize(("diapo", "disposition", "etiquettes"), CAS_DISPOSITION)
def test_chaque_diapositive_du_format_2_porte_sa_disposition_et_ses_etiquettes(
    p: Projet78, diapo: dict[str, Any], disposition: str, etiquettes: list[str] | None
) -> None:
    # Bug attrapé : une disposition qui ignore le commentaire ou les encadrés (le web place le
    # graphique sur la colonne du texte), ou une légende pour une seule série.
    contexte = [diapositive("par-zone", encadres=[encadre()]), diapositive("mensuel"), heros()]
    fiche = p.publier(demande_de(diapo, *contexte))

    ecrit = p.json_de(fiche, "support.json")
    assert ecrit["format"] == 2
    d = par_chemin(ecrit, D0)
    assert d["disposition"] == disposition
    if etiquettes is not None:
        assert _etiquettes(d) == etiquettes
    for autre in ecrit["diapositives"]:
        if autre["gabarit"] not in ("couverture", "sommaire", "intercalaire", "conclusion"):
            assert autre.get("disposition") in DISPOSITIONS, autre


def test_un_chiffre_heros_choisi_par_jev_porte_la_disposition_heros(
    p: Projet78, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : un héros dessiné avec la disposition d'une preuve (le web place un graphique
    # vide), une fois choisi par Jev (spec 85).
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)

    fiche = p.publier(
        demande_de(diapositive("mensuel"), diapositive("par-zone", encadres=[encadre()])),
        classifieur=ClassifieurGabarit("chiffre_heros", 0.9),
    )

    d = par_chemin(p.json_de(fiche, "support.json"), D0)
    assert (d["gabarit"], d["disposition"]) == ("chiffre_heros", "heros")


def test_une_synthese_envoyee_porte_la_disposition_rangee(p: Projet78) -> None:
    # Bug attrapé : la synthèse du support sans disposition (le web ne sait pas la placer).
    fiche = p.publier(
        demande_de(diapositive("par-zone"), diapositive("mensuel")) | {"synthese": synthese()}
    )

    ecrit = p.json_de(fiche, "support.json")
    (lue,) = [d for d in ecrit["diapositives"] if d.get("gabarit") == "synthese"]
    assert lue["disposition"] == "rangee"


def test_une_preuve_en_petits_multiples_prend_la_pleine_largeur(p: Projet78) -> None:
    # Bug attrapé : des petits multiples serrés dans la colonne d'un graphique à commentaire.
    # Dépend de la composition `petits_multiples` (spec 77), choisie ici par l'utilisateur
    # (spec 85 : le modèle ne la nomme plus).
    fiche = p.publier(
        demande_de(
            diapositive("zone-mois", commentaire="Chaque zone."),
            diapositive("par-zone", encadres=[encadre()]),
        )
    )

    suivante = supports.changer_composition(
        p.racine, p.id, fiche["support"], f"{D0}.graphiques[0]", "petits_multiples"
    )

    assert par_chemin(p.json_de(suivante, "support.json"), D0)["disposition"] == "pleine_largeur"


# --- Variété : GABARIT_REPETE -----------------------------------------------------------------

REPETE_D2 = (
    f"GABARIT_REPETE : {D2} : trois diapositives de suite en preuve et barres ; "
    "varie le gabarit ou la composition."
)
EN_BARRES = ("par-zone", "par-ville", "taux-par-zone", "marge-par-zone")
TITRES_EN_BARRES = (
    "Nordqx mène les zones",
    "Vaqx mène les villes",
    "Le taux varie",
    "La marge varie",
)


def en_barres(n: int, annexe_en: int | None = None) -> dict[str, Any]:
    diapos = [
        diapositive(a, titre=t, composition="barres")
        for a, t in zip(EN_BARRES[:n], TITRES_EN_BARRES, strict=False)
    ]
    if annexe_en is not None:
        diapos[annexe_en]["annexe"] = True
    return demande_de(*diapos)


@pytest.mark.parametrize("n", [3, 4])
def test_trois_diapositives_de_suite_au_meme_gabarit_donnent_un_seul_gabarit_repete(
    p: Projet78, n: int
) -> None:
    # Bug attrapé : l'avertissement répété à chaque diapositive de plus, posé sur la première,
    # écrit dans la fiche (le lecteur verrait une consigne au modèle) ou bloquant.
    resultat = p.composer(en_barres(n))

    assert resultat.ok, resultat.texte
    assert REPETE_D2 in resultat.texte
    assert resultat.texte.count("GABARIT_REPETE") == 1
    fiche = resultat.fiche
    assert "GABARIT_REPETE" not in p.brut(fiche, "fiche.json")
    assert "GABARIT_REPETE" not in p.brut(fiche, "support.json")


@pytest.mark.parametrize(
    "demande",
    [pytest.param(en_barres(2), id="deux"), pytest.param(en_barres(3, 2), id="annexe-troisieme")],
)
def test_deux_diapositives_ou_une_annexe_en_troisieme_ne_donnent_aucun_gabarit_repete(
    p: Projet78, demande: dict[str, Any]
) -> None:
    # Bug attrapé : un compte qui part de deux, ou qui mêle les annexes à l'ordre de lecture.
    assert "GABARIT_REPETE" in p.composer(en_barres(3)).texte

    resultat = p.composer(demande)

    assert resultat.ok, resultat.texte
    assert "GABARIT_REPETE" not in resultat.texte


def test_une_diapositive_depliee_par_repeter_par_ne_compte_pas_dans_la_suite(p: Projet78) -> None:
    # Bug attrapé : une répétition sur trois zones signalée comme trois diapositives
    # identiques. Dépend de `repeter_par` (spec 77).
    assert "GABARIT_REPETE" in p.composer(en_barres(3)).texte

    resultat = p.composer(
        demande_de(diapositive("zone-mois", composition="barres", repeter_par="zone_qzx"))
    )

    assert resultat.ok, resultat.texte
    assert "GABARIT_REPETE" not in resultat.texte


# --- Jev choisit le gabarit ---------------------------------------------------------------------


class ClassifieurGabarit(Runnable[dict, ClassifierResponse]):
    """Faux Jev : une question dont les options sont des gabarits reçoit `gabarit` (sinon la
    première option) ; une question de composition reçoit sa première option. Chaque réponse
    a la confiance `confiance`."""

    def __init__(self, gabarit: str = "chiffre_heros", confiance: float = 0.8) -> None:
        self.gabarit = gabarit
        self.confiance = confiance
        self.requetes: list[dict[str, Any]] = []

    @property
    def appels(self) -> int:
        return len(self.requetes)

    @staticmethod
    def options(question: Any) -> list[str]:
        criteres = question.get("criteria") if isinstance(question, dict) else question.criteria
        return list(dict(criteres or {}))

    @classmethod
    def est_gabarit(cls, question: Any) -> bool:
        options = cls.options(question)
        return bool(options) and set(options) <= set(GABARITS)

    def questions_gabarit(self, requete: dict[str, Any] | None = None) -> list[Any]:
        requetes = [requete] if requete is not None else self.requetes
        return [q for r in requetes for q in dict(r["questions"]).values() if self.est_gabarit(q)]

    def questions_composition(self, requete: dict[str, Any]) -> list[Any]:
        return [
            q
            for q in dict(requete["questions"]).values()
            if set(self.options(q)) <= set(decisions.CRITERES_COMPOSITION)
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
        return ClassifierResponse(model="faux-jev-78", answers=reponses)

    async def ainvoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        return self.invoke(input, config, **kwargs)


def texte_de(valeur: Any) -> str:
    def defaut(objet: Any) -> Any:
        return objet.model_dump() if hasattr(objet, "model_dump") else str(objet)

    return json.dumps(valeur, default=defaut, ensure_ascii=False)


def demande_jev(**champs_mois: Any) -> dict[str, Any]:
    """D0 : le montant par zone (seul `preuve` est valide, aucune question). D1 : le montant
    mensuel (`preuve` et `chiffre_heros` valides, une question)."""
    mois = {"titre": "Avril atteint 2089", **champs_mois}
    return demande_de(
        diapositive("par-zone", titre="Nordqx mène les zones"), diapositive("mensuel", **mois)
    )


def gabarit_publie(p: Projet78, fiche: dict[str, Any], chemin: str = D1) -> tuple[str, str | None]:
    d = par_chemin(p.json_de(fiche, "support.json"), chemin)
    rejeu = p.json_de(fiche, "rejeu.json")
    return d.get("gabarit", "preuve"), (rejeu.get("origines_gabarits") or {}).get(chemin)


@pytest.mark.parametrize(
    ("confiance", "attendu"),
    [
        pytest.param(0.8, ("chiffre_heros", "jev"), id="0.8"),
        pytest.param(0.6, ("chiffre_heros", "jev"), id="seuil-inclus"),
        pytest.param(0.5, ("preuve", "moteur"), id="0.5"),
    ],
)
def test_en_actif_jev_publie_son_gabarit_au_dessus_du_seuil_et_preuve_reste_en_dessous(
    p: Projet78, monkeypatch: pytest.MonkeyPatch, confiance: float, attendu: tuple[str, str]
) -> None:
    # Bug attrapé : la réponse de Jev publiée quelle que soit sa confiance, jamais publiée,
    # origine restée `regle`, ou une question posée pour une diapositive à un seul gabarit.
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)
    assert vars(config).get("SEUIL_JEV_GABARIT") == pytest.approx(0.6)
    jev = ClassifieurGabarit("chiffre_heros", confiance)

    fiche = p.publier(demande_jev(), classifieur=jev)

    (question,) = jev.questions_gabarit()
    assert set(jev.options(question)) == {"preuve", "chiffre_heros"}
    assert gabarit_publie(p, fiche) == attendu
    if attendu[1] == "jev":
        assert p.json_de(fiche, "rejeu.json")["gabarits"][D1] == "chiffre_heros"
    assert gabarit_publie(p, fiche, D0)[0] == "preuve"


def test_en_ombre_la_reponse_de_jev_est_au_journal_et_preuve_est_publiee(
    p: Projet78, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : en ombre, le gabarit de Jev publié, ou rien noté au journal (pas de mesure
    # d'accord avant le passage en actif).
    monkeypatch.setattr(config, "JEV_GABARIT", "ombre", raising=False)
    jev = ClassifieurGabarit("chiffre_heros", 0.8)

    fiche = p.publier(demande_jev(), classifieur=jev)

    assert jev.appels == 1
    assert gabarit_publie(p, fiche)[0] == "preuve"
    assert p.evenements_gabarit() == [
        {
            "decision": "gabarit",
            "cible": D1,
            "reponse": "chiffre_heros",
            "probabilite": pytest.approx(0.8),
            "code": "preuve",
        }
    ]
    journal_brut = (p.dossier / "journal.jsonl").read_text(encoding="utf-8")
    assert "Avril" not in journal_brut and "2089" not in journal_brut
    assert "gabarit" in journal.DECISIONS_JEV


def test_en_coupe_aucune_question_de_gabarit(p: Projet78, monkeypatch: pytest.MonkeyPatch) -> None:
    # Bug attrapé : Jev consulté en mode coupé.
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)
    temoin = ClassifieurGabarit("preuve", 0.99)
    p.publier(demande_jev(), classifieur=temoin)
    assert len(temoin.questions_gabarit()) == 1
    monkeypatch.setattr(config, "JEV_GABARIT", "coupe", raising=False)
    jev = ClassifieurGabarit("preuve", 0.99)

    fiche = p.publier(demande_jev(), classifieur=jev)

    assert jev.questions_gabarit() == []
    assert gabarit_publie(p, fiche) == ("preuve", "moteur")


@pytest.mark.parametrize("envoye", ["preuve", "chiffre_heros"])
def test_un_gabarit_envoye_par_le_modele_n_empeche_pas_la_question_de_jev(
    p: Projet78, monkeypatch: pytest.MonkeyPatch, envoye: str
) -> None:
    # Bug attrapé (spec 85) : un gabarit envoyé par habitude fait encore taire Jev, ou l'emporte
    # (origine `modele`).
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)
    jev = ClassifieurGabarit("chiffre_heros", 0.9)

    fiche = p.publier(demande_jev(gabarit=envoye), classifieur=jev)

    assert len(jev.questions_gabarit()) == 1
    assert gabarit_publie(p, fiche) == ("chiffre_heros", "jev")


def test_la_question_de_gabarit_n_envoie_ni_valeur_ni_nombre_du_titre_ni_nom_de_colonne(
    p: Projet78, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : le titre brut (2089), le commentaire, un nom de colonne ou une cellule
    # envoyés au service externe.
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)
    jev = ClassifieurGabarit("chiffre_heros", 0.8)

    p.publier(
        demande_jev(commentaire="Le mois marqueur-commentaire-qzx remonte.", cle=True),
        classifieur=jev,
    )

    (requete,) = jev.requetes
    texte = texte_de(requete)
    assert "Avril atteint" in texte_de(requete.get("state"))
    for interdit in (*CELLULES, *NOMS_DE_COLONNES, "marqueur-commentaire-qzx"):
        assert interdit not in texte, interdit


def test_les_questions_de_gabarit_partent_dans_la_requete_des_questions_de_composition(
    p: Projet78, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : une requête de plus par support (ou par diapositive) pour le gabarit.
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)
    monkeypatch.setattr(config, "JEV_COMPOSITION", "actif", raising=False)
    jev = ClassifieurGabarit("chiffre_heros", 0.8)

    p.publier(demande_jev(), classifieur=jev)

    (requete,) = jev.requetes
    assert len(jev.questions_gabarit(requete)) == 1
    assert len(jev.questions_composition(requete)) >= 1


def _masquage_illisible(p: Projet78) -> None:
    projets.ajouter_source(p.racine, p.id, "clients.csv", b"nom,ville\nAlice,Paris\n")
    contrat = contrats.lire_contrat(p.racine, p.id, "clients")
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] == "nom"
    contrats.definir_contrat(p.racine, p.id, "clients", contrat)
    (p.dossier / "sources" / "clients.csv").write_bytes(b"\xff\xfe\x00illisible")


@pytest.mark.parametrize(
    "garde",
    [
        pytest.param(lambda p: p.sensible("ville_qzx"), id="titre-sensible"),
        pytest.param(_masquage_illisible, id="masquage-illisible"),
        pytest.param(
            lambda p: projets.definir_sensibilite(p.racine, p.id, True), id="projet-sensible"
        ),
    ],
)
def test_une_garde_de_la_spec_56_empeche_toute_question_de_gabarit(
    p: Projet78, monkeypatch: pytest.MonkeyPatch, garde: Any
) -> None:
    # Bug attrapé : une ville sensible nommée par le titre, ou les titres d'un projet sensible,
    # envoyés au service externe pour choisir un gabarit.
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)
    demande = demande_jev(titre="Vaqx tire le dernier mois")
    temoin = ClassifieurGabarit("chiffre_heros", 0.95)
    p.publier(demande, classifieur=temoin)
    assert len(temoin.questions_gabarit()) == 1
    evenements = len(p.evenements_gabarit())
    garde(p)
    jev = ClassifieurGabarit("chiffre_heros", 0.95)

    resultat = p.composer(demande, classifieur=jev)

    assert jev.appels == 0
    assert len(p.evenements_gabarit()) == evenements
    if resultat.ok:
        assert gabarit_publie(p, resultat.fiche)[0] == "preuve"


def test_rejeu_edition_restauration_et_changement_de_composition_gardent_le_gabarit_sans_jev(
    p: Projet78, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : Jev réinterrogé à chaque version (le gabarit change sans demande), ou le
    # gabarit et son origine perdus par `rejeu.json`.
    monkeypatch.setattr(config, "JEV_GABARIT", "actif", raising=False)
    fiche = p.publier(demande_jev(), classifieur=ClassifieurGabarit("chiffre_heros", 0.9))
    support = fiche["support"]
    assert gabarit_publie(p, fiche) == ("chiffre_heros", "jev")
    evenements = len(p.evenements_gabarit())
    espion = ClassifieurGabarit("preuve", 0.99)
    graphe = build_graphe_projet(p.racine, classifieur=espion)

    def action(**entree: Any) -> dict[str, Any]:
        sortie = graphe.invoke({"projet": p.id, **entree})
        assert sortie["ok"], sortie["erreur"]
        return sortie["resultat"]

    def version(n: int) -> dict[str, Any]:
        return {"support": support, "version": n}

    action(
        action="modifier_textes",
        support=support,
        version=1,
        modifications=[{"chemin": "conclusion[0]", "texte": "Suivre Estqx"}],
    )
    assert gabarit_publie(p, version(2)) == ("chiffre_heros", "jev")
    action(action="restaurer_version", support=support, version=1)
    assert gabarit_publie(p, version(3)) == ("chiffre_heros", "jev")
    automatisation = automatisations.creer(p.racine, p.id, support, 3)
    rejoue = action(action="rejouer", automatisation=automatisation["id"], corrections={})
    assert rejoue["etat"] == "publie"
    assert gabarit_publie(p, version(4)) == ("chiffre_heros", "jev")
    action(
        action="changer_composition",
        support=support,
        chemin=f"{D0}.graphiques[0]",
        composition="anneau",
    )
    assert gabarit_publie(p, version(5)) == ("chiffre_heros", "jev")
    assert p.json_de(version(5), "rejeu.json")["gabarits"][D1] == "chiffre_heros"

    assert espion.appels == 0
    assert len(p.evenements_gabarit()) == evenements


def config_neuve(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    """Une copie de `config` chargée sans `CONSTAT_*` hérité."""
    for nom in [n for n in os.environ if n.startswith("CONSTAT_")]:
        monkeypatch.delenv(nom)
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location("constat.config_neuve_78", config.__file__)
    assert spec is not None and spec.loader is not None
    neuve = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(neuve)
    return neuve


def test_les_trois_decisions_jev_de_la_spec_sont_en_ombre_par_defaut(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Bug attrapé : le gabarit de Jev actif d'office (avant l'eval de 8 sur 10), ou un seuil
    # codé ailleurs que dans `config`.
    defaut = vars(config_neuve(monkeypatch, tmp_path))

    assert defaut.get("JEV_GABARIT") == "ombre"
    assert defaut.get("JEV_COMPOSITION_DEMANDEE") == "ombre"
    assert defaut.get("JEV_REPETITION_DEMANDEE") == "ombre"
    assert defaut.get("SEUIL_JEV_GABARIT") == pytest.approx(0.6)


# --- Jev lit la demande de l'utilisateur (batterie du tour) ------------------------------------


class ClassifieurTour(Runnable[dict, ClassifierResponse]):
    """Faux Jev du tour : la garde dit « dans le périmètre », `composition_demandee` répond
    `anneau` (0,9), `repetition_demandee` oui (0,8)."""

    def __init__(self) -> None:
        self.requetes: list[dict[str, Any]] = []

    @property
    def appels(self) -> int:
        return len(self.requetes)

    def _repondre(self, id_question: str, question: Any) -> Any:
        if id_question == "perimetre":
            return NoulAnswer(type="noul", noul=0.9)
        if id_question == "repetition_demandee":
            return NoulAnswer(type="noul", noul=0.8)
        options = ClassifieurGabarit.options(question)
        choix = "anneau" if "anneau" in options else options[0]
        reste = 0.1 / max(len(options) - 1, 1)
        return ChoiceAnswer(
            type="choice",
            choice=choix,
            probabilities={o: 0.9 if o == choix else reste for o in options},
            confidence=0.9,
        )

    def invoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        self.requetes.append(input)
        questions = dict(input.get("questions") or {})
        reponses = {id_q: self._repondre(id_q, q) for id_q, q in questions.items()}
        return ClassifierResponse(model="faux-jev-78-tour", answers=reponses)

    async def ainvoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        return self.invoke(input, config, **kwargs)


MESSAGE_TOUR = "Quel est le montant total de la période marqueur-tour-qzx ?"


def _tour(racine: Path, id_projet: str, faux_modele: Any) -> tuple[dict, Any, ClassifieurTour]:
    modele = faux_modele("Réponse finale.")
    jev = ClassifieurTour()
    agent = build_agent(modele, racine=racine, classifieur=jev)
    entree = {"messages": [{"role": "user", "content": MESSAGE_TOUR}], "projet": id_projet}
    return agent.invoke(entree), modele, jev


def _vus(messages: list[BaseMessage]) -> list[tuple[str, str]]:
    return [(type(m).__name__, str(m.content)) for m in messages]


def _evenements_tour(dossier: Path) -> dict[str, dict[str, Any]]:
    chemin = dossier / "journal.jsonl"
    if not chemin.is_file():
        return {}
    tous = [json.loads(x) for x in chemin.read_text(encoding="utf-8").splitlines() if x]
    return {
        e["details"]["decision"]: e["details"]
        for e in tous
        if e.get("type") == "jev"
        and e["details"].get("decision") in ("composition_demandee", "repetition_demandee")
    }


@pytest.fixture
def projet_tour(p: Projet78, monkeypatch: pytest.MonkeyPatch) -> Projet78:
    monkeypatch.setattr(config, "DECISIONS_ACTIVES", True, raising=False)
    monkeypatch.setattr(config, "SEUIL_HORS_SUJET", 0.15, raising=False)
    monkeypatch.setattr(config, "MIN_CARACTERES_GARDE", 12, raising=False)
    return p


@pytest.mark.parametrize("mode", ["ombre", "actif"])
def test_au_tour_composition_et_repetition_demandees_partent_avec_la_garde_et_ne_changent_rien(
    projet_tour: Projet78, monkeypatch: pytest.MonkeyPatch, faux_modele: Any, mode: str
) -> None:
    # Bug attrapé : une requête de plus par tour, une réponse de Jev qui glisse une consigne au
    # modèle (même en actif, hors périmètre), ou une décision jamais journalisée.
    p = projet_tour
    _, temoin_modele, temoin = _tour(p.racine, p.id, faux_modele)
    assert set(dict(temoin.requetes[0]["questions"])) == {"perimetre"}
    for decision in ("COMPOSITION_DEMANDEE", "REPETITION_DEMANDEE"):
        monkeypatch.setattr(config, f"JEV_{decision}", mode, raising=False)

    resultat, modele, jev = _tour(p.racine, p.id, faux_modele)

    assert jev.appels == 1
    questions = dict(jev.requetes[0]["questions"])
    assert set(questions) == {"perimetre", "composition_demandee", "repetition_demandee"}
    options = ClassifieurGabarit.options(questions["composition_demandee"])
    assert {"anneau", "aire", "courbe", "aucune"} <= set(options)
    assert not set(options) & set(GABARITS) - {"aucune"}
    assert _vus(modele.recus[0]) == _vus(temoin_modele.recus[0])
    assert resultat["messages"][-1].content == "Réponse finale."
    assert {"composition_demandee", "repetition_demandee"} <= set(resultat["decisions_du_tour"])
    evenements = _evenements_tour(p.dossier)
    assert set(evenements) == {"composition_demandee", "repetition_demandee"}
    composition = evenements["composition_demandee"]
    assert (composition["cible"], composition["reponse"], composition["code"]) == (
        "message",
        "anneau",
        "aucune",
    )
    assert evenements["repetition_demandee"]["cible"] == "message"
    assert "marqueur-tour-qzx" not in (p.dossier / "journal.jsonl").read_text(encoding="utf-8")


def test_au_tour_en_coupe_composition_et_repetition_demandees_ne_partent_pas(
    projet_tour: Projet78, monkeypatch: pytest.MonkeyPatch, faux_modele: Any
) -> None:
    # Bug attrapé : les deux questions posées malgré le mode coupé (coût et fuite inutiles).
    p = projet_tour
    for decision in ("COMPOSITION_DEMANDEE", "REPETITION_DEMANDEE"):
        monkeypatch.setattr(config, f"JEV_{decision}", "ombre", raising=False)
    _, _, temoin = _tour(p.racine, p.id, faux_modele)
    assert "composition_demandee" in dict(temoin.requetes[0]["questions"])
    for decision in ("COMPOSITION_DEMANDEE", "REPETITION_DEMANDEE"):
        monkeypatch.setattr(config, f"JEV_{decision}", "coupe", raising=False)
    (p.dossier / "journal.jsonl").unlink(missing_ok=True)

    _, _, jev = _tour(p.racine, p.id, faux_modele)

    assert set(dict(jev.requetes[0]["questions"])) == {"perimetre"}
    assert _evenements_tour(p.dossier) == {}


# --- Contexte fixe ------------------------------------------------------------------------------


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


@pytest.mark.parametrize("mesure_compilee", [False, True], ids=["mesure-coupee", "mesure-active"])
def test_le_contexte_fixe_avec_encadres_et_points_sans_gabarit_reste_sous_son_plafond(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mesure_compilee: bool
) -> None:
    # Bug attrapé (spec 85) : `gabarit` laissé au schéma (le modèle nomme encore une mise en page
    # à l'aveugle), ou des descriptions longues qui passent le plafond.
    monkeypatch.setattr(config, "MESURE_COMPILEE", mesure_compilee, raising=False)
    schemas = [convert_to_openai_tool(o) for o in creer_outils(tmp_path)]

    taille = len(SYSTEM_PROMPT) + sum(len(json.dumps(s, ensure_ascii=False)) for s in schemas)
    plafond = PLAFOND_CONTEXTE_FIXE_MESURE if mesure_compilee else PLAFOND_CONTEXTE_FIXE
    assert taille <= plafond, taille
    composer_support = next(s for s in schemas if s["function"]["name"] == "composer_support")
    (proprietes,) = _proprietes_des_diapositives(composer_support)
    assert {"encadres", "points"} <= set(proprietes)
    assert "gabarit" not in proprietes
