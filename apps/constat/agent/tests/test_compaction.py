"""Compaction d'un fil (spec 54) : `constat.compaction`.

Échec fermé quand les valeurs sensibles ne se lisent pas (relais, contrôle du résumé), ligne
élaguée figée pour tout le tour, budget en coût d'un modèle sans prix.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.messages.ai import UsageMetadata
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from constat import compaction, config, contrats, projets
from constat.graph import build_agent

EMAIL = "zoe.marchal@exemple.fr"
CSV_VENTES = (
    "ville,mois,ca,contact,salaire\n"
    f"Paris,2026-01,150,{EMAIL},48213\n"
    "Paris,2026-02,160,leo.brunet@exemple.fr,51977\n"
    "Lyon,2026-01,100,ines.garnier@exemple.fr,39751\n"
    "Lyon,2026-02,102,hugo.lemaire@exemple.fr,44059\n"
).encode()
SQL_VILLES = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"
SQL_MOIS = "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois ORDER BY mois"


class FauxModele(BaseChatModel):
    """Rend les réponses prévues dans l'ordre, puis « Réponse. ». Garde `recus` et `appels`."""

    reponses: list[AIMessage] = Field(default_factory=list)
    appels: int = 0
    recus: list[list[BaseMessage]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "faux-modele-compaction"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "FauxModele":
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        self.appels += 1
        self.recus.append(list(messages))
        reponse = self.reponses.pop(0) if self.reponses else AIMessage(content="Réponse.")
        return ChatResult(generations=[ChatGeneration(message=reponse)])


def msg(texte: str = "", *, entree: int, sortie: int = 20, appels: Any = None) -> AIMessage:
    usage = UsageMetadata(input_tokens=entree, output_tokens=sortie, total_tokens=entree + sortie)
    return AIMessage(content=texte, tool_calls=appels or [], usage_metadata=usage)


def interroger(sql: str, id_analyse: str, call_id: str, entree: int) -> AIMessage:
    args = {"sql": sql, "id": id_analyse, "description": f"Analyse {id_analyse}"}
    return msg(entree=entree, appels=[{"name": "interroger", "args": args, "id": call_id}])


def question(contenu: str, id_projet: str) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": contenu}], "projet": id_projet}


def fil(nom: str) -> RunnableConfig:
    return {"configurable": {"thread_id": nom}}


@pytest.fixture
def racine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    dossier = tmp_path / "donnees"
    dossier.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", dossier, raising=False)
    return dossier


def projet_illisible(racine: Path) -> str:
    """Projet dont `contact` et `salaire` sont sensibles, puis la source supprimée : les valeurs
    sensibles ne se lisent plus."""
    id_projet = projets.creer_projet(racine, "Ventes E")["id"]
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_VENTES)
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] in ("contact", "salaire")
    contrats.definir_contrat(racine, id_projet, "ventes", contrat)
    (racine / "projets" / id_projet / "sources" / "ventes.csv").unlink()
    return id_projet


def test_source_illisible_le_relais_ne_cite_aucune_valeur(racine):
    # Bug attrapé : source illisible, `masquage` ne lève pas, le relais reprend en clair une
    # demande et le titre du fil qui citent une valeur sensible (branche « échec fermé » morte).
    id_projet = projet_illisible(racine)
    analyses = racine / "projets" / id_projet / "analyses"
    analyses.mkdir(parents=True, exist_ok=True)
    (analyses / "suivi.csv").write_bytes(b"ville,ca\nParis,310\nLyon,202\n")
    (analyses / "suivi.json").write_text(
        json.dumps({"sql": SQL_VILLES, "description": f"Ventes de {EMAIL}", "choix": {}}),
        encoding="utf-8",
    )
    note = {"name": "memoriser", "args": {"note": f"Suivre {EMAIL}"}, "id": "m-1"}
    etat = {
        "titre": f"Contact {EMAIL}",
        "messages": [
            {"type": "human", "content": f"Montre les ventes de {EMAIL}"},
            {"type": "ai", "content": "", "tool_calls": [note]},
            {"type": "tool", "content": "Noté.", "tool_call_id": "m-1", "status": "success"},
        ],
        "analyses_du_fil": ["suivi"],
        "artefacts": [{"support": "bilan", "version": 2, "titre": f"Bilan {EMAIL}"}],
    }

    texte = compaction.relais(racine, id_projet, etat)

    assert EMAIL not in texte
    assert texte.startswith("Suite de la conversation")
    assert "suivi" in texte and "(bilan, v2)" in texte  # les identifiants restent


