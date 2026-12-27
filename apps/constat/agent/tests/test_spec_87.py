"""Spec 87 : des diapositives à l'échelle d'une projection, la part décidée par Python.

Règle `rangee_kpi` d'une analyse d'une ligne, libellés de chaque colonne dessinée dans l'encodage,
notation compacte des encadrés. Par `rendu.resoudre` (structure de `support.json`, sans E/S),
`supports.composer` et `supports.lire_support`. Ni modèle, ni réseau.

Formes que la spec ne fixe pas et que ces tests fixent :
- l'encodage d'un graphique porte `libelles` : `{colonne dessinée: libellé}`, miroir de `unites`
  (une clé par colonne de `valeurs`) ;
- un libellé du contrat compte s'il vient de l'utilisateur (`origines.libelle`), comme pour
  `rendu.libelle` aujourd'hui ;
- « une analyse d'une ligne et de 2 à 4 mesures » couvre aussi une ligne qui porte, en plus, la
  colonne d'année de ses chiffres (`annee, ca, marge, clients`) : lecture de ce test, au-delà
  de la lettre de la spec ;
- l'encadré rendu par `lire_support` porte `format: "compact"` dès 100 000 en valeur absolue ;
  sous ce seuil, pas de `format` « compact » (l'encadré de `support.json` de la spec 78 garde
  ses trois clés). `valeur` reste exacte, le web fait l'écriture compacte (« 16,9 M € »).

Les attributs nouveaux sont lus dans le corps des tests, pour qu'un attribut absent fasse
échouer chaque test et non la collecte du fichier.
"""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from constat import projets, rendu, requetes, supports
from constat.supports import DemandeSupport

SANS_MASQUE = requetes.Masquage(valeurs=frozenset(), verrouillees=frozenset(), choix={})
Table = tuple[list[str], list[list[str]]]

# Une analyse d'une ligne et de trois mesures, comme les `kpi-*` du diagnostic.
KPI: Table = (["ca_2024", "ca_2025", "evol_ca_pct"], [["15200000", "16904200", "11.2"]])


def demande(**champs: Any) -> DemandeSupport:
    return DemandeSupport.model_validate(
        {
            "titre": "Bilan 2025",
            "sections": [
                {
                    "titre": "Chiffre d'affaires",
                    "diapositives": [
                        {
                            "analyse": "kpi",
                            "titre": "Le chiffre d'affaires progresse",
                            "polarite": "HIGHER_IS_BETTER",
                            **champs,
                        }
                    ],
                }
            ],
            "conclusion": ["Poursuivre la croissance."],
        }
    )


def graphique(
    table: Table = KPI,
    *,
    contrats: dict[str, Any] | None = None,
    metriques: list[dict[str, Any]] | None = None,
    **champs: Any,
) -> dict[str, Any]:
    """Le seul graphique de la seule preuve de `support.json`."""
    resolu = rendu.resoudre(
        demande=demande(**champs),
        tables={"kpi": table},
        contrats=contrats or {},
        metriques=metriques or [],
        regles=SANS_MASQUE,
        marque=None,
    )
    (preuve,) = [d for d in resolu["diapositives"] if d["gabarit"] == "preuve"]
    (g,) = preuve["graphiques"]
    return g


# --- Composition : une ligne de 2 à 4 mesures en rangée de chiffres ----------------------------


def test_une_analyse_d_une_ligne_a_trois_mesures_prend_rangee_kpi():
    # Bug attrapé : une ligne de chiffres clés dessinée en tableau d'une ligne (capture 06).
    g = graphique()

    assert g["composition"] == "rangee_kpi"
    assert g["choisie_par"] == "regle"


def test_une_analyse_d_une_ligne_a_trois_mesures_et_son_annee_prend_rangee_kpi():
    # L'analyse porte l'année de ses chiffres (« les années portées par une analyse », diagnostic).
    # Bug attrapé : la colonne de période fait retomber la règle sur le seul tableau.
    table: Table = (["annee", "ca", "marge", "clients"], [["2025", "16904200", "4100000", "830"]])

    g = graphique(table)

    assert g["composition"] == "rangee_kpi"
    assert g["encodage"]["valeurs"] == ["ca", "marge", "clients"]


def test_une_composition_tableau_demandee_l_emporte_sur_rangee_kpi():
    # Bug attrapé : la nouvelle règle impose la rangée même quand le tableau est demandé.
    g = graphique(composition="tableau")

    assert g["composition"] == "tableau"


