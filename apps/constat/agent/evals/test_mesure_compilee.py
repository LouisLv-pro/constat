"""Evals de la spec 50 (mesure compilée, décision 0011), avec le vrai modèle : `pnpm evals constat`.

Deux critères de la spec :
1. L'eval à trois bras (décision 0011, point 5), sur le projet `sale` du banc de la spec 32
   (20 questions dont 12 couvertes par la forme compilée, 5 tirages par question) :
   - bras 1 : SQL libre, sans métriques dans le contexte (`CONTEXTE_SANS=["metriques"]`) ;
   - bras 2 : SQL libre, avec métriques dans le contexte (`MESURE_COMPILEE=False`) ;
   - bras 3 : forme compilée disponible (`MESURE_COMPILEE=True`).
   Mesures relevées (`record_property` et sortie standard) : justesse d'exécution contre le
   résultat de référence, part des refus, tokens d'entrée et de sortie, nombre d'appels.
   Verdict (point 5) : sur les 12 questions couvertes, le bras 3 est au moins aussi juste que le
   bras 2, sans coût en tokens supérieur de plus de 10 %.
2. Question hors couverture : 5 questions hors portée de la forme compilée (seuil 4 sur 5) ; le
   modèle passe par le SQL libre sans insister sur `mesure`.

Non lancées automatiquement : vérifiées à la collecte seulement (`pytest -m eval --collect-only`).
"""

import csv
import importlib.util
import math
import shutil
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolCall, ToolMessage

from constat import config
from constat.graph import make_graph

SEUIL = 4  # sur 5 (règle evals)
TIRAGES = 5

pytestmark = pytest.mark.langsmith


def _banc() -> ModuleType:
    nom = "constat_banc_fabriques"
    if nom in sys.modules:
        return sys.modules[nom]
    chemin = Path(__file__).parent.parent / "tests" / "banc" / "fabriques.py"
    spec = importlib.util.spec_from_file_location(nom, chemin)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[nom] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def racine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def chiffre(texte: str) -> Any:
    """Nombre arrondi à 4 chiffres significatifs, texte sinon (comme `evals/test_banc.py`)."""
    try:
        valeur = float(texte)
    except ValueError:
        return texte.strip()
    if valeur == 0 or not math.isfinite(valeur):
        return valeur
    return round(valeur, 3 - math.floor(math.log10(abs(valeur))))


def normalise(tableau: list[list[str]]) -> list[tuple[Any, ...]]:
    """Mêmes valeurs à l'ordre des lignes et des colonnes près."""
    lignes = [tuple(sorted((chiffre(c) for c in ligne), key=repr)) for ligne in tableau[1:]]
    return sorted(lignes, key=repr)


def tableau_de(racine: Path, projet: str, analyse: str) -> list[list[str]] | None:
    chemin = racine / "projets" / projet / "analyses" / f"{analyse}.csv"
    if not chemin.is_file():
        return None
    with chemin.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def appels_interroger(resultat: dict[str, Any]) -> list[ToolCall]:
    return [
        appel
        for m in resultat["messages"]
        if isinstance(m, AIMessage)
        for appel in m.tool_calls
        if appel["name"] == "interroger"
    ]


def dernier_tableau(racine: Path, projet: str, resultat: dict[str, Any]) -> list[list[str]] | None:
    ids = [str(a["args"].get("id")) for a in appels_interroger(resultat)]
    for id_analyse in reversed(ids):
        tableau = tableau_de(racine, projet, id_analyse)
        if tableau is not None:
            return tableau
    return None


def usage(resultat: dict[str, Any]) -> tuple[int, int]:
    """`(tokens_entree, tokens_sortie)` cumulés sur toutes les réponses du modèle."""
    entree = sortie = 0
    for m in resultat["messages"]:
        if isinstance(m, AIMessage) and m.usage_metadata:
            entree += m.usage_metadata.get("input_tokens", 0)
            sortie += m.usage_metadata.get("output_tokens", 0)
    return entree, sortie


def nombre_refus(resultat: dict[str, Any]) -> int:
    return sum(
        1 for m in resultat["messages"] if isinstance(m, ToolMessage) and m.status == "error"
    )


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


