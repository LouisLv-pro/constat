"""Spec 97 : un appel d'outil au JSON illisible est redemandé au modèle, jamais un arrêt muet."""

from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from constat.graph import build_agent

SQL = "SELECT ville, SUM(ca) AS ca FROM ventes GROUP BY ville"
FIL: RunnableConfig = {"configurable": {"thread_id": "fil-97"}}


def illisible(
    nom: str = "composer_support", id_: str = "casse-1", lisibles: Any = (), fin: str = "tool_calls"
) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=list(lisibles),
        invalid_tool_calls=[
            {
                "type": "invalid_tool_call",
                "id": id_,
                "name": nom,
                "args": '{"titre": "Ventes" "x"',
                "error": None,
            }
        ],
        response_metadata={"finish_reason": fin},
    )


def question(texte: str, projet: Any) -> Any:
    return {"messages": [HumanMessage(texte)], "projet": projet.id}


def sans_reponse(messages: list[BaseMessage]) -> list[str]:
    """Les appels, lisibles ou non, que le fournisseur recevrait sans leur réponse d'outil."""
    repondus = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    return [
        str(a["id"])
        for m in messages
        if isinstance(m, AIMessage)
        for a in [*m.tool_calls, *m.invalid_tool_calls]
        if a["id"] not in repondus
    ]


def test_un_appel_illisible_est_refuse_puis_le_tour_va_au_bout(faux_modele, projet):
    # Bug attrapé : le tour finit sans texte, sans support et sans erreur.
    modele = faux_modele(illisible(), "Voici la réponse.")
    sortie = build_agent(modele, racine=projet.racine).invoke(question("Un support ?", projet))

    assert sortie["messages"][-1].content == "Voici la réponse."
    assert sortie["erreur"] is None
    refus = modele.recus[1][-1]
    assert isinstance(refus, ToolMessage)
    assert (refus.tool_call_id, refus.status) == ("casse-1", "error")
    assert sans_reponse(modele.recus[1]) == []


def test_un_appel_lisible_du_meme_message_s_execute(faux_modele, projet):
    # Bug attrapé : la reprise saute vers le modèle et l'appel lisible n'est jamais exécuté.
    bon = {
        "type": "tool_call",
        "id": "bon-1",
        "name": "interroger",
        "args": {"id": "ca-ville", "description": "CA par ville", "sql": SQL},
    }
    modele = faux_modele(illisible(lisibles=[bon]), "Fini.")
    sortie = build_agent(modele, racine=projet.racine).invoke(question("CA par ville ?", projet))

    etats = {m.tool_call_id: m.status for m in modele.recus[1] if isinstance(m, ToolMessage)}
    assert etats == {"bon-1": "success", "casse-1": "error"}
    assert sortie["messages"][-1].content == "Fini."
    assert sans_reponse(modele.recus[1]) == []


def test_au_dela_des_reprises_le_tour_s_arrete_avec_une_erreur(faux_modele, projet):
    # Bug attrapé : un modèle qui se trompe toujours est rappelé jusqu'au plafond du tour.
    modele = faux_modele(*(illisible(id_=f"casse-{n}") for n in range(6)))
    agent = build_agent(modele, InMemorySaver(), racine=projet.racine)
    sortie = agent.invoke(question("Un support ?", projet), FIL)

    assert modele.appels == 3
    assert sortie["erreur"]["reessayable"] is True
    assert "illisible" in sortie["erreur"]["message"]

    # Le compte repart à zéro au message suivant.
    agent.invoke(question("Encore ?", projet), FIL)
    assert modele.appels == 6


def test_une_sortie_coupee_n_est_pas_retentee(faux_modele, projet):
    # Bug attrapé : la même sortie trop longue est payée trois fois, ou son erreur est remplacée.
    modele = faux_modele(illisible(fin="length"), "Jamais demandé.")
    agent = build_agent(modele, InMemorySaver(), racine=projet.racine)
    sortie = agent.invoke(question("Un support ?", projet), FIL)

    assert modele.appels == 1
    assert sortie["erreur"]["classe"] == "sortie_coupee"


def test_un_enregistrement_illisible_ne_demande_pas_de_validation(faux_modele, projet):
    # Bug attrapé : une carte vide s'affiche pour un appel que personne n'a pu lire.
    modele = faux_modele(illisible(nom="enregistrer"), "Peux-tu préciser ?")
    agent = build_agent(modele, InMemorySaver(), racine=projet.racine)
    sortie = agent.invoke(question("Retiens cette métrique", projet), FIL)

    assert "__interrupt__" not in sortie
    assert sortie["messages"][-1].content == "Peux-tu préciser ?"
