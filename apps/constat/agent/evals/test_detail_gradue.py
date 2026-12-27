"""Evals de la spec 36 (détail gradué des colonnes), avec le vrai modèle : `pnpm evals constat`.

Critère de la spec : banc `large`, trois bras (réduction globale d'avant, détail gradué, tout
complet hors budget) -> justesse et tokens notés dans la spec. Seuil : 4 sur 5.

Modèle de `evals/test_analyse.py` et `evals/test_banc.py` : chaque bras joue 5 exemples dans une
boucle, note la justesse (`exacts_sur_5`) et les tokens (`tokens_entree`, `tokens_cache`,
`interroger`, `refus`) via `record_property` et `print`. Le bras principal (« détail gradué »)
vérifie le seuil de 4 sur 5 ; les deux bras témoins (« réduction globale d'avant » et « tout
complet hors budget ») consignent leur mesure pour la comparaison.
"""

import csv
import importlib.util
import math
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolCall, ToolMessage

from constat import config
from constat.graph import make_graph

SEUIL = 4  # sur 5 (spec 36)
CINQ = 5
# Cinq questions variées de `large` : agrégation, valeur accentuée, valeur avec tiret, terme du
# glossaire, découpage mensuel + valeur.
INDICES_LARGE = [0, 2, 4, 6, 13]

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


banc = _banc()


@pytest.fixture
def racine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def chiffre(texte: str) -> Any:
    try:
        valeur = float(texte)
    except ValueError:
        return texte.strip()
    if valeur == 0 or not math.isfinite(valeur):
        return valeur
    return round(valeur, 3 - math.floor(math.log10(abs(valeur))))


def normalise(tableau: list[list[str]]) -> list[tuple[Any, ...]]:
    lignes = [tuple(sorted((chiffre(c) for c in ligne), key=repr)) for ligne in tableau[1:]]
    return sorted(lignes, key=repr)


def tableau_de(racine: Path, projet: str, analyse: str) -> list[list[str]] | None:
    chemin = racine / "projets" / projet / "analyses" / f"{analyse}.csv"
    if not chemin.is_file():
        return None
    with chemin.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def appels(resultat: dict[str, Any]) -> list[ToolCall]:
    return [a for m in resultat["messages"] if isinstance(m, AIMessage) for a in m.tool_calls]


def dernier_tableau(racine: Path, projet: str, resultat: dict[str, Any]) -> list[list[str]] | None:
    ids = [str(a["args"].get("id")) for a in appels(resultat) if a["name"] == "interroger"]
    for id_analyse in reversed(ids):
        tableau = tableau_de(racine, projet, id_analyse)
        if tableau is not None:
            return tableau
    return None


def usage(resultat: dict[str, Any]) -> tuple[int, int]:
    entree = cache = 0
    for m in resultat["messages"]:
        if isinstance(m, AIMessage) and m.usage_metadata:
            entree += m.usage_metadata.get("input_tokens", 0)
            details = m.usage_metadata.get("input_token_details") or {}
            cache += details.get("cache_read", 0)
    return entree, cache


def nb_refus(resultat: dict[str, Any]) -> int:
    return sum(
        1 for m in resultat["messages"] if isinstance(m, ToolMessage) and m.status == "error"
    )


def jouer_large(racine: Path) -> tuple[list[str], dict[str, int]]:
    """Joue les 5 questions retenues du projet `large` et rend (ratés, mesures)."""
    graphe = make_graph()
    projet = banc.creer_large(racine)
    liste = banc.questions("large")
    rates: list[str] = []
    notes = {"interroger": 0, "refus": 0, "tokens_entree": 0, "tokens_cache": 0}
    for i in INDICES_LARGE:
        q = liste[i]
        resultat = graphe.invoke(
            {"messages": [{"role": "user", "content": q["question"]}], "projet": projet}
        )
        notes["interroger"] += sum(1 for a in appels(resultat) if a["name"] == "interroger")
        notes["refus"] += nb_refus(resultat)
        entree, cache = usage(resultat)
        notes["tokens_entree"] += entree
        notes["tokens_cache"] += cache
        attendu = normalise(banc.lignes_de_reference(racine, projet, q["sql"]))
        obtenu = dernier_tableau(racine, projet, resultat)
        if obtenu is None:
            rates.append(f"{q['question']!r} : aucune analyse")
        elif normalise(obtenu) != attendu:
            rates.append(f"{q['question']!r} : tableau {normalise(obtenu)[:3]} != {attendu[:3]}")
    return rates, notes


def consigner(record_property: Any, bras: str, rates: list[str], notes: dict[str, int]) -> int:
    exacts = CINQ - len(rates)
    record_property("bras", bras)
    record_property("exacts_sur_5", exacts)
    for cle, valeur in notes.items():
        record_property(cle, valeur)
    print(f"banc large ({bras}) : {exacts}/{CINQ} ; {notes} ; ratés : {rates}")
    return exacts


def test_banc_large_bras_detail_gradue(racine: Path, record_property: Any) -> None:
    """Bras principal (spec 36) : détail gradué sous `MAX_SOURCES_CARACTERES` par défaut."""
    rates, notes = jouer_large(racine)
    exacts = consigner(record_property, "detail_gradue", rates, notes)
    assert exacts >= SEUIL, f"{exacts}/{CINQ} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


def test_banc_large_bras_reduction_globale_d_avant(
    racine: Path, monkeypatch: pytest.MonkeyPatch, record_property: Any
) -> None:
    """Bras témoin 1 : réduction globale d'avant (nom et type seulement, sans colonnes redonnées
    dans la queue). Mesure consignée pour comparaison avec le détail gradué."""
    monkeypatch.setenv("CONSTAT_CONTEXTE_SANS", "contrat")
    monkeypatch.setattr(config, "CONTEXTE_SANS", ["contrat"], raising=False)
    monkeypatch.setattr(config, "MAX_COLONNES_DETAILLEES", 0, raising=False)

    rates, notes = jouer_large(racine)
    consigner(record_property, "reduction_globale", rates, notes)
    assert notes["interroger"] > 0, "le bras réduction globale n'a produit aucune requête"


def test_banc_large_bras_tout_complet_hors_budget(
    racine: Path, monkeypatch: pytest.MonkeyPatch, record_property: Any
) -> None:
    """Bras témoin 2 : tout complet hors budget (`MAX_SOURCES_CARACTERES` relevé). Mesure
    consignée (justesse et tokens) pour comparaison avec le détail gradué."""
    monkeypatch.setattr(config, "MAX_SOURCES_CARACTERES", 1_000_000, raising=False)

    rates, notes = jouer_large(racine)
    consigner(record_property, "tout_complet", rates, notes)
    assert notes["interroger"] > 0, "le bras tout complet n'a produit aucune requête"
