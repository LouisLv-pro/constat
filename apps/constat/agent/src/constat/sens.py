"""Sens du texte d'un support (spec 31) : le code vérifie qu'une phrase dit la même chose que son
analyse. Fonctions pures, sans modèle ni lecture de fichier.

Trois contrôles sur une phrase (segment entre `.`, `;`, `:`, `!`, `?` ou deux retours à la ligne) :
direction (« recule » pour une hausse), superlatif ou pic (« mène » pour le deuxième), cause
(« grâce à » sans événement du contexte métier). Les lexiques sont des données figées ci-dessous,
comparées sur la forme normalisée (`valeurs.forme`). Un contrôle qui ne sait pas se tait : sujet
flou, négation, deux sens opposés, tournure hors lexique, analyse qui n'est ni une série ni un
classement.

Un constat est `{nature, constat}` ; `supports` y ajoute `chemin` (et `origine` pour Jev).
"""

import math
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from itertools import pairwise
from typing import Any, NamedTuple

from constat import evenements
from constat.chiffres import RE_NOMBRE
from constat.valeurs import forme

Table = Sequence[Mapping[str, Any]]
Constat = dict[str, str]

RE_PHRASE = re.compile(r"(?<!\d)\.|\.(?!\d)|[;:!?]|\n\s*\n")
RE_MOT = re.compile(r"[^\W_]+")
RE_DATE = re.compile(r"(\d{4})-(\d{2})(?:-(\d{2})(?:[T ][\d:.]+)?)?")
RE_ANNEE = re.compile(r"\d{4}")

# --- Lexique : direction ------------------------------------------------------------------------

_FINS_ER = "e|es|ent|ee|ees|er|era|eront|erait|eraient|ait|aient|ant"
_FINS_IR = "it|issent|ira|iront|irait|issait|issaient|ir|i|is|ie|ies|issant"
_FINS_CROITRE = "t|tre|ssent|ssait|ssaient|ssant|tra|tront|trait"
HAUSSE = re.compile(
    "|".join(
        [
            f"progress(?:{_FINS_ER})",
            f"augment(?:{_FINS_ER})",
            f"grimp(?:{_FINS_ER})",
            "mont(?:e|es|ent|er|era|eront|erait|ait|aient)",  # « montant » est un nom
            f"bond(?:{_FINS_IR})",
            "envol(?:e|es|ent|ees|er|era|eront|erait|ait|aient|ant)",  # « envolée » : un nom
            f"rebond(?:{_FINS_IR})",
            # « croit » (croire) s'écrit comme « croît » une fois normalisé : cette forme, et
            # « crû », ne se lisent que sur le mot accentué (`ACCENTUES_HAUSSE`).
            f"croi(?:{_FINS_CROITRE.removeprefix('t|')})",
        ]
    )
)
BAISSE = re.compile(
    "|".join(
        [
            f"recul(?:{_FINS_ER})",
            f"baiss(?:{_FINS_ER})",
            f"chut(?:{_FINS_ER})",
            f"diminu(?:{_FINS_ER})",
            f"decroi(?:{_FINS_CROITRE})",
            f"plong(?:{_FINS_ER}|eait|eaient|eant)",
            f"effondr(?:{_FINS_ER})",
            f"repli(?:{_FINS_ER})",
            "flechi(?:t|ssent|ra|ront|rait|ssait|ssaient|r|s|e|es|ssant)",
        ]
    )
)
# Formes de croître qu'un accent seul distingue de croire (« croit », « cru ») : lues sur le mot
# tel qu'écrit, en minuscules.
ACCENTUES_HAUSSE = {"croît", "crû"}

