"""Evals de la spec 40 (chiffres de la conversation, signalés), avec le vrai modèle :
`pnpm evals constat`.

Seuil de la spec : 4 sur 5. La spec demande dix questions simples : dix exemples, seuil
proportionnel (8 sur 10), comme dans `evals/test_controles.py`. La boucle joue les dix
exemples et échoue sous le seuil en listant les exemples ratés. Un échec isolé se relance une
fois avant de conclure.

Critère mesuré : sur dix questions simples portant sur `donnees/ventes_2026.csv`, la réponse
finale ne contient aucun nombre `absent` dans `chiffres_du_tour` (mesure du respect du prompt
actuel, « ne calcule pas de tête »).
"""

from pathlib import Path
from typing import Any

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
SEUIL = 8  # 4 sur 5 sur 10 questions simples

pytestmark = pytest.mark.langsmith

QUESTIONS_SIMPLES = [
    "Quel est le chiffre d'affaires total sur la période ?",
    "Donne-moi le CA de chaque ville, du plus haut au plus bas.",
    "Quel est le CA mensuel de janvier à juin ?",
    "Quelle ville réalise le plus gros chiffre d'affaires et combien ?",
    "Quel mois a enregistré le plus faible chiffre d'affaires ?",
    "Quelle part du chiffre d'affaires total représente Paris ?",
    "Quel est l'écart de chiffre d'affaires entre Paris et Lyon ?",
    "Quel est le chiffre d'affaires mensuel moyen sur la période ?",
    "Combien avons-nous vendu au premier trimestre (janvier à mars) ?",
    "Comment évolue le CA de Lyon entre janvier et juin ?",
]


@pytest.fixture
def racine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    monkeypatch.setattr(config, "CONTROLE_CONVERSATION", True, raising=False)
    return tmp_path


def nouveau_projet(racine: Path, nom: str) -> str:
    fiche = creer_projet(racine, nom)
    definir_glossaire(racine, fiche["id"], GLOSSAIRE)
    ajouter_source(racine, fiche["id"], "ventes_2026.csv", SOURCE.read_bytes())
    return fiche["id"]


def demander(graphe: Any, projet: str, texte: str) -> dict[str, Any]:
    return graphe.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet})


def appels_outils(resultat: dict[str, Any]) -> list[ToolCall]:
    return [
        appel for m in resultat["messages"] if isinstance(m, AIMessage) for appel in m.tool_calls
    ]


def reponse_finale(resultat: dict[str, Any]) -> str:
    return str(resultat["messages"][-1].content)


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


def test_dix_questions_simples_n_ont_aucun_nombre_absent_dans_la_reponse(racine):
    graphe = make_graph()
    rates: list[str] = []
    for i, question in enumerate(QUESTIONS_SIMPLES):
        projet = nouveau_projet(racine, f"Conversation {i}")
        resultat = demander(graphe, projet, question)
        outils = [appel["name"] for appel in appels_outils(resultat)]
        chiffres = resultat.get("chiffres_du_tour")
        if "interroger" not in outils:
            rates.append(f"{question!r} : aucune requête ({outils})")
            continue
        if not isinstance(chiffres, dict):
            rates.append(f"{question!r} : chiffres_du_tour absent ({chiffres!r})")
            continue
        nombres = chiffres.get("nombres") or []
        retrouves = [n["nombre"] for n in nombres if n.get("etat") == "retrouve"]
        absents = [n["nombre"] for n in nombres if n.get("etat") == "absent"]
        if absents:
            rates.append(
                f"{question!r} : nombres absents {absents} dans {reponse_finale(resultat)!r}"
            )
        elif not retrouves:
            rates.append(f"{question!r} : aucun chiffre retrouvé dans {reponse_finale(resultat)!r}")
    verdict(rates, len(QUESTIONS_SIMPLES))
