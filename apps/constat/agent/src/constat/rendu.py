"""Spec 55 : la structure résolue d'un support (`support.json`), sans aucune E/S.

Python décide, le web dessine (décision 0016) : ce module choisit pour chaque graphique sa
composition parmi les candidates que la règle déclare valides, ses colonnes, son unité et sa mise
en avant. Il ne recopie aucune valeur de cellule, sauf `mise_en_avant` et la `periode` de la couverture
(spec 88, bornes des colonnes de date ni sensibles ni masquées) : les données à dessiner se lisent
dans `donnees/` à la lecture, masquées par le contrat du moment.

Les réglages (`MAX_CATEGORIES`…) sont lus dans `config` à chaque appel, jamais copiés à l'import.
"""

import datetime
import math
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel

from constat import chiffres, config, roles, transformations, valeurs
from constat import marque as marque_mod
from constat.contrats import LIBELLES_DES_TYPES, normaliser
from constat.contrats import mots as mots_du_nom
from constat.requetes import Masquage

Table = tuple[Sequence[str], Sequence[Sequence[str]]]
Extra = tuple["Colonne | None", list["Colonne"], "Colonne | None"]

FORMAT = 1
FORMAT_TRANSFORMATIONS = (
    2  # spec 77 : une transformation, une répétition, ou une narration (spec 78)
)
GABARITS: tuple[str, ...] = (
    "synthese",
    "chiffre_heros",
    "preuve",
    "comparaison",
    "recommandation",
)
DISPOSITIONS: tuple[str, ...] = (
    "rangee",
    "heros",
    "graphique",
    "graphique_commentaire",
    "graphique_encadres",
    "deux_graphiques",
    "pleine_largeur",
    "actions_leviers",
)
GABARITS_STRUCTURE = ("couverture", "sommaire", "intercalaire", "conclusion")
TABLEAU = "tableau"
ORIGINES = ("regle", "modele", "jev", "utilisateur")
# Spec 76 : les quinze compositions du glossaire, et les alias lus par le code (casse, accents
# et espaces ignorés). `composition` n'est pas un alias : c'était une intention.
COMPOSITIONS: tuple[str, ...] = (
    "courbe",
    "barres",
    "barres_groupees",
    "barres_empilees",
    "chiffre_cle",
    "rangee_kpi",
    "contributions",
    "kpi_tendance",
    "barres_courbe",
    "cascade",
    "realise_objectif",
    "tableau",
    "anneau",
    "barres_classees",
    "aire",
    "pente",
    "carte_chaleur",
    "petits_multiples",
    "nuage",
    "escalier",
    "intervalles",
)
# Spec 113 : compositions à séries placées sur un axe (une période ou un nombre), et celles qui
# dessinent les bornes d'une estimation ou une colonne de repère.
COMPOSITIONS_COURBE = ("courbe", "escalier")
INTERVALLES = "intervalles"
COMPOSITIONS_BORNES = (*COMPOSITIONS_COURBE, INTERVALLES)
COMPOSITIONS_REPERES = (*COMPOSITIONS_BORNES, "nuage")
# Valeurs d'un drapeau (`dans_intervalle`), jamais une dimension quand chaque ligne a déjà sa clé.
VRAI_OU_FAUX = frozenset({"true", "false", "vrai", "faux", "oui", "non", "yes", "no"})
# Spec 77 : les compositions nouvelles, ajoutées après les autres candidates (jamais en tête).
NOUVELLES_COMPOSITIONS = ("pente", "carte_chaleur", "petits_multiples", "nuage")
ALIAS_COMPOSITIONS: dict[str, str] = {
    "camembert": "anneau",
    "secteurs": "anneau",
    "donut": "anneau",
    "pie": "anneau",
    "aires": "aire",
    "area": "aire",
    "classement": "barres_classees",
    "top": "barres_classees",
    "palmares": "barres_classees",
    "histogramme": "barres",
    "colonnes": "barres",
    "bar": "barres",
    "ligne": "courbe",
    "line": "courbe",
    "evolution": "courbe",
    "table": "tableau",
    "kpi": "chiffre_cle",
    "avant_apres": "pente",
    "slope": "pente",
    "heatmap": "carte_chaleur",
    "chaleur": "carte_chaleur",
    "small_multiples": "petits_multiples",
    "multiples": "petits_multiples",
    "scatter": "nuage",
    "dispersion": "nuage",
    "correlation": "nuage",
    "marches": "escalier",
    "kaplan_meier": "escalier",
    "step": "escalier",
    "intervalle": "intervalles",
    "forest_plot": "intervalles",
    "foret": "intervalles",
    "barres_d_erreur": "intervalles",
}
COMPOSITION_IMPOSSIBLE = "COMPOSITION_IMPOSSIBLE"
# Spec 86 : avertissements du dessin (dicts de `resoudre`, des noms de colonnes, jamais de valeur).
TITRE_HORS_DESSIN = "TITRE_HORS_DESSIN"
MESURE_OMISE = "MESURE_OMISE"
ECARTS_INVISIBLES = "ECARTS_INVISIBLES"
# Spec 86 : compositions qui dessinent l'étiquette (`Barres.tsx`), compositions en barres dont
# l'axe part de zéro, notation compacte du web (`format.ts`, `SEUIL_COMPACT`) et ses unités.
COMPOSITIONS_ETIQUETTE = ("barres", "barres_classees")
COMPOSITIONS_BARRES = ("barres", "barres_classees", "barres_groupees")
SEUIL_COMPACT = 10_000
PUISSANCE_COMPACTE_MAX = 12  # « Bn » : au-delà, la mantisse grandit
# Les compositions qui portent une étiquette de part ou de taux (rang 8 bis de la spec 76).
ETIQUETABLES = ("barres", "barres_classees", "anneau")
PREFIXE_DECOMPOSITION = "pourquoi-"


def _cle_composition(valeur: str) -> str:
    """Clé d'une composition : casse, accents, espaces, tirets et soulignés ignorés."""
    return "".join(normaliser(valeur).replace("_", " ").replace("-", " ").split())


_CANONIQUES_COMPOSITION = {_cle_composition(c): c for c in COMPOSITIONS}
_ALIAS_COMPOSITION = {_cle_composition(a): c for a, c in ALIAS_COMPOSITIONS.items()}


def composition_canonique(valeur: object) -> str | None:
    """Le nom du glossaire d'une composition ou de l'un de ses alias, casse, accents, espaces,
    tirets et soulignés ignorés ; `None` si le nom est inconnu."""
    if not isinstance(valeur, str):
        return None
    cle = _cle_composition(valeur)
    return _CANONIQUES_COMPOSITION.get(cle) or _ALIAS_COMPOSITION.get(cle)


COLONNE_CONTRIBUTION = "contribution"
# Spec 57 : colonnes d'une décomposition (spec 37). Les effets n'existent que pour un ratio.
COLONNES_TOTAUX = ("valeur_a", "valeur_b")
COLONNES_EFFETS = ("effet_niveau", "effet_structure")
# Une tendance se lit à partir de trois points.
MIN_POINTS_TENDANCE = 3
MIN_POINTS_NUAGE = 5  # spec 77 : un nuage se lit à partir de cinq points
MAX_MESURES_COURBE = 5  # rang 6 : au plus cinq mesures comparables sur une courbe
# Spec 63 : mots du nom d'une mesure (« Taux de marge ») qui ne désignent aucune colonne.
MOTS_VIDES_MESURE = frozenset({"de", "du", "des", "d", "et", "le", "la", "les", "l", "en", "par"})
LIBELLES_CASCADE = ("Départ", "Arrivée")
# Les deux périodes de la description d'une décomposition (`decomposition._ecrire_analyses`).
_PERIODE = r"\d{4}(?:-\d{2}){0,2}(?:\.\.\d{4}(?:-\d{2}){0,2})?"
RE_PERIODES = re.compile(rf"\bentre ({_PERIODE}) et ({_PERIODE}), par ")
TITRE_ANNEXES = "Annexes"
# Spec 88 : les mois de la période de la couverture.
MOIS_FR = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)
# Spec 85 : titre de la synthèse du support (envoyée au niveau du support ou construite).
TITRE_SYNTHESE = "L'essentiel"
# Mise en avant : une modalité de cette longueur au plus se compare telle qu'écrite.
COURTE = 3

# Formes d'une période, dans l'ordre d'essai. Une colonne de dates n'en a qu'une.
FORMES_PERIODE = {
    "mois": re.compile(r"\d{4}-(?:0[1-9]|1[0-2])"),
    "jour": re.compile(r"\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])"),
    "trimestre": re.compile(r"\d{4}-T[1-4]"),
    "semestre": re.compile(r"\d{4}-S[12]"),
}
# Formes dont les périodes manquantes sont ajoutées (une valeur nulle interrompt la courbe).
FORMES_COMPLETEES = ("annee", "mois", "trimestre")
RE_ANNEE = re.compile(r"\d{4}")
ANNEES = (1900, 2100)
MAX_DECIMALES = 10  # plafond de l'affichage d'une petite valeur
NOMS_ANNEE = frozenset({"annee", "an", "year", "exercice"})
PREFIXES_ANNEE = ("annee_", "year_", "exercice_")
SUFFIXES_ANNEE = ("_annee", "_year")
NOMS_IDENTIFIANT = frozenset({"id", "code_postal"})
# Nombre écrit comme le CSV figé : `float()` accepterait `nan`, `inf` et `1_000`.
RE_NOMBRE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
ADDITIVITES_NON_EMPILABLES = frozenset({"non_additive", "semi_additive"})


# --- Colonnes ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Colonne:
    nom: str
    type: str  # `date`, `texte` ou `nombre`
    forme: str | None  # forme de période d'une date
    cellules: list[str]
    unite: str | None
    sensible: bool
    empilable: bool  # additive au contrat (ou absente du contrat)
    au_contrat: bool  # une entrée du contrat porte ce nom
    additive: bool  # mesure additive au contrat
    role: str | None = None  # spec 113 : `axe`, `borne` ou `repere` d'un nombre (`roles`)


@dataclass(frozen=True)
class Analyse:
    id: str
    colonnes: list[Colonne]
    lignes: int
    verrouillee: bool
    masquees: frozenset[str]
    bornes: Mapping[str, tuple[str, str]] = field(default_factory=dict)  # par estimation
    seuils: tuple[str, ...] = ()  # nombres constants au nom de seuil, laissés en mesures


@dataclass(frozen=True)
class Regle:
    """Le résultat de la table des candidates : candidates et encodage de la composition par
    défaut (un `tableau` a son propre encodage)."""

    candidates: list[str]
    categorie: Colonne | None = None
    valeurs: list[Colonne] = field(default_factory=list)
    serie: Colonne | None = None
    # Spec 57 : valeurs propres à une composition (la cascade lit aussi les deux totaux).
    variantes: Mapping[str, list[Colonne]] = field(default_factory=dict)
    objectif: Colonne | None = None  # colonne de l'objectif de `realise_objectif`
    etiquette: Colonne | None = None  # spec 76 : colonne de part, étiquette de la mesure
    # Spec 77 : `(catégorie, valeurs, série)` propre à chaque composition nouvelle.
    extras: Mapping[str, tuple[Colonne | None, list[Colonne], Colonne | None]] = field(
        default_factory=dict
    )


SEULEMENT_TABLEAU = Regle([TABLEAU])


def _nombre(texte: str) -> float | None:
    return float(texte) if RE_NOMBRE.fullmatch(texte.strip()) else None


def _entrees_contrat(contrats: Mapping[str, Any], nom: str) -> list[dict]:
    """Les colonnes de contrat qui portent le nom de la colonne d'analyse."""
    cle = normaliser(nom)
    return [
        entree
        for contrat in contrats.values()
        if isinstance(contrat, dict)
        for entree in contrat.get("colonnes") or []
        if isinstance(entree, dict) and normaliser(entree.get("nom", "")) == cle
    ]


def _dans_une_cle(contrats: Mapping[str, Any], nom: str) -> bool:
    cle = normaliser(nom)
    return any(
        normaliser(n) == cle
        for contrat in contrats.values()
        if isinstance(contrat, dict)
        for n in contrat.get("cle") or []
    )


def _forme_date(nom: str, remplies: list[str], annee_confirmee: bool) -> str | None:
    for forme, motif in FORMES_PERIODE.items():
        if all(motif.fullmatch(v) for v in remplies):
            return forme
    # Des entiers de 1900 à 2100 ne sont des années que confirmés (sinon des montants).
    nom_n = normaliser(nom)
    nom_d_annee = (
        nom_n in NOMS_ANNEE or nom_n.startswith(PREFIXES_ANNEE) or nom_n.endswith(SUFFIXES_ANNEE)
    )
    if (annee_confirmee or nom_d_annee) and all(
        RE_ANNEE.fullmatch(v) and ANNEES[0] <= int(v) <= ANNEES[1] for v in remplies
    ):
        return "annee"
    return None


def type_colonne(nom: str, cellules: Sequence[str], entrees: Sequence[dict], dans_cle: bool):
    """`(type, forme de période)` d'une colonne, par les règles ordonnées de la spec 55."""
    remplies = [c.strip() for c in cellules if c.strip()]
    if not remplies:  # sinon « toutes les valeurs » serait vrai par vacuité
        return "texte", None
    forme = _forme_date(nom, remplies, any(e.get("role") == "date" for e in entrees))
    if forme:  # avant l'identifiant : le contrat prérempli classe `annee` en identifiant
        return "date", forme
    nom_n = normaliser(nom)
    identifiant = (
        dans_cle
        or any(e.get("role") == "identifiant" for e in entrees)
        or nom_n.startswith(("id_", "code_"))
        or nom_n.endswith("_id")
        or nom_n in NOMS_IDENTIFIANT
    )
    if identifiant:  # un identifiant numérique n'est pas une mesure
        return "texte", None
    if all(_nombre(v) is not None for v in remplies):
        return "nombre", None
    return "texte", None


def _unite(nom: str, entrees: Sequence[dict], metriques: Sequence[Mapping[str, Any]]) -> str | None:
    """L'unité de la métrique qui porte ce nom, sinon celle du contrat, sinon celle que le nom
    indique (`_eur` → €), sinon `None`."""
    cle = normaliser(nom)
    for metrique in metriques:
        if normaliser(metrique.get("id", "")) == cle and metrique.get("unite"):
            return str(metrique["unite"])
    du_contrat = next((str(e["unite"]) for e in entrees if e.get("unite")), None)
    if du_contrat is not None:
        return du_contrat
    if cle.endswith(("_eur", "_euros")):
        return "€"
    if cle.endswith(("_pct", "_pourcent", "_pourcents")):
        return "%"
    return None


def _colonne(
    nom: str,
    cellules: list[str],
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
) -> Colonne:
    entrees = _entrees_contrat(contrats, nom)
    type_, forme = type_colonne(nom, cellules, entrees, _dans_une_cle(contrats, nom))
    return Colonne(
        nom=nom,
        type=type_,
        forme=forme,
        cellules=cellules,
        unite=_unite(nom, entrees, metriques),
        # Un même nom dans deux contrats : le plus prudent l'emporte.
        sensible=any(e.get("sensible") is True for e in entrees),
        empilable=not any(e.get("additivite") in ADDITIVITES_NON_EMPILABLES for e in entrees),
        au_contrat=bool(entrees),
        additive=bool(entrees) and all(e.get("additivite") == "additive" for e in entrees),
    )


def _cellule(ligne: Sequence[str], k: int) -> str:
    return str(ligne[k]) if k < len(ligne) else ""


def _masquees(regles: Masquage, id_analyse: str, noms: Sequence[str], lignes: list[list[str]]):
    """Les colonnes dont une cellule serait masquée : la valeur sensible est cherchée dans les
    cellules, donc un alias SQL ne la cache pas."""
    apres = regles.masquer(id_analyse, lignes)
    return frozenset(
        nom
        for k, nom in enumerate(noms)
        if any(_cellule(a, k) != _cellule(b, k) for a, b in zip(lignes, apres, strict=False))
    )


def analyse(
    id_analyse: str,
    table: Table,
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    regles: Masquage,
) -> Analyse:
    noms, brutes = table
    lignes = [[str(c) for c in ligne] for ligne in brutes]
    colonnes = [
        _colonne(nom, [_cellule(ligne, k) for ligne in lignes], contrats, metriques)
        for k, nom in enumerate(noms)
    ]
    return _avec_roles(
        Analyse(
            id=id_analyse,
            colonnes=colonnes,
            lignes=len(lignes),
            # Une source sensible illisible : les valeurs à masquer sont inconnues (échec fermé).
            verrouillee=id_analyse in regles.verrouillees or regles.illisible,
            masquees=_masquees(regles, id_analyse, list(noms), lignes),
        )
    )


def mesures_de(a: Analyse) -> list[Colonne]:
    """Les nombres qu'un graphique peut dessiner comme mesures : sans rôle (spec 113)."""
    return [c for c in a.colonnes if c.type == "nombre" and c.role is None]


def _axe_de(a: Analyse) -> Colonne | None:
    return next((c for c in a.colonnes if c.role == roles.AXE), None)


def _avec_roles(a: Analyse) -> Analyse:
    """Spec 113 (décision 0038) : le rôle des nombres qui ne sont pas des mesures. Une ligne, une
    analyse verrouillée ou masquée, une décomposition : aucun."""
    if a.lignes < 2 or a.verrouillee or a.masquees or a.id.startswith(PREFIXE_DECOMPOSITION):
        return a
    lus = {c.nom: [_nombre(v) for v in c.cellules] for c in a.colonnes if c.type == "nombre"}
    par_nom = {
        nom: roles.REPERE for nom, valeurs_ in lus.items() if roles.est_repere(nom, valeurs_)
    }
    bornes = roles.bornes(
        {nom: v for nom, v in lus.items() if nom not in par_nom},
        {c.nom: c.unite for c in a.colonnes},
    )
    par_nom |= {nom: roles.BORNE for paire in bornes.values() for nom in paire}
    axe = _axe_numerique(a, lus, par_nom)
    if axe is not None and axe not in bornes:
        par_nom[axe] = roles.AXE
    if not par_nom:
        return a
    colonnes = [replace(c, role=par_nom.get(c.nom)) for c in a.colonnes]
    return _reperes_traces(replace(a, colonnes=colonnes, bornes=bornes))


def _reperes_traces(a: Analyse) -> Analyse:
    """Un seuil n'est un repère que si une ligne le montre : la forme par défaut trace les repères,
    et il se lit sur l'axe d'une mesure. Sinon il reste une mesure (des barres par magasin gardent
    leur barre de seuil)."""
    reperes = [c for c in a.colonnes if c.role == roles.REPERE]
    if not reperes:
        return a
    premiere = next((c for c in regle(a).candidates if c != TABLEAU), None)
    if premiere not in COMPOSITIONS_REPERES:
        noms = [c.nom for c in reperes]
        return replace(_sans_roles(a, noms), seuils=tuple(noms))
    mesures = mesures_de(a)
    return _sans_roles(a, [c.nom for c in reperes if not _repere_lisible(c, mesures)])


def _repere_lisible(repere: Colonne, mesures: Sequence[Colonne]) -> bool:
    """Le repère a l'unité et l'échelle d'une des mesures : une limite en pour cent ne se lit pas sur
    un axe en euros, ni un numéro de référence sur un montant."""
    valeur = _nombre(repere.cellules[0]) if repere.cellules else None
    for m in mesures:
        if valeur is None or (repere.unite and m.unite and repere.unite != m.unite):
            continue
        lues = [n for n in map(_nombre, m.cellules) if n is not None]
        if lues and min(lues) <= valeur <= max(lues):
            return True
        if lues and comparables([replace(repere, unite=m.unite), m]):
            return True
    return False


def _sans_roles(a: Analyse, noms: Sequence[str]) -> Analyse:
    """`a` où les colonnes `noms` sont redevenues des mesures ; une borne emporte sa paire."""
    rendues = {c.nom for c in a.colonnes if c.role is not None and c.nom in noms}
    if not rendues:
        return a
    bornes = {e: paire for e, paire in a.bornes.items() if not rendues & set(paire)}
    gardees = {nom for paire in bornes.values() for nom in paire}
    colonnes = [
        replace(c, role=None)
        if c.nom in rendues or (c.role == roles.BORNE and c.nom not in gardees)
        else c
        for c in a.colonnes
    ]
    return replace(a, colonnes=colonnes, bornes=bornes)


def _nommees_en_mesures(
    a: Analyse, mesure: str | None, reprises: Sequence[str] | None = None
) -> Analyse:
    """Spec 113 : un rôle n'est qu'un défaut. Une borne ou un repère que `mesure` désigne (« la
    température maximale »), et toute colonne dessinée par la version d'origine (`reprises`),
    redeviennent des mesures : jamais une autre colonne à leur place, jamais une version publiée
    redessinée autrement."""
    noms = list(reprises or ())
    cherches = mots_du_nom(mesure or "") - MOTS_VIDES_MESURE
    nombres = [c for c in a.colonnes if c.type == "nombre"]
    scores = {c.nom: len(mots_du_nom(c.nom) & cherches) for c in nombres}
    meilleur = max(scores.values(), default=0)
    designes = [c for c in nombres if meilleur and scores[c.nom] == meilleur]
    if designes and all(c.role in (roles.BORNE, roles.REPERE) for c in designes):
        noms += [c.nom for c in designes]
    return _sans_roles(a, noms)


def _axe_numerique(
    a: Analyse, lus: Mapping[str, list[float | None]], par_nom: Mapping[str, str]
) -> str | None:
    """La première mesure d'une analyse sans date, quand ses valeurs en font une abscisse : une
    suite strictement monotone, ou (format long) une suite par modalité d'un texte."""
    textes, dates = _dimensions(a)
    libres = [c for c in a.colonnes if c.type == "nombre" and c.nom not in par_nom]
    if dates or len(libres) < 2:
        return None
    premiere = libres[0]
    if roles.est_un_rang(premiere.nom):
        return None
    valeurs_ = lus[premiere.nom]
    if roles.monotone(valeurs_):  # chaque ligne a son abscisse : un drapeau ne la découpe pas
        textes = [t for t in textes if not _drapeau(t)]
    if len(textes) > 1:
        return None
    if not textes:
        return premiere.nom if roles.monotone(valeurs_) else None
    par_modalite = (
        None not in valeurs_
        and len(set(valeurs_)) >= roles.MIN_POINTS_AXE
        and 2 <= _modalites(textes[0]) <= config.MAX_SERIES
        and not _uniques(textes[0])
        and _uniques(premiere, textes[0])
        and roles.abscisse_partagee(premiere.nom, valeurs_, textes[0].cellules)
    )
    return premiere.nom if par_modalite else None


