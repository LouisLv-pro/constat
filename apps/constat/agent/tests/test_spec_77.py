"""Spec 77 (transformations et répétition) : refus, preuves des nombres, lecture après un
contrat modifié, rejeu et édition, répétition, format et contexte fixe. Par `supports.composer`,
`lire_support`, `lire_preuves`, `modifier_textes`, `changer_composition` et
`automatisations.rejouer`, sur un projet construit par l'interface publique. Ni réseau ni clé.

Formes que la spec ne fixe pas et que ces tests fixent :
- un refus de transformation commence par `Support refusé, transformation impossible :` et a
  une ligne `- <chemin de la diapositive> : <transformation> …` (forme de l'exemple de la spec) ;
- un refus de répétition nomme le chemin de la diapositive ; son en-tête n'est pas fixé ;
- une cellule de preuve tirée d'une table transformée porte `analyse`, `transformation`,
  `colonne` et `ligne` (rang compté à partir de 1, comme les autres preuves) ;
- `lire_preuves` rend la table recalculée comme une entrée de `analyses` qui porte `id` (celui
  d'origine), `transformation` et `lignes` ; une cellule source masquée retire de la preuve
  toute cellule de la table transformée ;
- les diapositives dépliées par `lire_support` gardent le chemin de la diapositive du modèle.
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
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver

from constat import automatisations, config, contrats, projets, requetes, supports
from constat.graph import build_agent
from constat.prompts import SYSTEM_PROMPT
from constat.tools import creer_outils

ENTETE_REFUS = "Support refusé, transformation impossible :"
TRANSFORMATIONS = ("top_n", "part_du_total", "pivot", "base_100", "cumul")
PLAFOND_CONTEXTE_FIXE = 10_800  # décision 0041 (spec 115)
PLAFOND_CONTEXTE_FIXE_MESURE = 11_600  # mesure compilée active (décision 0041, spec 115)
ZONES = ["Zorglub", "Qwxtown", "Plxland"]  # ordre de première apparition dans `ca-zone-mois`

# (zone, ville, mois, ca, stock, taux). Par zone : Zorglub 435, Qwxtown 365, Plxland 200 (total
# 1000, parts 43,5 / 36,5 / 20). Par mois : 345, 335, 320 (cumul 345, 680, 1000). Par ville :
# Vxqa 225, Vxqb 210, Kwyb 185, Kwya 180, Snra 100, Snrb 100 (deux premières, Autres 565).
LIGNES: list[tuple[str, str, str, int, int, float]] = [
    ("Zorglub", "Vxqa", "2026-01", 80, 501, 12.5),
    ("Zorglub", "Vxqa", "2026-02", 75, 502, 13.5),
    ("Zorglub", "Vxqa", "2026-03", 70, 503, 14.5),
    ("Zorglub", "Vxqb", "2026-01", 75, 504, 11.5),
    ("Zorglub", "Vxqb", "2026-02", 70, 505, 10.5),
    ("Zorglub", "Vxqb", "2026-03", 65, 506, 9.5),
    ("Qwxtown", "Kwya", "2026-01", 65, 507, 8.5),
    ("Qwxtown", "Kwya", "2026-02", 60, 508, 7.5),
    ("Qwxtown", "Kwya", "2026-03", 55, 509, 6.5),
    ("Qwxtown", "Kwyb", "2026-01", 60, 510, 5.5),
    ("Qwxtown", "Kwyb", "2026-02", 65, 511, 4.5),
    ("Qwxtown", "Kwyb", "2026-03", 60, 512, 3.5),
    ("Plxland", "Snra", "2026-01", 35, 513, 2.5),
    ("Plxland", "Snra", "2026-02", 30, 514, 1.5),
    ("Plxland", "Snra", "2026-03", 35, 515, 16.5),
    ("Plxland", "Snrb", "2026-01", 30, 516, 17.5),
    ("Plxland", "Snrb", "2026-02", 35, 517, 18.5),
    ("Plxland", "Snrb", "2026-03", 35, 518, 19.5),
]

ANALYSES = {
    "ca-par-zone": "SELECT zone, sum(ca) AS ca FROM ventes GROUP BY zone ORDER BY ca DESC",
    "ca-par-ville": "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ville",
    "stock-par-zone": "SELECT zone, sum(stock) AS stock FROM ventes GROUP BY zone ORDER BY zone",
    "taux-par-zone": "SELECT zone, avg(taux) AS taux FROM ventes GROUP BY zone ORDER BY zone",
    "taux-zone-ville": (
        "SELECT zone, ville, avg(taux) AS taux FROM ventes GROUP BY zone, ville "
        "ORDER BY zone, ville"
    ),
    "ca-mensuel": "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois ORDER BY ca",
    "stock-mensuel": "SELECT mois, sum(stock) AS stock FROM ventes GROUP BY mois ORDER BY mois",
    "taux-mensuel": "SELECT mois, avg(taux) AS taux FROM ventes GROUP BY mois ORDER BY mois",
    "objectif-mensuel": "SELECT mois, 777 AS objectif FROM ventes GROUP BY mois ORDER BY mois",
    "ecart-par-zone": ("SELECT zone, sum(ca) - 400 AS ca FROM ventes GROUP BY zone ORDER BY zone"),
    "ca-janvier-nul": (
        "SELECT mois, sum(CASE WHEN mois = '2026-01' THEN 0 ELSE ca END) AS ca FROM ventes "
        "GROUP BY mois ORDER BY mois"
    ),
    "ca-zone-ville-brut": "SELECT zone, ville, ca FROM ventes ORDER BY zone, ville",
    "ca-zone-ville": (
        "SELECT zone, ville, sum(ca) AS ca FROM ventes GROUP BY zone, ville "
        "ORDER BY zone DESC, ville"
    ),
    "ca-zone-mois": (
        "SELECT zone, mois, sum(ca) AS ca FROM ventes GROUP BY zone, mois ORDER BY zone DESC, mois"
    ),
    "ca-une-zone": (
        "SELECT zone, mois, sum(ca) AS ca FROM ventes WHERE zone = 'Zorglub' "
        "GROUP BY zone, mois ORDER BY mois"
    ),
    "ca-taux-par-ville": (
        "SELECT ville, sum(ca) AS ca, avg(taux) AS taux FROM ventes GROUP BY ville ORDER BY ville"
    ),
}


# --- Projet ------------------------------------------------------------------------------------


class Projet77:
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
        ecrivain.writerow(("zone", "ville", "mois", "ca", "stock", "taux"))
        ecrivain.writerows(lignes)
        projets.ajouter_source(self.racine, self.id, "ventes.csv", f.getvalue().encode("utf-8"))

    def contrat(self, **colonnes: dict[str, Any]) -> None:
        """Modifie des colonnes du contrat de `ventes` : `ca={"sensible": True}`."""
        contrat = contrats.lire_contrat(self.racine, self.id, "ventes")
        for colonne in contrat["colonnes"]:
            colonne.update(colonnes.get(colonne["nom"], {}))
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat)

    def sensible(self, *noms: str) -> None:
        self.contrat(**{nom: {"sensible": True} for nom in noms})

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

    def json_de(self, support: str, n: int, nom: str) -> dict[str, Any]:
        return json.loads((self.version(support, n) / nom).read_text(encoding="utf-8"))

    def lire(self, support: str, n: int) -> dict[str, Any]:
        return supports.lire_support(self.racine, self.id, support, n)["support"]

    def rien_de_publie(self) -> bool:
        return list((self.dossier / "supports").glob("*/v*")) == []


def construire(racine: Path) -> Projet77:
    p = Projet77(racine)
    p.deposer(LIGNES)
    p.contrat(
        stock={"additivite": "semi_additive", "non_additive_sur": "mois"},
        taux={"additivite": "non_additive", "agregation": "moyenne"},
    )
    for id_analyse, sql in ANALYSES.items():
        p.interroger(id_analyse, sql)
    return p


def copie(source: Projet77, tmp_path: Path) -> Projet77:
    racine = tmp_path / "donnees"
    shutil.copytree(source.racine, racine)
    return Projet77(racine, id_projet=source.id)


@pytest.fixture(scope="module")
def base_fige(tmp_path_factory: pytest.TempPathFactory) -> Projet77:
    return construire(tmp_path_factory.mktemp("base77") / "donnees")


@pytest.fixture
def p(base_fige: Projet77, tmp_path: Path) -> Projet77:
    return copie(base_fige, tmp_path)


@pytest.fixture(scope="module")
def sensible_fige(tmp_path_factory: pytest.TempPathFactory) -> Projet77:
    """`ville` sensible au contrat, puis trois analyses : une verrouillée (la ville passe par
    une fonction), une masquée (la ville sort telle quelle), une à côté de la ville masquée."""
    p = construire(tmp_path_factory.mktemp("sensible77") / "donnees")
    p.sensible("ville")
    p.interroger(
        "ca-verrouille",
        "SELECT zone, upper(ville) AS v, sum(ca) AS ca FROM ventes GROUP BY 1, 2 ORDER BY 1, 2",
    )
    p.interroger(
        "ca-ville-masquee", "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ville"
    )
    p.interroger(
        "ca-zone-ville-masquee",
        "SELECT zone, ville, sum(ca) AS ca FROM ventes GROUP BY zone, ville ORDER BY zone, ville",
    )
    return p


@pytest.fixture
def ps(sensible_fige: Projet77, tmp_path: Path) -> Projet77:
    return copie(sensible_fige, tmp_path)


def diapositive(analyse: str | list[str], titre: str = "Les ventes changent", **champs: Any):
    source = {"analyses": analyse} if isinstance(analyse, list) else {"analyse": analyse}
    return {**source, "titre": titre, "polarite": "HIGHER_IS_BETTER", **champs}


def demande_de(*diapositives: dict[str, Any], titre: str = "Bilan des zones") -> dict[str, Any]:
    return {
        "titre": titre,
        "sections": [{"titre": "Activité", "diapositives": list(diapositives)}],
        "conclusion": ["Suivre les ventes"],
    }


def preuves_lues(support: dict[str, Any]) -> list[dict[str, Any]]:
    return [d for d in support["diapositives"] if d["gabarit"] == "preuve"]


def categories(g: dict[str, Any]) -> list[str]:
    return g["donnees"]["categories"]


def lignes_de_refus(texte: str, chemin: str, transformation: str) -> list[str]:
    return [
        ligne for ligne in texte.splitlines() if ligne.startswith(f"- {chemin} : {transformation} ")
    ]


def assert_refus_de_transformation(
    p: Projet77, resultat: Any, chemin: str, transformation: str
) -> None:
    assert resultat.ok is False
    assert "champ inconnu" not in resultat.texte, resultat.texte
    assert resultat.texte.startswith(ENTETE_REFUS), resultat.texte
    assert lignes_de_refus(resultat.texte, chemin, transformation), resultat.texte
    assert p.rien_de_publie()


def assert_refus_de_repetition(p: Projet77, resultat: Any, chemin: str) -> None:
    assert resultat.ok is False
    assert "champ inconnu" not in resultat.texte, resultat.texte
    assert re.search(rf"{re.escape(chemin)}(?!\w)", resultat.texte), resultat.texte
    assert p.rien_de_publie()


def nombre(texte: str) -> float | None:
    try:
        return float(texte.replace(" ", "").replace(chr(0x202F), "").replace(",", "."))
    except ValueError:
        return None


# --- Refus d'une transformation -----------------------------------------------------------------

D0 = "sections[0].diapositives[0]"
D1 = "sections[0].diapositives[1]"


@pytest.mark.parametrize(
    ("transformation", "analyse", "temoin"),
    [
        pytest.param("top_n", "stock-par-zone", "ca-par-zone", id="top_n-semi-additive"),
        pytest.param("top_n", "taux-par-zone", "ca-par-zone", id="top_n-non-additive"),
        pytest.param("part_du_total", "stock-par-zone", "ca-par-zone", id="part-semi-additive"),
        pytest.param("part_du_total", "taux-par-zone", "ca-par-zone", id="part-non-additive"),
        pytest.param("cumul", "stock-mensuel", "ca-mensuel", id="cumul-semi-additive"),
        pytest.param("cumul", "taux-mensuel", "ca-mensuel", id="cumul-non-additive"),
        pytest.param("part_du_total", "ecart-par-zone", "ca-par-zone", id="part-valeur-negative"),
        pytest.param("base_100", "ca-janvier-nul", "ca-mensuel", id="base-100-premiere-nulle"),
        pytest.param("pivot", "ca-zone-ville-brut", "ca-zone-ville", id="pivot-couples-en-double"),
    ],
)
def test_une_transformation_dont_l_exigence_n_est_pas_tenue_est_ignoree_et_le_retour_le_dit(
    p: Projet77, transformation: str, analyse: str, temoin: str
) -> None:
    # Bug attrapé : un top_n qui somme des stocks, une part de taux, une base 100 divisée par
    # zéro, un pivot qui garde une case sur deux : un graphique faux, publié. Spec 85
    # (amendement) : la diapositive est publiée sans la transformation, et le retour le dit.
    resultat = p.composer(demande_de(diapositive(analyse, transformation=transformation)))

    assert resultat.ok, resultat.texte
    assert [
        ligne
        for ligne in resultat.texte.splitlines()
        if ligne.startswith(f"TRANSFORMATION_IGNOREE : {D0} : {transformation} ")
    ], resultat.texte
    rejeu = p.json_de("bilan-des-zones", 1, "rejeu.json")
    assert "transformation" not in rejeu["demande"]["sections"][0]["diapositives"][0]
    temoin_publie = p.composer(demande_de(diapositive(temoin, transformation=transformation)))
    assert temoin_publie.ok
    assert "TRANSFORMATION_IGNOREE" not in temoin_publie.texte


def test_la_transformation_ignoree_nomme_le_chemin_et_les_possibles_sans_colonne_ni_valeur(
    p: Projet77,
) -> None:
    # Bug attrapé : la ligne explique avec le nom de la mesure ou une valeur (une modalité peut
    # être sensible), ou ne dit pas quelle transformation reste possible. Spec 85 (amendement) :
    # une ligne du retour, plus un refus.
    d = demande_de(
        diapositive("ca-par-zone"),
        diapositive("taux-zone-ville", transformation="top_n"),
    )

    resultat = p.composer(d)

    assert resultat.ok, resultat.texte
    ligne = (
        f"TRANSFORMATION_IGNOREE : {D1} : top_n demande une mesure additive ; diapositive "
        "publiée sans transformation (possibles : pivot). Dis-le à l'utilisateur."
    )
    assert ligne in resultat.texte.splitlines(), resultat.texte
    valeurs = {str(v) for ligne in LIGNES for v in ligne}
    for interdit in ("zone", "ville", "taux", *valeurs):
        assert interdit not in ligne, interdit


@pytest.mark.parametrize(
    ("refusee", "acceptee"),
    [
        pytest.param(
            diapositive("ca-mensuel", transformation="cumul", n=3),
            diapositive("ca-mensuel", transformation="cumul"),
            id="n-sans-top_n",
        ),
        pytest.param(
            diapositive("ca-par-ville", transformation="top_n", n=1),
            diapositive("ca-par-ville", transformation="top_n", n=2),
            id="n-sous-2",
        ),
    ],
)
def test_une_transformation_hors_de_sa_forme_est_refusee(
    p: Projet77, refusee: dict[str, Any], acceptee: dict[str, Any]
) -> None:
    # Bug attrapé : `n` ignoré en silence sur un cumul ; un top_n à une ligne (« Autres » seul
    # face à une barre). Spec 85 (amendement) : la transformation sur deux analyses est ignorée
    # (test suivant).
    resultat = p.composer(demande_de(refusee))

    assert resultat.ok is False
    assert "champ inconnu" not in resultat.texte, resultat.texte
    assert D0 in resultat.texte, resultat.texte
    assert p.rien_de_publie()
    assert p.composer(demande_de(acceptee)).ok


def test_une_transformation_sur_deux_analyses_est_ignoree_et_le_retour_le_dit(p: Projet77) -> None:
    # Bug attrapé : une transformation appliquée à l'une des deux analyses seulement. Spec 85
    # (amendement) : ignorée pour les deux, la diapositive est publiée et le retour le dit.
    resultat = p.composer(
        demande_de(diapositive(["ca-par-zone", "ca-par-ville"], transformation="top_n"))
    )

    assert resultat.ok, resultat.texte
    assert f"TRANSFORMATION_IGNOREE : {D0} : top_n ne s'applique pas" in resultat.texte
    rejeu = p.json_de("bilan-des-zones", 1, "rejeu.json")
    assert "transformation" not in rejeu["demande"]["sections"][0]["diapositives"][0]


def test_n_au_plus_max_categories_moins_un(p: Projet77) -> None:
    # Bug attrapé : borne de `n` à `MAX_CATEGORIES` (n lignes plus « Autres » dépassent la
    # borne des barres).
    refuse = p.composer(
        demande_de(diapositive("ca-par-ville", transformation="top_n", n=config.MAX_CATEGORIES))
    )
    assert refuse.ok is False
    assert "champ inconnu" not in refuse.texte, refuse.texte

    accepte = p.composer(
        demande_de(diapositive("ca-par-ville", transformation="top_n", n=config.MAX_CATEGORIES - 1))
    )
    assert accepte.ok, accepte.texte


# --- Analyse verrouillée ou masquée -------------------------------------------------------------


@pytest.mark.parametrize(
    ("analyse", "champs", "nature"),
    [
        pytest.param("ca-verrouille", {"transformation": "pivot"}, "transformation", id="t-verrou"),
        pytest.param(
            "ca-ville-masquee", {"transformation": "top_n"}, "transformation", id="t-masquee"
        ),
        pytest.param("ca-verrouille", {"repeter_par": "zone"}, "repetition", id="r-verrou"),
        pytest.param(
            "ca-zone-ville-masquee", {"repeter_par": "zone"}, "repetition", id="r-masquee"
        ),
    ],
)
def test_transformation_ou_repetition_sur_une_analyse_verrouillee_ou_masquee_est_refusee(
    ps: Projet77, analyse: str, champs: dict[str, Any], nature: str
) -> None:
    # Bug attrapé : une transformation calculée sur des cellules masquées (un « Autres » qui
    # somme des valeurs secrètes), ou une diapositive par valeur d'une colonne verrouillée.
    assert ps.composer(demande_de(diapositive("ca-par-zone", transformation="top_n"))).ok
    shutil.rmtree(ps.dossier / "supports")

    resultat = ps.composer(demande_de(diapositive(analyse, **champs)))

    if nature == "transformation":
        assert_refus_de_transformation(ps, resultat, D0, champs["transformation"])
    else:
        assert_refus_de_repetition(ps, resultat, D0)
    for ville in ("Vxqa", "Kwya", "Snra", "VXQA"):
        assert ville not in resultat.texte


# --- Preuve des nombres -------------------------------------------------------------------------

PART_ZORGLUB = "Zorglub pèse 43,5 % du total."
AUTRES_VILLES = "Les autres villes font 565."


@pytest.mark.parametrize(
    ("analyse", "transformation", "champ", "texte"),
    [
        pytest.param(
            "ca-par-zone",
            {"transformation": "part_du_total"},
            "commentaire",
            PART_ZORGLUB,
            id="part-commentaire",
        ),
        pytest.param(
            "ca-par-zone",
            {"transformation": "part_du_total"},
            "titre",
            "Zorglub pèse 43,5 % des ventes",
            id="part-titre",
        ),
        pytest.param(
            "ca-par-ville",
            {"transformation": "top_n", "n": 2},
            "commentaire",
            AUTRES_VILLES,
            id="autres-commentaire",
        ),
        pytest.param(
            "ca-par-ville",
            {"transformation": "top_n", "n": 2},
            "titre",
            "Les autres villes font 565",
            id="autres-titre",
        ),
        pytest.param(
            "ca-mensuel",
            {"transformation": "cumul"},
            "commentaire",
            "Le cumul atteint 680 en février.",
            id="cumul-commentaire",
        ),
    ],
)
def test_un_nombre_de_la_seule_table_transformee_passe_le_controle_de_sa_diapositive(
    p: Projet77, analyse: str, transformation: dict[str, Any], champ: str, texte: str
) -> None:
    # Bug attrapé : la table transformée hors du périmètre du contrôle : une part ou « Autres »,
    # dessinés sur le graphique, refusés dans le commentaire ou le titre ; ou, à l'inverse, ces
    # nombres acceptés sans la transformation.
    sans = p.composer(demande_de(diapositive(analyse, **{champ: texte})))
    assert sans.ok is False
    assert "non vérifié" in sans.texte or "TITLE_NUMBER_UNVERIFIED" in sans.texte, sans.texte

    avec = p.composer(demande_de(diapositive(analyse, **{champ: texte}, **transformation)))

    assert avec.ok, avec.texte


def test_un_nombre_de_la_table_transformee_passe_dans_les_textes_du_support(p: Projet77) -> None:
    # Bug attrapé : la table transformée ajoutée au périmètre de sa diapositive seulement : la
    # même part, citée en conclusion, est refusée.
    sans = demande_de(diapositive("ca-par-zone"))
    sans["conclusion"] = ["Garder Zorglub au-dessus de 43,5 % du total"]
    assert p.composer(sans).ok is False
    d = copy.deepcopy(sans)
    d["sections"][0]["diapositives"][0]["transformation"] = "part_du_total"

    resultat = p.composer(d)

    assert resultat.ok, resultat.texte


@pytest.fixture
def part_publiee(p: Projet77) -> tuple[Projet77, dict[str, Any]]:
    fiche = p.publier(
        demande_de(
            diapositive("ca-par-zone", commentaire=PART_ZORGLUB, transformation="part_du_total")
        )
    )
    return p, fiche


def _cellules(fiche: dict[str, Any], chemin: str) -> list[dict[str, Any]]:
    (entree,) = [e for e in fiche["preuves"] if e["chemin"] == chemin]
    (n,) = entree["nombres"]
    return n["cellules"]


def test_la_fiche_prouve_le_nombre_par_l_analyse_d_origine_la_transformation_le_rang_et_la_colonne(
    part_publiee: tuple[Projet77, dict[str, Any]],
) -> None:
    # Bug attrapé : preuve qui pointe la table d'origine (rang 1 de `ca` vaut 435, pas 43,5),
    # ou un id de table transformée inventé qu'aucune lecture ne retrouve.
    p, fiche = part_publiee
    ecrite = p.json_de(fiche["support"], fiche["version"], "fiche.json")

    cellules = _cellules(ecrite, f"{D0}.commentaire")

    assert {
        "analyse": "ca-par-zone",
        "transformation": "part_du_total",
        "colonne": "ca_part_pct",
        "ligne": 1,
    } in [
        {k: c.get(k) for k in ("analyse", "transformation", "colonne", "ligne")} for c in cellules
    ]


def _table_transformee(resultat: dict[str, Any]) -> dict[str, Any]:
    (table,) = [
        a
        for a in resultat["analyses"]
        if a.get("id") == "ca-par-zone" and a.get("transformation") == "part_du_total"
    ]
    return table


def _nombres_des_lignes(table: dict[str, Any]) -> set[float]:
    sortie: set[float] = set()
    for ligne in table["lignes"]:
        for cellule in ligne.values() if isinstance(ligne, dict) else ligne:
            valeur = nombre(str(cellule))
            if valeur is not None:
                sortie.add(round(valeur, 1))
    return sortie


def test_lire_preuves_montre_la_ligne_recalculee_de_la_table_transformee(
    part_publiee: tuple[Projet77, dict[str, Any]],
) -> None:
    # Bug attrapé : la preuve renvoie à une table que `lire_preuves` ne rend pas : le lecteur
    # ne retrouve pas 43,5.
    p, fiche = part_publiee

    resultat = supports.lire_preuves(p.racine, p.id, fiche["support"], fiche["version"])

    assert {43.5, 36.5, 20.0} <= _nombres_des_lignes(_table_transformee(resultat))


def test_une_cellule_source_masquee_tait_la_preuve_de_la_table_transformee(
    part_publiee: tuple[Projet77, dict[str, Any]],
) -> None:
    # Bug attrapé : la part se recalcule depuis des montants devenus sensibles et les révèle
    # (43,5 % de 1000 redonne 435).
    p, fiche = part_publiee
    p.sensible("ca")

    resultat = supports.lire_preuves(p.racine, p.id, fiche["support"], fiche["version"])

    assert not {43.5, 36.5, 435.0, 365.0} & _nombres_des_lignes(_table_transformee(resultat))
    cellules = [
        c
        for e in resultat["preuves"]
        for n in e["nombres"]
        for c in n.get("cellules") or []
        if c.get("transformation")
    ]
    assert cellules == []


def test_une_colonne_produite_d_une_mesure_hors_donnees_ne_prouve_aucun_nombre(
    p: Projet77,
) -> None:
    # Bug attrapé : le cumul d'une constante (`777 AS objectif`) prouve « 1554 », un nombre que
    # les données n'ont jamais porté.
    temoin = p.composer(
        demande_de(
            diapositive(
                "ca-mensuel", commentaire="Le cumul atteint 680 en février.", transformation="cumul"
            )
        )
    )
    assert temoin.ok, temoin.texte

    resultat = p.composer(
        demande_de(
            diapositive(
                "objectif-mensuel",
                commentaire="L'objectif cumulé atteint 1554 en février.",
                transformation="cumul",
            ),
            titre="Bilan des objectifs",
        )
    )

    assert resultat.ok is False
    assert "1554" in resultat.texte
    assert "non vérifié" in resultat.texte


# --- Contrat modifié après la publication -------------------------------------------------------


def test_une_colonne_devenue_sensible_rend_un_tableau_sans_transformation_et_une_seule_diapositive(
    p: Projet77,
) -> None:
    # Bug attrapé : la transformation appliquée sur des modalités devenues sensibles (« Autres »
    # et les deux premières zones en clair), ou une diapositive par zone, `modalite` en clair.
    fiche = p.publier(
        demande_de(
            diapositive("ca-par-zone", titre="Une zone mène", transformation="top_n", n=2),
            diapositive("ca-zone-mois", titre="Chaque zone progresse", repeter_par="zone"),
        )
    )
    assert len(preuves_lues(p.lire(fiche["support"], fiche["version"]))) == 4
    p.sensible("zone")

    lu = p.lire(fiche["support"], fiche["version"])

    transformee, repetee = preuves_lues(lu)
    (g,) = transformee["graphiques"]
    assert g["composition"] == "tableau"
    assert not {"transformation", "n", "source"} & set(g)
    assert len(g["donnees"]["lignes"]) == 3
    assert "Autres" not in json.dumps(g["donnees"], ensure_ascii=False)
    assert "modalite" not in repetee or repetee["modalite"] is None
    (g,) = repetee["graphiques"]
    assert g["composition"] == "tableau"
    texte = json.dumps(lu, ensure_ascii=False)
    for zone in ZONES:
        assert zone not in texte


def test_une_colonne_hors_du_graphique_devenue_sensible_rend_un_tableau_sans_transformation(
    p: Projet77,
) -> None:
    # Bug attrapé : la transformation refusée à la lecture, mais le graphique reste dessiné (seules
    # les colonnes de l'encodage sont testées) : quinze lignes sans « Autres », clés gardées.
    fiche = p.publier(
        demande_de(diapositive("ca-taux-par-ville", titre="Vxqa mène", transformation="top_n", n=2))
    )
    p.sensible("taux")

    (g,) = preuves_lues(p.lire(fiche["support"], fiche["version"]))[0]["graphiques"]

    assert g["composition"] == "tableau"
    assert not {"transformation", "n", "source"} & set(g)


# --- Rejeu, édition et changement de composition ------------------------------------------------

GRAPHIQUE_TOP = f"{D0}.graphiques[0]"


def demande_bilan() -> dict[str, Any]:
    return demande_de(
        diapositive("ca-par-ville", titre="Vxqa mène les villes", transformation="top_n", n=2),
        diapositive("ca-zone-mois", titre="Chaque zone progresse", repeter_par="zone"),
    )


def _editer(p: Projet77, support: str) -> int:
    fiche = supports.modifier_textes(
        p.racine, p.id, support, 1, [{"chemin": f"{D0}.titre", "texte": "Vxqa reste en tête"}]
    )
    return fiche["version"]


def _rejouer(p: Projet77, support: str) -> int:
    automatisation = automatisations.creer(p.racine, p.id, support, version=1, titre="Bilan zones")
    resultat = automatisations.rejouer(p.racine, p.id, automatisation["id"])
    assert resultat["etat"] == "publie", resultat
    return resultat["fiche"]["version"]


def _changer(p: Projet77, support: str) -> int:
    fiche = supports.changer_composition(p.racine, p.id, support, GRAPHIQUE_TOP, "anneau")
    (g,) = preuves_lues(p.lire(support, fiche["version"]))[0]["graphiques"]
    assert g["composition"] == "anneau"
    return fiche["version"]


@pytest.mark.parametrize(
    "operation", [_editer, _rejouer, _changer], ids=["edition", "rejeu", "menu"]
)
def test_rejeu_edition_et_changement_de_composition_gardent_transformation_et_repetition(
    p: Projet77, operation: Any
) -> None:
    # Bug attrapé : une relecture de `rejeu.json` qui perd `transformation`, `n` ou
    # `repeter_par` : la version suivante redessine quinze villes et une seule diapositive.
    support = p.publier(demande_bilan())["support"]

    n = operation(p, support)

    assert n > 1
    diapo = p.json_de(support, n, "rejeu.json")["demande"]["sections"][0]["diapositives"]
    assert (diapo[0].get("transformation"), diapo[0].get("n")) == ("top_n", 2)
    assert diapo[1].get("repeter_par") == "zone"
    lues = preuves_lues(p.lire(support, n))
    assert len(lues) == 4
    (g,) = lues[0]["graphiques"]
    assert categories(g)[-1] == "Autres"
    assert [d.get("modalite") for d in lues[1:]] == ZONES


# --- Répétition ---------------------------------------------------------------------------------


def test_repeter_par_sur_trois_modalites_rend_trois_diapositives_de_leurs_seules_lignes(
    p: Projet77,
) -> None:
    # Bug attrapé : une seule diapositive qui mêle les trois zones, des modalités écrites dans
    # `support.json`, ou un chemin par modalité (l'édition ne retrouve plus le titre).
    fiche = p.publier(
        demande_de(diapositive("ca-zone-mois", titre="Chaque zone progresse", repeter_par="zone"))
    )
    support, n = fiche["support"], fiche["version"]

    lues = preuves_lues(p.lire(support, n))

    assert [d["modalite"] for d in lues] == ZONES
    assert {d["chemin"] for d in lues} == {D0}
    assert {d["titre"] for d in lues} == {"Chaque zone progresse"}
    attendues = {"Zorglub": [155, 145, 135], "Qwxtown": [125, 125, 115], "Plxland": [65, 65, 70]}
    for d in lues:
        (g,) = d["graphiques"]
        assert categories(g) == ["2026-01", "2026-02", "2026-03"]
        assert [s["valeurs"] for s in g["donnees"]["series"]] == [attendues[d["modalite"]]]
    ecrit = (p.version(support, n) / "support.json").read_text(encoding="utf-8")
    for zone in ZONES:
        assert zone not in ecrit
    (diapo,) = preuves_lues(json.loads(ecrit))
    assert diapo["repetition"] == {"colonne": "zone", "modalites": 3}


@pytest.mark.parametrize(
    ("analyse", "champs"),
    [
        pytest.param("ca-zone-ville", {"repeter_par": "ville"}, id="colonne-sensible"),
        pytest.param("ca-une-zone", {"repeter_par": "zone"}, id="une-seule-modalite"),
        pytest.param("ca-zone-mois", {"repeter_par": "region"}, id="colonne-absente"),
        pytest.param("ca-zone-mois", {"repeter_par": "mois"}, id="colonne-pas-texte"),
    ],
)
def test_repeter_par_est_refuse_sur_une_colonne_impropre(
    ps: Projet77, analyse: str, champs: dict[str, Any]
) -> None:
    # Bug attrapé : une diapositive par valeur d'une colonne sensible (chaque surtitre en
    # clair), une « répétition » d'une seule diapositive, ou une répétition par mois.
    assert ps.composer(demande_de(diapositive("ca-zone-mois", repeter_par="zone"))).ok
    shutil.rmtree(ps.dossier / "supports")

    resultat = ps.composer(demande_de(diapositive(analyse, **champs)))

    assert_refus_de_repetition(ps, resultat, D0)
    assert champs["repeter_par"] not in resultat.texte


def test_repeter_par_est_refuse_au_dela_de_max_repetitions_lu_a_l_appel(
    p: Projet77, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : la borne lue à l'import (le réglage de l'utilisateur ignoré), ou absente :
    # cinquante diapositives d'un coup.
    d = demande_de(diapositive("ca-zone-mois", repeter_par="zone"))
    assert vars(config).get("MAX_REPETITIONS") == 8
    assert p.composer(d).ok
    shutil.rmtree(p.dossier / "supports")
    monkeypatch.setattr(config, "MAX_REPETITIONS", 2)

    resultat = p.composer(d)

    assert_refus_de_repetition(p, resultat, D0)


def test_repeter_par_est_refuse_avec_deux_analyses(p: Projet77) -> None:
    # Bug attrapé : la répétition appliquée à l'une des deux analyses, l'autre graphique répété
    # à l'identique.
    resultat = p.composer(
        demande_de(diapositive(["ca-zone-mois", "ca-zone-ville"], repeter_par="zone"))
    )

    assert_refus_de_repetition(p, resultat, D0)
    assert p.composer(demande_de(diapositive(["ca-zone-mois", "ca-zone-ville"]))).ok


@pytest.mark.parametrize(
    ("champ", "texte"),
    [
        pytest.param("titre", "Zorglub atteint 155 en janvier", id="titre"),
        pytest.param("sous_titre", "CA en k€, sommet à 155", id="sous-titre"),
        pytest.param("commentaire", "Le meilleur mois atteint 155.", id="commentaire"),
        pytest.param("mesure", "CA 155", id="mesure"),
    ],
)
def test_un_nombre_a_prouver_dans_un_texte_d_une_diapositive_repetee_est_refuse(
    p: Projet77, champ: str, texte: str
) -> None:
    # Bug attrapé : « 155 » prouvé par la table entière et affiché sur chaque zone, alors qu'il
    # ne vaut que pour une.
    assert p.composer(demande_de(diapositive("ca-zone-mois", **{champ: texte}))).ok
    shutil.rmtree(p.dossier / "supports")
    assert p.composer(demande_de(diapositive("ca-zone-mois", repeter_par="zone"))).ok
    shutil.rmtree(p.dossier / "supports")

    resultat = p.composer(
        demande_de(diapositive("ca-zone-mois", repeter_par="zone", **{champ: texte}))
    )

    assert resultat.ok is False
    assert "champ inconnu" not in resultat.texte, resultat.texte
    assert "155" in resultat.texte
    assert p.rien_de_publie()


@pytest.fixture
def jev_actif(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "JEV_COMPOSITION", "actif", raising=False)


def test_jev_n_est_pas_interroge_pour_une_diapositive_repetee(
    p: Projet77, jev_actif: None, faux_classifieur: Any
) -> None:
    # Bug attrapé : Jev choisit une composition sur la table d'une seule modalité ; elle ne
    # vaut pas pour les autres.
    temoin = faux_classifieur(polarite_defaut="barres", confiance=0.95)
    p.publier(demande_de(diapositive("ca-par-ville")), classifieur=temoin)
    assert temoin.appels >= 1
    shutil.rmtree(p.dossier / "supports")
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.95)

    p.publier(demande_de(diapositive("ca-zone-ville", repeter_par="zone")), classifieur=classifieur)

    assert classifieur.appels == 0


def test_une_diapositive_repetee_compte_une_fois_pour_max_cles(p: Projet77) -> None:
    # Bug attrapé : trois zones comptées comme trois diapositives `cle` : un support de trois
    # titres clés refusé pour en avoir cinq.
    assert config.MAX_CLES == 3
    d = demande_de(
        diapositive("ca-zone-mois", titre="Chaque zone progresse", repeter_par="zone", cle=True),
        diapositive("ca-par-zone", titre="Zorglub mène", cle=True),
        diapositive("ca-mensuel", titre="Le CA recule", cle=True),
    )

    resultat = p.composer(d)

    assert resultat.ok, resultat.texte
    assert "TROP_DE_CLES" not in " ".join(resultat.fiche["avertissements"])


def test_une_diapositive_repetee_compte_une_fois_pour_section_longue_et_la_fiche(
    p: Projet77,
) -> None:
    # Bug attrapé : une section de cinq diapositives, dont une répétée trois fois, avertie
    # `SECTION_LONGUE` ; la fiche annonce dix diapositives (huit : couverture, synthèse construite
    # par le moteur (spec 85), cinq, conclusion ; sept preuves lues, la répétition dépliée).
    assert config.AVERT_PREUVES_SECTION == 5
    d = demande_de(
        diapositive("ca-zone-mois", titre="Chaque zone progresse", repeter_par="zone"),
        diapositive("ca-par-zone", titre="Zorglub mène"),
        diapositive("ca-mensuel", titre="Le CA recule"),
        diapositive("ca-par-ville", titre="Vxqa mène"),
        diapositive("ca-zone-ville", titre="Vxqa mène Zorglub"),
    )

    resultat = p.composer(d)

    assert resultat.ok, resultat.texte
    assert "SECTION_LONGUE" not in " ".join(resultat.fiche["avertissements"])
    assert resultat.fiche["diapositives"] == 8
    assert len(preuves_lues(p.lire(resultat.fiche["support"], resultat.fiche["version"]))) == 7


# --- Compositions nouvelles : alias et anciens rejeux ---------------------------------------------


def test_un_alias_d_une_composition_nouvelle_nomme_par_l_utilisateur_est_dessine(
    p: Projet77, faux_modele: Any, appel_outil: Any
) -> None:
    # Bug attrapé (spec 85) : « scatter » dans la demande de l'utilisateur non reconnu comme
    # `nuage` : le moteur garde sa forme par défaut.
    args = demande_de(diapositive("ca-taux-par-ville"))
    for diapo in args["sections"][0]["diapositives"]:
        diapo.pop("polarite")  # spec 85 : retirée du schéma de `composer_support`
    modele = faux_modele(appel_outil("composer_support", args), AIMessage(content="Fait."))
    agent = build_agent(modele, InMemorySaver(), racine=p.racine)
    demande = "Le CA et le taux par ville en Scatter, dans un support."

    resultat = agent.invoke(
        {"messages": [HumanMessage(content=demande)], "projet": p.id},
        {"configurable": {"thread_id": "fil-77"}},
    )

    (retour,) = [
        m
        for m in resultat["messages"]
        if isinstance(m, ToolMessage) and m.name == "composer_support"
    ]
    assert retour.status == "success", retour.content
    (g,) = [
        g
        for version in (p.dossier / "supports").glob("*/v*/support.json")
        for d in json.loads(version.read_text(encoding="utf-8"))["diapositives"]
        for g in d.get("graphiques") or []
    ]
    assert g["composition"] == "nuage"


def test_intention_correlation_d_un_ancien_rejeu_donne_un_nuage(p: Projet77) -> None:
    # Bug attrapé : `intention` retirée sans lecture : une corrélation demandée avant la spec
    # 76 redevient le graphique par défaut à la prochaine édition.
    fiche = p.publier(demande_de(diapositive("ca-taux-par-ville", titre="Vxqa mène les villes")))
    support = fiche["support"]
    chemin = p.version(support, 1) / "rejeu.json"
    rejeu = json.loads(chemin.read_text(encoding="utf-8"))
    rejeu["demande"]["sections"][0]["diapositives"][0]["intention"] = "correlation"
    for cle in ("compositions", "origines"):
        (rejeu.get(cle) or {}).pop(GRAPHIQUE_TOP, None)
    chemin.write_text(json.dumps(rejeu, ensure_ascii=False), encoding="utf-8")

    n = _editer(p, support)

    (g,) = preuves_lues(p.lire(support, n))[0]["graphiques"]
    assert g["composition"] == "nuage"


# --- Format -------------------------------------------------------------------------------------


def test_un_rejeu_garde_le_format_de_sa_version_et_lire_support_lit_les_deux(p: Projet77) -> None:
    # Bug attrapé : format 2 posé à tout rejeu (un support ancien change de format sans rien
    # gagner), ou `lire_support` qui ne lit qu'un format.
    v1 = p.publier(demande_de(diapositive("ca-mensuel"), titre="Bilan ancien"))["support"]
    v2 = p.publier(demande_de(diapositive("ca-mensuel", transformation="cumul")))["support"]
    rejoues = {}
    for support in (v1, v2):
        automatisation = automatisations.creer(p.racine, p.id, support, version=1, titre=support)
        resultat = automatisations.rejouer(p.racine, p.id, automatisation["id"])
        assert resultat["etat"] == "publie", resultat
        rejoues[support] = resultat["fiche"]["version"]

    assert p.json_de(v1, rejoues[v1], "support.json")["format"] == 1
    assert p.json_de(v2, rejoues[v2], "support.json")["format"] == 2
    assert p.lire(v1, 1)["format"] == 1
    assert p.lire(v2, 1)["format"] == 2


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
def test_le_contexte_fixe_reste_sous_son_plafond_avec_les_champs_de_la_spec_77(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mesure_compilee: bool
) -> None:
    # Bug attrapé : des descriptions de transformation sur plusieurs lignes : le contexte fixe
    # passe le plafond ; ou `composition` revenue au schéma (spec 85 : le moteur la choisit).
    monkeypatch.setattr(config, "MESURE_COMPILEE", mesure_compilee, raising=False)
    outils = creer_outils(tmp_path)
    schemas = [convert_to_openai_tool(o) for o in outils]

    taille = len(SYSTEM_PROMPT) + sum(len(json.dumps(s, ensure_ascii=False)) for s in schemas)
    plafond = PLAFOND_CONTEXTE_FIXE_MESURE if mesure_compilee else PLAFOND_CONTEXTE_FIXE
    assert taille <= plafond, taille
    composer_support = next(s for s in schemas if s["function"]["name"] == "composer_support")
    (proprietes,) = _proprietes_des_diapositives(composer_support)
    assert {"transformation", "n", "repeter_par"} <= set(proprietes)
    assert "composition" not in proprietes
    transformation = json.dumps(proprietes["transformation"], ensure_ascii=False)
    for t in TRANSFORMATIONS:
        assert t in transformation, t
