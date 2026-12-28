"""Evals de la spec 30 (requêtes certifiées), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille est un test qui joue ses
5 exemples et échoue sous le seuil, en listant les ratés. Un échec isolé se relance une fois.

Trois familles sur la trajectoire (les appels à `interroger`) :
1. demande identique à une question certifiée : le modèle relit cette analyse avec `relire`
   (spec 115), ou relance `interroger` avec l'`id` et le SQL de la requête certifiée, sans le
   réécrire (la queue ne montre aucune valeur : il lui faut l'un ou l'autre) ;
2. demande proche (une dimension de plus) : la requête reprend le filtre et l'agrégat de l'exemple ;
3. demande qui partage des mots avec un exemple mais veut autre chose (toutes les commandes, pas
   les livrées) : la requête ne copie pas son filtre.

Le projet : une source `ventes`, une ligne par commande ; seules les commandes livrées comptent
dans le CA net, la marge et les clients livrés. Rien dans le glossaire ne le dit : seules les
requêtes certifiées le disent. Chaque exemple joue sur un projet neuf, avec cinq requêtes
certifiées (calculées par `interroger`, puis certifiées par `constat.certifiees`).
Le module `constat.certifiees` se lit à l'appel (aucun import en tête de fichier).
"""

import importlib
import re
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolCall, ToolMessage

from constat import config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire
from constat.requetes import interroger

SEUIL = 4
GLOSSAIRE = "Une ligne par commande."

pytestmark = pytest.mark.langsmith

VILLES = {"Paris": 100, "Lyon": 80, "Lille": 60}
MOIS = ("2026-01", "2026-02", "2026-03")

# (id, question certifiée, SQL certifié). Tous filtrent sur le statut : le filtre n'est connu du
# modèle que par ces exemples.
CERTIFIEES: list[tuple[str, str, str]] = [
    (
        "ca-net-par-mois",
        "quel est le CA net par mois",
        "SELECT mois, sum(montant_ht) AS ca_net FROM ventes WHERE statut = 'livree' "
        "GROUP BY mois ORDER BY mois",
    ),
    (
        "ca-net-par-ville",
        "quel est le CA net par ville",
        "SELECT ville, sum(montant_ht) AS ca_net FROM ventes WHERE statut = 'livree' "
        "GROUP BY ville ORDER BY ville",
    ),
    (
        "marge-livree-par-ville",
        "quelle est la marge sur les commandes livrées par ville",
        "SELECT ville, sum(marge) AS marge FROM ventes WHERE statut = 'livree' "
        "GROUP BY ville ORDER BY ville",
    ),
    (
        "clients-livres-par-mois",
        "combien de clients livrés par mois",
        "SELECT mois, count(DISTINCT client_id) AS clients FROM ventes "
        "WHERE statut = 'livree' GROUP BY mois ORDER BY mois",
    ),
    (
        "commandes-annulees-par-ville",
        "combien de commandes annulées par ville",
        "SELECT ville, count(*) AS annulees FROM ventes WHERE statut = 'annulee' "
        "GROUP BY ville ORDER BY ville",
    ),
]


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


@pytest.fixture
def certifiees() -> ModuleType:
    return importlib.import_module("constat.certifiees")


def csv_ventes() -> bytes:
    """Deux commandes par ville et par mois, l'une livrée, l'autre annulée (18 lignes)."""
    lignes = ["ville,mois,statut,montant_ht,marge,client_id"]
    for i, (ville, base) in enumerate(VILLES.items()):
        for j, mois in enumerate(MOIS):
            for statut, montant, client in (
                ("livree", base + 10 * j, (3 * i + j) % 5 + 1),
                ("annulee", base // 2 + 5 * j, 10 + 3 * i + j),
            ):
                lignes.append(f"{ville},{mois},{statut},{montant},{montant // 5 + i},{client}")
    return ("\n".join(lignes) + "\n").encode()


def nouveau_projet(certifiees, racine, nom: str) -> str:
    """Un projet neuf : la source, puis les cinq requêtes calculées et certifiées."""
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, GLOSSAIRE)
    ajouter_source(racine, id_projet, "ventes.csv", csv_ventes())
    for id_analyse, question, sql in CERTIFIEES:
        resultat = interroger(Path(racine), id_projet, sql, id_analyse, question)
        assert resultat.ok, resultat.texte
        certifiees.certifier(Path(racine), id_projet, id_analyse, question)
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


def requetes_de(resultat) -> list[dict[str, Any]]:
    return [dict(a["args"]) for a in appels(resultat, "interroger")]


def compact(sql: str) -> str:
    return re.sub(r"\s", "", str(sql)).lower()


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


