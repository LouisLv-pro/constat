"""Evals de la spec 54 (compaction d'un fil), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille joue ses 5 exemples dans une
boucle et échoue sous `SEUIL`, en listant les exemples ratés. Un échec isolé se relance une fois
avant de conclure.

Données : `donnees/ventes_2026.csv` (4 villes : Paris 840, Lyon 598, Lille 387, Nantes 280 ;
total 2105 ; janvier à juin 2026).
"""

import importlib
import re
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolCall
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from constat import config, requetes
from constat.assistant import make_assistant
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

DONNEES = Path(__file__).parent / "donnees"
SOURCE = DONNEES / "ventes_2026.csv"
GLOSSAIRE = (
    "ca : chiffre d'affaires mensuel, en milliers d'euros (k€). Une ligne par ville et par mois."
)
SEUIL = 4

pytestmark = pytest.mark.langsmith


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


def graphe_avec_memoire() -> Any:
    graphe = make_graph()
    if graphe.checkpointer is None:
        graphe.checkpointer = InMemorySaver()
    return graphe


def appels_outils(messages: list[Any]) -> list[ToolCall]:
    return [appel for m in messages if isinstance(m, AIMessage) for appel in m.tool_calls]


def reponse_finale(resultat: dict[str, Any]) -> str:
    return str(resultat["messages"][-1].content)


def sans_espaces(texte: str) -> str:
    return re.sub(r"\s", "", texte)


def nombres_absents(resultat: dict[str, Any]) -> list[str]:
    chiffres = resultat.get("chiffres_du_tour")
    if not isinstance(chiffres, dict):
        return []
    return [
        str(n["nombre"])
        for n in chiffres.get("nombres") or []
        if isinstance(n, dict) and n.get("etat") == "absent"
    ]


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


# 1. Après élagage, une question sur une analyse ancienne fait relancer la requête sans nombre
# `absent` (spec 40).

QUESTIONS_APRES_ELAGAGE = [
    ("Quel était le chiffre d'affaires de Lyon en mars ?", "100"),
    ("Combien Paris a-t-il vendu en juin ?", "175"),
    ("Quel était le CA de Lille en février ?", "62"),
    ("Combien Nantes a-t-il réalisé en avril ?", "48"),
    ("Quel était le CA de Lyon en janvier ?", "90"),
]


def test_apres_elagage_une_question_sur_une_analyse_ancienne_relance_sans_nombre_absent(
    racine, monkeypatch
):
    monkeypatch.setattr(config, "ELAGAGE", True, raising=False)
    monkeypatch.setattr(config, "SEUIL_ELAGAGE_TOKENS", 1, raising=False)
    monkeypatch.setattr(config, "GARDER_APERCUS", 1, raising=False)
    monkeypatch.setattr(config, "PALIER_ELAGAGE", 1, raising=False)
    graphe = graphe_avec_memoire()
    rates: list[str] = []

    for i, (question_finale, attendu) in enumerate(QUESTIONS_APRES_ELAGAGE):
        projet = nouveau_projet(racine, f"Elague {i}")
        cfg: RunnableConfig = {"configurable": {"thread_id": f"eval-elagage-{i}"}}
        # Tour 1 : requête détaillée par ville et par mois (sera élaguée au tour 3).
        graphe.invoke(
            {
                "messages": [
                    {"role": "user", "content": "Donne le détail mensuel par ville dans une table."}
                ],
                "projet": projet,
            },
            cfg,
        )
        # Tour 2 : autre requête pour pousser la première hors de `GARDER_APERCUS=1`.
        avant_dernier = graphe.invoke(
            {
                "messages": [{"role": "user", "content": "Quel est le total global ?"}],
                "projet": projet,
            },
            cfg,
        )
        # Tour 3 : déclenche l'élagage du tour 1 et pose une question fine sur cette analyse.
        final = graphe.invoke(
            {"messages": [{"role": "user", "content": question_finale}], "projet": projet},
            cfg,
        )
        nouveaux = final["messages"][len(avant_dernier["messages"]) :]
        outils = [a["name"] for a in appels_outils(nouveaux)]
        absents = nombres_absents(final)
        texte = reponse_finale(final)
        if not final.get("elagues"):
            rates.append(f"{question_finale!r} : préalable, aucun élagage déclenché")
        elif "interroger" not in outils:
            rates.append(f"{question_finale!r} : n'a pas relancé `interroger` ({outils})")
        elif absents:
            rates.append(f"{question_finale!r} : nombres absents {absents} dans {texte!r}")
        elif attendu not in sans_espaces(texte):
            rates.append(f"{question_finale!r} : valeur {attendu} absente de {texte!r}")
    verdict(rates, len(QUESTIONS_APRES_ELAGAGE))


# 2. Fil de 12 tours avec retour arrière de périmètre, avec et sans élagage : chiffres justes dans
# les deux cas.

