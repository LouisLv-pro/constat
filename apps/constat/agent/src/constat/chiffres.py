"""Contrôle des chiffres d'un support (spec 02, durci par la spec 07) : une fonction pure.

Un nombre écrit en chiffres est « retrouvé » si, arrondi à la précision avec laquelle il est
écrit, il égale une cellule numérique d'une des tables données (arrondie de même). Les suffixes
`%`, `k` (`K`), `M` et `Md` (`Mds`, `Mrd`) donnent une seconde lecture : `12 %` vaut 12 ou 0,12 ;
`1,2 M` vaut 1,2 ou 1 200 000. Un nombre écrit avec un signe se compare avec son signe ; sans
signe, en valeur absolue (« recule de 3 » se lit sur une cellule à -3).

Un nombre écrit nu (sans signe ni suffixe) passe aussi s'il figure tel quel dans une cellule de
texte (libellé « Agence 75 ») ou un nom de colonne ordinaire (« top 10 »). Les cellules en forme
de date et les noms de colonnes en forme d'expression (`round(ca, 1)`) ne comptent pas.
"""

import math
import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, NamedTuple

from constat import config

# Espace, espace insécable, espace fine insécable ; signe moins typographique.
_BLANC = "[ " + chr(0xA0) + chr(0x202F) + "]"
_MOINS = chr(0x2212)
# Tiret demi-cadratin : signe moins devant un nombre, sauf entre deux nombres (R5). Le
# `(?<![\w.,])` de `RE_NOMBRE` refuse déjà un signe collé à un chiffre (intervalle d'années).
_DEMI_CADRATIN = chr(0x2013)
# Un nombre isolé : ni précédé ni suivi d'une lettre ou d'un chiffre (`T1`, `B2B`, `3e`, `1er`
# sont donc ignorés), avec un suffixe d'unité éventuel, lui-même non suivi d'une lettre.
# Suffixes du plus long au plus court : `Mds` avant `Md` avant `M`.
RE_NOMBRE = re.compile(
    rf"""
    (?<![\w.,])
    (?P<signe>[+\-{_MOINS}{_DEMI_CADRATIN}])?
    (?P<entier>[0-9]{{1,3}}(?:{_BLANC}[0-9]{{3}})+|[0-9]+)
    (?P<decimales>[.,][0-9]+)?
    (?:{_BLANC}?(?P<suffixe>%|milliards?|milliers?|millions?|Mds|Mrd|Md|M|k|K)(?!\w)|(?!\w))
    """,
    re.VERBOSE,
)
# Devise accolée (R1) : après le nombre (blanc facultatif) ou juste devant.
RE_DEVISE_APRES = re.compile(rf"{_BLANC}?(?:[€$£]|(?:euros?|dollars?|EUR|USD|CHF)(?!\w))")
DEVISES_DEVANT = "€$£"
# Une mesure (points, points de pourcentage, fois, pour cent) n'est pas un rang (R4, R15).
RE_UNITE = re.compile(rf"{_BLANC}?(?:points?|pts?|pp|fois|pour{_BLANC}cent)(?!\w)")
# Spec 85 : « points », « pt », « pts » et « pp » après un nombre ouvrent les deux échelles du « % »
# (« 5,9 points » se retrouve contre 5,9 et contre 0,059).
RE_POINTS = re.compile(rf"{_BLANC}?(?:points?|pts?|pp)(?!\w)")
# Spec 101 : une durée après un entier (« 6 mois », « 29 autres jours »), un signe
# « multiplié par » juste devant, et les tournures de seuil (« plus de », « en dessous de »…) juste devant un nombre.
RE_DUREE = re.compile(
    rf"{_BLANC}(?:(?:autres|derniers|derni[èe]res|premiers|premi[èe]res){_BLANC})?"
    r"(?:secondes?|minutes?|heures?|jours?|semaines?|mois|trimestres?|semestres?|ann[ée]es?|ans?)"
    r"(?!\w)",
    re.IGNORECASE,
)
RE_FOIS_DEVANT = re.compile(chr(0xD7) + rf"{_BLANC}?$")
RE_SEUIL = re.compile(
    r"(?<!\w)(?:(?P<dessus>plus\sde|au[-\s]del[àa]\sde|au[-\s]dessus\sde|sup[ée]rieure?s?\sà)"
    r"|moins\sde|en[-\s]dessous\sde|inf[ée]rieure?s?\sà)\s[€$£]?$",
    re.IGNORECASE,
)
RE_MOT_APRES = re.compile(rf"{_BLANC}?(?P<mot>[^\W\d_]+)")
# Spec 101 (bases de calcul) : « pour 1 000 EUR de CA », « pour 100 clients » ; une devise demande
# « de » ensuite, sinon c'est un montant (« vendu pour 1 000 EUR »).
RE_POUR_DEVANT = re.compile(rf"(?<!\w)pour{_BLANC}$", re.IGNORECASE)
RE_DE_APRES = re.compile(
    rf"{_BLANC}(?:de{_BLANC}(?!(?:plus|moins)(?!\w))|d['{chr(0x2019)}])", re.IGNORECASE
)
RE_DEVISE_BASE = re.compile(RE_DEVISE_APRES.pattern, re.IGNORECASE)
# Ce qu'une base mesure : un nom au pluriel, ni une monnaie, ni une mesure, ni un adverbe.
RE_NOM_APRES = re.compile(
    rf"{_BLANC}(?!(?:points|pour|plus|moins|fois|dans|sans|vers|puis|francs|livres|yens|roubles"
    r"|roupies|pesos|dirhams|dinars|couronnes|yuans|centimes|cents)(?!\w))[^\W\d_]{3,}[sx](?!\w)",
    re.IGNORECASE,
)
# Le 100 d'un indice : « 100 = moyenne », « base 100 », « 2023 = 100 ». Une date devant le « = » est
# déjà remplacée par des blancs (`_sans_dates`).
RE_EGAL_APRES = re.compile(rf"{_BLANC}?=")
RE_INDICE_DEVANT = re.compile(
    rf"(?:(?<!\w)(?:base|indice)(?:{_BLANC}?=)?"
    rf"|(?:(?<!\w)(?:moyenne|r[ée]f[ée]rence|(?:19|20)[0-9]{{2}})|{_BLANC}{{4}}){_BLANC}?=)"
    rf"{_BLANC}?$",
    re.IGNORECASE,
)
# Un comptage (« 60 magasins ») clôt son groupe : suivi d'un complément, ou annoncé par « dont »,
# c'est un sous-ensemble.
RE_DONT_DEVANT = re.compile(rf"(?<!\w)dont{_BLANC}$", re.IGNORECASE)
RE_FIN_DE_GROUPE = re.compile(
    rf"{_BLANC}*(?:$|[,;:.()/|+{chr(0xD7)}{chr(0x2014)}{_DEMI_CADRATIN}])"
)
# Spec 102 : « 24 mois » qui désigne la période des données. Des tournures permises, jamais une liste
# d'interdits : ce qui suit ou précède autrement (« 24 mois de hausse », « amorti en 24 mois », « les
# 24 mois déficitaires ») annonce un résultat, un délai ou un sous-ensemble.
RE_PERIODE = re.compile(
    rf"{_BLANC}(?:derniers{_BLANC})?"
    r"(?P<unite>jours?|mois|trimestres?|semestres?|ans?|ann[ée]es?)(?!\w)",
    re.IGNORECASE,
)
RE_PERIODE_DEVANT = re.compile(
    rf"(?<!\w)(?<!tous{_BLANC})(?<!dans{_BLANC})(?<!depuis{_BLANC})(?:sur|des|les|ces){_BLANC}$",
    re.IGNORECASE,
)
# « 24 mois observés » se passe d'article, pas d'une approximation ni d'un sous-ensemble devant.
RE_PERIODE_DITE = re.compile(
    rf"(?:{_BLANC}(?:(?:observ|[ée]tudi|analys)[ée]e?s|de{_BLANC}donn[ée]es"
    rf"|d['{chr(0x2019)}](?:historique|observation))(?!\w))+",
    re.IGNORECASE,
)
RE_PAS_PERIODE_DEVANT = re.compile(
    rf"(?<!\w)(?:dont|depuis(?:{_BLANC}les)?|au{_BLANC}(?:moins|plus)|(?:tous|dans){_BLANC}les"
    rf"|pr[èe]s{_BLANC}de|environ|presque|jusqu['{chr(0x2019)}]à){_BLANC}$",
    re.IGNORECASE,
)
# Ni « est » ni « sont » : « les 24 mois sont déficitaires » est un résultat.
RE_PERIODE_SUITE = re.compile(
    rf"{RE_FIN_DE_GROUPE.pattern}"
    rf"|{_BLANC}(?:le|la|un|une|chaque|aucune?|et|montrent?|confirment?)(?!\w)"
    rf"|{_BLANC}l['{chr(0x2019)}]",
    re.IGNORECASE,
)
# Une phrase tournée vers l'avenir, ou une fenêtre glissante, ne parle pas des données.
RE_PAS_LES_DONNEES = re.compile(
    r"(?<!\w)(?:pr[ée]vi|projection|prochain|futur|moyennes?\smobiles?|glissant|[àa]\svenir)",
    re.IGNORECASE,
)
MOIS_PAR_UNITE = {"moi": 1, "trimestre": 3, "semestre": 6, "an": 12, "annee": 12}
DEVISES = {
    **{"€": "€", "eur": "€", "euro": "€", "euros": "€", "£": "£", "chf": "chf"},
    **{"$": "$", "usd": "$", "dollar": "$", "dollars": "$"},
}
# Liaison entre deux bornes d'un intervalle (R14) : « 2 à 5 % », « entre 2 et 5 % », tiret.
RE_LIAISON = re.compile(rf"{_BLANC}*(?:à|et|-|{_DEMI_CADRATIN}){_BLANC}*", re.IGNORECASE)
# Dates écrites dans un texte, retirées avant la recherche des nombres (R3).
_JOUR = "(?:0?[1-9]|[12][0-9]|3[01])"
_MOIS = "(?:0?[1-9]|1[0-2])"
_AN = "(?:19[0-9]{2}|20[0-9]{2}|2100)"
_MOIS_LETTRES = (
    "janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[ûu]t|septembre|octobre|novembre|d[ée]cembre"
)
# Spec 100 : les jours d'avant le dernier dans « 12 et 13 mars », « du 25 au 29 novembre » ou
# « 12, 13 et 14 mars ». Un signe, une devise ou une fraction devant en fait un nombre à prouver.
_JOURS_AVANT = rf"""
    (?<![+\-{_MOINS}{_DEMI_CADRATIN}/{DEVISES_DEVANT}])
    {_JOUR}(?:er)?(?:,{_BLANC}{_JOUR}(?:er)?)*
    (?:{_BLANC}(?:et|à|au){_BLANC}|{_BLANC}?[\-{_DEMI_CADRATIN}]{_BLANC}?)
"""
RE_DATE_TEXTE = re.compile(
    rf"""
    (?<![\w.,])
    (?:{_JOUR}/{_MOIS}/(?:{_AN}|[0-9]{{2}})
      |{_JOUR}-{_MOIS}-{_AN}
      |{_JOUR}\.{_MOIS}\.{_AN}
      |{_AN}-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12][0-9]|3[01]))?
      |{_MOIS}/{_AN}
      |(?:{_JOURS_AVANT})?{_JOUR}(?:er)?{_BLANC}(?:{_MOIS_LETTRES})(?:{_BLANC}{_AN})?)
    (?![\w/-]|[.,][0-9])
    """,
    re.VERBOSE | re.IGNORECASE,
)
# Colonnes de calendrier ou de rang (R2), nom en minuscules et sans accent.
COLONNES_CALENDRIER = frozenset(
    {"mois", "annee", "trimestre", "semaine", "jour", "rang"}
    | {"month", "year", "quarter", "week", "day", "rank"}
)
# Colonne nommée par une fonction de date de DuckDB (R13) : `month(d)`, `date_part('month', d)`,
# `datepart(...)`, `extract(month from d)`. Le mot est vérifié contre `COLONNES_CALENDRIER`.
RE_FONCTION_DATE = re.compile(
    r"""
    date_?part\s*\(\s*['"]?(?P<partie>\w+)['"]?\s*,.*\)
    |extract\s*\(\s*(?P<extrait>\w+)\s+from\s.*\)
    |(?P<fonction>\w+)\s*\(.*\)
    """,
    re.VERBOSE | re.DOTALL,
)
RE_CELLULE_NUMERIQUE = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
# Cellules en forme de date ou d'horodatage : `2026-12`, `2026-01-15`, `2026/01/15`,
# `2026-01-15T10:00`, `15/01/2026`, `15-01-2026`, `15.01.26`, `12/2026`.
RE_DATE = re.compile(
    r"\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?(?:[T ][0-9:.+\-Z]*)?"
    r"|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}"
    r"|\d{1,2}[/.-]\d{4}"
)
# Puissance de 10 de chaque suffixe : `12 %` se compare aussi à 0,12, `340 k` à 340 000.
ECHELLES = {
    None: (0,),
    "%": (0, -2),
    "k": (0, 3),
    "K": (0, 3),
    "M": (0, 6),
    "Md": (0, 9),
    "Mds": (0, 9),
    "Mrd": (0, 9),
    "millier": (0, 3),
    "milliers": (0, 3),
    "million": (0, 6),
    "millions": (0, 6),
    "milliard": (0, 9),
    "milliards": (0, 9),
}
ANNEES = range(1900, 2101)
# Une cellule au-delà de 10^100 (ou en deçà de 10^-100) n'est pas un chiffre d'analyse :
# elle est ignorée, ce qui évite tout débordement des calculs décimaux.
EXPOSANT_MAX = 100

