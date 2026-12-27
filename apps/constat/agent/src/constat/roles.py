"""Rôles d'une colonne de nombres dans un graphique (spec 113, décision 0038).

Une analyse statistique porte des nombres qui ne sont pas des mesures : l'abscisse d'une courbe
(`axe`), les deux bornes d'une estimation (`borne`), un seuil (`repere`). Le rôle se lit dans les
valeurs ; le nom ne fait que départager. Fonctions pures, sur des noms et des nombres (`None` pour
une cellule vide) : ni contrat, ni masquage, ni dessin.
"""

import re
from collections.abc import Mapping, Sequence
from itertools import pairwise

from constat.contrats import normaliser

AXE, BORNE, REPERE = "axe", "borne", "repere"

Valeurs = Sequence[float | None]

MOTS_REPERE = frozenset(
    {"seuil", "repere", "reference", "limite", "plafond", "plancher", "hasard", "theorique"}
)
MOTS_BAS = frozenset(
    {"bas", "basse", "inf", "inferieur", "inferieure", "low", "lower", "min", "minimum"}
)
MOTS_HAUT = frozenset(
    {"haut", "haute", "sup", "superieur", "superieure", "high", "upper", "max", "maximum"}
)
# Centiles symétriques : `ps30_p10` ne va qu'avec `ps30_p90`, `prix_q1` qu'avec `prix_q3`.
CENTILES = {
    **{"p1": "p99", "p2": "p98", "p5": "p95", "p05": "p95", "p10": "p90", "p20": "p80"},
    **{"p25": "p75", "q1": "q3", "q10": "q90", "q25": "q75", "d1": "d9"},
}
# Mots d'une paire de bornes qui ne disent pas de quelle mesure : « ic95_bas », « borne_haute ».
MOTS_CONFIANCE = frozenset(
    {"ic", "ci", "ic90", "ic95", "ic99", "ci95", "borne", "intervalle", "conf", "confiance"}
)
MOTS_INTERVALLE = MOTS_CONFIANCE | {"90", "95", "99", "pct", "eur"}
MOTS_EFFECTIF = frozenset({"n", "nb", "nombre", "effectif", "effectifs", "count", "compte"})
# Un numéro d'ordre ou l'identifiant d'une chose : rien n'est entre deux plis ou deux magasins.
MOTS_RANG = frozenset(
    {
        *("pli", "fold", "rang", "ordre", "numero", "num", "index", "groupe", "cluster", "classe"),
        *("code", "ref", "lot", "magasin", "agence", "site", "client", "produit", "article"),
        *("commande", "contrat", "dossier", "departement", "patient", "patiente", "moteur"),
    }
)
# Une grandeur qui s'écoule ou se règle : une abscisse, même quand deux groupes n'ont aucune valeur
# en commun (les dates d'événement d'une courbe de survie).
MOTS_ABSCISSE = frozenset(
    {
        *("jour", "jours", "semaine", "semaines", "mois", "trimestre", "an", "ans", "annees"),
        *("heure", "heures", "minute", "minutes", "seconde", "secondes", "temps", "duree"),
        *("delai", "age", "anciennete", "suivi", "cycle", "cycles", "iteration", "iterations"),
        *("seuil", "dose", "distance", "profondeur", "temperature"),
    }
)
# Valeur sans effet d'une estimation : 1 pour un rapport, 0 pour un écart.
MOTS_RAPPORT = frozenset({"rapport", "ratio", "hr", "odds", "rr"})
MOTS_ECART = frozenset({"ecart", "difference", "diff", "effet", "coefficient", "coef", "delta"})
MOTS_PREDIT = frozenset(
    {
        *("predit", "predite", "predits", "predites", "prediction", "predictions"),
        *("prevu", "prevue", "prevus", "prevues", "prevision", "previsions"),
        *("estime", "estimee", "estimes", "estimees", "modele", "modeles"),
        *("annonce", "annoncee", "annonces", "annoncees"),
        *("attendu", "attendue", "attendus", "attendues"),
    }
)
MOTS_OBSERVE = frozenset(
    {
        *("reel", "reelle", "reels", "reelles", "vrai", "vraie", "vrais", "vraies"),
        *("observe", "observee", "observes", "observees"),
        *("constate", "constatee", "constates", "constatees"),
        *("realise", "realisee", "realises", "realisees"),
    }
)
MOTS_VRAIS_POSITIFS = frozenset({"tpr", "rappel", "sensibilite"})

