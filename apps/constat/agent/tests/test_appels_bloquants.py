"""Aucune E/S bloquante sur la boucle d'événements (relecture du lot 3, essai dans le navigateur).

Le serveur (`langgraph dev`) surveille sa boucle avec `blockbuster` : un `glob` dans un hook
async (`ChoixDocuments`) faisait échouer tout tour d'un projet qui a un document. Et
`create_agent` appelle un hook sans jumeau async (`before_agent` seul) sur la boucle elle-même.

Ces tests font tourner l'agent par `ainvoke`, avec `blockbuster` actif dans sa configuration par
défaut : plus stricte que celle du serveur, qui tolère encore lectures, `stat` et écritures
simples. Toute lecture ou écriture de fichier, `glob`, `stat` ou sous-processus fait sur la
boucle lève `BlockingError`. Le projet est riche : une source avec une colonne sensible, deux
analyses, une requête certifiée, un document dans Connaissances, une note de mémoire, un skill,
un agent de l'utilisateur, un événement de contexte métier.
"""

import asyncio
import copy
import tempfile
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from constat import (
    agents,
    assistant,
    certifiees,
    config,
    connaissances,
    connexions,
    contrats,
    evenements,
    journal,
    metriques,
    projets,
    requetes,
    skills,
)
from constat.decisions import HORS_SUJET
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet
from constat.middleware import BUDGET_ATTEINT, PLAFOND_CONTEXTE, SANS_PROJET

blockbuster = pytest.importorskip("blockbuster")

CSV_VENTES = (
    b"ville,client,mois,ca\n"
    b"Paris,Alice Martin,2026-01,150\n"
    b"Paris,Bob Durand,2026-02,130\n"
    b"Paris,Alice Martin,2026-03,140\n"
    b"Lyon,Chloe Petit,2026-01,100\n"
    b"Lyon,Chloe Petit,2026-02,110\n"
    b"Lyon,Bob Durand,2026-03,100\n"
    b"Lille,Alice Martin,2026-01,60\n"
    b"Lille,Chloe Petit,2026-02,50\n"
    b"Lille,Bob Durand,2026-03,70\n"
)

SKILL = "methode"
AGENT = "analyste-ventes"
DEMANDE = "Quel est le chiffre d'affaires par ville et par mois sur le trimestre ?"

# Les nombres cités sont ceux des analyses `ventes-par-ville` et `ca-mensuel`.
SUPPORT = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre 2026",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ventes-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€, premier trimestre 2026",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris fait 420, loin devant Lille.",
                },
                {
                    "analyse": "ca-mensuel",
                    "titre": "Le CA reste stable",
                    "sous_titre": "CA mensuel en k€",
                    "polarite": "HIGHER_IS_BETTER",
                },
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}


def projet_riche(racine: Path) -> str:
    id_projet = projets.creer_projet(racine, "Ventes async")["id"]
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_VENTES)
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    for colonne in contrat["colonnes"]:
        if colonne["nom"] == "client":
            colonne["sensible"] = True
        if colonne["nom"] == "ville":
            colonne["role"] = "dimension"
    contrats.definir_contrat(racine, id_projet, "ventes", contrat)
    for analyse, sql in (
        ("ventes-par-ville", "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville"),
        ("ca-mensuel", "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois ORDER BY mois"),
    ):
        resultat = requetes.interroger(racine, id_projet, sql, analyse, f"Analyse {analyse}")
        assert resultat.ok, resultat.texte
    certifiees.certifier(racine, id_projet, "ventes-par-ville", "Quel est le CA par ville ?")
    connaissances.ajouter_document(
        racine,
        id_projet,
        "bilan.md",
        b"# Bilan du trimestre\n\nLe chiffre d'affaires par ville progresse a Paris.\n",
    )
    projets.ajouter_note(racine, id_projet, "Les montants sont en milliers d'euros.")
    skills.definir(
        racine, "projet", id_projet, SKILL, "Méthode d'analyse.", "Plan en trois points."
    )
    agents.definir(
        racine,
        "projet",
        id_projet,
        AGENT,
        "Analyste des ventes.",
        SKILL,
        ["interroger", "composer_support", "memoriser"],
    )
    evenements.definir(
        racine,
        id_projet,
        [{"debut": "2026-01-10", "fin": None, "titre": "Soldes", "description": "", "mesures": []}],
    )
    return id_projet