Ligne = Mapping[str, Any]


class ColonneSeuil(NamedTuple):
    """Spec 101 : une colonne lisible de la diapositive, à laquelle un seuil se compare. `unite` :
    « % » pour une part ou un taux, vide si elle n'est pas connue ; `nom` en dit alors le sujet."""

    unite: str
    cellules: Sequence[Decimal]
    nom: str = ""


class Comptage(NamedTuple):
    """Spec 101 : `nombre` valeurs distinctes de `colonne` dans la source `table`. `cle` : la
    colonne est un identifiant, qui l'emporte sur un libellé (60 magasins, 48 noms)."""

    table: str
    colonne: str
    nombre: int
    cle: bool = True


class Periode(NamedTuple):
    """Spec 102 : ce que couvrent sans trou les dates d'une analyse montrée. `mois` : nombre de
    mois ; `jours` : nombre de jours, `None` si elles ne sont pas quotidiennes ; `grain` : les
    mois d'une date (12 pour une année), qui ne prouve aucune unité plus fine."""

    analyse: str
    mois: int | None
    jours: int | None = None
    grain: int = 1


class Contexte(NamedTuple):
    """Spec 101 : ce qui, en plus des tables d'un texte, décide d'un nombre. `sous_titre` : les
    nombres de méthode y sont exemptés. `rattachees` : tables d'autres analyses, où un nombre
    absent est cherché ; elles n'exemptent rien (ni rang, ni libellé) et ne tiennent aucun seuil.
    `comptages` : ceux des sources du texte, lus dans un sous-titre seulement. `periodes` (spec
    102) : celles des analyses que le support montre."""

    sous_titre: bool = False
    seuils: Sequence[ColonneSeuil] = ()
    rattachees: Mapping[str, Sequence[Ligne]] = {}
    comptages: Sequence[Comptage] = ()
    periodes: Sequence[Periode] = ()


