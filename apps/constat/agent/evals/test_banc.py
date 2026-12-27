"""Evals de la spec 32 (banc de la couche contexte), avec le vrai modèle : `pnpm evals constat`.

Volet avec modèle du banc : pour chaque question, l'agent répond ; on compare le tableau de sa
dernière analyse au résultat de référence (mêmes valeurs, à l'ordre des lignes et des colonnes
près, nombres comparés à 4 chiffres significatifs). On note aussi : appels à `interroger`,
refus, tokens d'entrée, tokens lus en cache.

Seuil de la spec : 4 exemples sur 5 par famille de questions. Chaque famille est un test qui joue
ses 5 exemples et échoue sous le seuil. Un échec isolé se relance une fois.

- `petit` et `sale` : bras « contexte complet », le tableau de l'agent égale la référence.
- bras d'ablation (un par interrupteur de `CONTEXTE_SANS`, sur `sale`) : le résultat est noté
  (`record_property` et sortie standard), y compris quand il est nul. Le seul verdict est que le
  bras a tourné : un bras sans effet est un résultat, pas un échec (spec : « y compris quand il est
  nul »). Le bras « contexte complet » sert de référence et tient le seuil.

Les projets, questions et requêtes de référence viennent de `tests/banc/` (fabriques chargées par
chemin, les evals et les tests n'étant pas dans un même paquet).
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

SEUIL = 4  # sur 5 (spec 32)
CINQ = 5
NOMS_ABLATION = [
    "glossaire",
    "metriques",
    "relations",
    "valeurs",
    "exemples",
    "evenements",
    "contrat",
]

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
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def chiffre(texte: str) -> Any:
    """Nombre arrondi à 4 chiffres significatifs, texte sinon (cellules comparées par texte)."""
    try:
        valeur = float(texte)
    except ValueError:
        return texte.strip()
    if valeur == 0 or not math.isfinite(valeur):
        return valeur
    return round(valeur, 3 - math.floor(math.log10(abs(valeur))))


def normalise(tableau: list[list[str]]) -> list[tuple[Any, ...]]:
    """Mêmes valeurs à l'ordre des lignes et des colonnes près : chaque ligne est triée, puis
    les lignes. L'en-tête est ignoré (un alias différent ne change pas le résultat)."""
    lignes = [tuple(sorted((chiffre(c) for c in ligne), key=repr)) for ligne in tableau[1:]]
    return sorted(lignes, key=repr)


def tableau_de(racine: Path, projet: str, analyse: str) -> list[list[str]] | None:
    chemin = racine / "projets" / projet / "analyses" / f"{analyse}.csv"
    if not chemin.is_file():
        return None
    with chemin.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def appels(resultat) -> list[ToolCall]:
    return [a for m in resultat["messages"] if isinstance(m, AIMessage) for a in m.tool_calls]


def dernier_tableau(racine: Path, projet: str, resultat) -> list[list[str]] | None:
    ids = [str(a["args"].get("id")) for a in appels(resultat) if a["name"] == "interroger"]
    for id_analyse in reversed(ids):
        tableau = tableau_de(racine, projet, id_analyse)
        if tableau is not None:
            return tableau
    return None


def usage(resultat) -> tuple[int, int]:
    """Tokens d'entrée et tokens lus en cache, additionnés sur les réponses du modèle."""
    entree = cache = 0
    for m in resultat["messages"]:
        if isinstance(m, AIMessage) and m.usage_metadata:
            entree += m.usage_metadata.get("input_tokens", 0)
            details = m.usage_metadata.get("input_token_details") or {}
            cache += details.get("cache_read", 0)
    return entree, cache


def refus(resultat) -> int:
    return sum(
        1 for m in resultat["messages"] if isinstance(m, ToolMessage) and m.status == "error"
    )


def jouer(racine: Path, nom: str, indices: list[int]) -> tuple[list[str], dict[str, int]]:
    """Joue les questions `indices` de `nom`. Rend les questions ratées et les totaux notés."""
    graphe = make_graph()
    projet = banc.FABRIQUES[nom](racine)
    liste = banc.questions(nom)
    rates: list[str] = []
    notes = {"interroger": 0, "refus": 0, "tokens_entree": 0, "tokens_cache": 0}
    for i in indices:
        q = liste[i]
        resultat = graphe.invoke(
            {"messages": [{"role": "user", "content": q["question"]}], "projet": projet}
        )
        notes["interroger"] += sum(1 for a in appels(resultat) if a["name"] == "interroger")
        notes["refus"] += refus(resultat)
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


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


# Cinq questions par famille : une agrégation simple, un filtre sur une valeur à accents, un terme
# ou une métrique, une jointure (sale), une comparaison.
INDICES = {"petit": [0, 3, 6, 8, 10], "sale": [0, 2, 3, 9, 15]}


@pytest.mark.parametrize("nom", ["petit", "sale"])
def test_contexte_complet_le_tableau_de_l_agent_egale_la_reference(racine, nom):
    rates, notes = jouer(racine, nom, INDICES[nom])

    print(f"banc {nom}, contexte complet : {notes}")
    verdict(rates, CINQ)


@pytest.mark.parametrize("nom", NOMS_ABLATION)
def test_bras_d_ablation_est_note_meme_quand_il_est_nul(racine, monkeypatch, record_property, nom):
    # Réglage lu au moment de la construction du contexte : posé avant `make_graph()`.
    monkeypatch.setenv("CONSTAT_CONTEXTE_SANS", nom)
    monkeypatch.setattr(config, "CONTEXTE_SANS", [nom], raising=False)

    rates, notes = jouer(racine, "sale", INDICES["sale"])

    exacts = CINQ - len(rates)
    record_property("bras", nom)
    record_property("exacts_sur_5", exacts)
    for cle, valeur in notes.items():
        record_property(cle, valeur)
    print(f"bras sans {nom} : {exacts}/5 ; {notes} ; ratés : {rates}")
    assert notes["interroger"] > 0, f"le bras sans {nom} n'a produit aucune requête"