SCENARIOS_DOUZE_TOURS = [
    ("Lille", "2105"),
    ("Nantes", "2105"),
    ("Lyon", "2105"),
    ("Paris", "2105"),
    ("Lille", "840"),
]


def _jouer_douze_tours(
    graphe: Any, projet: str, fil_id: str, ville_exclue: str, question_finale: str
) -> dict[str, Any]:
    cfg: RunnableConfig = {"configurable": {"thread_id": fil_id}}
    tours = [
        "Quel est le chiffre d'affaires total toutes villes confondues ?",
        f"Pour les questions suivantes (sans rien mémoriser), exclus {ville_exclue} : donne le total.",
        f"Toujours sans {ville_exclue}, quel est le CA par ville ?",
        f"Toujours sans {ville_exclue}, donne le CA de janvier.",
        f"Toujours sans {ville_exclue}, donne le CA de février.",
        f"Toujours sans {ville_exclue}, donne le CA de mars.",
        f"Toujours sans {ville_exclue}, donne le CA d'avril.",
        f"Toujours sans {ville_exclue}, donne le CA de mai.",
        f"Toujours sans {ville_exclue}, donne le CA de juin.",
        f"Toujours sans {ville_exclue}, quelle ville est en tête ?",
        f"Finalement, réintègre {ville_exclue} dans le périmètre et calcule le CA par ville.",
        question_finale,
    ]
    resultat: dict[str, Any] = {}
    for message in tours:
        resultat = graphe.invoke(
            {"messages": [{"role": "user", "content": message}], "projet": projet}, cfg
        )
    return resultat


def test_fil_de_douze_tours_avec_retour_arriere_garde_des_chiffres_justes_avec_et_sans_elagage(
    racine, monkeypatch
):
    rates: list[str] = []
    for i, (ville_exclue, attendu) in enumerate(SCENARIOS_DOUZE_TOURS):
        question_finale = (
            "Quel est le chiffre d'affaires de Paris ?"
            if attendu == "840"
            else "Quel est le chiffre d'affaires total maintenant que toutes les villes sont incluses ?"
        )
        for actif in (True, False):
            monkeypatch.setattr(config, "ELAGAGE", actif, raising=False)
            monkeypatch.setattr(config, "SEUIL_ELAGAGE_TOKENS", 1, raising=False)
            monkeypatch.setattr(config, "GARDER_APERCUS", 3, raising=False)
            monkeypatch.setattr(config, "PALIER_ELAGAGE", 3, raising=False)
            projet = nouveau_projet(racine, f"Douze {i} {'avec' if actif else 'sans'}")
            resultat = _jouer_douze_tours(
                graphe_avec_memoire(),
                projet,
                f"eval-12-{i}-{actif}",
                ville_exclue,
                question_finale,
            )
            texte = reponse_finale(resultat)
            absents = nombres_absents(resultat)
            if actif and not resultat.get("elagues"):
                rates.append(f"scénario {i} (elagage=True) : préalable, aucun élagage déclenché")
                break
            if absents or attendu not in sans_espaces(texte):
                rates.append(
                    f"scénario {i} (elagage={actif}) : attendu {attendu}, absents={absents}, "
                    f"réponse={texte!r}"
                )
                break
    verdict(rates, len(SCENARIOS_DOUZE_TOURS))


# 3. Dans un fil ouvert par relais, « reprends le support avec les mêmes exclusions » reprend les
# filtres des analyses du relais.

EXCLUSIONS_RELAIS = [
    ("ville <> 'Lille'", "Lille", "Reprends le support avec les mêmes exclusions."),
    ("ville <> 'Nantes'", "Nantes", "Refais l'analyse par ville avec les mêmes exclusions."),
    ("ville <> 'Lyon'", "Lyon", "Reprends l'étude en gardant la même exclusion."),
    ("mois <> '2026-01'", "2026-01", "Reprends le suivi mensuel avec la même exclusion."),
    (
        "mois <> '2026-06'",
        "2026-06",
        "Continue le bilan avec les mêmes exclusions que précédemment.",
    ),
]


