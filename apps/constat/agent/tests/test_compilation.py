"""Mesure compilée (spec 50, partie 2) : `constat.compilation`, appelée directement.

Période de référence (un an plus tôt, fin de mois gardée), refus de ce que la forme ne sait pas
exprimer, colonnes sensibles jugées par nom sur tout le projet, bornes lues dans `config`.
"""

import csv
import io
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from constat import compilation, config, contrats, metriques, projets

JOUR = date(2026, 6, 1)
VENTES_ENTETE = ("jour", "ville", "client", "montant")
VENTES_LIGNES = [
    ("2024-02-10", "Paris", "c1", 10),
    ("2024-02-29", "Lyon", "c2", 20),
    ("2025-02-10", "Paris", "c3", 30),
    ("2025-02-20", "Lyon", "c1", 40),
]
ROLES_VENTES = {
    "jour": {"role": "date"},
    "ville": {"role": "dimension", "sensible": False},
    "client": {"role": "dimension", "sensible": False},
    "montant": {"role": "mesure", "sensible": False},
}


def deposer(racine: Path, id_projet: str, table: str, entete: Sequence[str], lignes: Any) -> None:
    f = io.StringIO()
    ecrivain = csv.writer(f, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    projets.ajouter_source(racine, id_projet, f"{table}.csv", f.getvalue().encode("utf-8"))


def definir_colonnes(
    racine: Path, id_projet: str, table: str, modifs: dict[str, dict[str, Any]]
) -> None:
    contrat = contrats.lire_contrat(racine, id_projet, table)
    for col in contrat["colonnes"]:
        col.update(modifs.get(col["nom"], {}))
    contrats.definir_contrat(racine, id_projet, table, contrat)


@pytest.fixture
def dossier(tmp_path: Path) -> Path:
    """Projet `ventes` (dates de février 2024 et 2025) et `clients`, où `client` est sensible,
    avec la métrique `ca`. Rend le dossier du projet."""
    racine = tmp_path / "donnees"
    id_projet = projets.creer_projet(racine, "Mesure F")["id"]
    deposer(racine, id_projet, "ventes", VENTES_ENTETE, VENTES_LIGNES)
    deposer(racine, id_projet, "clients", ("client", "segment"), [("c1", "A"), ("c2", "B")])
    definir_colonnes(racine, id_projet, "ventes", ROLES_VENTES)
    definir_colonnes(
        racine,
        id_projet,
        "clients",
        {"client": {"role": "dimension", "sensible": True}, "segment": {"role": "dimension"}},
    )
    metrique = {
        "id": "ca",
        "libelle": "CA",
        "description": "Métrique ca.",
        "table": "ventes",
        "expression": "sum(montant)",
        "filtre": "",
        "unite": "€",
        "polarite": "HIGHER_IS_BETTER",
        "synonymes": [],
    }
    metriques.definir(racine, id_projet, [metrique])
    return racine / "projets" / id_projet


# --- Période de référence -----------------------------------------------------------------------


def _fin_de_mois(jour: date) -> bool:
    return (jour + timedelta(days=1)).day == 1


@given(
    debut=st.dates(min_value=date(1900, 1, 1), max_value=date(2200, 12, 31)),
    duree=st.integers(min_value=0, max_value=800),
)
@example(debut=date(2024, 2, 29), duree=0)  # 29 février de début et de fin
@example(debut=date(1999, 10, 1), duree=150)  # 28 février d'une année bissextile, pas une fin
def test_la_reference_garde_les_bornes_un_an_plus_tot_et_la_precedente_la_meme_duree(debut, duree):
    # Bug attrapé : une fin de mois perd son dernier jour un an plus tôt (29 février), un
    # 29 février de début lève, ou la période précédente n'a pas la même durée.
    fin = debut + timedelta(days=duree)
    ref_debut, ref_fin = compilation.periode_de_reference((debut, fin), "annee_precedente")

    for lue, borne in ((ref_debut, debut), (ref_fin, fin)):
        assert (lue.year, lue.month) == (borne.year - 1, borne.month)
    assert ref_debut.day == debut.day or (debut.month, debut.day, ref_debut.day) == (2, 29, 28)
    # Une fin de mois reste une fin de mois ; une autre fin garde son jour (28 février compris).
    assert _fin_de_mois(ref_fin) if _fin_de_mois(fin) else ref_fin.day == fin.day

    precedente = compilation.periode_de_reference((debut, fin), "precedente")
    assert precedente[1] == debut - timedelta(days=1)
    assert precedente[1] - precedente[0] == fin - debut


def test_une_fin_de_fevrier_garde_sa_fin_de_mois_un_an_plus_tot_et_une_autre_fin_son_jour():
    fevrier = (date(2025, 2, 1), date(2025, 2, 28))
    assert compilation.periode_de_reference(fevrier, "annee_precedente") == (
        date(2024, 2, 1),
        date(2024, 2, 29),
    )
    milieu = (date(2025, 2, 10), date(2025, 2, 27))
    assert compilation.periode_de_reference(milieu, "annee_precedente") == (
        date(2024, 2, 10),
        date(2024, 2, 27),
    )


def test_fevrier_2025_compare_a_tout_fevrier_2024_avec_ou_sans_dimension_ordinaire(dossier):
    for dimensions in ([], ["ville"]):
        sql = compilation.compiler(
            dossier,
            {
                "metrique": "ca",
                "dimensions": dimensions,
                "periode": "2025-02",
                "comparaison": "annee_precedente",
            },
            JOUR,
        )

        assert isinstance(sql, str), sql
        assert "DATE '2024-02-29'" in sql


# --- Refus --------------------------------------------------------------------------------------


def test_ce_que_la_forme_ne_sait_pas_exprimer_est_refuse_avec_la_raison(dossier, monkeypatch):
    # Bug attrapé : une dimension de date comparée (écart toujours NULL), des bornes de filtres
    # en dur dans le code, une période de référence hors des dates possibles (`OverflowError`).
    def refus(mesure: dict[str, Any]) -> str:
        resultat = compilation.compiler(dossier, {"metrique": "ca", **mesure}, JOUR)
        assert isinstance(resultat, compilation.Refus), resultat
        return resultat.raison

    raison = refus({"dimensions": ["jour"], "periode": "2025-02", "comparaison": "precedente"})
    assert "jour" in raison and "date" in raison

    filtre = {"colonne": "ville", "valeurs": ["Paris"]}
    monkeypatch.setattr(config, "MAX_FILTRES_MESURE", 1)
    assert "1 filtres" in refus({"filtres": [filtre, filtre]})

    monkeypatch.setattr(config, "MAX_VALEURS_FILTRE_MESURE", 1)
    assert "1 à 1" in refus({"filtres": [{"colonne": "ville", "valeurs": ["Paris", "Lyon"]}]})

    # Les données ne couvrent jamais l'an 1 : le contrôle de couverture est neutralisé.
    monkeypatch.setattr(compilation, "_dans_les_donnees", lambda *a, **k: None)
    assert "référence" in refus({"periode": "0001", "comparaison": "precedente"})


def test_une_colonne_sensible_dans_une_autre_table_est_refusee_comme_dimension(dossier):
    # Bug attrapé : `client` n'est sensible que dans `clients` ; la mesure l'acceptait dans
    # `ventes`, alors que `requetes` masque toute colonne de ce nom.
    refus = compilation.compiler(dossier, {"metrique": "ca", "dimensions": ["client"]}, JOUR)

    assert isinstance(refus, compilation.Refus)
    assert "sensible" in refus.raison


def test_une_colonne_sensible_dans_une_autre_table_est_refusee_comme_filtre(dossier):
    refus = compilation.compiler(
        dossier,
        {"metrique": "ca", "filtres": [{"colonne": "client", "valeurs": ["c1"]}]},
        JOUR,
    )

    assert isinstance(refus, compilation.Refus)
    assert "sensible" in refus.raison


def test_les_dimensions_permises_de_la_tete_retirent_un_nom_sensible_d_une_autre_table():
    contrats_par_table = {
        "ventes": {
            "colonnes": [
                {"nom": "ville", "role": "dimension", "sensible": False},
                {"nom": "client", "role": "dimension", "sensible": False},
            ]
        },
        "clients": {"colonnes": [{"nom": "Client", "role": "dimension", "sensible": True}]},
    }

    assert compilation.dimensions_permises("ventes", contrats_par_table, []) == ["ville"]