SANS_CONTEXTE = Contexte()
# Spec 101 : un nombre précis porte au moins trois chiffres significatifs, un nombre rond deux au
# plus.
CHIFFRES_PRECIS = 3


def _chiffres(trouve: re.Match[str]) -> str:
    """Le nombre sans signe, sans blancs ni suffixe, décimale en point : `1 234,5` -> `1234.5`."""
    entier = re.sub(_BLANC, "", trouve["entier"])
    decimales = (trouve["decimales"] or "").replace(",", ".")
    return entier + decimales


def _mesurable(nombre: Decimal) -> Decimal | None:
    if not nombre.is_finite():
        return None
    if nombre and abs(nombre.adjusted()) > EXPOSANT_MAX:
        return None
    return nombre


def _cellule_numerique(valeur: Any) -> Decimal | None:
    if isinstance(valeur, bool):
        return None
    if isinstance(valeur, float):
        return _mesurable(Decimal(str(valeur))) if math.isfinite(valeur) else None
    if isinstance(valeur, int | Decimal):
        try:
            return _mesurable(Decimal(valeur))
        except (ArithmeticError, ValueError):
            return None
    if isinstance(valeur, str) and RE_CELLULE_NUMERIQUE.fullmatch(valeur.strip()):
        try:
            return _mesurable(Decimal(valeur.strip()))
        except (InvalidOperation, ArithmeticError):
            return None
    return None


def _est_numerique(valeur: Any) -> bool:
    """Cellule de forme numérique, même démesurée : elle ne donne jamais de jeton de texte."""
    if isinstance(valeur, bool | int | float | Decimal):
        return True
    return isinstance(valeur, str) and RE_CELLULE_NUMERIQUE.fullmatch(valeur.strip()) is not None


def _jetons(texte: str) -> set[str]:
    return {_chiffres(t) for t in RE_NOMBRE.finditer(texte)}


def _est_calendrier(nom: str) -> bool:
    """Colonne de calendrier ou de rang (R2) : nom en minuscules et sans accent, seul ou
    dans une fonction de date de DuckDB (R13)."""
    decompose = unicodedata.normalize("NFD", nom.strip().lower())
    sans_accent = "".join(c for c in decompose if not unicodedata.combining(c))
    if sans_accent in COLONNES_CALENDRIER:
        return True
    fonction = RE_FONCTION_DATE.fullmatch(sans_accent)
    if fonction is None:
        return False
    mot = fonction["fonction"] or fonction["partie"] or fonction["extrait"]
    return mot in COLONNES_CALENDRIER