def test_une_ligne_d_un_nom_et_de_trois_mesures_reste_un_tableau():
    # Bug attrapé : la rangée de chiffres efface le nom dont parlent les chiffres.
    table: Table = (["magasin", "ca", "marge", "clients"], [["Lyon", "16904200", "4100000", "830"]])

    assert graphique(table)["composition"] == "tableau"


def test_une_tuile_d_un_grand_nombre_est_en_notation_compacte_a_la_lecture(tmp_path: Path):
    # Bug attrapé : la rangée de chiffres garde le seuil du web (1 000 000) au lieu de celui de
    # Python : « 830 000 » écrit en entier à côté de « 16,9 M ».
    racine = tmp_path / "donnees"
    id_projet = projets.creer_projet(racine, "Ventes")["id"]
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_REGIONS)
    sql = "SELECT SUM(ca) AS ca_total, MAX(ca) AS ca_max, MIN(ca) AS ca_min FROM ventes"
    assert requetes.interroger(racine, id_projet, sql, "kpi", "Chiffres clés").ok
    demande_ = {
        "titre": "Bilan",
        "sections": [
            {
                "titre": "Chiffres",
                "diapositives": [
                    {"analyse": "kpi", "titre": "Les chiffres clés", "polarite": "HIGHER_IS_BETTER"}
                ],
            }
        ],
        "conclusion": ["Continuer."],
    }
    resultat = supports.composer(racine, id_projet, demande_)
    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    lu = supports.lire_support(
        racine, id_projet, resultat.fiche["support"], resultat.fiche["version"]
    )
    (diapo,) = [d for d in lu["support"]["diapositives"] if d.get("chemin") == D0]
    (g,) = diapo["graphiques"]

    assert g["composition"] == "rangee_kpi"
    assert [t.get("format") for t in g["donnees"]] == ["compact", "compact", None]
    assert [t["valeur"] for t in g["donnees"]] == [17104199, 16904200, 99999]


# --- Libellés de l'encodage ----------------------------------------------------------------------


def test_l_encodage_porte_le_libelle_tire_du_nom_de_chaque_colonne_dessinee():
    # Bug attrapé : libellés laissés au web (« Evol ca pct », « Ca 2024 »), sigle en minuscules,
    # suffixe `_pct` recopié, année perdue, ou une colonne dessinée sans libellé.
    g = graphique()

    assert g["encodage"]["libelles"] == {
        "ca_2024": "CA 2024",
        "ca_2025": "CA 2025",
        "evol_ca_pct": "Évolution du CA (%)",
    }


def test_l_encodage_porte_le_libelle_du_contrat_d_une_colonne_au_contrat():
    # Bug attrapé : le libellé tiré du nom l'emporte sur celui que l'utilisateur a donné au contrat.
    contrats = {
        "ventes": {
            "colonnes": [
                {
                    "nom": "evol_ca_pct",
                    "type": "nombre",
                    "libelle": "Croissance annuelle des ventes",
                    "origines": {"libelle": "utilisateur"},
                }
            ]
        }
    }

    libelles = graphique(contrats=contrats)["encodage"]["libelles"]

    assert libelles["evol_ca_pct"] == "Croissance annuelle des ventes"
    assert libelles["ca_2024"] == "CA 2024"


def test_une_valeur_sensible_avec_tiret_en_nom_de_colonne_reste_masquee_dans_le_libelle():
    # Bug attrapé : le nom réécrit avant le masquage (« Jean dupont ») ne contient plus la valeur
    # sensible (« jean-dupont ») et sort en clair dans le libellé.
    regles = requetes.Masquage(
        valeurs=frozenset({"jean-dupont"}), verrouillees=frozenset(), choix={}
    )
    table: Table = (["region", "jean-dupont"], [["Nord", "12"], ["Sud", "8"]])
    resolu = rendu.resoudre(
        demande=demande(),
        tables={"kpi": table},
        contrats={},
        metriques=[],
        regles=regles,
        marque=None,
    )
    (preuve,) = [d for d in resolu["diapositives"] if d["gabarit"] == "preuve"]
    (g,) = preuve["graphiques"]

    # Les clés sont les noms de colonne (comme `unites`) ; seuls les libellés s'affichent.
    libelles = json.dumps(list(g["encodage"]["libelles"].values()), ensure_ascii=False).lower()
    assert "dupont" not in libelles
    assert "jean" not in libelles
    assert regles.texte("jean-dupont") in g["encodage"]["libelles"].values()