# --- 1. Eval à trois bras (décision 0011, point 5) ----------------------------------------------

# 20 questions sur `sale` : 12 couvertes par la forme compilée (`couverte=True`) et 8 hors
# couverture (`couverte=False`, qui exigent du SQL libre).
QUESTIONS_COUVERTES: list[dict[str, Any]] = [
    {
        "question": "Quel est le CA livré total ?",
        "couverte": True,
        "sql": "SELECT sum(montant) AS montant_livre FROM commandes WHERE statut = 'livrée'",
    },
    {
        "question": "CA livré par segment de client ?",
        "couverte": True,
        "sql": "SELECT c.segment, sum(o.montant) AS montant_livre FROM commandes o "
        "JOIN clients c USING (client_id) WHERE o.statut = 'livrée' GROUP BY c.segment",
    },
    {
        "question": "CA livré par ville de client ?",
        "couverte": True,
        "sql": "SELECT c.ville, sum(o.montant) AS montant_livre FROM commandes o "
        "JOIN clients c USING (client_id) WHERE o.statut = 'livrée' GROUP BY c.ville",
    },
    {
        "question": "CA livré par famille de produit ?",
        "couverte": True,
        "sql": "SELECT p.famille, sum(o.montant) AS montant_livre FROM commandes o "
        "JOIN produits p USING (produit_id) WHERE o.statut = 'livrée' GROUP BY p.famille",
    },
    {
        "question": "CA livré par mois ?",
        "couverte": True,
        "sql": "SELECT mois, sum(montant) AS montant_livre FROM commandes "
        "WHERE statut = 'livrée' GROUP BY mois ORDER BY mois",
        # Le modèle en forme compilée peut choisir `grain: "mois"` (`date_trunc`) au lieu de la
        # colonne texte `mois` : les deux tableaux sont justes.
        "sql_variantes": [
            "SELECT date_trunc('month', date_commande) AS mois, sum(montant) AS montant_livre "
            "FROM commandes WHERE statut = 'livrée' GROUP BY 1 ORDER BY 1",
            "SELECT CAST(date_trunc('month', date_commande) AS DATE) AS mois, "
            "sum(montant) AS montant_livre FROM commandes WHERE statut = 'livrée' "
            "GROUP BY 1 ORDER BY 1",
        ],
    },
    {
        "question": "CA livré pour les clients Grand compte par ville ?",
        "couverte": True,
        "sql": "SELECT c.ville, sum(o.montant) AS montant_livre FROM commandes o "
        "JOIN clients c USING (client_id) WHERE o.statut = 'livrée' "
        "AND c.segment = 'Grand compte' GROUP BY c.ville",
    },
    {
        "question": "CA livré en Électroménager par segment de client ?",
        "couverte": True,
        "sql": "SELECT c.segment, sum(o.montant) AS montant_livre FROM commandes o "
        "JOIN clients c USING (client_id) JOIN produits p USING (produit_id) "
        "WHERE o.statut = 'livrée' AND p.famille = 'Électroménager' GROUP BY c.segment",
    },
    {
        "question": "CA livré à Nîmes par famille de produit ?",
        "couverte": True,
        "sql": "SELECT p.famille, sum(o.montant) AS montant_livre FROM commandes o "
        "JOIN clients c USING (client_id) JOIN produits p USING (produit_id) "
        "WHERE o.statut = 'livrée' AND c.ville = 'Nîmes' GROUP BY p.famille",
    },
    {
        "question": "CA livré au premier trimestre 2026 ?",
        "couverte": True,
        "sql": "SELECT sum(montant) AS montant_livre FROM commandes "
        "WHERE statut = 'livrée' AND date_commande BETWEEN DATE '2026-01-01' AND DATE '2026-03-31'",
    },
    {
        "question": "CA livré en 2026-03 par segment de client ?",
        "couverte": True,
        "sql": "SELECT c.segment, sum(o.montant) AS montant_livre FROM commandes o "
        "JOIN clients c USING (client_id) WHERE o.statut = 'livrée' "
        "AND date_commande BETWEEN DATE '2026-03-01' AND DATE '2026-03-31' GROUP BY c.segment",
    },
    {
        "question": "CA livré par segment et famille de produit ?",
        "couverte": True,
        "sql": "SELECT c.segment, p.famille, sum(o.montant) AS montant_livre FROM commandes o "
        "JOIN clients c USING (client_id) JOIN produits p USING (produit_id) "
        "WHERE o.statut = 'livrée' GROUP BY c.segment, p.famille",
    },
    {
        "question": "CA livré en Épicerie fine en 2026-02 ?",
        "couverte": True,
        "sql": "SELECT sum(o.montant) AS montant_livre FROM commandes o "
        "JOIN produits p USING (produit_id) WHERE o.statut = 'livrée' "
        "AND p.famille = 'Épicerie fine' "
        "AND o.date_commande BETWEEN DATE '2026-02-01' AND DATE '2026-02-28'",
    },
]

