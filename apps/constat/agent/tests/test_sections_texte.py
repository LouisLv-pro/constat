"""Spec 80 (constat de l'eval du 2026-12-16) : `composer_support` lit `sections` et `conclusion`
rendus en chaîne JSON par le modèle (Claude Haiku 5.5) au lieu d'une liste.

Par l'agent de `build_agent` (faux modèle) : la chaîne qui décode en liste publie le support ; une
chaîne illisible reste refusée par la validation de l'outil ; le schéma montré au modèle ne change pas.
"""

import json
from typing import Any

import pytest
from langchain_core.messages import ToolMessage
from langchain_core.tools import tool
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver

from constat import config
from constat.graph import build_agent
from constat.supports import DemandeSupport, Section
from constat.tools import creer_outils

DIAPOSITIVE = {
    "analyse": "ventes-par-ville",
    "titre": "Paris mène les ventes",
    "sous_titre": "CA en k€",
    "polarite": "HIGHER_IS_BETTER",
}
SECTION = {"titre": "Ventes", "diapositives": [DIAPOSITIVE]}
CONCLUSION = ["Renforcer Lille"]
SUPPORT: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sections": [SECTION],
    "conclusion": CONCLUSION,
}


def _composer(
    projet: Any, faux_modele: Any, appel_outil: Any, reponse: Any, args: dict[str, Any]
) -> tuple[dict[str, Any], ToolMessage]:
    modele = faux_modele(appel_outil("composer_support", args), reponse("Voilà."))
    agent = build_agent(modele, InMemorySaver(), racine=projet.racine)
    resultat = agent.invoke(
        {"messages": [{"role": "user", "content": "Fais un support."}], "projet": projet.id},
        {"configurable": {"thread_id": "fil-sections-texte"}},
    )
    (message,) = [m for m in resultat["messages"] if isinstance(m, ToolMessage)]
    return resultat, message


@pytest.mark.parametrize(
    "args",
    [
        {**SUPPORT, "sections": json.dumps([SECTION], ensure_ascii=False)},
        {**SUPPORT, "sections": [json.dumps(SECTION, ensure_ascii=False)]},
        {**SUPPORT, "conclusion": json.dumps(CONCLUSION, ensure_ascii=False)},
    ],
    ids=["sections-en-chaine", "section-en-chaine", "conclusion-en-chaine"],
)
def test_une_liste_rendue_en_chaine_json_publie_le_support_comme_la_liste(
    projet_avec_analyses: Any,
    faux_modele: Any,
    appel_outil: Any,
    reponse: Any,
    args: dict[str, Any],
) -> None:
    # Bug attrapé (eval du 2026-12-16) : la validation de l'outil refuse la chaîne (« Error invoking
    # tool 'composer_support' ») et le modèle doit recommencer l'appel entier.
    resultat, message = _composer(projet_avec_analyses, faux_modele, appel_outil, reponse, args)

    assert message.status != "error", message.content
    (fiche,) = resultat["artefacts"]
    assert fiche["titre"] == SUPPORT["titre"]


@pytest.mark.parametrize(
    "sections",
    [
        '[{"titre": "Ventes", "diapositives": [',  # JSON coupé
        "Ventes : Paris mène les ventes",  # texte libre
        json.dumps(SECTION, ensure_ascii=False),  # un objet, pas une liste
    ],
    ids=["json-coupe", "texte-libre", "objet-seul"],
)
def test_une_chaine_qui_ne_decode_pas_en_liste_reste_refusee_sans_rien_publier(
    projet_avec_analyses: Any, faux_modele: Any, appel_outil: Any, reponse: Any, sections: str
) -> None:
    # Bug attrapé : le décodage tolérant accepte n'importe quelle chaîne (objet seul emballé dans une
    # liste, texte libre lu comme une section), ou lève une autre erreur que celle de la validation.
    resultat, message = _composer(
        projet_avec_analyses, faux_modele, appel_outil, reponse, {**SUPPORT, "sections": sections}
    )

    assert message.status == "error"
    assert "sections" in str(message.content)
    assert not resultat.get("artefacts")
    assert not (projet_avec_analyses.dossier / "supports").exists() or not any(
        (projet_avec_analyses.dossier / "supports").iterdir()
    )


def test_une_phrase_de_conclusion_qui_ressemble_a_du_json_reste_une_phrase(
    projet_avec_analyses: Any, faux_modele: Any, appel_outil: Any, reponse: Any
) -> None:
    # Bug attrapé : les éléments de `conclusion` décodés comme ceux de `sections` : la phrase
    # devient un objet et la validation de l'outil la refuse.
    conclusion = json.dumps(['{"action": "Renforcer Lille"}'])

    _, message = _composer(
        projet_avec_analyses,
        faux_modele,
        appel_outil,
        reponse,
        {**SUPPORT, "conclusion": conclusion},
    )

    assert "Error invoking tool" not in str(message.content)


def test_demande_support_lit_aussi_des_sections_en_chaine_json() -> None:
    # Bug attrapé : seul l'outil tolère la chaîne ; `supports.composer` (rejeu, compositeur) la refuse.
    lue = DemandeSupport.model_validate({**SUPPORT, "sections": json.dumps([SECTION])})

    assert lue.sections == [Section.model_validate(SECTION)]


@tool
def _jumeau(titre: str, sections: list[Section], conclusion: list[str]) -> str:
    """Les annotations d'avant la spec, sans décodage."""
    return titre


@pytest.mark.parametrize("mesure_compilee", [False, True], ids=["mesure-coupee", "mesure-active"])
def test_le_schema_de_sections_et_conclusion_montre_au_modele_ne_change_pas(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch, mesure_compilee: bool
) -> None:
    # Bug attrapé : le décodeur élargit le schéma (`anyOf` avec `string`) : le contexte fixe grossit
    # et le modèle se voit inviter à envoyer du texte.
    monkeypatch.setattr(config, "MESURE_COMPILEE", mesure_compilee, raising=False)
    composer = next(o for o in creer_outils(tmp_path) if o.name == "composer_support")
    proprietes = convert_to_openai_tool(composer)["function"]["parameters"]["properties"]
    attendues = convert_to_openai_tool(_jumeau)["function"]["parameters"]["properties"]

    for champ in ("sections", "conclusion"):
        assert proprietes[champ] == attendues[champ], champ
        assert proprietes[champ]["type"] == "array"