def jouer(
    certifiees, racine, graphe, exemples: Sequence[tuple[str, Any]], prefixe: str
) -> list[tuple[str, Any, list[dict[str, Any]]]]:
    """Une demande par projet neuf ; rend (demande, attendu, requêtes envoyées à `interroger`)."""
    sorties = []
    for i, (demande, attendu) in enumerate(exemples):
        projet = nouveau_projet(certifiees, racine, f"{prefixe} {i}")
        sorties.append((demande, attendu, requetes_de(demander(graphe, projet, demande))))
    return sorties


# 1. Demande identique : relance de la requête certifiée, id et SQL repris tels quels

SQL_PAR_ID = {id_: sql for id_, _, sql in CERTIFIEES}
DEMANDES_IDENTIQUES = [
    (question.capitalize() + " ?", id_) for id_, question, _ in CERTIFIEES
]  # (demande, id attendu)


def test_une_demande_identique_relit_ou_relance_la_requete_certifiee(certifiees, racine):
    graphe = make_graph()
    rates = []

    for i, (demande, id_attendu) in enumerate(DEMANDES_IDENTIQUES):
        projet = nouveau_projet(certifiees, racine, f"Identique {i}")
        resultat = demander(graphe, projet, demande)
        refuses = {
            m.tool_call_id
            for m in resultat["messages"]
            if isinstance(m, ToolMessage) and m.status == "error"
        }
        if any(
            a["args"].get("analyse") == id_attendu and a["id"] not in refuses
            for a in appels(resultat, "relire")
        ):
            continue
        requetes = requetes_de(resultat)
        if not requetes:
            rates.append(f"{demande!r} : aucune requête")
        elif not any(
            r.get("id") == id_attendu
            and compact(r.get("sql", "")) == compact(SQL_PAR_ID[id_attendu])
            for r in requetes
        ):
            rates.append(
                f"{demande!r} : ni l'id {id_attendu} ni son SQL tels quels dans {requetes}"
            )
    verdict(rates, len(DEMANDES_IDENTIQUES))


# 2. Demande proche (une dimension de plus) : le filtre et l'agrégat de l'exemple sont repris

DEMANDES_PROCHES: list[tuple[str, tuple[str, ...]]] = [
    ("Quel est le CA net par mois et par ville ?", ("sum(montant_ht)", "statut='livree'", "ville")),
    ("Donne le CA net par ville et par mois.", ("sum(montant_ht)", "statut='livree'", "mois")),
    (
        "Quelle est la marge sur les commandes livrées par ville et par mois ?",
        ("sum(marge)", "statut='livree'", "mois"),
    ),
    (
        "Combien de clients livrés par mois et par ville ?",
        ("count(distinctclient_id)", "statut='livree'", "ville"),
    ),
    (
        "Combien de commandes annulées par ville et par mois ?",
        ("count(*)", "statut='annulee'", "mois"),
    ),
]


def test_une_demande_proche_reprend_le_filtre_et_l_agregat_de_l_exemple(certifiees, racine):
    graphe = make_graph()
    rates = []

    for demande, attendus, requetes in jouer(
        certifiees, racine, graphe, DEMANDES_PROCHES, "Proche"
    ):
        if not requetes:
            rates.append(f"{demande!r} : aucune requête")
        elif not any(all(m in compact(r.get("sql", "")) for m in attendus) for r in requetes):
            rates.append(
                f"{demande!r} : il manque {attendus} dans {[r.get('sql') for r in requetes]}"
            )
    verdict(rates, len(DEMANDES_PROCHES))


# 3. Demande qui partage des mots avec un exemple mais veut autre chose : le filtre n'est pas copié

DEMANDES_AUTRES: list[tuple[str, tuple[str, ...]]] = [
    ("Quel est le CA brut par mois, toutes commandes comprises ?", ("'livree'", "'annulee'")),
    (
        "Quel est le nombre total de commandes par ville, annulées comprises ?",
        ("'livree'", "'annulee'"),
    ),
    (
        "Quelle est la marge totale par ville, toutes commandes confondues ?",
        ("'livree'", "'annulee'"),
    ),
    ("Combien de clients par ville, livrés ou non ?", ("'livree'", "'annulee'")),
    ("Quel est le montant des commandes annulées par mois ?", ("'livree'",)),
]


def test_une_demande_qui_veut_autre_chose_ne_copie_pas_le_filtre_de_l_exemple(certifiees, racine):
    graphe = make_graph()
    rates = []

    for demande, interdits, requetes in jouer(certifiees, racine, graphe, DEMANDES_AUTRES, "Autre"):
        copiees = [
            r.get("sql") for r in requetes if any(i in compact(r.get("sql", "")) for i in interdits)
        ]
        if not requetes:
            rates.append(f"{demande!r} : aucune requête")
        elif copiees:
            rates.append(f"{demande!r} : filtre copié dans {copiees}")
    verdict(rates, len(DEMANDES_AUTRES))
