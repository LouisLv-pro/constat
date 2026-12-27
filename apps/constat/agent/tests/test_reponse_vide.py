"""Une réponse finale vide est une erreur réessayable, jamais un tour qui finit sans un mot."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from constat.graph import build_agent

SQL = "SELECT ville, SUM(ca) AS ca FROM ventes GROUP BY ville"
FIL: RunnableConfig = {"configurable": {"thread_id": "fil-vide"}}
VIDE = AIMessage(content="", response_metadata={"finish_reason": "stop"})


def question(projet: Any) -> Any:
    return {"messages": [HumanMessage("CA par ville ?")], "projet": projet.id}


@pytest.mark.parametrize(
    "contenu",
    ["", " \n", [], [{"type": "text", "text": ""}]],
    ids=["vide", "blancs", "sans-bloc", "bloc-vide"],
)
def test_une_reponse_vide_est_une_erreur_reessayable(faux_modele, projet, contenu):
    # Bug attrapé : le tour finit sans texte, sans étape et sans erreur, la question reste seule.
    modele = faux_modele(AIMessage(content=contenu))
    sortie = build_agent(modele, racine=projet.racine).invoke(question(projet))

    assert modele.appels == 1
    assert sortie["erreur"]["classe"] == "inconnue"
    assert sortie["erreur"]["reessayable"] is True
    assert "rien répondu" in sortie["erreur"]["message"]


def test_reessayer_repose_la_question_sans_la_reponse_vide(faux_modele, projet):
    # Bug attrapé : la réponse vide reste dans le fil, le modèle reçoit un historique qui finit par
    # elle et non par la question.
    modele = faux_modele(VIDE, "Paris est devant.")
    agent = build_agent(modele, InMemorySaver(), racine=projet.racine)
    agent.invoke(question(projet), FIL)
    sortie = agent.invoke({"projet": projet.id}, FIL)

    assert [type(m) for m in sortie["messages"]] == [HumanMessage, AIMessage]
    assert sortie["messages"][-1].content == "Paris est devant."
    assert sortie["erreur"] is None


def test_un_tour_qui_a_reussi_une_etape_n_est_pas_une_erreur(faux_modele, appel_outil, projet):
    # Bug attrapé : l'analyse est là, à l'écran, et l'interface annonce un échec.
    requete = {"id": "ca-ville", "description": "CA par ville", "sql": SQL}
    modele = faux_modele(appel_outil("interroger", requete), VIDE)
    sortie = build_agent(modele, racine=projet.racine).invoke(question(projet))

    assert modele.appels == 2
    assert sortie["erreur"] is None


def test_un_tour_dont_la_seule_etape_est_refusee_reste_une_erreur(faux_modele, appel_outil, projet):
    # Bug attrapé : un refus compte comme un travail fait, et l'utilisateur n'a aucune réponse.
    requete = {"id": "interdit", "description": "Hors des sources", "sql": "SELECT * FROM absente"}
    modele = faux_modele(appel_outil("interroger", requete), VIDE)
    sortie = build_agent(modele, racine=projet.racine).invoke(question(projet))

    assert modele.appels == 2
    assert sortie["erreur"]["reessayable"] is True
    assert "rien répondu" in sortie["erreur"]["message"]


def test_une_etape_reussie_du_tour_precedent_ne_compte_pas(faux_modele, appel_outil, projet):
    # Bug attrapé : dans un fil qui a déjà une analyse, un tour muet passe pour réussi.
    requete = {"id": "ca-ville", "description": "CA par ville", "sql": SQL}
    modele = faux_modele(appel_outil("interroger", requete), "Paris est devant.", VIDE)
    agent = build_agent(modele, InMemorySaver(), racine=projet.racine)
    agent.invoke(question(projet), FIL)
    sortie = agent.invoke(question(projet), FIL)

    assert modele.appels == 3
    assert sortie["erreur"]["reessayable"] is True
    assert "rien répondu" in sortie["erreur"]["message"]


@pytest.mark.parametrize(
    "bloc",
    [
        {"type": "thinking", "thinking": "Je compare.", "signature": "S1"},
        {"type": "redacted_thinking", "data": "xyz"},
        {"type": "reasoning", "reasoning": "Je compare."},
    ],
    ids=["thinking", "redacted", "reasoning"],
)
def test_une_reflexion_seule_est_une_erreur_reessayable(faux_modele, projet, bloc):
    # Spec 107, bug attrapé : le tour finit en silence avec un fournisseur, en erreur avec un autre.
    seule = AIMessage(content=[bloc, {"type": "text", "text": " "}])
    sortie = build_agent(faux_modele(seule), racine=projet.racine).invoke(question(projet))

    assert [type(m) for m in sortie["messages"]] == [HumanMessage]
    assert sortie["erreur"]["reessayable"] is True
    assert "rien répondu" in sortie["erreur"]["message"]


def test_une_reflexion_seule_apres_une_etape_reussie_n_est_pas_une_erreur(
    faux_modele, appel_outil, projet
):
    # Bug attrapé : l'analyse est à l'écran, et l'interface annonce un échec.
    requete = {"id": "ca-ville", "description": "CA par ville", "sql": SQL}
    seule = AIMessage(content=[{"type": "thinking", "thinking": "Fini.", "signature": "S1"}])
    modele = faux_modele(appel_outil("interroger", requete), seule)
    sortie = build_agent(modele, racine=projet.racine).invoke(question(projet))

    assert sortie["messages"][-1].content == seule.content
    assert sortie["erreur"] is None


def test_une_sortie_coupee_sans_texte_garde_sa_classe(faux_modele, projet):
    # Bug attrapé : toute la sortie est partie en réflexion ; réessayer couperait au même endroit.
    modele = faux_modele(AIMessage(content="", response_metadata={"finish_reason": "length"}))
    sortie = build_agent(modele, racine=projet.racine).invoke(question(projet))

    assert sortie["erreur"]["classe"] == "sortie_coupee"