# --- Table des candidates ------------------------------------------------------------------------


def _rang_periode(forme: str, valeur: str) -> int:
    annee = int(valeur[:4])
    if forme == "mois":
        return annee * 12 + int(valeur[5:7]) - 1
    if forme == "trimestre":
        return annee * 4 + int(valeur[6]) - 1
    return annee


def points(date: Colonne) -> int | None:
    """Points d'une série temporelle après l'ajout des périodes manquantes, ou `None` si la
    série complétée dépasse les lignes d'une analyse (elle passe alors en `tableau`)."""
    remplies = {c.strip() for c in date.cellules if c.strip()}
    if date.forme not in FORMES_COMPLETEES:
        return len(remplies)
    rangs = [_rang_periode(date.forme, v) for v in remplies]
    n = max(rangs) - min(rangs) + 1
    return n if n <= config.MAX_LIGNES_ANALYSE else None


def _uniques(*colonnes: Colonne) -> bool:
    """Une ligne par clé : un pivot n'écrase aucune ligne sans le dire."""
    cles = list(zip(*(c.cellules for c in colonnes), strict=True))
    return len(cles) == len(set(cles))


def _date_incomplete(colonne: Colonne) -> bool:
    """Une ligne sans date n'a pas de place sur l'axe : elle disparaîtrait de la courbe."""
    return colonne.type == "date" and any(not c.strip() for c in colonne.cellules)


def _modalites(colonne: Colonne) -> int:
    return len(set(colonne.cellules))


def _dimensions(a: Analyse) -> tuple[list[Colonne], list[Colonne]]:
    """`(textes, dates)` lus comme dimensions par les règles et les transformations. Spec 85 : dès
    deux lignes, une colonne à une seule valeur (année, période ou texte constant) ne découpe
    rien : elle n'est pas une dimension (le tableau la montre toujours). Spec 113 : un drapeau
    (`dans_intervalle` : vrai ou faux) non plus, quand la période, l'axe ou une autre catégorie
    désigne déjà chaque ligne : il coupait la courbe en deux séries."""

    def decoupe(c: Colonne) -> bool:
        return a.lignes < 2 or len({v.strip() for v in c.cellules}) > 1

    textes = [c for c in a.colonnes if c.type == "texte" and decoupe(c)]
    dates = [c for c in a.colonnes if c.type == "date" and decoupe(c)]
    axes = [c for c in a.colonnes if c.role == roles.AXE]
    if any(_uniques(c) for c in (*dates, *axes, *textes) if not _drapeau(c)):
        textes = [c for c in textes if not _drapeau(c)]
    return textes, dates


def _drapeau(c: Colonne) -> bool:
    """Une colonne de texte qui ne dit que vrai ou faux."""
    lus = {normaliser(v).strip() for v in c.cellules if v.strip()}
    return c.type == "texte" and bool(lus) and lus <= VRAI_OU_FAUX


def _plus_grand(colonne: Colonne) -> float:
    nombres = (_nombre(c) for c in colonne.cellules if c.strip())
    return max((abs(n) for n in nombres if n is not None), default=0.0)


def comparables(nombres: Sequence[Colonne]) -> bool:
    """Même unité (ou aucune connue pour aucune) et un rapport d'échelle borné, les séries
    entièrement nulles ignorées : sinon la plus petite mesure s'écrase sur l'axe."""
    if len({c.unite for c in nombres}) > 1:
        return False
    grands = [g for g in map(_plus_grand, nombres) if g > 0]
    return not grands or max(grands) <= config.RAPPORT_ECHELLE_MAX * min(grands)


def empilable(nombre: Colonne) -> bool:
    """On n'empile ni une valeur négative ni un taux (mesure non additive au contrat)."""
    negatif = any((n := _nombre(c)) is not None and n < 0 for c in nombre.cellules if c.strip())
    return nombre.empilable and not negatif


def _somme(colonne: Colonne) -> float | None:
    """La somme d'une colonne de nombres, `None` dès qu'une cellule n'en est pas un."""
    nombres = [_nombre(c) for c in colonne.cellules]
    return None if any(n is None for n in nombres) else sum(n or 0.0 for n in nombres)


def _cascade(a: Analyse, dimension: Colonne | None, contribution: Colonne) -> list[Colonne]:
    """Les colonnes d'une cascade (contribution d'abord, comme `contributions`, puis les deux
    totaux, que le masquage du moment doit couvrir), ou `[]` quand la décomposition
    n'est pas celle d'une mesure additive dont les contributions somment à l'écart."""
    par_nom = {c.nom: c for c in a.colonnes}
    if dimension is None or any(n in par_nom for n in COLONNES_EFFETS):
        return []
    if not all(n in par_nom for n in COLONNES_TOTAUX):
        return []
    totaux = [par_nom[n] for n in COLONNES_TOTAUX]
    debut, fin, ecart = _somme(totaux[0]), _somme(totaux[1]), _somme(contribution)
    if debut is None or fin is None or ecart is None:
        return []
    tolere = config.TOLERANCE_CASCADE * max(abs(debut), abs(fin))
    return [contribution, *totaux] if abs(ecart - (fin - debut)) <= tolere else []


def _decomposition(a: Analyse) -> Regle:
    # `decomposition.py` met la dimension en première colonne, même quand elle est numérique.
    premiere = a.colonnes[0]
    dimension = premiere if premiere.nom != COLONNE_CONTRIBUTION else None
    contribution = next(c for c in a.colonnes if c.nom == COLONNE_CONTRIBUTION)
    # Comme aux autres rangs : une modalité réelle `autres` et la ligne de reste feraient deux
    # barres de même clé, dont une seule serait dessinée.
    if dimension is not None and not _uniques(dimension):
        return SEULEMENT_TABLEAU
    cascade = _cascade(a, dimension, contribution)
    if cascade:
        candidates = ["cascade", "contributions", TABLEAU]
        return Regle(candidates, dimension, [contribution], variantes={"cascade": cascade})
    return Regle(["contributions", TABLEAU], dimension, [contribution])


def est_objectif(nom: str) -> bool:
    """Un mot du nom (`objectif_ca` : `objectif`, `ca`) est un mot de `MOTS_OBJECTIF`."""
    return not mots_du_nom(nom).isdisjoint(normaliser(m) for m in config.MOTS_OBJECTIF)


def _realise_et_objectif(nombres: list[Colonne]) -> tuple[Colonne, Colonne] | None:
    """`(réalisé, objectif)` : deux nombres comparables dont un seul est un objectif."""
    if len(nombres) != 2 or not comparables(nombres):
        return None
    objectifs = [c for c in nombres if est_objectif(c.nom)]
    if len(objectifs) != 1:
        return None
    (objectif,) = objectifs
    return next(c for c in nombres if c is not objectif), objectif


def _realise_objectif(texte: Colonne | None, nombres: list[Colonne], lignes: int) -> Regle | None:
    """Rang de la spec 57, avant le rang 9 (et avant le rang 4 pour une seule ligne)."""
    paire = _realise_et_objectif(nombres)
    if paire is None:
        return None
    groupees = ["barres_groupees"] if 2 <= lignes <= config.MAX_CATEGORIES_GROUPEES else []
    candidates = ["realise_objectif", *groupees, TABLEAU]
    return Regle(candidates, texte, list(paire), objectif=paire[1])


def _barres_courbe(categorie: Colonne, nombres: list[Colonne]) -> Regle:
    """Deux mesures sur deux axes : la mesure additive en barres, la non additive ou en `%` en
    courbe ; sans indice, la première colonne en barres."""
    en_courbe = [not c.empilable or (c.unite or "").strip() == "%" for c in nombres]
    ordre = nombres[::-1] if en_courbe == [True, False] else nombres
    return Regle(["barres_courbe", TABLEAU], categorie, list(ordre))


def _une_ligne(nombres: list[Colonne], autres: list[Colonne]) -> Regle:
    if len(nombres) == 1 and len(autres) <= 1:  # un texte éventuel sert de libellé
        return Regle(["chiffre_cle"], autres[0] if autres else None, nombres)
    objectif = None if autres else _realise_objectif(None, nombres, 1)
    if objectif is not None:
        return objectif
    # Spec 87 : une ligne de 2 à 4 mesures est une rangée de chiffres clés, même quand elle porte
    # sa période (une seule valeur, qui ne s'encode pas). Un texte (un nom) garde le tableau, pour
    # que le lecteur voie de qui parlent les chiffres.
    if 2 <= len(nombres) <= 4 and all(c.type == "date" for c in autres):
        return Regle(["rangee_kpi", TABLEAU], None, nombres)
    return SEULEMENT_TABLEAU


def _sans_trou(date: Colonne) -> bool:
    """Chaque période entre la première et la dernière est présente (après `points`). Pour des
    dates en jours, elles doivent être consécutives (pas de week-end ni de pas irrégulier)."""
    n = points(date)
    if n is None:
        return False
    remplies = [c.strip() for c in date.cellules if c.strip()]
    if date.forme == "jour":
        try:
            jours = sorted({datetime.date.fromisoformat(v).toordinal() for v in remplies})
        except ValueError:
            return False
        return bool(jours) and jours[-1] - jours[0] + 1 == len(jours)
    if date.forme == "semestre":
        rangs: set[int] = set()
        for v in remplies:
            trouve = re.fullmatch(r"(\d{4})-S([12])", v)
            if trouve is None:
                return False
            rangs.add(int(trouve[1]) * 2 + int(trouve[2]) - 1)
        return bool(rangs) and max(rangs) - min(rangs) + 1 == len(rangs)
    return n == len(set(remplies))


def _aire_possible(date: Colonne, nombres: Sequence[Colonne]) -> bool:
    """Spec 76 : une date sans trou et une à cinq mesures comparables et empilables, sans
    cellule vide, ni paire réalisé/objectif."""
    return (
        1 <= len(nombres) <= MAX_MESURES_COURBE
        and _sans_trou(date)
        and _realise_et_objectif(list(nombres)) is None
        and all(empilable(n) for n in nombres)
        and all(_nombre(c.strip()) is not None for n in nombres for c in n.cellules)
    )


def _aire_serie_possible(date: Colonne, texte: Colonne, nombre: Colonne) -> bool:
    """Spec 76 : série par modalité sans case vide, sur une date sans trou, mesure empilable."""
    if not (_sans_trou(date) and empilable(nombre)):
        return False
    dates = {c.strip() for c in date.cellules if c.strip()}
    modalites = {c.strip() for c in texte.cellules if c.strip()}
    if len(date.cellules) != len(dates) * len(modalites):
        return False
    return all(_nombre(c.strip()) is not None for c in nombre.cellules)


MOTS_NON_ADDITIFS_ANNEAU = frozenset(
    {
        "moyen",
        "moyenne",
        "avg",
        "average",
        "mean",
        "median",
        "taux",
        "ratio",
        "pct",
        "percent",
        "pourcent",
        "pourcentage",
        "part",
        "share",
        "unitaire",
        # Spec 113 : une erreur, un rapport, un indice ou une étendue ne se partage pas.
        *("rmse", "mae", "mape", "erreur", "biais", "auc", "indice", "rapport", "probabilite"),
        *("coefficient", "coef", "pente", "exposant", "correlation", "rho", "min", "max"),
    }
)


def _nom_non_additif(nom: str) -> bool:
    """Un nom qui évoque une moyenne, un taux, une part, un prix unitaire, une erreur ou un
    rapport."""
    return bool(mots_du_nom(nom) & MOTS_NON_ADDITIFS_ANNEAU)


def _anneau_possible(nombre: Colonne, modalites: Sequence[str]) -> bool:
    """Spec 76 : mesure additive au contrat (ou absente du contrat dont le nom n'évoque ni
    moyenne ni taux), valeurs positives ou nulles, au moins deux non nulles, 2 à
    `MAX_CATEGORIES` modalités, et pas de seconde « Autres » au-delà de six."""
    if nombre.au_contrat:
        if not nombre.additive:
            return False
    elif _nom_non_additif(nombre.nom):
        return False
    nombres = [_nombre(c.strip()) for c in nombre.cellules]
    if any(n is None or n < 0 for n in nombres):
        return False
    if sum(1 for n in nombres if n and n > 0) < 2:
        return False
    uniques = {normaliser(m).strip() for m in modalites}
    return not ("autres" in uniques and len(uniques) > 6)


def _candidats_un_texte(texte: Colonne, nombre: Colonne, lignes: int) -> list[str]:
    anneau = (
        ["anneau"]
        if 2 <= lignes <= config.MAX_CATEGORIES and _anneau_possible(nombre, texte.cellules)
        else []
    )
    return ["barres", "barres_classees", *anneau, TABLEAU]


def _serie_temporelle(date: Colonne, nombres: list[Colonne]) -> Regle:
    """Rangs 5 et 6 : une date, un à cinq nombres."""
    n = points(date)
    if n is None or not _uniques(date):
        return SEULEMENT_TABLEAU
    if len(nombres) == 1:
        barres = ["barres"] if n <= config.MAX_POINTS_BARRES else []
        aire = ["aire"] if _aire_possible(date, nombres) else []
        tendance = ["kpi_tendance"] if n >= MIN_POINTS_TENDANCE else []
        return Regle(["courbe", *barres, *aire, *tendance, TABLEAU], date, nombres)
    if 2 <= len(nombres) <= 5 and comparables(nombres):
        aire = ["aire"] if _aire_possible(date, nombres) else []
        return Regle(["courbe", *aire, TABLEAU], date, nombres)
    if len(nombres) == 2:  # spec 57 : deux mesures qui ne partagent pas un axe
        return _barres_courbe(date, nombres)
    return SEULEMENT_TABLEAU


def _serie_par_modalite(date: Colonne, texte: Colonne, nombre: Colonne) -> Regle:
    """Rang 7 : une date, un texte de 2 à `MAX_SERIES` modalités, un nombre."""
    dates = {c.strip() for c in date.cellules if c.strip()}
    if not (2 <= _modalites(texte) <= config.MAX_SERIES and len(dates) >= 2):
        return SEULEMENT_TABLEAU
    if points(date) is None or not _uniques(date, texte):
        return SEULEMENT_TABLEAU
    empilees = ["barres_empilees"] if empilable(nombre) else []
    aire = ["aire"] if _aire_serie_possible(date, texte, nombre) else []
    return Regle(["courbe", *empilees, *aire, TABLEAU], date, [nombre], texte)


def _serie_numerique(axe: Colonne, textes: list[Colonne], nombres: list[Colonne]) -> Regle:
    """Spec 113 : un axe numérique, et une à cinq mesures comparables ou une mesure par modalité."""
    candidates = [*COMPOSITIONS_COURBE, TABLEAU]
    if textes:
        seule = len(nombres) == 1
        return Regle(candidates, axe, nombres, textes[0]) if seule else SEULEMENT_TABLEAU
    if 1 <= len(nombres) <= MAX_MESURES_COURBE and comparables(nombres):
        return Regle(candidates, axe, nombres)
    return SEULEMENT_TABLEAU


def _part(colonne: Colonne) -> bool:
    """Spec 76 : un nombre positif ou nul, d'unité `%` ou sans unité, dont la somme vaut 100
    (à 0,5 près) ou 1 (à 0,005 près). Mesuré sur le tableau, jamais deviné sur le nom."""
    if colonne.type != "nombre" or (colonne.unite or "").strip() not in ("", "%"):
        return False
    nombres = [_nombre(c.strip()) for c in colonne.cellules]
    if any(n is None or n < 0 for n in nombres):
        return False
    somme = sum(n or 0.0 for n in nombres)
    return abs(somme - 100) <= 0.5 + 1e-9 or abs(somme - 1) <= 0.005 + 1e-9


def _par_categorie(texte: Colonne, nombres: list[Colonne], lignes: int) -> Regle:
    """Rangs 8 et 9 : un texte, un à quatre nombres (et rang 8 bis : une part devient une
    étiquette)."""
    if not _uniques(texte):
        return SEULEMENT_TABLEAU
    if len(nombres) == 2:
        parts = [c for c in nombres if _part(c)]
        if len(parts) == 1 and 2 <= lignes <= config.MAX_CATEGORIES:
            mesure = next(c for c in nombres if c is not parts[0])
            return Regle(
                _candidats_un_texte(texte, mesure, lignes),
                texte,
                [mesure],
                etiquette=parts[0],
            )
    if len(nombres) == 1 and 2 <= lignes <= config.MAX_CATEGORIES:
        return Regle(_candidats_un_texte(texte, nombres[0], lignes), texte, nombres)
    objectif = _realise_objectif(texte, nombres, lignes)
    if objectif is not None and 2 <= lignes <= config.MAX_CATEGORIES:
        return objectif
    groupees = 2 <= lignes <= config.MAX_CATEGORIES_GROUPEES
    if 2 <= len(nombres) <= 4 and groupees and comparables(nombres):
        return Regle(["barres_groupees", TABLEAU], texte, nombres)
    if len(nombres) == 2 and groupees:  # spec 57 : deux mesures qui ne partagent pas un axe
        return _barres_courbe(texte, nombres)
    return SEULEMENT_TABLEAU


def _deux_textes(premier: Colonne, second: Colonne, nombre: Colonne) -> Regle:
    """Rang 10 : catégorie (premier texte) et série (second), un nombre."""
    if not (
        2 <= _modalites(premier) <= config.MAX_CATEGORIES_GROUPEES
        and 2 <= _modalites(second) <= config.MAX_SERIES
        and _uniques(premier, second)
    ):
        return SEULEMENT_TABLEAU
    empilees = ["barres_empilees"] if empilable(nombre) else []
    return Regle(["barres_groupees", *empilees, TABLEAU], premier, [nombre], second)


def _mesures_retenues(
    nombres: list[Colonne], mesure: str | None, reprises: Sequence[str] | None = None
) -> list[Colonne]:
    """Spec 63 : les mesures à dessiner quand toutes ne tiennent pas sur un graphique. Celles
    dont le nom partage le plus de mots avec `mesure`, mots vides exclus (« CA » retient
    `ca_eur`, « CA et marge » retient `ca_eur` et `marge_eur`, « Taux de marge » retient
    `taux_marge_pct` et non `marge_eur`), sinon la première. Spec 86 : la première est la
    colonne au nom exact, sinon celle dont un mot vient le plus tôt dans `mesure` (« Part du CA »
    retient `part` avant `ca`), sinon la première de l'analyse. Parmi elles, seules celles qui
    partagent un axe avec la première restent (`taux_marge_pct` ne rejoint pas des euros).
    `reprises` : les colonnes dessinées par la version d'origine (rejeu, édition). Tant qu'elles
    existent, elles restent : modifier le libellé de la mesure ne change pas le graphique."""
    par_nom = {c.nom: c for c in nombres}
    if reprises and all(nom in par_nom for nom in reprises):
        return [par_nom[nom] for nom in reprises]
    cherches = mots_du_nom(mesure or "") - MOTS_VIDES_MESURE
    communs = {c.nom: len(mots_du_nom(c.nom) & cherches) for c in nombres}
    meilleur = max(communs.values(), default=0)
    nommees = [c for c in nombres if meilleur and communs[c.nom] == meilleur]
    ordre = [m for m in re.split(r"[^a-z0-9]+", normaliser(mesure or "")) if m in cherches]

    def rang(c: Colonne) -> tuple[bool, int]:
        exact = normaliser(mesure or "").strip() == normaliser(c.nom).strip()
        positions = [ordre.index(m) for m in mots_du_nom(c.nom) if m in ordre]
        return not exact, min(positions, default=len(ordre))

    nommees.sort(key=rang)  # tri stable : à égalité, l'ordre de l'analyse
    retenues: list[Colonne] = []
    for colonne in nommees or nombres[:1]:
        if len(retenues) < MAX_MESURES_COURBE and comparables([*retenues, colonne]):
            retenues.append(colonne)
    return retenues


def mesure_colonne(a: Analyse, mesure: str | None) -> Colonne | None:
    """La mesure retenue pour un chiffre héros. Une mesure demandée est cherchée parmi toutes
    les colonnes `nombre`, puis refusée si elle est sensible ou masquée ; sans demande, la
    première mesure lisible est prise. Jamais de remplacement silencieux. Un rôle (spec 113) ne
    compte pas pour une mesure demandée, sauf à égalité : « température » est la moyenne avant le
    minimum."""
    nombres = mesures_de(a)
    if mesure:
        nombres += [c for c in a.colonnes if c.type == "nombre" and c.role is not None]
    if not nombres:
        return None
    if mesure:
        cherches = mots_du_nom(mesure) - MOTS_VIDES_MESURE
        if cherches:
            scores = [len(mots_du_nom(c.nom) & cherches) for c in nombres]
            if max(scores, default=0) == 0:
                return None
        retenues = _mesures_retenues(nombres, mesure)
        colonne = retenues[0] if retenues else nombres[0]
        if colonne.sensible or colonne.nom in a.masquees:
            return None
        return colonne
    lisibles = [c for c in nombres if not c.sensible and c.nom not in a.masquees]
    return lisibles[0] if lisibles else None


def heros_possible(a: Analyse, mesure: str | None) -> bool:
    """Spec 78 : une seule ligne par période, aucune colonne texte, une mesure lisible."""
    if a.verrouillee or a.lignes < 1:
        return False
    if any(c.type == "texte" for c in a.colonnes):
        return False
    dates = [c for c in a.colonnes if c.type == "date"]
    if len(dates) > 1:
        return False
    if dates:
        if dates[0].sensible or dates[0].nom in a.masquees:
            return False
        periodes = [str(v).strip() for v in dates[0].cellules]
        if any(not v for v in periodes) or len(set(periodes)) != len(periodes):
            return False
    elif a.lignes != 1:
        return False
    return mesure_colonne(a, mesure) is not None


