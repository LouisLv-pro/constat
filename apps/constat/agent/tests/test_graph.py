"""Graphe `agent` (`constat.graph`) : `make_graph`, point d'entrée du serveur, branche le masquage
des traces (relecture, point 10). Le reste du graphe est éprouvé par les tests de chaque module
qu'il assemble."""

import pytest

from constat import config


class Espion:
    def __init__(self) -> None:
        self.appels = 0

    def __call__(self) -> None:
        self.appels += 1


@pytest.fixture
def espion_masquage(monkeypatch) -> Espion:
    """Remplace `brancher_masquage` partout où il peut être lu (module et noms importés)."""
    espion = Espion()
    for module in ("constat.traces", "constat.graph", "constat.graphe_projet"):
        monkeypatch.setattr(f"{module}.brancher_masquage", espion, raising=False)
    return espion


def test_r10_make_graph_branche_le_masquage(espion_masquage, faux_modele, projet, monkeypatch):
    from constat.graph import make_graph

    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.setattr(config, "DATA_DIR", projet.racine)
    monkeypatch.setattr("constat.graph.init_chat_model", lambda *a, **k: faux_modele("Bonjour"))

    make_graph()

    assert espion_masquage.appels >= 1