def sous_surveillance[T](lancer: Callable[[], Coroutine[Any, Any, T]]) -> T:
    """`asyncio.run(lancer())`, `blockbuster` actif pendant toute la boucle seulement."""
    surveillant = blockbuster.BlockBuster()
    surveillant.activate()
    try:
        return asyncio.run(lancer())
    finally:
        surveillant.deactivate()


def question(texte: str, projet: str, **autres: Any) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": texte}], "projet": projet, **autres}


def question_a_carte(texte: str, projet: str) -> dict[str, Any]:
    """Une question avec une pièce jointe : `memoriser` y demande une carte (spec 92)."""
    piece = {"nature": "source", "id": "ventes", "nom": "ventes.csv"}
    message = HumanMessage(content=texte, additional_kwargs={"pieces": [piece]})
    return {"messages": [message], "projet": projet}


def appel(nom: str, args: dict[str, Any], identifiant: str) -> AIMessage:
    return AIMessage(
        content="", tool_calls=[{"name": nom, "args": args, "id": identifiant, "type": "tool_call"}]
    )


def evenements_du_journal(racine: Path, id_projet: str) -> list[dict[str, Any]]:
    return journal.evenements(projets.projet_existant(racine, id_projet))


def reponses_outil(resultat: dict[str, Any], identifiant: str) -> list[ToolMessage]:
    return [
        m
        for m in resultat["messages"]
        if isinstance(m, ToolMessage) and m.tool_call_id == identifiant
    ]


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


@pytest.fixture
def riche(racine: Path) -> str:
    return projet_riche(racine)


def test_un_tour_avec_interroger_et_composer_support_ne_bloque_pas_la_boucle(
    faux_modele, racine, riche
):
    # Bug attrapé : `ChoixDocuments.abefore_agent` liste Connaissances (`glob`) sur la boucle, et
    # les hooks sans jumeau async (gardes, contexte du projet, DuckDB de la queue) y tournent.
    modele = faux_modele(
        appel(
            "interroger",
            {
                "sql": "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois",
                "id": "ca-du-tour",
                "description": "CA par mois",
            },
            "appel-interroger",
        ),
        appel("composer_support", copy.deepcopy(SUPPORT), "appel-support"),
        AIMessage(content="Voici le bilan."),
    )
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    assert resultat["messages"][-1].content == "Voici le bilan."
    (interroge,) = reponses_outil(resultat, "appel-interroger")
    assert interroge.status != "error", interroge.content
    assert len(reponses_outil(resultat, "appel-support")) == 1
    # Le contexte du projet a bien été lu (tête et queue), hors de la boucle.
    assert modele.appels == 3
    assert "<contexte_projet>" in str(modele.recus[0])


def test_avec_jev_la_garde_et_le_choix_des_documents_ne_bloquent_pas_la_boucle(
    faux_modele, faux_classifieur, racine, riche, monkeypatch
):
    # Bug attrapé : la garde de périmètre lit le projet (sensible ? skills actifs ?) et écrit le
    # journal sur la boucle ; le choix des documents par Jev lit Connaissances.
    monkeypatch.setattr(config, "JEV_A_ENREGISTRER", "ombre", raising=False)
    monkeypatch.setattr(config, "SEUIL_DOCUMENT_UTILE", 0.5, raising=False)
    # `destination` est le seul `Choice` posé ici : le faux y répond par `polarite_defaut`.
    classifieur = faux_classifieur(noul=0.9, polarite_defaut="note")
    agent = build_agent(faux_modele("Voici."), racine=racine, classifieur=classifieur)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    assert resultat["messages"][-1].content == "Voici."
    assert classifieur.appels >= 2  # garde du tour, puis documents utiles
    assert resultat["documents"], resultat["documents"]
    # L'écriture au journal (batterie en ombre) a bien eu lieu, hors de la boucle.
    assert "jev" in {e["type"] for e in evenements_du_journal(racine, riche)}


