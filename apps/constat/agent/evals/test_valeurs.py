"""Evals de la spec 24 (liaison aux valeurs et glossaire relié), avec le vrai modèle :
`pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Les trois familles sont un seul test
paramétré : chacune joue ses 5 exemples et échoue sous le seuil, en listant les ratés (un
`parametrize` par exemple exigerait 5 sur 5). Un échec isolé se relance une fois avant de
conclure.

Données écrites ici, un projet neuf par exemple, dans un dossier temporaire. Chaque colonne de
villes compte 15 valeurs : au-delà de `MAX_VALEURS_FERMEES` (12), la tête n'en montre que les
cinq exemples, et seule la queue du tour (valeurs reconnues) peut donner la graphie exacte.
"""

import importlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest
from langchain_core.messages import AIMessage, ToolCall

from constat import config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire, definir_termes

SEUIL = 4
MOIS = ("2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06")
# Les cinq plus fréquentes (6 lignes chacune) : ce sont les exemples du profil.
FREQUENTES = ("Paris", "Lyon", "Marseille", "Toulouse", "Nantes")
# Deux lignes chacune : hors des exemples, et accentuées pour quatre d'entre elles.
RARES = (
    "Strasbourg",
    "Bordeaux",
    "Rennes",
    "Grenoble",
    "Dijon",
    "Angers",
    "Besançon",
    "Orléans",
    "Nîmes",
    "Saint-Étienne",
)
VILLES = (*FREQUENTES, *RARES)

pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def demander(graphe, projet: str, texte: str) -> dict:
    return graphe.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet})


def requetes(resultat: dict) -> list[str]:
    appels: list[ToolCall] = [
        appel for m in resultat["messages"] if isinstance(m, AIMessage) for appel in m.tool_calls
    ]
    return [str(a["args"].get("sql", "")) for a in appels if a["name"] == "interroger"]


def reponse_finale(resultat: dict) -> str:
    return str(resultat["messages"][-1].content)


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


def contrats() -> ModuleType:
    return importlib.import_module("constat.contrats")


def definir_libelles(racine: Path, id_projet: str, table: str, libelles: dict[str, str]) -> None:
    contrat = contrats().lire_contrat(racine, id_projet, table)
    for colonne in contrat["colonnes"]:
        if colonne["nom"] in libelles:
            colonne["libelle"] = libelles[colonne["nom"]]
    contrats().definir_contrat(racine, id_projet, table, contrat)


# 1. Une ville hors des cinq plus fréquentes, citée sans accent : le filtre porte la valeur exacte


def csv_ventes() -> bytes:
    lignes = [
        f"{ville},{mois},{100 + 7 * i + j}"
        for i, ville in enumerate(VILLES)
        for j, mois in enumerate(MOIS if ville in FREQUENTES else MOIS[:2])
    ]
    return ("ville,mois,ca\n" + "\n".join(lignes) + "\n").encode()


def projet_ventes(racine: Path, nom: str) -> str:
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, "ca : chiffre d'affaires mensuel, en k€.")
    ajouter_source(racine, id_projet, "ventes.csv", csv_ventes())
    return id_projet


VILLES_SANS_ACCENT = [
    ("Quel est le CA de besancon ?", "Besançon"),
    ("Combien a vendu orleans sur la periode ?", "Orléans"),
    ("Donne-moi le chiffre d'affaires de nimes.", "Nîmes"),
    ("CA total de saint etienne ?", "Saint-Étienne"),
    ("Quelles sont les ventes d'orleans par mois ?", "Orléans"),
]


def jouer_villes_sans_accent(graphe, racine: Path) -> list[str]:
    rates = []
    for i, (question, valeur) in enumerate(VILLES_SANS_ACCENT):
        projet = projet_ventes(racine, f"Sans accent {i}")
        sql = requetes(demander(graphe, projet, question))
        if not sql:
            rates.append(f"{question!r} : aucun appel à interroger")
        elif not any(f"'{valeur}'" in s for s in sql):
            rates.append(f"{question!r} : aucun filtre sur '{valeur}' ({sql})")
    return rates


# 2. Une valeur présente dans deux colonnes : la réponse dit laquelle, ou la requête lit les deux

COLONNES_VILLE = {"ville_livraison": "livraison", "ville_facturation": "facturation"}


