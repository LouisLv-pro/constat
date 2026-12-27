"""Contrôle des chiffres (specs 02 et 07, règles R1 à R16) et preuve d'un nombre (spec 29) :
`nombres_non_verifies(texte, tables) -> list[str]` et `preuves(texte, tables) -> list[dict]`.

Groupe de garde : chaque test reprend un ancien test tel quel (mêmes entrées, mêmes
assertions). Seuls les cas paramétrés d'une même fonction aux arcs identiques ont été réduits,
en gardant chaque cas qui fixe un jeton des tables du module (suffixe, devise, unité, liaison,
format de date, nom de colonne, borne). Les propriétés Hypothesis s'ajoutent aux cas, en fin
de fichier. Les tests qui passent par un document cité sont dans `test_citations.py`.
"""

from decimal import Decimal
from typing import Any

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from constat import config
from constat.chiffres import nombres_non_verifies, preuves

MOINS = chr(0x2212)  # signe moins typographique
DEMI_CADRATIN = chr(0x2013)  # tiret demi-cadratin

VENTES = [
    {"ville": "Paris", "ca": 420},
    {"ville": "Lyon", "ca": 310},
    {"ville": "Lille", "ca": 180},
]
AGENCES = [{"agence": "Agence 75", "ca": 10}]


def un_seul_signale(resultat: list[str], nombre: str) -> bool:
    """Un seul nombre signalé, qui commence par `nombre` (la forme exacte n'est pas fixée)."""
    return len(resultat) == 1 and resultat[0].startswith(nombre)


def table_de_villes(lignes: int) -> list[dict[str, Any]]:
    """`lignes` lignes dont aucune cellule ne vaut un petit entier."""
    return [{"ville": f"Ville {chr(65 + i)}", "ca": 1000 + i} for i in range(lignes)]


def table_sans_texte(lignes: int) -> list[dict[str, Any]]:
    """`lignes` lignes sans texte (donc sans libellé chiffré) ni petit entier dans les cellules."""
    return [{"ca": 100_000 + i} for i in range(lignes)]


# --- Spec 02 : lecture et recherche d'un nombre -------------------------------------------------


@pytest.mark.parametrize(
    ("texte", "cellule"),
    [
        ("Paris fait 420 de chiffre d'affaires.", 420),
        ("Le total atteint 1 234,5 sur l'année.", 1234.5),
        ("Le total atteint 1234.5 sur l'année.", 1234.5),
        ("La part de Paris atteint 12 % du total.", 0.12),
        ("La part de Paris atteint 12 % du total.", 12),
        ("Le CA atteint 1,2 M sur l'année.", 1_200_000),
        ("Le CA atteint 1,2 M sur l'année.", 1.2),
        ("Le CA atteint 340 k sur l'année.", 340_000),
        ("Le CA atteint 2,5 Md sur l'année.", 2_500_000_000),
        ("La marge moyenne est de 4,3 points.", 4.31),
        (f"Lyon recule de {MOINS}3 points.", -3),
        ("Lille progresse de +8 points.", 8),
    ],
)
def test_un_nombre_present_dans_une_analyse_est_retrouve(texte: str, cellule: float):
    assert nombres_non_verifies(texte, [[{"libelle": "x", "valeur": cellule}]]) == []


def test_un_nombre_absent_des_analyses_est_signale():
    assert nombres_non_verifies("Paris fait 999 de chiffre d'affaires.", [VENTES]) == ["999"]


def test_seuls_les_nombres_absents_sont_signales():
    assert nombres_non_verifies("Paris fait 420, Lyon 999.", [VENTES]) == ["999"]


def test_un_arrondi_qui_ne_tombe_pas_juste_est_signale():
    # 4,36 arrondi au dixième donne 4,4 : « 4,3 » n'est pas retrouvé.
    assert len(nombres_non_verifies("La marge est de 4,3 points.", [[{"m": 4.36}]])) == 1


def test_un_nombre_est_cherche_dans_toutes_les_tables_donnees():
    autre = [{"mois": "2026-01", "ca": 77}]
    assert nombres_non_verifies("Janvier fait 77.", [VENTES, autre]) == []


def test_sans_table_tout_nombre_est_signale():
    assert nombres_non_verifies("Paris fait 420.", []) == ["420"]


def test_un_texte_sans_nombre_ne_signale_rien():
    assert nombres_non_verifies("", [VENTES]) == []
    assert nombres_non_verifies("Paris mène les ventes.", [VENTES]) == []


@pytest.mark.parametrize(
    "texte",
    [
        "Depuis 1900 et jusqu'en 2100, rien ne change.",
        "Lyon est 3e du classement.",
        "Le T1 est le meilleur trimestre.",
    ],
)
def test_annees_rangs_et_nombres_colles_a_des_lettres_sont_ignores(texte: str):
    assert nombres_non_verifies(texte, [VENTES]) == []


@pytest.mark.parametrize("annee", ["1899", "2101"])
def test_un_nombre_hors_de_la_plage_des_annees_est_controle(annee: str):
    assert nombres_non_verifies(f"Le stock compte {annee} pièces.", [VENTES]) == [annee]


def test_un_nombre_present_dans_un_libelle_est_ignore():
    table = [{"agence": "Agence 75", "ca": 10}]
    assert nombres_non_verifies("L'Agence 75 recule.", [table]) == []


def test_un_nombre_present_dans_un_nom_de_colonne_est_ignore():
    table = [{"ville": "Paris", "top 10": 5}]
    assert nombres_non_verifies("Paris est dans le top 10.", [table]) == []


def test_un_nombre_d_un_libelle_ne_couvre_pas_un_autre_nombre():
    table = [{"agence": "Agence 75", "ca": 10}]
    assert nombres_non_verifies("L'Agence 75 fait 999.", [table]) == ["999"]


# --- Spec 07 : durcissement ---------------------------------------------------------------------


