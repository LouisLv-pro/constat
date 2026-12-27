"""Spec 77 : les cinq transformations d'une diapositive, des fonctions pures sur le CSV figé.

Aucun SQL, aucun accès au disque : une table `(colonnes, lignes)` de texte entre, une table de
texte sort. `rendu` classe les colonnes (date, texte, mesure) et appelle ces fonctions deux fois
avec la même entrée : à la résolution (la règle de graphique lit la table transformée) et à la
lecture (après le masquage du moment). Une exigence non tenue rend un texte (jamais un nom de
colonne ni une valeur), pas une table.
"""

from collections.abc import Sequence
from dataclasses import dataclass

TOP_N = "top_n"
PART_DU_TOTAL = "part_du_total"
PIVOT = "pivot"
BASE_100 = "base_100"
CUMUL = "cumul"
TRANSFORMATIONS = (TOP_N, PART_DU_TOTAL, PIVOT, BASE_100, CUMUL)
N_DEFAUT = 5
AUTRES = "Autres"
# Suffixe de la colonne produite, et forme de son libellé (`{}` : libellé de la mesure d'origine).
SUFFIXES = {PART_DU_TOTAL: "_part_pct", BASE_100: "_base_100", CUMUL: "_cumul"}
LIBELLES = {PART_DU_TOTAL: "Part de {}", BASE_100: "{} (base 100)", CUMUL: "{} cumulé"}
DECIMALES_PART = 2
DECIMALES_BASE = 2


@dataclass(frozen=True)
class Transformee:
    """La table transformée. `dessin` : les colonnes que la règle de graphique lit (les
    dimensions et la colonne produite, ou la mesure) ; `produite` : la colonne ajoutée, ou
    `None` ; `source` : la mesure d'origine."""

    colonnes: list[str]
    lignes: list[list[str]]
    dessin: list[str]
    source: str
    produite: str | None = None


def nombre(texte: str) -> float | None:
    """Un nombre écrit comme le CSV figé, `None` pour une cellule vide ou qui n'en est pas un."""
    try:
        valeur = float(texte.strip())
    except ValueError:
        return None
    return valeur if valeur == valeur and abs(valeur) != float("inf") else None


def ecrire(valeur: float, decimales: int = 10) -> str:
    """Un nombre pour une cellule : entier quand il l'est, sans zéro inutile sinon."""
    arrondi = round(valeur, decimales)
    if arrondi == int(arrondi):
        return str(int(arrondi))
    return f"{arrondi:.{decimales}f}".rstrip("0").rstrip(".")


def nom_libre(base: str, pris: Sequence[str]) -> str:
    """`base`, ou `base_2`, `base_3`… : un nom qui n'écrase aucune colonne."""
    if base not in pris:
        return base
    k = 2
    while f"{base}_{k}" in pris:
        k += 1
    return f"{base}_{k}"


def _valeurs(lignes: Sequence[Sequence[str]], k: int) -> list[float] | None:
    """Les nombres de la colonne `k`, `None` dès qu'une cellule n'en est pas un."""
    lues = [nombre(str(ligne[k]) if k < len(ligne) else "") for ligne in lignes]
    return None if any(v is None for v in lues) else [v for v in lues if v is not None]


def _cle(ligne: Sequence[str], indices: Sequence[int]) -> tuple[str, ...]:
    return tuple(str(ligne[k]) if k < len(ligne) else "" for k in indices)


def _rangs(
    lignes: Sequence[Sequence[str]], date: int, texte: int | None
) -> tuple[dict[tuple[str, ...], list[int]], bool] | None:
    """Les lignes de chaque série (par modalité du texte, une seule sans texte), triées par
    période, et `True` si une période se répète dans une série (`None` : date vide)."""
    groupes: dict[tuple[str, ...], list[int]] = {}
    for i, ligne in enumerate(lignes):
        if not _cle(ligne, [date])[0].strip():
            return None
        groupes.setdefault(_cle(ligne, [] if texte is None else [texte]), []).append(i)
    doublon = False
    for rangs in groupes.values():
        rangs.sort(key=lambda i: _cle(lignes[i], [date])[0].strip())
        periodes = [_cle(lignes[i], [date])[0].strip() for i in rangs]
        doublon = doublon or len(set(periodes)) != len(periodes)
    return groupes, doublon


def top_n(
    colonnes: Sequence[str],
    lignes: Sequence[Sequence[str]],
    texte: str,
    mesure: str,
    n: int,
    additives: Sequence[str],
) -> Transformee | str:
    """Les `n` lignes de plus forte mesure (ordre stable à égalité), puis « Autres » qui somme le
    reste ; `n` au moins égal au nombre de lignes : table inchangée. Les autres colonnes
    additives sont sommées de même, les autres laissées vides."""
    t, m = colonnes.index(texte), colonnes.index(mesure)
    valeurs = _valeurs(lignes, m)
    if valeurs is None:
        return "demande une mesure numérique sur chaque ligne"
    dessin = [texte, mesure]
    if n >= len(lignes):
        return Transformee(list(colonnes), [list(ligne) for ligne in lignes], dessin, mesure)
    ordre = sorted(range(len(lignes)), key=lambda i: -valeurs[i])  # tri stable
    gardees, reste = sorted(ordre[:n], key=lambda i: -valeurs[i]), ordre[n:]
    sortie = [[str(c) for c in lignes[i]] for i in gardees]
    autres = ["" for _ in colonnes]
    autres[t] = AUTRES
    for k, nom in enumerate(colonnes):
        if k == t:
            continue
        if nom == mesure or nom in additives:
            somme = _valeurs([lignes[i] for i in reste], k)
            autres[k] = ecrire(sum(somme)) if somme is not None else ""
    sortie.append(autres)
    return Transformee(list(colonnes), sortie, dessin, mesure)