def test_un_skill_appele_par_un_agent_de_l_utilisateur_ne_bloque_pas_la_boucle(
    faux_modele, racine, riche
):
    # Bug attrapé : l'agent de l'utilisateur (lu à chaque appel au modèle et à chaque outil) et
    # les consignes du skill sont lus sur la boucle.
    modele = faux_modele(
        appel(
            "interroger",
            {"sql": "SELECT count(*) AS n FROM ventes", "id": "compte", "description": "Compte"},
            "appel-compte",
        ),
        AIMessage(content="Fait."),
    )
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(
        lambda: agent.ainvoke(question(f"/{SKILL} {DEMANDE}", riche, agent_utilisateur=AGENT))
    )

    assert resultat["messages"][-1].content == "Fait."
    assert resultat["skill"] == SKILL
    assert "Plan en trois points." in str(modele.recus[0])


def test_le_modele_cree_au_premier_appel_ne_bloque_pas_la_boucle(faux_modele, racine, riche):
    # Bug attrapé : chemin du serveur (`make_graph` passe une fabrique) : la création du modèle,
    # qui lit les connexions déclarées, tourne sur la boucle.
    modele = faux_modele("Bonjour.")
    agent = build_agent(lambda: modele, racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    assert resultat["messages"][-1].content == "Bonjour."


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_memoriser_valide_ou_refuse_ne_bloque_pas_la_boucle(faux_modele, racine, riche, decision):
    # Bug attrapé : la validation humaine note un refus au journal sur la boucle.
    modele = faux_modele(
        appel("memoriser", {"note": "Le CA est en milliers d'euros."}, "appel-note"),
        AIMessage(content="Noté."),
    )
    agent = build_agent(modele, checkpointer=InMemorySaver(), racine=racine)
    fil: RunnableConfig = {"configurable": {"thread_id": f"fil-{decision}"}}

    entree = question_a_carte("Retiens que le CA est en k€.", riche)
    sous_surveillance(lambda: agent.ainvoke(entree, fil))
    (interruption,) = agent.get_state(fil).interrupts
    assert "action_requests" in interruption.value, interruption.value
    reprise = Command(resume={"decisions": [{"type": decision}]})
    resultat = sous_surveillance(lambda: agent.ainvoke(reprise, fil))

    assert resultat["messages"][-1].content == "Noté."
    (note,) = reponses_outil(resultat, "appel-note")
    assert (note.status == "error") is (decision == "reject"), note
    notees = [e["details"] for e in evenements_du_journal(racine, riche) if e["type"] == "note"]
    attendue = "refusee" if decision == "reject" else "approuvee"
    assert {"decision": attendue} in notees, notees


def test_l_elagage_des_apercus_anciens_ne_bloque_pas_la_boucle(faux_modele, racine, riche):
    # Bug attrapé : `Compaction` lit la forme des analyses élaguées sur la boucle.
    passe = [
        HumanMessage(content="CA par ville ?"),
        appel(
            "interroger",
            {"sql": "SELECT 1", "id": "ventes-par-ville", "description": "x"},
            "appel-ancien",
        ),
        ToolMessage(content="Aperçu ancien", tool_call_id="appel-ancien"),
        AIMessage(content="Paris mène."),
    ]
    modele = faux_modele("Voici.")
    agent = build_agent(modele, racine=racine)
    entree = {
        "messages": [*passe, HumanMessage(content=DEMANDE)],
        "projet": riche,
        "elagues": ["appel-ancien"],
    }

    resultat = sous_surveillance(lambda: agent.ainvoke(entree))

    assert resultat["messages"][-1].content == "Voici."
    envoye = [m for m in modele.recus[0] if getattr(m, "tool_call_id", None) == "appel-ancien"]
    assert envoye and envoye[0].content != "Aperçu ancien"


def test_un_dossier_de_donnees_atteint_par_un_lien_symbolique_ne_bloque_pas_la_boucle(
    faux_modele, racine, riche, tmp_path
):
    # Bug attrapé : `Path.resolve()` (validation du projet) suit le lien par `os.readlink`, que
    # le serveur refuse aussi sur la boucle.
    lien = tmp_path / "lien"
    lien.symlink_to(racine, target_is_directory=True)
    agent = build_agent(faux_modele("Voici."), racine=lien)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    assert resultat["messages"][-1].content == "Voici."


class ModeleEnPanne(GenericFakeChatModel):
    """Faux modèle dont chaque appel lève `panne` (clé absente, réseau coupé…)."""

    panne: Any = None

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ModeleEnPanne":
        return self

    def _generate(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
        raise self.panne


def test_un_appel_au_modele_en_echec_est_classe_sans_bloquer_la_boucle(racine, riche):
    # Bug attrapé (vu sous `langgraph dev`, sans clé de modèle) : `ErreurModele.awrap_model_call`
    # classe l'exception sur la boucle ; le nettoyage des chemins du message résout le dossier
    # personnel (`os.readlink`) : `BlockingError`, et l'interface affiche « An internal error
    # occurred » au lieu de l'erreur classée.
    modele = ModeleEnPanne(messages=iter([]), panne=RuntimeError(f"Panne dans {racine}/x"))
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    erreur = resultat["erreur"]
    assert erreur is not None and erreur["classe"]
    assert str(racine) not in erreur["message"]


def test_une_sortie_coupee_est_signalee_sans_bloquer_la_boucle(faux_modele, racine, riche):
    # Bug attrapé : la réponse coupée (`finish_reason: length`) pose l'erreur `sortie_coupee`
    # par le même nettoyage de chemins, sur la boucle.
    coupee = AIMessage(content="Le chiffre", response_metadata={"finish_reason": "length"})
    agent = build_agent(faux_modele(coupee), racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    assert resultat["erreur"]["classe"] == "sortie_coupee"


def test_les_graphes_projet_et_assistant_en_async_ne_bloquent_pas_la_boucle(
    faux_modele, racine, riche
):
    # Garde-fou : leurs nœuds sont synchrones, LangGraph les passe dans un fil ; un nœud rendu
    # `async def` qui lirait un fichier serait attrapé ici.
    graphe = build_graphe_projet(racine)
    sortie = sous_surveillance(lambda: graphe.ainvoke({"action": "ouvrir", "projet": riche}))
    assert sortie["ok"] is True, sortie

    modele = faux_modele(appel("proposer", {"colonnes": []}, "appel-proposer"))
    graphe_assistant = assistant.build_assistant(modele, racine=racine)
    entree = {"assistant": "documenter", "projet": riche, "cible": "ventes"}
    resultat = sous_surveillance(lambda: graphe_assistant.ainvoke(entree))
    assert isinstance(resultat, dict)
    assert modele.appels == 1


def test_le_premier_refus_du_graphe_projet_ne_bloque_pas_la_boucle(racine, riche, monkeypatch):
    # Bug attrapé (vu sous `langgraph dev`, serveur neuf) : `aprojet` rend le refus sur la boucle ;
    # le nettoyage des chemins cherche le dossier temporaire (`os.getcwd`, retenu ensuite par
    # `tempfile`) et l'interface affiche « Le serveur de l'agent ne répond pas » à la place de la
    # raison.
    monkeypatch.setattr(tempfile, "tempdir", None)
    graphe = build_graphe_projet(racine)
    entree = {"action": "lier_source", "projet": riche, "chemin_fichier": "exports/ventes.csv"}

    sortie = sous_surveillance(lambda: graphe.ainvoke(entree))

    assert sortie["ok"] is False
    assert sortie["erreur"].startswith("Chemin invalide")


# --- Tours qui s'arrêtent : chaque branche d'arrêt passe aussi par `ainvoke` sous surveillance ---

CSV_DATES = (
    b"date,ville,ca\n"
    b"2026-02-10,Paris,60\n"
    b"2026-02-10,Lyon,50\n"
    b"2026-03-10,Paris,50\n"
    b"2026-03-10,Lyon,20\n"
)
METRIQUE_CA = {
    "id": "ca",
    "libelle": "Chiffre d'affaires",
    "description": "CA du test.",
    "table": "ventes",
    "expression": "sum(ca)",
    "filtre": "",
    "unite": "k€",
    "polarite": "HIGHER_IS_BETTER",
    "synonymes": [],
}
DEMANDE_POURQUOI = "/pourquoi ca entre février et mars 2026"
SQL_COMPTE = "SELECT count(*) AS n FROM ventes"


def projet_pourquoi(racine: Path) -> str:
    id_projet = projets.creer_projet(racine, "Ventes dates")["id"]
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_DATES)
    metriques.definir(racine, id_projet, [METRIQUE_CA])
    return id_projet


def analyses_pourquoi(racine: Path, id_projet: str) -> list[Path]:
    dossier = projets.projet_existant(racine, id_projet) / "analyses"
    return list(dossier.glob("pourquoi-*"))


def test_un_fil_au_budget_de_tokens_repond_la_phrase_fixe_sans_bloquer_la_boucle(
    faux_modele, racine, riche, monkeypatch
):
    # Bug attrapé : `GardeProjet.before_model` (sans jumeau async) lit autre chose que l'état.
    monkeypatch.setattr(config, "BUDGET_TOKENS_PAR_FIL", 100)
    monkeypatch.setattr(config, "BUDGET_COUT_PAR_FIL", 0)
    modele = faux_modele("Ne doit pas être appelé.")
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche, tokens=500)))

    assert resultat["messages"][-1].content == BUDGET_ATTEINT
    assert modele.appels == 0


