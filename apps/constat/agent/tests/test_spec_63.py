"""Spec 63, amendée par les specs 76 et 85 : une composition envoyée par le modèle est ignorée,
jamais refusée (spec 85) ; la marche à suivre ne figure jamais dans un support publié. Le défaut
est le premier graphique possible, tableau en dernier ; la mesure nommée choisit les colonnes
dessinées.

Tout passe par `supports.composer`, sur un projet écrit dans un dossier temporaire. Aucun modèle.
"""

import copy
import csv
import json
from collections.abc import Sequence
from typing import Any

from constat import config, supports

# Fragment propre à la marche à suivre de la spec 63 (refus de composition, retiré par la spec 85).
MARCHE = "analyse dédiée"

# Une période et trois mesures d'unités différentes (deux montants en euros, un taux en %).
# Noms de colonnes qu'aucune phrase ordinaire ne contient (le test de non-fuite les cherche).
LIGNES_UNE_PERIODE: list[dict[str, Any]] = [
    {"mois_facture": "2024-01", "ca_facture": 23500, "marge_brute": 7560, "taux_marge": 32.2},
    {"mois_facture": "2024-02", "ca_facture": 24810, "marge_brute": 7940, "taux_marge": 32.0},
    {"mois_facture": "2024-03", "ca_facture": 26120, "marge_brute": 8610, "taux_marge": 33.0},
    {"mois_facture": "2024-04", "ca_facture": 25430, "marge_brute": 8390, "taux_marge": 33.0},
]
# La même, par zone : une période, un texte et trois mesures. Aucune règle ne la dessine, même
# réduite à une mesure : elle reste le cas « tableau seul » des tests de refus.
COLONNES_TROIS_MESURES = ("mois_facture", "zone_facture", "ca_facture", "marge_brute", "taux_marge")
LIGNES_TROIS_MESURES: list[dict[str, Any]] = [
    {"mois_facture": ligne["mois_facture"], "zone_facture": zone, **ligne}
    for ligne in LIGNES_UNE_PERIODE
    for zone in ("Nordique", "Australe")
]

# Une période de 24 mois et une seule mesure : `courbe` est candidate, pas `barres`
# (24 > MAX_POINTS_BARRES).
LIGNES_24_MOIS: list[dict[str, Any]] = [
    {"mois": f"{2023 + k // 12}-{k % 12 + 1:02d}", "ca": 300 + 7 * k} for k in range(24)
]


def ecrire_analyse(p: Any, id_analyse: str, lignes: Sequence[dict[str, Any]]) -> None:
    """Une analyse déjà calculée : son CSV et sa fiche, comme les écrit `interroger`."""
    p.analyses.mkdir(parents=True, exist_ok=True)
    with (p.analyses / f"{id_analyse}.csv").open("w", encoding="utf-8", newline="") as f:
        ecrivain = csv.DictWriter(f, fieldnames=list(lignes[0]))
        ecrivain.writeheader()
        ecrivain.writerows(lignes)
    (p.analyses / f"{id_analyse}.json").write_text(
        json.dumps({"sql": "SELECT 1", "description": f"Analyse {id_analyse}"}), encoding="utf-8"
    )


def diapositive(analyse: str, titre: str, **champs: Any) -> dict[str, Any]:
    return {"analyse": analyse, "titre": titre, "polarite": "HIGHER_IS_BETTER", **champs}


def demande_de(*diapositives: dict[str, Any]) -> dict[str, Any]:
    return {
        "titre": "Bilan de l'activité",
        "sections": [{"titre": "Activité", "diapositives": list(diapositives)}],
        "conclusion": ["Suivre la marge"],
    }


def tenter(p: Any, demande: dict[str, Any]) -> Any:
    return supports.composer(p.racine, p.id, copy.deepcopy(demande))


def composer(p: Any, demande: dict[str, Any]) -> Any:
    resultat = tenter(p, demande)
    assert resultat.ok is True, resultat.texte
    return resultat


def lignes_de_refus(texte: str) -> list[str]:
    return [ligne for ligne in texte.splitlines() if "n'est pas possible" in ligne]


# --- Spec 85 : une composition envoyée par le modèle est ignorée, jamais refusée ------------