def _une_mesure(
    a: Analyse, mesure: str | None, reprises: Sequence[str] | None = None
) -> Regle | None:
    """Spec 63, amendée par la 76 : une période ou une catégorie, et des mesures qui ne partagent
    pas un graphique. Les compositions de la mesure retenue viennent en tête, `tableau` en
    dernier."""
    nombres = mesures_de(a)
    textes, dates = _dimensions(a)
    if a.lignes < 2 or len(nombres) < 2 or any(_date_incomplete(c) for c in a.colonnes):
        return None
    retenues = _mesures_retenues(nombres, mesure, reprises)
    axe = _axe_de(a)
    if axe is not None:
        r = _serie_numerique(axe, textes, retenues)
    elif len(dates) == 1 and not textes:
        r = _serie_temporelle(dates[0], retenues)
    elif not dates and len(textes) == 1:
        r = _par_categorie(textes[0], retenues, a.lignes)
    else:
        return None
    graphiques = [c for c in r.candidates if c != TABLEAU]
    if not graphiques and len(retenues) > 1:
        # Plusieurs mesures nommées qui ne tiennent pas non plus (trop de catégories pour des
        # barres groupées) : la première seule.
        return _une_mesure(a, mesure, [retenues[0].nom])
    if not graphiques:
        return None
    return replace(r, candidates=[*graphiques, TABLEAU])


def regle_de_la_forme(
    a: Analyse,
    r: Regle,
    forme: str,
    mesure: str | None = None,
    reprises: Sequence[str] | None = None,
) -> tuple[Regle, list[str]] | None:
    """Spec 85 : une forme nommée par l'utilisateur est retenue si les données le permettent.
    Pour une forme à une mesure que l'analyse entière n'ouvre pas, la règle de l'analyse réduite
    à la mesure de la diapositive (spec 86 : `mesure`, sinon la première ; `reprises` au rejeu) ;
    une part ou un taux devient l'étiquette d'une forme qui en porte une, les autres mesures sont
    omises. Une catégorie unique par ligne porte les autres textes (la région de chaque ville) :
    ce sont des attributs, pas des dimensions. Rend `(règle, mesures omises)`, ou `None` quand
    `r` ouvre déjà la forme, ou que la forme ne tient pas même réduite. Les candidates rendues
    sont celles de `r` et, en plus, celles de l'analyse réduite : une édition garde accès aux
    compositions de l'analyse entière.
    Jamais sur une analyse verrouillée, masquée, à colonne sensible ou une décomposition."""
    a = _nommees_en_mesures(a, mesure, reprises)
    nombres = mesures_de(a)
    if (
        not nombres
        or a.verrouillee
        or a.masquees
        or a.id.startswith(PREFIXE_DECOMPOSITION)
        or any(c.sensible for c in a.colonnes)
    ):
        return None
    if forme in r.candidates:
        return None
    textes, dates = _dimensions(a)
    if not dates and len(textes) > 1:
        unique = next((t for t in textes if _uniques(t)), None)
        textes = [unique] if unique is not None else textes
    reprises = reprises or _estimation_par_defaut(a, mesure)
    retenues = _mesures_retenues(nombres, mesure, reprises)
    m = retenues[0] if retenues else nombres[0]
    gardees = [
        c for c in a.colonnes if c.role is not None or any(c is g for g in (*textes, *dates, m))
    ]
    reduite = regle(replace(a, colonnes=gardees))
    if forme not in reduite.candidates:
        return None
    autres = [c for c in nombres if c is not m]
    etiquette = reduite.etiquette
    if etiquette is None and forme in ETIQUETABLES:
        etiquette = next((c for c in autres if _part_ou_taux(c)), None)
    graphiques = [c for c in r.candidates if c != TABLEAU]
    graphiques += [c for c in reduite.candidates if c not in graphiques and c != TABLEAU]
    reduite = replace(reduite, etiquette=etiquette, candidates=[*graphiques, TABLEAU])
    return reduite, [c.nom for c in autres if c is not etiquette]


def _periodes(date: Colonne) -> set[str]:
    return {c.strip() for c in date.cellules if c.strip()}


def _pente(date: Colonne, texte: Colonne, nombre: Colonne, lignes: int) -> Extra | None:
    """Spec 77 : deux périodes exactement, chaque modalité présente aux deux."""
    modalites = _modalites(texte)
    if not (
        len(_periodes(date)) == 2
        and 2 <= modalites <= config.MAX_CATEGORIES_GROUPEES
        and _uniques(date, texte)
        and lignes == 2 * modalites
    ):
        return None
    return date, [nombre], texte


def _carte_chaleur(lignes_: Colonne, colonnes: Colonne, nombre: Colonne) -> Extra | None:
    """Spec 77 : deux dimensions aux couples uniques, `MAX_CATEGORIES` lignes et
    `MAX_CATEGORIES_GROUPEES` colonnes au plus."""
    if not (
        2 <= _modalites(lignes_) <= config.MAX_CATEGORIES
        and 2 <= _modalites(colonnes) <= config.MAX_CATEGORIES_GROUPEES
        and _uniques(lignes_, colonnes)
    ):
        return None
    return lignes_, [nombre], colonnes


def _petits_multiples(date: Colonne, texte: Colonne, nombre: Colonne) -> Extra | None:
    """Spec 77 : une date d'au moins `MIN_POINTS_TENDANCE` périodes, de 2 à `MAX_REPETITIONS`
    modalités."""
    if not (
        len(_periodes(date)) >= MIN_POINTS_TENDANCE
        and points(date) is not None
        and 2 <= _modalites(texte) <= config.MAX_REPETITIONS
        and _uniques(date, texte)
    ):
        return None
    return date, [nombre], texte


def _nuage(texte: Colonne, nombres: list[Colonne], lignes: int) -> Extra | None:
    """Spec 77 : un texte aux valeurs uniques, exactement deux mesures, `MIN_POINTS_NUAGE` lignes."""
    if len(nombres) != 2 or lignes < MIN_POINTS_NUAGE or not _uniques(texte):
        return None
    return texte, list(nombres), None


def _compositions_nouvelles(a: Analyse) -> dict[str, Extra]:
    """Spec 77 : les compositions nouvelles dont le contrat tient, dans l'ordre de
    `NOUVELLES_COMPOSITIONS`. Aucune pour une analyse verrouillée, masquée ou une décomposition."""
    nombres = mesures_de(a)
    textes, dates = _dimensions(a)
    if (
        a.verrouillee
        or a.masquees
        or a.id.startswith(PREFIXE_DECOMPOSITION)
        or a.lignes < 2
        or any(_date_incomplete(c) for c in a.colonnes)
    ):
        return {}
    trouvees: dict[str, Extra | None] = {}
    if len(dates) == 1 and len(textes) == 1 and len(nombres) == 1:
        date, texte, nombre = dates[0], textes[0], nombres[0]
        trouvees["pente"] = _pente(date, texte, nombre, a.lignes)
        trouvees["carte_chaleur"] = _carte_chaleur(date, texte, nombre)
        trouvees["petits_multiples"] = _petits_multiples(date, texte, nombre)
    elif not dates and len(textes) == 2 and len(nombres) == 1:
        trouvees["carte_chaleur"] = _carte_chaleur(textes[0], textes[1], nombres[0])
    elif not dates and len(textes) == 1:
        trouvees["nuage"] = _nuage(textes[0], nombres, a.lignes)
    return {nom: extra for nom in NOUVELLES_COMPOSITIONS if (extra := trouvees.get(nom))}


def regle(
    a: Analyse,
    mesure: str | None = None,
    reprises: Sequence[str] | None = None,
    forcer: bool = False,
) -> Regle:
    """La table des candidates, puis (spec 77) les compositions nouvelles dont le contrat tient,
    après toutes les autres (le défaut ne change pas). `forcer` (spec 89) : les `reprises` sont
    une mesure choisie par l'utilisateur, dessinée seule même si la règle complète la montre déjà
    avec d'autres. Spec 113 : `intervalles`, quand il est possible, passe en tête."""
    a = _nommees_en_mesures(a, mesure, reprises)
    intervalles = _intervalles(a, mesure, reprises)
    reprises = reprises or _estimation_par_defaut(a, mesure)
    base = _regle_de_base(a, mesure, reprises, forcer)
    nouvelles = _compositions_nouvelles(a)
    extras = dict(nouvelles)
    if intervalles is not None:
        extras[INTERVALLES] = intervalles
        sujet = reprises or designees(a, mesure)
        if sujet:
            base = replace(base, candidates=[INTERVALLES, *base.candidates])
        else:  # une fourchette de prix à côté du CA : possible, pas à sa place
            nouvelles = {**nouvelles, INTERVALLES: intervalles}
    elif not nouvelles:
        return base
    return replace(base, candidates=[*base.candidates, *nouvelles], extras=extras)


def _estimation_par_defaut(a: Analyse, mesure: str | None) -> list[str] | None:
    """Spec 113 : l'estimation des intervalles quand elle est le sujet de l'analyse, sans mesure
    désignée. Les autres formes la montrent alors, pas la première colonne (un numéro de ligne).
    Un intervalle de confiance l'est toujours ; un minimum et un maximum, seulement autour de la
    première mesure, rangs et effectifs mis à part."""
    intervalles = None if designees(a, mesure) else _intervalles(a, None, None)
    if intervalles is None:
        return None
    estimation = intervalles[1][0].nom
    premieres = [
        c.nom
        for c in mesures_de(a)
        if not roles.est_un_rang(c.nom) and not roles.est_un_effectif(c.nom)
    ]
    if roles.est_une_etendue(a.bornes[estimation][0]) and premieres[:1] != [estimation]:
        return None
    return [estimation]


def _intervalles(a: Analyse, mesure: str | None, reprises: Sequence[str] | None) -> Extra | None:
    """Spec 113 : une catégorie par ligne et une estimation qui a ses bornes : celle que la demande
    désigne, sinon la première. Rien si la demande désigne une mesure sans bornes."""
    textes, dates = _dimensions(a)
    estimations = [c for c in mesures_de(a) if c.nom in a.bornes]
    if (
        not estimations
        or dates
        or _axe_de(a) is not None
        or len(textes) != 1
        or not 2 <= a.lignes <= config.MAX_CATEGORIES
        or not _uniques(textes[0])
    ):
        return None
    voulues = {c.nom for c in _reprises_lisibles(a, reprises) or designees(a, mesure)}
    choisies = [c for c in estimations if not voulues or c.nom in voulues]
    return (textes[0], choisies[:1], None) if choisies else None


# Spec 85 : pour une forme demandée impossible, les compositions les plus proches, dans l'ordre.
PROCHES: dict[str, tuple[str, ...]] = {
    "anneau": ("barres_classees", "barres", "barres_empilees"),
    "barres_classees": ("barres", "anneau"),
    "barres": ("barres_classees", "barres_groupees", "courbe"),
    "barres_groupees": ("barres_empilees", "barres", "petits_multiples"),
    "barres_empilees": ("barres_groupees", "aire", "barres"),
    "courbe": ("aire", "kpi_tendance", "barres", "barres_courbe"),
    "aire": ("courbe", "barres_empilees", "barres"),
    "kpi_tendance": ("courbe", "chiffre_cle"),
    "chiffre_cle": ("rangee_kpi", "kpi_tendance"),
    "rangee_kpi": ("chiffre_cle", "barres"),
    "barres_courbe": ("barres_groupees", "courbe"),
    "cascade": ("contributions", "barres"),
    "contributions": ("cascade", "barres"),
    "realise_objectif": ("barres_groupees", "barres"),
    "pente": ("barres_groupees", "courbe"),
    "carte_chaleur": ("barres_groupees", "petits_multiples"),
    "petits_multiples": ("courbe", "barres_groupees"),
    "nuage": ("barres_courbe", "barres_groupees"),
    "escalier": ("courbe", "aire", "barres"),
    "intervalles": ("courbe", "barres_classees", "barres"),
}


def composition_proche(demandee: str, candidates: Sequence[str]) -> str:
    """Spec 85 : la candidate la plus proche d'une forme demandée impossible (`PROCHES`), sinon
    la première candidate (le défaut de la règle), `tableau` en dernier recours."""
    for proche in PROCHES.get(demandee, ()):
        if proche in candidates:
            return proche
    return candidates[0] if candidates else TABLEAU


def cellule_de_synthese(a: Analyse, titre: str, mesure: str | None) -> tuple[str, int] | None:
    """Spec 85 : `(colonne, ligne à partir de 1)` de l'encadré qu'une diapositive donne à la
    synthèse construite : la ligne mise en avant par son titre, sinon la plus grande valeur de
    la mesure dessinée. Jamais une colonne sensible ou masquée, ni une analyse verrouillée."""
    if a.verrouillee:
        return None
    a = _nommees_en_mesures(a, mesure)
    r = regle(a, mesure)
    lisibles = [
        c for c in r.valeurs if c.type == "nombre" and not c.sensible and c.nom not in a.masquees
    ]
    colonne = (mesure_colonne(a, mesure) if mesure else None) or (
        lisibles[0] if lisibles else mesure_colonne(a, None)
    )
    if colonne is None:
        return None
    valeurs = [_nombre(str(v)) for v in colonne.cellules]
    mise = mise_en_avant(titre, r.categorie, a)
    if mise is not None and r.categorie is not None:
        for i, modalite in enumerate(r.categorie.cellules):
            if modalite == mise and i < len(valeurs) and valeurs[i] is not None:
                return colonne.nom, i + 1
    rangs = [i for i, v in enumerate(valeurs) if v is not None]
    if not rangs:
        return None
    return colonne.nom, max(rangs, key=lambda i: valeurs[i] or 0.0) + 1


def compositions_une_mesure(a: Analyse) -> list[str]:
    """Spec 80 : les compositions qu'une analyse réduite à l'une de ses mesures ouvrirait et que
    l'analyse entière n'ouvre pas, dans l'ordre du glossaire, sans `tableau`. Rien pour une analyse
    verrouillée, masquée, une décomposition, ou qui n'a qu'une mesure."""
    nombres = mesures_de(a)
    if a.verrouillee or a.masquees or a.id.startswith(PREFIXE_DECOMPOSITION) or len(nombres) < 2:
        return []
    autres = [c for c in a.colonnes if c not in nombres]
    ouvertes: set[str] = set()
    for m in nombres:
        ouvertes.update(regle(replace(a, colonnes=[*autres, m])).candidates)
    deja = set(regle(a).candidates)
    return [c for c in COMPOSITIONS if c in ouvertes and c not in deja and c != TABLEAU]


def _nombres_lisibles(a: Analyse) -> list[Colonne]:
    """Les nombres ni sensibles ni masqués, avec ou sans rôle, dans l'ordre de l'analyse."""
    return [
        c for c in a.colonnes if c.type == "nombre" and not c.sensible and c.nom not in a.masquees
    ]


def _lisibles(a: Analyse) -> list[Colonne]:
    """Les mesures ni sensibles ni masquées, dans l'ordre de l'analyse."""
    return [c for c in _nombres_lisibles(a) if c.role is None]


def _part_ou_taux(colonne: Colonne) -> bool:
    """Spec 86 : une part (spec 76) ou une colonne en `%`."""
    return _part(colonne) or (colonne.unite or "").strip() == "%"


def designees(a: Analyse, mesure: str | None) -> list[Colonne]:
    """Spec 86 : les colonnes lisibles que `mesure` désigne (`_mesures_retenues`), la première
    en tête ; vide quand `mesure` ne partage aucun mot avec elles (libellé libre)."""
    lisibles = _lisibles(a)
    cherches = mots_du_nom(mesure or "") - MOTS_VIDES_MESURE
    if not cherches or not any(mots_du_nom(c.nom) & cherches for c in lisibles):
        return []
    return _mesures_retenues(lisibles, mesure)


def _reprises_lisibles(a: Analyse, reprises: Sequence[str] | None) -> list[Colonne]:
    """Les colonnes reprises d'une version d'origine, si toutes sont encore lisibles."""
    par_nom = {c.nom: c for c in _lisibles(a)}
    if not reprises or not all(nom in par_nom for nom in reprises):
        return []
    return [par_nom[nom] for nom in reprises]


def _avec_etiquette(a: Analyse, r: Regle) -> Regle:
    """Spec 86 : une seule mesure dessinée par catégorie texte, sans série ni étiquette : la
    première part ou le premier taux des autres mesures lisibles en devient l'étiquette."""
    if r.serie is not None or r.etiquette is not None or len(r.valeurs) != 1:
        return r
    if r.categorie is None or r.categorie.type != "texte":
        return r
    autres = [c for c in _lisibles(a) if c is not r.valeurs[0] and _part_ou_taux(c)]
    return replace(r, etiquette=autres[0]) if autres else r


def _etiquette_du_montant(
    a: Analyse, complete: Regle, mesure: str | None, r: Regle
) -> Regle | None:
    """Spec 86, règle 1 : une part ou un taux dessiné seul (désigné par `mesure`, repris au rejeu
    ou à l'édition) a pour étiquette la mesure que la règle dessinerait sans désignation, quand
    elle est seule. Le rejeu d'une version où le titre a fait dessiner la part retrouve ainsi le
    montant en étiquette. `None` si la règle ne s'applique pas."""
    if r.serie is not None or r.etiquette is not None or len(r.valeurs) != 1:
        return None
    if r.categorie is None or r.categorie.type != "texte" or not _part_ou_taux(r.valeurs[0]):
        return None
    defaut = complete if complete.candidates != [TABLEAU] else _une_mesure(a, None)
    if defaut is None or len(defaut.valeurs) != 1 or defaut.serie is not None:
        return None
    d = defaut.valeurs[0]
    if d is r.valeurs[0] or d not in _lisibles(a) or _part_ou_taux(d):
        return None
    return replace(r, etiquette=d)


def _regle_de_base(
    a: Analyse,
    mesure: str | None = None,
    reprises: Sequence[str] | None = None,
    forcer: bool = False,
) -> Regle:
    """La première règle qui s'applique gagne. Spec 86 : les colonnes que `mesure` (le nom court
    donné par la diapositive) désigne, ou les `reprises` (colonnes dessinées par la version
    d'origine), sont dessinées, que l'analyse entière se dessine ou non ; une part ou un taux
    devient alors l'étiquette d'une mesure désignée seule. Sans désignation, `mesure` et
    `reprises` ne servent que si l'analyse entière ne se dessine qu'en tableau."""
    complete = _regle_complete(a)
    if a.verrouillee or a.masquees or a.id.startswith(PREFIXE_DECOMPOSITION):
        return complete
    par_mesure = designees(a, mesure)
    voulues = _reprises_lisibles(a, reprises) or par_mesure
    if voulues:
        dessinees = {c.nom for c in complete.valeurs}
        if complete.objectif is not None:
            dessinees.add(complete.objectif.nom)
        deja = complete.candidates != [TABLEAU] and all(c.nom in dessinees for c in voulues)
        if deja and not (forcer and len(complete.valeurs) > len(voulues)):
            return complete
        r = _une_mesure(a, mesure, [c.nom for c in voulues])
        if r is None:
            return complete
        return _etiquette_du_montant(a, complete, mesure, r) or (
            _avec_etiquette(a, r) if par_mesure else r
        )
    if complete.candidates != [TABLEAU]:
        return complete
    return _une_mesure(a, mesure, reprises) or complete


def _regle_complete(a: Analyse) -> Regle:
    if a.verrouillee or a.masquees:
        return SEULEMENT_TABLEAU
    noms = [c.nom for c in a.colonnes]
    if a.id.startswith(PREFIXE_DECOMPOSITION) and COLONNE_CONTRIBUTION in noms:
        return _decomposition(a)
    nombres = mesures_de(a)
    textes, dates = _dimensions(a)
    if a.lignes == 1:
        return _une_ligne(nombres, textes + dates)
    if a.lignes < 2 or any(_date_incomplete(c) for c in a.colonnes):
        return SEULEMENT_TABLEAU
    axe = _axe_de(a)
    if axe is not None:
        return _serie_numerique(axe, textes, nombres)
    if len(dates) == 1 and not textes and nombres:
        return _serie_temporelle(dates[0], nombres)
    if len(dates) == 1 and len(textes) == 1 and len(nombres) == 1:
        return _serie_par_modalite(dates[0], textes[0], nombres[0])
    if not dates and len(textes) == 1 and nombres:
        return _par_categorie(textes[0], nombres, a.lignes)
    if not dates and len(textes) == 2 and len(nombres) == 1:
        return _deux_textes(textes[0], textes[1], nombres[0])
    return SEULEMENT_TABLEAU


# --- Transformations (spec 77) -------------------------------------------------------------------

TRANSFORMATION_CONTRATS = "__transformation__"


@dataclass(frozen=True)
class Vue:
    """Une analyse transformée : sa table, les contrats augmentés des colonnes produites, et les
    colonnes que la règle de graphique lit (`dessin`)."""

    transformation: str
    colonnes: list[str]
    lignes: list[list[str]]
    contrats: dict[str, Any]
    dessin: list[str]
    source: str
    produite: str | None


def _mesure_transformee(a: Analyse, mesure: str | None, source: str | None) -> Colonne | None:
    """La mesure que la spec 63 retient (nommée par `mesure`, sinon la première), ou `source` : la
    colonne déjà choisie à la résolution."""
    nombres = mesures_de(a)
    if source is not None:
        return next((c for c in nombres if c.nom == source), None)
    retenues = _mesures_retenues(nombres, mesure, None)
    return retenues[0] if retenues else None


def _exigence(a: Analyse, transformation: str, m: Colonne | None) -> str | None:
    """Le texte de ce que la transformation demande et que l'analyse n'a pas, sans nom de colonne
    ni valeur, ou `None` quand l'analyse convient (les exigences de valeurs sont vérifiées par
    la fonction pure)."""
    nombres = mesures_de(a)
    textes, dates = _dimensions(a)
    if m is None:
        return "demande une mesure"
    if transformation == transformations.TOP_N:
        if not m.empilable:
            return "demande une mesure additive"
        if len(textes) != 1 or dates:
            return "demande une dimension texte et aucune date"
    elif transformation == transformations.PART_DU_TOTAL:
        if not m.empilable:
            return "demande une mesure additive"
    elif transformation == transformations.PIVOT:
        if len(nombres) != 1 or len(dates) + len(textes) != 2 or len(dates) > 1 or not textes:
            return "demande deux dimensions et une mesure"
        if not _uniques(*dates, *textes):
            return "demande des couples de dimensions uniques"
    elif transformation in (transformations.BASE_100, transformations.CUMUL):
        if len(dates) != 1 or len(textes) > 1:
            return "demande une date et au plus une dimension texte"
        if transformation == transformations.CUMUL and not m.empilable:
            return "demande une mesure additive"
    return None