def _inventaire(
    tables: Iterable[Sequence[Ligne]],
) -> tuple[list[Decimal], list[Decimal], set[str]]:
    """Valeurs (signées) des cellules numériques, les mêmes hors colonnes de calendrier ou de
    rang, et jetons des textes et en-têtes admis."""
    valeurs: set[Decimal] = set()
    ordinaires: set[Decimal] = set()
    textes: set[str] = set()
    for table in tables:
        for ligne in table:
            for colonne, valeur in ligne.items():
                nom = str(colonne)
                if "(" not in nom and ")" not in nom:
                    textes.update(_jetons(nom))
                if _est_numerique(valeur):
                    nombre = _cellule_numerique(valeur)
                    if nombre is not None:
                        valeurs.add(nombre)
                        if not _est_calendrier(nom):
                            ordinaires.add(nombre)
                elif valeur is not None:
                    brut = str(valeur).strip()
                    if not RE_DATE.fullmatch(brut):
                        textes.update(_jetons(brut))
    return list(valeurs), list(ordinaires), textes


def _est_nu(trouve: re.Match[str]) -> bool:
    return not trouve["signe"] and not trouve["suffixe"]


def _a_devise(texte: str, trouve: re.Match[str]) -> bool:
    """Devise accolée (R1) : le nombre n'est jamais « nu »."""
    if trouve.start() and texte[trouve.start() - 1] in DEVISES_DEVANT:
        return True
    return RE_DEVISE_APRES.match(texte, trouve.end()) is not None


def _entier_simple(trouve: re.Match[str]) -> int | None:
    entier = trouve["entier"]
    return int(entier) if not trouve["decimales"] and entier.isdigit() else None


def _est_annee(trouve: re.Match[str]) -> bool:
    entier = _entier_simple(trouve)
    return entier is not None and entier in ANNEES


def _borne_mesuree(texte: str, trouve: re.Match[str]) -> bool:
    """Borne basse d'un intervalle dont l'autre borne est une mesure (R14) : « 2 à 5 % »."""
    liaison = RE_LIAISON.match(texte, trouve.end())
    if liaison is None:
        return False
    suivant = RE_NOMBRE.match(texte, liaison.end())
    if suivant is None:
        return False
    return bool(
        suivant["suffixe"] or _a_devise(texte, suivant) or RE_UNITE.match(texte, suivant.end())
    )


def _est_rang(texte: str, trouve: re.Match[str], lignes: int) -> bool:
    """Petit entier de structure (R4) : de 1 à `min(lignes, MAX_RANG_EXEMPTE)` (R16), hors
    mesure (R15) et hors borne d'un intervalle mesuré (R14)."""
    entier = _entier_simple(trouve)
    if entier is None or not 1 <= entier <= min(lignes, config.MAX_RANG_EXEMPTE):
        return False
    return not RE_UNITE.match(texte, trouve.end()) and not _borne_mesuree(texte, trouve)


class _Lu(NamedTuple):
    """Un nombre écrit, prêt à comparer : sans signe ni échelle, multiplié par 10^précision."""

    attendu: Decimal
    precision: int
    signe: bool
    echelles: tuple[int, ...]


def _lu(trouve: re.Match[str], texte: str = "") -> _Lu | None:
    """`texte` (spec 85) : le texte où `trouve` a été lu ; un nombre suivi de « points » y prend
    les échelles du « % »."""
    ecrit = _chiffres(trouve)
    precision = len(ecrit.split(".")[1]) if "." in ecrit else 0
    try:
        attendu = Decimal(ecrit.replace(".", ""))
    except InvalidOperation:
        return None
    signe = trouve["signe"]
    if signe in ("-", _MOINS, _DEMI_CADRATIN):
        attendu = -attendu
    echelles = ECHELLES[trouve["suffixe"]]
    if trouve["suffixe"] is None and texte and RE_POINTS.match(texte, trouve.end()):
        echelles = ECHELLES["%"]
    return _Lu(attendu, precision, bool(signe), echelles)


def _echelle(lu: _Lu, valeur: Decimal) -> int | None:
    """La première échelle à laquelle `valeur` donne le nombre lu, ou `None`."""
    compare = valeur if lu.signe else abs(valeur)
    for echelle in lu.echelles:
        try:
            arrondi = compare.scaleb(lu.precision - echelle).to_integral_value(
                rounding=ROUND_HALF_UP
            )
        except ArithmeticError:
            continue
        if arrondi == lu.attendu:
            return echelle
    return None


def _retrouve(trouve: re.Match[str], valeurs: list[Decimal], texte: str = "") -> bool:
    lu = _lu(trouve, texte)
    return lu is not None and any(_echelle(lu, valeur) is not None for valeur in valeurs)


def _sans_dates(texte: str) -> str:
    """Le texte où chaque date (R3) devient des blancs de même longueur : les positions des
    nombres restent celles du texte d'origine (spec 29, proposition au rejeu)."""
    return RE_DATE_TEXTE.sub(lambda date: " " * len(date.group(0)), texte or "")


def chiffres_significatifs(trouve: re.Match[str]) -> int:
    """Spec 101 : ceux du nombre écrit, sans les zéros de fin : « 3 200 » et « 12,0 » en ont deux
    (sinon un comptage qui vaut 12 prouverait « 12,0 % »)."""
    return len(_chiffres(trouve).replace(".", "").strip("0"))


def _est_methode(texte: str, trouve: re.Match[str]) -> bool:
    """Spec 101 : un entier qui décrit le calcul : suivi d'une durée, ou précédé du
    signe « multiplié par »."""
    if _entier_simple(trouve) is None:
        return False
    return bool(
        RE_DUREE.match(texte, trouve.end()) or RE_FOIS_DEVANT.search(texte[: trouve.start()])
    )