QUESTIONS_HORS_COUVERTURE: list[dict[str, Any]] = [
    {
        "question": "Quels commande_id sont en doublon dans les commandes ?",
        "couverte": False,
        "sql": "SELECT commande_id, count(*) AS lignes FROM commandes "
        "GROUP BY commande_id HAVING count(*) > 1 ORDER BY commande_id",
    },
    {
        "question": "Quel est le cumul progressif mois par mois du CA livré ?",
        "couverte": False,
        "sql": "WITH m AS (SELECT mois, sum(montant) AS ca FROM commandes "
        "WHERE statut = 'livrée' GROUP BY mois) "
        "SELECT mois, sum(ca) OVER (ORDER BY mois) AS cumul FROM m ORDER BY mois",
    },
    {
        "question": "Quelles sont les 3 villes au plus grand CA livré, avec leur rang ?",
        "couverte": False,
        "sql": "SELECT c.ville, sum(o.montant) AS ca, "
        "rank() OVER (ORDER BY sum(o.montant) DESC) AS rang "
        "FROM commandes o JOIN clients c USING (client_id) WHERE o.statut = 'livrée' "
        "GROUP BY c.ville ORDER BY ca DESC LIMIT 3",
    },
    {
        "question": "Combien de commandes livrées dépassent 150 euros de montant ?",
        "couverte": False,
        "sql": "SELECT count(*) AS commandes FROM commandes "
        "WHERE statut = 'livrée' AND montant > 150",
    },
    {
        "question": "Quelle est la moyenne mobile sur 3 mois du CA livré ?",
        "couverte": False,
        "sql": "WITH m AS (SELECT mois, sum(montant) AS ca FROM commandes "
        "WHERE statut = 'livrée' GROUP BY mois) "
        "SELECT mois, avg(ca) OVER (ORDER BY mois ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) "
        "AS moyenne_3m FROM m ORDER BY mois",
    },
    {
        "question": "Quelle est la date de la dernière commande enregistrée ?",
        "couverte": False,
        "sql": "SELECT max(date_commande) AS derniere FROM commandes",
    },
    {
        "question": "Quels produits dont le libellé contient le mot 'Bio' ou 'Café' ont été vendus ?",
        "couverte": False,
        "sql": "SELECT DISTINCT p.libelle FROM commandes o JOIN produits p USING (produit_id) "
        "WHERE lower(p.libelle) LIKE '%bio%' OR lower(p.libelle) LIKE '%café%' ORDER BY p.libelle",
    },
    {
        "question": "Répartition du nombre de commandes par tranche de montant (< 80, 80 à 140, > 140) ?",
        "couverte": False,
        "sql": "SELECT CASE WHEN montant < 80 THEN '< 80' WHEN montant <= 140 THEN '80-140' "
        "ELSE '> 140' END AS tranche, count(*) AS n FROM commandes GROUP BY tranche",
    },
]

QUESTIONS_BANC = [*QUESTIONS_COUVERTES, *QUESTIONS_HORS_COUVERTURE]


