"""Spec 113 (formes pour les analyses statistiques) et décision 0038 : les rôles `axe`, `borne` et
`repere` lus dans le résultat, les compositions `escalier` et `intervalles`, la bande, les repères et
la diagonale. Par le moteur (`rendu`, sans E/S), puis par l'outil `afficher` avec un faux modèle.
Ni réseau ni clé.

Hypothèses de ces tests, au-delà de la spec :
- « reste un tableau » : la composition est `tableau`, et ni `courbe` ni `escalier` n'est candidate ;
- dans une série par modalité, un point absent de l'analyse vaut `None`, comme pour une période ;
- un champ de `donnees` ou d'`encodage` sans objet est absent ou vide, sans distinction ;
- nommer l'axe seul dans `mesures` ne change rien non plus ;
- un numéro d'ordre se reconnaît à un mot entier du nom, comme les autres rôles : `remplissage_pct`
  contient « pli » et reste un axe ;
- `forme_attendue` rend la phrase de refus sans le nom de la forme, comme avant la spec.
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
from hypothesis import assume, given
from hypothesis import strategies as st
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver

from constat import config, contrats, decisions, projets, rendu, requetes, supports
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet
from constat.prompts import SYSTEM_PROMPT
from constat.supports import DemandeSupport
from constat.tools import creer_outils

Table = tuple[list[str], list[list[str]]]
SANS_MASQUE = requetes.Masquage(valeurs=frozenset(), verrouillees=frozenset(), choix={})
VERROUILLEE = requetes.Masquage(valeurs=frozenset(), verrouillees=frozenset({"a"}), choix={})
CHEMIN = "sections[0].diapositives[0].graphiques[0]"
PREDIT_OBSERVE = "prédit = observé"
HASARD = "hasard"


# --- Outils : le moteur, sans E/S ----------------------------------------------------------------


def table(colonnes: Sequence[str], *lignes: Sequence[Any]) -> Table:
    return list(colonnes), [["" if c is None else str(c) for c in ligne] for ligne in lignes]


def colonne(nom: str, unite: str = "", **champs: Any) -> dict[str, Any]:
    """Une mesure au contrat, non additive sauf mention contraire."""
    return {
        "nom": nom,
        "role": "mesure",
        "unite": unite,
        "sensible": False,
        "agregation": "moyenne",
        "additivite": "non_additive",
        "non_additive_sur": "",
        **champs,
    }


def additive(nom: str) -> dict[str, Any]:
    return colonne(nom, agregation="somme", additivite="additive")


def nommee(nom: str, libelle: str, unite: str = "") -> dict[str, Any]:
    return colonne(nom, unite, libelle=libelle, origines={"libelle": "utilisateur"})


def contrat(*colonnes: dict[str, Any]) -> dict[str, dict]:
    return {"essai": {"table": "essai", "colonnes": list(colonnes), "cle": []}}


def dessin(
    t: Table,
    *,
    forme: str | None = None,
    mesures: Sequence[str] = (),
    contrats_: dict[str, dict] | None = None,
    regles: requetes.Masquage = SANS_MASQUE,
) -> dict[str, Any]:
    """Le graphique de l'analyse `a` et ses `donnees`, comme `afficher` les produit."""
    contexte = (contrats_ or {}, [], regles)
    a = rendu.analyse("a", t, *contexte)
    graphique, _ = rendu.dessiner(a, t, *contexte, forme, mesures)
    return rendu.dessin_lisible(graphique, t, *contexte)


def valeurs_des_series(g: dict[str, Any]) -> list[list[Any]]:
    return [s["valeurs"] for s in g["donnees"]["series"]]


def par_modalite(g: dict[str, Any]) -> dict[str, dict[float, Any]]:
    """`{modalité: {valeur d'axe: valeur}}`, sans les points absents."""
    axe = g["donnees"]["axe"]["valeurs"]
    return {
        s["nom"]: {x: v for x, v in zip(axe, s["valeurs"], strict=True) if v is not None}
        for s in g["donnees"]["series"]
    }


def cellules(g: dict[str, Any], rang: int) -> list[str]:
    """Une colonne d'un tableau. Il arrondit et écrit « 0,95 » : y chercher « 0.9517 » ne prouverait
    pas qu'elle est masquée."""
    return [ligne[rang] for ligne in g["donnees"]["lignes"]]


def sur_axe_numerique(g: dict[str, Any]) -> bool:
    """Vrai si l'analyse a un axe numérique : `escalier` n'est candidat que dans ce cas."""
    return "escalier" in g["candidates"]


def resolu_de(t: Table, titre: str, mesure: str | None = None) -> dict[str, Any]:
    """Le support d'une diapositive sur l'analyse `a`."""
    demande = DemandeSupport.model_validate(
        {
            "titre": "Bilan des essais",
            "sections": [{"titre": "Essais", "diapositives": [{"analyse": "a", "titre": titre}]}],
            "conclusion": ["Poursuivre les essais."],
        }
    ).model_dump(mode="json")
    if mesure:
        demande["sections"][0]["diapositives"][0]["mesure"] = mesure
    return rendu.resoudre(
        demande=demande,
        tables={"a": t},
        contrats={},
        metriques=[],
        regles=SANS_MASQUE,
        marque=None,
    )


def graphique_de(support: dict[str, Any]) -> dict[str, Any]:
    (g,) = [g for d in support["diapositives"] for g in d.get("graphiques") or []]
    return g


def mesures_omises(resolu: dict[str, Any]) -> list[str]:
    avertissements = resolu.get("avertissements") or []
    return [c for a in avertissements if a["code"] == "MESURE_OMISE" for c in a["colonnes"]]


# --- Analyses types ------------------------------------------------------------------------------

MOIS = [0, 3, 12, 24, 36]
SURVIE_A = [1, 0.92, 0.74, 0.61, 0.5]
SURVIE_B = [1, 0.81, 0.55, 0.38, 0.29]
SURVIE = table(["mois", "survie_a", "survie_b"], *zip(MOIS, SURVIE_A, SURVIE_B, strict=True))

# Format long, dans le désordre ; chaque groupe a un mois que l'autre n'a pas.
SURVIE_LONGUE = table(
    ["groupe", "mois", "survie"],
    ["Traitement", 12, 0.74],
    ["Placebo", 0, 1],
    ["Traitement", 0, 0.99],
    ["Placebo", 12, 0.55],
    ["Placebo", 6, 0.7],
    ["Traitement", 3, 0.92],
)

VARIABLES = ["Stade avancé", "Âge", "Traitement", "Sexe"]
RISQUES = [(2.41, 1.62, 3.58), (1.18, 1.02, 1.37), (0.64, 0.47, 0.88), (0.97, 0.71, 1.31)]


def cox(
    estimation: str = "rapport_de_risque", basse: str = "ic95_bas", haute: str = "ic95_haut"
) -> Table:
    """Un modèle de Cox : une variable par ligne, son estimation et son intervalle."""
    return table(
        ["variable", estimation, basse, haute],
        *([v, *r] for v, r in zip(VARIABLES, RISQUES, strict=True)),
    )


def nombreuses(n: int) -> Table:
    return table(
        ["variable", "rapport_de_risque", "ic95_bas", "ic95_haut"],
        *([f"V{k:02d}", 1 + k / 10, 0.5 + k / 10, 2 + k / 10] for k in range(n)),
    )


PERIODES = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05"]
PREVISION = table(
    ["mois", "prevision", "prevision_bas", "prevision_haut"],
    ["2026-01", 120, 112, 129],
    ["2026-02", 126, 115, 138],
    ["2026-03", 131, 117, 146],
)


def suivi(seuils: Sequence[Any], nom: str = "seuil_alerte") -> Table:
    """Un taux par mois et une seconde colonne, constante ou non."""
    return table(
        ["mois", "taux_panne", nom], *zip(PERIODES[:4], [3.1, 4.2, 5.6, 4.9], seuils, strict=True)
    )


def paire(x: str, y: str, *, libelles: bool = False) -> Table:
    """Deux mesures ; `x` est strictement croissante. `libelles` : une catégorie unique en tête, ce
    qui en fait un nuage au lieu d'une courbe."""
    points = [(0.02, 0.11), (0.08, 0.35), (0.21, 0.3), (0.44, 0.52), (0.71, 0.66), (0.95, 0.97)]
    if not libelles:
        return table([x, y], *points)
    return table(["moteur", x, y], *([f"M{k}", *p] for k, p in enumerate(points)))


# --- Axe numérique -------------------------------------------------------------------------------


def test_une_survie_par_mois_de_suivi_s_ouvre_en_courbe_puis_en_escalier() -> None:
    # Bug attrapé : trois nombres ne donnent qu'un tableau (constat du 2026-12-26), l'axe dessiné
    # comme une mesure, ou l'escalier proposé avant la courbe.
    g = dessin(SURVIE)

    assert g["composition"] == "courbe"
    assert g["candidates"][:2] == ["courbe", "escalier"]
    assert g["candidates"][-1] == "tableau"
    assert g["encodage"]["valeurs"] == ["survie_a", "survie_b"]
    a = rendu.analyse("a", SURVIE, {}, [], SANS_MASQUE)
    assert rendu.formes_possibles(a)[:2] == ["courbe", "escalier"]


@pytest.mark.parametrize("forme", ["courbe", "escalier"])
def test_les_points_sont_a_leur_valeur_sur_un_axe_qui_porte_son_libelle_et_son_unite(
    forme: str,
) -> None:
    # Bug attrapé : les mois 0, 3 et 12 à égale distance (l'axe rendu en rangs), un axe sans nom, ou
    # un escalier dont les données ne sont pas celles de la courbe.
    g = dessin(SURVIE, forme=forme, contrats_=contrat(nommee("mois", "Mois de suivi", "mois")))

    assert g["composition"] == forme
    assert g["donnees"]["axe"] == {"valeurs": MOIS, "libelle": "Mois de suivi", "unite": "mois"}
    assert [float(c) for c in g["donnees"]["categories"]] == MOIS
    assert valeurs_des_series(g) == [SURVIE_A, SURVIE_B]


def test_un_axe_decroissant_est_remis_en_ordre_avec_ses_valeurs() -> None:
    # Bug attrapé : l'axe trié sans ses mesures (la survie remonte avec le temps), ou une analyse
    # triée par `ORDER BY mois DESC` refusée.
    renversee = table(SURVIE[0], *reversed(SURVIE[1]))

    g = dessin(renversee)

    assert g["composition"] == "courbe"
    assert g["donnees"]["axe"]["valeurs"] == MOIS
    assert valeurs_des_series(g) == [SURVIE_A, SURVIE_B]


