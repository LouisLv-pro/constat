"""Portée d'un filtre de tableau de bord (spec 112) : quelles tables d'une requête suivent un filtre posé
sur une autre, d'après l'arbre du SQL et les relations confirmées. Pur, sans accès au projet.

Filtrer les commandes filtre leurs lignes : une jointure interne sur une relation « plusieurs vers un »
retire les lignes des commandes écartées. La table du côté « un » (un produit, un magasin) n'est pas
réduite, mais elle ne fait que nommer : elle suit tant que la requête n'en prend aucun montant. Un objectif
par magasin, lui, reste entier.

Liste blanche : ce que la règle ne reconnaît pas ne suit pas, et la vignette le dit.
"""

from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from constat import requetes

Lien = tuple[str, str]  # `table.colonne` du côté « plusieurs », puis du côté « un »


@dataclass(frozen=True)
class _Bloc:
    """Un `SELECT` de la requête : les tables de son `FROM`, sous-requêtes exclues, et les colonnes de
    ses jointures. `interne` : toutes sont des jointures internes, avec une condition."""

    tables: frozenset[str]
    cles: frozenset[str]
    interne: bool


@dataclass(frozen=True)
class _Requete:
    blocs: tuple[_Bloc, ...]
    # `(table ou None sans préfixe, colonne)`, sans casse ; un préfixe inconnu nomme un `WITH`.
    colonnes: frozenset[tuple[str | None, str]]
    etoile: bool


def _sources(table: Any) -> Iterator[dict[str, Any]]:
    """Les nœuds d'un `FROM`, sans entrer dans ses sous-requêtes."""
    if isinstance(table, dict):
        yield table
        if table.get("type") == "JOIN":
            yield from _sources(table.get("left"))
            yield from _sources(table.get("right"))


def _noms(valeur: Any) -> frozenset[str]:
    """Le nom de chaque colonne citée, sans préfixe ni casse."""
    return frozenset(
        str(o["column_names"][-1]).lower()
        for o in requetes._objets(valeur)
        if o.get("class") == "COLUMN_REF" and o.get("column_names")
    )


@lru_cache(maxsize=256)
def _lire(sql: str) -> _Requete | None:
    arbre = requetes.arbre_de(sql)
    if arbre is None:
        return None
    blocs = []
    prefixes: dict[str, set[str]] = {}
    for noeud in requetes._objets(arbre):
        if noeud.get("type") != "SELECT_NODE":
            continue
        lues = list(_sources(noeud.get("from_table")))
        jointures = [s for s in lues if s.get("type") == "JOIN"]
        tables = set()
        for s in lues:
            if s.get("type") == "BASE_TABLE":
                nom = str(s.get("table_name")).lower()
                tables.add(nom)
                prefixes.setdefault(str(s.get("alias") or nom).lower(), set()).add(nom)
        cles = {str(c).lower() for j in jointures for c in j.get("using_columns") or []}
        blocs.append(
            _Bloc(
                frozenset(tables),
                frozenset(cles).union(*(_noms(j.get("condition")) for j in jointures)),
                all(
                    j.get("join_type") == "INNER" and j.get("ref_type") == "REGULAR"
                    for j in jointures
                ),
            )
        )
    citees: set[tuple[str | None, str]] = set()
    etoile = False
    for o in requetes._objets(arbre):
        etoile = etoile or o.get("class") == "STAR"
        noms = o.get("column_names") if o.get("class") == "COLUMN_REF" else None
        if noms:
            colonne = str(noms[-1]).lower()
            if len(noms) == 1:
                citees.add((None, colonne))
            citees |= (
                {(t, colonne) for t in prefixes.get(str(noms[-2]).lower(), ())}
                if noms[1:]
                else set()
            )
    return _Requete(tuple(blocs), frozenset(citees), etoile)


def suivent(
    sql: str,
    filtrees: Collection[str],
    liens: Sequence[Lien],
    mesures: Mapping[str, Collection[str]],
) -> set[str]:
    """Les tables que lit `sql`, hors `filtrees`, dont tout ce qui est montré suit le filtre. `liens` :
    les relations confirmées. `mesures` : par table, ses colonnes de montants, sans casse."""
    lue = _lire(sql)
    if lue is None:
        return set()

    def montre_un_montant(table: str) -> bool:
        siennes = {c.lower() for c in mesures.get(table, ())}
        return bool(siennes) and (
            lue.etoile or any(c in siennes and t in (None, table) for t, c in lue.colonnes)
        )

    couvertes = {t.lower() for t in filtrees}
    paires = [
        (*de.lower().partition(".")[::2], *vers.lower().partition(".")[::2]) for de, vers in liens
    ]
    suivies: list[set[str]] = []
    for bloc in lue.blocs:
        reduites = set(couvertes & bloc.tables)
        nommees: set[str] = set()
        utiles = [
            (plusieurs, un)
            for plusieurs, cle, un, cible in paires
            if bloc.interne and {plusieurs, un} <= bloc.tables and {cle, cible} <= bloc.cles
        ]
        # D'une table réduite aux lignes qui en dépendent, de proche en proche. Jamais en repassant
        # par une table de libellés : commandes et objectifs partagent le magasin, sans plus.
        while neuves := {p for p, u in utiles if u in reduites} - reduites:
            reduites |= neuves
        while neuves := {u for p, u in utiles if p in reduites | nommees} - reduites - nommees:
            nommees |= neuves
        suivies.append(reduites | {t for t in nommees if not montre_un_montant(t)})
    tables = {t for bloc in lue.blocs for t in bloc.tables}
    return {
        t
        for t in tables - couvertes
        if all(t in s for s, bloc in zip(suivies, lue.blocs, strict=True) if t in bloc.tables)
    }