# Spec 78 : verbes courants d'un titre-constat, sans jugement de direction. Formes conjuguées
# sur la forme normalisée par `valeurs.forme` (accents retirés).
_FINS_CONSTAT = "e|es|ent|ait|aient|era|eront|erait|er|ant|ons|ez|ais|ait"
VERBES_CONSTAT = re.compile(
    "|".join(
        [
            f"devanc(?:{_FINS_CONSTAT})",
            f"port(?:{_FINS_CONSTAT})",
            "(?:tien|ten)(?:t|nent|ait|aient|dra|dront|drait|ir|ant|ons|ez|u|ue|us|ues)",
            f"men(?:{_FINS_CONSTAT})",
            f"domin(?:{_FINS_CONSTAT})",
            f"depass(?:{_FINS_CONSTAT})",
            f"culmin(?:{_FINS_CONSTAT})",
            f"distanc(?:{_FINS_CONSTAT})",
            f"creus(?:{_FINS_CONSTAT})",
            f"pes(?:{_FINS_CONSTAT})",
            f"concentr(?:{_FINS_CONSTAT})",
            f"represent(?:{_FINS_CONSTAT})",
            f"rest(?:{_FINS_CONSTAT})",
            f"recul(?:{_FINS_CONSTAT})",
            f"progress(?:{_FINS_CONSTAT})",
            f"acceler(?:{_FINS_CONSTAT})",
            "ralent(?:i|is|it|ie|ies|issent|issait|issaient|ira|iront|irait|ir|issant|issons|issez)",
            "rebond(?:i|is|it|ie|ies|issent|issait|issaient|ira|iront|irait|ir|issant|issons|issez)",
            f"chut(?:{_FINS_CONSTAT})",
            f"augment(?:{_FINS_CONSTAT})",
            f"baiss(?:{_FINS_CONSTAT})",
            f"grimp(?:{_FINS_CONSTAT})",
            f"bond(?:{_FINS_CONSTAT})",
            f"diminu(?:{_FINS_CONSTAT})",
            f"plong(?:{_FINS_CONSTAT})",
            f"effondr(?:{_FINS_CONSTAT})",
        ]
    )
)


def _verbe_constat(mots: list["Mot"]) -> bool:
    return any(VERBES_CONSTAT.fullmatch(m.f) for m in mots)


LOCUTIONS = {
    "hausse": "hausse",
    "progression": "hausse",
    "croissance": "hausse",
    "baisse": "baisse",
    "recul": "baisse",
    "repli": "baisse",
}
# Un nom qui s'écrit comme le verbe : après un déterminant, ce n'est pas le verbe.
NOMS_AMBIGUS = {"baisse", "baisses", "chute", "chutes"}
DETERMINANTS = {
    "la",
    "une",
    "cette",
    "sa",
    "leur",
    "notre",
    "votre",
    "toute",
    "les",
    "des",
    "aucune",
    "ces",
    "nos",
    "vos",
    "ses",
    "leurs",
}
NEGATIONS = {"ne", "n", "sans"}
# Articles et déterminants mis à part pour reconnaître un complément de cause qui se réduit à
# un libellé de l'analyse (« s'explique par Paris », « par le Lyon Sud »).
ARTICLES = {*DETERMINANTS, "le", "un", "l", "d", "de", "du", "des", "au", "aux"}

# --- Lexique : superlatif, pic, cause (tournures sur la forme normalisée) -----------------------