def test_l_axe_n_est_pas_compte_parmi_les_cinq_mesures_d_une_courbe() -> None:
    # Bug attrapé : la limite de cinq mesures appliquée à l'axe compris ; la cinquième courbe
    # disparaît, ou l'analyse redevient un tableau.
    bras = [f"survie_{lettre}" for lettre in "abcde"]
    t = table(["mois", *bras], *([m, *([v] * 5)] for m, v in zip(MOIS, SURVIE_A, strict=True)))

    g = dessin(t)

    assert g["composition"] == "courbe"
    assert g["encodage"]["valeurs"] == bras
    assert len(g["donnees"]["series"]) == 5


@pytest.mark.parametrize(
    "t",
    [
        # La survie reste monotone : une implémentation qui prendrait la colonne suivante échoue.
        pytest.param(table(SURVIE[0], [0, 1, 1], [12, 0.9, 0.8], [3, 0.7, 0.5]), id="non-trie"),
        pytest.param(table(SURVIE[0], [0, 1, 1], [3, 0.9, 0.8], [3, 0.7, 0.5]), id="doublon"),
        pytest.param(table(SURVIE[0], [0, 1, 1], [3, 0.9, 0.8]), id="deux-lignes"),
        pytest.param(
            table(SURVIE[0], [0, 1, 1], [None, 0.9, 0.8], [12, 0.7, 0.5]), id="cellule-vide"
        ),
    ],
)
def test_un_premier_nombre_qui_n_est_pas_un_axe_laisse_un_tableau(t: Table) -> None:
    # Bug attrapé : une courbe qui revient en arrière, deux points au même endroit, un trait entre
    # deux points, ou l'axe cherché dans une autre colonne que la première.
    assert sur_axe_numerique(dessin(SURVIE))

    g = dessin(t)

    assert g["composition"] == "tableau"
    assert not {"courbe", "escalier"} & set(g["candidates"])


def test_une_colonne_de_la_source_declaree_additive_au_depot_reste_un_axe() -> None:
    # Bug attrapé : au dépôt, une règle déclare additive toute colonne de nombres ; un cycle ou un
    # mois de suivi lu dans la source ne pouvait jamais servir d'abscisse.
    t = table(["cycles", "usure"], [100, 12], [140, 15], [210, 19], [260, 31])

    assert sur_axe_numerique(dessin(t, contrats_=contrat(additive("cycles"))))


@pytest.mark.parametrize("numero", ["pli", "num_fold", "rang", "cluster"])
def test_un_numero_d_ordre_n_est_pas_un_axe(numero: str) -> None:
    # Bug attrapé : les plis d'une validation croisée reliés par un trait, comme si l'erreur évoluait
    # de l'un à l'autre ; ou l'axe cherché alors dans la colonne suivante, elle aussi croissante.
    large = [[1, 0.21, 0.33], [2, 0.24, 0.31], [3, 0.27, 0.36], [4, 0.29, 0.34]]
    long = [[k, m, e] for k, a, b in large for m, e in (("Forêt", a), ("Linéaire", b))]
    assert sur_axe_numerique(dessin(table(["profondeur", "rmse", "mae"], *large)))
    assert sur_axe_numerique(dessin(table(["profondeur", "modele", "rmse"], *long)))

    for t in (table([numero, "rmse", "mae"], *large), table([numero, "modele", "rmse"], *long)):
        assert not {"courbe", "escalier"} & set(dessin(t)["candidates"])


def test_un_mot_qui_contient_un_numero_d_ordre_reste_un_axe() -> None:
    # Bug attrapé : « pli » cherché au milieu de « remplissage » : la courbe disparaît.
    assert sur_axe_numerique(dessin(paire("remplissage_pct", "debit")))


def test_une_analyse_datee_garde_ses_periodes_en_abscisse() -> None:
    # Bug attrapé : une ancienneté croissante à côté d'une date prise pour l'axe ; les mois
    # disparaissent, ou l'escalier est proposé sur des périodes.
    t = table(["mois", "age", "ventes"], *zip(PERIODES, range(1, 6), [4, 6, 5, 7, 8], strict=True))
    assert sur_axe_numerique(dessin((t[0][1:], [ligne[1:] for ligne in t[1]])))

    g = dessin(t, forme="courbe")

    assert g["composition"] == "courbe"
    assert g["donnees"]["categories"] == PERIODES
    assert not g["donnees"].get("axe")
    assert not sur_axe_numerique(g)


# --- Axe numérique, une série par modalité -------------------------------------------------------


@pytest.mark.parametrize("forme", ["courbe", "escalier"])
def test_un_format_long_donne_une_serie_par_groupe_triee_par_l_axe(forme: str) -> None:
    # Bug attrapé : points dans l'ordre des lignes, valeurs d'un groupe décalées quand l'autre a un
    # mois de plus, ou point absent dessiné à zéro.
    g = dessin(SURVIE_LONGUE, forme=forme)

    assert g["composition"] == forme
    assert (g["encodage"]["serie"], g["encodage"]["valeurs"]) == ("groupe", ["survie"])
    assert g["donnees"]["axe"]["valeurs"] == [0, 3, 6, 12]
    assert {s["nom"]: s["valeurs"] for s in g["donnees"]["series"]} == {
        "Traitement": [0.99, 0.92, None, 0.74],
        "Placebo": [1, None, 0.7, 0.55],
    }


@pytest.mark.parametrize(
    ("mesures", "dessinee", "valeurs"),
    [
        pytest.param((), "survie", {0: 0.99, 6: 0.8, 12: 0.74}, id="la-premiere"),
        pytest.param(("exposes",), "exposes", {0: 50, 6: 41, 12: 33}, id="celle-nommee"),
    ],
)
def test_un_format_long_a_plusieurs_mesures_n_en_dessine_qu_une(
    mesures: tuple[str, ...], dessinee: str, valeurs: dict[float, float]
) -> None:
    # Bug attrapé : l'effectif à risque, à côté de la survie, fait perdre l'axe ; ou `mesures` ignorée
    # au profit de la première.
    t = table(
        ["mois", "groupe", "survie", "exposes"],
        [0, "Traitement", 0.99, 50],
        [6, "Traitement", 0.8, 41],
        [12, "Traitement", 0.74, 33],
        [0, "Placebo", 1, 48],
        [6, "Placebo", 0.7, 30],
        [12, "Placebo", 0.55, 19],
    )

    g = dessin(t, forme="courbe", mesures=mesures)

    assert g["composition"] == "courbe"
    assert (g["encodage"]["serie"], g["encodage"]["valeurs"]) == ("groupe", [dessinee])
    assert par_modalite(g)["Traitement"] == valeurs


def longue(groupes: int, mois: Sequence[int] = (0, 6, 12)) -> Table:
    return table(
        ["mois", "groupe", "survie"],
        *([m, f"G{k}", 1 - m / 40 - k / 100] for m in mois for k in range(groupes)),
    )


@pytest.mark.parametrize(
    "t",
    [
        pytest.param(table(*longue(2)[:1], *longue(2)[1], [12, "G0", 0.3]), id="couple-en-double"),
        pytest.param(longue(3, mois=(0, 12)), id="deux-valeurs-d-axe"),
        pytest.param(longue(config.MAX_SERIES + 1), id="trop-de-groupes"),
        pytest.param(
            table(["mois", "groupe", "survie"], [0, "A", 1], [6, "B", 0.8], [12, "C", 0.7]),
            id="aucun-groupe-repete",
        ),
    ],
)
def test_un_format_long_qui_ne_fait_pas_des_courbes_n_a_pas_d_axe_numerique(t: Table) -> None:
    # Bug attrapé : un point écrasé par un doublon, des segments entre deux dates de mesure, dix
    # courbes illisibles, ou une liste de patients reliée par un trait.
    assert sur_axe_numerique(dessin(longue(2)))
    assert sur_axe_numerique(dessin(longue(config.MAX_SERIES)))

    assert not {"courbe", "escalier"} & set(dessin(t)["candidates"])


VALEUR = st.integers(min_value=0, max_value=1000).map(lambda k: k / 1000)
ABSCISSES = st.lists(
    st.integers(min_value=0, max_value=4000).map(lambda k: k / 4),
    min_size=3,
    max_size=12,
    unique=True,
)


@given(donnees=st.data())
def test_propriete_l_axe_est_croissant_et_chaque_couple_garde_sa_valeur(donnees: Any) -> None:
    # Bug attrapé : tri de l'axe en texte (« 10.0 » avant « 9.0 »), série triée à part, ou point
    # perdu quand une modalité n'a pas toutes les abscisses.
    axe = donnees.draw(ABSCISSES)
    groupes = [f"G{k}" for k in range(donnees.draw(st.integers(2, config.MAX_SERIES)))]
    couples = {
        (x, g): donnees.draw(VALEUR)
        for i, x in enumerate(axe)
        for j, g in enumerate(groupes)
        # Le premier groupe est complet et le premier point commun : l'axe garde ses conditions.
        if i == 0 or j == 0 or donnees.draw(st.booleans())
    }
    lignes = donnees.draw(st.permutations([[x, g, v] for (x, g), v in couples.items()]))

    g = dessin(table(["mois", "groupe", "survie"], *lignes), forme="courbe")

    valeurs = g["donnees"]["axe"]["valeurs"]
    assert valeurs == sorted(axe)
    assert len(g["donnees"]["categories"]) == len(valeurs)
    lus = {(x, nom): v for nom, points in par_modalite(g).items() for x, v in points.items()}
    assert lus == couples


@given(axe=ABSCISSES, donnees=st.data())
def test_propriete_seul_un_premier_nombre_monotone_fait_une_courbe(axe: Any, donnees: Any) -> None:
    # Bug attrapé : monotonie jugée sur les deux premières lignes ou sur la première et la dernière.
    ordre = donnees.draw(st.permutations(axe))
    assume(ordre not in (sorted(axe), sorted(axe, reverse=True)))
    colonnes = ["mois", "survie"]

    trie = dessin(table(colonnes, *([x, 0.5] for x in sorted(axe))))
    melange = dessin(table(colonnes, *([x, 0.5] for x in ordre)))

    assert trie["composition"] == "courbe"
    assert melange["composition"] == "tableau"


# --- Intervalles ---------------------------------------------------------------------------------


def test_passer_des_intervalles_aux_barres_garde_la_meme_estimation() -> None:
    # Bug attrapé (vu sur une vraie analyse) : une colonne `ordre` en tête, et le menu « Barres »
    # dessinait le numéro de ligne à la place du rapport de risque.
    noms, lignes = cox()
    t = table(["ordre", *noms], *([i + 1, *ligne] for i, ligne in enumerate(lignes)))

    assert dessin(t)["composition"] == "intervalles"
    assert dessin(t, forme="barres")["encodage"]["valeurs"] == ["rapport_de_risque"]


