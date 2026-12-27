"""Calendrier du projet et périodes nommées (spec 50, partie 1).

`calendrier.json`, au niveau du projet : `{debut_exercice_mois, debut_semaine}`. Absent, le
calendrier est celui par défaut (exercice civil, semaine du lundi) et aucun fichier n'est écrit.

`lire(texte, calendrier, jour)` rend l'intervalle `(premier jour, dernier jour)` d'une période
écrite en clair, ou `None` : le code ne devine pas. Les formes absolues (`AAAA`, `AAAA-MM`,
`AAAA-MM-JJ`, `début..fin`) sont lues par `decomposition.lire_periode` (spec 37), seule lecture
de ces formes ; les mots se comparent sur la forme de la spec 24 (`valeurs.forme`). Les trimestres
et semestres nommés sans « exercice », « trimestre dernier » et « année dernière » sont civils.
"""

import re
from collections.abc import Mapping
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from constat import decomposition, valeurs
from constat.projets import ErreurProjet, ecrire_json, lire_json, projet_existant, sous

FICHIER = "calendrier.json"
SEMAINES = ("lundi", "dimanche")
DEFAUT: dict[str, Any] = {"debut_exercice_mois": 1, "debut_semaine": "lundi"}
MAX_RECONNUES = 3
# Bornes plausibles d'une année citée dans une demande (« 1500 commandes » n'est pas une période).
ANNEES_PLAUSIBLES = range(1900, 2200)
MOIS = (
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

_RE_TRIMESTRE_EXERCICE = re.compile(r"t([1-4]) exercice ([0-9]{4})")
_RE_EXERCICE = re.compile(r"exercice ([0-9]{4})")
_RE_TRIMESTRE = re.compile(r"t([1-4]) ([0-9]{4})")
_RE_SEMESTRE = re.compile(r"s([12]) ([0-9]{4})")
_RELATIVES = (
    "mois dernier",
    "ce mois",
    "trimestre dernier",
    "annee derniere",
    "12 derniers mois",
    "depuis le debut de l annee",
    "depuis le debut de l exercice",
)
# Candidats dans une demande, les plus longs d'abord : une forme longue n'est jamais découpée
# (« T1 exercice 2026 » ne donne pas aussi « 2026 »). Chaque candidat est relu par `lire`.
_NOMBRE_DATE = r"[0-9]{4}(?:-[0-9]{2}){0,2}"
_APOSTROPHE = chr(0x2019)  # apostrophe typographique
_RE_CANDIDATS = re.compile(
    r"(?<![\w-])(?<!\.\.)(?:"
    rf"{_NOMBRE_DATE}\.\.{_NOMBRE_DATE}"
    r"|t[1-4]\s+exercice\s+[0-9]{4}"
    r"|exercice\s+[0-9]{4}"
    r"|[ts][1-4]\s+[0-9]{4}"
    rf"|{_NOMBRE_DATE}"
    r"|mois\s+dernier|ce\s+mois|trimestre\s+dernier|ann[ée]e\s+derni[èe]re"
    r"|12\s+derniers\s+mois"
    r"|depuis\s+le\s+d[ée]but\s+de\s+l['" + _APOSTROPHE + r"]\s*(?:ann[ée]e|exercice)"
    r")(?!\w|\.\.|-[0-9])",
    re.IGNORECASE,
)


# --- Calendrier ----------------------------------------------------------------------------------


def valider(calendrier: object) -> dict[str, Any]:
    """Le calendrier validé (`{debut_exercice_mois, debut_semaine}`), ou un refus qui dit
    pourquoi (`ErreurProjet`). Un booléen n'est pas un mois."""
    if not isinstance(calendrier, Mapping):
        raise ErreurProjet(
            "Calendrier refusé : un objet {debut_exercice_mois, debut_semaine} est attendu."
        )
    mois = calendrier.get("debut_exercice_mois")
    if isinstance(mois, bool) or not isinstance(mois, int) or not 1 <= mois <= 12:
        raise ErreurProjet(
            "Calendrier refusé : debut_exercice_mois est le mois de début d'exercice, "
            "un entier de 1 à 12."
        )
    semaine = calendrier.get("debut_semaine")
    if semaine not in SEMAINES:
        raise ErreurProjet("Calendrier refusé : debut_semaine vaut lundi ou dimanche.")
    return {"debut_exercice_mois": mois, "debut_semaine": semaine}


def lire_calendrier(dossier: Path) -> dict[str, Any]:
    """Le calendrier du projet ; celui par défaut sans fichier, ou s'il est illisible."""
    chemin = sous(dossier, FICHIER)
    if not chemin.is_file():
        return dict(DEFAUT)
    try:
        return valider(lire_json(chemin))
    except (OSError, ValueError, ErreurProjet):
        return dict(DEFAUT)


def definir_calendrier(racine: Path, id_projet: str, calendrier: object) -> dict[str, Any]:
    """Écrit `calendrier.json` et rend le calendrier validé ; un refus n'écrit rien."""
    dossier = projet_existant(racine, id_projet)
    valide = valider(calendrier)
    ecrire_json(sous(dossier, FICHIER), valide)
    return valide


def _calendrier(calendrier: Mapping[str, Any] | None) -> dict[str, Any]:
    try:
        return valider(calendrier)
    except ErreurProjet:
        return dict(DEFAUT)


def ligne_calendrier(calendrier: Mapping[str, Any] | None) -> str:
    """La ligne de la tête (« Calendrier : exercice du 1er juillet au 30 juin ; semaine du
    lundi »), ou `""` pour le calendrier par défaut. Ne dépend pas de l'année : un exercice
    qui commence en mars finit « fin février »."""
    lu = _calendrier(calendrier)
    if lu == DEFAUT:
        return ""
    debut = lu["debut_exercice_mois"]
    precedent = (debut - 2) % 12 + 1  # mois de fin de l'exercice
    if precedent == 2:
        fin = "fin février"
    else:
        dernier = _ajouter_mois(date(2001, precedent, 1), 1) - timedelta(days=1)
        fin = f"{dernier.day} {MOIS[precedent - 1]}"
    return (
        f"Calendrier : exercice du 1er {MOIS[debut - 1]} au {fin} ; "
        f"semaine du {lu['debut_semaine']}"
    )


# --- Périodes ------------------------------------------------------------------------------------


def _ajouter_mois(jour: date, n: int) -> date:
    """Premier du mois `n` mois après celui de `jour` (`n` peut être négatif)."""
    rang = jour.year * 12 + jour.month - 1 + n
    return date(rang // 12, rang % 12 + 1, 1)


def _mois_entiers(debut: date, n: int) -> tuple[date, date]:
    """`n` mois entiers à partir du premier du mois de `debut`."""
    premier = date(debut.year, debut.month, 1)
    return premier, _ajouter_mois(premier, n) - timedelta(days=1)


def _debut_exercice(annee: int, calendrier: Mapping[str, Any]) -> date:
    return date(annee, calendrier["debut_exercice_mois"], 1)


def _exercice_en_cours(jour: date, calendrier: Mapping[str, Any]) -> date:
    debut = _debut_exercice(jour.year, calendrier)
    return debut if debut <= jour else _debut_exercice(jour.year - 1, calendrier)


def _relative(forme: str, calendrier: Mapping[str, Any], jour: date) -> tuple[date, date] | None:
    mois_courant = date(jour.year, jour.month, 1)
    trimestre_courant = date(jour.year, (jour.month - 1) // 3 * 3 + 1, 1)
    if forme == "mois dernier":
        return _mois_entiers(_ajouter_mois(mois_courant, -1), 1)
    if forme == "ce mois":
        return _mois_entiers(mois_courant, 1)
    if forme == "trimestre dernier":
        return _mois_entiers(_ajouter_mois(trimestre_courant, -3), 3)
    if forme == "annee derniere":
        return date(jour.year - 1, 1, 1), date(jour.year - 1, 12, 31)
    if forme == "12 derniers mois":
        return _mois_entiers(_ajouter_mois(mois_courant, -12), 12)
    if forme == "depuis le debut de l annee":
        return date(jour.year, 1, 1), jour
    if forme == "depuis le debut de l exercice":
        return _exercice_en_cours(jour, calendrier), jour
    return None


def _nommee(forme: str, calendrier: Mapping[str, Any]) -> tuple[date, date] | None:
    if trouve := _RE_TRIMESTRE_EXERCICE.fullmatch(forme):
        debut = _ajouter_mois(_debut_exercice(int(trouve[2]), calendrier), 3 * (int(trouve[1]) - 1))
        return _mois_entiers(debut, 3)
    if trouve := _RE_EXERCICE.fullmatch(forme):
        return _mois_entiers(_debut_exercice(int(trouve[1]), calendrier), 12)
    if trouve := _RE_TRIMESTRE.fullmatch(forme):
        return _mois_entiers(date(int(trouve[2]), 3 * int(trouve[1]) - 2, 1), 3)
    if trouve := _RE_SEMESTRE.fullmatch(forme):
        return _mois_entiers(date(int(trouve[2]), 6 * int(trouve[1]) - 5, 1), 6)
    return None


def lire(texte: str, calendrier: Mapping[str, Any], jour: date) -> tuple[date, date] | None:
    """`(premier jour, dernier jour)` de la période `texte`, bornes comprises, ou `None` pour une
    forme non reconnue ou invalide. Les formes relatives se lisent par rapport à `jour` (jamais
    l'horloge). Casse, espaces et accents omis sont tolérés."""
    if not isinstance(texte, str) or not texte.strip():
        return None
    lu = _calendrier(calendrier)
    brut = texte.strip()
    if brut[:1].isdigit() and "exercice" not in brut.lower():
        try:
            return decomposition.lire_periode(brut)
        except ErreurProjet:
            pass  # « 12 derniers mois » commence aussi par un chiffre
    forme = valeurs.forme(brut)
    try:
        return _relative(forme, lu, jour) or _nommee(forme, lu)
    except (ValueError, OverflowError):
        return None  # année hors des bornes de `date`


def reconnues(
    demande: str, calendrier: Mapping[str, Any], jour: date
) -> list[tuple[str, date, date]]:
    """Les périodes que cite `demande`, dans l'ordre, `MAX_RECONNUES` au plus : `(texte tel
    qu'écrit, premier jour, dernier jour)`. Une même période citée deux fois compte une fois."""
    if not isinstance(demande, str):
        return []
    trouvees: list[tuple[str, date, date]] = []
    for candidat in _RE_CANDIDATS.finditer(demande):
        texte = " ".join(candidat[0].split())
        intervalle = lire(texte, calendrier, jour)
        if intervalle is None:
            continue
        debut, fin = intervalle
        if debut.year not in ANNEES_PLAUSIBLES or fin.year not in ANNEES_PLAUSIBLES:
            continue
        if any(t[1:] == intervalle for t in trouvees):
            continue
        trouvees.append((texte, debut, fin))
        if len(trouvees) == MAX_RECONNUES:
            break
    return trouvees


def lignes_reconnues(demande: str, calendrier: Mapping[str, Any], jour: date) -> list[str]:
    """Les lignes de la queue du tour : « "trimestre dernier" : du 2026-07-01 au 2026-09-30 »."""
    return [
        f'"{texte}" : du {debut.isoformat()} au {fin.isoformat()}'
        for texte, debut, fin in reconnues(demande, calendrier, jour)
    ]