@pytest.mark.parametrize("texte", ["L'agence affiche 75 % de marge."])
def test_un_nombre_de_libelle_suivi_d_un_pourcentage_ou_d_un_suffixe_est_signale(texte: str):
    assert un_seul_signale(nombres_non_verifies(texte, [AGENCES]), "75")


def test_un_nombre_de_libelle_ecrit_nu_passe():
    assert nombres_non_verifies("Le CA de l'agence 75 recule.", [AGENCES]) == []


def test_une_cellule_de_mois_ne_couvre_pas_un_pourcentage():
    table = [{"mois": "2026-12", "ca": 420}]
    assert un_seul_signale(nombres_non_verifies("Le CA monte de 12 %.", [table]), "12")


@pytest.mark.parametrize("date", ["2026-01-15", "15/01/2026"])
def test_une_cellule_de_date_ne_couvre_pas_son_jour(date: str):
    table = [{"jour": date, "ca": 420}]
    assert nombres_non_verifies("Le CA atteint 15 ce jour-là.", [table]) == ["15"]


def test_un_nom_de_colonne_ne_couvre_plus_le_nombre_qu_il_contient():
    table = [{"ville": "Paris", "round(ca, 1)": 420}]
    assert nombres_non_verifies("Paris gagne 1 point.", [table]) == ["1"]


def test_un_nombre_signe_positif_est_signale_sur_une_cellule_negative():
    table = [{"ville": "Lyon", "evolution": -0.08}]
    assert un_seul_signale(nombres_non_verifies("Lyon progresse de +8 %.", [table]), "+8")


@pytest.mark.parametrize("signe", [MOINS, "-"])
def test_un_nombre_negatif_ecrit_avec_son_signe_passe_sur_la_cellule_negative(signe: str):
    table = [{"ville": "Lyon", "evolution": -3}]
    assert nombres_non_verifies(f"Lyon varie de {signe}3 points.", [table]) == []


def test_un_nombre_sans_signe_se_compare_en_valeur_absolue():
    table = [{"ville": "Lyon", "evolution": -3}]
    assert nombres_non_verifies("Lyon recule de 3 points.", [table]) == []


def test_un_nombre_signe_negatif_est_signale_sur_une_cellule_positive():
    table = [{"ville": "Lyon", "evolution": 3}]
    assert nombres_non_verifies("Lyon varie de -3 points.", [table]) == ["-3"]


@pytest.mark.parametrize(
    ("texte", "cellule"),
    [
        ("Le CA atteint 340 K sur l'année.", 340_000),
        ("Le CA atteint 12 Mds sur l'année.", 12_000_000_000),
        ("Le CA atteint 1,2 Mrd sur l'année.", 1_200_000_000),
    ],
)
def test_les_suffixes_k_majuscule_mds_et_mrd_sont_lus_a_leur_echelle(texte: str, cellule: int):
    assert nombres_non_verifies(texte, [[{"ville": "Paris", "ca": cellule}]]) == []


@pytest.mark.parametrize("texte", ["Le CA atteint 340 K."])
def test_un_nombre_a_suffixe_absent_a_son_echelle_est_signale(texte: str):
    table = [{"ville": "Paris", "ca": 999}]
    assert len(nombres_non_verifies(texte, [table])) == 1


@pytest.mark.parametrize("cellule", ["1e9999999"])
def test_une_cellule_demesuree_ne_leve_pas_et_est_ignoree(cellule: str):
    table = [{"ville": "Lille", "ca": cellule}, {"ville": "Paris", "ca": "420"}]
    assert nombres_non_verifies("Paris fait 420, Lyon 77.", [table]) == ["77"]


# --- R1. Devise accolée -------------------------------------------------------------------------

PARIS_120 = [{"ville": "Paris", "ca": 120}]


@pytest.mark.parametrize(
    ("texte", "nombre"),
    [
        pytest.param("Panier moyen de 1950 €", "1950", id="spec-1950-euro"),
        pytest.param("2024 euros de remise", "2024", id="spec-2024-euros"),
        pytest.param("Le panier atteint $2024.", "$2024", id="spec-dollar-devant"),
        pytest.param("Panier moyen de 1950€.", "1950", id="euro-colle"),
        pytest.param("Remise de 2024 EUR.", "2024", id="eur"),
        pytest.param("Remise de 2024 USD.", "2024", id="usd"),
        pytest.param("Remise de 1950 CHF.", "1950", id="chf"),
        pytest.param("Remise de 2024 dollars.", "2024", id="dollars"),
        pytest.param("Remise de 1950 £.", "1950", id="livre-apres"),
        pytest.param("Remise de £1950.", "£1950", id="livre-devant"),
        pytest.param("Remise de €2024.", "€2024", id="euro-devant"),
    ],
)
def test_r1_une_annee_suivie_ou_precedee_d_une_devise_est_signalee(texte: str, nombre: str):
    resultat = nombres_non_verifies(texte, [PARIS_120])

    assert len(resultat) == 1, resultat
    assert nombre.strip("$€£") in resultat[0]


@pytest.mark.parametrize(
    "texte",
    [
        pytest.param("En 2026, Paris mène.", id="en-2026"),
        pytest.param("Bilan des ventes 2026", id="bilan-2026"),
        pytest.param(f"Les ventes 2020{DEMI_CADRATIN}2024.", id="intervalle-demi-cadratin"),
        pytest.param("Paris fait 120 € de CA.", id="montant-present"),
    ],
)
def test_r1_une_annee_sans_devise_ou_un_montant_present_passe(texte: str):
    assert nombres_non_verifies(texte, [PARIS_120]) == []


def test_r1_un_nombre_de_libelle_suivi_d_une_devise_est_signale():
    table = [{"agence": "Agence 75", "ca": 10}]

    assert un_seul_signale(nombres_non_verifies("L'agence a dépensé 75 €.", [table]), "75")


