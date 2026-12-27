"""Eval de la spec 109 (affichage dans la conversation), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 8 exemples sur 10. Cinq demandes de graphique ou de tableau (affiché, dans la
forme attendue, sans support) ; trois questions d'évolution ou de répartition, où l'agent affiche de
lui-même ; deux questions à un chiffre, où il n'affiche rien. Aucun critère sur le texte.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from constat import affichages, config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 8
GLOSSAIRE = "ca : chiffre d'affaires du mois, en euros, par ville et par région."
RIEN = frozenset[str]()
TOUTE_FORME = None
# Question, puis les formes acceptées : `RIEN` pour aucun affichage, `TOUTE_FORME` pour n'importe
# laquelle (l'agent choisit).
CAS: list[tuple[str, frozenset[str] | None]] = [
    ("Montre-moi le CA par mois en courbe.", frozenset({"courbe"})),
    ("Fais un camembert de la part du CA par région.", frozenset({"anneau"})),
    ("Affiche un tableau du CA par ville.", frozenset({"tableau"})),
    ("Je veux un graphique en barres du CA par ville.", frozenset({"barres", "barres_classees"})),
    ("Dessine l'évolution mensuelle du CA de chaque ville.", TOUTE_FORME),
    ("Comment le CA a-t-il évolué au fil de l'année ?", TOUTE_FORME),
    ("Comment se répartit le CA entre les villes ?", TOUTE_FORME),
    ("Classe les villes par chiffre d'affaires.", TOUTE_FORME),
    ("Quel est le CA total de 2026 ?", RIEN),
    ("Quel a été le CA de Lyon en mars 2026 ?", RIEN),
]
pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def source() -> bytes:
    villes = (
        ("Lyon", "Auvergne-Rhône-Alpes", 12_000),
        ("Paris", "Île-de-France", 18_000),
        ("Lille", "Hauts-de-France", 8_000),
        ("Nantes", "Pays de la Loire", 9_500),
        ("Marseille", "Provence-Alpes-Côte d'Azur", 11_000),
    )
    lignes = ["mois,ville,region,ca"]
    for mois in range(1, 13):
        for ville, region, base in villes:
            lignes.append(f"2026-{mois:02d},{ville},{region},{base + 250 * mois}")
    return ("\n".join(lignes) + "\n").encode("utf-8")


def verdict(etat: dict[str, Any], attendues: frozenset[str] | None) -> str:
    """Ce qui ne va pas, ou une chaîne vide."""
    formes = [a["forme"] for a in (etat.get("affichages") or {}).values()]
    if etat.get("artefacts"):
        return "un support a été composé"
    if attendues == RIEN:
        return f"affiché sans raison : {formes}" if formes else ""
    if not formes:
        return "rien d'affiché"
    if attendues is not None and not attendues & set(formes):
        return f"formes affichées : {formes}"
    if len(formes) > 1:
        return f"plusieurs affichages pour une demande : {formes}"
    return ""


def series_dessinees(racine: Path, projet: str, etat: dict[str, Any]) -> int:
    """Le nombre de séries du dernier affichage."""
    dernier = list((etat.get("affichages") or {}).values())[-1]
    lu = affichages.lire(racine, projet, dernier["affichage"])["affichage"]["graphique"]
    donnees = lu["donnees"]
    return len(donnees.get("series") or []) if isinstance(donnees, dict) else 0


# Cas rencontré : l'agent faisait
# un graphique par mesure. Seuil : 4 sur 5.
SEUIL_ENSEMBLE = 4
ENSEMBLE = [
    "Trace-moi dans la conversation une courbe d'évolution du CA vs objectif.",
    "Compare le CA réalisé et l'objectif mois par mois sur un graphique.",
    "Montre l'évolution mensuelle du CA et de l'objectif, avec le taux d'atteinte.",
    "Est-ce qu'on tient nos objectifs de CA au fil des mois ? Montre-le.",
    "Affiche la courbe du CA de Lyon et celle de Paris ensemble, par mois.",
]


def source_objectifs() -> bytes:
    lignes = ["mois,ville,realise_ca,objectif_ca"]
    for mois in range(1, 13):
        for ville, base in (("Lyon", 12_000), ("Paris", 18_000), ("Lille", 8_000)):
            lignes.append(f"2026-{mois:02d},{ville},{base + 250 * mois},{base + 180 * mois - 500}")
    return ("\n".join(lignes) + "\n").encode("utf-8")


def test_ce_qui_se_compare_va_sur_un_seul_graphique(
    racine: Path, trajectoire: Callable[[Any], str]
):
    graphe = make_graph()
    if graphe.checkpointer is None:
        graphe.checkpointer = InMemorySaver()
    projet = creer_projet(racine, "Objectifs")["id"]
    ajouter_source(racine, projet, "objectifs.csv", source_objectifs())
    rates = []
    for i, demande in enumerate(ENSEMBLE):
        cfg: RunnableConfig = {"configurable": {"thread_id": f"ensemble-{i}"}}
        graphe.invoke(
            {"messages": [{"role": "user", "content": demande}], "projet": projet},
            cfg,
        )
        etat = graphe.get_state(cfg).values
        ecart = verdict(etat, TOUTE_FORME)
        if not ecart and (series := series_dessinees(racine, projet, etat)) < 2:
            ecart = f"{series} série dessinée"
        if ecart:
            rates.append(f"{demande!r} : {ecart}\n{trajectoire(etat.get('messages') or [])}")
    reussis = len(ENSEMBLE) - len(rates)
    print("\n".join([f"ensemble : {reussis}/{len(ENSEMBLE)}", *rates]))
    assert reussis >= SEUIL_ENSEMBLE, f"{reussis}/{len(ENSEMBLE)} (seuil {SEUIL_ENSEMBLE})"


def test_l_agent_affiche_ce_qu_on_demande_et_ce_qui_s_y_prete(
    racine: Path, trajectoire: Callable[[Any], str]
):
    graphe = make_graph()
    if graphe.checkpointer is None:
        graphe.checkpointer = InMemorySaver()
    projet = creer_projet(racine, "Affichage")["id"]
    definir_glossaire(racine, projet, GLOSSAIRE)
    ajouter_source(racine, projet, "ventes.csv", source())
    rates = []
    for i, (demande, attendues) in enumerate(CAS):
        cfg: RunnableConfig = {"configurable": {"thread_id": f"affichage-{i}"}}
        graphe.invoke(
            {"messages": [{"role": "user", "content": demande}], "projet": projet},
            cfg,
        )
        etat = graphe.get_state(cfg).values
        ecart = verdict(etat, attendues)
        if ecart:
            rates.append(f"{demande!r} : {ecart}\n{trajectoire(etat.get('messages') or [])}")
    reussis = len(CAS) - len(rates)
    print("\n".join([f"affichage : {reussis}/{len(CAS)}", *rates]))
    assert reussis >= SEUIL, f"{reussis}/{len(CAS)} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)