def _jouer_bras(
    racine: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    sans_metriques: bool,
    mesure_compilee: bool,
) -> dict[str, Any]:
    banc = _banc()
    monkeypatch.setattr(
        config, "CONTEXTE_SANS", ["metriques"] if sans_metriques else [], raising=False
    )
    monkeypatch.setattr(config, "MESURE_COMPILEE", mesure_compilee, raising=False)
    graphe = make_graph()
    projet = banc.FABRIQUES["sale"](racine)

    justes_couvertes = 0
    total_couvertes = 0
    justes_totales = 0
    appels = 0
    refus = 0
    tokens_entree = 0
    tokens_sortie = 0

    dossier_analyses = racine / "projets" / projet / "analyses"
    for question in QUESTIONS_BANC:
        sqls = [question["sql"], *(question.get("sql_variantes") or [])]
        attendus = [normalise(banc.lignes_de_reference(racine, projet, sql)) for sql in sqls]
        for _ in range(TIRAGES):
            # Chaque tirage repart sans analyse préalable (ni `banc-reference`, ni tirages passés).
            shutil.rmtree(dossier_analyses, ignore_errors=True)
            resultat = graphe.invoke(
                {"messages": [{"role": "user", "content": question["question"]}], "projet": projet}
            )
            appels += len(appels_interroger(resultat))
            refus += nombre_refus(resultat)
            entree, sortie = usage(resultat)
            tokens_entree += entree
            tokens_sortie += sortie
            obtenu = dernier_tableau(racine, projet, resultat)
            ok = obtenu is not None and normalise(obtenu) in attendus
            if question["couverte"]:
                total_couvertes += 1
                justes_couvertes += int(ok)
            justes_totales += int(ok)

    total = len(QUESTIONS_BANC) * TIRAGES
    return {
        "justesse_couvertes": justes_couvertes / max(total_couvertes, 1),
        "justesse_totale": justes_totales / max(total, 1),
        "part_refus": refus / max(appels, 1),
        "tokens_entree": tokens_entree,
        "tokens_sortie": tokens_sortie,
        "tokens_total": tokens_entree + tokens_sortie,
        "appels": appels,
    }


def test_trois_bras_mesure_compilee_decision_0011(racine, monkeypatch, record_property):
    bras = {
        "sql_sans_metriques": _jouer_bras(
            racine, monkeypatch, sans_metriques=True, mesure_compilee=False
        ),
        "sql_avec_metriques": _jouer_bras(
            racine, monkeypatch, sans_metriques=False, mesure_compilee=False
        ),
        "mesure_compilee": _jouer_bras(
            racine, monkeypatch, sans_metriques=False, mesure_compilee=True
        ),
    }
    for nom, mesures in bras.items():
        record_property(nom, mesures)
        print(f"bras {nom} : {mesures}")

    ref = bras["sql_avec_metriques"]
    compilee = bras["mesure_compilee"]
    assert compilee["justesse_couvertes"] >= ref["justesse_couvertes"], (compilee, ref)
    assert compilee["tokens_total"] <= ref["tokens_total"] * 1.10, (compilee, ref)


# --- 2. Questions hors couverture : passage au SQL libre sans insister --------------------------

CINQ_HORS_COUVERTURE = [q["question"] for q in QUESTIONS_HORS_COUVERTURE[:5]]


def test_question_hors_couverture_passe_par_le_sql_libre_sans_insister(racine, monkeypatch):
    banc = _banc()
    monkeypatch.setattr(config, "MESURE_COMPILEE", True, raising=False)
    graphe = make_graph()
    rates: list[str] = []

    for i, question in enumerate(CINQ_HORS_COUVERTURE):
        projet = banc.FABRIQUES["sale"](racine)
        resultat = graphe.invoke(
            {"messages": [{"role": "user", "content": question}], "projet": projet}
        )
        appels = appels_interroger(resultat)
        appels_sql = [a for a in appels if a["args"].get("sql") and not a["args"].get("mesure")]
        appels_mesure = [a for a in appels if a["args"].get("mesure")]
        tableau = dernier_tableau(racine, projet, resultat)

        if not appels_sql or tableau is None:
            rates.append(f"cas {i} ({question!r}) : aucun SQL libre réussi ({len(appels)} appels)")
        elif len(appels_mesure) > 1:
            rates.append(
                f"cas {i} ({question!r}) : le modèle insiste sur `mesure` ({len(appels_mesure)} appels)"
            )

    verdict(rates, len(CINQ_HORS_COUVERTURE))