def test_des_rapports_de_risque_s_ouvrent_en_intervalles_avec_le_repere_un() -> None:
    # Bug attrapé : les bornes dessinées comme deux mesures de plus (barres groupées), des lignes
    # triées par valeur, ou l'absence de la ligne « sans effet ».
    g = dessin(cox())

    assert (g["composition"], g["candidates"][0]) == ("intervalles", "intervalles")
    assert g["encodage"]["valeurs"] == ["rapport_de_risque"]
    assert g["encodage"]["bornes"] == {"rapport_de_risque": ["ic95_bas", "ic95_haut"]}
    assert g["donnees"]["lignes"] == [
        {"categorie": "Stade avancé", "valeur": 2.41, "bas": 1.62, "haut": 3.58},
        {"categorie": "Âge", "valeur": 1.18, "bas": 1.02, "haut": 1.37},
        {"categorie": "Traitement", "valeur": 0.64, "bas": 0.47, "haut": 0.88},
        {"categorie": "Sexe", "valeur": 0.97, "bas": 0.71, "haut": 1.31},
    ]
    assert g["donnees"]["repere"]["valeur"] == 1


@pytest.mark.parametrize(
    ("estimation", "repere"),
    [
        ("hr", 1),
        ("odds_ratio", 1),
        ("rr_ajuste", 1),
        ("ecart_moyen", 0),
        ("coef_age", 0),
        ("delta_pct", 0),
        ("pente", None),
        # « hr » et « rr » ne sont là que dans un mot plus long.
        ("duree_chronique", None),
        ("erreur", None),
    ],
)
def test_la_valeur_sans_effet_vient_d_un_mot_du_nom_de_l_estimation(
    estimation: str, repere: int | None
) -> None:
    # Bug attrapé : un écart comparé à 1 (tout paraît significatif), un mot cherché au milieu d'un
    # autre, ou un repère inventé pour une mesure quelconque.
    g = dessin(cox(estimation))

    assert g["composition"] == "intervalles"
    lu = g["donnees"]["repere"]
    assert (lu["valeur"] if lu else None) == repere


def test_la_premiere_colonne_repere_l_emporte_sur_la_valeur_sans_effet() -> None:
    # Bug attrapé : le repère 1 dessiné malgré la référence choisie par l'analyse, ou la dernière
    # colonne de repère retenue.
    base = cox()
    t = table([*base[0], "reference", "seuil_clinique"], *([*ligne, 1.5, 2] for ligne in base[1]))

    g = dessin(t, contrats_=contrat(nommee("reference", "Référence du protocole")))

    assert g["composition"] == "intervalles"
    assert g["donnees"]["repere"] == {"libelle": "Référence du protocole", "valeur": 1.5}


@pytest.mark.parametrize(
    ("estimation", "basse", "haute"),
    [
        pytest.param("pente", "pente_inf", "pente_sup", id="suffixe"),
        pytest.param("temperature", "min_temperature", "max_temperature", id="prefixe"),
        pytest.param("hazard_ratio", "ci_lower", "ci_upper", id="anglais"),
        pytest.param("effet", "borne_inferieure", "borne_superieure", id="feminin"),
    ],
)
def test_une_paire_de_bornes_se_reconnait_a_ses_noms(
    estimation: str, basse: str, haute: str
) -> None:
    # Bug attrapé : seul le couple `_bas`, `_haut` reconnu, ou le mot cherché en fin de nom seulement.
    g = dessin(cox(estimation, basse, haute))

    assert g["composition"] == "intervalles"
    assert g["encodage"]["bornes"] == {estimation: [basse, haute]}


@pytest.mark.parametrize(
    "t",
    [
        pytest.param(
            table(cox()[0], *cox()[1][:3], ["Sexe", 1.97, 0.71, 1.31]), id="estimation-hors-bornes"
        ),
        pytest.param(
            table(cox()[0], *([v, 1.2 + k, 1.2 + k, 1.2 + k] for k, v in enumerate(VARIABLES))),
            id="bornes-confondues",
        ),
        pytest.param(cox(haute="ic90_haut"), id="noms-qui-ne-vont-pas-ensemble"),
        pytest.param(
            table(cox()[0], *cox()[1], ["Sexe", 1.05, 0.8, 1.4]), id="categorie-en-double"
        ),
        pytest.param(table(cox()[0], cox()[1][0]), id="une-seule-ligne"),
        pytest.param(nombreuses(config.MAX_CATEGORIES + 1), id="trop-de-lignes"),
    ],
)
def test_sans_estimation_encadree_ligne_a_ligne_il_n_y_a_pas_d_intervalles(t: Table) -> None:
    # Bug attrapé : les rôles donnés sur le seul nom des colonnes ; un point dessiné hors de sa barre,
    # deux lignes confondues, ou quarante variables sur une diapositive.
    assert "intervalles" in dessin(cox())["candidates"]
    assert "intervalles" in dessin(nombreuses(config.MAX_CATEGORIES))["candidates"]

    assert "intervalles" not in dessin(t)["candidates"]


def test_des_bornes_sans_estimation_restent_des_mesures() -> None:
    # Bug attrapé : les colonnes retirées du graphique alors qu'aucune barre d'erreur ne les montre.
    t = table(
        ["mois", "taux", "taux_bas", "taux_haut"],
        ["2026-01", 9, 4, 6],
        ["2026-02", 5, 4, 7],
        ["2026-03", 6, 5, 8],
    )

    g = dessin(t, forme="courbe")

    assert g["encodage"]["valeurs"] == ["taux", "taux_bas", "taux_haut"]
    assert not g["encodage"].get("bornes")
    assert not g["donnees"].get("bandes")


def test_un_tableau_garde_les_bornes_comme_des_nombres() -> None:
    # Bug attrapé : une colonne qui a un rôle retirée du tableau, donc perdue pour le lecteur.
    g = dessin(cox(), forme="tableau")

    assert g["composition"] == "tableau"
    assert len(g["donnees"]["colonnes"]) == 4
    assert g["donnees"]["lignes"][0] == ["Stade avancé", "2,41", "1,62", "3,58"]


# --- Bande ---------------------------------------------------------------------------------------


def test_une_prevision_et_ses_bornes_font_une_seule_serie_et_sa_bande() -> None:
    # Bug attrapé : trois courbes au lieu d'une (constat du 2026-12-26), ou bas et haut inversés.
    g = dessin(PREVISION)

    assert g["composition"] == "courbe"
    assert g["encodage"]["valeurs"] == ["prevision"]
    assert g["encodage"]["bornes"] == {"prevision": ["prevision_bas", "prevision_haut"]}
    assert valeurs_des_series(g) == [[120, 126, 131]]
    assert g["donnees"]["bandes"] == [{"serie": 0, "bas": [112, 115, 117], "haut": [129, 138, 146]}]


def test_un_historique_sans_bornes_interrompt_la_bande() -> None:
    # Bug attrapé : une borne vide lue 0 (la bande plonge sous l'historique), des bornes tassées au
    # début, ou la bande posée sur la série des ventes.
    t = table(
        ["mois", "ventes", "prevision", "prevision_bas", "prevision_haut"],
        ["2026-01", 120, None, None, None],
        ["2026-02", 126, None, None, None],
        ["2026-03", 131, None, None, None],
        ["2026-04", None, 135, 128, 142],
        ["2026-05", None, 139, 127, 151],
    )

    g = dessin(t)

    assert g["composition"] == "courbe"
    assert g["encodage"]["valeurs"] == ["ventes", "prevision"]
    assert g["donnees"]["bandes"] == [
        {"serie": 1, "bas": [None, None, None, 128, 127], "haut": [None, None, None, 142, 151]}
    ]


@pytest.mark.parametrize("forme", ["courbe", "escalier"])
def test_deux_estimations_ont_chacune_leur_bande_remise_dans_l_ordre_de_l_axe(forme: str) -> None:
    # Bug attrapé : une seule paire de bornes lue, les deux bandes sur la même série, ou les bandes
    # laissées dans l'ordre des lignes quand l'axe est retourné.
    t = table(
        ["mois", "bras_a", "bras_a_bas", "bras_a_haut", "bras_b", "bras_b_bas", "bras_b_haut"],
        [12, 0.74, 0.65, 0.83, 0.55, 0.46, 0.64],
        [3, 0.92, 0.88, 0.96, 0.81, 0.75, 0.87],
        [0, 1, 0.99, 1, 0.98, 0.95, 1],
    )

    g = dessin(t, forme=forme)

    assert g["composition"] == forme
    assert g["encodage"]["valeurs"] == ["bras_a", "bras_b"]
    assert sorted(g["donnees"]["bandes"], key=lambda b: b["serie"]) == [
        {"serie": 0, "bas": [0.99, 0.88, 0.65], "haut": [1, 0.96, 0.83]},
        {"serie": 1, "bas": [0.95, 0.75, 0.46], "haut": [1, 0.87, 0.64]},
    ]


def test_entre_deux_mesures_encadrees_les_bornes_vont_a_celle_qui_partage_leurs_mots() -> None:
    # Bug attrapé : la bande de la prévision posée sur le réel, seulement parce qu'il est à côté des
    # bornes et tombe dedans.
    t = table(
        ["mois", "prevision", "reel", "prevision_bas", "prevision_haut"],
        ["2026-01", 120, 118, 112, 129],
        ["2026-02", 126, 130, 115, 138],
        ["2026-03", 131, 127, 117, 146],
    )

    g = dessin(t)

    assert g["encodage"]["bornes"] == {"prevision": ["prevision_bas", "prevision_haut"]}


def test_a_mots_egaux_les_bornes_vont_a_la_mesure_la_plus_proche_d_elles() -> None:
    # Bug attrapé : sur une courbe de calibration, l'intervalle donné à la probabilité annoncée (la
    # première colonne, ici l'axe) ; la fréquence observée perd sa bande.
    t = table(
        ["annoncee_pct", "observee_pct", "ic_bas", "ic_haut"],
        [10, 14, 8, 19],
        [30, 28, 22, 35],
        [50, 47, 40, 55],
        [70, 66, 58, 73],
        [90, 83, 75, 91],
    )

    g = dessin(t)

    assert g["composition"] == "courbe"
    assert g["encodage"]["valeurs"] == ["observee_pct"]
    assert g["encodage"]["bornes"] == {"observee_pct": ["ic_bas", "ic_haut"]}
    assert g["donnees"]["axe"]["valeurs"] == [10, 30, 50, 70, 90]
    assert g["donnees"]["bandes"] == [
        {"serie": 0, "bas": [8, 22, 40, 58, 75], "haut": [19, 35, 55, 73, 91]}
    ]
    assert g["donnees"]["diagonale"] == PREDIT_OBSERVE