@pytest.mark.parametrize(
    ("nom", "attendu"),
    [
        ("nb_articles", "Nombre d'articles"),
        ("evol_ventes", "Évolution des ventes"),
        ("taux_evol", "Taux évolution"),
        ("marge_eur", "Marge (€)"),
    ],
)
def test_le_libelle_tire_du_nom_s_ecrit_en_francais(nom: str, attendu: str):
    # Bug attrapé : « Nombre de articles », « Évolution de ventes », « Taux Évolution ».
    assert rendu.libelle_tire_du_nom(nom) == attendu


# --- Notation compacte des encadrés --------------------------------------------------------------

# Nord 16 904 200, Sud 100 000 (le seuil), Est 99 999 (juste dessous).
CSV_REGIONS = b"region,ca\nNord,16904200\nSud,100000\nEst,99999\n"
SQL_REGIONS = "SELECT region, ca FROM ventes ORDER BY ca DESC"
D0 = "sections[0].diapositives[0]"


def publier_encadres(racine: Path) -> tuple[str, dict[str, Any]]:
    """Un projet, une analyse par région, trois preuves à un encadré (lignes 1 à 3)."""
    id_projet = projets.creer_projet(racine, "Ventes")["id"]
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_REGIONS)
    assert requetes.interroger(racine, id_projet, SQL_REGIONS, "ca-region", "CA par région").ok
    demande_ = {
        "titre": "Bilan des régions",
        "sections": [
            {
                "titre": "Régions",
                "diapositives": [
                    {
                        "analyse": "ca-region",
                        "titre": f"{region} dans les régions",
                        "polarite": "HIGHER_IS_BETTER",
                        "encadres": [{"colonne": "ca", "ligne": n}],
                    }
                    for n, region in enumerate(("Le Nord", "Le Sud", "L'Est"), start=1)
                ],
            }
        ],
        "conclusion": ["Soutenir l'Est."],
    }
    resultat = supports.composer(racine, id_projet, copy.deepcopy(demande_))
    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    return id_projet, resultat.fiche


def encadres_lus(racine: Path, id_projet: str, fiche: dict[str, Any]) -> list[dict[str, Any]]:
    """L'encadré lu de chaque diapositive, dans l'ordre (Nord, Sud, Est)."""
    support = supports.lire_support(racine, id_projet, fiche["support"], fiche["version"])
    par_chemin = {d.get("chemin"): d for d in support["support"]["diapositives"]}
    sortie = []
    for j in range(3):
        (encadre,) = par_chemin[f"sections[0].diapositives[{j}]"]["encadres"]
        sortie.append(encadre)
    return sortie


def test_un_encadre_de_16_904_200_est_en_notation_compacte_et_garde_sa_valeur_exacte(
    tmp_path: Path,
):
    # Bug attrapé : grand nombre écrit en entier (« 16 904 200 € » déborde d'une colonne), ou
    # valeur arrondie par Python à la place du format (le web ne pourrait plus écrire l'exacte).
    racine = tmp_path / "donnees"
    id_projet, fiche = publier_encadres(racine)

    nord = encadres_lus(racine, id_projet, fiche)[0]

    assert nord["valeur"] == 16904200
    assert nord.get("format") == "compact"


def test_la_preuve_d_un_encadre_compact_garde_la_valeur_exacte(tmp_path: Path):
    # Bug attrapé : la preuve reprend le texte compact (« 16,9 M ») au lieu de la cellule exacte.
    racine = tmp_path / "donnees"
    id_projet, fiche = publier_encadres(racine)
    dossier = racine / "projets" / id_projet / "supports" / fiche["support"]
    preuves = json.loads((dossier / f"v{fiche['version']}" / "fiche.json").read_text("utf-8"))[
        "preuves"
    ]

    (preuve,) = [p for p in preuves if p["chemin"] == f"{D0}.encadres[0]"]

    assert [n["nombre"] for n in preuve["nombres"]] == ["16904200"]


@pytest.mark.parametrize(
    ("indice", "compact"),
    [pytest.param(1, True, id="100-000-compact"), pytest.param(2, False, id="99-999-entier")],
)
def test_la_notation_compacte_commence_a_100_000(tmp_path: Path, indice: int, compact: bool):
    # Bug attrapé : seuil des étiquettes de graphique (10 000) ou des tuiles (1 000 000) repris,
    # ou comparaison stricte qui laisse 100 000 en entier.
    racine = tmp_path / "donnees"
    id_projet, fiche = publier_encadres(racine)

    encadre = encadres_lus(racine, id_projet, fiche)[indice]

    assert (encadre.get("format") == "compact") is compact
    assert encadre["valeur"] == (100000 if compact else 99999)