def test_r1_un_petit_entier_suivi_d_une_devise_n_est_pas_exempte_par_le_nombre_de_lignes():
    table = [{"ville": f"Ville {chr(65 + i)}", "ca": 1000 + i} for i in range(5)]

    assert un_seul_signale(nombres_non_verifies("Le panier coûte 3 €.", [table]), "3")


# --- R2. Colonnes de calendrier ou de rang ------------------------------------------------------

MOIS_EVOL = [{"mois": 7, "evol_pct": 2.1}]


@pytest.mark.parametrize(
    "texte",
    [
        pytest.param("Le CA progresse de 7 %.", id="spec-7-pct"),
        pytest.param("Le CA varie de +7 points.", id="signe-seul"),
    ],
)
def test_r2_un_nombre_signe_ou_suffixe_ne_se_compare_pas_a_une_colonne_mois(texte: str):
    resultat = nombres_non_verifies(texte, [MOIS_EVOL])

    assert len(resultat) == 1, resultat
    assert "7" in resultat[0]


@pytest.mark.parametrize(
    "texte",
    [
        pytest.param("Le CA progresse de +2,1 % en juillet.", id="spec-plus-2-1-pct"),
        pytest.param("Le mois 7 est le meilleur.", id="spec-mois-7-nu"),
    ],
)
def test_r2_la_mesure_signee_ou_le_mois_ecrit_nu_passe(texte: str):
    assert nombres_non_verifies(texte, [MOIS_EVOL]) == []


@pytest.mark.parametrize(
    "colonne",
    [
        "mois",
        "annee",
        "trimestre",
        "semaine",
        "jour",
        "rang",
        "month",
        "year",
        "quarter",
        "week",
        "day",
        "rank",
        "Année",
        "MOIS",
    ],
)
def test_r2_chaque_colonne_de_calendrier_ou_de_rang_est_ignoree_pour_un_pourcentage(colonne: str):
    table = [{colonne: 7, "evol_pct": 2.1}]

    assert len(nombres_non_verifies("Le CA progresse de 7 %.", [table])) == 1


@pytest.mark.parametrize("colonne", ["ventes", "mois_actifs"])
def test_r2_une_colonne_ordinaire_couvre_toujours_un_pourcentage(colonne: str):
    table = [{colonne: 7, "evol_pct": 2.1}]

    assert nombres_non_verifies("Le CA progresse de 7 %.", [table]) == []


# --- R3. Dates dans un texte --------------------------------------------------------------------

UNE_LIGNE = [{"ville": "Paris", "ca": 420}]
TROIS_LIGNES = [
    {"ville": "Paris", "ca": 420},
    {"ville": "Lyon", "ca": 310},
    {"ville": "Lille", "ca": 180},
]


@pytest.mark.parametrize(
    "texte",
    [
        pytest.param("CA en k€, au 31/12/2025", id="spec-jj-mm-aaaa"),
        pytest.param("CA au 31 décembre 2025", id="spec-jour-mois-lettres-annee"),
        pytest.param("CA arrêté le 15 mars", id="jour-mois-lettres"),
        pytest.param("CA au 31/12/25", id="jj-mm-aa"),
        pytest.param("CA au 31-12-2025", id="jj-mm-aaaa-tirets"),
        pytest.param("CA au 31.12.2025", id="jj-mm-aaaa-points"),
        pytest.param("CA au 2025-12-31", id="aaaa-mm-jj"),
        pytest.param("CA de 2025-12", id="aaaa-mm"),
        pytest.param("CA de 12/2025", id="mm-aaaa"),
    ],
)
def test_r3_une_date_ecrite_dans_le_texte_n_est_pas_controlee(texte: str):
    assert nombres_non_verifies(texte, [TROIS_LIGNES]) == []


@pytest.mark.parametrize(
    ("texte", "nombre"),
    [
        pytest.param("Le ratio vaut 3.1415.", "3.1415", id="spec-3-1415"),
        pytest.param("Le ratio vaut 12.2024.", "12.2024", id="spec-12-2024"),
        pytest.param("CA arrêté le 45 mars.", "45", id="jour-impossible"),
    ],
)
def test_r3_un_decimal_ou_une_fausse_date_reste_controle(texte: str, nombre: str):
    assert un_seul_signale(nombres_non_verifies(texte, [UNE_LIGNE]), nombre)


# Bug attrapé (spec 100) : seul le dernier jour est lu comme une date, le premier est « non prouvé ».
@pytest.mark.parametrize(
    "texte",
    [
        "La panne des 12 et 13 mars 2026",
        "Promotions du 25 au 29 novembre",
        "Fermeture de 5 à 9 mai",
        "Panne des 12-13 mars",
        f"Panne des 12 {chr(0x2013)} 13 mars",
        "Ouvert les 1er et 2 avril",
        "Les 12, 13 et 14 mars 2026",
    ],
)
def test_r3_plusieurs_jours_d_un_meme_mois_sont_une_date(texte: str):
    assert nombres_non_verifies(texte, [UNE_LIGNE]) == []


# Bug attrapé (spec 100) : un chiffre sans preuve passe parce qu'une date le suit.
@pytest.mark.parametrize(
    ("texte", "nombre"),
    [
        ("Recul de 12 % et 13 mars en panne", "12 %"),
        ("Recul de -12 et 13 mars en panne", "-12"),
        ("Recul de 1,5 et 13 mars en panne", "1,5"),
        ("Recul de 12 € et 13 mars en panne", "12"),
        ("Recul de €12 et 13 mars en panne", "12"),
        ("Recul de 312 et 13 mars en panne", "312"),
        ("Hausse de 12, 13 mars compris", "12"),
        ("Les 45 et 13 mars", "45"),
    ],
)
def test_r3_un_nombre_devant_une_date_reste_controle(texte: str, nombre: str):
    assert un_seul_signale(nombres_non_verifies(texte, [UNE_LIGNE]), nombre)