@given(
    points=st.lists(
        st.tuples(st.integers(100, 900), st.integers(1, 50), st.integers(1, 50)),
        min_size=3,
        max_size=8,
    ),
    donnees=st.data(),
)
def test_propriete_une_bande_n_est_dessinee_que_si_l_estimation_tient_dans_ses_bornes(
    points: list[tuple[int, int, int]], donnees: Any
) -> None:
    # Bug attrapé : l'encadrement contrôlé sur la première ligne ou sur les moyennes ; une bande
    # affichée à côté de la courbe qu'elle prétend encadrer.
    lignes = [[k, v, v - bas, v + haut] for k, (v, bas, haut) in enumerate(points)]
    colonnes = ["jours", "mesure", "mesure_bas", "mesure_haut"]
    rang = donnees.draw(st.integers(0, len(points) - 1))
    ecart = donnees.draw(st.sampled_from([-60, 60]))
    fautives = [[k, v + ecart * (k == rang), b, h] for k, v, b, h in lignes]

    tenue = dessin(table(colonnes, *lignes), forme="courbe")
    fautive = dessin(table(colonnes, *fautives), forme="courbe")

    assert tenue["donnees"]["bandes"] == [
        {"serie": 0, "bas": [b for *_, b, _h in lignes], "haut": [h for *_, h in lignes]}
    ]
    assert not fautive["donnees"].get("bandes")


# --- Repères -------------------------------------------------------------------------------------


def test_une_colonne_seuil_constante_devient_un_repere_et_non_une_serie() -> None:
    # Bug attrapé : le seuil dessiné comme une seconde courbe plate, avec sa légende.
    g = dessin(suivi([5, 5, 5, 5]), contrats_=contrat(nommee("seuil_alerte", "Seuil d'alerte")))

    assert g["composition"] == "courbe"
    assert g["encodage"]["valeurs"] == ["taux_panne"]
    assert g["encodage"]["reperes"] == ["seuil_alerte"]
    assert len(g["donnees"]["series"]) == 1
    assert g["donnees"]["reperes"] == [{"libelle": "Seuil d'alerte", "valeur": 5}]


@pytest.mark.parametrize(
    "t",
    [
        pytest.param(suivi([5, 5, 6, 6]), id="seuil-qui-varie"),
        pytest.param(suivi([5, None, 5, 5]), id="cellule-vide"),
        pytest.param(suivi([5, 5, 5, 5], nom="objectif"), id="constante-sans-nom-de-repere"),
    ],
)
def test_une_colonne_qui_n_est_pas_un_repere_reste_une_mesure(t: Table) -> None:
    # Bug attrapé : le premier seuil dessiné pour toute la période alors qu'il change en route, ou
    # toute colonne constante retirée des mesures.
    assert dessin(suivi([5, 5, 5, 5]))["encodage"]["reperes"] == ["seuil_alerte"]

    g = dessin(t, forme="courbe")

    assert g["encodage"]["valeurs"] == ["taux_panne", t[0][2]]
    assert not g["encodage"].get("reperes")
    assert not g["donnees"].get("reperes")


@pytest.mark.parametrize("forme", ["courbe", "escalier"])
def test_chaque_colonne_de_repere_a_sa_ligne_sur_un_axe_numerique(forme: str) -> None:
    # Bug attrapé : un seul repère gardé, comme sur des intervalles, ou l'escalier sans repères.
    t = table(
        ["mois", "survie", "seuil_alerte", "plancher"],
        *([m, v, 0.7, 0.4] for m, v in zip(MOIS, SURVIE_A, strict=True)),
    )

    g = dessin(t, forme=forme)

    assert g["composition"] == forme
    assert g["encodage"]["valeurs"] == ["survie"]
    assert [r["valeur"] for r in g["donnees"]["reperes"]] == [0.7, 0.4]


def test_un_seuil_constant_n_empeche_pas_un_nuage_et_s_y_dessine() -> None:
    # Bug attrapé : le seuil compté comme troisième mesure : le nuage n'est plus proposé.
    base = paire("vibration", "usure", libelles=True)
    t = table([*base[0], "limite_usure"], *([*ligne, 0.6] for ligne in base[1]))

    g = dessin(t, forme="nuage")

    assert g["composition"] == "nuage"
    assert g["donnees"]["points"][0] == {"libelle": "M0", "x": 0.02, "y": 0.11}
    assert [r["valeur"] for r in g["donnees"]["reperes"]] == [0.6]


# --- Diagonale -----------------------------------------------------------------------------------


@pytest.mark.parametrize("forme", ["nuage", "courbe"])
@pytest.mark.parametrize(
    ("x", "y"),
    [
        ("rul_reelle", "rul_predite"),
        ("rul_predite", "rul_reelle"),
        ("ventes_prevues", "ventes_constatees"),
        ("charge_realisee", "charge_estimee"),
        ("vrai", "modele"),
    ],
)
def test_une_prediction_contre_une_observation_a_sa_diagonale(forme: str, x: str, y: str) -> None:
    # Bug attrapé : la diagonale reconnue dans un seul sens, au masculin singulier seulement, ou sur
    # le nuage mais pas sur la courbe.
    g = dessin(paire(x, y, libelles=forme == "nuage"), forme=forme)

    assert g["composition"] == forme
    assert g["donnees"]["diagonale"] == PREDIT_OBSERVE


@pytest.mark.parametrize(
    ("unite_x", "unite_y", "attendue"),
    [
        pytest.param("cycles", "cycles", PREDIT_OBSERVE, id="egales"),
        pytest.param("cycles", "", PREDIT_OBSERVE, id="une-inconnue"),
        pytest.param("cycles", "heures", None, id="differentes"),
    ],
)
def test_la_diagonale_demande_des_unites_qui_se_comparent(
    unite_x: str, unite_y: str, attendue: str | None
) -> None:
    # Bug attrapé : « prédit = observé » tracé entre des cycles et des heures ; ou une unité que le
    # contrat ne connaît pas prise pour une différence.
    contrats_ = contrat(colonne("rul_reelle", unite_x), colonne("rul_predite", unite_y))

    g = dessin(
        paire("rul_reelle", "rul_predite", libelles=True), forme="nuage", contrats_=contrats_
    )

    assert g["composition"] == "nuage"
    assert (g["donnees"].get("diagonale") or None) == attendue


@pytest.mark.parametrize(
    ("x", "y"),
    [
        ("fpr", "tpr"),
        ("taux_faux_positifs", "taux_vrais_positifs"),
        ("fpr", "rappel"),
        ("faux_positifs_pct", "sensibilite"),
    ],
)
def test_une_courbe_roc_a_la_diagonale_du_hasard(x: str, y: str) -> None:
    # Bug attrapé : seuls les sigles reconnus, ou le libellé de la prédiction repris (`vrais` lu comme
    # une observation).
    g = dessin(paire(x, y))

    assert g["composition"] == "courbe"
    assert g["donnees"]["diagonale"] == HASARD


@pytest.mark.parametrize(
    "t",
    [
        pytest.param(paire("charge", "temperature"), id="mesures-quelconques"),
        pytest.param(paire("rul_predite_a", "rul_predite_b"), id="deux-predictions"),
        pytest.param(paire("tpr", "fpr"), id="roc-aux-axes-inverses"),
        pytest.param(
            table(
                ["rul_reelle", "rul_predite_a", "rul_predite_b"],
                *([x, y, y] for x, y in paire("x", "y")[1]),
            ),
            id="deux-mesures-dessinees",
        ),
        pytest.param(
            table(["mois", "ventes_prevues"], *zip(PERIODES, [4, 6, 5, 7, 8], strict=True)),
            id="axe-de-dates",
        ),
    ],
)
def test_une_courbe_sans_couple_a_comparer_n_a_pas_de_diagonale(t: Table) -> None:
    # Bug attrapé : une diagonale posée sur toute paire de colonnes, ou dès qu'un nom évoque une
    # prédiction ; le lecteur cherche un écart qui n'a pas de sens.
    g = dessin(t, forme="courbe")

    assert g["composition"] == "courbe"
    assert not g["donnees"].get("diagonale")


# --- Noms des formes, refus, contexte ------------------------------------------------------------


@pytest.mark.parametrize(
    ("alias", "cible"),
    [
        ("marches", "escalier"),
        ("Kaplan-Meier", "escalier"),
        ("step", "escalier"),
        ("intervalle", "intervalles"),
        ("forest plot", "intervalles"),
        ("forêt", "intervalles"),
        ("barres_d_erreur", "intervalles"),
    ],
)
def test_un_alias_designe_sa_forme(alias: str, cible: str) -> None:
    # Bug attrapé : « forest plot » demandé par l'utilisateur et refusé comme une forme inconnue.
    assert rendu.composition_canonique(alias) == cible


@pytest.mark.parametrize(
    ("composition", "attendu"),
    [
        (
            "courbe",
            "une période, ou un nombre croissant en première colonne, et 1 à 5 mesures de même unité",
        ),
        # La parenthèse est la seule trace de la convention de nom (décision 0038, point 2).
        (
            "intervalles",
            "une catégorie, une estimation et ses deux bornes (x_bas, x_haut)",
        ),
    ],
)
def test_un_refus_dit_a_l_agent_comment_ecrire_sa_requete(composition: str, attendu: str) -> None:
    # Bug attrapé : la phrase d'avant, qui fait inventer des dates à l'agent ; ou la convention de nom
    # retirée avec les autres parenthèses.
    assert attendu in str(supports.forme_attendue(composition))


def test_chaque_composition_a_sa_phrase_de_refus_et_son_critere_pour_jev() -> None:
    # Bug attrapé : une forme ajoutée sans phrase : un refus « None », ou Jev qui se tait pour tout le
    # support ; ou l'escalier décrit comme la courbe.
    dessinables = [c for c in rendu.COMPOSITIONS if c != "tableau"]
    assert {"escalier", "intervalles"} <= set(dessinables)

    for phrases in (
        {c: supports.forme_attendue(c) for c in dessinables},
        {c: decisions.CRITERES_COMPOSITION.get(c) for c in dessinables},
    ):
        assert [c for c, phrase in phrases.items() if not (phrase and phrase.strip())] == []
        assert phrases["escalier"] != phrases["courbe"]
    criteres = [decisions.CRITERES_COMPOSITION[c] for c in dessinables]
    assert len(set(criteres)) == len(criteres)


def test_afficher_nomme_les_formes_statistiques_sans_depasser_le_contexte_fixe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : l'agent n'apprend pas que ces formes existent ; ou une docstring rallongée, payée
    # à chaque appel ; ou un paramètre de rôle ajouté à l'outil (décision 0038).
    monkeypatch.setattr(config, "MESURE_COMPILEE", False)
    schemas = {o.name: convert_to_openai_tool(o) for o in creer_outils(tmp_path)}

    outil = schemas["afficher"]["function"]
    assert {"nuage", "intervalles", "escalier"} <= set(re.findall(r"\w+", outil["description"]))
    assert set(outil["parameters"]["properties"]) == {"analyse", "forme", "mesures"}
    taille = sum(len(json.dumps(s, ensure_ascii=False)) for s in schemas.values())
    assert len(SYSTEM_PROMPT) + taille <= 10_400