def _est_base(texte: str, trouve: re.Match[str]) -> bool:
    """Spec 101 : une base de calcul, pas un résultat : une puissance de dix (100 au moins) après
    « pour » et devant ce qu'elle mesure, ou le 100 d'un indice. Une devise y est permise."""
    if not _est_nu(trouve) or trouve["decimales"]:
        return False
    chiffres_ecrits = _chiffres(trouve)
    if re.fullmatch("100+", chiffres_ecrits) is None:
        return False
    avant = texte[: trouve.start()]
    devise = RE_DEVISE_BASE.match(texte, trouve.end())
    if RE_POUR_DEVANT.search(avant):
        if devise is not None:
            return RE_DE_APRES.match(texte, devise.end()) is not None
        return RE_NOM_APRES.match(texte, trouve.end()) is not None
    if chiffres_ecrits != "100" or _a_devise(texte, trouve):
        return False
    return bool(RE_EGAL_APRES.match(texte, trouve.end()) or RE_INDICE_DEVANT.search(avant))


# Mots d'un nom de colonne qui disent « l'identité de », pas de quoi : `magasin_id`, `nom_magasin`.
MOTS_IDENTITE = frozenset({"id", "identifiant", "code", "cle", "num", "numero", "ref", "nom"})


def _designe(comptage: Comptage) -> set[str]:
    """Ce que compte un comptage : les mots de sa colonne sans ceux d'identité ; pour un
    identifiant seul (`id`), ceux de sa table."""
    mots = _mots(comptage.colonne) - MOTS_IDENTITE
    return mots or (_mots(comptage.table) if comptage.cle else set())


def comptages_tenus(
    texte: str, trouve: re.Match[str], comptages: Sequence[Comptage]
) -> list[Comptage]:
    """Spec 101 : les comptages qui donnent exactement l'entier écrit devant le nom de ce qu'ils
    comptent (« 60 magasins »), ce nom fermant son groupe. Vide sinon, et après « plus de » ou
    « dont » : ce n'est plus le compte."""
    mot = RE_MOT_APRES.match(texte, trouve.end())
    if mot is None or trouve["decimales"] or RE_FIN_DE_GROUPE.match(texte, mot.end()) is None:
        return []
    avant, compte = texte[: trouve.start()], _mots(mot["mot"])
    if not compte or RE_SEUIL.search(avant) or RE_DONT_DEVANT.search(avant):
        return []
    lies = [c for c in comptages if _designe(c) == compte]
    lies = [c for c in lies if c.cle] or lies
    return [c for c in lies if str(c.nombre) == _chiffres(trouve)]


def comptages_utiles(texte: str, contexte: Contexte) -> list[Comptage]:
    """Les comptages qui exemptent un nombre de `texte`, à figer avec la version."""
    propre = _sans_dates(texte)
    return [
        c
        for trouve, raison, _nu in _nombres(propre, set(), 0, contexte)
        if raison is not None and raison.startswith(RAISON_COMPTAGE)
        for c in comptages_tenus(propre, trouve, contexte.comptages)
    ]


def _designe_la_periode(texte: str, debut: int, fin: int) -> bool:
    """Vrai si « N mois » (`texte[debut:fin]`) est écrit comme la période des données."""
    avant = texte[:debut]
    if RE_SEUIL.search(avant) or RE_PAS_PERIODE_DEVANT.search(avant):
        return False
    phrase = re.split(r"[.;!?\n]", avant)[-1] + re.split(r"[.;!?\n]", texte[debut:])[0]
    if RE_PAS_LES_DONNEES.search(phrase):
        return False
    dite = RE_PERIODE_DITE.match(texte, fin)
    if dite is None and RE_PERIODE_DEVANT.search(avant) is None:
        return False
    return RE_PERIODE_SUITE.match(texte, dite.end() if dite else fin) is not None


def periode_tenue(texte: str, trouve: re.Match[str], periodes: Sequence[Periode]) -> str | None:
    """Spec 102 : l'analyse dont les données couvrent exactement la période écrite (« sur les 24
    mois »), dans une unité que ses dates permettent. `None` sinon, et pour une tournure qui
    n'est pas celle de la période (« 24 mois de hausse », « depuis 6 mois »)."""
    nombre, unite = _entier_simple(trouve), RE_PERIODE.match(texte, trouve.end())
    if nombre is None or unite is None:
        return None
    if not _designe_la_periode(texte, trouve.start(), unite.end()):
        return None
    (nom,) = _mots(unite["unite"])
    for periode in periodes:
        if nom == "jour":
            tenue = periode.jours == nombre
        else:
            pas = MOIS_PAR_UNITE[nom]
            tenue = pas >= periode.grain and periode.mois == nombre * pas
        if tenue:
            return periode.analyse
    return None


def _unite_ecrite(texte: str, trouve: re.Match[str]) -> str | None:
    """L'unité d'un nombre écrit : « % » (points compris), une devise, ou le mot qui suit (vide sans
    mot). `None` pour « fois », qui ne se compare à aucune colonne."""
    if trouve["suffixe"] == "%":
        return "%"
    mesure = RE_UNITE.match(texte, trouve.end())
    if mesure is not None:
        return None if mesure.group(0).strip() == "fois" else "%"
    devise = RE_DEVISE_APRES.match(texte, trouve.end())
    if devise is not None:
        return DEVISES[devise.group(0).strip().lower()]
    if trouve.start() and texte[trouve.start() - 1] in DEVISES_DEVANT:
        return texte[trouve.start() - 1]
    mot = RE_MOT_APRES.match(texte, trouve.end())
    return mot["mot"].lower() if mot is not None else ""


def _mots(nom: str) -> set[str]:
    """Les mots d'un nom de colonne ou d'unité, sans accent ni « s » final."""
    decompose = unicodedata.normalize("NFD", nom.lower())
    lisible = "".join(c for c in decompose if not unicodedata.combining(c))
    return {m.rstrip("s") for m in re.split(r"[^a-z]+", lisible) if m}


# Noms d'un montant et mots qui en font autre chose (« taux_marge », « nb_prix »).
MOTS_MONTANT = frozenset({"ca", "montant", "marge", "cout", "prix", "panier", "budget", "depense"})
MOTS_PAS_MONTANT = frozenset({"taux", "pct", "part", "nb", "nombre", "ratio", "evolution", "ecart"})


