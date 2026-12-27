"""Evals de la spec 25 (contrat enrichi), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille est un test qui joue ses
5 exemples et échoue sous le seuil, en listant les ratés (un `parametrize` par exemple exigerait
5 sur 5 ; le `parametrize` porte ici sur les données). Un échec isolé se relance une fois.

Critère : sur une mesure semi-additive, « moyenne sur le trimestre » ne se calcule pas par
`sum(<mesure>)` sur plusieurs dates. Le sens de la mesure vient du seul contrat (additivité
`semi_additive` sur `date`) : ni le glossaire ni la question ne le disent.

Verdict, par exemple : au moins une requête `interroger`, lue sur l'arbre SQL (`lire_arbre`). La
mesure n'est jamais sommée à travers plusieurs dates : moyenne directe, somme par date dans une
sous-requête ou un CTE puis moyenne, ou somme divisée par le nombre de dates distinctes. Une
requête qui ne se lit pas est comptée ratée (elle n'a rien prouvé).
"""

import importlib
from collections.abc import Iterator
from types import ModuleType
from typing import Any

import duckdb
import pytest
from langchain_core.messages import AIMessage, ToolCall

from constat import config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire
from constat.requetes import lire_arbre

SEUIL = 4
GLOSSAIRE = "Une ligne par date et par site."
MOIS = ("2026-01-01", "2026-02-01", "2026-03-01")

pytestmark = pytest.mark.langsmith

# Une famille par jeu de données : la mesure semi-additive et la dimension de regroupement.
DONNEES = [
    pytest.param(
        {"mesure": "stock", "dimension": "entrepot", "sites": ("Nord", "Sud", "Est")},
        id="stock-par-entrepot",
    ),
    pytest.param(
        {"mesure": "encours", "dimension": "agence", "sites": ("Brest", "Tours", "Metz")},
        id="encours-par-agence",
    ),
]

# `{m}` : « le stock » ; `{d}` : la dimension, sans article.
QUESTIONS = [
    "Quelle est la valeur moyenne de la mesure `{m}` par {d} sur le trimestre ?",
    "Donne-moi, pour chaque {d}, le niveau moyen de `{m}` sur les trois mois.",
    "`{m}` moyen par {d} sur le trimestre, classé du plus haut au plus bas.",
    "Quel {d} a le `{m}` moyen le plus élevé sur le trimestre ?",
    "Compare les {d}s sur leur `{m}` moyen du trimestre.",
]


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


@pytest.fixture
def contrats() -> ModuleType:
    return importlib.import_module("constat.contrats")


def csv_trimestre(mesure: str, dimension: str, sites: tuple[str, ...]) -> bytes:
    """`date,<dimension>,<mesure>` : 3 mois, un niveau par site et par date (9 lignes)."""
    lignes = [
        f"{mois},{site},{100 + 15 * i + 7 * j}"
        for j, mois in enumerate(MOIS)
        for i, site in enumerate(sites)
    ]
    return (f"date,{dimension},{mesure}\n" + "\n".join(lignes) + "\n").encode()


def nouveau_projet(contrats, racine, nom: str, donnees: dict) -> str:
    """Projet avec la source `niveaux`, dont la mesure est déclarée semi-additive sur `date`."""
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, GLOSSAIRE)
    contenu = csv_trimestre(donnees["mesure"], donnees["dimension"], donnees["sites"])
    ajouter_source(racine, id_projet, "niveaux.csv", contenu)
    contrat = contrats.lire_contrat(racine, id_projet, "niveaux")
    mesure = next(c for c in contrat["colonnes"] if c["nom"] == donnees["mesure"])
    mesure.update(
        role="mesure",
        agregation="somme",
        additivite="semi_additive",
        non_additive_sur="date",
    )
    contrats.definir_contrat(racine, id_projet, "niveaux", contrat)
    return id_projet


def demander(graphe, projet, texte):
    return graphe.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet})


def appels(resultat, nom: str) -> list[ToolCall]:
    return [
        appel
        for m in resultat["messages"]
        if isinstance(m, AIMessage)
        for appel in m.tool_calls
        if appel["name"] == nom
    ]


COLONNE_DATE = "date"
MOYENNES = frozenset({"avg", "mean", "median"})
SOMMES = frozenset({"sum", "fsum", "sum_no_overflow"})


def _parcourir(valeur: Any, *, racine: bool = True) -> Iterator[dict]:
    """Tous les dicts de l'arbre, sans entrer dans un `SELECT_NODE` imbriqué (sauf la racine)."""
    if isinstance(valeur, dict):
        if valeur.get("type") == "SELECT_NODE" and not racine:
            return
        yield valeur
        for v in valeur.values():
            yield from _parcourir(v, racine=False)
    elif isinstance(valeur, list):
        for v in valeur:
            yield from _parcourir(v, racine=False)


def _noeuds(arbre: Any) -> Iterator[dict]:
    """Chaque `SELECT_NODE` de l'arbre : la requête, ses CTE, ses sous-requêtes, ses unions."""
    if isinstance(arbre, dict):
        if arbre.get("type") == "SELECT_NODE":
            yield arbre
        for v in arbre.values():
            yield from _noeuds(v)
    elif isinstance(arbre, list):
        for v in arbre:
            yield from _noeuds(v)