def graphique_publie_de(projet: Any, resultat: Any) -> dict[str, Any]:
    """Le seul graphique de la version que `resultat` vient de publier."""
    fiche = resultat.fiche
    chemin = projet.supports / fiche["support"] / f"v{fiche['version']}" / "support.json"
    support = json.loads(chemin.read_text(encoding="utf-8"))
    (graphique,) = [g for d in support["diapositives"] for g in d.get("graphiques") or []]
    return graphique


def test_une_courbe_envoyee_sur_une_analyse_sans_candidate_est_ignoree_et_le_tableau_publie(
    projet,
):
    # Bug attrapé (spec 85) : un support refusé pour une forme que le modèle n'a plus à choisir,
    # ou une courbe dessinée là où seul le tableau est possible.
    ecrire_analyse(projet, "indicateurs-mensuels", LIGNES_TROIS_MESURES)
    d = demande_de(
        diapositive(
            "indicateurs-mensuels",
            "Le chiffre d'affaires progresse",
            composition="courbe",
        )
    )

    resultat = composer(projet, d)

    assert lignes_de_refus(resultat.texte) == []
    g = graphique_publie_de(projet, resultat)
    assert (g["composition"], g["choisie_par"]) == ("tableau", "regle")


def test_le_retour_ne_cite_ni_colonne_ni_valeur_de_l_analyse(projet):
    # Bug attrapé : pour expliquer la forme retenue, le texte cite les colonnes ou les valeurs de
    # l'analyse (un alias peut porter une valeur sensible). Spec 85 : plus de refus ici.
    ecrire_analyse(projet, "indicateurs-mensuels", LIGNES_TROIS_MESURES)
    d = demande_de(
        diapositive(
            "indicateurs-mensuels",
            "Le chiffre d'affaires progresse",
            composition="evolution",
        )
    )

    resultat = tenter(projet, d)
    assert resultat.texte

    valeurs = {str(v) for ligne in LIGNES_TROIS_MESURES for v in ligne.values()}
    for interdit in (*COLONNES_TROIS_MESURES, *valeurs):
        assert interdit not in resultat.texte, interdit


def test_des_barres_empilees_envoyees_sur_24_mois_sont_ignorees_et_la_courbe_publiee(projet):
    # Bug attrapé (spec 85) : la composition envoyée encore contrôlée (refus) ou appliquée.
    ecrire_analyse(projet, "ca-24-mois", LIGNES_24_MOIS)
    d = demande_de(
        diapositive(
            "ca-24-mois",
            "Le chiffre d'affaires progresse",
            composition="barres_empilees",
        )
    )

    resultat = composer(projet, d)

    assert lignes_de_refus(resultat.texte) == []
    g = graphique_publie_de(projet, resultat)
    assert (g["composition"], g["choisie_par"]) == ("courbe", "regle")


# --- La marche à suivre ------------------------------------------------------------------
# Spec 85 : plus de refus de composition, donc plus de marche à suivre dans un refus. Restent
# les gardes : elle n'apparaît pas dans un support publié.


def test_sans_refus_le_texte_ne_porte_pas_la_marche_a_suivre(projet):
    # Bug attrapé : la marche à suivre est ajoutée à chaque composition, refusée ou non.
    ecrire_analyse(projet, "ca-24-mois", LIGNES_24_MOIS)
    d = demande_de(diapositive("ca-24-mois", "Le chiffre d'affaires progresse"))

    resultat = composer(projet, d)

    assert lignes_de_refus(resultat.texte) == []
    assert MARCHE not in resultat.texte


def test_un_autre_avertissement_n_ajoute_pas_la_marche_a_suivre(projet):
    # Bug attrapé : la marche à suivre est ajoutée dès qu'il y a un avertissement, quel que soit
    # son code.
    ecrire_analyse(projet, "ca-24-mois", LIGNES_24_MOIS)
    d = demande_de(diapositive("ca-24-mois", "Le chiffre d'affaires progresse " + "x" * 70))

    resultat = composer(projet, d)

    assert resultat.fiche["avertissements"], "le titre long devait lever un avertissement"
    assert lignes_de_refus(resultat.texte) == []
    assert MARCHE not in resultat.texte


# --- Moteur : la mesure nommée d'une analyse à plusieurs mesures -------------------------