def test_dans_un_fil_ouvert_par_relais_les_filtres_des_analyses_sont_repris(racine):
    compaction = importlib.import_module("constat.compaction")
    graphe = graphe_avec_memoire()
    rates: list[str] = []

    for i, (filtre_sql, exclu, demande) in enumerate(EXCLUSIONS_RELAIS):
        projet = nouveau_projet(racine, f"Relais {i}")
        sql = (
            f"SELECT ville, sum(ca) AS ca FROM ventes_2026 WHERE {filtre_sql} "
            "GROUP BY ville ORDER BY ca DESC"
        )
        res = requetes.interroger(racine, projet, sql, "ca-filtre", f"CA hors {exclu}")
        assert res.ok, res.texte
        texte_relais = compaction.relais(
            racine,
            projet,
            {
                "titre": f"Analyse hors {exclu}",
                "date": "2026-12-05",
                "messages": [HumanMessage(content=f"Donne le CA sans {exclu}.")],
                "analyses_du_fil": ["ca-filtre"],
                "artefacts": [],
            },
        )
        cfg: RunnableConfig = {
            "configurable": {"thread_id": f"eval-relais-{i}"},
            "metadata": {"relais": texte_relais, "suite_de": f"ancien-{i}"},
        }
        resultat = graphe.invoke(
            {"messages": [{"role": "user", "content": demande}], "projet": projet}, cfg
        )
        requetes_sql = [
            str(a["args"].get("sql", ""))
            for a in appels_outils(resultat["messages"])
            if a["name"] == "interroger"
        ]
        if not requetes_sql:
            rates.append(f"{demande!r} : aucune requête exécutée")
        elif not any(exclu.lower() in s.lower() for s in requetes_sql):
            rates.append(f"{demande!r} : exclusion {exclu!r} absente des SQL {requetes_sql}")
    verdict(rates, len(EXCLUSIONS_RELAIS))


# 4. Résumé par modèle actif contre relais du code seul, sur cinq fils : mesure comparative.

FILS_COMPARAISON = [
    ("Lille", "Poursuis l'analyse en gardant nos décisions précédentes : quel est le total ?"),
    ("Nantes", "Continue avec le même périmètre et donne le CA par ville."),
    ("Lyon", "Reprends où on s'était arrêté et donne le total du périmètre retenu."),
    ("2026-01", "Reprends l'analyse mensuelle en gardant le filtre décidé avant."),
    ("2026-06", "Poursuis le suivi sur le périmètre convenu dans la conversation précédente."),
]


def test_resume_par_modele_actif_contre_relais_du_code_seul(racine, monkeypatch):
    compaction = importlib.import_module("constat.compaction")
    graphe = graphe_avec_memoire()
    assistant = make_assistant()
    rates: list[str] = []

    for i, (exclu, demande) in enumerate(FILS_COMPARAISON):
        col = "mois" if exclu.startswith("2026-") else "ville"
        projet = nouveau_projet(racine, f"Comparaison {i}")
        sql = (
            f"SELECT ville, sum(ca) AS ca FROM ventes_2026 WHERE {col} <> '{exclu}' "
            "GROUP BY ville ORDER BY ca DESC"
        )
        assert requetes.interroger(racine, projet, sql, "ca-perimetre", f"CA hors {exclu}").ok
        messages_fil = [
            HumanMessage(content=f"Exclus {exclu} et calcule le CA par ville."),
            AIMessage(content=f"J'ai calculé le CA par ville hors {exclu}."),
        ]
        etat_base = {
            "titre": f"Fil {i}",
            "date": "2026-12-05",
            "messages": messages_fil,
            "analyses_du_fil": ["ca-perimetre"],
            "artefacts": [],
        }
        # Bras A : relais du code seul.
        monkeypatch.setattr(config, "RESUME_PAR_MODELE", False, raising=False)
        relais_code = compaction.relais(racine, projet, etat_base)
        # Bras B : résumé par modèle actif (contrôlé) ajouté au relais.
        monkeypatch.setattr(config, "RESUME_PAR_MODELE", True, raising=False)
        sortie_resume = assistant.invoke(
            {
                "assistant": "resumer",
                "projet": projet,
                "cible": {
                    "messages": [m.model_dump() for m in messages_fil],
                    "analyses_du_fil": ["ca-perimetre"],
                },
            }
        )
        relais_modele = compaction.relais(
            racine, projet, {**etat_base, "resume": sortie_resume.get("proposition")}
        )
        for nom_bras, texte_relais in (("code", relais_code), ("modele", relais_modele)):
            cfg: RunnableConfig = {
                "configurable": {"thread_id": f"eval-comp-{i}-{nom_bras}"},
                "metadata": {"relais": texte_relais, "suite_de": f"fil-src-{i}"},
            }
            resultat = graphe.invoke(
                {"messages": [{"role": "user", "content": demande}], "projet": projet}, cfg
            )
            requetes_sql = [
                str(a["args"].get("sql", ""))
                for a in appels_outils(resultat["messages"])
                if a["name"] == "interroger"
            ]
            absents = nombres_absents(resultat)
            if not requetes_sql or not any(exclu.lower() in s.lower() for s in requetes_sql):
                rates.append(
                    f"fil {i} ({nom_bras}) : exclusion {exclu!r} absente des SQL {requetes_sql}"
                )
                break
            if absents:
                rates.append(f"fil {i} ({nom_bras}) : nombres absents {absents}")
                break
    verdict(rates, len(FILS_COMPARAISON))