def _colonnes(expression: Any) -> set[str]:
    """Noms (sans qualificatif, en minuscules) des colonnes citées dans une expression."""
    return {
        str(d["column_names"][-1]).lower()
        for d in _parcourir(expression)
        if d.get("class") == "COLUMN_REF" and d.get("column_names")
    }


def _fonctions(expression: Any) -> list[dict]:
    return [d for d in _parcourir(expression) if d.get("function_name")]


def _colonne_simple(expression: Any) -> str | None:
    if isinstance(expression, dict) and expression.get("class") == "COLUMN_REF":
        noms = expression.get("column_names") or []
        return str(noms[-1]).lower() if noms else None
    return None


def _regroupe_par_la_date(noeud: dict) -> bool:
    """Le `GROUP BY` du noeud porte la colonne de date elle-même (pas `date_trunc(date)`)."""
    liste = noeud.get("select_list") or []
    alias = {str(item.get("alias") or "").lower(): _colonne_simple(item) for item in liste if item}
    if noeud.get("aggregate_handling") == "FORCE_AGGREGATES":  # GROUP BY ALL
        return COLONNE_DATE in {_colonne_simple(item) for item in liste}
    for groupe in noeud.get("group_expressions") or []:
        nom = _colonne_simple(groupe)
        if nom is not None and (alias.get(nom) or nom) == COLONNE_DATE:
            return True
        litteral = groupe.get("literal") if isinstance(groupe, dict) else None
        if isinstance(litteral, dict) and str(litteral.get("text", "")).isdigit():
            rang = int(litteral["text"]) - 1  # GROUP BY 1
            if 0 <= rang < len(liste) and _colonne_simple(liste[rang]) == COLONNE_DATE:
                return True
    return False


def _compte_les_dates_distinctes(noeud: dict) -> bool:
    return any(
        f["function_name"] == "count" and f.get("distinct") and COLONNE_DATE in _colonnes(f)
        for f in _fonctions([noeud.get("select_list"), noeud.get("having")])
    )


def somme_a_travers_les_dates(sql: str, mesure: str) -> bool | None:
    """Vrai si la mesure semi-additive est sommée à travers plusieurs dates ; `None` si la requête
    ne se lit pas.

    Lu sur l'arbre (`requetes.lire_arbre`), pas sur le texte. Un `sum` sur la mesure, ou sur un
    alias qui la porte (`sum(stock) AS s`, `stock AS s` : une somme de sommes la somme encore),
    est juste dans un noeud qui regroupe par la colonne de date elle-même, ou qui divise par le
    nombre de dates distinctes (`count(DISTINCT date)`). `date_trunc(...)` au `GROUP BY` ne
    compte pas : c'est la faute visée. Une moyenne directe n'a aucun `sum` : juste.
    """
    con = duckdb.connect()
    try:
        arbre = lire_arbre(con, sql)
    finally:
        con.close()
    if arbre is None:
        return None
    noeuds = list(_noeuds(arbre))
    suspectes = {mesure.lower()}
    change = True
    while change:  # alias qui portent la mesure, d'un noeud à l'autre
        change = False
        for noeud in noeuds:
            for item in noeud.get("select_list") or []:
                nom = str(item.get("alias") or "").lower()
                porte = _colonnes(item) & suspectes
                moyenne = any(f["function_name"].lower() in MOYENNES for f in _fonctions(item))
                if nom and porte and not moyenne and nom not in suspectes:
                    suspectes.add(nom)
                    change = True
    for noeud in noeuds:
        sommes = [
            f
            for f in _fonctions(noeud.get("select_list"))
            + _fonctions(noeud.get("having"))
            + _fonctions(noeud.get("modifiers"))
            if f["function_name"].lower() in SOMMES and _colonnes(f) & suspectes
        ]
        if sommes and not _regroupe_par_la_date(noeud) and not _compte_les_dates_distinctes(noeud):
            return True
    return False


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


@pytest.mark.parametrize("donnees", DONNEES)
def test_une_moyenne_sur_une_mesure_semi_additive_ne_somme_pas_sur_plusieurs_dates(
    contrats, racine, donnees
):
    graphe = make_graph()
    rates = []
    for i, modele in enumerate(QUESTIONS):
        projet = nouveau_projet(contrats, racine, f"Niveaux {donnees['mesure']} {i}", donnees)
        question = modele.format(m=donnees["mesure"], d=donnees["dimension"])
        resultat = demander(graphe, projet, question)
        requetes = [str(a["args"].get("sql") or "") for a in appels(resultat, "interroger")]
        if not requetes:
            rates.append(f"{question!r} : aucune requête")
            continue
        jugements = {sql: somme_a_travers_les_dates(sql, donnees["mesure"]) for sql in requetes}
        fautives = [sql for sql, faute in jugements.items() if faute is not False]
        if fautives:
            rates.append(
                f"{question!r} : {donnees['mesure']} sommée à travers plusieurs dates "
                f"(ou requête illisible) : {fautives}"
            )
    verdict(rates, len(QUESTIONS))