def test_r3_une_fraction_reste_controlee():
    resultat = nombres_non_verifies("Les 3/4 du CA viennent de Paris.", [UNE_LIGNE])

    assert resultat != []
    assert any(r.startswith(("3", "4")) for r in resultat), resultat


def test_r3_un_nombre_faux_a_cote_d_une_date_reste_signale():
    resultat = nombres_non_verifies("Au 31/12/2025, Paris fait 999.", [TROIS_LIGNES])

    assert resultat == ["999"]


# --- R4. Petits entiers de structure ------------------------------------------------------------


@pytest.mark.parametrize(
    "texte",
    [
        pytest.param("Paris est dans le top 3.", id="spec-top-3"),
        pytest.param("Le CA progresse sur 12 mois.", id="spec-sur-12-mois"),
        pytest.param("Les 1 et 12 sont aux bornes.", id="bornes-1-et-n"),
    ],
)
def test_r4_un_petit_entier_nu_jusqu_au_nombre_de_lignes_passe(texte: str):
    assert nombres_non_verifies(texte, [table_de_villes(12)]) == []


def test_r4_sur_12_mois_est_signale_si_la_plus_grande_table_n_a_que_5_lignes():
    assert nombres_non_verifies("Le CA progresse sur 12 mois.", [table_de_villes(5)]) == ["12"]


def test_r4_le_nombre_de_lignes_plus_un_est_signale():
    assert nombres_non_verifies("Les 6 villes progressent.", [table_de_villes(5)]) == ["6"]


def test_r4_la_borne_est_la_plus_grande_des_tables_donnees():
    tables = [table_de_villes(2), table_de_villes(5)]
    assert nombres_non_verifies("Les 5 villes progressent.", tables) == []


@pytest.mark.parametrize(
    ("texte", "nombre"),
    [
        pytest.param("Aucun magasin : 0 incident.", "0", id="zero"),
        pytest.param("Le CA monte de 2,5 points.", "2,5", id="decimal"),
        pytest.param("Le CA monte de +3 points.", "+3", id="signe"),
        pytest.param("Le CA monte de 3 %.", "3", id="pourcentage"),
    ],
)
def test_r4_un_entier_non_nu_ou_hors_plage_n_est_pas_exempte(texte: str, nombre: str):
    assert un_seul_signale(nombres_non_verifies(texte, [table_de_villes(5)]), nombre)


@pytest.mark.parametrize("unite", ["point", "points", "pt", "pts"])
def test_r4_un_entier_suivi_de_points_est_une_mesure_pas_un_rang(unite: str):
    assert nombres_non_verifies(f"Paris gagne 3 {unite}.", [table_de_villes(5)]) == ["3"]


def test_r4_sans_table_un_petit_entier_reste_signale():
    assert nombres_non_verifies("Les 3 premières villes.", []) == ["3"]


# --- R4 bis. Suffixes en toutes lettres ---------------------------------------------------------


@pytest.mark.parametrize(
    ("texte", "cellule"),
    [
        pytest.param("Le CA atteint 1,2 million.", 1_200_000, id="spec-1-2-million"),
        pytest.param("Le CA atteint 1,2 million.", 1.2, id="million-seconde-lecture"),
        pytest.param("Le CA atteint 2 millions.", 2_000_000, id="millions"),
        pytest.param("Le CA atteint 3 milliards.", 3_000_000_000, id="milliards"),
        pytest.param("Le CA atteint 1 milliard.", 1_000_000_000, id="milliard"),
        pytest.param("Le stock compte 4 milliers de pièces.", 4000, id="milliers"),
        pytest.param("Le stock compte 1 millier de pièces.", 1000, id="millier"),
    ],
)
def test_r4_bis_un_suffixe_en_toutes_lettres_est_lu_a_son_echelle(texte: str, cellule: float):
    assert nombres_non_verifies(texte, [[{"ville": "Paris", "ca": cellule}]]) == []


@pytest.mark.parametrize(
    "texte", [pytest.param("Le CA atteint 3 milliards.", id="spec-3-milliards")]
)
def test_r4_bis_un_nombre_a_suffixe_en_lettres_absent_est_signale(texte: str):
    assert len(nombres_non_verifies(texte, [[{"ville": "Paris", "ca": 120}]])) == 1


# --- R5. Tiret demi-cadratin --------------------------------------------------------------------


def test_r5_un_demi_cadratin_devant_un_nombre_est_un_signe_moins_signale_sur_une_cellule_positive():
    table = [{"ville": "Lyon", "evolution": 3}]

    resultat = nombres_non_verifies(f"Lyon recule de {DEMI_CADRATIN}3 %.", [table])

    assert len(resultat) == 1, resultat


@pytest.mark.parametrize("cellule", [-3, -0.03])
def test_r5_un_demi_cadratin_devant_un_nombre_passe_sur_la_cellule_negative(cellule: float):
    table = [{"ville": "Lyon", "evolution": cellule}]

    assert nombres_non_verifies(f"Lyon recule de {DEMI_CADRATIN}3 %.", [table]) == []


def test_r5_un_demi_cadratin_entre_deux_nombres_est_un_intervalle():
    table = [{"bas": 3, "haut": 5}]

    assert nombres_non_verifies(f"Entre 3{DEMI_CADRATIN}5 points de marge.", [table]) == []


def test_r5_un_intervalle_d_annees_au_demi_cadratin_passe():
    assert nombres_non_verifies(f"Ventes 2020{DEMI_CADRATIN}2024.", [UNE_LIGNE]) == []


# --- R12. Un nombre à devise ignore les colonnes de calendrier ----------------------------------


def test_r12_un_montant_a_devise_ne_se_compare_pas_a_une_colonne_mois():
    # Bug attrapé : la devise saute R2 et « 12 € » est couvert par le mois de décembre.
    table = [{"mois": m, "ca": 1000 + m} for m in range(1, 13)]

    resultat = nombres_non_verifies("Le panier moyen atteint 12 €.", [table])

    assert un_seul_signale(resultat, "12"), resultat


