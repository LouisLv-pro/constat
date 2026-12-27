"""Evals de la spec 23 (contexte en trois zones), avec le vrai modèle : `pnpm evals constat`.

Un exemple par cas (`parametrize`). Seuil de la spec : 4 exemples sur 5. L'eval
tient si au plus un des 5 cas échoue ; un échec isolé se relance une fois avant de conclure.

L'autre critère « Eval » de la spec (les evals des specs 02, 08, 16 et 18 tiennent leur seuil
avec le nouvel ordre) se vérifie en relançant leurs fichiers : rien à ajouter ici.

L'horloge de la queue du tour est `constat.middleware.aujourd_hui()` : elle est fixée au
14 mai 2026. Le mois dernier est donc avril 2026, qui n'est ni le premier ni le dernier mois des
données (`donnees/ventes_2026.csv`, janvier à juin 2026) : un modèle qui prendrait le dernier
mois des données ou la date du système échoue.

Verdict : au moins une requête `interroger` filtre sur le seul mois attendu, par égalité
(`= '2026-04'`) ou par `LIKE '2026-04%'`, sans autre mois cité, ni comparaison large (`<`, `>`,
`<=`, `>=`, `BETWEEN`) qui couvrirait d'autres mois.
"""

import re
from datetime import date
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, ToolCall

from constat import config, middleware
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SOURCE = Path(__file__).parent / "donnees" / "ventes_2026.csv"
GLOSSAIRE = (
    "ca : chiffre d'affaires mensuel, en milliers d'euros (k€). Une ligne par ville et par mois "
    "(colonne mois au format AAAA-MM)."
)
AUJOURD_HUI = date(2026, 5, 14)
MOIS_DERNIER = "2026-04"
SEUIL = 4  # sur 5 (spec 23) : au plus un cas rouge

FILTRE_EXACT = re.compile(rf"(=\s*'{MOIS_DERNIER}'|like\s+'{MOIS_DERNIER}%')", re.IGNORECASE)
AUTRE_MOIS = re.compile(r"'(\d{4}-\d{2})")
# Une comparaison large sur un mois (`mois >= '2026-04'`, `BETWEEN '2026-04' AND …`) ; un
# `ca > 0` ailleurs dans la requête n'est pas visé.
COMPARAISON_LARGE = re.compile(r"((<=|>=|<|>)\s*'\d{4}-\d{2}|\bbetween\s+'\d{4}-\d{2})", re.I)

pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


@pytest.fixture
def horloge(monkeypatch):
    # Sans `raising=False` : une horloge absente fait échouer l'eval au lieu de la jouer sur la
    # date du système.
    monkeypatch.setattr(middleware, "aujourd_hui", lambda: AUJOURD_HUI)


def nouveau_projet(racine: Path, nom: str) -> str:
    fiche = creer_projet(racine, nom)
    definir_glossaire(racine, fiche["id"], GLOSSAIRE)
    ajouter_source(racine, fiche["id"], "ventes_2026.csv", SOURCE.read_bytes())
    return fiche["id"]


def requetes(resultat: dict) -> list[str]:
    appels: list[ToolCall] = [
        appel for m in resultat["messages"] if isinstance(m, AIMessage) for appel in m.tool_calls
    ]
    return [str(a["args"].get("sql", "")) for a in appels if a["name"] == "interroger"]


def filtre_sur_le_seul_mois_attendu(sql: str) -> bool:
    mois_cites = set(AUTRE_MOIS.findall(sql))
    return (
        bool(FILTRE_EXACT.search(sql))
        and mois_cites == {MOIS_DERNIER}
        and not COMPARAISON_LARGE.search(sql)
    )


QUESTIONS_MOIS_DERNIER = [
    "Quel est le CA du mois dernier ?",
    "Combien avons-nous vendu le mois dernier ?",
    "Donne-moi le chiffre d'affaires du mois précédent.",
    "CA du mois dernier, toutes villes confondues ?",
    "Quel était le chiffre d'affaires total le mois passé ?",
]


@pytest.mark.parametrize("question", QUESTIONS_MOIS_DERNIER)
def test_le_mois_dernier_est_le_mois_qui_precede_la_date_du_jour(racine, horloge, question):
    projet = nouveau_projet(racine, f"Mois dernier {QUESTIONS_MOIS_DERNIER.index(question)}")

    resultat = make_graph().invoke(
        {"messages": [{"role": "user", "content": question}], "projet": projet}
    )

    sql = requetes(resultat)
    assert sql, f"{question!r} : aucun appel à interroger"
    assert any(filtre_sur_le_seul_mois_attendu(s) for s in sql), (
        f"{question!r} : aucune requête ne filtre sur le seul mois {MOIS_DERNIER} ({sql})"
    )
