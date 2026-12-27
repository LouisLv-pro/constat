"""Trames et grilles d'un tableau de bord (spec 112, décision 0037, point 9).

Une **grille** est la mise en page d'un onglet : des places ordonnées, chacune avec un rôle et une
taille, sur douze colonnes. `placer` y pose des vignettes connues par leur seul rôle : la place ne
dépend jamais des données. Une ligne vaut la hauteur d'un chiffre clé ; un dessin en prend trois.

Une **trame** est un tableau de bord prêt à remplir : ses onglets, ce que montre chaque vignette, ses
filtres conseillés. Elle ne connaît pas les données et ne cite aucune colonne. Chaque onglet remplit
exactement sa grille : sa vignette n° i occupe la place n° i, et l'aperçu du catalogue est juste.
« Segment » y désigne une valeur de la dimension principale (une ville, un produit).

Des données et des fonctions pures, sauf `permises` et `catalogue`, qui lisent les profils et les
contrats du projet. Aucune source n'est ouverte, aucune valeur ne sort.
"""

import contextlib
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path
from typing import Any

from constat import contrats, rendu
from constat.projets import (
    ErreurProjet,
    profils_des_sources,
    projet_existant,
    sources_archivees,
)

COLONNES = 12
CHIFFRE, EVOLUTION, COMPARAISON, DETAIL = "chiffre", "evolution", "comparaison", "detail"
# Vignettes qui dépassent de la grille : autant de front au plus, et leur hauteur.
CHIFFRES_DE_FRONT, DESSINS_DE_FRONT, HAUTEUR_DESSIN = 4, 2, 3

_GUILLEMET = '"'
_RE_GUILLEMETS = re.compile("[«»“”„]")
_RE_MOTS = re.compile(r"[^\W_]+|[\".,;!?]")
_FINS_DE_PHRASE = frozenset(".!?")
# Entre « trame » et son nom : « la trame des ventes », « la trame de l'équipe », « la trame "X" ».
_LIAISONS = frozenset({"de", "du", "des", "d", "la", "le", "les", "l", _GUILLEMET})
_RE_MOIS = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")
_NOMBRES = {1: "une", 2: "deux"}


def _mots(texte: str) -> list[str]:
    """Les mots d'un texte, sans accent ni casse ; un guillemet ou une ponctuation en est un."""
    return _RE_MOTS.findall(_RE_GUILLEMETS.sub(_GUILLEMET, contrats.normaliser(texte)))


def _id(nom: str) -> str:
    """« Cumul de l'année » donne `cumul_de_l_annee`."""
    return "_".join(_mots(nom))


# --- Rôles ----------------------------------------------------------------------------------------

_ROLES = {
    "chiffre_cle": CHIFFRE,
    "rangee_kpi": CHIFFRE,
    "courbe": EVOLUTION,
    "escalier": EVOLUTION,
    "aire": EVOLUTION,
    # Une série de dates : si la forme demandée n'est plus possible, une courbe la remplace.
    "kpi_tendance": EVOLUTION,
    "petits_multiples": EVOLUTION,
    "tableau": DETAIL,
}


def role_de(composition: str) -> str:
    """Le rôle d'une vignette d'après sa composition ; tout autre graphique est une comparaison."""
    return _ROLES.get(composition, COMPARAISON)


# --- Grilles --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    role: str
    largeur: int
    hauteur: int


# Une rangée est faite de piles côte à côte : des places de même largeur, l'une sous l'autre. Les
# piles d'une rangée font douze colonnes et la même hauteur : aucun trou, par construction.
Pile = tuple[Place, ...]


@dataclass(frozen=True)
class Grille:
    nom: str
    rangees: tuple[tuple[Pile, ...], ...]

    @property
    def places(self) -> list[Place]:
        """Dans l'ordre : rangée par rangée, puis pile par pile."""
        return [place for rangee in self.rangees for pile in rangee for place in pile]


def _grille(nom: str, *rangees: Sequence[Place | Sequence[Place]]) -> Grille:
    return Grille(
        nom,
        tuple(
            tuple((pile,) if isinstance(pile, Place) else tuple(pile) for pile in rangee)
            for rangee in rangees
        ),
    )


def _c(largeur: int) -> Place:
    return Place(CHIFFRE, largeur, 1)


def _e(largeur: int, hauteur: int = HAUTEUR_DESSIN) -> Place:
    return Place(EVOLUTION, largeur, hauteur)


def _k(largeur: int, hauteur: int = HAUTEUR_DESSIN) -> Place:
    return Place(COMPARAISON, largeur, hauteur)


def _d(largeur: int, hauteur: int = HAUTEUR_DESSIN) -> Place:
    return Place(DETAIL, largeur, hauteur)


GRILLES: dict[str, Grille] = {
    _id(grille.nom): grille
    for grille in (
        _grille("Équilibrée", [_c(3)] * 4, [_e(6), _k(6)], [_k(6), _d(6)]),
        _grille("Bandeau et évolution", [_c(4)] * 3, [_e(12, 4)], [_k(6), _k(6)]),
        _grille("Évolution et côté", [_e(8, 4), [_c(4), _k(4)]], [_k(6), _d(6)]),
        _grille("Grand graphique", [_e(12, 5)], [_c(3)] * 4),
        _grille("Colonne de chiffres", [[_c(3)] * 4, _e(9, 4)], [_k(6), _k(6)]),
        _grille("Deux colonnes", [_e(6), _e(6)], [_k(6), _k(6)]),
        _grille("Trois colonnes", [_c(4)] * 3, [_e(4)] * 3, [_k(4)] * 3),
        _grille("Mosaïque", [_k(8), [_c(4)] * 3], [_k(4), _k(8)]),
        _grille("Tableau large", [_c(3)] * 4, [_d(12, 5)]),
        _grille("Classement et détail", [_c(4)] * 3, [_k(5, 5), _d(7, 5)]),
        _grille("Comparaison", [_c(3)] * 4, [_k(6, 4), _k(6, 4)], [_d(12)]),
        _grille("Sur une page", [[_c(4)] * 3, _e(8)], [_k(4), _k(4), _d(4)]),
        _grille("Dense", [_c(3)] * 4, [_e(4), _e(4), _k(4)], [_k(4), _k(4), _d(4)]),
        _grille("Croisement", [_k(8, 6), [_k(4), _k(4)]], [_d(12)]),
        _grille("Récit", [_c(12)], [_e(12, 4)], [_k(12)], [_d(12)]),
        _grille("Chiffres seuls", [_c(3)] * 4, [_c(3)] * 4),
    )
}


def grille_conseillee(roles: Sequence[str]) -> str:
    """L'id de la grille d'un onglet qui n'en demande pas. Que des chiffres, un seul dessin ou aucun
    chiffre : la grille faite pour ce cas. Sinon celle dont les places ressemblent le plus aux rôles
    reçus, un dessin comptant double ; à égalité, la première du catalogue."""
    voulus = Counter(roles)
    dessins = len(roles) - voulus[CHIFFRE]
    if dessins == 0:
        return "chiffres_seuls"
    if dessins == 1:
        return "tableau_large" if voulus[DETAIL] else "grand_graphique"
    if not voulus[CHIFFRE]:
        return "deux_colonnes"

    def ecart(grille: str) -> int:
        places = Counter(place.role for place in GRILLES[grille].places)
        return sum(
            abs(places[role] - voulus[role]) * (1 if role == CHIFFRE else 2)
            for role in places.keys() | voulus.keys()
        )

    return min(GRILLES, key=ecart)


# Une place, et le rang de la vignette qui l'occupe.
_Posee = tuple[Place, int]


def _affecter(places: Sequence[Place], roles: Sequence[str]) -> tuple[list[int | None], list[int]]:
    """Le rang de la vignette de chaque place, et les vignettes restées sans place. D'abord la
    première vignette libre du même rôle ; puis une place de dessin restée vide prend le premier
    dessin libre. Un dessin ne va jamais à la place d'un chiffre, ni l'inverse : la rangée changerait
    de hauteur. Les vignettes d'un même rôle gardent leur ordre."""
    libres = list(range(len(roles)))
    prises: dict[int, int] = {}
    for meme_role in (True, False):
        for rang, place in enumerate(places):
            if rang in prises:
                continue
            for i in libres:
                if roles[i] == place.role or (
                    not meme_role and CHIFFRE not in (roles[i], place.role)
                ):
                    prises[rang] = i
                    libres.remove(i)
                    break
    for role in set(roles):
        rangs = sorted(rang for rang, i in prises.items() if roles[i] == role)
        prises |= zip(rangs, sorted(prises[rang] for rang in rangs), strict=True)
    return [prises.get(rang) for rang in range(len(places))], libres