def _entree_produite(
    nom: str, source: Colonne, transformation: str, contrats: Mapping[str, Any]
) -> dict[str, Any]:
    """L'entrée de contrat de la colonne produite : l'additivité de sa source, l'unité de sa
    source (« % » pour une part, aucune pour une base 100)."""
    entree: dict[str, Any] = {"nom": nom, "role": "mesure", "sensible": False}
    for origine in _entrees_contrat(contrats, source.nom):
        for cle in ("agregation", "additivite", "non_additive_sur"):
            if cle in origine:
                entree[cle] = origine[cle]
        break
    else:
        entree["additivite"] = "additive"  # source hors contrat : traitée comme additive
    if transformation == transformations.PART_DU_TOTAL:
        entree["unite"] = "%"
    elif transformation == transformations.CUMUL and source.unite:
        entree["unite"] = source.unite
    return entree


def transformer(
    a: Analyse,
    table: Table,
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    transformation: str,
    n: int | None = None,
    mesure: str | None = None,
    source: str | None = None,
    regles: Masquage | None = None,
) -> Vue | str:
    """La table de `a` transformée, ou le texte de l'exigence non tenue. Appelée à la résolution
    (`mesure` : le nom court de la diapositive) et à la lecture (`source` : la colonne retenue à la
    résolution). `a` est l'analyse de `table` ; elle ne doit être ni verrouillée ni masquée."""
    if a.id.startswith(PREFIXE_DECOMPOSITION):
        return "n'est pas possible sur une décomposition"
    # Une colonne sensible au contrat (même agrégée) ne se transforme pas : échec fermé.
    if a.verrouillee or a.masquees or any(c.sensible for c in a.colonnes):
        return "n'est pas possible sur une analyse verrouillée ou masquée"
    if any(_date_incomplete(c) for c in a.colonnes):
        return "demande une période sur chaque ligne"
    a = _nommees_en_mesures(a, mesure, [source] if source else None)
    m = _mesure_transformee(a, mesure, source)
    manque = _exigence(a, transformation, m)
    if manque is not None or m is None:
        return manque or "demande une mesure"
    noms = [c.nom for c in a.colonnes]
    lignes = [[str(c) for c in ligne] for ligne in table[1]]
    # Spec 85 : les mêmes dimensions que `_exigence` (une colonne constante n'en est pas une).
    textes, dates = _dimensions(a)
    dimensions = [c.nom for c in a.colonnes if any(c is d for d in (*textes, *dates))]
    produite = None
    if transformation in transformations.SUFFIXES:
        produite = transformations.nom_libre(m.nom + transformations.SUFFIXES[transformation], noms)
    if transformation == transformations.TOP_N:
        additives = [c.nom for c in a.colonnes if c.type == "nombre" and c.empilable]
        resultat = transformations.top_n(
            noms,
            lignes,
            textes[0].nom,
            m.nom,
            n if isinstance(n, int) and not isinstance(n, bool) else transformations.N_DEFAUT,
            additives,
        )
    elif transformation == transformations.PART_DU_TOTAL:
        resultat = transformations.part_du_total(
            noms,
            lignes,
            m.nom,
            str(produite),
            dates[0].nom if dates else None,
            textes[0].nom if textes else None,
            dimensions,
        )
    elif transformation == transformations.PIVOT:
        if dates:
            premiere, seconde = dates[0].nom, textes[0].nom
        elif _modalites(textes[0]) < _modalites(textes[1]):
            premiere, seconde = textes[1].nom, textes[0].nom
        else:
            premiere, seconde = textes[0].nom, textes[1].nom
        resultat = transformations.pivot(noms, lignes, premiere, seconde, m.nom)
    elif transformation == transformations.BASE_100:
        resultat = transformations.base_100(
            noms,
            lignes,
            dates[0].nom,
            textes[0].nom if textes else None,
            m.nom,
            str(produite),
            dimensions,
        )
    else:
        resultat = transformations.cumul(
            noms,
            lignes,
            dates[0].nom,
            textes[0].nom if textes else None,
            m.nom,
            str(produite),
            dimensions,
        )
    if isinstance(resultat, str):
        return resultat
    augmentes = dict(contrats)
    if produite is not None:
        entree = _entree_produite(produite, m, transformation, contrats)
        forme = transformations.LIBELLES[transformation]
        entree["libelle"] = forme.format(libelle_lu(m.nom, contrats, metriques, regles))
        augmentes[TRANSFORMATION_CONTRATS] = {"colonnes": [entree], "cle": []}
    return Vue(
        transformation,
        resultat.colonnes,
        resultat.lignes,
        augmentes,
        resultat.dessin,
        m.nom,
        resultat.produite,
    )


def transformations_possibles(
    a: Analyse,
    table: Table,
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    mesure: str | None = None,
) -> list[str]:
    """Les transformations que cette analyse accepte (`n` par défaut), dans l'ordre de la spec."""
    return [
        t
        for t in transformations.TRANSFORMATIONS
        if not isinstance(transformer(a, table, contrats, metriques, t, None, mesure), str)
    ]


def _analyse_vue(
    id_analyse: str,
    vue: Vue,
    metriques: Sequence[Mapping[str, Any]],
    regles: Masquage,
) -> tuple[Analyse, Analyse]:
    """`(analyse complète, analyse lue par la règle)` d'une table transformée : la règle ne voit
    que les dimensions et la colonne produite (la mesure d'origine devient une étiquette). Une
    transformation change l'échelle : ni borne ni repère (spec 113)."""
    complete = analyse(id_analyse, (vue.colonnes, vue.lignes), vue.contrats, metriques, regles)
    complete = _sans_roles(complete, [c.nom for c in complete.colonnes if c.role != roles.AXE])
    lue = replace(complete, colonnes=[c for c in complete.colonnes if c.nom in vue.dessin])
    return complete, lue


def _regle_vue(
    vue: Vue | None,
    complete: Analyse,
    lue: Analyse,
    mesure: str | None,
    reprises: Sequence[str] | None,
) -> Regle:
    r = regle(lue, mesure, reprises)
    if vue is None or vue.produite is None:
        return r
    # La colonne produite est dessinée, la mesure d'origine l'étiquette (spec 76), sauf en séries.
    produite = next((c for c in complete.colonnes if c.nom == vue.produite), None)
    origine = next((c for c in complete.colonnes if c.nom == vue.source), None)
    if produite is not None and origine is not None and r.serie is None and r.valeurs == [produite]:
        return replace(r, etiquette=origine)
    return r


def modalites(table: Table, colonne: str) -> list[str]:
    """Les modalités d'une colonne, dans l'ordre de première apparition du CSV figé."""
    noms = list(table[0])
    if colonne not in noms:
        return []
    k = noms.index(colonne)
    return list(dict.fromkeys(_cellule(ligne, k) for ligne in table[1]))


def sous_table(table: Table, colonne: str, modalite: str) -> Table:
    """Les seules lignes de `modalite`, la colonne retirée."""
    noms = list(table[0])
    k = noms.index(colonne)
    gardees = [j for j in range(len(noms)) if j != k]
    lignes = [
        [_cellule(ligne, j) for j in gardees]
        for ligne in table[1]
        if _cellule(ligne, k) == modalite
    ]
    return [noms[j] for j in gardees], lignes


def colonne_repetable(a: Analyse, colonne: str) -> bool:
    """Une colonne texte, ni sensible ni masquée, d'une analyse ni verrouillée ni masquée."""
    c = next((c for c in a.colonnes if c.nom == colonne), None)
    return (
        c is not None
        and c.type == "texte"
        and not c.sensible
        and colonne not in a.masquees
        and not a.verrouillee
        and not a.id.startswith(PREFIXE_DECOMPOSITION)
    )


# --- Choix, encodage, mise en avant --------------------------------------------------------------


def choisir(
    chemin: str,
    candidates: Sequence[str],
    demandee: str | None,
    compositions: Mapping[str, str],
    origines: Mapping[str, str],
) -> tuple[str, str, bool]:
    """`(composition, choisie_par, avertir)`. Priorité : composition imposée encore candidate,
    puis composition demandée par le modèle, puis défaut. `avertir` : une composition demandée
    (demande du modèle ou du rejeu) n'est plus candidate."""
    imposee = compositions.get(chemin)
    if imposee is not None:
        if imposee in candidates:
            origine = origines.get(chemin)
            return str(imposee), origine if origine in ORIGINES else "utilisateur", False
        return candidates[0], "regle", True
    if demandee is not None:
        if demandee in candidates:
            return demandee, "modele", False
        return candidates[0], "regle", True
    return candidates[0], "regle", False


def encodage(a: Analyse, r: Regle, composition: str) -> dict[str, Any]:
    if composition == TABLEAU:
        categorie, colonnes, serie = None, a.colonnes, None
    elif composition in r.extras:
        categorie, colonnes, serie = r.extras[composition]
    else:
        categorie, colonnes, serie = r.categorie, r.variantes.get(composition, r.valeurs), r.serie
    sortie: dict[str, Any] = {
        "categorie": categorie.nom if categorie else None,
        "valeurs": [c.nom for c in colonnes],
        "serie": serie.nom if serie else None,
        "unites": {c.nom: c.unite for c in colonnes},
    }
    if composition == "realise_objectif" and r.objectif is not None:
        sortie["objectif"] = r.objectif.nom
    if composition != TABLEAU and r.etiquette is not None:
        sortie["etiquette"] = r.etiquette.nom
        sortie["unites"] = {**sortie["unites"], r.etiquette.nom: r.etiquette.unite}
    # Spec 113 : les bornes de ce qui est dessiné, et les repères.
    if composition in COMPOSITIONS_BORNES:
        bornes = {c.nom: list(a.bornes[c.nom]) for c in colonnes if c.nom in a.bornes}
        if bornes:
            sortie["bornes"] = bornes
    if composition in COMPOSITIONS_REPERES:
        reperes = _reperes_dessines(a, colonnes, composition)
        if reperes:
            sortie["reperes"] = reperes[:1] if composition == INTERVALLES else reperes
        axes = _axes_de_la_diagonale(categorie, colonnes, serie, composition)
        if axes is not None and (libelle_ := roles.diagonale(*axes)) is not None:
            sortie["diagonale"] = libelle_
    return sortie


def _reperes_dessines(a: Analyse, colonnes: Sequence[Colonne], composition: str) -> list[str]:
    """Spec 113 : les repères qui se lisent sur l'axe des mesures dessinées. Sur un nuage, la ligne
    est horizontale : ni l'échelle, ni le nom de l'abscisse (`limite_vibration` d'une vibration)."""
    reperes = [c for c in a.colonnes if c.role == roles.REPERE]
    if composition == "nuage":
        en_x = set(roles.mots(colonnes[0].nom))
        reperes = [c for c in reperes if not en_x & set(roles.mots(c.nom))]
        colonnes = colonnes[1:]
    return [c.nom for c in reperes if _repere_lisible(c, colonnes)]


def _axes_de_la_diagonale(
    categorie: Colonne | None, colonnes: Sequence[Colonne], serie: Colonne | None, composition: str
) -> tuple[str, str, str | None, str | None] | None:
    """Spec 113 : `(x, y, unité de x, unité de y)` d'un nuage, ou d'une courbe à axe numérique et une
    seule mesure ; `None` ailleurs."""
    if composition == "nuage" and len(colonnes) == 2:
        x, y = colonnes
    elif (
        composition in COMPOSITIONS_COURBE
        and categorie is not None
        and categorie.role == roles.AXE
        and len(colonnes) == 1
        and serie is None
    ):
        x, y = categorie, colonnes[0]
    else:
        return None
    return x.nom, y.nom, x.unite, y.unite


def mise_en_avant(titre: str, categorie: Colonne | None, a: Analyse) -> str | None:
    """La seule modalité de la catégorie que le titre cite (mots entiers, formes normalisées),
    telle qu'écrite dans les données ; `None` pour une colonne sensible ou masquée, et pour un axe
    numérique (« 12 patientes » ne cite pas le mois 12)."""
    if categorie is None or categorie.role == roles.AXE:
        return None
    if categorie.sensible or categorie.nom in a.masquees or a.verrouillee:
        return None
    mots = valeurs.mots_lus(titre)
    citees = [m for m in dict.fromkeys(categorie.cellules) if _citee(m, mots)]
    return citees[0] if len(citees) == 1 else None


def _citee(modalite: str, mots: Sequence[tuple[str, str]]) -> bool:
    """Une modalité de `COURTE` caractères au plus ne compte que telle qu'écrite, casse comprise
    (la région « Est » n'est pas citée par le verbe « est ») ; les autres, par forme normalisée."""
    if len(modalite.strip()) > COURTE:
        return valeurs.terme_cite(modalite, mots) is not None
    cherches = [m for m, _ in valeurs.mots_lus(modalite)]  # même découpage que le titre
    ecrits = [m for m, _ in mots]
    n = len(cherches)
    return n > 0 and any(ecrits[i : i + n] == cherches for i in range(len(ecrits) - n + 1))


# --- Structure du support ------------------------------------------------------------------------


@dataclass
class _Contexte:
    tables: Mapping[str, Table]
    contrats: Mapping[str, Any]
    metriques: Sequence[Mapping[str, Any]]
    regles: Masquage
    compositions: Mapping[str, str]
    origines: Mapping[str, str]
    avertissements: list[dict[str, Any]] = field(default_factory=list)
    # Spec 63 : colonnes dessinées par la version d'origine, par chemin de graphique.
    mesures: Mapping[str, Sequence[str]] = field(default_factory=dict)
    # Spec 78 : gabarits imposés par le rejeu ou Jev, par chemin de diapositive.
    gabarits: Mapping[str, str] = field(default_factory=dict)
    # Spec 89 : mise en avant choisie par l'utilisateur, par chemin de graphique (`None` : aucune).
    mises_en_avant: Mapping[str, str | None] = field(default_factory=dict)
    # Spec 89 : graphiques dont la mesure (`mesures`) est choisie par l'utilisateur.
    mesures_forcees: frozenset[str] = frozenset()


@dataclass
class _Vue:
    """Une table à résoudre : la table lue (une modalité d'une répétition, transformée ou non), son
    analyse complète, la règle et la transformation appliquée."""

    a: Analyse
    r: Regle
    vue: Vue | None
    # Spec 85 : mesures que la forme nommée par l'utilisateur ne dessine pas ; `_apres_dessin`
    # (spec 86) les nomme dans `MESURE_OMISE`.
    omises: tuple[str, ...] = ()


def _vue_du_graphique(
    chemin: str, id_analyse: str, table: Table, diapo: Mapping[str, Any], ctx: _Contexte
) -> _Vue:
    a = analyse(id_analyse, table, ctx.contrats, ctx.metriques, ctx.regles)
    mesure = diapo.get("mesure")
    mesure = mesure if isinstance(mesure, str) else None
    transformation = diapo.get("transformation")
    if not isinstance(transformation, str):
        reprises = ctx.mesures.get(chemin)
        a = _nommees_en_mesures(a, mesure, reprises)
        if ctx.origines.get(chemin) == "utilisateur":
            a = _pour_la_forme(a, ctx.compositions.get(chemin))
        r = regle(a, mesure, reprises, chemin in ctx.mesures_forcees)
        forme = ctx.compositions.get(chemin)
        if forme is not None and ctx.origines.get(chemin) == "utilisateur":
            reduite = regle_de_la_forme(a, r, forme, mesure, reprises)
            if reduite is not None:
                return _Vue(a, reduite[0], None, tuple(reduite[1]))
        return _Vue(a, r, None)
    vue = transformer(
        a,
        table,
        ctx.contrats,
        ctx.metriques,
        transformation,
        diapo.get("n"),
        mesure,
        regles=ctx.regles,
    )
    if isinstance(vue, str):
        raise ValueError(f"Transformation impossible : {transformation} {vue}.")
    complete, lue = _analyse_vue(id_analyse, vue, ctx.metriques, ctx.regles)
    return _Vue(complete, _regle_vue(vue, complete, lue, mesure, ctx.mesures.get(chemin)), vue)


def _tables_a_resoudre(id_analyse: str, diapo: Mapping[str, Any], ctx: _Contexte) -> list[Table]:
    """La table de l'analyse, ou, pour une répétition, celle de chaque modalité."""
    table = ctx.tables[id_analyse]
    colonne = diapo.get("repeter_par")
    if not isinstance(colonne, str):
        return [table]
    return [sous_table(table, colonne, m) for m in modalites(table, colonne)]


@dataclass(frozen=True)
class _Choix:
    """La vue retenue d'un graphique, ses candidates et sa composition (`choisir`)."""

    vue: _Vue
    candidates: list[str]
    composition: str
    choisie_par: str
    avertir: bool


def _montrees(choix: _Choix) -> set[str]:
    """Spec 86 : les colonnes que le graphique montre pour sa composition : `valeurs`, `objectif`,
    `etiquette` si la composition la dessine, la colonne produite d'une transformation ; toutes
    pour un `tableau`."""
    a, r, composition = choix.vue.a, choix.vue.r, choix.composition
    if composition == TABLEAU:
        return {c.nom for c in a.colonnes}
    enc = encodage(a, r, composition)
    montrees = set(enc["valeurs"])
    if enc.get("objectif"):
        montrees.add(enc["objectif"])
    # Spec 113 : l'axe, les repères et les bornes sont dessinés aussi.
    montrees |= {enc["categorie"]} if enc["categorie"] else set()
    montrees |= set(enc.get("reperes") or ())
    montrees |= {borne for paire in (enc.get("bornes") or {}).values() for borne in paire}
    if enc.get("etiquette") and composition in COMPOSITIONS_ETIQUETTE:
        montrees.add(enc["etiquette"])
    if choix.vue.vue is not None and choix.vue.vue.produite is not None:
        montrees.add(choix.vue.vue.produite)
    return montrees


def _essai(
    chemin: str,
    choix: _Choix,
    c: Colonne,
    m: Colonne | None,
    demandee: str | None,
    ctx: _Contexte,
) -> _Choix | None:
    """Spec 86 : le graphique qui montre `c`, ou `None` (règle 3). Règle 1 (sans `m`, ou
    `m` est `c`) : `c` devient la seule mesure dessinée, l'ancienne mesure seule son étiquette
    si `c` est une part ou un taux. Règle 2 : `c` devient l'étiquette de `m`. Jamais pour une
    transformation, plusieurs séries ou une composition imposée par l'utilisateur."""
    a, r = choix.vue.a, choix.vue.r
    if choix.vue.vue is not None:
        return None
    if c.role is not None:  # spec 113 : le titre cite une borne ou un seuil, à dessiner
        a, c = _sans_roles(a, [c.nom]), replace(c, role=None)
        c = next((x for x in a.colonnes if x.nom == c.nom), c)
    avant = encodage(a, r, choix.composition)
    if len(avant["valeurs"]) != 1 or avant["serie"] is not None:
        return None
    if m is None or m.nom == c.nom:
        sans_mesure = [x for x in a.colonnes if x.type != "nombre" or x.role is not None]
        reduite = replace(a, colonnes=[*sans_mesure, c])
        r1 = regle(reduite)
        if not [x for x in r1.candidates if x != TABLEAU]:
            return None
        d = next((x for x in a.colonnes if x.nom == avant["valeurs"][0]), None)
        seule = len(r1.valeurs) == 1 and r1.serie is None
        lisible = d is not None and d in _lisibles(a)
        if d is not None and lisible and d is not c and _part_ou_taux(c) and seule:
            r1 = replace(r1, etiquette=d)
        if choix.choisie_par == "utilisateur":
            if choix.composition not in r1.candidates:
                return None
            nouveau = replace(choix, vue=_Vue(a, r1, None), candidates=list(r1.candidates))
        else:
            composition, choisie_par, avertir = choisir(
                chemin, r1.candidates, demandee, ctx.compositions, ctx.origines
            )
            nouveau = _Choix(
                _Vue(a, r1, None), list(r1.candidates), composition, choisie_par, avertir
            )
    else:
        if choix.composition not in COMPOSITIONS_ETIQUETTE:
            return None
        nouveau = replace(choix, vue=_Vue(a, replace(r, etiquette=c), None))
    return nouveau if c.nom in _montrees(nouveau) else None


def _rattacher(
    chemin: str, diapo: Mapping[str, Any], choix: _Choix, demandee: str | None, ctx: _Contexte
) -> _Choix:
    """Spec 86 : chaque nombre du titre est rattaché à la colonne lisible qui le donne. Le premier
    nombre hors des colonnes montrées déclenche les règles 1 et 2 ; ce qui reste hors dessin après
    coup donne `TITRE_HORS_DESSIN` (règle 3), une fois par colonne. Sans nombre hors dessin, un
    seul encadré sur une colonne non montrée suit les règles 1 et 2, sans avertissement."""
    a = choix.vue.a
    if a.verrouillee or a.masquees or a.id.startswith(PREFIXE_DECOMPOSITION):
        return choix
    lisibles = {c.nom: c for c in _nombres_lisibles(a)}
    lignes = [{c.nom: c.cellules[i] for c in a.colonnes} for i in range(a.lignes)]
    titre = str(diapo.get("titre") or "")
    rattaches = [
        [lisibles[nom] for nom in noms if nom in lisibles]
        for _, noms in chiffres.colonnes_des_nombres(titre, lignes)
    ]
    montrees = _montrees(choix)
    hors = [cs for cs in rattaches if cs and not any(c.nom in montrees for c in cs)]
    reprises = _reprises_lisibles(a, ctx.mesures.get(chemin))
    mesure = diapo.get("mesure")
    par_mesure = designees(a, mesure if isinstance(mesure, str) else None)
    m = par_mesure[0] if par_mesure else (reprises[0] if reprises else None)
    if hors:
        # Un nombre du titre déjà montré le reste : un essai qui le cacherait (règle 1 qui
        # remplace la mesure dessinée) cède la place à la règle 2 sur la mesure dessinée, sinon
        # à la règle 3.
        deja = [cs for cs in rattaches if cs and any(c.nom in montrees for c in cs)]

        def garde(essai: _Choix | None) -> _Choix | None:
            if essai is None:
                return None
            vues = _montrees(essai)
            return essai if all(any(c.nom in vues for c in cs) for cs in deja) else None

        essai = garde(_essai(chemin, choix, hors[0][0], m, demandee, ctx))
        if essai is None and m is None and deja:
            avant = encodage(choix.vue.a, choix.vue.r, choix.composition)["valeurs"]
            dessinee_ = lisibles.get(avant[0]) if len(avant) == 1 else None
            if dessinee_ is not None:
                essai = garde(_essai(chemin, choix, hors[0][0], dessinee_, demandee, ctx))
        choix = essai or choix
        montrees = _montrees(choix)
        hors = [cs for cs in rattaches if cs and not any(c.nom in montrees for c in cs)]
        enc = encodage(choix.vue.a, choix.vue.r, choix.composition)
        dessinee = enc["valeurs"][0] if enc["valeurs"] else None
        if dessinee is not None and dessinee not in lisibles:
            dessinee = None
        nommees: list[str] = []
        for cs in hors:
            if any(c.nom in montrees for c in cs) or cs[0].nom in nommees:
                continue
            nommees.append(cs[0].nom)
            ctx.avertissements.append(
                {
                    "code": TITRE_HORS_DESSIN,
                    "chemin": chemin,
                    "colonne": cs[0].nom,
                    "dessinee": dessinee,
                }
            )
        return choix
    ids = _ids(diapo)
    encadrees = {
        str(e.get("colonne"))
        for e in diapo.get("encadres") or []
        if isinstance(e, Mapping)
        and e.get("analyse") in (None, "", a.id)
        and str(e.get("colonne")) in lisibles
        and str(e.get("colonne")) not in montrees
    }
    if len(encadrees) == 1 and len(ids) == 1:
        (nom,) = encadrees
        return _essai(chemin, choix, lisibles[nom], m, demandee, ctx) or choix
    return choix