def test_source_illisible_controler_resume_ne_garde_aucune_ligne(racine):
    # Bug attrapé : `controler_resume` garde une ligne qui cite une valeur sensible quand la
    # source ne se lit pas (son `except` ne voit jamais l'illisibilité).
    id_projet = projet_illisible(racine)

    gardees, rejets = compaction.controler_resume(
        racine / "projets" / id_projet, [], {"decisions": [f"Relancer {EMAIL}"]}
    )

    assert gardees["decisions"] == []
    assert rejets


def test_une_analyse_relancee_pendant_le_tour_ne_change_pas_la_ligne_elaguee(racine, monkeypatch):
    # Bug attrapé : les lignes d'une analyse élaguée sont relues sur le disque à chaque appel du
    # tour ; une relance de cette analyse en cours de tour change le préfixe envoyé (cache perdu).
    monkeypatch.setattr(config, "SEUIL_ELAGAGE_TOKENS", 1000, raising=False)
    monkeypatch.setattr(config, "GARDER_APERCUS", 1, raising=False)
    monkeypatch.setattr(config, "PALIER_ELAGAGE", 1, raising=False)
    monkeypatch.setattr(config, "ELAGAGE", True, raising=False)
    id_projet = projets.creer_projet(racine, "Élagage E")["id"]
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_VENTES)
    faux = FauxModele(
        reponses=[
            interroger(SQL_VILLES, "evolutive", "call-a1", 500),
            msg("Réponse 1.", entree=5000),
            interroger(SQL_VILLES, "autre", "call-a2", 500),
            msg("Réponse 2.", entree=5000),
            # Tour 3 : l'élagage de `call-a1` s'applique, puis la même analyse est relancée.
            interroger(SQL_MOIS, "evolutive", "call-a3", 5000),
            msg("Réponse 3.", entree=5200),
        ]
    )
    agent = build_agent(faux, InMemorySaver(), racine=racine)
    cfg = fil("fil-relance")
    agent.invoke(question("Tour 1", id_projet), cfg)
    agent.invoke(question("Tour 2", id_projet), cfg)
    avant = faux.appels

    sortie = agent.invoke(question("Tour 3", id_projet), cfg)

    assert "lignes_elaguees" not in sortie  # état privé : l'interface ne le reçoit pas

    def elague(numero: int) -> str:
        (contenu,) = [
            str(m.content)
            for m in faux.recus[numero]
            if isinstance(m, ToolMessage) and m.tool_call_id == "call-a1"
        ]
        return contenu

    premier, second = elague(avant), elague(avant + 1)
    assert premier.startswith(compaction.PREFIXE_ELAGUE), premier
    assert "ville" in premier
    assert second == premier


def test_un_cout_inconnu_n_arrete_jamais_le_fil(racine, monkeypatch):
    # Bug attrapé : un coût inconnu compte pour 0 ou pour l'infini : le fil d'un modèle sans prix
    # s'arrête dès le premier appel, ou le budget est contourné sans que rien ne le dise.
    id_projet = projets.creer_projet(racine, "Sans prix")["id"]
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_VENTES)
    sans_prix = "openrouter:essai/sans-prix"  # déclaré au manifeste de l'utilisateur, sans prix
    entree = {"id": sans_prix, "nom": "Sans prix", "statut": "courant", "cache": "aucun"}
    (racine / "modeles.json").write_text(json.dumps([entree]), encoding="utf-8")
    monkeypatch.setattr(config, "MODEL", sans_prix, raising=False)
    monkeypatch.setattr(config, "BUDGET_COUT_PAR_FIL", 0.000001, raising=False)
    faux = FauxModele(
        reponses=[msg(f"Réponse {n}.", entree=100_000, sortie=20_000) for n in range(3)]
    )
    agent = build_agent(faux, InMemorySaver(), racine=racine)

    sorties = [agent.invoke(question("CA ?", id_projet), fil("fil-1")) for _ in range(3)]
    usage = agent.get_state(fil("fil-1")).values["usage"]

    assert [str(s["messages"][-1].content) for s in sorties] == [
        "Réponse 0.",
        "Réponse 1.",
        "Réponse 2.",
    ]
    assert usage["origine"] == "inconnu"
    assert usage["entree"] == 300_000