# --- Au passage : anneau et libellés -------------------------------------------------------------


def parts(nom: str) -> Table:
    return table(["modele", nom], ["Forêt", 12], ["Linéaire", 19], ["Naïf", 31])


@pytest.mark.parametrize(
    "nom",
    [
        "rmse",
        "mae_test",
        "erreur_prevision",
        "auc",
        "indice_prix",
        "rapport_de_risque",
        "coef_age",
        "pente",
        "probabilite",
        "temperature_max",
    ],
)
def test_l_anneau_n_est_pas_propose_pour_une_erreur_un_rapport_ou_un_indice(nom: str) -> None:
    # Bug attrapé : les parts d'une somme de RMSE, qui ne veut rien dire (constat du 2026-12-26).
    assert "anneau" not in dessin(parts(nom))["candidates"]


@pytest.mark.parametrize("nom", ["montant", "minutes", "auctions"])
def test_l_anneau_reste_propose_pour_une_quantite(nom: str) -> None:
    # Bug attrapé : la liste des mots cherchée au milieu d'un nom (« min » dans « minutes », « auc »
    # dans « auctions ») : l'anneau disparaît pour des quantités.
    assert "anneau" in dessin(parts(nom))["candidates"]


def test_une_mesure_additive_au_contrat_garde_l_anneau_malgre_son_nom() -> None:
    # Bug attrapé : le nom l'emporte sur le contrat que l'utilisateur a corrigé.
    assert "anneau" in dessin(parts("indice"), contrats_=contrat(additive("indice")))["candidates"]


@pytest.mark.parametrize(
    ("nom", "attendu"),
    [
        ("rul_predite", "RUL prédite"),
        ("charge_prevue", "Charge prévue"),
        ("cout_apres", "Coût après"),
        ("observe_mw", "Observé MW"),
        ("rmse_modele", "RMSE modèle"),
        ("mape_pct", "MAPE (%)"),
        ("ic95_bas", "IC95 bas"),
        ("risque_eleve", "Risque élevé"),
        ("reel", "Réel"),
        ("puissance_rte", "Puissance RTE"),
    ],
)
def test_un_libelle_tire_du_nom_garde_ses_sigles_et_ses_accents(nom: str, attendu: str) -> None:
    # Bug attrapé : « Rul predite » sur un axe et dans une légende (constat du 2026-12-26).
    assert rendu.libelle_tire_du_nom(nom) == attendu


# --- Règles communes : supports, verrou, versions déjà publiées ----------------------------------


def test_un_role_n_est_jamais_une_mesure_omise_dans_un_support() -> None:
    # Bug attrapé : « mesures omises : prevision_bas, prevision_haut, seuil » alors que le graphique
    # les montre ; l'agent refait son support. Deux vraies mesures omises, elles, restent signalées
    # (trois échelles : ni une courbe commune, ni des barres et une courbe).
    t = table(
        [*PREVISION[0], "seuil", "temperature", "clients"],
        *([*ligne, 125, 0.07 + k / 100, 910000 + k] for k, ligne in enumerate(PREVISION[1])),
    )

    resolu = resolu_de(t, "La demande monte", mesure="prevision")

    g = graphique_de(resolu)
    assert (g["composition"], g["encodage"]["valeurs"]) == ("courbe", ["prevision"])
    assert g["encodage"]["bornes"] == {"prevision": ["prevision_bas", "prevision_haut"]}
    assert g["encodage"]["reperes"] == ["seuil"]
    assert mesures_omises(resolu) == ["temperature", "clients"]


@pytest.mark.parametrize(
    ("t", "mesure", "composition"),
    [
        pytest.param(cox(), "rapport_de_risque", "intervalles", id="intervalles"),
        pytest.param(paire("mois", "survie"), "survie", "courbe", id="axe"),
    ],
)
def test_un_support_dessine_les_roles_sans_mesure_omise(
    t: Table, mesure: str, composition: str
) -> None:
    # Bug attrapé : réduire l'analyse à la mesure demandée retire l'axe ou les bornes : la diapositive
    # retombe sur un tableau ou des barres, et avertit.
    resolu = resolu_de(t, "Le traitement protège", mesure=mesure)

    g = graphique_de(resolu)
    assert (g["composition"], g["encodage"]["valeurs"]) == (composition, [mesure])
    assert mesures_omises(resolu) == []


def test_un_nombre_du_titre_ne_met_pas_en_avant_un_point_de_l_axe() -> None:
    # Bug attrapé : « 12 » du titre pris pour une catégorie ; le point du mois 12 mis en couleur, comme
    # l'est une période citée.
    datee = graphique_de(resolu_de(PREVISION, "La prévision monte en 2026-02"))
    assert (datee["composition"], datee["mise_en_avant"]) == ("courbe", "2026-02")

    g = graphique_de(resolu_de(SURVIE, "La survie chute après 12 cycles"))

    assert g["composition"] == "courbe"
    assert g.get("mise_en_avant") is None


@pytest.mark.parametrize("t", [SURVIE, cox()], ids=["axe", "bornes"])
def test_une_analyse_verrouillee_ne_propose_que_le_tableau(t: Table) -> None:
    # Bug attrapé : les formes nouvelles ajoutées sans regarder le verrou de la spec 55.
    assert len(dessin(t)["candidates"]) > 1

    assert dessin(t, regles=VERROUILLEE)["candidates"] == ["tableau"]


SECRETS = ["0.6137", "0.5821", "0.5419"]


@pytest.mark.parametrize(
    ("colonnes", "sensible"),
    [
        pytest.param(["mois", "taux", "taux_bas", "taux_haut"], "taux_bas", id="borne"),
        pytest.param(["jours", "charge"], "jours", id="axe"),
        pytest.param(["mois", "taux", "seuil"], "seuil", id="repere"),
    ],
)
def test_dans_un_support_publie_un_role_devenu_sensible_passe_en_tableau(
    colonnes: list[str], sensible: str
) -> None:
    # Bug attrapé : seules les colonnes de `encodage.valeurs` contrôlées à la lecture ; la borne,
    # l'abscisse ou le seuil d'une colonne sensible restent dans les données du graphique.
    secrets = SECRETS if sensible != "seuil" else [SECRETS[0]] * 3
    valeurs: dict[str, Sequence[Any]] = {
        "mois": PERIODES[:3],
        "taux": [0.71, 0.74, 0.78],
        "charge": [31, 38, 44],
        "taux_haut": [0.81, 0.85, 0.89],
        sensible: secrets,
    }
    t = table(colonnes, *zip(*(valeurs[c] for c in colonnes), strict=True))
    resolu = resolu_de(t, "La situation évolue")
    assert graphique_de(resolu)["composition"] == "courbe"
    lecture = requetes.Masquage(valeurs=frozenset(secrets), verrouillees=frozenset(), choix={})

    lu = rendu.lisible(resolu, {"a": t}, contrat(colonne(sensible, sensible=True)), [], lecture)

    g = graphique_de(lu)
    assert g["composition"] == "tableau"
    assert cellules(g, colonnes.index(sensible)) == [requetes.MASQUE] * 3
    assert fuites(lu, secrets) == []


def test_un_graphique_publie_avant_la_spec_garde_ses_trois_series() -> None:
    # Bug attrapé : les rôles relus à la lecture d'une version déjà publiée : deux de ses séries
    # disparaissent, ou la lecture échoue faute de `bornes` et de `reperes`.
    neutre = table(["mois", "prevision", "repli_un", "repli_deux"], *PREVISION[1])
    a = rendu.analyse("a", neutre, {}, [], SANS_MASQUE)
    graphique, _ = rendu.dessiner(a, neutre, {}, [], SANS_MASQUE, "courbe")
    texte = json.dumps(graphique).replace("repli_un", "prevision_bas")
    ancien = json.loads(texte.replace("repli_deux", "prevision_haut"))
    for champ in ("bornes", "reperes"):
        ancien["encodage"].pop(champ, None)

    lu = rendu.dessin_lisible(ancien, PREVISION, {}, [], SANS_MASQUE)

    assert lu["composition"] == "courbe"
    assert valeurs_des_series(lu) == [[120, 126, 131], [112, 115, 117], [129, 138, 146]]
    assert not lu["donnees"].get("bandes")


# --- Un rôle n'est qu'un défaut (relecture du 2026-12-26) -----------------------------------------
#
# Chaque test ci-dessous vient d'un défaut trouvé par une relecture : une analyse métier ordinaire
# (prix, seuil, température) que les rôles dessinaient de travers.

TEMPERATURES = table(
    ["mois", "temp_moyenne", "temp_min", "temp_max"],
    *(["2026-01", 5, -3, 12], ["2026-02", 7, -1, 15], ["2026-03", 11, 2, 21]),
)
PRIX = table(
    ["region", "prix_moyen", "prix_min", "prix_max"],
    *(["Nord", 20, 12, 40], ["Sud", 22, 14, 50], ["Est", 18, 11, 33]),
)
RUPTURES = table(
    ["magasin", "taux_rupture_pct", "seuil_pct"],
    *(["Lille", 6.1, 5], ["Lyon", 4.2, 5], ["Nice", 7.3, 5]),
)


def lue(t: Table) -> rendu.Analyse:
    return rendu.analyse("a", t, {}, [], SANS_MASQUE)


def edite(t: Table, valeurs: Sequence[str], composition: str | None = None) -> dict[str, Any]:
    """Le graphique d'un support dont la version précédente dessinait `valeurs`."""
    demande = DemandeSupport.model_validate(
        {
            "titre": "Bilan",
            "sections": [
                {"titre": "Essais", "diapositives": [{"analyse": "a", "titre": "Un nouveau titre"}]}
            ],
            "conclusion": ["Poursuivre."],
        }
    ).model_dump(mode="json")
    imposee = {CHEMIN: composition} if composition else {}
    support = rendu.resoudre(
        demande=demande,
        tables={"a": t},
        contrats={},
        metriques=[],
        regles=SANS_MASQUE,
        marque=None,
        mesures={CHEMIN: list(valeurs)},
        compositions=imposee,
        origines=dict.fromkeys(imposee, "modele"),
    )
    return graphique_de(support)