def graphique_publie(projet) -> dict[str, Any]:
    """Le seul graphique de la dernière version publiée, lu dans `support.json`."""
    chemin = sorted(projet.supports.glob("*/v*/support.json"))[-1]
    support = json.loads(chemin.read_text(encoding="utf-8"))
    (graphique,) = [g for d in support["diapositives"] for g in d.get("graphiques") or []]
    return graphique


def test_la_mesure_nommee_est_dessinee_en_courbe_sans_avertissement(projet):
    # Bug attrapé (cas réel du 2026-12-14) : une analyse à trois mesures d'unités différentes
    # ne se dessine qu'en tableau, même quand la diapositive nomme la mesure à montrer.
    # Spec 85 : la courbe vient de la règle, le modèle ne la nomme plus.
    ecrire_analyse(projet, "indicateurs-mensuels", LIGNES_UNE_PERIODE)
    d = demande_de(
        diapositive("indicateurs-mensuels", "Le chiffre d'affaires progresse", mesure="CA")
    )

    resultat = composer(projet, d)
    g = graphique_publie(projet)

    assert lignes_de_refus(resultat.texte) == []
    assert (g["composition"], g["choisie_par"]) == ("courbe", "regle")
    assert g["encodage"]["categorie"] == "mois_facture"
    assert g["encodage"]["valeurs"] == ["ca_facture"]


def test_la_mesure_nommee_l_emporte_sur_la_premiere_colonne(projet):
    # Bug attrapé : la première mesure est toujours dessinée, quel que soit le nom donné.
    ecrire_analyse(projet, "indicateurs-mensuels", LIGNES_UNE_PERIODE)
    d = demande_de(
        diapositive(
            "indicateurs-mensuels",
            "La marge suit le chiffre d'affaires",
            composition="courbe",
            mesure="Marge",
        )
    )

    composer(projet, d)

    assert graphique_publie(projet)["encodage"]["valeurs"] == ["marge_brute"]


def test_deux_mesures_nommees_de_meme_echelle_sont_dessinees_sans_le_taux(projet):
    # Bug attrapé (vu dans l'app) : « CA et marge » reconnaît aussi `taux_marge` par le mot
    # « marge » ; le taux ne partage pas l'axe des euros et faisait retomber sur le seul CA.
    ecrire_analyse(projet, "indicateurs-mensuels", LIGNES_UNE_PERIODE)
    d = demande_de(
        diapositive(
            "indicateurs-mensuels",
            "La marge suit le chiffre d'affaires",
            composition="courbe",
            mesure="CA et marge",
        )
    )

    composer(projet, d)

    assert graphique_publie(projet)["encodage"]["valeurs"] == ["ca_facture", "marge_brute"]


def test_une_forme_impossible_envoyee_avec_une_mesure_est_ignoree_et_la_mesure_dessinee(projet):
    # Bug attrapé (spec 85) : des barres empilées envoyées par le modèle sur une période à trois
    # mesures refusent le support, ou font perdre la mesure nommée.
    ecrire_analyse(projet, "indicateurs-mensuels", LIGNES_UNE_PERIODE)
    d = demande_de(
        diapositive(
            "indicateurs-mensuels",
            "Le chiffre d'affaires progresse",
            composition="barres_empilees",
            mesure="CA",
        )
    )

    composer(projet, d)
    g = graphique_publie(projet)

    assert (g["composition"], g["choisie_par"]) == ("courbe", "regle")
    assert g["encodage"]["valeurs"] == ["ca_facture"]


def test_la_colonne_qui_partage_le_plus_de_mots_avec_la_mesure_est_dessinee(projet):
    # Bug attrapé : « Taux de marge » retient `marge_brute` (première colonne qui porte le mot
    # « marge ») et écarte `taux_marge` comme non comparable : le graphique montre des euros
    # sous un titre qui parle d'un taux.
    ecrire_analyse(projet, "indicateurs-mensuels", LIGNES_UNE_PERIODE)
    d = demande_de(
        diapositive(
            "indicateurs-mensuels",
            "Le taux de marge reste stable",
            composition="courbe",
            mesure="Taux de marge",
        )
    )

    composer(projet, d)

    assert graphique_publie(projet)["encodage"]["valeurs"] == ["taux_marge"]