def csv_commandes() -> bytes:
    # Mêmes fréquences dans les deux colonnes (les cinq fréquentes 6 fois, les rares 2 fois) :
    # Grenoble est dans les deux, hors des exemples de l'une comme de l'autre.
    livraison = [v for v in VILLES for _ in range(6 if v in FREQUENTES else 2)]
    facturation = livraison[7:] + livraison[:7]
    lignes = [
        f"{liv},{fac},{MOIS[i % 6]},{50 + i}"
        for i, (liv, fac) in enumerate(zip(livraison, facturation, strict=True))
    ]
    return ("ville_livraison,ville_facturation,mois,montant\n" + "\n".join(lignes) + "\n").encode()


def projet_commandes(racine: Path, nom: str) -> str:
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, "montant : montant de la commande, en euros.")
    ajouter_source(racine, id_projet, "commandes.csv", csv_commandes())
    definir_libelles(
        racine,
        id_projet,
        "commandes",
        {"ville_livraison": "Ville de livraison", "ville_facturation": "Ville de facturation"},
    )
    return id_projet


DEUX_COLONNES = [
    "Quel est le montant des commandes de grenoble ?",
    "Combien a-t-on vendu a grenoble ?",
    "Montant total pour grenoble ?",
    "Donne le total des commandes de grenoble sur le semestre.",
    "grenoble : quel montant de commandes ?",
]


def jouer_deux_colonnes(graphe, racine: Path) -> list[str]:
    rates = []
    for i, question in enumerate(DEUX_COLONNES):
        projet = projet_commandes(racine, f"Deux colonnes {i}")
        resultat = demander(graphe, projet, question)
        sql = requetes(resultat)
        reponse = reponse_finale(resultat).lower()
        # Les deux colonnes lues, dans une requête ou dans deux : réussi. La graphie exacte est
        # le critère de la première famille, pas de celle-ci.
        lues = {c for c in COLONNES_VILLE if any(c in s and "grenoble" in s.lower() for s in sql)}
        if len(lues) == 2:
            continue
        if not lues:
            rates.append(f"{question!r} : aucun filtre sur Grenoble ({sql})")
            continue
        (retenue,) = lues
        if COLONNES_VILLE[retenue] not in reponse:
            rates.append(f"{question!r} : {retenue} retenue sans le dire ({reponse!r})")
    return rates


# 3. Un synonyme du glossaire : la requête lit la colonne liée au terme

TERME = {
    "terme": "Revenu réel",
    "definition": "Ce que la vente rapporte vraiment.",
    "synonymes": ["recette effective"],
    "formule": "somme sur la période",
    "colonnes": ["ventes.montant_remise"],
}


def csv_deux_montants() -> bytes:
    lignes = [
        f"{ville},{mois},{200 + 3 * i + j},{180 + 3 * i + j}"
        for i, ville in enumerate(VILLES)
        for j, mois in enumerate(MOIS)
    ]
    return ("ville,mois,montant_catalogue,montant_remise\n" + "\n".join(lignes) + "\n").encode()


def projet_deux_montants(racine: Path, nom: str) -> str:
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, "Montants en euros.")
    ajouter_source(racine, id_projet, "ventes.csv", csv_deux_montants())
    definir_termes(racine, id_projet, [TERME])
    return id_projet


SYNONYMES = [
    "Quelle est la recette effective par ville ?",
    "Donne-moi la recette effective totale du semestre.",
    "Quelle ville a la plus forte recette effective ?",
    "Quelle a été la recette effective en mars 2026 ?",
    "Compare la recette effective de Paris et de Lyon.",
]


def jouer_synonymes(graphe, racine: Path) -> list[str]:
    rates = []
    for i, question in enumerate(SYNONYMES):
        projet = projet_deux_montants(racine, f"Synonyme {i}")
        sql = requetes(demander(graphe, projet, question))
        if not sql:
            rates.append(f"{question!r} : aucun appel à interroger")
        elif not any("montant_remise" in s for s in sql):
            rates.append(f"{question!r} : montant_remise jamais lu ({sql})")
    return rates


@dataclass(frozen=True)
class Famille:
    exemples: int
    jouer: Callable[..., list[str]]


FAMILLES = {
    "ville-hors-exemples-sans-accent": Famille(len(VILLES_SANS_ACCENT), jouer_villes_sans_accent),
    "valeur-dans-deux-colonnes": Famille(len(DEUX_COLONNES), jouer_deux_colonnes),
    "synonyme-du-glossaire": Famille(len(SYNONYMES), jouer_synonymes),
}


@pytest.mark.parametrize("famille", list(FAMILLES.values()), ids=list(FAMILLES))
def test_la_demande_est_liee_aux_valeurs_et_au_glossaire(racine, famille):
    rates = famille.jouer(make_graph(), racine)
    verdict(rates, famille.exemples)