def test_r12_un_montant_a_devise_ne_se_compare_pas_a_une_colonne_annee():
    # Bug attrapé : « 2024 euros » couvert par la cellule `annee` = 2024, remise inventée publiée.
    table = [{"annee": 2024, "ca": 500}]

    resultat = nombres_non_verifies("2024 euros de remise.", [table])

    assert un_seul_signale(resultat, "2024"), resultat


def test_r12_un_montant_a_devise_ne_se_compare_pas_a_une_colonne_rang():
    # Bug attrapé : la liste des colonnes écartées pour une devise oublie `rang`.
    table = [{"rang": 3, "ca": 500}]

    resultat = nombres_non_verifies("Le panier coûte 3 €.", [table])

    assert un_seul_signale(resultat, "3"), resultat


def test_r12_un_montant_a_devise_reste_couvert_par_une_colonne_ordinaire():
    # Bug attrapé : la correction écarte toutes les colonnes pour une devise, tout est signalé.
    table = [{"mois": m, "panier": 12 if m == 1 else 1000 + m} for m in range(1, 13)]

    assert nombres_non_verifies("Le panier moyen atteint 12 €.", [table]) == []


# --- R13. Colonne de calendrier nommée par DuckDB -----------------------------------------------


@pytest.mark.parametrize(
    "colonne",
    [
        "month(date)",
        "date_part('month', d)",
        "datepart('year', d)",
        "extract(month from d)",
        "EXTRACT(YEAR FROM d)",
    ],
)
def test_r13_une_colonne_de_fonction_de_date_est_ignoree_pour_un_pourcentage_signe(colonne: str):
    # Bug attrapé : seul le nom exact `mois` est reconnu, `month(date)` couvre « +7 % ».
    table = [{colonne: 7, "evol": 2.1}]

    resultat = nombres_non_verifies("Le CA progresse de +7 %.", [table])

    assert un_seul_signale(resultat, "+7"), resultat


@pytest.mark.parametrize(
    ("texte", "nombre"),
    [
        pytest.param("Le CA progresse de +7 points.", "+7", id="signe"),
        pytest.param("Le CA atteint 7 k.", "7", id="suffixe"),
        pytest.param("Le panier atteint 7 €.", "7", id="devise"),
    ],
)
def test_r13_une_colonne_month_est_ignoree_pour_un_nombre_signe_suffixe_ou_a_devise(
    texte: str, nombre: str
):
    # Bug attrapé : R13 appliqué aux pourcentages seulement, pas au signe ni à la devise (R12).
    table = [{"month(date)": 7, "evol": 2.1}]

    resultat = nombres_non_verifies(texte, [table])

    assert un_seul_signale(resultat, nombre), resultat


@pytest.mark.parametrize("colonne", ["ca_mois"])
def test_r13_une_colonne_qui_contient_un_mot_de_calendrier_reste_ordinaire(colonne: str):
    # Bug attrapé : la détection cherche « mois » ou « jour » n'importe où dans le nom.
    table = [{colonne: 7, "autre": 2.1}]

    assert nombres_non_verifies("Le CA progresse de +7 %.", [table]) == []


def test_r13_un_nombre_a_suffixe_qui_vient_de_ca_mois_passe():
    # Bug attrapé : `ca_mois` pris pour une colonne de calendrier, « 340 k » signalé à tort.
    table = [{"ca_mois": 340, "evol_jour": 2.1}]

    assert nombres_non_verifies("Le CA atteint 340 k.", [table]) == []


# --- R14. Borne d'un intervalle -----------------------------------------------------------------

# 5 villes, aucune cellule à 2 ; 5 est présent (colonne `evol`) pour isoler le sort du 2.
CINQ_VILLES = [
    {"ville": ville, "ca": 1000 + i, "evol": 5}
    for i, ville in enumerate(["Paris", "Lyon", "Lille", "Nantes", "Rennes"])
]


@pytest.mark.parametrize(
    "texte",
    [
        pytest.param("Les villes progressent de 2 à 5 %.", id="spec-de-2-a-5-pct"),
        pytest.param("Les villes progressent entre 2 et 5 %.", id="spec-entre-2-et-5-pct"),
        pytest.param(f"Les villes progressent de 2{DEMI_CADRATIN}5 %.", id="spec-2-5-pct-tiret"),
        pytest.param("Les villes progressent de 2 à 5 points.", id="spec-de-2-a-5-points"),
        pytest.param("Le panier va de 2 à 5 €.", id="devise"),
    ],
)
def test_r14_la_borne_basse_d_un_intervalle_mesure_n_est_pas_un_rang(texte: str):
    # Bug attrapé : le 2 de « 2 à 5 % » est exempté comme petit entier (R4), écart inventé publié.
    resultat = nombres_non_verifies(texte, [CINQ_VILLES])

    assert un_seul_signale(resultat, "2"), resultat


def test_r14_la_borne_basse_d_un_intervalle_au_trait_d_union_n_est_pas_un_rang():
    # Bug attrapé : seuls `à`, `et` et le demi-cadratin sont vus, « 2-5 % » garde le 2 exempté.
    resultat = nombres_non_verifies("Les villes progressent de 2-5 %.", [CINQ_VILLES])

    assert any(r.startswith("2") for r in resultat), resultat


@pytest.mark.parametrize(
    "texte",
    [
        pytest.param(f"Les ventes 2020{DEMI_CADRATIN}2024.", id="spec-2020-2024"),
        pytest.param("De 3 à 5 villes progressent.", id="spec-3-a-5-villes"),
    ],
)
def test_r14_un_intervalle_sans_mesure_passe_comme_avant(texte: str):
    # Bug attrapé : toute borne d'intervalle perd l'exemption, années et rangs signalés à tort.
    assert nombres_non_verifies(texte, [CINQ_VILLES]) == []