DIAGONALE_PREDIT = "prédit = observé"
DIAGONALE_HASARD = "hasard"
MIN_POINTS_AXE = 3


def mots(nom: str) -> list[str]:
    """Les mots d'un nom de colonne, dans l'ordre, sans casse ni accent."""
    return [m for m in re.split(r"[^a-z0-9]+", normaliser(nom)) if m]


def est_repere(nom: str, valeurs: Valeurs) -> bool:
    """Un nombre identique sur toutes les lignes (deux au moins), au nom de seuil."""
    return (
        len(valeurs) >= 2
        and None not in valeurs
        and len(set(valeurs)) == 1
        and bool(MOTS_REPERE & set(mots(nom)))
    )


def _paires(noms: Sequence[str]) -> list[tuple[str, str, frozenset[str]]]:
    """Les couples `(basse, haute, mots communs)` : le même nom, au mot de la borne près. Un centile
    ne va qu'avec son symétrique."""
    hautes: dict[tuple[str, ...], str] = {}
    for nom in noms:
        decoupe = mots(nom)
        if MOTS_HAUT & set(decoupe):
            hautes.setdefault(tuple(m for m in decoupe if m not in MOTS_HAUT), nom)
    par_mots = {tuple(mots(nom)): nom for nom in noms}
    paires: list[tuple[str, str, frozenset[str]]] = []
    for nom in noms:
        decoupe = mots(nom)
        radical = tuple(m for m in decoupe if m not in MOTS_BAS)
        if len(radical) < len(decoupe) and radical in hautes:
            paires.append((nom, hautes.pop(radical), frozenset(radical)))
        elif CENTILES.keys() & set(decoupe):
            symetrique = par_mots.get(tuple(CENTILES.get(m, m) for m in decoupe))
            if symetrique is not None:
                paires.append((nom, symetrique, frozenset(decoupe) - CENTILES.keys()))
    return paires


def _encadre(estimation: Valeurs, bas: Valeurs, haut: Valeurs) -> bool:
    """`bas <= estimation <= haut` sur chaque ligne remplie, une ligne au moins, et un intervalle
    qui n'est pas réduit à un point partout."""
    remplies = [
        (e, b, h)
        for e, b, h in zip(estimation, bas, haut, strict=True)
        if e is not None and b is not None and h is not None
    ]
    return all(b <= e <= h for e, b, h in remplies) and any(b < h for _, b, h in remplies)


def _partages(propres: frozenset[str], nom: str) -> int:
    """Combien de mots de la paire se retrouvent dans `nom`, abréviation comprise (`obs` pour
    `observee`)."""
    lus = mots(nom)
    return sum(any(m == lu or (len(m) >= 3 and lu.startswith(m)) for lu in lus) for m in propres)


def bornes(
    colonnes: Mapping[str, Valeurs], unites: Mapping[str, str | None] | None = None
) -> dict[str, tuple[str, str]]:
    """`{estimation: (basse, haute)}`. La paire nomme sa mesure (`prix_min` : un prix) ou se dit
    intervalle (`ic95_bas`, `ic95_bas_mw`, `borne_basse`, `min`) : elle va alors à la mesure la plus
    proche, jamais à un effectif. Une estimation ne sert qu'à une paire et a la même unité, si les deux sont
    connues."""
    unites = unites or {}
    noms = list(colonnes)
    paires = _paires(noms)
    prises = {n for bas, haut, _ in paires for n in (bas, haut)}
    trouvees: dict[str, tuple[str, str]] = {}
    for bas, haut, radical in paires:
        propres = radical - MOTS_INTERVALLE
        libre = not propres or bool(radical & MOTS_CONFIANCE)

        def convient(nom: str, bas=bas, haut=haut, propres=propres, libre=libre) -> bool:
            unite, attendue = unites.get(nom), unites.get(bas)
            nommee = _partages(propres, nom) > 0 or (libre and not est_un_effectif(nom))
            return (
                nom not in prises
                and nom not in trouvees
                and nommee
                and not (unite and attendue and unite != attendue)
                and _encadre(colonnes[nom], colonnes[bas], colonnes[haut])
            )

        possibles = [nom for nom in noms if convient(nom)]
        if possibles:
            choisie = min(
                possibles,
                key=lambda nom: (
                    -_partages(propres, nom),
                    abs(noms.index(nom) - noms.index(bas)),
                ),
            )
            trouvees[choisie] = (bas, haut)
    return trouvees