def _meme_unite(unite: str, colonne: ColonneSeuil) -> bool:
    """Un pourcentage ne se compare qu'à une colonne en « % » ; une devise, qu'à une colonne de
    cette devise, ou sans unité connue mais au nom de montant (« ca ») ; un mot (« 40
    commandes »), qu'à une colonne dont l'unité ou le nom le porte."""
    connue = colonne.unite.strip().lower()
    if unite in DEVISES.values() and not connue:
        mots = _mots(colonne.nom)
        return bool(mots & MOTS_MONTANT) and not mots & MOTS_PAS_MONTANT
    if unite == "%" or unite in DEVISES.values():
        return DEVISES.get(connue, connue) == unite
    return bool(_mots(unite) & (_mots(connue) | _mots(colonne.nom)))


def _seuil_tenu(texte: str, trouve: re.Match[str], seuils: Sequence[ColonneSeuil]) -> bool:
    """Spec 101 : un nombre rond après « plus de », « moins de »… qu'une cellule de la même unité
    dépasse strictement, signe ignoré. Sans unité écrite, rien ne dit à quoi le comparer."""
    tournure = RE_SEUIL.search(texte[: trouve.start()])
    unite = _unite_ecrite(texte, trouve)
    lu = _lu(trouve)
    if tournure is None or unite is None or lu is None:
        return False
    if not 0 < chiffres_significatifs(trouve) < CHIFFRES_PRECIS:
        return False
    # « 2 M€ » vaut 2 000 000 : contrairement à `_echelle`, une seule lecture.
    seuil = abs(lu.attendu).scaleb(max(lu.echelles) - lu.precision)
    for colonne in seuils:
        if not _meme_unite(unite, colonne):
            continue
        cellules = [abs(c) for c in colonne.cellules]
        if unite == "%" and all(c <= 1 for c in cellules):
            cellules = [c.scaleb(2) for c in cellules]  # une part écrite en fraction
        if any(c > seuil if tournure["dessus"] else c < seuil for c in cellules):
            return True
    return False


def _nombres(
    propre: str, textes: set[str], lignes: int, contexte: Contexte = SANS_CONTEXTE
) -> Iterator[tuple[re.Match[str], str | None, bool]]:
    """Règles de lecture de la spec 07, seules et communes au contrôle et aux preuves : chaque
    nombre de `propre` (dates déjà retirées), sa raison d'exemption (ou `None`) et s'il est nu."""
    for trouve in RE_NOMBRE.finditer(propre):
        nu = _est_nu(trouve) and not _a_devise(propre, trouve)
        raison = None
        if nu:
            if _est_annee(trouve):
                raison = RAISON_ANNEE
            elif contexte.sous_titre and _est_methode(propre, trouve):
                raison = RAISON_METHODE
            elif _chiffres(trouve) in textes:
                raison = RAISON_LIBELLE
            elif _est_rang(propre, trouve, lignes):
                raison = RAISON_RANG
            elif contexte.sous_titre and (
                tenus := comptages_tenus(propre, trouve, contexte.comptages)
            ):
                raison = f"{RAISON_COMPTAGE}{tenus[0].table}"
            elif (analyse := periode_tenue(propre, trouve, contexte.periodes)) is not None:
                raison = f"{RAISON_PERIODE}{analyse}"
        # Une base peut porter une devise (« pour 1 000 EUR de CA ») : elle n'est alors pas nue.
        if raison is None and contexte.sous_titre and _est_base(propre, trouve):
            raison = RAISON_METHODE
        yield trouve, raison, nu


def sans_nombres_a_prouver(texte: str) -> str:
    """`texte` sans les nombres qu'aucune analyse ne prouverait, ni leur devise accolée : seuls
    restent les années et les dates (R3). Pour un texte qui entre dans un support sans contrôle,
    comme le titre d'un document cité (spec 51) : « Budget 4,5 M€ 2026 » donne « Budget 2026 »."""
    morceaux: list[str] = []
    fin = 0
    for trouve, raison, _nu in _nombres(_sans_dates(texte), set(), 0):
        if raison is not None:
            continue
        debut, apres = trouve.start(), trouve.end()
        if debut and texte[debut - 1] in DEVISES_DEVANT:
            debut -= 1
        devise = RE_DEVISE_APRES.match(texte, apres)
        if devise is not None:
            apres = devise.end()
        morceaux.append(texte[fin:debut])
        fin = apres
    morceaux.append(texte[fin:])
    return " ".join("".join(morceaux).split())


def nombres_non_verifies(
    texte: str, tables: Sequence[Sequence[Ligne]], contexte: Contexte = SANS_CONTEXTE
) -> list[str]:
    """Les nombres de `texte` (tels qu'écrits) qu'aucune cellule numérique de `tables` ne donne.

    Ignorés : années (1900 à 2100), rangs et nombres collés à des lettres, nombres écrits nus et
    présents tels quels dans une cellule de texte ou un nom de colonne ordinaire, petits entiers
    nus de 1 au plus grand nombre de lignes. Les dates sont retirées du texte avant la recherche.
    Un nombre signé, à suffixe ou à devise ne se compare pas aux colonnes de calendrier ou de
    rang. Les petits entiers sont bornés par `config.MAX_RANG_EXEMPTE`.

    Spec 101 : `contexte` ajoute les nombres de méthode, les seuils et les analyses rattachées.
    """
    valeurs, ordinaires, textes = _inventaire(tables)
    valeurs_ailleurs, ordinaires_ailleurs, _ = _inventaire(contexte.rattachees.values())
    lignes = max((len(table) for table in tables), default=0)
    absents: list[str] = []
    propre = _sans_dates(texte)
    for trouve, raison, nu in _nombres(propre, textes, lignes, contexte):
        # Un nombre qui n'est pas nu (signe, suffixe, devise) ignore le calendrier (R2, R12).
        if (
            raison is None
            and not _retrouve(trouve, valeurs if nu else ordinaires, propre)
            and not _seuil_tenu(propre, trouve, contexte.seuils)
            and not _retrouve(trouve, valeurs_ailleurs if nu else ordinaires_ailleurs, propre)
        ):
            brut = trouve.group(0).strip()
            if brut not in absents:
                absents.append(brut)
    return absents