def test_un_fil_au_budget_en_cout_repond_la_phrase_fixe_sans_bloquer_la_boucle(
    faux_modele, racine, riche, monkeypatch
):
    monkeypatch.setattr(config, "BUDGET_COUT_PAR_FIL", 1.0)
    modele = faux_modele("Ne doit pas être appelé.")
    agent = build_agent(modele, racine=racine)
    usage = {"origine": "rapporte", "cout": 2.0}

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche, usage=usage)))

    assert resultat["messages"][-1].content == BUDGET_ATTEINT
    assert modele.appels == 0


def test_le_plafond_d_appels_au_modele_arrete_le_tour_sans_bloquer_la_boucle(
    faux_modele, appels_sans_fin, racine, riche, monkeypatch
):
    monkeypatch.setattr(config, "MAX_APPELS_MODELE_PAR_TOUR", 3)
    args = {"sql": SQL_COMPTE, "id": "boucle", "description": "Compte"}
    modele = faux_modele(appels_sans_fin("interroger", args))
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    assert modele.appels == 3
    dernier = resultat["messages"][-1]
    assert isinstance(dernier, AIMessage) and dernier.tool_calls == []
    assert str(dernier.content).strip() != ""


def test_le_plafond_d_appels_d_outils_arrete_le_tour_sans_bloquer_la_boucle(
    faux_modele, appels_sans_fin, racine, riche, monkeypatch
):
    monkeypatch.setattr(config, "MAX_APPELS_MODELE_PAR_TOUR", 10)
    monkeypatch.setattr(config, "MAX_APPELS_OUTILS_PAR_TOUR", 2)
    args = {"sql": SQL_COMPTE, "id": "boucle", "description": "Compte"}
    modele = faux_modele(appels_sans_fin("interroger", args))
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    assert modele.appels <= 3
    dernier = resultat["messages"][-1]
    assert isinstance(dernier, AIMessage) and dernier.tool_calls == []