# --- R15. Unités de mesure qui ne sont pas des rangs --------------------------------------------


@pytest.mark.parametrize(
    ("texte", "nombre"),
    [
        pytest.param("La marge gagne 8 pp.", "8", id="spec-8-pp"),
        pytest.param("Paris vend 3 fois plus que Lille.", "3", id="spec-3-fois"),
        pytest.param("La marge atteint 12 pour cent.", "12", id="spec-12-pour-cent"),
    ],
)
def test_r15_un_entier_suivi_d_une_unite_de_mesure_n_est_pas_exempte(texte: str, nombre: str):
    # Bug attrapé : seuls `point(s)` et `pt(s)` retirent l'exemption, « 8 pp » inventé passe.
    resultat = nombres_non_verifies(texte, [table_sans_texte(12)])

    assert un_seul_signale(resultat, nombre), resultat


@pytest.mark.parametrize("texte", ["La marge gagne 8 pp."])
def test_r15_une_mesure_presente_dans_une_cellule_passe(texte: str):
    # Bug attrapé : ces unités font signaler le nombre même quand une cellule le porte.
    assert nombres_non_verifies(texte, [[{"ville": "Paris", "ecart": 8}]]) == []


# --- R16. Plafond du rang -----------------------------------------------------------------------


def test_r16_avec_365_lignes_un_entier_au_dela_du_plafond_est_signale():
    # Bug attrapé : une analyse journalière exempte tout entier jusqu'à 365, « 40 magasins » passe.
    assert nombres_non_verifies("Ouvrir 40 magasins.", [table_sans_texte(365)]) == ["40"]


@pytest.mark.parametrize(
    "texte", [pytest.param("Le CA progresse sur 12 mois.", id="spec-sur-12-mois")]
)
def test_r16_avec_365_lignes_un_petit_rang_passe(texte: str):
    # Bug attrapé : le plafond remplace le nombre de lignes au lieu de le borner (min).
    assert nombres_non_verifies(texte, [table_sans_texte(365)]) == []


def test_r16_le_plafond_lui_meme_est_exempte():
    # Bug attrapé : borne exclusive, « 24 » signalé alors que la plage va de 1 à 24.
    assert nombres_non_verifies("Les 24 magasins progressent.", [table_sans_texte(365)]) == []


def test_r16_le_plafond_plus_un_est_signale():
    # Bug attrapé : borne décalée d'un, « 25 » exempté.
    assert nombres_non_verifies("Les 25 magasins progressent.", [table_sans_texte(365)]) == ["25"]


def test_r16_le_plafond_est_lu_dans_la_config_a_l_appel(monkeypatch: pytest.MonkeyPatch):
    # Bug attrapé : 24 écrit en dur dans `chiffres.py`, le réglage `CONSTAT_MAX_RANG_EXEMPTE` est sans effet.
    monkeypatch.setattr(config, "MAX_RANG_EXEMPTE", 50)

    assert nombres_non_verifies("Ouvrir 40 magasins.", [table_sans_texte(365)]) == []


def test_r16_un_plafond_abaisse_dans_la_config_signale_un_rang_plus_petit(
    monkeypatch: pytest.MonkeyPatch,
):
    # Bug attrapé : le réglage est lu mais ignoré quand il est plus petit que le nombre de lignes.
    monkeypatch.setattr(config, "MAX_RANG_EXEMPTE", 10)

    assert nombres_non_verifies("Le CA progresse sur 12 mois.", [table_sans_texte(365)]) == ["12"]


def test_r16_un_entier_au_dela_du_plafond_passe_s_il_est_dans_une_cellule():
    # Bug attrapé : le plafond signale tout entier plus grand, même présent dans une cellule.
    table = [{"semaine": s, "ca": 100_000 + s} for s in range(1, 53)]

    assert nombres_non_verifies("Le CA est suivi sur 52 semaines.", [table]) == []


# --- Spec 29 : preuves d'un nombre (`chiffres.preuves`), fonction pure -------------------------

EVOLUTION = "evolution-par-ville"
EVOLUTION_CSV = [
    {"ville": "Lille", "evolution_pct": "3.0"},
    {"ville": "Lyon", "evolution_pct": "12.0"},
    {"ville": "Paris", "evolution_pct": "5.0"},
]


def test_un_nombre_retrouve_donne_sa_cellule_analyse_colonne_rang_et_repere():
    # Bug attrapé : la preuve oublie la cellule (le contrôle ne rend que les absents), compte le
    # rang à partir de 0 ou perd le repère de la ligne.
    resultat = preuves("Lyon gagne 12 %.", {EVOLUTION: EVOLUTION_CSV})

    assert len(resultat) == 1
    assert resultat[0]["nombre"] == "12 %"
    assert resultat[0]["etat"] == "retrouve"
    assert resultat[0]["cellules"] == [
        {"analyse": EVOLUTION, "colonne": "evolution_pct", "ligne": 2, "repere": {"ville": "Lyon"}}
    ]
    assert not resultat[0].get("plusieurs")


def test_une_entree_par_nombre_dans_l_ordre_du_texte():
    # Bug attrapé : entrées triées par valeur ou dédoublées par cellule au lieu d'une par nombre.
    resultat = preuves("Lille fait 180, Paris 420.", {"ventes": VENTES})

    assert [e["nombre"] for e in resultat] == ["180", "420"]
    assert [e["cellules"][0]["ligne"] for e in resultat] == [3, 1]


def test_le_nombre_garde_son_ecriture_a_suffixe():
    # Bug attrapé : `nombre` rendu normalisé (`1200000`) : l'interface ne retrouve plus le texte.
    resultat = preuves("Le CA atteint 1,2 M.", {"t": [{"libelle": "x", "ca": 1_200_000}]})

    assert [(e["nombre"], e["etat"]) for e in resultat] == [("1,2 M", "retrouve")]


