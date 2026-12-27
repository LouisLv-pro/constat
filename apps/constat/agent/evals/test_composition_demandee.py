"""Eval de la spec 76 (composition demandée), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5. Pour cinq demandes en clair (« camembert », « aire »,
« classement », « barres », « courbe »), le dernier support publié doit porter la composition
attendue. Aucun critère sur la qualité du texte : la composition demandée est le livrable.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from constat import config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 4
GLOSSAIRE = "ca : chiffre d'affaires du mois, en euros, par ville et par région."
# Le prompt système ne fait composer un support que sur demande explicite : chaque cas en demande un.
CAS = [
    ("fais un camembert de la part du CA par région, dans un support", "anneau"),
    ("prépare une présentation du CA par mois en aire", "aire"),
    ("un support avec le classement des villes", "barres_classees"),
    ("fais une diapositive du CA par ville en barres", "barres"),
    ("une présentation avec une courbe du CA par mois", "courbe"),
]
pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def source() -> bytes:
    regions = {
        "Lyon": "Auvergne-Rhône-Alpes",
        "Paris": "Île-de-France",
        "Lille": "Hauts-de-France",
    }
    lignes = ["mois,ville,region,ca"]
    for mois in range(1, 13):
        for ville, base in (("Lyon", 12_000), ("Paris", 18_000), ("Lille", 8_000)):
            lignes.append(f"2026-{mois:02d},{ville},{regions[ville]},{base + 250 * mois}")
    return ("\n".join(lignes) + "\n").encode("utf-8")


def compositions_publiees(racine: Path, projet: str) -> list[str]:
    versions = list((racine / "projets" / projet / "supports").glob("*/v*/support.json"))
    if not versions:
        return []
    derniere = max(versions, key=lambda chemin: chemin.stat().st_mtime)
    support = json.loads(derniere.read_text(encoding="utf-8"))
    return [
        str(g.get("composition"))
        for d in support.get("diapositives") or []
        for g in d.get("graphiques") or []
    ]


def test_les_compositions_demandees_sont_celles_du_support_publie(
    racine: Path, trajectoire: Callable[[Any], str]
):
    graphe = make_graph()
    if graphe.checkpointer is None:
        graphe.checkpointer = InMemorySaver()
    rates = []
    for i, (demande, attendue) in enumerate(CAS):
        fiche = creer_projet(racine, f"Composition {i}")
        projet = fiche["id"]
        definir_glossaire(racine, projet, GLOSSAIRE)
        ajouter_source(racine, projet, "ventes.csv", source())
        cfg: RunnableConfig = {"configurable": {"thread_id": f"composition-{i}"}}
        graphe.invoke(
            {"messages": [{"role": "user", "content": demande}], "projet": projet},
            cfg,
        )
        publiees = compositions_publiees(racine, projet)
        if attendue not in publiees:
            messages = graphe.get_state(cfg).values.get("messages") or []
            rates.append(
                f"{demande!r} : attendu {attendue}, publié {publiees}\n{trajectoire(messages)}"
            )
    reussis = len(CAS) - len(rates)
    print(f"composition demandée : {reussis}/5")
    assert reussis >= SEUIL, f"{reussis}/5 (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)