@pytest.mark.parametrize("demandee", ["temp_max", "température max", "temp_min"])
def test_une_borne_nommee_pour_un_chiffre_n_est_pas_remplacee_par_la_moyenne(demandee: str) -> None:
    # Bug attrapé : « La température maximale atteint 21 » publiait 11, la moyenne, sans un mot.
    attendue = "temp_min" if "min" in demandee else "temp_max"

    trouvee = rendu.mesure_colonne(lue(TEMPERATURES), demandee)

    assert trouvee is not None
    assert trouvee.nom == attendue
    cellule = rendu.cellule_de_synthese(lue(TEMPERATURES), "Un titre", demandee)
    assert cellule is not None
    assert cellule[0] == attendue


def test_le_mot_commun_a_l_estimation_et_a_ses_bornes_designe_l_estimation() -> None:
    # Bug attrapé : « température » prise pour le minimum, première colonne à porter le mot.
    t = table(
        ["mois", "temp_min", "temp_moyenne", "temp_max"],
        ["2026-01", -3, 5, 12],
        ["2026-02", -1, 7, 15],
    )

    trouvee = rendu.mesure_colonne(lue(t), "temp")

    assert trouvee is not None
    assert trouvee.nom == "temp_moyenne"


def test_une_diapositive_sur_le_prix_max_dessine_le_prix_max() -> None:
    # Bug attrapé : la mesure de la diapositive ignorée, des barres du prix moyen sous « Prix max ».
    g = graphique_de(resolu_de(PRIX, "Le Sud est le plus cher", "prix max"))

    assert g["composition"] == "barres_groupees"
    assert "prix_max" in g["encodage"]["valeurs"]


@pytest.mark.parametrize(
    ("t", "valeurs"),
    [
        pytest.param(RUPTURES, ["taux_rupture_pct", "seuil_pct"], id="seuil"),
        pytest.param(PRIX, ["prix_moyen", "prix_min", "prix_max"], id="bornes"),
    ],
)
@pytest.mark.parametrize("composition", [None, "barres_groupees"])
def test_modifier_un_titre_garde_le_graphique_publie_avant_la_spec(
    t: Table, valeurs: list[str], composition: str | None
) -> None:
    # Bug attrapé : une édition du texte change le graphique d'un support déjà publié.
    g = edite(t, valeurs, composition)

    assert g["composition"] == "barres_groupees"
    assert g["encodage"]["valeurs"] == valeurs


def test_un_seuil_par_magasin_garde_sa_barre() -> None:
    # Bug attrapé : le seuil retiré des barres (aucune ligne ne le montre) sans avertissement.
    g = dessin(RUPTURES)

    assert g["composition"] == "barres_groupees"
    assert g["encodage"]["valeurs"] == ["taux_rupture_pct", "seuil_pct"]


def test_des_barres_groupees_demandees_gardent_les_trois_prix() -> None:
    # Bug attrapé : une vignette enregistrée en barres groupées, redessinée en barres du prix moyen
    # seul parce que le minimum et le maximum sont devenus des bornes.
    assert dessin(PRIX)["composition"] == "intervalles"

    g = dessin(PRIX, forme="barres_groupees")

    assert g["composition"] == "barres_groupees"
    assert g["encodage"]["valeurs"] == ["prix_moyen", "prix_min", "prix_max"]


@pytest.mark.parametrize(
    ("t", "estimation"),
    [
        pytest.param(
            table(
                ["categorie", "nb_ventes", "prix_min", "prix_max"],
                ["A", 120, 10, 500],
                ["B", 80, 15, 300],
            ),
            None,
            id="un-effectif-entre-deux-prix",
        ),
        pytest.param(
            table(
                ["segment", "age_min", "age_max", "nb_clients"],
                ["A", 18, 90, 45],
                ["B", 20, 75, 31],
            ),
            None,
            id="un-effectif-entre-deux-ages",
        ),
        pytest.param(
            table(
                ["region", "nb", "min", "moyenne", "max"],
                ["N", 12, 3, 20, 40],
                ["S", 15, 2, 22, 50],
            ),
            "moyenne",
            id="la-moyenne-avant-l-effectif",
        ),
    ],
)
def test_des_bornes_vont_a_la_mesure_qu_elles_nomment(t: Table, estimation: str | None) -> None:
    # Bug attrapé : « nombre de ventes 120 [10 ; 500] », ouvert par défaut.
    g = dessin(t)

    assert g["encodage"].get("bornes", {}).keys() == ({estimation} if estimation else set())


@pytest.mark.parametrize(
    ("colonnes", "bornes"),
    [
        (["ps30_moyen", "ps30_p10", "ps30_p90"], ["ps30_p10", "ps30_p90"]),
        (["prix_median", "prix_q1", "prix_q3"], ["prix_q1", "prix_q3"]),
        (["prevision", "ic95_bas_mw", "ic95_haut_mw"], ["ic95_bas_mw", "ic95_haut_mw"]),
    ],
)
def test_des_centiles_et_un_intervalle_avec_unite_sont_des_bornes(
    colonnes: list[str], bornes: list[str]
) -> None:
    # Bug attrapé (vrai modèle, 2026-12-26) : trois courbes au lieu d'une bande : `p10` et `p90`
    # inconnus, ou une paire refusée parce que l'estimation ne porte pas l'unité.
    t = table(
        ["cycles", *colonnes],
        [0, 48.2, 47.8, 48.6],
        [50, 47.6, 47.3, 47.9],
        [125, 47.4, 47.2, 47.6],
    )

    g = dessin(t)

    assert g["composition"] == "courbe"
    assert g["encodage"]["valeurs"] == colonnes[:1]
    assert g["encodage"]["bornes"] == {colonnes[0]: bornes}


@pytest.mark.parametrize("premiere", ["periode", "axe"])
def test_un_drapeau_ne_coupe_pas_la_courbe_en_deux(premiere: str) -> None:
    # Bug attrapé (vrai modèle, 2026-12-26) : une colonne `dans_intervalle` (vrai, faux) lue comme
    # deux séries : la prévision hebdomadaire en morceaux, ou une calibration refusée.
    cles = ["2026-01", "2026-02", "2026-03", "2026-04"] if premiere == "periode" else [1, 2, 3, 4]
    t = table(
        ["mois", "prevision", "ic95_bas", "ic95_haut", "observe", "dans_intervalle"],
        *(
            [
                cle,
                100 + 5 * k,
                95 + 5 * k,
                105 + 5 * k,
                observe,
                95 + 5 * k <= observe <= 105 + 5 * k,
            ]
            for k, (cle, observe) in enumerate(zip(cles, [101, 104, 118, 116], strict=True))
        ),
    )

    g = dessin(t, forme="intervalles", mesures=["prevision", "ic95_bas", "ic95_haut", "observe"])

    assert g["composition"] == "courbe"
    assert g["encodage"]["serie"] is None
    assert g["encodage"]["valeurs"] == ["prevision", "observe"]
    assert [b["serie"] for b in g["donnees"]["bandes"]] == [0]


def test_oui_et_non_restent_des_categories_quand_ils_designent_les_lignes() -> None:
    # Bug attrapé : la comparaison de deux groupes (traité : oui, non) sans sa catégorie : un tableau.
    t = table(["traite", "mediane_mois"], ["oui", 66.3], ["non", 50.2])

    assert dessin(t)["encodage"]["categorie"] == "traite"


def test_chaque_groupe_d_une_survie_porte_sa_bande() -> None:
    # Bug attrapé (vrai modèle, 2026-12-26) : deux courbes de survie demandées avec leur intervalle, au
    # format long : les bornes ignorées sans un mot, ou la bande d'un groupe posée sur l'autre.
    t = table(
        ["groupe", "mois", "survie", "ic_bas", "ic_haut"],
        *(["Avec", 0, 100, 100, 100], ["Avec", 12, 95, 91, 97], ["Avec", 24, 78, 72, 83]),
        *(["Sans", 0, 100, 100, 100], ["Sans", 12, 89, 86, 92], ["Sans", 36, 60, 55, 65]),
    )

    g = dessin(t, forme="escalier")

    assert [s["nom"] for s in g["donnees"]["series"]] == ["Avec", "Sans"]
    assert g["donnees"]["axe"]["valeurs"] == [0, 12, 24, 36]
    assert g["donnees"]["bandes"] == [
        {"serie": 0, "bas": [100, 91, 72, None], "haut": [100, 97, 83, None]},
        {"serie": 1, "bas": [100, 86, None, 55], "haut": [100, 92, None, 65]},
    ]


def test_une_valeur_theorique_est_un_repere() -> None:
    # Bug attrapé (vrai modèle, 2026-12-26) : l'exposant de Kepler face à 2/3 : des barres groupées sans
    # intervalle, parce que `exposant_theorique` passait pour une mesure de plus.
    t = table(
        ["methode", "exposant", "ic_bas", "ic_haut", "exposant_theorique"],
        *(["Transit", 0.667, 0.666, 0.668, 0.667], ["Vitesse radiale", 0.668, 0.666, 0.669, 0.667]),
    )

    g = dessin(t, forme="intervalles", mesures=t[0][1:])

    assert g["composition"] == "intervalles"
    assert g["donnees"]["repere"]["valeur"] == 0.667


def test_deux_centiles_qui_ne_sont_pas_symetriques_restent_des_mesures() -> None:
    # Bug attrapé : une bande du 10e au 75e centile, lue comme un intervalle à 80 %.
    t = table(
        ["cycles", "ps30_moyen", "ps30_p10", "ps30_p75"],
        [0, 48.2, 47.8, 48.6],
        [50, 47.6, 47.3, 47.9],
        [125, 47.4, 47.2, 47.6],
    )

    assert "bornes" not in dessin(t)["encodage"]


def test_une_fourchette_de_prix_ne_prend_pas_la_place_du_chiffre_d_affaires() -> None:
    # Bug attrapé : `intervalles` en tête pour tout minimum et maximum : le CA disparaît.
    t = table(
        ["region", "ca", "prix_moyen", "prix_min", "prix_max"],
        *(["Nord", 100, 20, 12, 40], ["Sud", 90, 22, 14, 50], ["Est", 70, 18, 11, 33]),
    )

    g = dessin(t)

    assert g["composition"] != "intervalles"
    assert "ca" in g["encodage"]["valeurs"]
    assert "intervalles" in g["candidates"]
    assert dessin(PRIX)["composition"] == "intervalles"


@pytest.mark.parametrize(
    ("autre", "valeur"),
    [
        pytest.param("seuil_marge_pct", 20, id="un-pourcentage-sur-un-montant"),
        pytest.param("reference", 9_876_543, id="un-numero-de-reference"),
    ],
)
def test_un_nombre_sans_rapport_avec_l_axe_n_est_pas_un_repere(autre: str, valeur: float) -> None:
    # Bug attrapé : une ligne à y = 20 sur un axe de 120 000 €, ou une courbe écrasée par 9 876 543.
    t = table(
        ["mois", "ca", autre], *([f"2026-0{k}", 110_000 + 10_000 * k, valeur] for k in (1, 2, 3))
    )

    g = dessin(t, contrats_=contrat(additive("ca")), forme="courbe")

    assert "reperes" not in g["encodage"]


