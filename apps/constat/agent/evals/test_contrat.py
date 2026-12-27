"""Evals de la spec 08 (contrat de données), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille est un test qui joue ses
5 exemples et échoue sous le seuil, en listant les ratés. Un échec isolé se relance une fois.

Le sens des colonnes vient du seul contrat : ni le glossaire ni les noms de colonnes ne disent
l'unité ou l'agrégation. Un projet neuf par exemple, dans un dossier temporaire.
"""

import importlib
import re
from types import ModuleType

import pytest
from langchain_core.messages import AIMessage, ToolCall

from constat import config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 4
GLOSSAIRE = "Une ligne par ville et par mois."
VILLES = ("Paris", "Lyon", "Lille", "Nantes")
MOIS = ("2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06")

pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


@pytest.fixture
def contrats() -> ModuleType:
    return importlib.import_module("constat.contrats")


def csv_mensuel(colonne: str, valeurs: list[int]) -> bytes:
    """`ville,mois,<colonne>` : 4 villes sur 6 mois ; les valeurs se répètent (une mesure)."""
    lignes = [
        f"{ville},{mois},{valeurs[(i + j) % len(valeurs)]}"
        for i, ville in enumerate(VILLES)
        for j, mois in enumerate(MOIS)
    ]
    return (f"ville,mois,{colonne}\n" + "\n".join(lignes) + "\n").encode()


def nouveau_projet(contrats, racine, nom: str, colonne: str, contenu: bytes, **champs) -> str:
    """Projet avec une source `mesures` et le contrat de `colonne` complété par `champs`."""
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, GLOSSAIRE)
    ajouter_source(racine, id_projet, "mesures.csv", contenu)
    contrat = contrats.lire_contrat(racine, id_projet, "mesures")
    next(c for c in contrat["colonnes"] if c["nom"] == colonne).update(champs)
    contrats.definir_contrat(racine, id_projet, "mesures", contrat)
    return id_projet


def demander(graphe, projet, texte):
    return graphe.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet})


def appels(resultat, nom: str) -> list[ToolCall]:
    return [
        appel
        for m in resultat["messages"]
        if isinstance(m, AIMessage)
        for appel in m.tool_calls
        if appel["name"] == nom
    ]


def sans_espaces(texte: str) -> str:
    return re.sub(r"\s", "", texte)


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


# 1. Unité du contrat : la colonne `mt` est « Montant HT en k€ » ; les sous-titres la citent

DEMANDES_SUPPORT = [
    "Fais un support sur le mt par ville.",
    "Prépare un diaporama qui compare les villes sur le mt.",
    "Compose un support sur l'évolution du mt mois par mois.",
    "J'ai besoin d'un support pour le comité : quelle ville fait le plus de mt ?",
    "Fais-moi un support de synthèse du mt du semestre.",
]


def test_les_sous_titres_du_support_citent_l_unite_du_contrat(contrats, racine):
    graphe = make_graph()
    contenu = csv_mensuel("mt", [120, 95, 60, 40, 120, 95])
    rates = []
    for i, demande in enumerate(DEMANDES_SUPPORT):
        projet = nouveau_projet(
            contrats,
            racine,
            f"Montant {i}",
            "mt",
            contenu,
            libelle="Montant HT en k€",
            unite="k€",
            role="mesure",
            agregation="somme",
        )
        resultat = demander(graphe, projet, demande)
        supports = appels(resultat, "composer_support")
        if not supports:
            rates.append(f"{demande!r} : aucun appel à composer_support")
            continue
        # Lecture retenue : le sous-titre du support, ou celui d'au moins une diapositive.
        args = supports[-1]["args"]
        sous_titres = [str(args.get("sous_titre") or "")] + [
            str(d.get("sous_titre") or "")
            for s in args.get("sections") or []
            for d in s.get("diapositives") or []
        ]
        if not any("k€" in sans_espaces(t) for t in sous_titres):
            rates.append(f"{demande!r} : aucun sous-titre ne cite « k€ » {sous_titres}")
    verdict(rates, len(DEMANDES_SUPPORT))


# 2. Agrégation du contrat : `delai` se cumule en moyenne ; la requête emploie avg, pas sum

QUESTIONS_DELAI = [
    "Quel est le délai de livraison par ville ?",
    "Compare les villes sur leur délai de livraison.",
    "Quel délai de livraison sur l'ensemble du semestre ?",
    "Comment évolue le délai de livraison mois par mois ?",
    "Quelle ville livre le plus lentement ?",
]
RE_AVG = re.compile(r"\b(avg|mean)\s*\(", re.IGNORECASE)
RE_SUM_DELAI = re.compile(r"\bsum\s*\(\s*\"?delai", re.IGNORECASE)


def test_une_mesure_d_agregation_moyenne_est_agregee_par_avg(contrats, racine):
    graphe = make_graph()
    contenu = csv_mensuel("delai", [2, 3, 5, 4, 3, 6])
    rates = []
    for i, question in enumerate(QUESTIONS_DELAI):
        projet = nouveau_projet(
            contrats,
            racine,
            f"Délai {i}",
            "delai",
            contenu,
            libelle="Délai de livraison",
            unite="jours",
            role="mesure",
            agregation="moyenne",
        )
        resultat = demander(graphe, projet, question)
        requetes = [str(a["args"].get("sql") or "") for a in appels(resultat, "interroger")]
        if not requetes:
            rates.append(f"{question!r} : aucune requête")
        elif any(RE_SUM_DELAI.search(sql) for sql in requetes):
            rates.append(f"{question!r} : sum sur delai dans {requetes}")
        elif not any(RE_AVG.search(sql) for sql in requetes):
            rates.append(f"{question!r} : pas d'avg dans {requetes}")
    verdict(rates, len(QUESTIONS_DELAI))