def est_une_etendue(basse: str) -> bool:
    """Un minimum et un maximum, ou deux centiles, décrivent des données ; un intervalle (`ic95_bas`)
    porte sur une estimation, qui est alors le sujet de l'analyse."""
    return bool(({"min", "minimum"} | CENTILES.keys()) & set(mots(basse)))


def est_un_effectif(nom: str) -> bool:
    return bool(MOTS_EFFECTIF & set(mots(nom)))


def est_un_rang(nom: str) -> bool:
    """Un numéro d'ordre (pli, rang) ou un identifiant (magasin) n'est pas une abscisse."""
    return bool(MOTS_RANG & set(mots(nom)))


def abscisse_partagee(nom: str, valeurs: Valeurs, modalites: Sequence[str]) -> bool:
    """Format long : la colonne est une abscisse si elle en porte le nom, ou si la moitié de ses
    valeurs au moins servent à plusieurs modalités. Des montants ligne à ligne n'en sont pas une."""
    if MOTS_ABSCISSE & set(mots(nom)):
        return True
    par_valeur: dict[float | None, set[str]] = {}
    for valeur, modalite in zip(valeurs, modalites, strict=True):
        par_valeur.setdefault(valeur, set()).add(modalite)
    communes = sum(len(m) > 1 for m in par_valeur.values())
    return 2 * communes >= len(par_valeur)


def monotone(valeurs: Valeurs) -> bool:
    """Strictement croissante ou décroissante, sans vide, sur `MIN_POINTS_AXE` lignes au moins."""
    pleines = [v for v in valeurs if v is not None]
    if len(pleines) != len(valeurs) or len(pleines) < MIN_POINTS_AXE:
        return False
    pas = [b - a for a, b in pairwise(pleines)]
    return all(p > 0 for p in pas) or all(p < 0 for p in pas)


def sans_effet(estimation: str) -> float | None:
    """La valeur sans effet d'une estimation, lue dans son nom : 1, 0, ou aucune."""
    lus = set(mots(estimation))
    if lus & MOTS_RAPPORT:
        return 1.0
    return 0.0 if lus & MOTS_ECART else None


def _positifs(lus: set[str], prefixe: str, sigles: frozenset[str]) -> bool:
    return bool(lus & sigles) or (prefixe in lus and bool(lus & {"positif", "positifs"}))


def diagonale(x: str, y: str, unite_x: str | None, unite_y: str | None) -> str | None:
    """Le libellé de la diagonale `y = x`, quand elle a un sens : une prédiction contre une
    observation, ou une courbe ROC (faux positifs en abscisse, vrais positifs en ordonnée)."""
    if unite_x and unite_y and unite_x != unite_y:
        return None
    lus_x, lus_y = set(mots(x)), set(mots(y))
    if _positifs(lus_x, "faux", frozenset({"fpr"})) and _positifs(
        lus_y, "vrais", MOTS_VRAIS_POSITIFS
    ):
        return DIAGONALE_HASARD

    def predit(lus: set[str]) -> bool:
        return bool(lus & MOTS_PREDIT) and not lus & MOTS_OBSERVE

    def observe(lus: set[str]) -> bool:
        return bool(lus & MOTS_OBSERVE) and not lus & MOTS_PREDIT

    if (predit(lus_x) and observe(lus_y)) or (observe(lus_x) and predit(lus_y)):
        return DIAGONALE_PREDIT
    return None