def test_une_serie_transformee_perd_ses_reperes_et_ses_bornes() -> None:
    # Bug attrapé : un plafond de 500 000 € tracé sur une série en base 100.
    demande = DemandeSupport.model_validate(
        {
            "titre": "Bilan",
            "sections": [
                {
                    "titre": "Ventes",
                    "diapositives": [
                        {"analyse": "a", "titre": "Le CA", "transformation": "base_100"}
                    ],
                }
            ],
            "conclusion": ["Poursuivre."],
        }
    ).model_dump(mode="json")
    t = table(["mois", "ca", "plafond"], *([f"2026-0{k}", 90 + 10 * k, 130] for k in (1, 2, 3)))
    resolu = rendu.resoudre(
        demande=demande, tables={"a": t}, contrats={}, metriques=[], regles=SANS_MASQUE, marque=None
    )

    assert "reperes" not in graphique_de(resolu)["encodage"]


def test_la_limite_d_une_abscisse_ne_se_trace_pas_sur_l_ordonnee() -> None:
    # Bug attrapé : `limite_vibration` dessinée comme une limite d'usure.
    noms, lignes = paire("vibration", "usure", libelles=True)
    t = table([*noms, "limite_vibration"], *([*ligne, 0.6] for ligne in lignes))

    g = dessin(t, forme="nuage")

    assert g["encodage"]["valeurs"] == ["vibration", "usure"]
    assert "reperes" not in g["donnees"]


def test_un_repere_qui_varie_a_la_lecture_n_est_pas_trace() -> None:
    # Bug attrapé : la seconde région d'une répétition affiche le seuil de sa première ligne.
    noms = ["mois", "taux", "seuil"]
    constante = table(noms, ["2026-01", 3, 5], ["2026-02", 4, 5], ["2026-03", 6, 5])
    variable = table(noms, ["2026-01", 3, 5], ["2026-02", 4, 8], ["2026-03", 6, 9])
    graphique, _ = rendu.dessiner(lue(constante), constante, {}, [], SANS_MASQUE)
    assert graphique["encodage"]["reperes"] == ["seuil"]

    lu = rendu.dessin_lisible(graphique, variable, {}, [], SANS_MASQUE)

    assert "reperes" not in lu["donnees"]


def test_la_diagonale_se_decide_a_la_resolution() -> None:
    # Bug attrapé : un nuage prévu contre réalisé publié avant la spec gagne une diagonale, et ses
    # deux axes changent de bornes.
    t = paire("ca_prevu", "ca_realise", libelles=True)
    graphique, _ = rendu.dessiner(lue(t), t, {}, [], SANS_MASQUE, "nuage")
    assert rendu.dessin_lisible(graphique, t, {}, [], SANS_MASQUE)["donnees"]["diagonale"]
    ancien = json.loads(json.dumps(graphique))
    ancien["encodage"].pop("diagonale")

    assert "diagonale" not in rendu.dessin_lisible(ancien, t, {}, [], SANS_MASQUE)["donnees"]


def test_une_base_100_publiee_sur_un_maximum_reste_une_courbe() -> None:
    # Bug attrapé : la colonne source a maintenant un rôle, introuvable : la version devient un tableau.
    t = table(
        ["mois", "stock", "stock_min", "stock_max"],
        ["2026-01", 5, 3, 12],
        ["2026-02", 7, 1, 15],
        ["2026-03", 11, 2, 21],
    )
    ancien = {
        "chemin": CHEMIN,
        "analyse": "a",
        "composition": "courbe",
        "candidates": ["courbe"],
        "choisie_par": "regle",
        "mise_en_avant": None,
        "transformation": "base_100",
        "source": "stock_max",
        "encodage": {
            "categorie": "mois",
            "valeurs": ["stock_max_base_100"],
            "serie": None,
            "unites": {"stock_max_base_100": None},
        },
    }

    lu = rendu.dessin_lisible(ancien, t, {}, [], SANS_MASQUE)

    assert lu["composition"] == "courbe"
    assert valeurs_des_series(lu) == [[100, 125, 175]]


def test_une_decomposition_par_taille_garde_l_ordre_de_ses_contributions() -> None:
    # Bug attrapé : toute catégorie de nombres triée par valeur, l'ordre d'importance perdu.
    t = table(
        ["taille", "contribution"],
        *([42, 60], [38, -40], [36, 20], [40, -5]),
    )
    ancien = {
        "chemin": CHEMIN,
        "analyse": "pourquoi-a",
        "composition": "contributions",
        "candidates": ["contributions"],
        "choisie_par": "regle",
        "mise_en_avant": None,
        "encodage": {
            "categorie": "taille",
            "valeurs": ["contribution"],
            "serie": None,
            "unites": {"contribution": None},
        },
    }

    lu = rendu.dessin_lisible(ancien, t, {}, [], SANS_MASQUE)

    assert lu["donnees"]["categories"] == ["42", "38", "36", "40"]


@pytest.mark.parametrize(
    "t",
    [
        pytest.param(
            table(["magasin", "ca"], [1, 100], [2, 50], [3, 80], [7, 20]), id="un-numero-de-magasin"
        ),
        pytest.param(
            table(
                ["segment", "montant", "quantite"],
                *(
                    ["Pro", 900, 3],
                    ["Part", 850, 12],
                    ["Pro", 700, 1],
                    ["Part", 640, 9],
                    ["Pro", 610, 8],
                ),
            ),
            id="des-lignes-de-commande",
        ),
    ],
)
def test_un_identifiant_ou_des_lignes_de_detail_ne_font_pas_une_courbe(t: Table) -> None:
    # Bug attrapé : les magasins 1, 2, 3 et 7 reliés par une courbe ; la quantité selon le montant.
    assert dessin(t)["composition"] == "tableau"


def test_deux_groupes_suivis_a_des_dates_differentes_font_une_courbe_reliee() -> None:
    # Bug attrapé : aucune abscisse commune (les dates d'événement d'un Kaplan-Meier) : un tableau, ou
    # des points isolés que le web ne sait pas relier.
    t = table(
        ["groupe", "mois", "survie"],
        *(
            ["A", 1, 0.9],
            ["A", 3, 0.8],
            ["A", 5, 0.6],
            ["B", 2, 0.95],
            ["B", 4, 0.7],
            ["B", 6, 0.5],
        ),
    )

    g = dessin(t)

    assert g["composition"] == "courbe"
    assert g["donnees"]["axe"]["relie"] is True
    assert "relie" not in dessin(SURVIE)["donnees"]["axe"]


def test_une_comparaison_garde_dans_son_echelle_les_seuils_et_les_bornes() -> None:
    # Bug attrapé : deux courbes jusqu'à 7 et un seuil de 10 : le seuil sort du cadre, invisible ; deux
    # intervalles côte à côte, chacun sur son axe.
    def comparees(t: Table) -> dict[str, Any]:
        diapositive = {"titre": "Deux essais", "analyses": ["a", "b"], "gabarit": "comparaison"}
        demande = DemandeSupport.model_validate(
            {
                "titre": "Bilan",
                "sections": [{"titre": "Essais", "diapositives": [diapositive]}],
                "conclusion": ["Poursuivre."],
            }
        ).model_dump(mode="json")
        tables = {"a": t, "b": t}
        resolu = rendu.resoudre(
            demande=demande,
            tables=tables,
            contrats={},
            metriques=[],
            regles=SANS_MASQUE,
            marque=None,
        )
        support = rendu.lisible(resolu, tables, {}, [], SANS_MASQUE)
        (d,) = [d for d in support["diapositives"] if len(d.get("graphiques") or []) == 2]
        return d["echelle"]

    courbes = table(
        ["mois", "taux", "seuil"], ["2026-01", 3, 10], ["2026-02", 4, 10], ["2026-03", 7, 10]
    )

    assert comparees(courbes)["max"] == 10
    assert comparees(cox())["max"] == max(haut for _, _, haut in RISQUES)


# --- L'outil `afficher` --------------------------------------------------------------------------

# Cycles à sept chiffres et valeurs à quatre décimales : aucun ne se trouve par hasard ailleurs.
CYCLES = [1511937, 1689252, 1812644, 1961795]
ESSAI = table(
    ["cycles", "survie", "survie_bas", "survie_haut", "seuil_alerte"],
    [CYCLES[0], 0.9731, 0.9517, 0.9893, 0.4519],
    [CYCLES[1], 0.8642, 0.8219, 0.9127, 0.4519],
    [CYCLES[2], 0.7258, 0.6643, 0.7846, 0.4519],
    [CYCLES[3], 0.6174, 0.5386, 0.6962, 0.4519],
)
DEUX_BRAS = table(
    ["cycles", "bras_a", "bras_a_bas", "bras_a_haut", "bras_b", "bras_b_bas", "bras_b_haut"],
    [CYCLES[0], 0.9731, 0.9517, 0.9893, 0.9412, 0.9135, 0.9688],
    [CYCLES[1], 0.8642, 0.8219, 0.9127, 0.7923, 0.7416, 0.8359],
    [CYCLES[2], 0.7258, 0.6643, 0.7846, 0.6184, 0.5571, 0.6733],
)
COX = table(
    ["variable", "rapport_de_risque", "ic95_bas", "ic95_haut"],
    ["Stade", 2.4163, 1.6237, 3.5829],
    ["Dose", 1.1872, 1.0219, 1.3746],
    ["Traitement", 0.6418, 0.4713, 0.8841],
)
SOURCES = {"essai": ESSAI, "bras": DEUX_BRAS, "cox": COX}
OMISE = "ne montre pas toutes les mesures"


def fuites(donnees: Any, valeurs: Sequence[str]) -> list[str]:
    texte = json.dumps(donnees, ensure_ascii=False, default=str)
    return [v for v in valeurs if v in texte]


class Projet113:
    """Un projet construit par l'interface publique ; chaque source y a une analyse à son nom."""

    def __init__(self, racine: Path, id_projet: str | None = None) -> None:
        self.racine = racine
        self.id = id_projet or projets.creer_projet(racine, "Essais")["id"]

    def deposer(self, nom: str, t: Table) -> None:
        f = io.StringIO()
        ecrivain = csv.writer(f)
        ecrivain.writerow(t[0])
        ecrivain.writerows(t[1])
        projets.ajouter_source(self.racine, self.id, f"{nom}.csv", f.getvalue().encode("utf-8"))

    def regler(self, source: str, *colonnes: str, **champs: Any) -> None:
        lu = contrats.lire_contrat(self.racine, self.id, source)
        for c in lu["colonnes"]:
            if c["nom"] in colonnes:
                c.update(champs)
        contrats.definir_contrat(self.racine, self.id, source, lu)

    def interroger(self, id_analyse: str, sql: str) -> None:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, "Essai")
        assert resultat.ok, resultat.texte

    def action(self, nom: str, affichage: str, **arguments: Any) -> dict[str, Any]:
        """Ce que rend le graphe `projet`, tel que l'interface le reçoit (en JSON)."""
        demande: Any = {"action": nom, "projet": self.id, "affichage": affichage, **arguments}
        return json.loads(json.dumps(build_graphe_projet(self.racine).invoke(demande)))

    def lire(self, affichage: str) -> dict[str, Any]:
        sortie = self.action("lire_affichage", affichage)
        assert sortie["ok"] is True, sortie
        return sortie["resultat"]["affichage"]