@pytest.mark.parametrize("id_projet", ["inconnu", None])
def test_un_projet_inconnu_ou_absent_repond_la_phrase_fixe_sans_bloquer_la_boucle(
    faux_modele, racine, riche, id_projet
):
    modele = faux_modele("Ne doit pas être appelé.")
    agent = build_agent(modele, racine=racine)
    entree: dict[str, Any] = {"messages": [{"role": "user", "content": DEMANDE}]}
    if id_projet is not None:
        entree["projet"] = id_projet

    resultat = sous_surveillance(lambda: agent.ainvoke(entree))

    assert resultat["messages"][-1].content == SANS_PROJET
    assert modele.appels == 0


def test_un_refus_de_perimetre_par_jev_ne_bloque_pas_la_boucle(
    faux_modele, faux_classifieur, racine, riche, monkeypatch
):
    monkeypatch.setattr(config, "SEUIL_HORS_SUJET", 0.15, raising=False)
    monkeypatch.setattr(config, "MIN_CARACTERES_GARDE", 12, raising=False)
    monkeypatch.setattr(config, "DECISIONS_ACTIVES", True, raising=False)
    modele = faux_modele("Ne doit pas être appelé.")
    classifieur = faux_classifieur(noul=0.0)
    agent = build_agent(modele, racine=racine, classifieur=classifieur)

    resultat = sous_surveillance(
        lambda: agent.ainvoke(question("Écris-moi un poème sur l'automne", riche))
    )

    assert resultat["messages"][-1].content == HORS_SUJET
    assert classifieur.appels == 1
    assert modele.appels == 0


