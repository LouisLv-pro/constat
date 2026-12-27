"""Eval de la spec 63 (graphique demandé), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5. Cas réel du 2026-12-14 : une première question fait
calculer une analyse à plusieurs mesures d'unités différentes (CA, marge, taux de marge par
mois). Spec 76 : le défaut est le graphique de la première mesure, et une composition demandée
impossible est refusée avec ses possibles ; la demande de courbe qui suit doit finir par un
support dont un graphique est une `courbe`. Un échec isolé se relance une fois.

Données : un dossier temporaire (`CONSTAT_DATA_DIR`, posé avant `make_graph()`), un projet neuf
par exemple, une source de 24 mois écrite ici (deux villes, CA et marge en euros).
"""

import json
import re
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from constat import config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 4
GLOSSAIRE = (
    "ca : chiffre d'affaires du mois, en euros. marge : marge brute du mois, en euros. "
    "Une ligne par ville et par mois."
)
PREMIER_TOUR = "Comment évoluent le CA, la marge et le taux de marge mois par mois ?"
DEMANDES = [
    "Génère-moi un graphique sur l'évolution du CA dans une présentation.",
    "Fais-moi une présentation avec une courbe de l'évolution du CA mois par mois.",
    "Je veux une courbe d'évolution du chiffre d'affaires dans un support.",
    "Mets l'évolution mensuelle du CA en courbe dans un diaporama.",
    "Prépare un support qui montre la courbe du CA mois par mois.",
]

pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def source() -> bytes:
    """24 mois, deux villes : CA en hausse régulière, marge à 30 % (25 % en novembre)."""
    lignes = ["date,ville,ca,marge"]
    for annee in (2023, 2024):
        for mois in range(1, 13):
            for ville, base in (("Lyon", 12000), ("Nantes", 8000)):
                ca = base + 400 * mois + (1500 if annee == 2024 else 0)
                marge = round(ca * (0.25 if mois == 11 else 0.30))
                lignes.append(f"{annee}-{mois:02d}-01,{ville},{ca},{marge}")
    return ("\n".join(lignes) + "\n").encode("utf-8")


def compositions_publiees(racine: Path, projet: str) -> list[str]:
    """Les compositions des graphiques de la dernière version publiée, tous supports confondus."""
    versions = list((racine / "projets" / projet / "supports").glob("*/v*/support.json"))
    if not versions:
        return []
    derniere = max(versions, key=lambda chemin: chemin.stat().st_mtime)
    support = json.loads(derniere.read_text(encoding="utf-8"))
    return [
        f"{g.get('composition')}({', '.join((g.get('encodage') or {}).get('valeurs') or [])})"
        for d in support.get("diapositives") or []
        for g in d.get("graphiques") or []
    ]


def courbe_du_ca(compositions: list[str]) -> bool:
    """Une courbe dont une colonne dessinée porte le mot `ca` (`ca`, `ca_eur`, `total_ca`), pas
    une colonne qui le contient par hasard (`marge_calculee`)."""
    mot_ca = re.compile(r"(?<![a-z0-9])ca(?![a-z0-9])")
    return any(c.startswith("courbe(") and mot_ca.search(c.lower()) for c in compositions)


def trajectoire(resultat: dict) -> list[str]:
    """Les appels d'outils du fil, dans l'ordre, avec la composition demandée et le refus
    reçu : de quoi lire un raté sans rejouer."""
    sortie: list[str] = []
    for message in resultat.get("messages") or []:
        if isinstance(message, AIMessage):
            for appel in message.tool_calls:
                if appel["name"] == "composer_support":
                    compositions = [
                        d.get("composition")
                        for s in appel["args"].get("sections") or []
                        for d in s.get("diapositives") or []
                    ]
                    sortie.append(f"composer_support{compositions}")
                else:
                    sortie.append(f"{appel['name']}({appel['args'].get('id', '')})")
        elif isinstance(message, ToolMessage) and message.name == "composer_support":
            texte = message.text
            sortie.append(
                f"-> {message.status}, refuse={"n'est pas possible" in texte}, "
                f"marche={'analyse dédiée' in texte}"
            )
    return sortie


def test_une_courbe_demandee_apres_une_analyse_a_plusieurs_mesures_est_publiee(racine):
    graphe = make_graph()
    if graphe.checkpointer is None:
        graphe.checkpointer = InMemorySaver()
    rates = []
    for i, demande in enumerate(DEMANDES):
        fiche = creer_projet(racine, f"Courbe {i}")
        projet = fiche["id"]
        definir_glossaire(racine, projet, GLOSSAIRE)
        ajouter_source(racine, projet, "ventes.csv", source())
        cfg: RunnableConfig = {"configurable": {"thread_id": f"courbe-{i}"}}
        resultat: dict = {}
        for texte in (PREMIER_TOUR, demande):
            entree = {"messages": [{"role": "user", "content": texte}], "projet": projet}
            resultat = graphe.invoke(entree, cfg)
        compositions = compositions_publiees(racine, projet)
        if not courbe_du_ca(compositions):
            rates.append(
                f"{demande!r} : compositions publiées {compositions} ; "
                f"trajectoire : {trajectoire(resultat)}"
            )
    reussis = len(DEMANDES) - len(rates)
    print(f"graphique demandé : {reussis}/5")
    assert reussis >= SEUIL, f"{reussis}/5 (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)
