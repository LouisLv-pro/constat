"""Spec 32, partie 2 : banc de la couche contexte, volet sans modèle (dans `uv run pytest`).

Trois projets d'essai (`fabriques.py`), au moins 15 questions chacun (`<projet>/questions.json`).
Pour chaque question, le banc construit la tête et la queue du tour (spec 23) et mesure :
rappel des colonnes (tête), rappel des valeurs (queue), rappel des termes et des métriques,
tailles, stabilité de la tête.

Seuils de la spec : rappel des colonnes à 100 % (`petit`, `sale`) et 95 % (`large`) ; rappel des
valeurs à 90 % ; tête sous son plafond (28 600 caractères, spec 23) ; queue sous
`MAX_QUEUE_CARACTERES` ; tête identique pour toutes les questions d'un projet. Les temps de
construction sont une mesure rendue, jamais un seuil.

Les fabriques et les mesures sont du code de test (`fabriques.py`), chargé par chemin.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from constat import config


def _banc() -> ModuleType:
    nom = "constat_banc_fabriques"
    if nom in sys.modules:
        return sys.modules[nom]
    spec = importlib.util.spec_from_file_location(nom, Path(__file__).parent / "fabriques.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[nom] = module
    spec.loader.exec_module(module)
    return module


banc = _banc()

SEUIL_COLONNES = {"petit": 1.0, "sale": 1.0, "large": 0.95}
SEUIL_VALEURS = 0.9
PROJETS = ["petit", "large", "sale"]


@pytest.fixture(scope="module")
def racine(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("banc")


@pytest.fixture(scope="module")
def ids(racine: Path) -> dict[str, str]:
    """Les trois projets, fabriqués une fois pour le module."""
    return {nom: banc.FABRIQUES[nom](racine) for nom in PROJETS}


@pytest.fixture(scope="module")
def mesures(racine: Path, ids: dict[str, str]) -> dict[str, dict[str, Any]]:
    return {nom: banc.mesurer(racine, ids[nom], banc.questions(nom)) for nom in PROJETS}


# --- Le banc lui-même ----------------------------------------------------------------------------


@pytest.mark.parametrize("nom", PROJETS)
def test_chaque_projet_a_au_moins_quinze_questions_completes(nom):
    # Bug attrapé : un jeu de questions trop court pour mesurer, ou une question sans ce que le
    # contexte doit porter (le rappel vaudrait alors 100 % pour rien).
    liste = banc.questions(nom)

    assert len(liste) >= 15
    for q in liste:
        assert set(q) >= {"question", "colonnes", "valeurs", "termes", "metriques", "sql"}
        assert q["question"].strip() and q["sql"].strip()
        assert q["colonnes"], q["question"]


@pytest.mark.parametrize("nom", PROJETS)
def test_chaque_requete_de_reference_s_execute_et_rend_au_moins_une_ligne(racine, ids, nom):
    # Bug attrapé : une requête de référence cassée (colonne renommée) donnerait un résultat
    # attendu vide ou une erreur, et l'eval comparerait l'agent à rien.
    for q in banc.questions(nom):
        tableau = banc.lignes_de_reference(racine, ids[nom], q["sql"])

        assert len(tableau) >= 2, q["question"]


def test_large_a_six_sources_150_colonnes_documentees_et_60_termes(racine, ids):
    # Bug attrapé : un projet « large » qui ne l'est pas n'éprouve ni les réductions ni la coupe
    # de la tête.
    from constat import contrats, projets

    ouvert = projets.ouvrir_projet(racine, ids["large"])

    assert sorted(ouvert["contrats"]) == sorted(banc.TABLES_LARGES)
    colonnes = 0
    for table in banc.TABLES_LARGES:
        contrat = contrats.lire_contrat(racine, ids["large"], table)
        colonnes += len(contrat["colonnes"])
        assert all(c["description"] for c in contrat["colonnes"]), table
    assert colonnes == 150
    assert len(ouvert["termes"]) == 60


def test_sale_a_trois_sources_jointes_des_doublons_et_un_dernier_mois_incomplet(racine, ids):
    # Bug attrapé : un projet « sale » trop propre ne montre ni jointure, ni doublon, ni mois
    # incomplet.
    from constat import projets

    ouvert = projets.ouvrir_projet(racine, ids["sale"])
    doublons = banc.lignes_de_reference(
        racine,
        ids["sale"],
        "SELECT commande_id FROM commandes GROUP BY commande_id HAVING count(*) > 1",
    )
    jours = banc.lignes_de_reference(
        racine,
        ids["sale"],
        "SELECT count(DISTINCT date_commande) AS jours FROM commandes WHERE mois = '2026-06'",
    )

    assert sorted(ouvert["contrats"]) == ["clients", "commandes", "produits"]
    assert len(ouvert["relations"]) == 2
    assert len(doublons) - 1 == 5
    assert int(jours[1][0]) <= 10


# --- Rappels, tailles, stabilité ------------------------------------------------------------------


@pytest.mark.parametrize("nom", PROJETS)
def test_rappel_des_colonnes_tient_son_seuil(mesures, nom):
    # Bug attrapé : la coupe de la tête (ou une réduction) fait disparaître des colonnes que
    # des questions désignent.
    assert mesures[nom]["rappel_colonnes"] >= SEUIL_COLONNES[nom], mesures[nom]


@pytest.mark.parametrize("nom", PROJETS)
def test_rappel_des_valeurs_est_d_au_moins_90_pour_cent(mesures, nom):
    # Bug attrapé : une valeur citée sans accent ni casse n'est pas retrouvée sous sa graphie
    # des données.
    assert mesures[nom]["rappel_valeurs"] >= SEUIL_VALEURS, mesures[nom]


@pytest.mark.parametrize("nom", PROJETS)
def test_rappel_des_termes_et_des_metriques_est_mesure_entre_zero_et_un(mesures, nom):
    # Bug attrapé : un rappel non calculé (NaN, None) ; la spec n'en fixe pas le seuil.
    for cle in ("rappel_termes", "rappel_metriques"):
        assert 0.0 <= mesures[nom][cle] <= 1.0


@pytest.mark.parametrize("nom", PROJETS)
def test_la_tete_et_la_queue_tiennent_sous_leur_plafond_sans_tolerance(mesures, nom):
    # Bug attrapé : un budget dépassé d'un caractère (intitulé ou ligne de coupe oubliés).
    assert 0 < mesures[nom]["tete_caracteres"] <= banc.PLAFOND_TETE
    assert 0 < mesures[nom]["queue_caracteres"] <= config.MAX_QUEUE_CARACTERES


@pytest.mark.parametrize("nom", PROJETS)
def test_les_tailles_sont_rendues_en_caracteres_et_en_tokens_approches(mesures, nom):
    # Bug attrapé : taille en tokens absente ou incohérente avec la taille en caractères.
    m = mesures[nom]

    assert m["tete_tokens"] == -(-m["tete_caracteres"] // 4)
    assert m["queue_tokens"] > 0


@pytest.mark.parametrize("nom", PROJETS)
def test_la_tete_est_identique_pour_toutes_les_questions_d_un_projet(mesures, nom):
    # Bug attrapé : la tête lit la demande ou l'horloge, le préfixe du cache change à chaque
    # tour.
    assert mesures[nom]["tete_stable"] is True


def test_le_banc_rend_le_temps_de_la_tete_de_la_queue_et_des_controles_sur_large(racine, ids):
    # Bug attrapé : mesure de temps absente ou négative ; elle est consignée, sans seuil (un
    # seuil serait instable dans le hook de fin de tâche).
    temps = banc.chronometrer(racine, ids["large"], banc.questions("large"))

    assert set(temps) == {"tete_ms", "queue_ms", "controles_ms"}
    assert all(isinstance(v, float) and v >= 0 for v in temps.values())
