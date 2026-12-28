"""Outils du modèle (`constat.tools`) : cinq outils (spec 92, puis 109), contexte fixe sous son plafond (lot 3), et
réserve des ids `pourquoi-` aux décompositions du code (specs 37 et 32).

Le contexte fixe est le prompt système plus les schémas d'outils (format OpenAI). Chaque spec du
lot 3 garde ce plafond et ces outils : un seul test les tient pour toutes.
"""

import json
import re

from langchain_core.messages import ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver

from constat.graph import build_agent
from constat.prompts import SYSTEM_PROMPT
from constat.tools import creer_outils

# Mesure du 2026-11-13, à 85 % (`test_durcissement.py`), plafond commun du lot 3 ; relevé de
# 5700 à 7000 par la décision 0023 (spec 76), 8000 par la 0036 (spec 109), puis 10 400 par la 0037 (spec 112).
PLAFOND_CONTEXTE_FIXE = 10_800  # décision 0041 (spec 115)
PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"


def test_les_cinq_outils_du_modele_restent_les_memes(tmp_path):
    # Garde, verte avant la spec : lire_preuves et lire_analyse sont des actions du graphe `projet`,
    # pas des outils : le modèle ne voit toujours que l'aperçu.
    noms = sorted(outil.name for outil in creer_outils(tmp_path))

    # Spec 92 : `enregistrer` est le quatrième outil. Spec 109 : `afficher`, le cinquième.
    # Spec 112 : `composer_tableau_de_bord`, le sixième.
    # Spec 115 : `relire`, le septième.
    assert noms == [
        "afficher",
        "composer_support",
        "composer_tableau_de_bord",
        "enregistrer",
        "interroger",
        "memoriser",
        "relire",
    ]


def test_le_contexte_fixe_reste_sous_son_plafond_avec_les_cinq_memes_outils(tmp_path):
    # Bug attrapé : une spec ajoute un outil au modèle (écrire un skill, décomposer, certifier,
    # relire, lire le relevé...), un argument d'outil, ou une phrase au prompt système.
    outils = creer_outils(tmp_path)
    schemas = [convert_to_openai_tool(o) for o in outils]

    assert [o.name for o in outils] == [
        "interroger",
        "relire",
        "afficher",
        "composer_support",
        "composer_tableau_de_bord",
        "memoriser",
        "enregistrer",
    ]
    # Les mesures des anciens tests : somme des schémas, liste entière, ou `str` des schémas.
    assert len(SYSTEM_PROMPT) + len(json.dumps(schemas, ensure_ascii=False)) <= (
        PLAFOND_CONTEXTE_FIXE
    )
    assert len(SYSTEM_PROMPT) + len("".join(str(s) for s in schemas)) <= PLAFOND_CONTEXTE_FIXE
    # Spec 51 : la règle des citations n'ajoute aucun argument à `composer_support`.
    # Spec 85 : seule `synthese` (facultative) s'ajoute, au niveau du support.
    composer = next(s for s in schemas if s["function"]["name"] == "composer_support")
    assert set(composer["function"]["parameters"]["properties"]) == {
        "titre",
        "sous_titre",
        "sections",
        "synthese",
        "conclusion",
    }
    # Spec 38 : les statistiques ne s'expliquent pas dans le prompt système.
    assert not re.search(r"statistiques|simpson", SYSTEM_PROMPT, re.IGNORECASE)


def test_un_id_pourquoi_est_refuse_par_l_outil_sans_rien_ecrire_et_le_refus_est_note(
    projet, faux_modele, appel_outil, reponse
):
    # Bug attrapé : le modèle écrit `pourquoi-ca-ville` et se fait passer pour une décomposition
    # du code (un faux « calculé par le code »), ou le refus n'est pas journalisé avec son fil.
    modele = faux_modele(
        appel_outil("interroger", {"sql": PAR_VILLE, "id": "pourquoi-nouveau", "description": "x"}),
        reponse("Fait."),
    )
    agent = build_agent(modele, InMemorySaver(), racine=projet.racine)

    resultat = agent.invoke(
        {"messages": [{"role": "user", "content": "CA par ville ?"}], "projet": projet.id},
        {"configurable": {"thread_id": "fil-32"}},
    )

    (refus,) = [m for m in resultat["messages"] if isinstance(m, ToolMessage)]
    assert "Refusé" in str(refus.content) and "pourquoi-" in str(refus.content)
    assert refus.status == "error"
    assert not (projet.analyses / "pourquoi-nouveau.csv").exists()
    assert not (projet.analyses / "pourquoi-nouveau.json").exists()
    journal = projet.dossier / "journal.jsonl"
    evenements = [json.loads(ligne) for ligne in journal.read_text(encoding="utf-8").splitlines()]
    assert [(e["details"], e["fil"]) for e in evenements if e["type"] == "refus_requete"] == [
        ({"motif": "reserve"}, "fil-32")
    ]
    assert [e for e in evenements if e["type"] == "requete"] == []