def part_du_total(
    colonnes: Sequence[str],
    lignes: Sequence[Sequence[str]],
    mesure: str,
    produite: str,
    date: str | None,
    texte: str | None,
    dessin: Sequence[str],
) -> Transformee | str:
    """`produite` : la part de chaque ligne dans son total, en %. Le total est celui de la période
    quand il y a une date et un texte, celui de la table sinon."""
    m = colonnes.index(mesure)
    valeurs = _valeurs(lignes, m)
    if valeurs is None:
        return "demande une mesure numérique sur chaque ligne"
    if any(v < 0 for v in valeurs):
        return "demande des valeurs positives ou nulles"
    cles = (
        [(_cle(ligne, [colonnes.index(date)])[0].strip(),) for ligne in lignes]
        if date is not None and texte is not None
        else [() for _ in lignes]
    )
    totaux: dict[tuple[str, ...], float] = {}
    for cle, v in zip(cles, valeurs, strict=True):
        totaux[cle] = totaux.get(cle, 0.0) + v
    if not totaux or any(t == 0 for t in totaux.values()):
        return "demande un total non nul"
    parts = [
        ecrire(100 * v / totaux[cle], DECIMALES_PART) for cle, v in zip(cles, valeurs, strict=True)
    ]
    sortie = [[*map(str, ligne), part] for ligne, part in zip(lignes, parts, strict=True)]
    return Transformee([*colonnes, produite], sortie, [*dessin, produite], mesure, produite)


def pivot(
    colonnes: Sequence[str],
    lignes: Sequence[Sequence[str]],
    premiere: str,
    seconde: str,
    mesure: str,
) -> Transformee | str:
    """Le tableau croisé : `seconde` passe en séries (la dimension aux moins de modalités quand
    les deux sont du texte), `premiere` en lignes. Les colonnes sont réordonnées (lignes, séries,
    mesure) ; les couples doivent être uniques."""
    p, s, m = (colonnes.index(c) for c in (premiere, seconde, mesure))
    cles = [_cle(ligne, [p, s]) for ligne in lignes]
    if len(cles) != len(set(cles)):
        return "demande des couples de dimensions uniques"
    ordre = [p, s, m]
    noms = [colonnes[k] for k in ordre]
    sortie = [[_cle(ligne, [k])[0] for k in ordre] for ligne in lignes]
    return Transformee(noms, sortie, list(noms), mesure)


def base_100(
    colonnes: Sequence[str],
    lignes: Sequence[Sequence[str]],
    date: str,
    texte: str | None,
    mesure: str,
    produite: str,
    dessin: Sequence[str],
) -> Transformee | str:
    """`produite` : la mesure rapportée à sa première période (100), série par série."""
    d, m = colonnes.index(date), colonnes.index(mesure)
    valeurs = _valeurs(lignes, m)
    if valeurs is None:
        return "demande une mesure numérique sur chaque ligne"
    rangees = _rangs(lignes, d, None if texte is None else colonnes.index(texte))
    if rangees is None:
        return "demande une période sur chaque ligne"
    groupes, doublon = rangees
    if doublon:
        return "demande une ligne par période"
    sortie = [[*map(str, ligne), ""] for ligne in lignes]
    for rangs in groupes.values():
        depart = valeurs[rangs[0]]
        if depart == 0:
            return "demande une première période non nulle"
        for i in rangs:
            sortie[i][-1] = ecrire(100 * valeurs[i] / depart, DECIMALES_BASE)
    return Transformee([*colonnes, produite], sortie, [*dessin, produite], mesure, produite)


def cumul(
    colonnes: Sequence[str],
    lignes: Sequence[Sequence[str]],
    date: str,
    texte: str | None,
    mesure: str,
    produite: str,
    dessin: Sequence[str],
) -> Transformee | str:
    """`produite` : la somme courante de la mesure dans l'ordre des périodes (même si le CSV
    n'est pas trié), série par série. Les lignes gardent leur ordre."""
    d, m = colonnes.index(date), colonnes.index(mesure)
    valeurs = _valeurs(lignes, m)
    if valeurs is None:
        return "demande une mesure numérique sur chaque ligne"
    rangees = _rangs(lignes, d, None if texte is None else colonnes.index(texte))
    if rangees is None:
        return "demande une période sur chaque ligne"
    groupes, doublon = rangees
    if doublon:
        return "demande une ligne par période"
    sortie = [[*map(str, ligne), ""] for ligne in lignes]
    for rangs in groupes.values():
        courant = 0.0
        for i in rangs:
            courant += valeurs[i]
            sortie[i][-1] = ecrire(courant)
    return Transformee([*colonnes, produite], sortie, [*dessin, produite], mesure, produite)