MAXIMUM = [
    ("mene",),
    ("en", "tete"),
    ("domine",),
    ("premier",),
    ("premiere",),
    ("le", "plus", "eleve"),
    ("le", "plus", "haut"),
    ("le", "plus", "fort"),
    ("le", "plus", "grand"),
    ("numero", "un"),
]
MINIMUM = [
    ("dernier",),
    ("derniere",),
    ("le", "plus", "bas"),
    ("le", "plus", "faible"),
    ("ferme", "la", "marche"),
]
# « le premier trimestre », « le dernier mois » : un rang dans le temps, pas un classement.
RANGS_DANS_LE_TEMPS = {"premier", "premiere", "dernier", "derniere"}
UNITES_DE_TEMPS = {
    "trimestre",
    "trimestres",
    "semestre",
    "semestres",
    "mois",
    "semaine",
    "semaines",
    "jour",
    "jours",
    "annee",
    "annees",
    "an",
    "ans",
    "exercice",
    "quinzaine",
}
PIC_MAXIMUM = [("pic", "en"), ("culmine", "en"), ("record", "en"), ("sommet", "en")]
PIC_MINIMUM = [("creux", "en"), ("plus", "bas", "en")]
NOMS_MOIS = (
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
MOIS = {forme(nom): rang for rang, nom in enumerate(NOMS_MOIS, start=1)}
# « dû à » s'écrit « du a » une fois normalisé : ce connecteur exige l'accent dans le texte.
CONNECTEURS = [
    ("s", "explique", "par"),
    ("sous", "l", "effet", "de"),
    ("du", "fait", "de"),
    ("en", "raison", "de"),
    ("a", "cause", "de"),
    ("grace", "a"),
    ("consequence", "de"),
    ("suite", "a"),
    ("du", "a"),
    ("due", "a"),
    ("explique",),
    ("expliquent",),
    ("entraine",),
    ("entrainent",),
    ("provoque",),
    ("provoquent",),
]


class Mot(NamedTuple):
    brut: str
    f: str
    debut: int
    fin: int


# --- Lecture d'une phrase -----------------------------------------------------------------------


def _phrases(texte: str) -> list[str]:
    return [p for p in RE_PHRASE.split(texte) if p.strip()]


def _mots(phrase: str) -> list[Mot]:
    """Les mots de la phrase avec leur forme normalisée et leur place dans le texte."""
    sortie: list[Mot] = []
    for trouve in RE_MOT.finditer(phrase):
        sortie.extend(
            Mot(trouve.group(), f, trouve.start(), trouve.end())
            for f in forme(trouve.group()).split()
        )
    return sortie


def _citation(phrase: str, mots: list[Mot], debut: int, n: int) -> str:
    return phrase[mots[debut].debut : mots[debut + n - 1].fin]


def _occurrences(fs: list[str], motifs: Iterable[Sequence[str]]) -> list[tuple[int, int]]:
    """`(rang, longueur)` des tournures trouvées, de gauche à droite, la plus longue d'abord."""
    ordonnes = sorted((list(m) for m in motifs), key=len, reverse=True)
    trouvees: list[tuple[int, int]] = []
    i = 0
    while i < len(fs):
        for motif in ordonnes:
            if fs[i : i + len(motif)] == motif:
                trouvees.append((i, len(motif)))
                i += len(motif)
                break
        else:
            i += 1
    return trouvees


def _nie(fs: list[str], debut: int) -> bool:
    """Une négation dans les trois mots qui précèdent : « ne », « n' », « sans », « aucun »,
    « pas de »."""
    fenetre = fs[max(0, debut - 3) : debut]
    if any(f in NEGATIONS or f.startswith("aucun") for f in fenetre):
        return True
    return any(a == "pas" and b == "de" for a, b in pairwise(fenetre))


def _contient(fs: list[str], cible: list[str]) -> bool:
    n = len(cible)
    return any(fs[i : i + n] == cible for i in range(len(fs) - n + 1))


def _nommes(libelles: Iterable[str], fs: list[str]) -> list[str]:
    """Les libellés nommés par la phrase (sans doublon). Un libellé contenu dans un autre libellé
    nommé (« Lyon » dans « Lyon Sud ») ne compte pas."""
    trouves: dict[str, str] = {}
    for libelle in libelles:
        cle = forme(libelle).split()
        if len(" ".join(cle)) >= 2 and _contient(fs, cle):
            trouves.setdefault(" ".join(cle), libelle)
    cles = [c.split() for c in trouves]
    gardes = [
        libelle
        for cle, libelle in trouves.items()
        if not any(autre != cle.split() and _contient(autre, cle.split()) for autre in cles)
    ]
    return gardes


# --- Lecture d'une table ------------------------------------------------------------------------


def _chaine(valeur: Any) -> str:
    return "" if valeur is None else str(valeur).strip()


def _nombre(valeur: str) -> float | None:
    try:
        nombre = float(valeur.replace(",", "."))
    except ValueError:
        return None
    return nombre if math.isfinite(nombre) else None


def _date(valeur: str) -> date | None:
    trouve = RE_DATE.fullmatch(valeur)
    if trouve is None:
        return None
    try:
        return date(int(trouve[1]), int(trouve[2]), int(trouve[3] or 1))
    except ValueError:
        return None


def _lire(table: Table) -> tuple[list[str], list[list[str]]] | None:
    if not table:
        return None
    colonnes = list(table[0])
    return colonnes, [[_chaine(ligne.get(c)) for c in colonnes] for ligne in table]


class _Structure(NamedTuple):
    colonnes: list[str]
    lignes: list[list[str]]
    dates: list[date] | None
    ambigu: bool  # des colonnes `annee` ou `mois` sans période exploitable
    numeriques: list[int]
    textes: list[int]


def _structure(table: Table) -> _Structure | None:
    lu = _lire(table)
    if lu is None:
        return None
    colonnes, lignes = lu
    noms = [forme(c) for c in colonnes]
    calendrier = {i for i, nom in enumerate(noms) if nom in ("annee", "mois")}
    dates: list[date] | None = None
    for i in range(len(colonnes)):
        lues = [_date(ligne[i]) for ligne in lignes]
        if all(d is not None for d in lues):
            dates = [d for d in lues if d is not None]
            calendrier.add(i)
            break
    if dates is None and "annee" in noms and "mois" in noms:
        annee, mois = noms.index("annee"), noms.index("mois")
        try:
            dates = [date(int(ligne[annee]), int(ligne[mois]), 1) for ligne in lignes]
        except ValueError:
            dates = None
    numeriques: list[int] = []
    textes: list[int] = []
    for i in range(len(colonnes)):
        if i in calendrier:
            continue
        renseignees = [ligne[i] for ligne in lignes if ligne[i]]
        if not renseignees:
            continue
        if all(_nombre(v) is not None for v in renseignees):
            numeriques.append(i)
        else:
            textes.append(i)
    return _Structure(
        colonnes, lignes, dates, bool(dates is None and calendrier), numeriques, textes
    )


def serie(table: Table) -> dict[str, Any] | None:
    """`{mesure, libelle, series}` quand `table` est une série : une période (colonne de dates, ou
    `annee` et `mois`), une seule colonne numérique hors calendrier, au plus une colonne de
    texte. `series` : `{libellé (ou None): [(date, valeur)]}`, triée par période, 2 points au
    moins chacune. Sinon `None`."""
    s = _structure(table)
    if s is None or s.dates is None or len(s.numeriques) != 1 or len(s.textes) > 1:
        return None
    mesure = s.numeriques[0]
    texte = s.textes[0] if s.textes else None
    groupes: dict[str | None, list[tuple[date, float]]] = {}
    for jour, ligne in zip(s.dates, s.lignes, strict=True):
        valeur = _nombre(ligne[mesure])
        if valeur is None:
            continue
        libelle = ligne[texte] if texte is not None else None
        if texte is not None and not libelle:
            continue
        groupes.setdefault(libelle, []).append((jour, valeur))
    if not groupes or any(len(points) < 2 for points in groupes.values()):
        return None
    # Deux points à la même date dans une série : libellés confondus (masqués) ou analyse qui
    # n'est pas une série. Le premier et le dernier point ne diraient rien.
    if any(len({jour for jour, _ in points}) != len(points) for points in groupes.values()):
        return None
    return {
        "mesure": s.colonnes[mesure],
        "libelle": s.colonnes[texte] if texte is not None else None,
        "series": {k: sorted(v, key=lambda p: p[0]) for k, v in groupes.items()},
    }


def classement(table: Table) -> dict[str, Any] | None:
    """`{mesure, libelle, lignes}` quand `table` est un classement : une colonne de texte, une
    colonne numérique hors calendrier, pas de période, 2 lignes au moins. Sinon `None`."""
    s = _structure(table)
    if s is None or s.dates is not None or s.ambigu:
        return None
    if len(s.numeriques) != 1 or len(s.textes) != 1:
        return None
    mesure, texte = s.numeriques[0], s.textes[0]
    lignes = [
        (ligne[texte], v)
        for ligne in s.lignes
        if ligne[texte] and (v := _nombre(ligne[mesure])) is not None
    ]
    if len(lignes) < 2:
        return None
    return {"mesure": s.colonnes[mesure], "libelle": s.colonnes[texte], "lignes": lignes}


def periode(table: Table) -> tuple[str, str] | None:
    """Première et dernière date de l'analyse (détection de la spec 16), ou `None`."""
    lu = _lire(table)
    return evenements.periode_du_resultat(*lu) if lu else None


def _fmt(valeur: float) -> str:
    if valeur == int(valeur):
        return str(int(valeur))
    return f"{valeur:.4f}".rstrip("0").rstrip(".")


# --- Direction ----------------------------------------------------------------------------------


COMPLEMENTS = {"de", "du", "des", "d"}
# Après « de » : une quantité (un nombre s'écrit en chiffres le plus souvent).
QUANTITES = {"moitie", "pres", "environ", "plus", "moins", "un", "une", "deux", "trois", "dix"}
# Adjectifs courants placés avant « baisse » ou « chute » nom (« la forte baisse »).
ADJECTIFS_AVANT = {
    "forte",
    "legere",
    "nette",
    "brusque",
    "brutale",
    "grosse",
    "petite",
    "grande",
    "nouvelle",
    "lente",
    "vive",
    "faible",
    "importante",
    "sensible",
    "premiere",
    "derniere",
}


def _est_un_nom(mots: list[Mot], i: int) -> bool:
    """« baisse » ou « chute » est un nom après un déterminant (« la baisse de TVA »), même avec un
    adjectif entre les deux et un complément derrière (« la forte baisse de TVA »). Un sujet
    féminin (« La marge baisse ») garde son verbe."""
    if i > 0 and mots[i - 1].f in DETERMINANTS:
        return True
    suivi = i + 1 < len(mots) and mots[i + 1].f in COMPLEMENTS
    if not suivi or not any(m.f in DETERMINANTS for m in mots[max(0, i - 2) : i]):
        return False
    # Relecture lot 3 : un sujet (déterminant et nom) devant, « de » et une quantité derrière :
    # « La marge baisse de 3 points » garde son verbe. Un adjectif courant entre le déterminant
    # et le mot (« la forte baisse de 3 points ») le laisse nom.
    quantite = i + 2 < len(mots) and (mots[i + 2].f[:1].isdigit() or mots[i + 2].f in QUANTITES)
    return not quantite or mots[i - 1].f in ADJECTIFS_AVANT


def _verbes(mots: list[Mot]) -> list[tuple[str, int, int]]:
    """`(sens, rang, longueur)` des verbes et locutions de hausse ou de baisse de la phrase."""
    trouves: list[tuple[str, int, int]] = []
    i = 0
    while i < len(mots):
        f = mots[i].f
        if f == "en" and i + 1 < len(mots) and mots[i + 1].f in LOCUTIONS:
            trouves.append((LOCUTIONS[mots[i + 1].f], i, 2))
            i += 2
            continue
        sens = "hausse" if HAUSSE.fullmatch(f) else "baisse" if BAISSE.fullmatch(f) else None
        if unicodedata.normalize("NFC", mots[i].brut.lower()) in ACCENTUES_HAUSSE:
            sens = "hausse"
        if sens is not None and not (f in NOMS_AMBIGUS and _est_un_nom(mots, i)):
            trouves.append((sens, i, 1))
        i += 1
    return trouves


def _sujet(
    lue: dict[str, Any], mots: list[Mot]
) -> tuple[str | None, list[tuple[date, float]]] | None:
    """La série dont parle la phrase : l'unique, ou celle du seul libellé nommé."""
    series: dict[str | None, list[tuple[date, float]]] = lue["series"]
    if len(series) == 1:
        return None, next(iter(series.values()))
    nommes = _nommes([k for k in series if k], [m.f for m in mots])
    if len(nommes) != 1:
        return None
    return nommes[0], series[nommes[0]]


def _ecarts(points: list[tuple[date, float]]) -> tuple[float, float]:
    """Dernier point moins premier, dernier point moins avant-dernier."""
    return points[-1][1] - points[0][1], points[-1][1] - points[-2][1]


def _oppose(sens: str, points: list[tuple[date, float]]) -> bool:
    """Le sens est opposé aux deux écarts, tous deux non nuls."""
    total, dernier = _ecarts(points)
    if sens == "hausse":
        return total < 0 and dernier < 0
    return total > 0 and dernier > 0


def _direction(phrase: str, mots: list[Mot], lue: dict[str, Any]) -> Constat | None:
    verbes = _verbes(mots)
    if not verbes or len({v[0] for v in verbes}) != 1:
        return None
    fs = [m.f for m in mots]
    if any(_nie(fs, rang) for _, rang, _ in verbes):
        return None
    sujet = _sujet(lue, mots)
    if sujet is None:
        return None
    libelle, points = sujet
    sens, rang, n = verbes[0]
    if not _oppose(sens, points):
        return None
    reel = "baisse" if sens == "hausse" else "monte"
    de = f" de {libelle}" if libelle else ""
    return {
        "nature": "direction",
        "constat": (
            f'"{_citation(phrase, mots, rang, n)}" : la série{de} {reel} '
            f"({_fmt(points[0][1])} → {_fmt(points[-1][1])})"
        ),
    }


# --- Superlatif et pic --------------------------------------------------------------------------


def _tournures(fs: list[str], motifs: list[tuple[str, ...]]) -> list[tuple[int, int]]:
    trouvees = _occurrences(fs, motifs)
    return [
        (i, n)
        for i, n in trouvees
        if not (fs[i] in RANGS_DANS_LE_TEMPS and fs[i + 1 : i + 2] and fs[i + 1] in UNITES_DE_TEMPS)
    ]


def _superlatif(phrase: str, mots: list[Mot], lue: dict[str, Any]) -> Constat | None:
    fs = [m.f for m in mots]
    maxima, minima = _tournures(fs, MAXIMUM), _tournures(fs, MINIMUM)
    if bool(maxima) == bool(minima):
        return None  # aucune tournure, ou les deux sens dans la même phrase
    rang, n = (maxima or minima)[0]
    if _nie(fs, rang):
        return None
    lignes: list[tuple[str, float]] = lue["lignes"]
    nommes = _nommes([libelle for libelle, _ in lignes], fs)
    if len(nommes) != 1:
        return None
    nom = forme(nommes[0])
    valeurs = [v for _, v in lignes]
    cible = max(valeurs) if maxima else min(valeurs)
    siennes = [v for libelle, v in lignes if forme(libelle) == nom]
    if cible in siennes:
        return None
    tete = next(libelle for libelle, v in lignes if v == cible)
    rang_dit = "premier" if maxima else "dernier"
    return {
        "nature": "superlatif",
        "constat": (
            f'"{_citation(phrase, mots, rang, n)}" : {nommes[0]} n\'est pas {rang_dit} '
            f"({tete} : {_fmt(cible)}, {nommes[0]} : {_fmt(siennes[0])})"
        ),
    }


def _periode_nommee(fs: list[str], i: int) -> tuple[int | None, int, int] | None:
    """`(année, mois, nombre de mots)` d'une période écrite à partir du mot `i` : « mars »,
    « mars 2026 », « 2026-03 »."""
    f = fs[i] if i < len(fs) else ""
    suivant = fs[i + 1] if i + 1 < len(fs) else ""
    if f in MOIS:
        if RE_ANNEE.fullmatch(suivant):
            return int(suivant), MOIS[f], 2
        return None, MOIS[f], 1
    if (
        RE_ANNEE.fullmatch(f)
        and len(suivant) == 2
        and suivant.isdigit()
        and 1 <= int(suivant) <= 12
    ):
        return int(f), int(suivant), 2
    return None


def _pic(phrase: str, mots: list[Mot], lue: dict[str, Any]) -> Constat | None:
    fs = [m.f for m in mots]
    declencheurs = []
    for motifs, extremum in ((PIC_MAXIMUM, "maximum"), (PIC_MINIMUM, "minimum")):
        for rang, n in _occurrences(fs, motifs):
            nommee = _periode_nommee(fs, rang + n)
            if nommee is not None:
                declencheurs.append((extremum, rang, n, nommee))
    if len(declencheurs) != 1:
        return None
    sujet = _sujet(lue, mots)
    if sujet is None:
        return None
    _, points = sujet
    extremum, rang, n, (annee, mois, longueur) = declencheurs[0]
    valeurs = [v for _, v in points]
    cible = max(valeurs) if extremum == "maximum" else min(valeurs)
    jours = [d for d, v in points if v == cible]
    if any(d.month == mois and (annee is None or d.year == annee) for d in jours):
        return None
    avec_annee = annee is not None or len({d.year for d, _ in points}) > 1
    ou = " et ".join(
        dict.fromkeys(
            f"{NOMS_MOIS[d.month - 1]} {d.year}" if avec_annee else NOMS_MOIS[d.month - 1]
            for d in jours
        )
    )
    return {
        "nature": "pic",
        "constat": (f'"{_citation(phrase, mots, rang, n + longueur)}" : le {extremum} est en {ou}'),
    }


# --- Cause --------------------------------------------------------------------------------------


def _libelles_analyse(table: Table | None) -> list[str]:
    """Les libellés de lignes de l'analyse (colonnes non numériques) : un complément de cause
    qui en nomme un est arithmétique (spéculatif sur une ligne de l'analyse)."""
    if table is None:
        return []
    s = _structure(table)
    if s is None:
        return []
    return [
        ligne[i]
        for ligne in s.lignes
        for i in range(len(s.colonnes))
        if i not in s.numeriques and ligne[i]
    ]


def _cause(
    phrase: str,
    mots: list[Mot],
    evenements_utiles: list[Any],
    libelles: Sequence[str] = (),
) -> Constat | None:
    if evenements_utiles:
        return None
    fs = [m.f for m in mots]
    for rang, n in _occurrences(fs, CONNECTEURS):
        if fs[rang : rang + n] == ["du", "a"] and mots[rang].brut.lower() != "dû":
            continue
        complement = tuple(f for f in fs[rang + n :] if f not in ARTICLES)
        if complement and any(
            complement == tuple(f for f in forme(libelle).split() if f not in ARTICLES)
            for libelle in libelles
            if libelle
        ):
            continue  # cause arithmétique : le complément se réduit à une ligne de l'analyse
        citation = _citation(phrase, mots, rang, n)
        return {
            "nature": "cause",
            "constat": f'cause affirmée sans événement du contexte métier : "{citation}"',
        }
    return None


def _evenements_utiles(table: Table | None, journal: Sequence[dict[str, Any]]) -> list[Any]:
    """Les événements du journal qui recoupent la période de l'analyse, ou tous sans période."""
    evenements_ = list(journal)
    bornes = periode(table) if table is not None else None
    return evenements.sur_periode(evenements_, *bornes) if bornes else evenements_


# --- Interface ----------------------------------------------------------------------------------


def controler(
    texte: str, table: Table | None, evenements_: Sequence[dict[str, Any]]
) -> list[Constat]:
    """Les constats de sens de `texte` contre l'analyse `table` et le journal `evenements_`.

    `table` à `None` : un texte du support entier ou d'une diapositive à deux analyses, contrôlé
    pour la cause seulement ; `evenements_` est alors déjà limité à la période voulue."""
    lue_serie = serie(table) if table is not None else None
    lue_classement = classement(table) if table is not None and lue_serie is None else None
    utiles = _evenements_utiles(table, evenements_)
    libelles = _libelles_analyse(table)
    constats: list[Constat] = []
    for phrase in _phrases(texte):
        mots = _mots(phrase)
        if not mots:
            continue
        trouves: list[Constat | None] = []
        if lue_serie is not None:
            trouves += [_direction(phrase, mots, lue_serie), _pic(phrase, mots, lue_serie)]
        if lue_classement is not None:
            trouves.append(_superlatif(phrase, mots, lue_classement))
        trouves.append(_cause(phrase, mots, utiles, libelles))
        constats.extend(c for c in trouves if c is not None)
    return constats


MIN_MOTS_A_CLASSER = 3
# Spec 55 : tournures du lexique qui font d'un titre un constat (le pic, sans sa période).
TOURNURES_CONSTAT = [
    *MAXIMUM,
    *MINIMUM,
    *((m[0],) for m in PIC_MAXIMUM),
    *(m[:-1] for m in PIC_MINIMUM),
    *CONNECTEURS,
]


def porte_un_constat(texte: str) -> bool:
    """Spec 55 (`TITRE_SUJET`) : vrai si une phrase de `texte` porte un mot du lexique (verbe ou
    locution de direction, superlatif, pic, cause). Le lexique ne sait pas tout : un faux
    « non » n'est qu'un avertissement."""
    for phrase in _phrases(texte):
        mots = _mots(phrase)
        if (
            _verbes(mots)
            or _verbe_constat(mots)
            or _tournures([m.f for m in mots], TOURNURES_CONSTAT)
        ):
            return True
    return False


def phrases_a_classer(texte: str, table: Table) -> list[str]:
    """Partie 2 (décision 0009) : les phrases de `texte` que le lexique ne lit pas, quand `table`
    est une série unique. Seules ces phrases peuvent partir chez Jev."""
    lue = serie(table)
    if lue is None or len(lue["series"]) != 1:
        return []
    return [
        phrase.strip()
        for phrase in _phrases(texte)
        if len(_mots(phrase)) >= MIN_MOTS_A_CLASSER and not _verbes(_mots(phrase))
    ]


def sans_nombres(phrase: str) -> str:
    """La phrase avec chaque nombre (et tout chiffre restant) remplacé par `N`."""

    return re.sub(r"\d+", "N", RE_NOMBRE.sub("N", phrase))


def nomme_une_valeur(phrase: str, valeurs: Iterable[str]) -> bool:
    """La phrase écrit-elle une des valeurs (sensibles) données, telle quelle ou en forme
    normalisée ?"""
    fs = [m.f for m in _mots(phrase)]
    for valeur in valeurs:
        cle = forme(valeur).split()
        if (valeur and valeur in phrase) or (
            cle and len(" ".join(cle)) >= 2 and _contient(fs, cle)
        ):
            return True
    return False


def contredit(sens_lu: str, table: Table) -> str | None:
    """Le constat quand `sens_lu` (« hausse » ou « baisse », lu par Jev) est opposé aux deux
    écarts de la série unique de `table` ; sinon `None`."""
    lue = serie(table)
    if lue is None or len(lue["series"]) != 1 or sens_lu not in ("hausse", "baisse"):
        return None
    points = next(iter(lue["series"].values()))
    if not _oppose(sens_lu, points):
        return None
    reel = "baisse" if sens_lu == "hausse" else "monte"
    return (
        f"sens jugé en {sens_lu} : la série {reel} ({_fmt(points[0][1])} → {_fmt(points[-1][1])})"
    )