def rattacher(
    texte: str,
    absents: set[int],
    a_prouver: set[int],
    candidates: Mapping[str, Sequence[Ligne]],
) -> list[str]:
    """Spec 101 : les analyses de `candidates` à rattacher à `texte` pour prouver ses nombres
    `absents` (rangs dans l'ordre de `preuves`, parmi `a_prouver`, ses nombres non exemptés).

    Une analyse ne convient que si elle prouve un nombre précis du texte ; elle en prouve alors
    aussi les nombres courts. On retient celle qui prouve le plus de nombres du texte, à égalité
    la première de `candidates`, puis on recommence sur ce qui reste absent."""
    propre = _sans_dates(texte)
    nombres = list(RE_NOMBRE.finditer(propre))
    precis = {k for k in a_prouver if chiffres_significatifs(nombres[k]) >= CHIFFRES_PRECIS}
    prouves: dict[str, set[int]] = {}
    for id_analyse, table in candidates.items():
        valeurs, ordinaires, _ = _inventaire([table])
        trouves = {
            k
            for k in a_prouver
            if _retrouve(
                nombres[k],
                valeurs
                if _est_nu(nombres[k]) and not _a_devise(propre, nombres[k])
                else ordinaires,
                propre,
            )
        }
        if trouves & precis:
            prouves[id_analyse] = trouves
    retenues: list[str] = []
    reste = set(absents)
    while utiles := [i for i, trouves in prouves.items() if trouves & reste]:
        choisie = max(utiles, key=lambda i: len(prouves[i]))
        retenues.append(choisie)
        reste -= prouves[choisie]
    return retenues


# --- Spec 29 : preuve d'un nombre ---------------------------------------------------------------

RAISON_ANNEE = "année"
RAISON_LIBELLE = "écrit tel quel dans un libellé ou un nom de colonne"
RAISON_RANG = "petit entier de structure (rang, nombre d'éléments)"
RAISON_METHODE = "méthode"  # spec 101
RAISON_SEUIL = "seuil"  # spec 101
RAISON_COMPTAGE = "compté dans "  # spec 101, suivi du nom de la source
RAISON_PERIODE = "période de "  # spec 102, suivi de l'id de l'analyse
MAX_CELLULES_PREUVE = 3
MAX_COLONNES_REPERE = 3
LONGUEUR_REPERE = 40
# Suffixes qui ne changent pas l'échelle du nombre : seuls permis dans une proposition.
SANS_ECHELLE = (None, "%")

# `(analyse, rang de la ligne à partir de 1, colonne)` : vrai si la cellule ne doit pas sortir.
Cachee = Callable[[str, int, str], bool]


def texte_repere(valeur: Any) -> str | None:
    """Une cellule de texte non vide, coupée pour le repère ; `None` pour un nombre ou un vide."""
    if valeur is None or _est_numerique(valeur):
        return None
    texte = str(valeur).strip()
    return texte[:LONGUEUR_REPERE] if texte else None


def _repere(analyse: str, rang: int, ligne: Ligne, cachee: Cachee) -> dict[str, str]:
    repere: dict[str, str] = {}
    for colonne, valeur in ligne.items():
        texte = texte_repere(valeur)
        if texte is None or cachee(analyse, rang, str(colonne)):
            continue
        repere[str(colonne)] = texte
        if len(repere) == MAX_COLONNES_REPERE:
            break
    return repere


def _cellules(
    lu: _Lu, nu: bool, tables: Mapping[str, Sequence[Ligne]], cachee: Cachee
) -> tuple[bool, list[dict[str, Any]], bool]:
    """(retrouvé, cellules citables, plus de `MAX_CELLULES_PREUVE`), dans l'ordre des analyses
    puis des lignes. Une cellule cachée retrouve le nombre sans être citée."""
    retrouve = False
    cellules: list[dict[str, Any]] = []
    for analyse, table in tables.items():
        for rang, ligne in enumerate(table, start=1):
            for colonne, valeur in ligne.items():
                nom = str(colonne)
                if not nu and _est_calendrier(nom):
                    continue
                nombre = _cellule_numerique(valeur) if _est_numerique(valeur) else None
                if nombre is None or _echelle(lu, nombre) is None:
                    continue
                retrouve = True
                if cachee(analyse, rang, nom):
                    continue
                if len(cellules) == MAX_CELLULES_PREUVE:
                    return True, cellules, True
                cellules.append(
                    {
                        "analyse": analyse,
                        "colonne": nom,
                        "ligne": rang,
                        "repere": _repere(analyse, rang, ligne, cachee),
                    }
                )
    return retrouve, cellules, False


def _jamais(_analyse: str, _rang: int, _colonne: str) -> bool:
    return False


def preuves(
    texte: str,
    tables: Mapping[str, Sequence[Ligne]],
    cachee: Cachee | None = None,
    positions: bool = False,
    contexte: Contexte = SANS_CONTEXTE,
) -> list[dict[str, Any]]:
    """Spec 29 : une entrée par nombre de `texte`, dans l'ordre, lue avec les règles de
    `nombres_non_verifies` (un nombre `absent` ici est exactement un nombre qu'elle rend).

    `{nombre, etat, cellules, plusieurs?, raison?}` : `nombre` tel qu'écrit ; `etat` vaut
    `retrouve`, `exempte` (avec `raison`) ou `absent` ; `cellules` (3 au plus) :
    `{analyse, colonne, ligne, repere}`, `ligne` comptée à partir de 1, `repere` les cellules de
    texte de la ligne (3 colonnes, 40 caractères chacune). `cachee` (colonnes sensibles) : une
    cellule cachée prouve le nombre sans être citée, et n'entre dans aucun repère.
    `positions` (spec 40) : ajoute `debut` et `fin`, indices de `nombre` dans `texte`.
    `contexte` (spec 101) : comme dans `nombres_non_verifies`.
    """
    cachee = cachee or _jamais
    _, _, textes = _inventaire(tables.values())
    lignes = max((len(table) for table in tables.values()), default=0)
    sortie: list[dict[str, Any]] = []
    propre = _sans_dates(texte)
    for trouve, raison, nu in _nombres(propre, textes, lignes, contexte):
        entree: dict[str, Any] = {"nombre": trouve.group(0).strip(), "cellules": []}
        if positions:
            brut = trouve.group(0)
            entree["debut"] = trouve.start() + len(brut) - len(brut.lstrip())
            entree["fin"] = entree["debut"] + len(entree["nombre"])
        lu = _lu(trouve, propre)
        if raison is not None:
            entree.update(etat="exempte", raison=raison)
        elif lu is None:
            entree["etat"] = "absent"
        else:
            retrouve, cellules, plusieurs = _cellules(lu, nu, tables, cachee)
            if not retrouve and _seuil_tenu(propre, trouve, contexte.seuils):
                entree.update(etat="exempte", raison=RAISON_SEUIL)
                sortie.append(entree)
                continue
            if not retrouve:
                retrouve, cellules, plusieurs = _cellules(lu, nu, contexte.rattachees, cachee)
            entree.update(etat="retrouve" if retrouve else "absent", cellules=cellules)
            if plusieurs:
                entree["plusieurs"] = True
        sortie.append(entree)
    return sortie