def test_modifier_le_libelle_de_la_mesure_ne_change_pas_la_colonne_dessinee(projet):
    # Bug attrapé : le libellé « mesure » est un texte modifiable. Le réécrire (« Marge » en
    # « Rentabilité ») faisait rechoisir la colonne à l'édition : la courbe de la marge devenait
    # en silence celle du chiffre d'affaires.
    ecrire_analyse(projet, "indicateurs-mensuels", LIGNES_UNE_PERIODE)
    d = demande_de(
        diapositive(
            "indicateurs-mensuels",
            "La marge suit le chiffre d'affaires",
            composition="courbe",
            mesure="Marge",
        )
    )
    composer(projet, d)
    assert graphique_publie(projet)["encodage"]["valeurs"] == ["marge_brute"]
    (support,) = [dossier.name for dossier in projet.supports.iterdir() if dossier.is_dir()]

    supports.modifier_textes(
        projet.racine,
        projet.id,
        support,
        1,
        [{"chemin": "sections[0].diapositives[0].mesure", "texte": "Rentabilité"}],
    )

    g = graphique_publie(projet)
    assert g["composition"] == "courbe"
    assert g["encodage"]["valeurs"] == ["marge_brute"]


def test_deux_mesures_nommees_sur_trop_de_categories_retombent_sur_la_premiere(projet):
    # Bug attrapé : « CA et marge » par ville sur 13 villes ne tient pas en barres groupées
    # (12 au plus) ; sans repli, la diapositive perdait aussi les barres du seul CA.
    lignes = [
        {
            "zone_facture": f"Zone{k:02d}",
            "ca_facture": 4000 + k,
            "marge_brute": 1200 + k,
            "taux_marge": 30,
        }
        for k in range(13)
    ]
    ecrire_analyse(projet, "indicateurs-par-zone", lignes)
    d = demande_de(
        diapositive(
            "indicateurs-par-zone",
            "Les zones se tiennent",
            composition="barres",
            mesure="CA et marge",
        )
    )

    composer(projet, d)
    g = graphique_publie(projet)

    assert g["composition"] == "barres"
    assert g["encodage"]["valeurs"] == ["ca_facture"]


def test_sans_mesure_reconnue_la_premiere_mesure_est_dessinee(projet):
    # Bug attrapé : un nom de mesure qu'aucune colonne ne porte rend le tableau seul.
    ecrire_analyse(projet, "indicateurs-mensuels", LIGNES_UNE_PERIODE)
    d = demande_de(
        diapositive(
            "indicateurs-mensuels",
            "L'activité progresse",
            composition="courbe",
            mesure="Activité",
        )
    )

    composer(projet, d)
    g = graphique_publie(projet)

    assert g["composition"] == "courbe"
    assert g["encodage"]["valeurs"] == ["ca_facture"]


def test_sans_demande_le_graphique_de_la_premiere_mesure_est_le_defaut(projet):
    # Bug attrapé : le tableau reste le défaut et cache les autres colonnes d'une analyse à
    # plusieurs mesures quand rien n'est demandé.
    ecrire_analyse(projet, "indicateurs-mensuels", LIGNES_UNE_PERIODE)
    d = demande_de(diapositive("indicateurs-mensuels", "Le chiffre d'affaires progresse"))

    composer(projet, d)
    g = graphique_publie(projet)

    assert (g["composition"], g["choisie_par"]) == ("courbe", "regle")
    assert g["candidates"][0] != "tableau"
    assert g["candidates"][-1] == "tableau"
    assert g["encodage"]["valeurs"] == ["ca_facture"]


def test_jev_actif_choisit_parmi_les_graphiques_d_une_mesure_sans_demande(
    projet, monkeypatch, faux_classifieur
):
    # Bug attrapé : la condition « défaut tableau » de la spec 63 gardée, Jev saute une analyse
    # à plusieurs mesures sans demande.
    monkeypatch.setattr(config, "JEV_COMPOSITION", "actif", raising=False)
    ecrire_analyse(projet, "indicateurs-mensuels", LIGNES_UNE_PERIODE)
    d = demande_de(diapositive("indicateurs-mensuels", "Le chiffre d'affaires progresse"))
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.95)

    resultat = supports.composer(
        projet.racine, projet.id, copy.deepcopy(d), classifieur=classifieur
    )

    assert resultat.ok is True, resultat.texte
    assert classifieur.appels >= 1
    g = graphique_publie(projet)
    assert (g["composition"], g["choisie_par"]) == ("barres", "jev")
    assert g["encodage"]["valeurs"] == ["ca_facture"]