def test_un_nombre_retrouve_dans_deux_analyses_a_deux_cellules_dans_l_ordre_des_analyses():
    # Bug attrapé : seule la première analyse est citée, ou l'ordre suit un tri alphabétique des
    # colonnes au lieu des analyses.
    tables = {
        "analyse-a": [{"ville": "Lyon", "ca": 310}],
        "analyse-b": [{"ville": "Nice", "ca": 100}, {"ville": "Brest", "ca": 310}],
    }

    (resultat,) = preuves("Le CA atteint 310.", tables)

    assert [(c["analyse"], c["ligne"], c["repere"]) for c in resultat["cellules"]] == [
        ("analyse-a", 1, {"ville": "Lyon"}),
        ("analyse-b", 2, {"ville": "Brest"}),
    ]


def test_trois_cellules_sont_toutes_rendues_et_plusieurs_reste_faux():
    # Bug attrapé : `plusieurs` vrai dès la troisième cellule (borne décalée d'un cran).
    table = [{"ville": v, "ca": 310} for v in ("Lyon", "Nice", "Brest")]

    (resultat,) = preuves("Le CA atteint 310.", {"t": table})

    assert [c["ligne"] for c in resultat["cellules"]] == [1, 2, 3]
    assert not resultat.get("plusieurs")


def test_au_dela_de_trois_cellules_les_trois_premieres_sont_gardees_et_plusieurs_est_vrai():
    # Bug attrapé : toutes les cellules sont rendues (fiche démesurée), ou `plusieurs` oublié.
    table = [{"ville": v, "ca": 310} for v in ("Lyon", "Nice", "Brest", "Metz", "Caen")]

    (resultat,) = preuves("Le CA atteint 310.", {"t": table})

    assert [c["ligne"] for c in resultat["cellules"]] == [1, 2, 3]
    assert resultat["plusieurs"] is True


def test_le_repere_garde_trois_colonnes_de_texte_de_quarante_caracteres_sans_les_nombres():
    # Bug attrapé : repère sans plafond (fiche lourde), nombre rangé dans le repère, texte non coupé.
    ligne = {"a": "x" * 50, "b": "bb", "c": "cc", "d": "dd", "e": "ee", "ca": 7}

    (resultat,) = preuves("Le total fait 7.", {"t": [ligne]})

    (cellule,) = resultat["cellules"]
    assert cellule["colonne"] == "ca"
    assert cellule["repere"] == {"a": "x" * 40, "b": "bb", "c": "cc"}


def test_un_nombre_voisin_d_une_cellule_n_est_pas_relie_a_elle():
    # Bug attrapé : comparaison trop large (12 relié à 13,4, ou à la ligne d'à côté) : une preuve
    # fausse vaut pire que pas de preuve.
    table = [{"ville": "Lyon", "evolution_pct": "13.4"}, {"ville": "Nice", "evolution_pct": "7"}]

    voisin, proche = preuves("Lyon gagne 12 %, Nice 13 %.", {"t": table})

    assert (voisin["nombre"], voisin["etat"]) == ("12 %", "absent")
    assert voisin.get("cellules", []) == []
    assert (proche["nombre"], proche["etat"]) == ("13 %", "retrouve")
    assert [c["ligne"] for c in proche["cellules"]] == [1]


def test_un_nombre_present_dans_un_libelle_est_exempte_sans_cellule():
    # Bug attrapé : un libellé « Agence 75 » est cité comme cellule prouvant le nombre.
    table = [{"agence": "Agence 75", "ca": 10}]

    (resultat,) = preuves("L'agence 75 recule.", {"t": table})

    assert resultat["etat"] == "exempte"
    assert isinstance(resultat["raison"], str)
    assert resultat["raison"].strip()
    assert resultat.get("cellules", []) == []


def test_une_annee_un_rang_et_un_libelle_sont_exemptes_chacun_avec_sa_raison():
    # Bug attrapé : une seule raison pour toutes les exemptions, ou une exemption sans raison.
    table = [{"agence": "Agence 75", "ca": 10}, {"agence": "Nord", "ca": 20}]
    table.append({"agence": "Sud", "ca": 30})

    resultat = preuves("En 2026, les 3 villes de l'Agence 75 progressent.", {"t": table})

    assert [(e["nombre"], e["etat"]) for e in resultat] == [
        ("2026", "exempte"),
        ("3", "exempte"),
        ("75", "exempte"),
    ]
    raisons = [e["raison"] for e in resultat]
    assert all(isinstance(r, str) and r.strip() for r in raisons)
    assert len(set(raisons)) == 3


def test_un_nombre_invente_est_absent_sans_cellule():
    # Bug attrapé : un nombre sans cellule est rendu « retrouvé » avec une liste vide.
    (resultat,) = preuves("Paris fait 999.", {"ventes": VENTES})

    assert resultat["nombre"] == "999"
    assert resultat["etat"] == "absent"
    assert resultat.get("cellules", []) == []


def test_un_texte_sans_nombre_n_a_aucune_preuve():
    # Bug attrapé : une entrée vide ou une exception pour un texte sans chiffre.
    assert preuves("", {"ventes": VENTES}) == []
    assert preuves("Paris mène les ventes.", {"ventes": VENTES}) == []


def test_sans_analyse_tout_nombre_est_absent():
    # Bug attrapé : sans table, la preuve se tait au lieu de dire « absent ».
    assert [(e["nombre"], e["etat"]) for e in preuves("Paris fait 420.", {})] == [("420", "absent")]