def colonnes_des_nombres(texte: str, table: Sequence[Ligne]) -> list[tuple[str, list[str]]]:
    """Spec 86 : chaque nombre non exempté de `texte` (tel qu'écrit, dans l'ordre) et les colonnes
    de `table` dont une cellule le donne, dans l'ordre des colonnes. Mêmes règles de lecture que
    `preuves` (années, rangs et libellés exemptés ; un nombre signé, à suffixe ou à devise ignore
    le calendrier), mais toutes les cellules sont parcourues, sans `MAX_CELLULES_PREUVE`."""
    _, _, textes = _inventaire([table])
    noms = list(dict.fromkeys(str(colonne) for ligne in table for colonne in ligne))
    sortie: list[tuple[str, list[str]]] = []
    propre = _sans_dates(texte)
    for trouve, raison, nu in _nombres(propre, textes, len(table)):
        lu = _lu(trouve, propre)
        if raison is not None or lu is None:
            continue
        colonnes: list[str] = []
        for nom in noms:
            if not nu and _est_calendrier(nom):
                continue
            for ligne in table:
                valeur = ligne.get(nom)
                nombre = _cellule_numerique(valeur) if _est_numerique(valeur) else None
                if nombre is not None and _echelle(lu, nombre) is not None:
                    colonnes.append(nom)
                    break
        sortie.append((trouve.group(0).strip(), colonnes))
    return sortie


def _signe(valeur: Decimal) -> int:
    return (valeur > 0) - (valeur < 0)


def _ecrire(trouve: re.Match[str], valeur: Decimal) -> str:
    """`valeur` (positive) écrite comme le nombre trouvé : décimales, séparateurs."""
    decimales = trouve["decimales"] or ""
    precision = max(len(decimales) - 1, 0)
    arrondi = valeur.quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP)
    entier, _, fraction = format(arrondi, "f").partition(".")
    blanc = re.search(_BLANC, trouve["entier"])
    if blanc is not None:
        groupes = [entier[max(i - 3, 0) : i] for i in range(len(entier), 0, -3)]
        entier = blanc.group(0).join(reversed(groupes))
    return entier + (decimales[0] + fraction if precision else "")


# --- Spec 51 : écriture d'un nombre, pour le retrouver dans un document -------------------------

# Suffixe d'échelle ramené à une seule forme : `M`, `million` et `millions` s'écrivent pareil.
SUFFIXES_CANONIQUES = {
    "%": "%",
    "k": "k",
    "K": "k",
    "millier": "k",
    "milliers": "k",
    "M": "M",
    "million": "M",
    "millions": "M",
    "Md": "Md",
    "Mds": "Md",
    "Mrd": "Md",
    "milliard": "Md",
    "milliards": "Md",
}


def ecriture(trouve: re.Match[str]) -> tuple[str, str, str]:
    """Un nombre lu par `RE_NOMBRE` comme `(signe, chiffres, échelle)` : mêmes chiffres, mêmes
    décimales, séparateurs de milliers et virgule ou point indifférents, même suffixe d'échelle
    (ou son absence). Aucune comparaison de valeur : `4,2 M` n'est ni `4,25 M` ni `4 200 000`."""
    negatif = trouve["signe"] in ("-", _MOINS, _DEMI_CADRATIN)
    return "-" if negatif else "", _chiffres(trouve), SUFFIXES_CANONIQUES.get(trouve["suffixe"], "")


def ecritures(texte: str) -> set[tuple[str, str, str]]:
    """Les écritures (`ecriture`) des nombres de `texte`, dates retirées (comme au contrôle)."""
    return {ecriture(t) for t in RE_NOMBRE.finditer(_sans_dates(texte))}


def proposer(texte: str, remplacements: Mapping[int, tuple[Any, Any]]) -> str | None:
    """Spec 29 : `texte` où le i-ème nombre (ordre de `preuves`) prend sa nouvelle valeur
    (`{i: (ancienne cellule, nouvelle cellule)}`), écrite comme l'ancienne : décimales,
    séparateurs, signe, `%` ou devise gardés. `None` si un nombre ne s'y prête pas : suffixe
    d'échelle (`k`, `M`, `Md`...), signe changé, ancienne cellule qui ne le donnait pas."""
    trouves = list(RE_NOMBRE.finditer(_sans_dates(texte)))
    if not remplacements or any(not 0 <= i < len(trouves) for i in remplacements):
        return None
    morceaux: list[str] = []
    fin = 0
    for i, trouve in enumerate(trouves):
        if i not in remplacements:
            continue
        ancienne, nouvelle = (_cellule_numerique(v) for v in remplacements[i])
        lu = _lu(trouve)
        if ancienne is None or nouvelle is None or lu is None:
            return None
        if trouve["suffixe"] not in SANS_ECHELLE or _signe(ancienne) != _signe(nouvelle):
            return None
        echelle = _echelle(lu, ancienne)
        if echelle is None:
            return None
        debut = trouve.start("entier")
        morceaux += [texte[fin:debut], _ecrire(trouve, abs(nouvelle).scaleb(-echelle))]
        fin = trouve.end("decimales") if trouve["decimales"] else trouve.end("entier")
    return "".join([*morceaux, texte[fin:]])