def test_jev_en_panne_laisse_le_tour_aller_au_modele_sans_bloquer_la_boucle(
    faux_modele, classifieur_en_panne, racine, riche, monkeypatch
):
    monkeypatch.setattr(config, "DECISIONS_ACTIVES", True, raising=False)
    modele = faux_modele("Voici.")
    agent = build_agent(modele, racine=racine, classifieur=classifieur_en_panne)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    assert resultat["messages"][-1].content == "Voici."
    assert classifieur_en_panne.appels >= 1
    assert modele.appels == 1


def test_un_projet_sensible_sans_modele_local_est_refuse_sans_bloquer_la_boucle(
    faux_modele, racine, riche, monkeypatch
):
    monkeypatch.delenv("LANGSMITH_TRACING", raising=False)
    monkeypatch.delenv("LANGCHAIN_TRACING_V2", raising=False)
    projets.definir_sensibilite(racine, riche, True)
    modele = faux_modele("Ne doit pas être appelé.")
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    assert resultat["messages"][-1].content == connexions.REFUS_MODELE_LOCAL
    assert modele.appels == 0


def test_un_projet_sensible_avec_le_tracage_actif_est_refuse_sans_bloquer_la_boucle(
    faux_modele, racine, riche, monkeypatch
):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    projets.definir_sensibilite(racine, riche, True)
    modele = faux_modele("Ne doit pas être appelé.")
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    assert resultat["messages"][-1].content == connexions.REFUS_TRACES
    assert modele.appels == 0


def test_le_plafond_du_contexte_repond_la_phrase_fixe_sans_bloquer_la_boucle(
    faux_modele, racine, riche, monkeypatch
):
    # Bug attrapé : `PlafondContexte` lit le manifeste des modèles (plafond de la fenêtre).
    monkeypatch.setattr(config, "MAX_CONTEXTE_APPEL_TOKENS", 300, raising=False)
    modele = faux_modele("Ne doit pas être appelé.")
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    assert resultat["messages"][-1].content == PLAFOND_CONTEXTE
    assert modele.appels == 0
    assert resultat["taille_contexte"] > 300


@pytest.mark.parametrize(
    ("args", "motif"),
    [
        ({"sql": "SELECT * FROM read_csv('/etc/hosts')", "id": "x", "description": "x"}, "sql"),
        (
            {"sql": "SELECT 1 AS n", "id": "ventes-par-ville", "description": "x"},
            "reserve",
        ),
        ({"sql": "SELECT 1 AS n", "id": "pourquoi-x", "description": "x"}, "reserve"),
    ],
)
def test_interroger_refuse_est_classe_et_note_au_journal_sans_bloquer_la_boucle(
    faux_modele, racine, riche, args, motif
):
    modele = faux_modele(appel("interroger", args, "appel-refus"), AIMessage(content="Refusé."))
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    (refus,) = reponses_outil(resultat, "appel-refus")
    assert refus.status == "error", refus.content
    notes = [
        e["details"] for e in evenements_du_journal(racine, riche) if e["type"] == "refus_requete"
    ]
    assert {"motif": motif} in notes, notes


def test_composer_support_refuse_un_nombre_absent_sans_bloquer_la_boucle(
    faux_modele, racine, riche
):
    support = copy.deepcopy(SUPPORT)
    support["sections"][0]["diapositives"][0]["commentaire"] = "Paris fait 987654."
    modele = faux_modele(
        appel("composer_support", support, "appel-support"), AIMessage(content="Ok.")
    )
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    (refus,) = reponses_outil(resultat, "appel-support")
    assert refus.status == "error", refus.content
    assert "987654" in str(refus.content)
    assert not resultat.get("artefacts")


def test_memoriser_sur_un_projet_supprime_en_cours_de_tour_est_refuse_sans_bloquer_la_boucle(
    faux_modele, racine, riche
):
    modele = faux_modele(
        appel("memoriser", {"note": "Le CA est en milliers d'euros."}, "appel-note"),
        AIMessage(content="Fini."),
    )
    agent = build_agent(modele, checkpointer=InMemorySaver(), racine=racine)
    fil: RunnableConfig = {"configurable": {"thread_id": "fil-supprime"}}

    entree = question_a_carte("Retiens que le CA est en k€.", riche)
    sous_surveillance(lambda: agent.ainvoke(entree, fil))
    projets.supprimer_projet(racine, riche, "Ventes async")
    reprise = Command(resume={"decisions": [{"type": "approve"}]})
    resultat = sous_surveillance(lambda: agent.ainvoke(reprise, fil))

    (note,) = reponses_outil(resultat, "appel-note")
    assert note.status == "error", note.content
    assert resultat["messages"][-1].content == "Fini."


