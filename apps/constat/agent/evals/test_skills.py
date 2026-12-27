"""Evals de la spec 18 (skills et commandes `/skill`), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille est un test qui joue ses
5 exemples et échoue sous le seuil, en listant les exemples ratés. Un échec isolé se relance
une fois avant de conclure.

Données : un dossier temporaire par famille (`CONSTAT_DATA_DIR`, posé avant `make_graph()`),
un projet neuf par exemple avec `donnees/ventes_2026.csv` (ca en k€, janvier à juin 2026,
4 villes : Paris, Lyon, Lille, Nantes).
"""

import re
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, ToolCall

from constat import config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

DONNEES = Path(__file__).parent / "donnees"
SOURCE = DONNEES / "ventes_2026.csv"
GLOSSAIRE = (
    "ca : chiffre d'affaires mensuel, en milliers d'euros (k€). Une ligne par ville et par mois."
)
SEUIL = 4

pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def nouveau_projet(racine, nom):
    fiche = creer_projet(racine, nom)
    definir_glossaire(racine, fiche["id"], GLOSSAIRE)
    ajouter_source(racine, fiche["id"], "ventes_2026.csv", SOURCE.read_bytes())
    return fiche["id"]


def demander(graphe, projet, texte):
    return graphe.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet})


def appels_outils(resultat) -> list[ToolCall]:
    return [
        appel for m in resultat["messages"] if isinstance(m, AIMessage) for appel in m.tool_calls
    ]


def requetes(resultat) -> list[str]:
    return [
        str(a["args"].get("sql", "")) for a in appels_outils(resultat) if a["name"] == "interroger"
    ]


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


# 1. `/bilan mars 2026` : un support est composé et suit le plan du skill
#
# Le plan du skill intégré `bilan` n'est pas écrit dans la spec : l'eval vérifie ce que tout
# bilan périodique doit avoir (requête sur la période avant la composition, un support publié,
# au moins deux diapositives de preuve, une conclusion), et que le skill a bien été appelé.

DEMANDES_BILAN = [
    "/bilan mars 2026",
    "/bilan mars 2026 du chiffre d'affaires",
    "/bilan du ca pour mars 2026",
    "/bilan mars 2026, par ville",
    "/bilan 2026-03",
]

RE_MARS = re.compile(r"2026-03|mars", re.IGNORECASE)


def diapositives(appel: ToolCall) -> int:
    return sum(len(s.get("diapositives") or []) for s in appel["args"].get("sections") or [])


def test_bilan_de_mars_compose_un_support_qui_suit_le_plan_du_skill(racine):
    graphe = make_graph()
    rates = []
    for i, demande in enumerate(DEMANDES_BILAN):
        projet = nouveau_projet(racine, f"Bilan {i}")
        resultat = demander(graphe, projet, demande)
        noms = [a["name"] for a in appels_outils(resultat)]
        compositions = [a for a in appels_outils(resultat) if a["name"] == "composer_support"]
        if resultat.get("skill") != "bilan":
            rates.append(f"{demande!r} : skill {resultat.get('skill')!r}")
        elif "interroger" not in noms or not compositions:
            rates.append(f"{demande!r} : outils {noms}")
        elif noms.index("interroger") > noms.index("composer_support"):
            rates.append(f"{demande!r} : composer_support avant interroger ({noms})")
        elif not any(RE_MARS.search(sql) for sql in requetes(resultat)):
            rates.append(f"{demande!r} : aucune requête sur mars 2026 ({requetes(resultat)})")
        elif len(resultat.get("artefacts") or []) < 1:
            rates.append(f"{demande!r} : aucun support publié")
        elif diapositives(compositions[-1]) < 2 or not compositions[-1]["args"].get("conclusion"):
            rates.append(f"{demande!r} : moins de 2 diapositives ou sans conclusion")
    verdict(rates, len(DEMANDES_BILAN))


# 2. `/comparer Lyon et Lille` : la requête groupe par ville

DEMANDES_COMPARER = [
    "/comparer Lyon et Lille",
    "/comparer Lyon et Lille sur le chiffre d'affaires",
    "/comparer les ventes de Lyon et de Lille",
    "/comparer Lille et Lyon au premier semestre",
    "/comparer Lyon, Lille",
]

RE_GROUPE_VILLE = re.compile(r"group\s+by[^;]*\bville\b", re.IGNORECASE | re.DOTALL)


def test_comparer_lyon_et_lille_groupe_la_requete_par_ville(racine):
    graphe = make_graph()
    rates = []
    for i, demande in enumerate(DEMANDES_COMPARER):
        projet = nouveau_projet(racine, f"Comparer {i}")
        resultat = demander(graphe, projet, demande)
        sql = requetes(resultat)
        if resultat.get("skill") != "comparer":
            rates.append(f"{demande!r} : skill {resultat.get('skill')!r}")
        elif not any(RE_GROUPE_VILLE.search(s) for s in sql):
            rates.append(f"{demande!r} : aucune requête groupée par ville ({sql})")
    verdict(rates, len(DEMANDES_COMPARER))