CORPUS_DE_REGLES: list[tuple[str, list[list[dict[str, Any]]]]] = [
    ("Paris fait 420 de chiffre d'affaires.", [VENTES]),
    ("Paris fait 999 de chiffre d'affaires.", [VENTES]),
    ("Paris fait 420, Lyon 999.", [VENTES]),
    ("Janvier fait 77.", [VENTES, [{"mois": "2026-01", "ca": 77}]]),
    ("La marge est de 4,3 points.", [[{"m": 4.36}]]),
    ("La part de Paris atteint 12 % du total.", [[{"libelle": "x", "valeur": 0.12}]]),
    (f"Lyon recule de {MOINS}3 points.", [[{"libelle": "x", "valeur": -3}]]),
    ("+8 % sur le trimestre.", [[{"x": -0.08}]]),
    ("75 % et 75 M, contre l'agence 75.", [[{"agence": "Agence 75", "ca": 10}]]),
    ("12 % en décembre.", [[{"mois": "2026-12", "ca": 1000}]]),
    ("Le stock compte 1899 pièces, puis 340 K.", [VENTES]),
    ("Le total atteint 1 234,5 sur l'année.", [[{"x": 1234.5}]]),
    ("L'agence fait 1e9999999.", [[{"x": "1e9999999"}]]),
]


@pytest.mark.parametrize(("texte", "tables"), CORPUS_DE_REGLES)
def test_les_nombres_absents_des_preuves_sont_exactement_ceux_de_nombres_non_verifies(
    texte: str, tables: list[list[dict[str, Any]]]
):
    # Bug attrapé : `preuves` relit le texte avec ses propres règles et diverge du contrôle des
    # chiffres (spec 07 sans changement) : un nombre bloqué hier passe aujourd'hui, ou l'inverse.
    nommees = {f"t{i}": table for i, table in enumerate(tables)}

    absents = [e["nombre"] for e in preuves(texte, nommees) if e["etat"] == "absent"]

    assert absents == nombres_non_verifies(texte, tables)


# --- Propriétés : lecture des nombres (ajouts, en plus des cas ci-dessus) ----------------------

BLANCS_DE_MILLIERS = ["", " ", chr(0xA0), chr(0x202F)]


@st.composite
def nombre_ecrit(draw: st.DrawFn) -> tuple[str, Decimal, int]:
    """`(écriture, valeur, décimales)` d'un nombre positif : milliers groupés par trois avec un
    blanc (ou sans), décimale en virgule ou en point."""
    entier = draw(st.integers(min_value=0, max_value=10**9))
    decimales = draw(st.integers(min_value=0, max_value=3))
    fraction = draw(st.integers(min_value=0, max_value=10**decimales - 1)) if decimales else 0
    blanc = draw(st.sampled_from(BLANCS_DE_MILLIERS))
    virgule = draw(st.sampled_from([",", "."]))
    chiffres = str(entier)
    groupes = [chiffres[max(i - 3, 0) : i] for i in range(len(chiffres), 0, -3)]
    ecrit = blanc.join(reversed(groupes))
    if decimales:
        ecrit += f"{virgule}{fraction:0{decimales}d}"
        valeur = Decimal(f"{entier}.{fraction:0{decimales}d}")
    else:
        valeur = Decimal(entier)
    return ecrit, valeur, decimales


@given(nombre=nombre_ecrit(), ecart=st.integers(min_value=-499, max_value=499))
def test_propriete_un_nombre_arrondi_a_sa_precision_ecrite_retrouve_sa_cellule(
    nombre: tuple[str, Decimal, int], ecart: int
):
    # Règle générale (spec 02) : une cellule dont l'arrondi au demi supérieur, à la précision
    # écrite, donne le nombre le prouve ; séparateurs de milliers et virgule ou point indifférents.
    ecrit, valeur, decimales = nombre
    cellule = valeur + Decimal(ecart).scaleb(-3 - decimales)

    assert nombres_non_verifies(f"Le total atteint {ecrit} sur l'année.", [[{"x": cellule}]]) == []


@given(nombre=nombre_ecrit())
def test_propriete_un_nombre_qu_aucune_cellule_ne_donne_est_signale_tel_qu_ecrit(
    nombre: tuple[str, Decimal, int],
):
    # Règle générale (spec 02) : une unité de plus sur la dernière décimale écrite ne prouve plus
    # le nombre ; il est rendu tel qu'écrit. Années et rang 1 (une ligne) sont exemptés : écartés.
    ecrit, valeur, decimales = nombre
    assume(decimales or (valeur not in range(1900, 2101) and valeur != 1))
    cellule = valeur + Decimal(1).scaleb(-decimales)

    resultat = nombres_non_verifies(f"Le total atteint {ecrit} sur l'année.", [[{"x": cellule}]])

    assert resultat == [ecrit]


FRAGMENTS = [texte for texte, _ in CORPUS_DE_REGLES] + [
    "Le CA progresse de 7 %.",
    "Le panier coûte 3 €.",
    "Les villes progressent de 2 à 5 %.",
    "CA au 31/12/2025, Paris fait 999.",
    "Paris gagne 3 points.",
    "Le CA atteint 1,2 million.",
]
TABLES = [tables for _, tables in CORPUS_DE_REGLES] + [
    [[{"mois": 7, "evol_pct": 2.1}]],
    [table_de_villes(5)],
    [CINQ_VILLES],
    [],
]


@given(
    fragments=st.lists(st.sampled_from(FRAGMENTS), min_size=1, max_size=4),
    tables=st.sampled_from(TABLES),
)
def test_propriete_preuves_et_controle_lisent_les_memes_absents(
    fragments: list[str], tables: list[list[dict[str, Any]]]
):
    # Règle générale (spec 29) : un nombre `absent` des preuves est exactement un nombre que le
    # contrôle rend, pour tout texte et toutes tables (au doublon près : le contrôle dédoublonne).
    texte = " ".join(fragments)
    nommees = {f"t{i}": table for i, table in enumerate(tables)}

    absents = [e["nombre"] for e in preuves(texte, nommees) if e["etat"] == "absent"]

    assert list(dict.fromkeys(absents)) == nombres_non_verifies(texte, tables)