def _a_la_suite(indices: Iterable[int], roles: Sequence[str]) -> list[list[list[_Posee]]]:
    """Des rangées pleines : les chiffres d'abord, puis les dessins."""
    rangees = []
    restants = list(indices)
    for chiffres, de_front, hauteur in (
        (True, CHIFFRES_DE_FRONT, 1),
        (False, DESSINS_DE_FRONT, HAUTEUR_DESSIN),
    ):
        groupe = [i for i in restants if (roles[i] == CHIFFRE) == chiffres]
        while groupe:
            encore = -(-len(groupe) // de_front)  # rangées à faire, la dernière comprise
            nombre = -(-len(groupe) // encore)  # cinq chiffres : trois puis deux
            rangees.append(
                [[(Place(roles[i], COLONNES // nombre, hauteur), i)] for i in groupe[:nombre]]
            )
            groupe = groupe[nombre:]
    return rangees


def _hauteur(pile: Iterable[_Posee]) -> int:
    return sum(place.hauteur for place, _ in pile)


def _garde_sa_forme(piles: Sequence[Sequence[_Posee]]) -> bool:
    """Faux quand une rangée a trop perdu : une seule pile, dont les vignettes tiendraient côte à
    côte, ou un chiffre resté seul, étiré à la hauteur du dessin voisin."""
    if len(piles) < 2:
        return all(len(pile) == 1 for pile in piles)
    seul = any(len(pile) == 1 and pile[0][0].role == CHIFFRE for pile in piles)
    return not seul or max(map(_hauteur, piles)) < HAUTEUR_DESSIN


def placer(grille: str, roles: Sequence[str]) -> list[dict[str, int]]:
    """La place `{colonne, ligne, largeur, hauteur}` de chaque rôle reçu, dans l'ordre reçu.

    Une place vide disparaît et sa rangée se rééquilibre ; les vignettes en trop continuent dessous.
    Une grille inconnue est remplacée par la grille conseillée : une mise en page ne fait jamais
    échouer un tableau."""
    choisie = GRILLES.get(grille) or GRILLES[grille_conseillee(roles)]
    prises, restantes = _affecter(choisie.places, roles)
    suite = iter(prises)
    rangees: list[list[list[_Posee]]] = []
    for rangee in choisie.rangees:
        occupees = [
            [(place, i) for place, i in zip(pile, suite, strict=False) if i is not None]
            for pile in rangee
        ]
        piles = [pile for pile in occupees if pile]
        if piles and _garde_sa_forme(piles):
            rangees.append(piles)
        else:
            rangees.extend(_a_la_suite((i for pile in piles for _, i in pile), roles))
    rangees.extend(_a_la_suite(restantes, roles))
    return _dessiner(rangees, len(roles))


def _dessiner(rangees: Iterable[Sequence[Sequence[_Posee]]], nombre: int) -> list[dict[str, int]]:
    """Les rangées de haut en bas : les largeurs ramenées à douze colonnes, chaque pile étirée à la
    hauteur de la plus haute."""
    places: list[dict[str, int]] = [{} for _ in range(nombre)]
    ligne = 1
    for piles in rangees:
        haut = max(map(_hauteur, piles))
        total = sum(pile[0][0].largeur for pile in piles)
        cumul = gauche = 0
        for pile in piles:
            cumul += pile[0][0].largeur
            droite = round(COLONNES * cumul / total)
            chacune, reste = divmod(haut - _hauteur(pile), len(pile))
            y = ligne
            for rang, (place, i) in enumerate(pile):
                # Ce qui ne se partage pas va aux dernières de la pile.
                hauteur = place.hauteur + chacune + (rang >= len(pile) - reste)
                places[i] = {
                    "colonne": gauche + 1,
                    "ligne": y,
                    "largeur": droite - gauche,
                    "hauteur": hauteur,
                }
                y += hauteur
            gauche = droite
        ligne += haut
    return places


# --- Trames ---------------------------------------------------------------------------------------


def _onglet(
    titre: str,
    grille: str,
    *,
    chiffres: Sequence[str] = (),
    evolutions: Sequence[str] = (),
    comparaisons: Sequence[str] = (),
    details: Sequence[str] = (),
) -> dict[str, Any]:
    """Un onglet dont les vignettes suivent l'ordre des places de sa grille, et la remplissent."""
    montrent = {
        CHIFFRE: chiffres,
        EVOLUTION: evolutions,
        COMPARAISON: comparaisons,
        DETAIL: details,
    }
    roles = [place.role for place in GRILLES[grille].places]
    if Counter(roles) != Counter({role: len(textes) for role, textes in montrent.items()}):
        raise ValueError(f"L'onglet « {titre} » ne remplit pas la grille {grille}.")
    suites = {role: iter(textes) for role, textes in montrent.items()}
    vignettes = [{"role": role, "montre": next(suites[role])} for role in roles]
    return {"titre": titre, "grille": grille, "vignettes": vignettes}


def _trame(
    nom: str,
    pour: str,
    *onglets: dict[str, Any],
    filtres: Sequence[str],
    date: bool = False,
    dimensions: int = 0,
    mesures: int = 1,
    objectif: bool = False,
) -> dict[str, Any]:
    """`date`, `dimensions`, `mesures` et `objectif` : ce que les données doivent avoir."""
    return {
        "nom": nom,
        "pour": pour,
        "exige": {
            "date": date,
            "dimensions": dimensions,
            "mesures": mesures,
            "objectif": objectif,
        },
        "onglets": list(onglets),
        "filtres": list(filtres),
    }


_VUES_D_ENSEMBLE = (
    _trame(
        "Synthèse sur une page",
        "L'essentiel d'une activité en un seul écran, sans onglet à parcourir.",
        _onglet(
            "Synthèse",
            "sur_une_page",
            chiffres=(
                "total de la mesure",
                "total du dernier mois",
                "écart avec le mois précédent, en %, hors filtre Période",
            ),
            evolutions=("la mesure par mois",),
            comparaisons=(
                "la mesure par segment, du plus grand au plus petit",
                "valeur moyenne d'une ligne, par segment",
            ),
            details=("par segment : total, part du total, dernier mois",),
        ),
        filtres=("Période", "Dimension principale"),
        date=True,
        dimensions=1,
    ),
    _trame(
        "Vue d'ensemble et détail",
        "Lire les grandes lignes d'abord, puis descendre jusqu'au détail de chaque segment.",
        _onglet(
            "Vue d'ensemble",
            "equilibree",
            chiffres=(
                "total de la mesure",
                "nombre de lignes",
                "valeur moyenne d'une ligne",
                "écart du dernier mois avec le précédent, en %, hors filtre Période",
            ),
            evolutions=("la mesure par mois",),
            comparaisons=(
                "la mesure par segment, du plus grand au plus petit",
                "la mesure par deuxième dimension",
            ),
            details=("les dix premiers segments : total et part",),
        ),
        _onglet(
            "Évolution",
            "deux_colonnes",
            evolutions=(
                "la mesure par mois, une courbe par segment",
                "nombre de lignes par mois",
            ),
            comparaisons=(
                "la mesure par mois, empilée par deuxième dimension",
                "premier et dernier mois côte à côte, par segment",
            ),
        ),
        _onglet(
            "Détail",
            "tableau_large",
            chiffres=(
                "nombre de segments",
                "total du premier segment",
                "total moyen par segment",
                "nombre de segments sous cette moyenne",
            ),
            details=("par segment et deuxième dimension : total, part, nombre de lignes",),
        ),
        filtres=("Période", "Dimension principale", "Deuxième dimension"),
        date=True,
        dimensions=2,
    ),
    _trame(
        "Chiffres clés",
        "Huit grands nombres et rien d'autre : un écran à lire d'un coup d'œil.",
        _onglet(
            "En bref",
            "chiffres_seuls",
            chiffres=(
                "total de la mesure",
                "nombre de lignes",
                "valeur moyenne d'une ligne",
                "valeur médiane d'une ligne",
                "nombre de segments",
                "total moyen par segment",
                "part du premier segment, en %",
                "part des trois premiers segments, en %",
            ),
        ),
        filtres=("Dimension principale",),
        dimensions=1,
    ),
    _trame(
        "Revue de direction",
        "Préparer une réunion trimestrielle : le résultat, la tendance, ses causes, les risques.",
        _onglet(
            "L'essentiel",
            "bandeau_et_evolution",
            chiffres=(
                "total du dernier trimestre",
                "écart avec le trimestre précédent, en %",
                "total depuis le début de l'année",
            ),
            evolutions=("la mesure par trimestre",),
            comparaisons=(
                "les deux derniers trimestres côte à côte, par segment",
                "part de chaque valeur de la deuxième dimension, dernier trimestre",
            ),
        ),
        _onglet(
            "Tendance",
            "deux_colonnes",
            evolutions=(
                "la mesure par mois",
                "moyenne mobile sur trois mois",
            ),
            comparaisons=(
                "la mesure par trimestre, empilée par segment",
                "écart de chaque trimestre avec le précédent",
            ),
        ),
        _onglet(
            "Causes",
            "mosaique",
            chiffres=(
                "nombre de segments en hausse sur le trimestre",
                "nombre de segments en baisse sur le trimestre",
                "part de l'écart due au premier contributeur, en %",
            ),
            comparaisons=(
                "contribution de chaque segment à l'écart entre les deux derniers trimestres",
                "contribution de la deuxième dimension au même écart",
                "segment et deuxième dimension croisés, dernier trimestre",
            ),
        ),
        _onglet(
            "Risques",
            "classement_et_detail",
            chiffres=(
                "plus forte baisse d'un segment, en %",
                "part du total portée par les segments en baisse, en %",
                "part du premier segment dans le total, en %",
            ),
            comparaisons=("les dix plus fortes baisses du dernier trimestre",),
            details=("segments en baisse : les deux derniers trimestres et l'écart",),
        ),
        filtres=("Dimension principale", "Deuxième dimension"),
        date=True,
        dimensions=2,
    ),
    _trame(
        "Tour de contrôle",
        "Surveiller l'activité au jour le jour : beaucoup d'indicateurs, et les alertes à part.",
        _onglet(
            "Indicateurs",
            "dense",
            chiffres=(
                "total des sept derniers jours",
                "écart avec les sept jours d'avant, en %",
                "nombre de lignes des sept derniers jours",
                "valeur moyenne d'une ligne, sept derniers jours",
            ),
            evolutions=(
                "la mesure par jour, trente derniers jours",
                "nombre de lignes par jour, trente derniers jours",
            ),
            comparaisons=(
                "moyenne par jour de la semaine (lundi, mardi…)",
                "sept derniers jours par segment",
                "sept derniers jours par deuxième dimension",
            ),
            details=("par segment : sept derniers jours, sept jours d'avant, écart",),
        ),
        _onglet(
            "Alertes",
            "tableau_large",
            chiffres=(
                "segments en baisse de plus d'un dixième sur sept jours",
                "segments sans aucune ligne depuis sept jours",
                "jours sous la moyenne, sur les trente derniers",
                "écart du dernier jour avec la moyenne de trente jours, en %",
            ),
            details=("segments à surveiller : dernière semaine, moyenne habituelle, écart",),
        ),
        filtres=("Dimension principale", "Deuxième dimension"),
        date=True,
        dimensions=2,
    ),
)

_SUIVI = (
    _trame(
        "Suivi mensuel",
        "Faire le point chaque mois : le dernier mois, son écart, et qui l'explique.",
        _onglet(
            "Le mois",
            "colonne_de_chiffres",
            chiffres=(
                "total du dernier mois",
                "écart avec le mois précédent, en %",
                "moyenne mensuelle des douze derniers mois",
                "écart du dernier mois avec cette moyenne, en %",
            ),
            evolutions=("la mesure par mois",),
            comparaisons=(
                "écart de chaque mois avec le précédent, douze derniers mois",
                "les trois derniers mois côte à côte, par segment",
            ),
        ),
        _onglet(
            "Par segment",
            "evolution_et_cote",
            chiffres=("nombre de segments en hausse ce mois",),
            evolutions=("la mesure par mois, une courbe par segment",),
            comparaisons=(
                "le dernier mois par segment, du plus grand au plus petit",
                "contribution de chaque segment à l'écart du mois",
            ),
            details=("par segment : dernier mois, mois précédent, écart",),
        ),
        filtres=("Dimension principale",),
        date=True,
        dimensions=1,
    ),
    _trame(
        "Suivi hebdomadaire",
        "Préparer le point du lundi : la semaine écoulée, ses jours, et le rythme récent.",
        _onglet(
            "La semaine",
            "bandeau_et_evolution",
            chiffres=(
                "total de la dernière semaine complète",
                "écart avec la semaine précédente, en %",
                "moyenne des huit dernières semaines",
            ),
            evolutions=("la mesure par semaine, vingt-six dernières semaines",),
            comparaisons=(
                "les deux dernières semaines côte à côte, par segment",
                "écart des huit dernières semaines avec leur moyenne",
            ),
        ),
        _onglet(
            "Jour par jour",
            "deux_colonnes",
            evolutions=(
                "les deux dernières semaines superposées, du lundi au dimanche",
                "moyenne mobile sur sept jours, trois derniers mois",
            ),
            comparaisons=(
                "moyenne par jour de la semaine (lundi, mardi…), huit dernières semaines",
                "la dernière semaine jour par jour, empilée par segment",
            ),
        ),
        filtres=("Dimension principale",),
        date=True,
        dimensions=1,
    ),
    _trame(
        "Cumul de l'année",
        "Savoir où en est l'année à ce jour, et si elle avance plus vite que la précédente.",
        _onglet(
            "Cumul",
            "grand_graphique",
            chiffres=(
                "cumul de l'année à la dernière date",
                "écart avec le cumul de l'an dernier à la même date, en %",
                "moyenne mensuelle depuis janvier",
                "total de l'an dernier, année entière",
            ),
            evolutions=("cumul par mois depuis janvier, cette année et l'an dernier",),
        ),
        _onglet(
            "Qui avance",
            "croisement",
            comparaisons=(
                "cumul par segment, cette année et l'an dernier à la même date",
                "part de chaque segment dans le cumul",
                "contribution de chaque segment à l'écart avec l'an dernier",
            ),
            details=("par segment : cumul, cumul de l'an dernier à la même date, écart",),
        ),
        filtres=("Dimension principale",),
        date=True,
        dimensions=1,
    ),
    _trame(
        "Année contre année",
        "Comparer chaque mois au même mois de l'an dernier, sans l'effet des saisons.",
        _onglet(
            "Mois par mois",
            "bandeau_et_evolution",
            chiffres=(
                "total des douze derniers mois",
                "total des douze mois d'avant",
                "écart entre les deux, en %",
            ),
            evolutions=("la mesure par mois, une courbe par année",),
            comparaisons=(
                "écart de chaque mois avec le même mois un an plus tôt, en %",
                "total par année, à la même date",
            ),
        ),
        _onglet(
            "Par trimestre",
            "deux_colonnes",
            evolutions=(
                "la mesure par trimestre, une courbe par année",
                "cumul par mois, une courbe par année",
            ),
            comparaisons=(
                "les trimestres côte à côte, une couleur par année",
                "part de chaque trimestre dans son année",
            ),
        ),
        _onglet(
            "Par segment",
            "comparaison",
            chiffres=(
                "nombre de segments en hausse sur un an",
                "nombre de segments en baisse sur un an",
                "plus forte hausse sur un an, en %",
                "plus forte baisse sur un an, en %",
            ),
            comparaisons=(
                "douze derniers mois et douze mois d'avant, par segment",
                "contribution de chaque segment à l'écart sur un an",
            ),
            details=("par segment : les deux années, l'écart, l'écart en %",),
        ),
        filtres=("Dimension principale",),
        date=True,
        dimensions=1,
    ),
    _trame(
        "Saisonnalité",
        "Repérer les mois et les jours toujours forts ou toujours creux.",
        _onglet(
            "Profil de l'année",
            "croisement",
            comparaisons=(
                "la mesure par mois et par année, en carte de chaleur",
                "moyenne par mois, de janvier à décembre",
                "moyenne par trimestre",
            ),
            details=("par mois de janvier à décembre : moyenne, minimum, maximum",),
        ),
        _onglet(
            "Mois forts et creux",
            "classement_et_detail",
            chiffres=(
                "indice du mois le plus fort, cent pour un mois moyen",
                "indice du mois le plus creux",
                "écart entre les deux, en points",
            ),
            comparaisons=("indice de chaque mois, du plus fort au plus creux",),
            details=("par mois : indice de chaque année et indice moyen",),
        ),
        _onglet(
            "Semaine",
            "deux_colonnes",
            evolutions=(
                "la mesure par semaine",
                "moyenne mobile sur douze mois, sans l'effet des saisons",
            ),
            comparaisons=(
                "moyenne par jour de la semaine (lundi, mardi…)",
                "jour de la semaine et mois croisés, en carte de chaleur",
            ),
        ),
        filtres=("Période",),
        date=True,
    ),
    _trame(
        "Tendances par segment",
        "Voir quels segments montent et lesquels descendent, chacun avec sa courbe.",
        _onglet(
            "Toutes les courbes",
            "trois_colonnes",
            chiffres=(
                "nombre de segments en hausse sur trois mois",
                "nombre de segments en baisse sur trois mois",
                "plus forte hausse sur trois mois, en %",
            ),
            evolutions=(
                "la mesure par mois, une petite courbe par segment",
                "la mesure par mois en base cent, une courbe par segment",
                "part de chaque segment par mois",
            ),
            comparaisons=(
                "trois derniers mois et trois mois d'avant, par segment",
                "écart entre ces deux périodes, par segment",
                "rang de chaque segment, avant et après",
            ),
        ),
        _onglet(
            "De plus près",
            "evolution_et_cote",
            chiffres=("total des segments choisis",),
            evolutions=("la mesure par mois, segments choisis",),
            comparaisons=(
                "total par segment choisi",
                "écart de chaque mois avec le précédent, segments choisis",
            ),
            details=("par segment et par mois : valeur et écart, douze derniers mois",),
        ),
        filtres=("Dimension principale",),
        date=True,
        dimensions=1,
    ),
)

_OBJECTIFS = (
    _trame(
        "Réalisé et objectif",
        "Savoir si l'objectif est tenu, au total, par segment et mois par mois.",
        _onglet(
            "Où en est-on",
            "equilibree",
            chiffres=(
                "réalisé total",
                "objectif total",
                "taux d'atteinte, en %",
                "reste à faire",
            ),
            evolutions=("réalisé et objectif par mois",),
            comparaisons=(
                "réalisé et objectif par segment",
                "taux d'atteinte par segment, du plus haut au plus bas",
            ),
            details=("par segment : réalisé, objectif, écart, taux d'atteinte",),
        ),
        _onglet(
            "Mois par mois",
            "recit",
            chiffres=("nombre de mois où l'objectif est atteint",),
            evolutions=("cumul du réalisé et cumul de l'objectif, par mois",),
            comparaisons=("taux d'atteinte de chaque mois",),
            details=("par mois : réalisé, objectif, écart, taux d'atteinte",),
        ),
        filtres=("Période", "Dimension principale"),
        date=True,
        dimensions=1,
        objectif=True,
    ),
    _trame(
        "Écarts à l'objectif",
        "Trouver où l'objectif est manqué, de combien, et ce qui pèse le plus dans le retard.",
        _onglet(
            "Les écarts",
            "classement_et_detail",
            chiffres=(
                "écart total à l'objectif",
                "nombre de segments sous l'objectif",
                "part des segments à l'objectif, en %",
            ),
            comparaisons=("écart à l'objectif par segment, du plus en retard au plus en avance",),
            details=("segments sous l'objectif : réalisé, objectif, manque",),
        ),
        _onglet(
            "Leur origine",
            "croisement",
            comparaisons=(
                "écart à l'objectif, segment et deuxième dimension croisés",
                "écart à l'objectif par deuxième dimension",
                "contribution de chaque segment à l'écart total",
            ),
            details=("les vingt plus gros écarts, segment et deuxième dimension réunis",),
        ),
        filtres=("Dimension principale", "Deuxième dimension"),
        dimensions=2,
        objectif=True,
    ),
    _trame(
        "Avancement par équipe",
        "Suivre l'objectif de chaque équipe : qui est en avance, qui est en retard sur le rythme.",
        _onglet(
            "Les équipes",
            "comparaison",
            chiffres=(
                "nombre d'équipes à l'objectif",
                "taux d'atteinte de l'ensemble, en %",
                "meilleur taux d'atteinte, en %",
                "plus faible taux d'atteinte, en %",
            ),
            comparaisons=(
                "réalisé et objectif par équipe",
                "reste à faire par équipe",
            ),
            details=("par équipe : réalisé, objectif, taux d'atteinte, reste à faire",),
        ),
        _onglet(
            "Le rythme",
            "evolution_et_cote",
            chiffres=("nombre d'équipes en retard sur l'objectif cumulé",),
            evolutions=("taux d'atteinte cumulé par mois, une courbe par équipe",),
            comparaisons=(
                "réalisé du dernier mois par équipe",
                "avance ou retard de chaque équipe sur son objectif cumulé",
            ),
            details=("par équipe et par mois : réalisé et objectif",),
        ),
        filtres=("Équipe", "Période"),
        date=True,
        dimensions=1,
        objectif=True,
    ),
)

_CLASSEMENTS = (
    _trame(
        "Palmarès",
        "Classer du plus grand au plus petit, sur un seul écran.",
        _onglet(
            "Classement",
            "classement_et_detail",
            chiffres=(
                "total de la mesure",
                "part des trois premiers, en %",
                "écart entre le premier et le deuxième, en %",
            ),
            comparaisons=("les dix premiers segments, du plus grand au plus petit",),
            details=("classement complet : rang, valeur, part",),
        ),
        filtres=("Dimension principale",),
        dimensions=1,
    ),
    _trame(
        "Répartition",
        "Voir comment un total se partage entre les segments : les parts, puis ce qui les fait.",
        _onglet(
            "Les parts",
            "mosaique",
            chiffres=(
                "total de la mesure",
                "nombre de segments",
                "part du premier segment, en %",
            ),
            comparaisons=(
                "part de chaque segment dans le total",
                "part de chaque segment dans le nombre de lignes",
                "valeur moyenne d'une ligne, par segment",
            ),
        ),
        _onglet(
            "Le détail",
            "tableau_large",
            chiffres=(
                "part moyenne d'un segment, en %",
                "part médiane d'un segment, en %",
                "nombre de segments au-dessus de la part moyenne",
                "écart entre la plus grande et la plus petite part, en points",
            ),
            details=("par segment : valeur, part, nombre de lignes, valeur moyenne d'une ligne",),
        ),
        filtres=("Dimension principale",),
        dimensions=1,
    ),
    _trame(
        "Concentration",
        "Savoir si tout repose sur quelques segments : combien font quatre-vingts pour cent.",
        _onglet(
            "Les essentiels",
            "comparaison",
            chiffres=(
                "nombre de segments qui font quatre-vingts pour cent du total",
                "nombre total de segments",
                "part du premier, en %",
                "part des cinq premiers, en %",
            ),
            comparaisons=(
                "valeur et part cumulée par segment, du plus grand au plus petit",
                "part du total des grands, des moyens et des petits segments",
            ),
            details=("segments essentiels : valeur, part, part cumulée",),
        ),
        _onglet(
            "Les petits",
            "classement_et_detail",
            chiffres=(
                "nombre de segments hors des essentiels",
                "leur part du total, en %",
                "leur valeur moyenne",
            ),
            comparaisons=("nombre de segments par tranche de valeur",),
            details=("les plus petits segments : valeur, part, nombre de lignes",),
        ),
        filtres=("Dimension principale",),
        dimensions=1,
    ),
    _trame(
        "Premiers et derniers",
        "Mettre les meilleurs en face des moins bons, et situer chacun par rapport à la moyenne.",
        _onglet(
            "Les deux bouts",
            "comparaison",
            chiffres=(
                "valeur du premier",
                "valeur du dernier",
                "rapport entre le premier et le dernier",
                "valeur médiane",
            ),
            comparaisons=("les dix premiers", "les dix derniers"),
            details=("les dix premiers et les dix derniers : valeur, part, écart à la médiane",),
        ),
        _onglet(
            "Face à la moyenne",
            "mosaique",
            chiffres=(
                "moyenne par segment",
                "nombre de segments au-dessus",
                "nombre de segments en dessous",
            ),
            comparaisons=(
                "écart de chaque segment à la moyenne",
                "les dix premiers en nombre de lignes",
                "les dix premiers en valeur moyenne d'une ligne",
            ),
        ),
        filtres=("Dimension principale",),
        dimensions=1,
    ),
    _trame(
        "Parts dans le temps",
        "Voir quels segments gagnent ou perdent du poids dans le total, mois après mois.",
        _onglet(
            "Les parts",
            "evolution_et_cote",
            chiffres=("plus fort gain de part, en points",),
            evolutions=("part de chaque segment par mois, en %",),
            comparaisons=(
                "part de chaque segment, dernier mois",
                "part de chaque segment, premier et dernier mois",
            ),
            details=("par segment : part au début, part à la fin, écart en points",),
        ),
        _onglet(
            "Les valeurs",
            "recit",
            chiffres=("total de la mesure",),
            evolutions=("la mesure par mois, en aires empilées par segment",),
            comparaisons=("écart de valeur entre le premier et le dernier mois, par segment",),
            details=("par mois et par segment : valeur et part",),
        ),
        filtres=("Période", "Dimension principale"),
        date=True,
        dimensions=1,
    ),
)

_COMPARAISONS = (
    _trame(
        "Deux périodes",
        "Mettre une période en face de celle d'avant, au total puis segment par segment.",
        _onglet(
            "Face à face",
            "comparaison",
            chiffres=(
                "total de la période récente",
                "total de la période d'avant, de même durée",
                "écart entre les deux",
                "écart entre les deux, en %",
            ),
            comparaisons=(
                "les deux périodes côte à côte, par segment",
                "écart par segment, du plus fort gain à la plus forte perte",
            ),
            details=("par segment : les deux périodes, écart, écart en %",),
        ),
        _onglet(
            "Déroulé",
            "deux_colonnes",
            evolutions=(
                "les deux périodes superposées, du premier au dernier jour",
                "cumul des deux périodes, superposé",
            ),
            comparaisons=(
                "nombre de lignes des deux périodes, par segment",
                "valeur moyenne d'une ligne des deux périodes, par segment",
            ),
        ),
        filtres=("Dimension principale",),
        date=True,
        dimensions=1,
    ),
    _trame(
        "Segments face à face",
        "Comparer deux segments choisis dans le filtre, par exemple deux villes ou deux gammes.",
        _onglet(
            "Côte à côte",
            "comparaison",
            chiffres=(
                "total du premier segment choisi",
                "total du second",
                "écart entre les deux, en %",
                "part des deux dans le total, en %, hors filtre Dimension principale",
            ),
            comparaisons=(
                "les deux segments côte à côte, par deuxième dimension",
                "valeur moyenne d'une ligne des deux segments, par deuxième dimension",
            ),
            details=("par deuxième dimension : les deux segments et leur écart",),
        ),
        _onglet(
            "Composition",
            "croisement",
            comparaisons=(
                "part de chaque valeur de la deuxième dimension, dans chaque segment",
                "écart de part entre les deux segments, en points",
                "nombre de lignes des deux segments, par deuxième dimension",
            ),
            details=("les vingt plus grands écarts entre les deux segments",),
        ),
        filtres=("Dimension principale", "Deuxième dimension"),
        dimensions=2,
    ),
    _trame(
        "Matrice croisée",
        "Croiser deux dimensions pour trouver les combinaisons fortes, faibles ou absentes.",
        _onglet(
            "Croisement",
            "croisement",
            comparaisons=(
                "la mesure par segment et deuxième dimension, en carte de chaleur",
                "total par segment",
                "total par deuxième dimension",
            ),
            details=("tableau croisé : une ligne par segment, une colonne par valeur de l'autre",),
        ),
        _onglet(
            "Cases remarquables",
            "tableau_large",
            chiffres=(
                "valeur de la case la plus forte",
                "part de cette case dans le total, en %",
                "valeur médiane d'une case",
                "nombre de cases vides",
            ),
            details=("toutes les cases, de la plus forte à la plus faible : valeur et part",),
        ),
        filtres=("Dimension principale", "Deuxième dimension"),
        dimensions=2,
    ),
    _trame(
        "Positionnement",
        "Situer chaque segment selon deux mesures à la fois, comme le volume et la marge.",
        _onglet(
            "La carte",
            "croisement",
            comparaisons=(
                "les segments selon la première et la deuxième mesure, en nuage de points",
                "classement sur la première mesure",
                "classement sur la deuxième mesure",
            ),
            details=("par segment : les deux mesures et les deux rangs",),
        ),
        _onglet(
            "Les groupes",
            "mosaique",
            chiffres=(
                "nombre de segments forts sur les deux mesures",
                "nombre de segments forts sur une seule",
                "nombre de segments faibles sur les deux",
            ),
            comparaisons=(
                "rapport entre les deux mesures, par segment",
                "écart à la moyenne sur la première mesure",
                "écart à la moyenne sur la deuxième mesure",
            ),
        ),
        filtres=("Dimension principale",),
        dimensions=1,
        mesures=2,
    ),
    _trame(
        "Explication d'un écart",
        "Comprendre d'où vient une hausse ou une baisse entre deux périodes.",
        _onglet(
            "L'écart",
            "grand_graphique",
            chiffres=(
                "valeur de la période de départ",
                "valeur de la période d'arrivée",
                "écart entre les deux",
                "écart entre les deux, en %",
            ),
            evolutions=("la mesure par mois, de la période de départ à celle d'arrivée",),
        ),
        _onglet(
            "Les causes",
            "mosaique",
            chiffres=(
                "part de l'écart due au premier contributeur, en %",
                "part due au nombre de lignes, en %",
                "part due à la valeur moyenne d'une ligne, en %",
            ),
            comparaisons=(
                "du départ à l'arrivée, segment par segment, en cascade",
                "contribution de la deuxième dimension à l'écart",
                "contribution de chaque segment, croisé avec la deuxième dimension",
            ),
        ),
        _onglet(
            "Le détail",
            "classement_et_detail",
            chiffres=(
                "nombre de segments en hausse",
                "nombre de segments en baisse",
                "nombre de segments apparus ou disparus",
            ),
            comparaisons=("les dix plus fortes contributions, dans les deux sens",),
            details=("par segment : départ, arrivée, écart, contribution",),
        ),
        filtres=("Dimension principale", "Deuxième dimension"),
        date=True,
        dimensions=2,
    ),
)

_METIERS = (
    _trame(
        "Ventes",
        "Piloter un chiffre d'affaires : montant, panier moyen, ce qui se vend, où et quand.",
        _onglet(
            "Vue d'ensemble",
            "equilibree",
            chiffres=(
                "chiffre d'affaires",
                "nombre de ventes",
                "panier moyen",
                "écart du dernier mois avec le précédent, en %, hors filtre Période",
            ),
            evolutions=("chiffre d'affaires par mois",),
            comparaisons=(
                "chiffre d'affaires par produit ou catégorie",
                "chiffre d'affaires par lieu ou canal de vente",
            ),
            details=("par lieu ou canal : chiffre d'affaires, nombre de ventes, part",),
        ),
        _onglet(
            "Produits",
            "classement_et_detail",
            chiffres=(
                "nombre de produits ou catégories vendus",
                "part des cinq premiers, en %",
                "chiffre d'affaires moyen par produit ou catégorie",
            ),
            comparaisons=("les dix premiers produits ou catégories",),
            details=("par produit ou catégorie : chiffre d'affaires, ventes, panier moyen, part",),
        ),
        _onglet(
            "Lieux et canaux",
            "croisement",
            comparaisons=(
                "lieu ou canal et produit croisés, en carte de chaleur",
                "nombre de ventes par lieu ou canal",
                "panier moyen par lieu ou canal",
            ),
            details=("les vingt meilleurs couples lieu et produit : chiffre d'affaires, part",),
        ),
        _onglet(
            "Rythme",
            "deux_colonnes",
            evolutions=(
                "nombre de ventes par semaine",
                "panier moyen par mois",
            ),
            comparaisons=(
                "chiffre d'affaires moyen par jour de la semaine (lundi, mardi…)",
                "chiffre d'affaires par mois, empilé par produit ou catégorie",
            ),
        ),
        filtres=("Période", "Produit ou catégorie", "Lieu ou canal"),
        date=True,
        dimensions=2,
    ),
    _trame(
        "Produits",
        "Suivre une gamme : les références qui portent les ventes, qui montent, qui s'éteignent.",
        _onglet(
            "La gamme",
            "sur_une_page",
            chiffres=(
                "nombre de produits vendus",
                "ventes moyennes par produit",
                "part des dix premiers produits, en %",
            ),
            evolutions=("ventes par mois, une courbe par catégorie",),
            comparaisons=("les dix premiers produits", "ventes par catégorie"),
            details=("par produit : ventes, part, rang",),
        ),
        _onglet(
            "Montées et baisses",
            "comparaison",
            chiffres=(
                "nombre de produits en hausse, seconde moitié de la période contre première",
                "nombre de produits en baisse, même comparaison",
                "nombre de produits apparus dans la seconde moitié",
                "nombre de produits sans vente dans la seconde moitié",
            ),
            comparaisons=(
                "les dix plus fortes hausses entre les deux moitiés",
                "les dix plus fortes baisses entre les deux moitiés",
            ),
            details=("produits sans vente récente : dernière vente, total passé",),
        ),
        _onglet(
            "Par catégorie",
            "croisement",
            comparaisons=(
                "ventes par catégorie et par mois, en carte de chaleur",
                "nombre de produits par catégorie",
                "ventes moyennes par produit, par catégorie",
            ),
            details=("les trois premiers produits de chaque catégorie : ventes et part",),
        ),
        filtres=("Période", "Catégorie", "Produit"),
        date=True,
        dimensions=2,
    ),
    _trame(
        "Clients",
        "Suivre la clientèle : nouveaux, fidèles, perdus, et ceux qui pèsent le plus.",
        _onglet(
            "La clientèle",
            "equilibree",
            chiffres=(
                "nombre de clients actifs",
                "nombre de nouveaux clients",
                "montant moyen par client",
                "nombre moyen d'achats par client",
            ),
            evolutions=("nombre de clients actifs par mois",),
            comparaisons=(
                "clients actifs par ville ou type de client",
                "montant moyen par client, par ville ou type",
            ),
            details=("par ville ou type : clients, montant, achats, montant par client",),
        ),
        _onglet(
            "Fidélité",
            "colonne_de_chiffres",
            chiffres=(
                "part des clients revenus au moins une fois, en %",
                "délai médian entre deux achats, en jours",
                "part du montant due aux clients revenus, en %",
                "nombre de clients sans achat depuis six mois, hors filtre Période",
            ),
            evolutions=("nouveaux clients et clients déjà connus, par mois",),
            comparaisons=(
                "nombre de clients selon leur nombre d'achats",
                "montant selon l'ancienneté du client",
            ),
        ),
        _onglet(
            "Les plus importants",
            "classement_et_detail",
            chiffres=(
                "part des dix premiers clients, en %",
                "montant du premier client",
                "nombre de clients qui font quatre-vingts pour cent du montant",
            ),
            comparaisons=("les vingt premiers clients, par montant",),
            details=("par client : montant, nombre d'achats, date du dernier achat",),
        ),
        filtres=("Période", "Ville ou type de client"),
        date=True,
        dimensions=1,
    ),
    _trame(
        "Réseau de magasins",
        "Comparer les magasins entre eux et à leur région, et repérer ceux qui décrochent.",
        _onglet(
            "Le réseau",
            "sur_une_page",
            chiffres=(
                "chiffre d'affaires du réseau",
                "nombre de magasins actifs",
                "chiffre d'affaires moyen par magasin",
            ),
            evolutions=("chiffre d'affaires moyen par magasin, par mois",),
            comparaisons=(
                "chiffre d'affaires par région ou type de magasin",
                "les dix premiers magasins",
            ),
            details=("les dix derniers magasins : chiffre d'affaires, écart à la moyenne",),
        ),
        _onglet(
            "Par magasin",
            "tableau_large",
            chiffres=(
                "chiffre d'affaires du premier magasin",
                "chiffre d'affaires du magasin médian",
                "rapport entre le premier et le dernier",
                "nombre de magasins sous la moyenne de leur région",
            ),
            details=("par magasin : région, chiffre d'affaires, ventes, panier moyen, rang",),
        ),
        _onglet(
            "Tendances",
            "deux_colonnes",
            evolutions=(
                "chiffre d'affaires par mois, une petite courbe par magasin",
                "chiffre d'affaires par mois des magasins ouverts sur toute la période",
            ),
            comparaisons=(
                "première et seconde moitié de la période, par magasin",
                "magasin et jour de la semaine croisés, en carte de chaleur",
            ),
        ),
        filtres=("Période", "Région ou type", "Magasin"),
        date=True,
        dimensions=2,
    ),
    _trame(
        "Budget et dépenses",
        "Suivre ce qui est dépensé, ce qui reste, et les postes qui dépassent.",
        _onglet(
            "Le budget",
            "colonne_de_chiffres",
            chiffres=(
                "total dépensé",
                "budget de la période",
                "part du budget consommée, en %",
                "reste à dépenser",
            ),
            evolutions=("cumul des dépenses et cumul du budget, par mois",),
            comparaisons=(
                "dépensé et budget, par poste",
                "part du budget consommée, par poste",
            ),
        ),
        _onglet(
            "Les dépenses",
            "mosaique",
            chiffres=(
                "dépense moyenne par mois",
                "part du premier poste, en %",
                "plus grosse dépense",
            ),
            comparaisons=(
                "dépenses par mois, empilées par poste",
                "dépenses par poste, de la plus forte à la plus faible",
                "première et seconde moitié de la période, par poste",
            ),
        ),
        _onglet(
            "Dépassements",
            "tableau_large",
            chiffres=(
                "nombre de postes au-dessus de leur budget",
                "total des dépassements",
                "plus fort dépassement, en %",
                "budget encore libre sur les autres postes",
            ),
            details=(
                "par poste : budget, dépensé, écart, part consommée, le plus dépassé d'abord",
            ),
        ),
        filtres=("Période", "Poste de dépense"),
        date=True,
        dimensions=1,
        objectif=True,
    ),
    _trame(
        "Stocks",
        "Éviter les ruptures et le trop-plein : niveaux, articles à commander, durée du stock.",
        _onglet(
            "Niveaux",
            "mosaique",
            chiffres=(
                "quantité en stock au dernier relevé",
                "nombre d'articles suivis",
                "stock moyen par article",
            ),
            comparaisons=(
                "quantité en stock par catégorie ou lieu, au dernier relevé",
                "articles par état : rupture, bas, normal, trop haut",
                "les dix articles les plus stockés",
            ),
        ),
        _onglet(
            "Ruptures",
            "tableau_large",
            chiffres=(
                "nombre d'articles en rupture",
                "part des articles en rupture, en %",
                "nombre d'articles sous leur seuil ou bientôt en rupture",
                "nombre de catégories ou lieux touchés",
            ),
            details=("articles à commander : stock, sorties ou seuil, manque, le pire d'abord",),
        ),
        _onglet(
            "Couverture",
            "comparaison",
            chiffres=(
                "couverture moyenne : le stock divisé par les sorties",
                "nombre d'articles à couverture trop courte",
                "nombre d'articles à couverture trop longue",
                "nombre d'articles sans aucune sortie",
            ),
            comparaisons=(
                "couverture par catégorie ou lieu",
                "les dix couvertures les plus courtes",
            ),
            details=("par article : stock, sorties, couverture",),
        ),
        filtres=("Catégorie ou lieu", "Article"),
        dimensions=1,
        mesures=2,
    ),
    _trame(
        "Opérations et délais",
        "Mesurer le temps que prend chaque étape, trouver où ça bloque et ce qui est en retard.",
        _onglet(
            "Les délais",
            "bandeau_et_evolution",
            chiffres=(
                "délai médian",
                "délai que neuf opérations sur dix ne dépassent pas",
                "nombre d'opérations",
            ),
            evolutions=("délai médian par semaine",),
            comparaisons=(
                "nombre d'opérations par tranche de délai",
                "délai médian par étape ou type",
            ),
        ),
        _onglet(
            "Blocages",
            "croisement",
            comparaisons=(
                "délai médian, étape et équipe ou lieu croisés, en carte de chaleur",
                "délai médian par équipe ou lieu",
                "nombre d'opérations par étape ou type",
            ),
            details=("les vingt opérations les plus longues : étape, équipe ou lieu, délai",),
        ),
        _onglet(
            "Retards",
            "evolution_et_cote",
            chiffres=("part des opérations en retard sur le délai prévu ou convenu, en %",),
            evolutions=("part des opérations en retard, par semaine",),
            comparaisons=(
                "retards par étape ou type",
                "retards par équipe ou lieu",
            ),
            details=("opérations en retard : étape, délai, dépassement, le pire d'abord",),
        ),
        filtres=("Période", "Étape ou type", "Équipe ou lieu"),
        date=True,
        dimensions=2,
    ),
    _trame(
        "Qualité et incidents",
        "Compter les incidents, trouver leurs causes principales et vérifier qu'ils reculent.",
        _onglet(
            "Les incidents",
            "equilibree",
            chiffres=(
                "nombre d'incidents",
                "nombre moyen d'incidents par semaine",
                "nombre d'incidents du dernier mois",
                "plus longue période sans incident, en jours",
            ),
            evolutions=("nombre d'incidents par semaine",),
            comparaisons=(
                "incidents par type ou gravité",
                "incidents par lieu ou équipe",
            ),
            details=("les vingt derniers incidents : date, type, lieu",),
        ),
        _onglet(
            "Causes",
            "comparaison",
            chiffres=(
                "nombre de types qui font quatre-vingts pour cent des incidents",
                "part du premier type, en %",
                "nombre de lieux ou équipes touchés",
                "part du lieu le plus touché, en %",
            ),
            comparaisons=(
                "nombre et part cumulée par type, du plus fréquent au plus rare",
                "type et lieu croisés, en carte de chaleur",
            ),
            details=("par type : nombre, part, date du dernier incident",),
        ),
        _onglet(
            "Progrès",
            "deux_colonnes",
            evolutions=(
                "incidents par mois, une courbe par type",
                "cumul des incidents par mois, une courbe par année",
            ),
            comparaisons=(
                "première et seconde moitié de la période, par type",
                "première et seconde moitié de la période, par lieu",
            ),
        ),
        filtres=("Période", "Type ou gravité", "Lieu ou équipe"),
        date=True,
        dimensions=2,
        mesures=0,
    ),
    _trame(
        "Service client",
        "Suivre les demandes reçues : volume, motifs, canaux et délai de réponse.",
        _onglet(
            "Activité",
            "dense",
            chiffres=(
                "nombre de demandes",
                "nombre moyen de demandes par jour",
                "délai médian de réponse",
                "part des demandes traitées en moins d'un jour, en %",
            ),
            evolutions=(
                "nombre de demandes par semaine",
                "délai médian de réponse par semaine",
            ),
            comparaisons=(
                "demandes par canal",
                "demandes par motif",
                "demandes par jour de la semaine (lundi, mardi…)",
            ),
            details=("par canal : demandes, part, délai médian",),
        ),
        _onglet(
            "Motifs",
            "mosaique",
            chiffres=(
                "nombre de motifs",
                "part des trois premiers motifs, en %",
                "nombre de demandes sans motif",
            ),
            comparaisons=(
                "demandes par motif, du plus fréquent au plus rare",
                "écart par motif entre les deux moitiés de la période",
                "motif et canal croisés, en carte de chaleur",
            ),
        ),
        _onglet(
            "Délais",
            "evolution_et_cote",
            chiffres=("délai que neuf demandes sur dix ne dépassent pas",),
            evolutions=("délai médian et délai de neuf demandes sur dix, par semaine",),
            comparaisons=(
                "nombre de demandes par tranche de délai",
                "délai médian par motif",
            ),
            details=("les vingt demandes les plus longues : date, motif, canal, délai",),
        ),
        filtres=("Période", "Motif", "Canal"),
        date=True,
        dimensions=2,
    ),
    _trame(
        "Équipe",
        "Voir la charge de chacun, sur quoi elle porte, et si elle est bien partagée.",
        _onglet(
            "La charge",
            "colonne_de_chiffres",
            chiffres=(
                "total des heures ou des tâches",
                "nombre de personnes actives",
                "charge moyenne par personne",
                "charge la plus forte",
            ),
            evolutions=("charge par semaine",),
            comparaisons=(
                "charge par personne",
                "charge par type d'activité",
            ),
        ),
        _onglet(
            "Le partage",
            "croisement",
            comparaisons=(
                "personne et type d'activité croisés, en carte de chaleur",
                "écart de chacun à la charge moyenne",
                "nombre de types d'activité par personne",
            ),
            details=("par personne : charge, part du total, activité principale",),
        ),
        filtres=("Période", "Personne", "Type d'activité"),
        date=True,
        dimensions=2,
    ),
    _trame(
        "Campagnes",
        "Comparer ce que coûte et ce que rapporte chaque campagne, et où mettre le prochain euro.",
        _onglet(
            "Résultats",
            "trois_colonnes",
            chiffres=(
                "dépense totale",
                "résultats obtenus : ventes, contacts ou clics",
                "coût d'un résultat",
            ),
            evolutions=(
                "dépense par semaine",
                "résultats par semaine",
                "coût d'un résultat, par semaine",
            ),
            comparaisons=(
                "dépense par campagne",
                "résultats par campagne",
                "coût d'un résultat, par campagne",
            ),
        ),
        _onglet(
            "Efficacité",
            "croisement",
            comparaisons=(
                "les campagnes selon leur dépense et leurs résultats, en nuage de points",
                "coût d'un résultat, par canal",
                "part de la dépense et part des résultats, par canal",
            ),
            details=("par campagne : canal, dépense, résultats, coût d'un résultat",),
        ),
        filtres=("Période", "Canal", "Campagne"),
        date=True,
        dimensions=2,
        mesures=2,
    ),
    _trame(
        "Abonnements",
        "Suivre des abonnés : combien restent, arrivent, partent, et ce qu'ils rapportent.",
        _onglet(
            "Les abonnés",
            "equilibree",
            chiffres=(
                "nombre d'abonnés actifs à la dernière date",
                "revenu du dernier mois",
                "revenu mensuel moyen par abonné",
                "solde du dernier mois : arrivées moins départs",
            ),
            evolutions=("nombre d'abonnés actifs par mois",),
            comparaisons=("abonnés actifs par formule", "revenu par formule"),
            details=("par formule : abonnés, revenu, revenu par abonné",),
        ),
        _onglet(
            "Arrivées et départs",
            "trois_colonnes",
            chiffres=(
                "nombre d'arrivées",
                "nombre de départs",
                "taux de départ mensuel moyen, en %",
            ),
            evolutions=(
                "arrivées par mois",
                "départs par mois",
                "taux de départ par mois",
            ),
            comparaisons=(
                "arrivées par formule",
                "départs par formule",
                "taux de départ par formule",
            ),
        ),
        _onglet(
            "Durée de vie",
            "recit",
            chiffres=("durée moyenne d'un abonnement, en mois",),
            evolutions=("part des abonnés encore présents, selon les mois depuis l'arrivée",),
            comparaisons=("nombre de départs selon l'ancienneté de l'abonné",),
            details=("par mois d'arrivée : abonnés au départ, encore présents, part gardée",),
        ),
        filtres=("Période", "Formule"),
        date=True,
        dimensions=1,
    ),
)

_FAMILLES = {
    "Vue d'ensemble": _VUES_D_ENSEMBLE,
    "Suivi": _SUIVI,
    "Objectifs": _OBJECTIFS,
    "Classements": _CLASSEMENTS,
    "Comparaisons": _COMPARAISONS,
    "Métiers": _METIERS,
}
# Par id : `{nom, famille, pour, exige, onglets, filtres}`, `famille` étant l'id d'une famille.
TRAMES: dict[str, dict[str, Any]] = {
    _id(trame["nom"]): {**trame, "famille": _id(famille)}
    for famille, trames in _FAMILLES.items()
    for trame in trames
}


# --- Une trame nommée dans un message -------------------------------------------------------------

_NOMS = {id_trame: _mots(trame["nom"]) for id_trame, trame in TRAMES.items()}


def _priorite(mots: Sequence[str], debut: int, fin: int) -> int | None:
    """0 : le nom suit le mot « trame ». 1 : il est seul entre guillemets. 2 : il a plusieurs mots.
    `None` : un mot courant (« les ventes »), ou le titre d'un onglet demandé."""
    avant = debut - 1
    while avant >= 0 and mots[avant] in _LIAISONS:
        avant -= 1
    if avant >= 0 and mots[avant] in ("trame", "trames"):
        return 0
    phrase = debut
    while phrase > 0 and mots[phrase - 1] not in _FINS_DE_PHRASE:
        phrase -= 1
    if not {"onglet", "onglets"}.isdisjoint(mots[phrase:debut]):
        return None
    if debut > 0 and mots[debut - 1] == _GUILLEMET and mots[fin : fin + 1] == [_GUILLEMET]:
        return 1
    return 2 if fin - debut > 1 else None


def nommee(message: str) -> str | None:
    """L'id de la trame que `message` nomme, ou `None`. Ni l'accent, ni la casse, ni l'apostrophe ne
    comptent. Un nom de plusieurs mots se reconnaît partout (« le service client ») : à l'appelant
    de vérifier que la demande parle d'un tableau de bord ou d'une trame."""
    mots = _mots(message)
    trouvees = [
        (priorite, debut, id_trame)
        for id_trame, nom in _NOMS.items()
        for debut in range(len(mots) - len(nom) + 1)
        if mots[debut : debut + len(nom)] == nom
        and (priorite := _priorite(mots, debut, debut + len(nom))) is not None
    ]
    return min(trouvees)[2] if trouvees else None


# --- Ce que les données permettent ----------------------------------------------------------------


@dataclass(frozen=True)
class _Moyens:
    """Ce que portent les sources non archivées du projet, colonnes sensibles exclues."""

    source: bool
    date: bool
    dimensions: int
    mesures: int
    objectifs: int


def _colonnes(objet: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Les colonnes d'un profil ou d'un contrat, par nom sans casse."""
    return {
        c["nom"].lower(): c
        for c in objet.get("colonnes") or []
        if isinstance(c, dict) and isinstance(c.get("nom"), str)
    }


def _nature(colonne: dict[str, Any], role: object) -> str | None:
    """`date`, `dimension`, `mesure`, `objectif`, ou `None` pour une colonne sans usage ici."""
    exemples = colonne.get("exemples")
    en_mois = isinstance(exemples, list) and exemples and colonne.get("type") == "texte"
    if (
        colonne.get("type") == "date"
        or role == "date"
        or (en_mois and all(_RE_MOIS.fullmatch(str(valeur)) for valeur in exemples or []))
    ):
        return "date"
    if role == "mesure":
        return "objectif" if rendu.est_objectif(colonne["nom"]) else "mesure"
    # Une seule valeur ne partage rien.
    return "dimension" if role == "dimension" and colonne.get("distincts") not in (0, 1) else None


def _moyens(dossier: Path) -> _Moyens:
    """Les colonnes utiles du projet, toutes sources réunies : un objectif ou une catégorie vit
    souvent dans une autre table que la mesure. Une trame permise à tort s'adapte ; une trame grisée
    à tort ne se choisit plus."""
    profils = profils_des_sources(dossier)
    lus: dict[str, dict[str, dict[str, Any]]] = {}
    for table in profils:
        with contextlib.suppress(ErreurProjet, OSError, ValueError, KeyError):
            lus[table] = _colonnes(contrats.contrat_de(dossier, table))
    # Comme `requetes` : une colonne est sensible par son nom, dans tout le projet.
    sensibles = {nom for lu in lus.values() for nom, c in lu.items() if c.get("sensible") is True}
    sources = lus.keys() - sources_archivees(dossier)
    # Une colonne présente dans deux tables compte une fois.
    natures: set[tuple[str, str]] = set()
    for table in sources:
        contrat = lus[table]
        colonnes = {n: c for n, c in _colonnes(profils[table]).items() if n not in sensibles}
        roles = {nom: contrat.get(nom, {}).get("role") for nom in colonnes}
        lues = {nom: _nature(colonne, roles[nom]) for nom, colonne in colonnes.items()}
        if "dimension" not in lues.values():
            # Une ligne par ville : la ville est un identifiant au contrat, et se classe quand même.
            for nom, colonne in colonnes.items():
                if roles[nom] == "identifiant" and colonne.get("type") == "texte":
                    lues[nom] = "dimension"
                    break
        natures |= {(nom, nature) for nom, nature in lues.items() if nature is not None}
    nombre = Counter(nature for _, nature in natures)
    return _Moyens(
        source=bool(sources),
        date=nombre["date"] > 0,
        dimensions=nombre["dimension"],
        mesures=nombre["mesure"],
        objectifs=nombre["objectif"],
    )


def _raison(exige: dict[str, Any], moyens: _Moyens) -> str | None:
    """Ce qui manque aux données (« demande une date et deux dimensions »), ou `None`."""
    if not moyens.source:
        return "demande une source"
    manque = ["une date"] if exige["date"] and not moyens.date else []
    # Hors des trames d'objectif, une colonne « budget » est une mesure comme une autre.
    mesures = moyens.mesures + (0 if exige["objectif"] else moyens.objectifs)
    for mot, voulues, presentes in (
        ("dimension", exige["dimensions"], moyens.dimensions),
        ("mesure", exige["mesures"], mesures),
    ):
        if presentes < voulues:
            manque.append(f"{_NOMBRES[voulues]} {mot}{'s' if voulues > 1 else ''}")
    if exige["objectif"] and not moyens.objectifs:
        manque.append("une colonne d'objectif")
    if not manque:
        return None
    *debut, fin = manque
    return f"demande {', '.join(debut)} et {fin}" if debut else f"demande {fin}"


def permises(racine: Path, projet: str) -> list[str]:
    """Les ids des trames que les données du projet permettent, une par famille à tour de rôle : les
    premières de la liste couvrent toutes les familles."""
    moyens = _moyens(projet_existant(racine, projet))
    par_famille: dict[str, list[str]] = {}
    for id_trame, trame in TRAMES.items():
        if _raison(trame["exige"], moyens) is None:
            par_famille.setdefault(trame["famille"], []).append(id_trame)
    return [i for tour in zip_longest(*par_famille.values()) for i in tour if i is not None]


def catalogue(racine: Path, projet: str) -> dict[str, Any]:
    """Tout le catalogue, pour l'interface : `{familles, grilles, trames}`. Une trame impossible y
    reste, avec sa raison. Une place porte aussi sa colonne et sa ligne, pour dessiner l'aperçu."""
    moyens = _moyens(projet_existant(racine, projet))
    grilles = []
    for id_grille, grille in GRILLES.items():
        roles = [place.role for place in grille.places]
        places = zip(roles, placer(id_grille, roles), strict=True)
        grilles.append(
            {
                "id": id_grille,
                "nom": grille.nom,
                "places": [{"role": role, **place} for role, place in places],
            }
        )
    trames = []
    for id_trame, trame in TRAMES.items():
        raison = _raison(trame["exige"], moyens)
        champs = {cle: valeur for cle, valeur in trame.items() if cle != "exige"}
        trames.append({"id": id_trame, **champs, "possible": raison is None, "raison": raison})
    return {
        "familles": [{"id": _id(nom), "nom": nom} for nom in _FAMILLES],
        "grilles": grilles,
        "trames": trames,
    }