def _valeurs_numeriques(cellules: Sequence[str]) -> list[Decimal]:
    sortie: list[Decimal] = []
    for cellule in cellules:
        if _nombre(cellule.strip()) is None:
            continue
        try:
            valeur = Decimal(cellule.strip())
        except InvalidOperation:
            continue
        if valeur.is_finite():
            sortie.append(valeur)
    return sortie


def _etiquette_web(valeur: Decimal, n: int) -> tuple[bool, Decimal, int]:
    """Spec 86 : l'étiquette que le web écrit pour `valeur` avec `n` décimales au plus (Intl
    fr-FR, arrondi au plus proche, moitié loin de zéro), en notation compacte dès `SEUIL_COMPACT`
    (k, M, Md, Bn) : `(signe, mantisse arrondie, puissance de l'unité)`."""
    absolue = abs(valeur)
    puissance = 0
    if absolue >= SEUIL_COMPACT:
        puissance = min(3 * (absolue.adjusted() // 3), PUISSANCE_COMPACTE_MAX)
    pas = Decimal(1).scaleb(-n)
    try:
        mantisse = absolue.scaleb(-puissance).quantize(pas, rounding=ROUND_HALF_UP)
        if puissance and puissance < PUISSANCE_COMPACTE_MAX and mantisse >= 1000:
            puissance += 3  # 999 950 avec une décimale : « 1 M », pas « 1 000 k »
            mantisse = absolue.scaleb(-puissance).quantize(pas, rounding=ROUND_HALF_UP)
    except InvalidOperation:  # nombre démesuré : son étiquette est la sienne
        return valeur < 0, absolue, -1
    return valeur < 0, mantisse, puissance


def decimales(cellules: Sequence[str]) -> int | None:
    """Spec 86 : le plus petit nombre de décimales, à partir de la précision que le web donne
    d'ordinaire (1 en notation compacte, 0 dès 100, 1 dès 10, 2 en deçà) et jusqu'à
    `config.MAX_DECIMALES_ETIQUETTE`, qui donne des étiquettes distinctes à des valeurs
    distinctes ; le plafond si aucun. Sous 1, le plancher est de deux chiffres significatifs.
    `None` sans valeur numérique, ou quand ce plancher dépasse le plafond."""
    valeurs_ = set(_valeurs_numeriques(cellules))
    if not valeurs_:
        return None
    plafond = config.MAX_DECIMALES_ETIQUETTE

    def plancher(v: Decimal) -> int:
        absolue = abs(v)
        if absolue >= SEUIL_COMPACT:
            return 1
        if absolue >= 1 or absolue == 0:
            return 0 if absolue >= 100 else 1 if absolue >= 10 else 2
        # Sous 1, deux chiffres significatifs, comme `decimalesPour` (0,0035 garde 4 décimales).
        return max(2, 1 - math.floor(math.log10(absolue)))

    depart = max(plancher(v) for v in valeurs_)
    if depart > plafond:
        # Une valeur trop petite pour le plafond : pas de champ, le web garde `decimalesPour`
        # plutôt que d'écrire « 0 ».
        return None
    for n in range(depart, plafond + 1):
        if len({_etiquette_web(v, n) for v in valeurs_}) == len(valeurs_):
            return n
    return plafond


def _apres_dessin(
    chemin: str,
    vues: Sequence[_Vue],
    choix: _Choix,
    enc: dict[str, Any],
    repetee: bool,
    ctx: _Contexte,
) -> None:
    """Spec 86 : `decimales` de chaque colonne nombre de `valeurs`, `etiquette` et `objectif`
    (toutes les modalités d'une répétition), `MESURE_OMISE` et `ECARTS_INVISIBLES`. Rien pour un
    `tableau` ; jamais une colonne sensible ou masquée."""
    composition, a = choix.composition, choix.vue.a
    if composition == TABLEAU:
        return
    lisibles = {c.nom for c in _lisibles(a)}
    noms = [*enc["valeurs"], enc.get("etiquette"), enc.get("objectif")]
    if composition == INTERVALLES:  # spec 113 : les bornes sont écrites à côté de l'estimation
        bornes = [b for paire in (enc.get("bornes") or {}).values() for b in paire]
        lisibles |= {c.nom for c in a.colonnes if c.nom in bornes and not c.sensible}
        noms += bornes
    par_colonne: dict[str, int] = {}
    for nom in dict.fromkeys(n for n in noms if isinstance(n, str) and n in lisibles):
        cellules = [x for v in vues for c in v.a.colonnes if c.nom == nom for x in c.cellules]
        n = decimales(cellules)
        if n is not None:
            par_colonne[nom] = n
    if par_colonne:
        enc["decimales"] = par_colonne
    if a.id.startswith(PREFIXE_DECOMPOSITION) or a.verrouillee:
        return
    montrees = _montrees(choix)
    source = choix.vue.vue.source if choix.vue.vue is not None else None
    # Spec 113 : un seuil que la forme choisie ne trace pas (des barres) manque au lecteur.
    attendues = [c for c in _nombres_lisibles(a) if c.role in (None, roles.REPERE)]
    omises = [c.nom for c in attendues if c.nom not in montrees and c.nom != source]
    if omises:
        ctx.avertissements.append({"code": MESURE_OMISE, "chemin": chemin, "colonnes": omises})
    if composition not in COMPOSITIONS_BARRES or repetee:
        return
    seuil = Decimal(str(config.SEUIL_ECARTS_INVISIBLES))
    for nom in enc["valeurs"]:
        if nom not in lisibles:
            continue
        cellules = next((c.cellules for c in a.colonnes if c.nom == nom), [])
        nombres = _valeurs_numeriques(cellules)
        if len(nombres) < 2:
            continue
        bas, haut = min(nombres), max(nombres)
        if bas >= 0 and haut > 0 and haut - bas < seuil * haut:
            ctx.avertissements.append({"code": ECARTS_INVISIBLES, "chemin": chemin, "colonne": nom})
            return


def _graphique(
    chemin: str,
    id_analyse: str,
    diapo: Mapping[str, Any],
    ctx: _Contexte,
    rattacher: bool = False,
) -> dict:
    """`rattacher` (spec 86) : diapositive `preuve` à un seul graphique, non répétée ; le
    nombre du titre (ou d'un encadré) est rattaché au dessin."""
    if id_analyse not in ctx.tables:
        raise ValueError(f"Analyse absente des tables : {id_analyse}.")
    repetee = isinstance(diapo.get("repeter_par"), str)
    vues = [
        _vue_du_graphique(chemin, id_analyse, t, diapo, ctx)
        for t in _tables_a_resoudre(id_analyse, diapo, ctx)
    ]
    if not vues:
        raise ValueError(f"Analyse sans ligne : {id_analyse}.")
    # Spec 77 : une composition pour toutes les modalités, candidate de chacune.
    candidates = [c for c in vues[0].r.candidates if all(c in v.r.candidates for v in vues)]
    demandee = composition_canonique(diapo.get("composition"))
    choix = _Choix(
        vues[0], candidates, *choisir(chemin, candidates, demandee, ctx.compositions, ctx.origines)
    )
    if rattacher and not repetee and chemin not in ctx.mesures_forcees:
        choix = _rattacher(chemin, diapo, choix, demandee, ctx)
    premiere, candidates, composition = choix.vue, choix.candidates, choix.composition
    if choix.avertir:
        ctx.avertissements.append({"code": COMPOSITION_IMPOSSIBLE, "chemin": chemin})
    categorie = premiere.r.categorie if composition != TABLEAU else None
    if composition in premiere.r.extras:
        # Spec 77 : `pente` met en avant une modalité de sa série (la catégorie d'axe est la date).
        axe, _, serie = premiere.r.extras[composition]
        categorie = serie if composition == "pente" else axe
    enc = encodage(premiere.a, premiere.r, composition)
    _apres_dessin(chemin, [choix.vue, *vues[1:]], choix, enc, repetee, ctx)
    sortie = {
        "chemin": chemin,
        "analyse": id_analyse,
        "composition": composition,
        "candidates": candidates,
        "choisie_par": choix.choisie_par,
        "encodage": avec_libelles(
            enc, _libelles_des_colonnes(premiere.a, ctx.contrats, ctx.metriques, ctx.regles)
        ),
        "mise_en_avant": None
        if repetee
        else mise_en_avant(str(diapo.get("titre") or ""), categorie, premiere.a),
    }
    if not repetee:
        imposee = _mise_en_avant_imposee(chemin, categorie, premiere.a, ctx)
        if imposee is not _AUCUNE_IMPOSEE:
            sortie["mise_en_avant"] = imposee
        elif sortie["mise_en_avant"] is None:
            sortie["mise_en_avant"] = _mise_en_avant_encadre(
                id_analyse, diapo, premiere.a, sortie["encodage"], ctx
            )
    if premiere.vue is not None:
        sortie["transformation"] = premiere.vue.transformation
        sortie["source"] = premiere.vue.source
        if premiere.vue.transformation == transformations.TOP_N:
            n = diapo.get("n")
            sortie["n"] = n if isinstance(n, int) else transformations.N_DEFAUT
    return sortie


# Spec 89 : aucune mise en avant imposée (ou une modalité imposée qui n'est plus dessinée).
_AUCUNE_IMPOSEE = object()


def _mise_en_avant_imposee(
    chemin: str, categorie: Colonne | None, a: Analyse, ctx: _Contexte
) -> object:
    """Spec 89 : la mise en avant choisie par l'utilisateur (`None` : aucune, même si le titre
    cite une modalité), si la catégorie dessinée la porte encore et se montre (ni sensible, ni
    masquée, analyse non verrouillée) ; sinon `_AUCUNE_IMPOSEE` : le calcul habituel."""
    if chemin not in ctx.mises_en_avant:
        return _AUCUNE_IMPOSEE
    modalite = ctx.mises_en_avant[chemin]
    if modalite is None:
        return None
    if categorie is None or categorie.sensible or categorie.nom in a.masquees or a.verrouillee:
        return _AUCUNE_IMPOSEE
    return modalite if modalite in categorie.cellules else _AUCUNE_IMPOSEE


def _ids(diapo: Mapping[str, Any]) -> list[str]:
    if diapo.get("analyse") is not None:
        return [str(diapo["analyse"])]
    return [str(i) for i in diapo.get("analyses") or []]


def _encadres(chemin: str, diapo: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Les désignations `{analyse, colonne, ligne}` des encadrés, sans aucune valeur."""
    ids = _ids(diapo)
    sortie: list[dict[str, Any]] = []
    for e in diapo.get("encadres") or []:
        if not isinstance(e, Mapping):
            continue
        analyse = e.get("analyse")
        if not isinstance(analyse, str) or not analyse:
            analyse = ids[0] if len(ids) == 1 else ""
        ligne = e.get("ligne", 1)
        sortie.append(
            {
                "analyse": analyse,
                "colonne": str(e.get("colonne") or ""),
                "ligne": ligne if isinstance(ligne, int) else 1,
            }
        )
    return sortie


def _points(diapo: Mapping[str, Any]) -> list[str] | None:
    points = diapo.get("points")
    if not isinstance(points, list):
        return None
    return [str(p) for p in points]


def _champs_communs(chemin: str, diapo: Mapping[str, Any], gabarit: str) -> dict[str, Any]:
    sortie: dict[str, Any] = {
        "gabarit": gabarit,
        "chemin": chemin,
        "titre": diapo.get("titre"),
        "sous_titre": diapo.get("sous_titre"),
        "commentaire": diapo.get("commentaire"),
        "cle": diapo.get("cle") is True,
        "annexe": diapo.get("annexe") is True,
        "polarite": diapo.get("polarite"),
        "mesure": diapo.get("mesure"),
    }
    points = _points(diapo)
    if points is not None:
        sortie["points"] = points
    encadres = _encadres(chemin, diapo) if diapo.get("encadres") else []
    if encadres or gabarit in ("synthese", "recommandation"):
        sortie["encadres"] = encadres
    return sortie


def _mise_en_avant_encadre(
    id_analyse: str,
    diapo: Mapping[str, Any],
    a: Analyse,
    encodage: Mapping[str, Any],
    ctx: _Contexte,
) -> str | None:
    """Spec 78 : la catégorie citée par la ligne du premier encadré de cette analyse, quand le
    titre n'en donne aucune. Une catégorie sensible, masquée ou verrouillée reste sans mise en
    avant."""
    categorie = encodage.get("categorie")
    table = ctx.tables.get(id_analyse)
    if not isinstance(categorie, str) or table is None or a.verrouillee:
        return None
    colonne = next((c for c in a.colonnes if c.nom == categorie), None)
    if colonne is None or colonne.sensible or categorie in a.masquees:
        return None
    if colonne.role == roles.AXE:
        return None
    noms, lignes = table
    if categorie not in noms:
        return None
    indice = list(noms).index(categorie)
    for encadre in diapo.get("encadres") or []:
        if not isinstance(encadre, Mapping):
            continue
        analyse_encadre = encadre.get("analyse")
        if analyse_encadre and analyse_encadre != id_analyse:
            continue
        ligne = encadre.get("ligne", 1)
        if not isinstance(ligne, int) or ligne < 1 or ligne > len(lignes):
            continue
        valeur = str(lignes[ligne - 1][indice]) if indice < len(lignes[ligne - 1]) else ""
        if valeur:
            return valeur
    return None


def _preuve(chemin: str, diapo: Mapping[str, Any], ctx: _Contexte, gabarit: str = "preuve") -> dict:
    ids = _ids(diapo)
    repetition: dict[str, Any] = {}
    if isinstance(diapo.get("repeter_par"), str) and len(ids) == 1:
        colonne = diapo["repeter_par"]
        repetition["repetition"] = {
            "colonne": colonne,
            "modalites": len(modalites(ctx.tables[ids[0]], colonne)) if ids[0] in ctx.tables else 0,
        }
    return {
        **repetition,
        **_champs_communs(chemin, diapo, gabarit),
        "graphiques": [
            _graphique(
                f"{chemin}.graphiques[{k}]",
                id_analyse,
                diapo,
                ctx,
                rattacher=gabarit == "preuve" and len(ids) == 1 and not repetition,
            )
            for k, id_analyse in enumerate(ids)
        ],
    }


def _synthese(chemin: str, diapo: Mapping[str, Any], ctx: _Contexte) -> dict:
    return {**_champs_communs(chemin, diapo, "synthese"), "graphiques": []}


def _recommandation(chemin: str, diapo: Mapping[str, Any], ctx: _Contexte) -> dict:
    return {**_champs_communs(chemin, diapo, "recommandation"), "graphiques": []}


def _chiffre_heros(chemin: str, diapo: Mapping[str, Any], ctx: _Contexte) -> dict:
    ids = _ids(diapo)
    designation: dict[str, Any] = {"analyse": ids[0] if ids else "", "colonne": ""}
    if ids and ids[0] in ctx.tables:
        a = analyse(ids[0], ctx.tables[ids[0]], ctx.contrats, ctx.metriques, ctx.regles)
        mesure = diapo.get("mesure")
        colonne = mesure_colonne(a, mesure if isinstance(mesure, str) else None)
        if colonne is not None:
            designation["colonne"] = colonne.nom
        dates = [c for c in a.colonnes if c.type == "date"]
        if dates:
            designation["periode"] = dates[0].nom
    return {
        **_champs_communs(chemin, diapo, "chiffre_heros"),
        "graphiques": [],
        "heros": designation,
    }


def _comparaison(chemin: str, diapo: Mapping[str, Any], ctx: _Contexte) -> dict:
    return _preuve(chemin, diapo, ctx, gabarit="comparaison")


def _gabarit_effectif(chemin: str, diapo: Mapping[str, Any], ctx: _Contexte) -> str:
    impose = ctx.gabarits.get(chemin)
    if isinstance(impose, str) and impose in GABARITS:
        return impose
    gabarit = diapo.get("gabarit")
    return gabarit if isinstance(gabarit, str) and gabarit in GABARITS else "preuve"


def _diapositive(chemin: str, diapo: Mapping[str, Any], ctx: _Contexte) -> dict:
    gabarit = _gabarit_effectif(chemin, diapo, ctx)
    if gabarit == "synthese":
        return _synthese(chemin, diapo, ctx)
    if gabarit == "chiffre_heros":
        return _chiffre_heros(chemin, diapo, ctx)
    if gabarit == "comparaison":
        return _comparaison(chemin, diapo, ctx)
    if gabarit == "recommandation":
        return _recommandation(chemin, diapo, ctx)
    return _preuve(chemin, diapo, ctx)


def _marque(marque: Mapping[str, Any] | None) -> dict[str, Any]:
    """La marque du support : de quoi poser le thème, et la palette de `marque.palette`."""
    if not isinstance(marque, Mapping):
        return {
            "nom": None,
            "sombre": False,
            "couleurs": {},
            "polices": {},
            "series": marque_mod.palette(None),
            "logo": None,
        }
    couleurs = marque.get("colors") if isinstance(marque.get("colors"), Mapping) else {}
    polices = marque.get("fonts") if isinstance(marque.get("fonts"), Mapping) else {}
    logo = marque.get("logo") if isinstance(marque.get("logo"), Mapping) else {}
    fichier = logo.get("light") if isinstance(logo, Mapping) else None
    return {
        "nom": marque.get("name") if isinstance(marque.get("name"), str) else None,
        "sombre": marque.get("isDark") is True,
        "couleurs": {k: v for k, v in dict(couleurs or {}).items() if isinstance(v, str)},
        "polices": {k: v for k, v in dict(polices or {}).items() if isinstance(v, str)},
        "series": marque_mod.palette(dict(marque)),
        # Nom de la copie dans la version, jamais un chemin.
        "logo": fichier.replace("\\", "/").rsplit("/", 1)[-1] if isinstance(fichier, str) else None,
    }


def _mois_couverts(forme: str | None, valeur: str) -> tuple[int, int] | None:
    """Premier et dernier mois (`année * 12 + mois - 1`) couverts par une période."""
    annee = int(valeur[:4]) * 12
    if forme == "annee":
        return annee, annee + 11
    if forme in {"mois", "jour"}:
        mois = annee + int(valeur[5:7]) - 1
        return mois, mois
    if forme in {"trimestre", "semestre"}:
        duree = 3 if forme == "trimestre" else 6
        debut = annee + (int(valeur[6]) - 1) * duree
        return debut, debut + duree - 1
    return None


def _ids_cites(diapo: Mapping[str, Any]) -> list[str]:
    """Les analyses d'une diapositive, comme `Diapositive.ids` : sans `analyse` ni `analyses`,
    celles de ses encadrés."""
    ids = _ids(diapo)
    if ids or diapo.get("analyses") is not None:
        return ids
    encadres = [e for e in diapo.get("encadres") or [] if isinstance(e, Mapping)]
    return [
        str(e["analyse"]) for e in encadres if isinstance(e.get("analyse"), str) and e["analyse"]
    ]


def _analyses_citees(sections: Sequence[Mapping[str, Any]]) -> list[str]:
    """Les analyses citées par les diapositives de la demande, sans doublon, dans l'ordre."""
    ids = [i for s in sections for d in s.get("diapositives") or [] for i in _ids_cites(d)]
    return list(dict.fromkeys(ids))


def _ids_resolus(diapositives: Sequence[Any]) -> list[str]:
    """Les analyses citées par les diapositives de `support.json` : graphiques et encadrés."""
    ids: list[str] = []
    for d in diapositives:
        if not isinstance(d, Mapping):
            continue
        for element in [*(d.get("graphiques") or []), *(d.get("encadres") or [])]:
            if isinstance(element, Mapping) and isinstance(element.get("analyse"), str):
                ids.append(element["analyse"])
        heros = d.get("heros")
        if isinstance(heros, Mapping) and isinstance(heros.get("analyse"), str):
            ids.append(heros["analyse"])
    return ids


def _periode_des_analyses(
    ids: Sequence[str],
    tables: Mapping[str, Table],
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    regles: Masquage,
) -> str | None:
    """Spec 88 : la période des données de `ids`, sur leurs colonnes de date ni sensibles ni
    masquées (aucune pour une analyse verrouillée). En années si toutes ces colonnes sont des
    années, sinon en mois ; `None` sans date. Calculée à la publication et recalculée à la lecture
    avec le contrat du moment."""
    bornes: list[tuple[int, int]] = []
    formes: set[str | None] = set()
    for id_analyse in dict.fromkeys(ids):
        if id_analyse not in tables:
            continue
        a = analyse(id_analyse, tables[id_analyse], contrats, metriques, regles)
        if a.verrouillee:
            continue
        for c in a.colonnes:
            if c.type != "date" or c.sensible or c.nom in a.masquees:
                continue
            mois = [_mois_couverts(c.forme, v.strip()) for v in c.cellules if v.strip()]
            mois = [m for m in mois if m is not None]
            if mois:
                bornes += mois
                formes.add(c.forme)
    if not bornes:
        return None
    debut, fin = min(b[0] for b in bornes), max(b[1] for b in bornes)
    if formes == {"annee"}:
        textes = [str(debut // 12), str(fin // 12)]
    else:
        textes = [f"{MOIS_FR[m % 12]} {m // 12}" for m in (debut, fin)]
    return textes[0] if textes[0] == textes[1] else f"{textes[0]} à {textes[1]}"


def resoudre(
    demande: BaseModel | Mapping[str, Any],
    tables: Mapping[str, Table],
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    regles: Masquage,
    marque: Mapping[str, Any] | None,
    compositions: Mapping[str, str] | None = None,
    origines: Mapping[str, str] | None = None,
    mesures: Mapping[str, Sequence[str]] | None = None,
    gabarits: Mapping[str, str] | None = None,
    mises_en_avant: Mapping[str, str | None] | None = None,
    mesures_forcees: Collection[str] | None = None,
) -> dict:
    """Le contenu de `support.json` pour `demande` (un `DemandeSupport` ou son dict).

    `tables` : `{id: (colonnes, lignes)}` du CSV figé ; `contrats` : `{table: contrat}` ;
    `metriques` : celles de `metriques.lire` ; `regles` : `requetes.masquage` de ces analyses ;
    `compositions`, `origines`, `mesures` (colonnes dessinées) et `gabarits` : `{chemin: …}`
    du rejeu ou de l'édition. Spec 89 : `mises_en_avant` (`{chemin de graphique: modalité ou
    None}`) et `mesures_forcees` (chemins dont la mesure est choisie par l'utilisateur)."""
    d = demande.model_dump(mode="json") if isinstance(demande, BaseModel) else dict(demande)
    ctx = _Contexte(
        tables,
        contrats,
        metriques,
        regles,
        compositions or {},
        origines or {},
        mesures=mesures or {},
        gabarits=gabarits or {},
        mises_en_avant=mises_en_avant or {},
        mesures_forcees=frozenset(mesures_forcees or ()),
    )
    sections = list(d["sections"])

    def synthese_seule(i: int, section: Mapping[str, Any]) -> bool:
        # Spec 85 : une section qui ne porte que la synthèse (placée en tête) n'a ni entrée au
        # sommaire ni intercalaire vide.
        diapos = list(section.get("diapositives") or [])
        return bool(diapos) and all(
            _gabarit_effectif(f"sections[{i}].diapositives[{j}]", x, ctx) == "synthese"
            for j, x in enumerate(diapos)
        )

    contenu = [i for i, s in enumerate(sections) if not synthese_seule(i, s)]
    plusieurs = len(contenu) >= 2  # sommaire et intercalaires seulement à partir de deux
    couverture: dict[str, Any] = {"gabarit": "couverture", "chemin": "couverture"}
    citees = _analyses_citees(sections)
    periode = _periode_des_analyses(citees, tables, contrats, metriques, regles)
    if periode:
        # Les analyses de la période : la lecture la recalcule sur elles avec le contrat du
        # moment (une synthèse ou une recommandation ne garde pas ses analyses en graphiques).
        couverture["periode"] = periode
        couverture["periode_analyses"] = citees
    diapositives: list[dict] = [couverture]
    if plusieurs:
        titres = [sections[i]["titre"] for i in contenu]
        diapositives.append({"gabarit": "sommaire", "chemin": "sommaire", "sections": titres})
    syntheses: list[dict] = []
    corps: list[dict] = []
    annexes: list[dict] = []
    # Spec 78 : format 2 dès un gabarit autre que `preuve`, un encadré ou des points.
    narratif = False
    for i, section in enumerate(sections):
        if plusieurs and i in contenu:
            corps.append(
                {"gabarit": "intercalaire", "chemin": f"sections[{i}]", "titre": section["titre"]}
            )
        for j, diapo in enumerate(section["diapositives"]):
            chemin = f"sections[{i}].diapositives[{j}]"
            effective = _gabarit_effectif(chemin, diapo, ctx)
            if effective != "preuve" or diapo.get("encadres") or diapo.get("points"):
                narratif = True
            slide = _diapositive(chemin, diapo, ctx)
            if slide["gabarit"] == "synthese":
                syntheses.append(slide)
            elif slide.get("annexe") is True:
                annexes.append(slide)
            else:
                corps.append(slide)
    diapositives.extend(syntheses)
    diapositives.extend(corps)
    diapositives.append(
        {"gabarit": "conclusion", "chemin": "conclusion", "actions": list(d["conclusion"])}
    )
    if annexes:
        intercalaire = {"gabarit": "intercalaire", "chemin": "annexes", "titre": TITRE_ANNEXES}
        diapositives += [intercalaire, *annexes]
    plie = any(
        "repetition" in p or any("transformation" in g for g in p.get("graphiques") or [])
        for p in diapositives
    )
    format_ = FORMAT_TRANSFORMATIONS if (plie or narratif) else FORMAT
    if format_ == FORMAT_TRANSFORMATIONS:
        for slide in diapositives:
            if slide.get("gabarit") in GABARITS_STRUCTURE:
                continue
            slide["disposition"] = _disposition(slide)
            for graphique in slide.get("graphiques") or []:
                graphique["etiquettes"] = _etiquettes(graphique, tables)
    return {
        "format": format_,
        "titre": d.get("titre"),
        "sous_titre": d.get("sous_titre"),
        "marque": _marque(marque),
        "diapositives": diapositives,
        "avertissements": ctx.avertissements,
    }


def _disposition(slide: Mapping[str, Any]) -> str:
    gabarit = slide.get("gabarit")
    if gabarit == "synthese":
        return "rangee"
    if gabarit == "chiffre_heros":
        return "heros"
    if gabarit == "recommandation":
        return "actions_leviers"
    graphiques = [g for g in slide.get("graphiques") or [] if isinstance(g, Mapping)]
    if gabarit == "comparaison" or len(graphiques) >= 2:
        return "deux_graphiques"
    premiere = graphiques[0].get("composition") if graphiques else None
    if premiere == "petits_multiples":
        return "pleine_largeur"
    if slide.get("encadres"):
        return "graphique_encadres"
    if slide.get("commentaire"):
        return "graphique_commentaire"
    return "graphique"


def _etiquettes(graphique: Mapping[str, Any], tables: Mapping[str, Table]) -> str:
    """Spec 78 : étiquettes directes jusqu'à trois séries, légende au-delà."""
    encodage = graphique.get("encodage") if isinstance(graphique.get("encodage"), Mapping) else {}
    serie = encodage.get("serie") if isinstance(encodage, Mapping) else None
    id_analyse = graphique.get("analyse")
    noms, lignes = tables.get(str(id_analyse), ([], []))
    if isinstance(serie, str) and serie in noms:
        indice = list(noms).index(serie)
        valeurs = {str(ligne[indice]) for ligne in lignes if indice < len(ligne) and ligne[indice]}
        nombre = len(valeurs) or 1
    else:
        valeurs_enc = encodage.get("valeurs") if isinstance(encodage, Mapping) else None
        nombre = len(valeurs_enc) if isinstance(valeurs_enc, list) and valeurs_enc else 1
    return "directes" if nombre <= 3 else "legende"


# --- Une analyse seule, hors d'un support (spec 109) ----------------------------------------------

CHEMIN_AFFICHAGE = "affichage"


def mesures_voulues(a: Analyse, mesures: Sequence[str]) -> list[str]:
    """Spec 109 : les colonnes que `mesures` nomme, dans l'ordre de l'analyse. Un nom exact l'emporte
    seul (« ca » ne dessine pas aussi `ca_objectif`) ; sinon les colonnes qui en partagent les mots.
    Spec 113 : une borne vaut son estimation ; un axe ou un repère, dessinés d'office, comptent."""
    estimation = {borne: nom for nom, paire in a.bornes.items() for borne in paire}
    lisibles = _nombres_lisibles(a)
    trouvees: set[str] = set()
    for mesure in mesures:
        exactes = {c.nom for c in lisibles if normaliser(c.nom) == normaliser(mesure.strip())}
        exactes = {estimation.get(nom, nom) for nom in exactes}
        trouvees |= exactes or {c.nom for c in designees(a, mesure)}
    return [c.nom for c in lisibles if c.nom in trouvees]


def _mesures_ensemble(a: Analyse) -> list[str]:
    """Quand toutes les mesures ne tiennent pas sur un graphique : celles qui partagent l'axe de la
    première (le réalisé et l'objectif, sans le taux). Vide s'il n'y en a qu'une."""
    if _regle_complete(a).candidates != [TABLEAU] or _intervalles(a, None, None) is not None:
        return []
    ensemble: list[Colonne] = []
    for c in _lisibles(a):
        if len(ensemble) < MAX_MESURES_COURBE and comparables([*ensemble, c]):
            ensemble.append(c)
    return [c.nom for c in ensemble] if len(ensemble) > 1 else []


def _sans_les_autres_mesures(a: Analyse, table: Table, gardees: Sequence[str]) -> Table:
    """La table de `a`, réduite à ses dimensions et aux mesures `gardees`, avec leurs bornes, l'axe
    et les repères (spec 113)."""
    bornes = {borne for nom in gardees for borne in a.bornes.get(nom, ())}
    rangs = [
        k
        for k, c in enumerate(a.colonnes)
        if c.type != "nombre"
        or c.nom in gardees
        or c.nom in bornes
        or c.role in (roles.AXE, roles.REPERE)
    ]
    noms, lignes = table
    return [noms[k] for k in rangs], [[_cellule(ln, k) for k in rangs] for ln in lignes]


def formes_possibles(a: Analyse) -> list[str]:
    """Spec 109 : toutes les compositions que cette analyse permet, la meilleure en tête et
    `tableau` en dernier. La liste ne dépend pas de la forme affichée : le menu reste le même."""
    r = regle(a)
    formes = [c for c in r.candidates if c != TABLEAU]
    formes += [
        c
        for c in COMPOSITIONS
        if c != TABLEAU and c not in formes and regle_de_la_forme(a, r, c) is not None
    ]
    return [*formes, TABLEAU]


def _en_bande(a: Analyse) -> bool:
    """Vrai si la courbe de cette analyse dessine les bornes d'une estimation."""
    r = regle(a)
    reduite = regle_de_la_forme(a, r, "courbe")
    return bool(encodage(a, reduite[0] if reduite else r, "courbe").get("bornes"))


def _pour_la_forme(a: Analyse, forme: str | None) -> Analyse:
    """Spec 113 : une forme demandée que seuls les rôles empêchent les lève (des barres groupées d'un
    montant et de son seuil), ou les donne (un nuage et sa limite)."""
    sans_role = all(c.role is None for c in a.colonnes)
    if forme is None or forme == TABLEAU or (sans_role and not a.seuils):
        return a
    if forme in formes_possibles(a):
        return a
    if forme in COMPOSITIONS_REPERES:
        colonnes = [replace(c, role=roles.REPERE) if c.nom in a.seuils else c for c in a.colonnes]
        autre = replace(a, colonnes=colonnes)
    else:
        autre = _sans_roles(a, [c.nom for c in a.colonnes])
    return autre if forme in formes_possibles(autre) else a


def mesures_dessinees(enc: Mapping[str, Any]) -> set[str]:
    """Les colonnes de nombres qu'un encodage montre : ses valeurs, son étiquette, son objectif, et
    (spec 113) son axe et ses repères."""
    noms = (
        *enc["valeurs"],
        enc.get("etiquette"),
        enc.get("objectif"),
        enc.get("categorie"),
        *(enc.get("reperes") or ()),
    )
    return {str(n) for n in noms if n}


def _formes_completes(a: Analyse, formes: Sequence[str], mesures: Sequence[str]) -> list[str]:
    """Les `formes` qui dessinent toutes les `mesures`, puis `tableau`. Des barres par mois n'en
    montrent qu'une : l'objectif demandé disparaîtrait sans un mot. `formes` si aucune n'y suffit."""
    r = regle(a)
    completes: list[str] = []
    for forme in formes:
        if forme != TABLEAU:
            reduite = regle_de_la_forme(a, r, forme)
            enc = encodage(a, reduite[0] if reduite else r, forme)
            if mesures_dessinees(enc) >= set(mesures):
                completes.append(forme)
    return [*completes, TABLEAU] if completes else list(formes)


def dessiner(
    a: Analyse,
    table: Table,
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    regles: Masquage,
    forme: str | None = None,
    mesures: Sequence[str] = (),
) -> tuple[dict[str, Any], bool]:
    """Spec 109 : le graphique résolu de l'analyse `a`, sans aucune valeur, et vrai si `forme` est
    permise (ou absente : la meilleure, un tableau seulement si rien d'autre n'est possible). Une
    forme impossible cède à la plus proche. `mesures` : l'analyse est lue sans les autres, et seules
    les formes qui les montrent toutes sont permises."""
    nommees = mesures_voulues(a, mesures)
    if not any(c.nom in nommees for c in mesures_de(a)):
        nommees = []  # l'axe ou un repère, nommés sans aucune mesure, ne réduisent rien
    if nommees:
        table = _sans_les_autres_mesures(a, table, nommees)
        a = analyse(a.id, table, contrats, metriques, regles)
    demandee = composition_canonique(forme)
    if ensemble := _mesures_ensemble(_pour_la_forme(a, demandee)):
        table = _sans_les_autres_mesures(a, table, ensemble)
        a = analyse(a.id, table, contrats, metriques, regles)
    formes = formes_possibles(a)
    if nommees:
        formes = _formes_completes(a, formes, ensemble or nommees)
    if demandee is not None and demandee not in formes and _pour_la_forme(a, demandee) is not a:
        formes = [*formes[:-1], demandee, TABLEAU]
    if demandee == INTERVALLES and demandee not in formes and "courbe" in formes and _en_bande(a):
        # Sur une période ou un axe, l'intervalle d'une estimation est la bande de sa courbe : la
        # demande est servie, pas refusée.
        demandee = "courbe"
    permise = not forme or demandee in formes
    if demandee in formes:
        retenue = str(demandee)
    else:
        retenue = composition_proche(demandee or "", formes) if forme else formes[0]
    ctx = _Contexte(
        {a.id: table},
        contrats,
        metriques,
        regles,
        {CHEMIN_AFFICHAGE: retenue},
        {CHEMIN_AFFICHAGE: "utilisateur"},
    )
    graphique = _graphique(CHEMIN_AFFICHAGE, a.id, {}, ctx)
    if retenue == TABLEAU and graphique["composition"] != TABLEAU:
        # La règle d'une seule ligne n'a pas de tableau pour candidate ; un affichage, si.
        libelles = _libelles_des_colonnes(a, contrats, metriques, regles)
        graphique["composition"] = TABLEAU
        graphique["encodage"] = avec_libelles(encodage_tableau(a), libelles)
    graphique["candidates"] = formes
    graphique["etiquettes"] = _etiquettes(graphique, ctx.tables)
    return graphique, permise


def dessin_lisible(
    graphique: Mapping[str, Any],
    table: Table,
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    regles: Masquage,
    description: str | None = None,
) -> dict[str, Any]:
    """Spec 109 : le graphique de `dessiner` avec ses `donnees`, masquées par le contrat du moment,
    comme `lisible` pour un support. Un `tableau` garde toutes ses lignes."""
    id_analyse = str(graphique.get("analyse"))
    debut, fin = periodes_cascade(description)
    periodes = (regles.texte(debut), regles.texte(fin))
    lu = _graphique_lisible(
        graphique, {id_analyse: table}, contrats, metriques, regles, periodes=periodes
    )
    if lu.get("composition") == TABLEAU:
        a = analyse(id_analyse, table, contrats, metriques, regles)
        lignes = regles.masquer(id_analyse, [[str(c) for c in ligne] for ligne in table[1]])
        libelles = _libelles_des_colonnes(a, contrats, metriques, regles)
        lu["donnees"] = _tableau(a, lignes, libelles, plafond=len(lignes))
    return lu


# --- Lecture : données prêtes à dessiner ---------------------------------------------------------

COMPOSITIONS_TUILES = ("chiffre_cle", "rangee_kpi")
# Textes d'une diapositive passés au masquage du moment à la lecture.
TEXTES_DIAPOSITIVE = ("titre", "sous_titre", "commentaire", "mesure")
# Spec 55 : longueur du `libelle` d'un graphique (description de son analyse), à la lecture.
LONGUEUR_LIBELLE = 60


def libelle_lu(
    nom: str,
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    regles: Masquage | None,
) -> str:
    """Spec 87, le masquage d'abord : un nom que le masquage du moment change est rendu masqué,
    sans réécriture (découpe et sigles pourraient défaire la valeur à masquer) ; sinon le libellé,
    repassé par le masquage. Sans règles (`None`), le nom n'est pas réécrit."""
    if regles is None:
        return libelle(nom, contrats, metriques, tirer=False)
    masque = regles.texte(nom)
    if masque != nom:
        return masque
    return regles.texte(libelle(nom, contrats, metriques))


def libelle(
    nom: str,
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    *,
    tirer: bool = True,
) -> str:
    """Le libellé de la métrique qui porte ce nom, sinon celui du contrat s'il vient de
    l'utilisateur, d'un import ou d'un assistant, sinon le nom lisible de la colonne (le nom tel
    quel avec `tirer=False`). Pour un texte affiché, passer par `libelle_lu` (masquage)."""
    cle = normaliser(nom)
    for metrique in metriques:
        texte = metrique.get("libelle")
        if normaliser(metrique.get("id", "")) == cle and isinstance(texte, str) and texte.strip():
            return texte.strip()
    for entree in _entrees_contrat(contrats, nom):
        texte = entree.get("libelle")
        if isinstance(texte, str) and texte.strip() and _libelle_donne(entree, texte.strip()):
            return texte.strip()
    return libelle_tire_du_nom(nom) if tirer else nom


# Spec 87 : mots d'un nom de colonne remplacés dans le libellé qui en est tiré.
_MOTS_LIBELLE = {"evol": "évolution", "evolution": "évolution", "nb": "nombre de"}
# Spec 113 : un nom de colonne n'a pas d'accent, son libellé si. Mots sans autre lecture possible.
_ACCENTS = (
    *("annoncée", "écart", "écarts", "élevé", "élevée", "estimée", "fréquence"),
    *("inférieur", "inférieure", "médiane", "modèle", "modèles", "observé", "observée"),
    *(
        "période",
        "prédit",
        "prédite",
        "prévision",
        "prévu",
        "prévue",
        "probabilité",
        "quantité",
        "référence",
    ),
    *("réel", "réelle", "réels", "sensibilité", "spécificité", "supérieur", "supérieure"),
    *("température", "théorique", "catégorie", "région", "durée", "année", "décès"),
    *("après", "coût", "degré", "densité", "repère"),
)
_MOTS_LIBELLE |= {normaliser(mot): mot for mot in _ACCENTS}
_SUFFIXES_UNITE = {"pct": "(%)", "eur": "(€)"}


def libelle_tire_du_nom(nom: str) -> str:
    """Spec 87 : libellé lisible d'une colonne sans libellé donné. `_pct` donne « (%) », `_eur`
    « (€) », `evol` « Évolution du », `nb` « Nombre de », les sigles passent en capitales et
    l'année reste : `evol_ca_pct` donne « Évolution du CA (%) », `ca_2024` « CA 2024 »."""
    mots = [m for m in re.split(r"[_\-\s]+", nom.strip()) if m]
    if not mots:
        return nom
    suffixe = None
    if len(mots) > 1 and mots[-1].lower() in _SUFFIXES_UNITE:
        suffixe = _SUFFIXES_UNITE[mots.pop().lower()]
    sigles = {normaliser(s) for s in config.SIGLES_LIBELLES}
    sortie: list[str] = []
    for i, mot in enumerate(mots):
        bas = mot.lower()
        suivant = mots[i + 1].lower() if i + 1 < len(mots) else None
        if bas in _MOTS_LIBELLE:
            remplace = _MOTS_LIBELLE[bas]
            if remplace == "évolution" and suivant is not None:
                remplace += " " + _article(suivant, sigles)
            sortie.append(remplace)
        elif bas in sigles:
            sortie.append(mot.upper())
        else:
            sortie.append(mot)
    texte = " ".join(sortie)
    # Élision devant une voyelle : « nombre d'articles », « évolution de l'EBE ».
    texte = re.sub(
        r"\b(de|l[ae]) ([aeiouyhéèêàâîôûAEIOUYHÉ])",
        lambda m: f"{'d' if m[1] == 'de' else 'l'}'{m[2]}",
        texte,
    )
    texte = texte[:1].upper() + texte[1:]
    return f"{texte} {suffixe}" if suffixe else texte


def _article(mot: str, sigles: set[str]) -> str:
    """Article après « évolution » : « du » devant un sigle (« du CA »), « des » devant un pluriel
    (« des ventes »), sinon « de » (le genre d'un nom de colonne ne se devine pas)."""
    if mot in sigles:
        return "du"
    if len(mot) > 2 and mot[-1] in "sx":
        return "des"
    return "de"


def _libelle_donne(entree: Mapping[str, Any], texte: str) -> bool:
    """Un libellé prérempli par une règle ne compte pas. Sans origine notée (contrat d'avant le
    suivi), seul le libellé du type, tel que le prérempli le donne, est écarté."""
    origines = entree.get("origines")
    origine = origines.get("libelle") if isinstance(origines, Mapping) else None
    if origine is None:
        return texte not in LIBELLES_DES_TYPES.values()
    return origine in ("utilisateur", "import", "assistant")


def _valeur(texte: str) -> int | float | None:
    """Un nombre du CSV figé, entier quand il l'est ; `None` pour une cellule vide ou masquée."""
    n = _nombre(texte)
    if n is None:
        return None
    return int(n) if n.is_integer() and abs(n) < 2**53 else n


def _periode(forme: str, rang: int) -> str:
    if forme == "mois":
        return f"{rang // 12:04d}-{rang % 12 + 1:02d}"
    if forme == "trimestre":
        return f"{rang // 4:04d}-T{rang % 4 + 1}"
    return f"{rang:04d}"


def _axe(categorie: Colonne | None, cles: list[str]) -> tuple[list[str], list[str]]:
    """`(categories, cle de chaque ligne)` : ordre de l'analyse, sauf une date, triée par ordre
    croissant et complétée de ses périodes manquantes (`AAAA`, `AAAA-MM`, `AAAA-Tn`), et un axe
    numérique (spec 113), trié par valeur. Un nombre qui n'est pas un axe (la taille d'une
    décomposition) garde l'ordre de l'analyse."""
    if categorie is not None and categorie.role == roles.AXE:
        rangs_ = {c: math.inf if (n := _nombre(c)) is None else n for c in cles}
        return sorted(rangs_, key=lambda c: rangs_[c]), cles
    if categorie is None or categorie.type != "date":
        return list(dict.fromkeys(cles)), cles
    forme = categorie.forme
    remplies = [c.strip() for c in cles if c.strip()]
    if forme in FORMES_COMPLETEES and remplies and points(categorie) is not None:
        rangs = [_rang_periode(forme, c) for c in remplies]
        toutes = [_periode(forme, r) for r in range(min(rangs), max(rangs) + 1)]
        lignes = [
            _periode(forme, _rang_periode(forme, c.strip())) if c.strip() else c for c in cles
        ]
        return toutes, lignes
    return sorted(dict.fromkeys(cles)), cles


def _series(encodage: Mapping[str, Any], a: Analyse, lignes: list[list[str]], libelles) -> dict:
    """`{categories, series: [{nom, valeurs}]}` : une série par colonne de valeurs, ou par
    modalité de `serie` (pivot). Une clé absente vaut `None` : la courbe s'interrompt."""
    indices = {c.nom: k for k, c in enumerate(a.colonnes)}
    colonnes = {c.nom: c for c in a.colonnes}
    categorie = colonnes.get(encodage.get("categorie") or "")
    if categorie is None:
        cles = [str(i + 1) for i in range(len(lignes))]
    else:
        cles = [_cellule(ligne, indices[categorie.nom]) for ligne in lignes]
    categories, par_ligne = _axe(categorie, cles)
    valeurs = [v for v in encodage.get("valeurs") or [] if v in indices]
    serie = encodage.get("serie")
    if serie in indices and valeurs:
        noms = list(dict.fromkeys(_cellule(ligne, indices[serie]) for ligne in lignes))
        table: dict[tuple[str, str], int | float | None] = {
            (par_ligne[i], _cellule(ligne, indices[serie])): _valeur(
                _cellule(ligne, indices[valeurs[0]])
            )
            for i, ligne in enumerate(lignes)
        }
        series = [{"nom": n, "valeurs": [table.get((c, n)) for c in categories]} for n in noms]
    else:
        series = []
        for v in valeurs:
            par_cle = {
                par_ligne[i]: _valeur(_cellule(ligne, indices[v])) for i, ligne in enumerate(lignes)
            }
            series.append({"nom": libelles(v), "valeurs": [par_cle.get(c) for c in categories]})
    donnees: dict[str, Any] = {"categories": categories, "series": series}
    etiquette = encodage.get("etiquette")
    if isinstance(etiquette, str) and etiquette in indices:
        par_etiquette = {
            par_ligne[i]: _valeur(_cellule(ligne, indices[etiquette]))
            for i, ligne in enumerate(lignes)
        }
        donnees["etiquettes"] = [par_etiquette.get(c) for c in categories]
    return donnees


def _en_francais(texte: str) -> str:
    """Un nombre à la française : espace fine insécable entre les milliers, virgule décimale,
    deux décimales au plus sans zéro inutile (sous 1 : deux chiffres significatifs). Une cellule vide ou masquée reste telle quelle."""
    n = _nombre(texte)
    if n is None or n != n or n in (float("inf"), float("-inf")):
        return texte
    decimales_max = 2
    if 0 < abs(n) < 1:  # deux chiffres significatifs : 0,0035 ne devient pas « 0 »
        decimales_max = min(MAX_DECIMALES, 1 - math.floor(math.log10(abs(n))))
    entier, _, decimales = f"{abs(n):,.{decimales_max}f}".replace(",", " ").partition(".")  # noqa: RUF001
    decimales = decimales.rstrip("0")
    rendu = entier + ("," + decimales if decimales else "")
    return "-" + rendu if n < 0 and rendu.strip("0, ") else rendu  # noqa: RUF001


def _tableau(
    a: Analyse, lignes: list[list[str]], libelles, plafond: int | None = None
) -> dict[str, Any]:
    largeur = len(a.colonnes)
    plafond = config.MAX_LIGNES_TABLEAU_SUPPORT if plafond is None else plafond
    nombres = [c.type == "nombre" for c in a.colonnes]

    def cellule(ligne: list[str], k: int) -> str:
        texte = _cellule(ligne, k)
        return _en_francais(texte) if nombres[k] else texte

    return {
        "colonnes": [libelles(c.nom) for c in a.colonnes],
        "lignes": [[cellule(ligne, k) for k in range(largeur)] for ligne in lignes[:plafond]],
        "restantes": max(0, len(lignes) - plafond),
    }


def _arrondi(n: float) -> int | float:
    """Un résultat de calcul sans artefact de virgule flottante (0,1 + 0,2 vaut 0,3)."""
    n = round(n, MAX_DECIMALES)
    return int(n) if n.is_integer() and abs(n) < 2**53 else n


def _kpi_tendance(series: Mapping[str, Any]) -> dict:
    """La dernière valeur non nulle, sa période, l'écart avec la précédente non nulle et la
    courbe complétée. L'évolution, en pour cent de la précédente, est nulle si elle vaut 0."""
    categories = list(series["categories"])
    (serie,) = series["series"][:1] or [{"nom": None, "valeurs": [None] * len(categories)}]
    remplis = [(c, v) for c, v in zip(categories, serie["valeurs"], strict=True) if v is not None]
    periode, valeur = remplis[-1] if remplis else (None, None)
    precedente = remplis[-2][1] if len(remplis) >= 2 else None
    ecart = _arrondi(valeur - precedente) if valeur is not None and precedente is not None else None
    evolution = (
        _arrondi(ecart * 100 / abs(precedente)) if ecart is not None and precedente else None
    )
    return {
        "libelle": serie["nom"],
        "periode": periode,
        "valeur": valeur,
        "precedente": precedente,
        "ecart": ecart,
        "evolution_pct": evolution,
        "categories": categories,
        "valeurs": list(serie["valeurs"]),
    }


def periodes_cascade(description: str | None) -> tuple[str, str]:
    """Les deux périodes que la description d'une décomposition nomme, sinon « Départ » et
    « Arrivée ». La dernière occurrence compte : le libellé de la mesure peut dire « entre »."""
    trouvees = RE_PERIODES.findall(description or "")
    return trouvees[-1] if trouvees else LIBELLES_CASCADE


def _cascade_lisible(
    encodage: Mapping[str, Any], a: Analyse, lignes: list[list[str]], periodes: tuple[str, str]
) -> dict:
    """Du total de départ (somme de `valeur_a`) au total d'arrivée (somme de `valeur_b`), une
    étape par modalité (sa `contribution`), dans l'ordre de l'analyse."""
    indices = {c.nom: k for k, c in enumerate(a.colonnes)}

    def colonne(nom: str) -> list[int | float | None]:
        return [
            _valeur(_cellule(ligne, indices[nom])) if nom in indices else None for ligne in lignes
        ]

    def total(nom: str) -> int | float:
        return _arrondi(sum(v or 0 for v in colonne(nom)))

    categorie = encodage.get("categorie")
    noms = [
        _cellule(ligne, indices[categorie]) if categorie in indices else str(i + 1)
        for i, ligne in enumerate(lignes)
    ]
    debut, fin = COLONNES_TOTAUX
    return {
        "depart": {"libelle": periodes[0], "valeur": total(debut)},
        "etapes": [
            {"categorie": n, "valeur": v}
            for n, v in zip(noms, colonne(COLONNE_CONTRIBUTION), strict=True)
        ],
        "arrivee": {"libelle": periodes[1], "valeur": total(fin)},
    }


def _realise_objectif_lisible(
    encodage: Mapping[str, Any], a: Analyse, lignes: list[list[str]], libelles
) -> dict:
    """Le réalisé et l'objectif par catégorie, et le taux d'atteinte (nul si l'objectif vaut 0
    ou manque). Sans catégorie (une seule ligne), la catégorie est le libellé du réalisé."""
    objectif = encodage.get("objectif")
    realise = next((v for v in encodage.get("valeurs") or [] if v != objectif), None)
    series = _series({**encodage, "valeurs": [realise, objectif]}, a, lignes, libelles)
    categories, lues = series["categories"], series["series"]
    vides = [None] * len(categories)
    realises = lues[0]["valeurs"] if lues else vides
    objectifs = lues[1]["valeurs"] if len(lues) > 1 else vides
    if encodage.get("categorie") is None and realise is not None:
        categories = [libelles(realise)] * len(categories)
    return {
        "categories": categories,
        "realise": realises,
        "objectif": objectifs,
        "atteinte_pct": [
            _arrondi(r * 100 / o) if r is not None and o else None
            for r, o in zip(realises, objectifs, strict=True)
        ],
    }


def _anneau(series: Mapping[str, Any]) -> dict:
    """Spec 76 : au-delà de cinq parts nommées, garde les cinq plus grandes et regroupe le reste
    en « Autres » (six parts au plus, « Autres » toujours en dernière) ; une modalité déjà nommée
    « Autres » est gardée en dernière sans seconde « Autres »."""
    categories = list(series["categories"])
    series_lues = [dict(s) for s in series["series"]]
    etiquettes = list(series["etiquettes"]) if "etiquettes" in series else None
    reference = series_lues[0]["valeurs"] if series_lues else [None] * len(categories)

    def cle(i: int) -> tuple[bool, float]:
        return (
            reference[i] is None,
            -(reference[i] or 0) if reference[i] is not None else 0,
        )

    existant = next(
        (i for i, c in enumerate(categories) if normaliser(c).strip() == "autres"), None
    )
    if existant is not None:
        autres = existant
        autres_lignes = sorted((i for i in range(len(categories)) if i != autres), key=cle)
        ordre = [*autres_lignes, autres]
        categories = ["Autres" if i == autres else categories[i] for i in ordre]
        series_lues = [{**s, "valeurs": [s["valeurs"][i] for i in ordre]} for s in series_lues]
        if etiquettes is not None:
            etiquettes = [etiquettes[i] for i in ordre]
    elif len(categories) > 5:
        ordre = sorted(range(len(categories)), key=cle)
        top, reste = ordre[:5], ordre[5:]
        categories = [categories[i] for i in top] + ["Autres"]
        series_lues = [
            {
                **s,
                "valeurs": [
                    *[s["valeurs"][i] for i in top],
                    _arrondi(sum(s["valeurs"][i] or 0 for i in reste)),
                ],
            }
            for s in series_lues
        ]
        if etiquettes is not None:
            etiquettes = [
                *[etiquettes[i] for i in top],
                _arrondi(sum(etiquettes[i] or 0 for i in reste)),
            ]
    valeurs = series_lues[0]["valeurs"] if series_lues else []
    total = sum(v or 0 for v in valeurs)
    parts = [_arrondi((v or 0) * 100 / total) if total else 0 for v in valeurs]
    sortie: dict[str, Any] = {"categories": categories, "series": series_lues, "parts_pct": parts}
    if etiquettes is not None:
        sortie["etiquettes"] = etiquettes
    return sortie


def _etiquettes_en_pourcentage(
    donnees: dict[str, Any], encodage: dict[str, Any], a: Analyse
) -> None:
    """Spec 76 : une colonne de part en fraction (somme 1) s'affiche en pourcentage, quelle que
    soit son unité."""
    nom = encodage.get("etiquette")
    if not isinstance(nom, str) or "etiquettes" not in donnees:
        return
    colonne = next((c for c in a.colonnes if c.nom == nom), None)
    if colonne is None or not _part(colonne):
        return
    unites = dict(encodage.get("unites") or {})
    somme = _somme(colonne) or 0.0
    if (colonne.unite or "").strip() != "%":
        unites[nom] = "%"
    if abs(somme - 1) <= 0.005 + 1e-9 and abs(somme - 100) > 0.5 + 1e-9:
        donnees["etiquettes"] = [
            None if v is None else _arrondi(v * 100) for v in donnees["etiquettes"]
        ]
    encodage["unites"] = unites


def _trier_barres(series: Mapping[str, Any]) -> dict:
    """Spec 76 : barres horizontales triées par valeur décroissante, valeur vide en dernier."""
    categories = list(series["categories"])
    series_lues = [dict(s) for s in series["series"]]
    reference = series_lues[0]["valeurs"] if series_lues else [None] * len(categories)
    ordre = sorted(
        range(len(categories)),
        key=lambda i: (
            reference[i] is None,
            -(reference[i] or 0) if reference[i] is not None else 0,
        ),
    )
    sortie: dict[str, Any] = {
        "categories": [categories[i] for i in ordre],
        "series": [{**s, "valeurs": [s["valeurs"][i] for i in ordre]} for s in series_lues],
    }
    if "etiquettes" in series:
        sortie["etiquettes"] = [series["etiquettes"][i] for i in ordre]
    return sortie


def _min_max(series: Sequence[Mapping[str, Any]]) -> tuple[Any, Any]:
    """Les bornes communes des valeurs présentes (`None` sans valeur) : une échelle, calculée ici."""
    presentes = [v for s in series for v in s["valeurs"] if v is not None]
    return (min(presentes), max(presentes)) if presentes else (None, None)


def _pente_lisible(series: Mapping[str, Any]) -> dict:
    """Spec 77 : `{debut, fin, lignes: [{categorie, debut, fin}]}`, les deux périodes de l'axe."""
    categories = series["categories"]
    return {
        "debut": categories[0] if categories else None,
        "fin": categories[-1] if categories else None,
        "lignes": [
            {"categorie": s["nom"], "debut": s["valeurs"][0], "fin": s["valeurs"][-1]}
            for s in series["series"]
        ],
    }


def _carte_chaleur_lisible(series: Mapping[str, Any]) -> dict:
    """Spec 77 : `{lignes, colonnes, valeurs, min, max}`, une case absente vaut `None`."""
    lues = series["series"]
    plus_petite, plus_grande = _min_max(lues)
    return {
        "lignes": list(series["categories"]),
        "colonnes": [s["nom"] for s in lues],
        "valeurs": [[s["valeurs"][k] for s in lues] for k in range(len(series["categories"]))],
        "min": plus_petite,
        "max": plus_grande,
    }


def _petits_multiples_lisible(series: Mapping[str, Any]) -> dict:
    """Spec 77 : `{categories, panneaux: [{nom, valeurs}], min, max}`, une échelle commune."""
    plus_petite, plus_grande = _min_max(series["series"])
    return {
        "categories": list(series["categories"]),
        "panneaux": [{"nom": s["nom"], "valeurs": s["valeurs"]} for s in series["series"]],
        "min": plus_petite,
        "max": plus_grande,
    }


def _nuage_lisible(encodage: Mapping[str, Any], a: Analyse, lignes: list[list[str]], libelles):
    """Spec 77 : `{points: [{libelle, x, y}], axes}`, `x` la première mesure, `y` la seconde."""
    indices = {c.nom: k for k, c in enumerate(a.colonnes)}
    categorie = encodage.get("categorie")
    x, y = (v for v in (encodage.get("valeurs") or [])[:2] if v in indices)
    return {
        "points": [
            {
                "libelle": _cellule(ligne, indices[categorie]) if categorie in indices else "",
                "x": _valeur(_cellule(ligne, indices[x])),
                "y": _valeur(_cellule(ligne, indices[y])),
            }
            for ligne in lignes
        ],
        "axes": {"x": libelles(x), "y": libelles(y)},
        **_traits(encodage, a, lignes, libelles),
    }


def _bornes_lues(encodage: Mapping[str, Any], nom: str) -> tuple[str, str] | None:
    paire = (encodage.get("bornes") or {}).get(nom)
    return (str(paire[0]), str(paire[1])) if isinstance(paire, list) and len(paire) == 2 else None


def _reperes_lus(
    encodage: Mapping[str, Any], a: Analyse, lignes: list[list[str]], libelles
) -> list[dict[str, Any]]:
    """Spec 113 : `[{libelle, valeur}]`, une valeur par colonne de repère. Une colonne qui n'est plus
    constante (une autre modalité d'une répétition, un filtre levé) n'a pas de ligne à tracer."""
    indices = {c.nom: k for k, c in enumerate(a.colonnes)}
    lus: list[dict[str, Any]] = []
    for nom in encodage.get("reperes") or []:
        valeurs_ = {_valeur(_cellule(ligne, indices[nom])) for ligne in lignes if nom in indices}
        if len(valeurs_) == 1 and None not in valeurs_:
            lus.append({"libelle": libelles(nom), "valeur": next(iter(valeurs_))})
    return lus


def _traits(
    encodage: Mapping[str, Any],
    a: Analyse,
    lignes: list[list[str]],
    libelles,
) -> dict[str, Any]:
    """Spec 113 : les repères et la diagonale que l'encodage porte, choisis à la résolution. Une clé
    n'est écrite que si elle sert : les données d'avant la spec sont inchangées."""
    traits: dict[str, Any] = {}
    if reperes := _reperes_lus(encodage, a, lignes, libelles):
        traits["reperes"] = reperes
    if encodage.get("diagonale") in (roles.DIAGONALE_PREDIT, roles.DIAGONALE_HASARD):
        traits["diagonale"] = encodage["diagonale"]
    return traits


def _avec_axe(a: Analyse, nom: str | None) -> Analyse:
    """`a` où la catégorie dessinée, si c'est un nombre, est un axe : une courbe lue avec d'autres
    lignes (un filtre) garde ses points triés, que la règle y lise encore un axe ou non."""
    colonnes = [
        replace(c, role=roles.AXE) if c.nom == nom and c.type == "nombre" else c for c in a.colonnes
    ]
    return replace(a, colonnes=colonnes)


def _courbe_lisible(
    encodage: Mapping[str, Any], a: Analyse, lignes: list[list[str]], libelles
) -> dict[str, Any]:
    """Les séries d'une courbe, et (spec 113) son axe numérique, ses bandes et ses traits. `relie` :
    une série par modalité n'a pas de valeur à chaque abscisse, ses points se relient quand même
    (deux groupes suivis à des dates différentes)."""
    a = _avec_axe(a, encodage.get("categorie"))
    donnees = _series(encodage, a, lignes, libelles)
    colonnes = {c.nom: c for c in a.colonnes}
    noms = [v for v in encodage.get("valeurs") or [] if v in colonnes]
    axe = colonnes.get(encodage.get("categorie") or "")
    axe = axe if axe is not None and axe.type == "nombre" else None
    if axe is not None:
        donnees["axe"] = {
            "valeurs": [_valeur(c) for c in donnees["categories"]],
            "libelle": libelles(axe.nom),
            "unite": axe.unite,
        }
        if encodage.get("serie"):
            donnees["axe"]["relie"] = True
    bandes: list[dict[str, Any]] = []
    par_modalite = {k: encodage.get(k) for k in ("categorie", "serie") if encodage.get(k)}
    for rang, nom in enumerate(noms):
        if (paire := _bornes_lues(encodage, nom)) is None or not set(paire) <= colonnes.keys():
            continue
        # Une série par modalité donne une bande par modalité, dans le même ordre.
        basses, hautes = (
            _series({**par_modalite, "valeurs": [borne]}, a, lignes, libelles)["series"]
            for borne in paire
        )
        for ecart, (bas, haut) in enumerate(zip(basses, hautes, strict=True)):
            bandes.append({"serie": rang + ecart, "bas": bas["valeurs"], "haut": haut["valeurs"]})
    if bandes:
        donnees["bandes"] = bandes
    return {**donnees, **_traits(encodage, a, lignes, libelles)}


def _intervalles_lisible(
    encodage: Mapping[str, Any], a: Analyse, lignes: list[list[str]], libelles
) -> dict[str, Any]:
    """Spec 113 : `{lignes: [{categorie, valeur, bas, haut}], repere}`. Le repère est la colonne de
    repère de l'analyse, sinon la valeur sans effet de l'estimation (1 pour un rapport)."""
    estimation = str((encodage.get("valeurs") or [""])[0])
    noms = [estimation, *(_bornes_lues(encodage, estimation) or ())]
    seules = {"categorie": encodage.get("categorie"), "valeurs": noms}
    lues = _series(seules, a, lignes, libelles)
    vides = [None] * len(lues["categories"])
    valeurs_, bas, haut = ([s["valeurs"] for s in lues["series"]] + [vides] * 3)[:3]
    reperes = _reperes_lus(encodage, a, lignes, libelles)
    sans_effet = roles.sans_effet(estimation)
    if not reperes and sans_effet is not None:
        reperes = [{"libelle": "sans effet", "valeur": _arrondi(sans_effet)}]
    return {
        "lignes": [
            {"categorie": c, "valeur": v, "bas": b, "haut": h}
            for c, v, b, h in zip(lues["categories"], valeurs_, bas, haut, strict=True)
        ],
        "repere": reperes[0] if reperes else None,
    }


def _case_croisee(texte: str | None, mesure: Colonne) -> str:
    if texte is None:
        return ""
    return _en_francais(texte) if mesure.type == "nombre" else texte


def _tableau_croise(a: Analyse, lignes: list[list[str]], libelles) -> dict:
    """Spec 77 (`pivot`) : lignes, séries, mesure en tableau croisé ; une case absente reste vide."""
    premiere, seconde, mesure = a.colonnes[:3]
    lignes_croisees = list(dict.fromkeys(_cellule(ligne, 0) for ligne in lignes))
    if premiere.type == "date":
        lignes_croisees = sorted(lignes_croisees)
    colonnes = list(dict.fromkeys(_cellule(ligne, 1) for ligne in lignes))
    if seconde.type == "date":
        colonnes = sorted(colonnes)
    cases = {(_cellule(ligne, 0), _cellule(ligne, 1)): _cellule(ligne, 2) for ligne in lignes}
    corps = [
        [ligne, *(_case_croisee(cases.get((ligne, c)), mesure) for c in colonnes)]
        for ligne in lignes_croisees
    ]
    plafond = config.MAX_LIGNES_TABLEAU_SUPPORT
    return {
        "colonnes": [libelles(premiere.nom), *colonnes],
        "lignes": corps[:plafond],
        "restantes": max(0, len(corps) - plafond),
    }


def _graphique_lisible(
    graphique: Mapping[str, Any],
    tables: Mapping[str, Table],
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    regles: Masquage,
    periodes: tuple[str, str] = LIBELLES_CASCADE,
    tableau_force: bool = False,
) -> dict:
    """`tableau_force` : la diapositive passe en tableau sans transformation (répétition devenue
    impossible à la lecture)."""
    id_analyse = str(graphique.get("analyse"))
    table = tables.get(id_analyse, ([], []))
    transformation = graphique.get("transformation")
    vue: Vue | None = None
    if isinstance(transformation, str) and not tableau_force and id_analyse in tables:
        # Après le masquage du moment : une analyse devenue verrouillée ou masquée n'est pas pliée.
        brute = analyse(id_analyse, table, contrats, metriques, regles)
        essai = transformer(
            brute,
            table,
            contrats,
            metriques,
            transformation,
            graphique.get("n"),
            None,
            graphique.get("source") if isinstance(graphique.get("source"), str) else None,
            regles=regles,
        )
        vue = None if isinstance(essai, str) else essai
    if isinstance(transformation, str) and vue is None:
        # Transformation devenue impossible (contrat modifié) : tableau, sans transformation.
        tableau_force = True
    lu = _graphique_lu(graphique, tables, contrats, metriques, regles, periodes, vue, tableau_force)
    if vue is not None and lu.pop("_degrade", False):
        lu = _graphique_lu(graphique, tables, contrats, metriques, regles, periodes, None, True)
    lu.pop("_degrade", None)
    return lu


def _graphique_lu(
    graphique: Mapping[str, Any],
    tables: Mapping[str, Table],
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    regles: Masquage,
    periodes: tuple[str, str],
    vue: Vue | None,
    tableau_force: bool,
) -> dict:
    id_analyse = str(graphique.get("analyse"))
    noms, brutes = tables.get(id_analyse, ([], []))
    if vue is not None:
        noms, brutes, contrats = vue.colonnes, vue.lignes, vue.contrats
    a = analyse(id_analyse, (noms, brutes), contrats, metriques, regles)
    lignes = regles.masquer(id_analyse, [[str(c) for c in ligne] for ligne in brutes])

    libelles = _libelles_des_colonnes(a, contrats, metriques, regles)
    encodage = graphique.get("encodage") if isinstance(graphique.get("encodage"), Mapping) else {}
    encodage = dict(encodage or {})
    colonnes = {c.nom: c for c in a.colonnes}
    encodees = [
        encodage.get("categorie"),
        *(encodage.get("valeurs") or []),
        encodage.get("serie"),
        encodage.get("objectif"),
        encodage.get("etiquette"),
        *(encodage.get("reperes") or []),
        *(borne for paire in (encodage.get("bornes") or {}).values() for borne in paire),
    ]
    # Un axe ou une série désormais masqué (contrat du moment, un alias n'y change rien), une
    # colonne absente, une analyse verrouillée ou illisible : le graphique devient un tableau.
    degrade = (
        tableau_force
        or a.verrouillee
        or id_analyse not in tables
        or any(_date_incomplete(c) for c in a.colonnes if c.nom == encodage.get("categorie"))
        or any(
            n is not None and (n not in colonnes or n in a.masquees or colonnes[n].sensible)
            for n in encodees
        )
    )
    if degrade and vue is not None:
        return {"_degrade": True}
    composition = graphique.get("composition")
    sortie = {**graphique, "encodage": encodage}
    if degrade:
        sortie = {k: v for k, v in sortie.items() if k not in ("transformation", "n", "source")}
        sortie |= {
            "composition": TABLEAU,
            "candidates": [TABLEAU],
            "encodage": encodage_tableau(a),
            "mise_en_avant": None,
        }
        composition = TABLEAU
    mise_en_avant = sortie.get("mise_en_avant")
    if isinstance(mise_en_avant, str) and regles.texte(mise_en_avant) != mise_en_avant:
        sortie["mise_en_avant"] = None
    if composition == TABLEAU:
        if vue is not None and vue.transformation == transformations.PIVOT:
            sortie["donnees"] = _tableau_croise(a, lignes, libelles)
        else:
            sortie["donnees"] = _tableau(a, lignes, libelles)
    elif composition in COMPOSITIONS_TUILES:
        premiere = lignes[0] if lignes else []
        indices = {c.nom: k for k, c in enumerate(a.colonnes)}
        valeurs = [v for v in encodage.get("valeurs") or [] if v in indices]
        tuiles = [
            {"libelle": libelles(v), "valeur": _valeur(_cellule(premiere, indices[v]))}
            for v in valeurs
        ]
        # Spec 87 : un grand nombre de tuile passe en notation compacte, décidée ici.
        tuiles = [
            t | {"format": FORMAT_COMPACT} if _grand_nombre(t["valeur"]) else t for t in tuiles
        ]
        categorie = encodage.get("categorie")
        if composition == "chiffre_cle":
            tuile = tuiles[0] if tuiles else {"libelle": None, "valeur": None}
            if categorie in indices:
                tuile = {**tuile, "libelle": _cellule(premiere, indices[categorie])}
            sortie["donnees"] = tuile
        else:
            sortie["donnees"] = tuiles
    elif composition == "cascade":
        sortie["donnees"] = _cascade_lisible(encodage, a, lignes, periodes)
    elif composition == "realise_objectif":
        sortie["donnees"] = _realise_objectif_lisible(encodage, a, lignes, libelles)
    elif composition == "kpi_tendance":
        sortie["donnees"] = _kpi_tendance(_series(encodage, a, lignes, libelles))
    elif composition == "anneau":
        sortie["donnees"] = _anneau(_series(encodage, a, lignes, libelles))
    elif composition == "barres_classees":
        sortie["donnees"] = _trier_barres(_series(encodage, a, lignes, libelles))
    elif composition == "pente":
        sortie["donnees"] = _pente_lisible(_series(encodage, a, lignes, libelles))
    elif composition == "carte_chaleur":
        sortie["donnees"] = _carte_chaleur_lisible(_series(encodage, a, lignes, libelles))
    elif composition == "petits_multiples":
        sortie["donnees"] = _petits_multiples_lisible(_series(encodage, a, lignes, libelles))
    elif composition == "nuage":
        sortie["donnees"] = _nuage_lisible(encodage, a, lignes, libelles)
    elif composition == INTERVALLES:
        sortie["donnees"] = _intervalles_lisible(encodage, a, lignes, libelles)
    elif composition in COMPOSITIONS_COURBE:
        sortie["donnees"] = _courbe_lisible(encodage, a, lignes, libelles)
    else:
        sortie["donnees"] = _series(encodage, a, lignes, libelles)
    donnees = sortie.get("donnees")
    if composition != TABLEAU and isinstance(donnees, dict) and "series" in donnees:
        _etiquettes_en_pourcentage(donnees, encodage, a)
    # Spec 87 : les libellés d'aujourd'hui, aussi pour une version publiée sans eux.
    sortie["encodage"] = avec_libelles(sortie["encodage"], libelles)
    return sortie


def _libelles_des_colonnes(
    a: Analyse,
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    regles: Masquage,
):
    """Libellé de chaque colonne de l'analyse (métrique, contrat, sinon tiré du nom). Deux
    colonnes au même libellé (le prérempli dit le type, « Montant ») : leurs noms, pour que le
    lecteur distingue les séries."""
    lus = {c.nom: libelle_lu(c.nom, contrats, metriques, regles) for c in a.colonnes}
    partages = {t for t in lus.values() if list(lus.values()).count(t) > 1}

    def libelles(nom: str) -> str:
        texte = lus.get(nom, nom)
        return regles.texte(nom) if texte in partages else texte

    return libelles


def avec_libelles(encodage: Mapping[str, Any], libelles) -> dict[str, Any]:
    """Spec 87 : l'encodage porte `libelles`, le libellé de chaque colonne dessinée (les clés de
    `unites`) ; le web n'en fabrique plus à partir d'un nom de colonne."""
    unites = encodage.get("unites")
    colonnes = list(unites) if isinstance(unites, Mapping) else []
    return {**encodage, "libelles": {str(c): libelles(str(c)) for c in colonnes}}


def encodage_tableau(a: Analyse) -> dict[str, Any]:
    return encodage(a, SEULEMENT_TABLEAU, TABLEAU)


def _encadre_lu(
    encadre: Mapping[str, Any],
    tables: Mapping[str, Table],
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    regles: Masquage,
) -> dict[str, Any]:
    """Spec 78 : la valeur d'un encadré, lue dans le CSV figé et masquée par le contrat du
    moment (`null` si la colonne est masquée ou sensible), et son libellé."""
    sortie = {
        "analyse": str(encadre.get("analyse") or ""),
        "colonne": str(encadre.get("colonne") or ""),
        "ligne": encadre.get("ligne") if isinstance(encadre.get("ligne"), int) else 1,
        "valeur": None,
        "libelle": None,
        "unite": None,
    }
    id_analyse, colonne = sortie["analyse"], sortie["colonne"]
    table = tables.get(id_analyse)
    if table is None:
        return sortie
    noms, brutes = table
    a = analyse(id_analyse, table, contrats, metriques, regles)
    cible = next((c for c in a.colonnes if c.nom == colonne), None)
    lignes = regles.masquer(id_analyse, [[str(c) for c in ligne] for ligne in brutes])
    if cible is None or sortie["ligne"] < 1 or sortie["ligne"] > len(lignes):
        return sortie
    sortie["unite"] = cible.unite
    ligne = lignes[sortie["ligne"] - 1]
    indice = list(noms).index(colonne)
    cachee = a.verrouillee or cible.sensible or colonne in a.masquees or indice >= len(ligne)
    if not cachee:
        sortie["valeur"] = _valeur(ligne[indice])
        if _grand_nombre(sortie["valeur"]):
            sortie["format"] = FORMAT_COMPACT
    base = libelle_lu(colonne, contrats, metriques, regles)
    repere, type_repere = next(
        (
            (ligne[k], c.type)
            for k, c in enumerate(a.colonnes)
            if c.nom != colonne and c.type in ("date", "texte") and k < len(ligne) and ligne[k]
        ),
        (None, None),
    )
    sortie["libelle"] = f"{base}, {repere}" if repere else base
    if type_repere == "date":
        sortie["periode"] = repere
    return sortie


def _heros_lu(
    designation: Mapping[str, Any],
    tables: Mapping[str, Table],
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    regles: Masquage,
) -> dict[str, Any]:
    """Spec 78 : le chiffre héros, sa période, son écart et son évolution, calculés à la lecture."""
    sortie: dict[str, Any] = {
        "valeur": None,
        "periode": None,
        "ecart": None,
        "evolution_pct": None,
        "unite": None,
    }
    id_analyse = str(designation.get("analyse") or "")
    colonne = str(designation.get("colonne") or "")
    table = tables.get(id_analyse)
    if table is None or not colonne:
        return sortie
    noms, brutes = table
    a = analyse(id_analyse, table, contrats, metriques, regles)
    cible = next((c for c in a.colonnes if c.nom == colonne), None)
    if cible is None or a.verrouillee or cible.sensible or colonne in a.masquees:
        return sortie
    lignes = regles.masquer(id_analyse, [[str(c) for c in ligne] for ligne in brutes])
    periode = designation.get("periode")
    if not isinstance(periode, str) or periode not in noms:
        periode = next((c.nom for c in a.colonnes if c.type == "date"), None)
    if periode is not None:
        colonne_periode = next((c for c in a.colonnes if c.nom == periode), None)
        if colonne_periode is None or colonne_periode.sensible or periode in a.masquees:
            return sortie
    sortie["unite"] = cible.unite
    if periode is None:
        indice = list(noms).index(colonne)
        if lignes and indice < len(lignes[0]):
            sortie["valeur"] = _valeur(lignes[0][indice])
            if _grand_nombre(sortie["valeur"]):
                sortie["format"] = FORMAT_COMPACT
        return sortie
    encodage = {"categorie": periode, "valeurs": [colonne], "serie": None, "unites": {}}
    donnees = _series(encodage, a, lignes, lambda nom: libelle_lu(nom, contrats, metriques, regles))
    kpi = _kpi_tendance(donnees)
    sortie = {
        "valeur": kpi.get("valeur"),
        "periode": kpi.get("periode"),
        "ecart": kpi.get("ecart"),
        "evolution_pct": kpi.get("evolution_pct"),
        "unite": cible.unite,
    }
    if _grand_nombre(sortie["valeur"]):
        sortie["format"] = FORMAT_COMPACT
    return sortie


# Spec 87 : format d'un encadré ou d'un héros, écrit à la lecture ; le web l'applique.
FORMAT_COMPACT = "compact"


def _grand_nombre(valeur: Any) -> bool:
    """Un nombre assez grand pour la notation compacte (`config.SEUIL_COMPACT_ENCADRE`)."""
    return (
        isinstance(valeur, int | float)
        and not isinstance(valeur, bool)
        and abs(valeur) >= config.SEUIL_COMPACT_ENCADRE
    )


def _ecart_encadres(encadres: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """Spec 78 : l'écart entre deux encadrés de la même colonne de la même analyse, calculé à la
    lecture, avec l'unité de la colonne : du plus ancien au plus récent quand les deux sont datés
    (une hausse est positive), sinon le premier moins le second."""
    groupes: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for e in encadres:
        if not isinstance(e, Mapping) or e.get("valeur") is None:
            continue
        cle = (str(e.get("analyse") or ""), str(e.get("colonne") or ""))
        groupes.setdefault(cle, []).append(e)
    for (analyse, colonne), groupe in groupes.items():
        if len(groupe) < 2:
            continue
        premier, second = groupe[0]["valeur"], groupe[1]["valeur"]
        periodes = [str(e.get("periode") or "") for e in groupe[:2]]
        if all(periodes) and periodes[0] < periodes[1]:
            premier, second = second, premier
        if not isinstance(premier, int | float) or not isinstance(second, int | float):
            continue
        return {
            "analyse": analyse,
            "colonne": colonne,
            "valeur": _arrondi(premier - second),
            "unite": groupe[0].get("unite"),
        }
    return None


def _echelle_lue(graphiques: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """Spec 78 : bornes communes aux graphiques d'une comparaison, calculées à la lecture."""
    valeurs: list[int | float] = []

    def ajouter(v: Any) -> None:
        if isinstance(v, bool):
            return
        if isinstance(v, int | float):
            valeurs.append(v)
        elif isinstance(v, list):
            for x in v:
                ajouter(x)
        elif isinstance(v, dict):
            for x in v.values():
                ajouter(x)

    for g in graphiques:
        donnees = g.get("donnees")
        if isinstance(donnees, Mapping):
            if "series" in donnees:
                listes = [
                    s.get("valeurs") for s in donnees.get("series") or [] if isinstance(s, Mapping)
                ]
                if g.get("composition") in ("aire", "barres_empilees"):
                    # Une pile se lit sur le total de ses séries, pas sur sa plus grande part.
                    longueur = max((len(v) for v in listes if isinstance(v, list)), default=0)
                    for rang in range(longueur):
                        total = 0.0
                        present = False
                        for valeurs_serie in listes:
                            if isinstance(valeurs_serie, list) and rang < len(valeurs_serie):
                                v = valeurs_serie[rang]
                                if isinstance(v, int | float) and not isinstance(v, bool):
                                    total += v
                                    present = True
                        if present:
                            valeurs.append(_arrondi(total))
                else:
                    ajouter(listes)
                    # Spec 113 : une bande ou un seuil hors de l'échelle ne se verrait pas.
                    ajouter([[b["bas"], b["haut"]] for b in donnees.get("bandes") or []])
                    ajouter([r["valeur"] for r in donnees.get("reperes") or []])
                    if donnees.get("diagonale"):  # les deux axes ont les mêmes bornes
                        ajouter((donnees.get("axe") or {}).get("valeurs"))
            elif g.get("composition") == INTERVALLES:
                ajouter([[li["valeur"], li["bas"], li["haut"]] for li in donnees["lignes"]])
                ajouter((donnees.get("repere") or {}).get("valeur"))
            elif "panneaux" in donnees:
                ajouter(
                    [
                        p.get("valeurs")
                        for p in donnees.get("panneaux") or []
                        if isinstance(p, Mapping)
                    ]
                )
            elif "points" in donnees:
                ajouter(donnees.get("points"))
            elif "realise" in donnees:
                ajouter(donnees.get("realise"))
                ajouter(donnees.get("objectif"))
            elif "etapes" in donnees:
                ajouter(donnees.get("etapes"))
            elif "valeurs" in donnees:
                ajouter(donnees.get("valeurs"))
    if not valeurs:
        return None
    bas, haut = min(valeurs), max(valeurs)
    return {"min": min(0, bas), "max": max(0, haut)}


def lisible(
    resolu: Mapping[str, Any],
    tables: Mapping[str, Table],
    contrats: Mapping[str, Any],
    metriques: Sequence[Mapping[str, Any]],
    regles: Masquage,
    descriptions: Mapping[str, str] | None = None,
) -> dict:
    """`support.json` tel que `lire_support` le rend : chaque graphique reçoit ses `donnees`,
    masquées par `regles` (contrat du moment) ; les textes et `mise_en_avant` passent par
    `regles.texte`. Chaque graphique reçoit aussi `libelle` : la description de son analyse
    (`descriptions`), masquée puis coupée à `LONGUEUR_LIBELLE`, `None` sans description.
    `resolu` n'est pas modifié."""

    def texte(valeur: Any) -> Any:
        return regles.texte(valeur) if isinstance(valeur, str) else valeur

    def libelle_graphique(id_analyse: Any) -> str | None:
        brute = (descriptions or {}).get(id_analyse) if isinstance(id_analyse, str) else None
        if not isinstance(brute, str) or not brute.strip():
            return None
        # Masquer avant de couper : une valeur sensible coupée en deux ne sort pas.
        return regles.texte(" ".join(brute.split()))[:LONGUEUR_LIBELLE].rstrip() or None

    def periodes(id_analyse: Any) -> tuple[str, str]:
        brute = (descriptions or {}).get(id_analyse) if isinstance(id_analyse, str) else None
        debut, fin = periodes_cascade(brute if isinstance(brute, str) else None)
        return regles.texte(debut), regles.texte(fin)

    def lire_graphiques(
        d: Mapping[str, Any], tables_lues: Mapping[str, Table], tableau_force: bool = False
    ) -> list[dict]:
        return [
            {
                **_graphique_lisible(
                    g,
                    tables_lues,
                    contrats,
                    metriques,
                    regles,
                    periodes(g.get("analyse")),
                    tableau_force,
                ),
                "libelle": libelle_graphique(g.get("analyse")),
            }
            for g in d["graphiques"]
            if isinstance(g, Mapping)
        ]

    diapositives = []
    for brute in resolu.get("diapositives") or []:
        if not isinstance(brute, Mapping):
            continue
        d = dict(brute)
        for champ in TEXTES_DIAPOSITIVE:
            if champ in d:
                d[champ] = texte(d[champ])
        for liste in ("sections", "actions", "points"):
            if isinstance(d.get(liste), list):
                d[liste] = [texte(t) for t in d[liste]]
        if isinstance(d.get("encadres"), list):
            d["encadres"] = [
                _encadre_lu(e, tables, contrats, metriques, regles)
                for e in d["encadres"]
                if isinstance(e, Mapping)
            ]
            ecart = _ecart_encadres(d["encadres"])
            if ecart is not None:
                d["ecart_encadres"] = ecart
        if d.get("gabarit") == "chiffre_heros" and isinstance(d.get("heros"), Mapping):
            d["heros"] = _heros_lu(d["heros"], tables, contrats, metriques, regles)
        if d.get("gabarit") == "couverture" and "periode" in d:
            # Spec 88 : recalculée avec le contrat du moment ; une colonne de date devenue
            # sensible ou masquée, ou une analyse verrouillée, ne donne plus ses bornes.
            stockees = d.pop("periode_analyses", None)
            if isinstance(stockees, list):
                ids = [i for i in stockees if isinstance(i, str)]
            else:
                ids = _ids_resolus(resolu.get("diapositives") or [])
            periode = _periode_des_analyses(ids, tables, contrats, metriques, regles)
            if periode:
                d["periode"] = periode
            else:
                d.pop("periode")
        repetition = d.get("repetition")
        if isinstance(repetition, Mapping) and isinstance(d.get("graphiques"), list):
            # Spec 77 : une diapositive par modalité, dans l'ordre du CSV figé. Colonne devenue
            # sensible ou masquée, analyse verrouillée : une seule diapositive, en tableau.
            d.pop("repetition")
            colonne = repetition.get("colonne")
            graphiques = [g for g in d["graphiques"] if isinstance(g, Mapping)]
            id_analyse = graphiques[0].get("analyse") if len(graphiques) == 1 else None
            table = tables.get(id_analyse) if isinstance(id_analyse, str) else None
            if (
                table is not None
                and isinstance(colonne, str)
                and colonne_repetable(
                    analyse(str(id_analyse), table, contrats, metriques, regles), colonne
                )
            ):
                for rang, modalite in enumerate(modalites(table, colonne)):
                    sous = {**tables, str(id_analyse): sous_table(table, colonne, modalite)}
                    diapositives.append(
                        {
                            **d,
                            "repetition": rang,
                            "modalite": texte(modalite),
                            "graphiques": lire_graphiques(d, sous),
                        }
                    )
                continue
            d["graphiques"] = lire_graphiques(d, tables, tableau_force=True)
        elif isinstance(d.get("graphiques"), list):
            d["graphiques"] = lire_graphiques(d, tables)
        if d.get("gabarit") == "comparaison" and len(d.get("graphiques") or []) >= 2:
            echelle = _echelle_lue(d["graphiques"])
            if echelle is not None:
                d["echelle"] = echelle
        diapositives.append(d)
    return {
        **resolu,
        "titre": texte(resolu.get("titre")),
        "sous_titre": texte(resolu.get("sous_titre")),
        "diapositives": diapositives,
    }