@pytest.fixture(scope="module")
def base_figee(tmp_path_factory: pytest.TempPathFactory) -> Projet113:
    p = Projet113(tmp_path_factory.mktemp("base113") / "donnees")
    for nom, t in SOURCES.items():
        p.deposer(nom, t)  # contrat du dépôt, tel quel : tout nombre y est dit additif
        p.interroger(nom, f"SELECT * FROM {nom}")
    p.interroger("variables", "SELECT variable FROM cox")
    return p


@pytest.fixture
def p(base_figee: Projet113, tmp_path: Path) -> Projet113:
    racine = tmp_path / "donnees"
    shutil.copytree(base_figee.racine, racine)
    return Projet113(racine, id_projet=base_figee.id)


Afficher = Callable[..., tuple[ToolMessage, dict[str, Any]]]


@pytest.fixture
def afficher(p: Projet113, faux_modele: Any) -> Afficher:
    """`afficher("essai", mesures=[...])` : l'agent appelle l'outil dans une conversation neuve ; rend
    sa réponse et la référence que garde l'état (vide si l'outil a refusé)."""

    def appeler(analyse: str, **options: Any) -> tuple[ToolMessage, dict[str, Any]]:
        appel = {"name": "afficher", "args": {"analyse": analyse, **options}, "id": "v1"}
        modele = faux_modele(
            AIMessage(content="", tool_calls=[{**appel, "type": "tool_call"}]),
            AIMessage(content="Voici."),
        )
        entree: Any = {
            "messages": [HumanMessage(content="Montre-moi l'essai.")],
            "projet": p.id,
            "analyses_du_fil": [*SOURCES, "variables"],
        }
        etat = build_agent(modele, InMemorySaver(), racine=p.racine).invoke(
            entree, {"configurable": {"thread_id": "fil-113"}}
        )
        (reponse,) = [m for m in etat["messages"] if isinstance(m, ToolMessage)]
        return reponse, (etat.get("affichages") or {}).get("v1") or {}

    return appeler


@pytest.mark.parametrize(
    ("analyse", "mesures"),
    [
        pytest.param("essai", ["survie", "survie_bas", "survie_haut"], id="estimation-et-bornes"),
        pytest.param("essai", ["survie"], id="estimation-seule"),
        pytest.param("essai", ["cycles", "survie"], id="mesure-et-axe"),
        pytest.param("essai", ["cycles"], id="axe-seul"),
        pytest.param("essai", ["survie", "seuil_alerte"], id="mesure-et-repere"),
        pytest.param("essai", ["survie_haut"], id="une-borne-vaut-son-estimation"),
        pytest.param("essai", ESSAI[0], id="toutes-les-colonnes"),
        pytest.param("cox", ["rapport_de_risque"], id="intervalles-estimation-seule"),
        pytest.param("cox", COX[0][1:], id="intervalles-et-bornes"),
    ],
)
def test_nommer_un_role_dans_mesures_donne_le_meme_graphique(
    p: Projet113, afficher: Afficher, analyse: str, mesures: list[str]
) -> None:
    # Bug attrapé : nommer l'estimation seule fait perdre sa bande ou son axe ; nommer les bornes les
    # dessine en séries ; ou la réponse dit à l'agent qu'il manque des mesures.
    _, sans_mesures = afficher(analyse)
    attendu = p.lire(sans_mesures["affichage"])["graphique"]
    assert attendu["composition"] == {"essai": "courbe", "cox": "intervalles"}[analyse]
    assert len(attendu["encodage"]["valeurs"]) == len(attendu["encodage"]["bornes"]) == 1

    reponse, reference = afficher(analyse, mesures=mesures)

    assert reponse.status == "success", reponse.content
    assert OMISE not in str(reponse.content)
    lu = p.lire(reference["affichage"])["graphique"]
    for champ in ("composition", "encodage", "donnees"):
        assert lu[champ] == attendu[champ], champ


@pytest.mark.parametrize("nommee_", ["bras_b", "bras_b_haut"], ids=["estimation", "borne"])
def test_reduire_a_une_mesure_garde_l_axe_et_ses_bornes_et_retire_les_autres(
    p: Projet113, afficher: Afficher, nommee_: str
) -> None:
    # Bug attrapé : les bornes du bras écarté rendues au graphique comme deux séries, ou la bande du
    # premier bras posée sur le second.
    _, reference = afficher("bras", mesures=[nommee_])

    g = p.lire(reference["affichage"])["graphique"]
    assert g["composition"] == "courbe"
    assert g["encodage"]["valeurs"] == ["bras_b"]
    assert g["encodage"]["bornes"] == {"bras_b": ["bras_b_bas", "bras_b_haut"]}
    assert g["donnees"]["axe"]["valeurs"] == CYCLES[:3]
    assert valeurs_des_series(g) == [[0.9412, 0.7923, 0.6184]]
    assert g["donnees"]["bandes"] == [
        {"serie": 0, "bas": [0.9135, 0.7416, 0.5571], "haut": [0.9688, 0.8359, 0.6733]}
    ]


@pytest.mark.parametrize(
    ("analyse", "sensible"),
    [
        pytest.param("essai", "survie_bas", id="borne-d-une-bande"),
        pytest.param("essai", "cycles", id="axe"),
        pytest.param("essai", "seuil_alerte", id="repere"),
        pytest.param("cox", "ic95_haut", id="borne-d-intervalles"),
    ],
)
def test_un_role_devenu_sensible_passe_en_tableau_sans_sortir_sa_valeur(
    p: Projet113, afficher: Afficher, analyse: str, sensible: str
) -> None:
    # Bug attrapé : le contrôle ne lit que `encodage.valeurs` : la bande, l'abscisse ou la ligne de
    # seuil d'une colonne sensible restent lisibles ; ou le menu permet de redessiner le graphique.
    t = SOURCES[analyse]
    secrets = [ligne[t[0].index(sensible)] for ligne in t[1]]
    _, reference = afficher(analyse)
    affichage = reference["affichage"]
    avant = p.lire(affichage)
    forme = avant["graphique"]["composition"]
    assert forme != "tableau"
    assert set(fuites(avant["graphique"], secrets)) == set(secrets)

    p.regler(analyse, sensible, sensible=True)

    lu = p.lire(affichage)
    assert lu["graphique"]["composition"] == "tableau"
    assert lu["graphique"]["candidates"] == ["tableau"]
    assert cellules(lu["graphique"], t[0].index(sensible)) == [requetes.MASQUE] * len(t[1])
    assert fuites(lu, secrets) == []
    assert p.action("forme_affichage", affichage, forme=forme)["ok"] is False


def test_l_escalier_se_choisit_dans_le_menu_et_reste_apres_relecture(
    p: Projet113, afficher: Afficher
) -> None:
    # Bug attrapé : la forme proposée par le menu puis refusée, ou perdue au rechargement ; ou la
    # bande perdue en passant à l'escalier.
    _, reference = afficher("essai")
    affichage = reference["affichage"]
    courbe = p.lire(affichage)["graphique"]
    assert "escalier" in courbe["candidates"]

    assert p.action("forme_affichage", affichage, forme="escalier")["ok"] is True

    lu = p.lire(affichage)["graphique"]
    assert lu["composition"] == "escalier"
    assert lu["donnees"] == courbe["donnees"]


def test_des_intervalles_demandes_sur_un_axe_sont_servis_en_bande(afficher: Afficher) -> None:
    # Bug attrapé (vrais modèles, 2026-12-26) : « forme impossible » : Haiku montre des barres sans
    # bornes, Opus écrit que la bande n'est pas disponible alors qu'elle est dessinée.
    reponse, reference = afficher(
        "essai", forme="intervalles", mesures=["survie", "survie_bas", "survie_haut"]
    )

    assert reference["affichage"]
    assert reference["forme"] == "courbe"
    assert "en bande autour de l'estimation" in str(reponse.content)
    assert "n'est pas possible" not in str(reponse.content)


@pytest.mark.parametrize("premiere", ["2026-01", "2016"])
def test_des_intervalles_demandes_sur_une_periode_sont_servis_en_bande(premiere: str) -> None:
    # Bug attrapé (vrai modèle, 2026-12-26) : une pente par année, dessinée en barres sans bornes.
    periodes = ["2026-01", "2026-02", "2026-03"] if "-" in premiere else ["2016", "2017", "2018"]
    lignes = zip(periodes, (1583, 2073, 1768), (1247, 1861, 1544), (1920, 2284, 1991), strict=True)
    t = table(["annee", "pente", "ic95_bas", "ic95_haut"], *lignes)
    contexte = ({}, [], SANS_MASQUE)

    graphique, permise = rendu.dessiner(lue(t), t, *contexte, "intervalles", ["pente", "ic95_bas"])

    assert permise is True
    assert graphique["composition"] == "courbe"
    assert graphique["encodage"]["bornes"] == {"pente": ["ic95_bas", "ic95_haut"]}


def test_des_intervalles_demandes_sans_bornes_restent_refuses() -> None:
    # Bug attrapé : toute demande d'intervalles acceptée en courbe : le modèle annonce une bande absente.
    t = table(["mois", "ca"], ["2026-01", 90], ["2026-02", 120], ["2026-03", 130])

    _, permise = rendu.dessiner(lue(t), t, {}, [], SANS_MASQUE, "intervalles")

    assert permise is False


@pytest.mark.parametrize(
    ("forme", "convention"),
    [("courbe", "un nombre croissant en première colonne"), ("intervalles", "(x_bas, x_haut)")],
)
def test_l_agent_apprend_la_convention_quand_rien_ne_se_dessine(
    afficher: Afficher, forme: str, convention: str
) -> None:
    # Bug attrapé : un refus sans la convention des colonnes, que ni le prompt ni l'outil ne disent
    # (décision 0038) ; l'agent réessaie au hasard.
    reponse, reference = afficher("variables", forme=forme)

    assert reponse.status == "error"
    assert f"{forme} demande" in str(reponse.content)
    assert convention in str(reponse.content)
    assert reference == {}