def test_pourquoi_calcule_la_decomposition_sans_bloquer_la_boucle(faux_modele, racine):
    # Bug attrapé : `AppelSkill` décompose l'écart (DuckDB, écriture des analyses) sur la boucle.
    id_projet = projet_pourquoi(racine)
    modele = faux_modele("Voici l'écart.")
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE_POURQUOI, id_projet)))

    assert resultat["messages"][-1].content == "Voici l'écart."
    assert resultat["skill"] == "pourquoi"
    assert resultat["analyses_du_fil"], resultat["analyses_du_fil"]
    assert analyses_pourquoi(racine, id_projet)


def test_pourquoi_est_refuse_avant_tout_calcul_au_budget_atteint_sans_bloquer_la_boucle(
    faux_modele, racine, monkeypatch
):
    monkeypatch.setattr(config, "BUDGET_TOKENS_PAR_FIL", 100)
    monkeypatch.setattr(config, "BUDGET_COUT_PAR_FIL", 0)
    id_projet = projet_pourquoi(racine)
    modele = faux_modele("Ne doit pas être appelé.")
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(
        lambda: agent.ainvoke(question(DEMANDE_POURQUOI, id_projet, tokens=500))
    )

    assert resultat["messages"][-1].content == BUDGET_ATTEINT
    assert modele.appels == 0
    assert analyses_pourquoi(racine, id_projet) == []


def test_une_mesure_compilee_s_execute_sans_bloquer_la_boucle(
    faux_modele, racine, riche, monkeypatch
):
    # Bug attrapé : la compilation d'une `mesure` (périodes, relations, contrats) lit le projet.
    monkeypatch.setattr(config, "MESURE_COMPILEE", True, raising=False)
    metriques.definir(racine, riche, [METRIQUE_CA])
    mesure = {"metrique": "ca", "dimensions": ["ville"]}
    modele = faux_modele(
        appel(
            "interroger", {"mesure": mesure, "id": "ca-ville", "description": "CA"}, "appel-mesure"
        ),
        AIMessage(content="Fait."),
    )
    agent = build_agent(modele, racine=racine)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    (reponse,) = reponses_outil(resultat, "appel-mesure")
    assert reponse.status != "error", reponse.content
    assert "ca-ville" in resultat["analyses_du_fil"]


def test_la_composition_choisie_par_jev_ne_bloque_pas_la_boucle(
    faux_modele, faux_classifieur, racine, riche, monkeypatch
):
    # Spec 56 : Jev choisit la composition de `ca-mensuel` (courbe ou barres) pendant
    # `composer_support` ; contrats, métriques et journal sont lus et écrits hors de la boucle.
    monkeypatch.setattr(config, "JEV_COMPOSITION", "actif", raising=False)
    classifieur = faux_classifieur(noul=0.9, polarite_defaut="barres", confiance=0.9)
    modele = faux_modele(
        appel("composer_support", copy.deepcopy(SUPPORT), "appel-support"),
        AIMessage(content="Voici le bilan."),
    )
    agent = build_agent(modele, racine=racine, classifieur=classifieur)

    resultat = sous_surveillance(lambda: agent.ainvoke(question(DEMANDE, riche)))

    (publie,) = reponses_outil(resultat, "appel-support")
    assert publie.status != "error", publie.content
    # Spec 76 : une analyse par ville propose aussi `barres_classees` et `anneau` ; la série
    # mensuelle propose `courbe`, `barres`, `aire` et `kpi_tendance`.
    options = [set(q.criteria) for _, q in classifieur.questions("choice")]
    assert options == [
        {"barres", "barres_classees", "anneau"},
        {"courbe", "barres", "aire", "kpi_tendance"},
    ]
    decisions_jev = [
        e["details"] for e in evenements_du_journal(racine, riche) if e["type"] == "jev"
    ]
    assert decisions_jev == [
        {
            "decision": "composition",
            "cible": "sections[0].diapositives[0].graphiques[0]",
            "reponse": "barres",
            "probabilite": 0.9,
            "code": "barres",
        },
        {
            "decision": "composition",
            "cible": "sections[0].diapositives[1].graphiques[0]",
            "reponse": "barres",
            "probabilite": 0.9,
            "code": "courbe",
        },
    ]
