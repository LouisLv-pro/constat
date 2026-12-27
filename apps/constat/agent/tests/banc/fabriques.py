"""Banc de la couche contexte (spec 32, partie 2) : trois projets d'essai et leurs mesures.

Les projets sont fabriqués par ce code, par l'interface publique de `constat` (`creer_projet`,
`ajouter_source`, `definir_contrat`...) : aucune donnée réelle. Chacun a un fichier
`<projet>/questions.json` (au moins 15 questions) :

    { "question": "...", "colonnes": [...], "valeurs": [...], "termes": [...],
      "metriques": [...], "sql": "SELECT ..." }

- `colonnes` : noms qui doivent être nommés dans la tête ;
- `valeurs` : valeurs de cellules, sous leur graphie des données, qui doivent être dans la queue ;
- `termes` : noms de termes du glossaire, `metriques` : ids de métriques, à retrouver dans le
  contexte (tête ou queue) ;
- `sql` : requête de référence, exécutée par le banc.

Ce module n'est pas un test : les fichiers de tests le chargent par chemin (`charger()`), car les
tests sont importés en mode `importlib`.
"""

import csv
import importlib
import importlib.util
import io
import json
import math
import re
import sys
import time
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

from constat import contrats, metriques, middleware, projets, relations, requetes

DOSSIER = Path(__file__).parent
JOUR = date(2031, 7, 14)
# Plafond de la tête au pire cas (spec 23, décision 0008) : 28 600 caractères.
PLAFOND_TETE = 28_600


def charger() -> ModuleType:
    """Ce module, chargé par chemin (pour les tests et les evals, en mode `importlib`)."""
    nom = "constat_banc_fabriques"
    if nom in sys.modules:
        return sys.modules[nom]
    spec = importlib.util.spec_from_file_location(nom, DOSSIER / "fabriques.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[nom] = module
    spec.loader.exec_module(module)
    return module


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def documenter(
    racine: Path, id_projet: str, table: str, textes: dict[str, tuple[str, str]]
) -> None:
    """Libellé et description de chaque colonne du contrat (le contrat est « complet »)."""
    contrat = contrats.lire_contrat(racine, id_projet, table)
    for colonne in contrat["colonnes"]:
        libelle, description = textes[colonne["nom"]]
        colonne["libelle"] = libelle
        colonne["description"] = description
    contrats.definir_contrat(racine, id_projet, table, contrat)


VILLES = [
    "Paris",
    "Lyon",
    "Lille",
    "Nantes",
    "Rennes",
    "Dijon",
    "Brest",
    "Tours",
    "Metz",
    "Nice",
    "Orléans",
    "Besançon",
    "Saint-Étienne",
    "Nîmes",
]
REGIONS = ["Île-de-France", "Auvergne-Rhône-Alpes", "Hauts-de-France", "Bretagne"]
MOIS = [f"2026-{m:02d}" for m in range(1, 13)]


# --- petit : 1 source, 8 colonnes, contrat complet -------------------------------------------


def creer_petit(racine: Path) -> str:
    id_projet = projets.creer_projet(racine, "Banc petit")["id"]
    produits = ["Café", "Thé", "Chocolat", "Biscuits", "Épices"]
    canaux = ["Magasin", "Web", "Marketplace"]
    lignes: list[list[Any]] = []
    for i, ville in enumerate(VILLES):
        for m, mois in enumerate(MOIS, start=1):
            quantite = 10 + (i * 7 + m * 3) % 20
            ca = quantite * (5 + i % 4)
            lignes.append(
                [
                    ville,
                    REGIONS[i % 4],
                    mois,
                    produits[(i + m) % 5],
                    canaux[(i * m) % 3],
                    quantite,
                    ca,
                    ca // 5,
                ]
            )
    entete = ("ville", "region", "mois", "produit", "canal", "quantite", "ca", "marge")
    projets.ajouter_source(racine, id_projet, "ventes.csv", csv_de(entete, lignes))
    documenter(
        racine,
        id_projet,
        "ventes",
        {
            "ville": ("Ville", "Ville du point de vente."),
            "region": ("Région", "Région de la ville."),
            "mois": ("Mois", "Mois de la vente, au format AAAA-MM."),
            "produit": ("Produit", "Produit vendu."),
            "canal": ("Canal", "Canal de vente."),
            "quantite": ("Quantité", "Nombre d'unités vendues."),
            "ca": ("CA", "Chiffre d'affaires en euros."),
            "marge": ("Marge", "Marge brute en euros."),
        },
    )
    projets.definir_glossaire(
        racine, id_projet, "Le CA est exprimé en euros. La marge est la marge brute."
    )
    projets.definir_termes(
        racine,
        id_projet,
        [
            {
                "terme": "Panier moyen",
                "definition": "CA divisé par le nombre de lignes de vente",
                "synonymes": ["ticket moyen"],
                "formule": "",
                "colonnes": ["ventes.ca"],
            },
            {
                "terme": "Taux de marge",
                "definition": "Marge divisée par le CA",
                "synonymes": ["marge en pourcentage"],
                "formule": "",
                "colonnes": ["ventes.marge", "ventes.ca"],
            },
        ],
    )
    metriques.definir(
        racine,
        id_projet,
        [
            {
                "id": "ca_total",
                "libelle": "CA total",
                "description": "Somme du chiffre d'affaires.",
                "table": "ventes",
                "expression": "sum(ca)",
                "filtre": "",
                "unite": "€",
                "polarite": "HIGHER_IS_BETTER",
                "synonymes": [],
            },
            {
                "id": "taux_marge",
                "libelle": "Taux de marge",
                "description": "Marge sur CA.",
                "table": "ventes",
                "expression": "sum(marge) / sum(ca)",
                "filtre": "",
                "unite": "%",
                "polarite": "HIGHER_IS_BETTER",
                "synonymes": ["marge relative"],
            },
        ],
    )
    return id_projet


# --- sale : 3 sources jointes, casse et accents, doublons, dernier mois incomplet -----------------


def creer_sale(racine: Path) -> str:
    id_projet = projets.creer_projet(racine, "Banc sale")["id"]
    segments = ["Grand compte", "PME", "Particulier"]
    clients = [[c, f"Client {c:02d}", VILLES[c % 14], segments[c % 3]] for c in range(1, 21)]
    familles = ["Électroménager", "Mobilier", "Épicerie fine"]
    libelles = [
        "Réfrigérateur",
        "Lave-linge",
        "Canapé",
        "Étagère",
        "Table basse",
        "Foie gras",
        "Café en grains",
        "Thé vert",
    ]
    produits = [[p, libelles[p - 1], familles[(p - 1) % 3], 15 + p * 11] for p in range(1, 9)]
    statuts = ["livrée", "annulée", "en attente"]
    commandes: list[list[Any]] = []
    for n in range(1, 201):
        mois_n = min(n // 34 + 1, 6)
        jour = (n % 10) + 1 if mois_n == 6 else (n % 28) + 1
        commandes.append(
            [
                n,
                (n * 7) % 20 + 1,
                (n * 3) % 8 + 1,
                f"2026-{mois_n:02d}-{jour:02d}",
                f"2026-{mois_n:02d}",
                20 + (n * 37) % 180,
                statuts[n % 3],
            ]
        )
    commandes.extend(list(commandes[n]) for n in (9, 19, 29, 39, 49))  # doublons
    projets.ajouter_source(
        racine,
        id_projet,
        "clients.csv",
        csv_de(("client_id", "nom", "ville", "segment"), clients),
    )
    projets.ajouter_source(
        racine,
        id_projet,
        "produits.csv",
        csv_de(("produit_id", "libelle", "famille", "prix"), produits),
    )
    projets.ajouter_source(
        racine,
        id_projet,
        "commandes.csv",
        csv_de(
            (
                "commande_id",
                "client_id",
                "produit_id",
                "date_commande",
                "mois",
                "montant",
                "statut",
            ),
            commandes,
        ),
    )
    relations.definir_relations(
        racine,
        id_projet,
        [
            {
                "de": "commandes.client_id",
                "vers": "clients.client_id",
                "cardinalite": "n-1",
                "statut": "confirmee",
            },
            {
                "de": "commandes.produit_id",
                "vers": "produits.produit_id",
                "cardinalite": "n-1",
                "statut": "confirmee",
            },
        ],
    )
    projets.definir_glossaire(
        racine, id_projet, "Les montants sont en euros. Les commandes en doublon sont à écarter."
    )
    projets.definir_termes(
        racine,
        id_projet,
        [
            {
                "terme": "Commande livrée",
                "definition": "Commande dont le statut est livrée",
                "synonymes": ["commande servie"],
                "formule": "",
                "colonnes": ["commandes.statut"],
            }
        ],
    )
    metriques.definir(
        racine,
        id_projet,
        [
            {
                "id": "montant_livre",
                "libelle": "CA livré",
                "description": "Montant des commandes livrées.",
                "table": "commandes",
                "expression": "sum(montant)",
                "filtre": "statut = 'livrée'",
                "unite": "€",
                "polarite": "HIGHER_IS_BETTER",
                "synonymes": ["ca livre"],
            }
        ],
    )
    return id_projet


# --- large : 6 sources, 150 colonnes documentées, glossaire de 60 termes ---------------------------

TABLES_LARGES = ["ventes", "clients", "produits", "stocks", "commandes", "retours"]
MESURES_PAR_TABLE = 22


def creer_large(racine: Path) -> str:
    id_projet = projets.creer_projet(racine, "Banc large")["id"]
    for t, table in enumerate(TABLES_LARGES):
        entete = [f"{table}_ref", f"{table}_ville", f"{table}_mois"]
        entete += [f"{table}_m{k:02d}" for k in range(1, MESURES_PAR_TABLE + 1)]
        lignes: list[list[Any]] = []
        for n in range(40):
            ligne: list[Any] = [f"{table[:1].upper()}{n:04d}", VILLES[n % 14], MOIS[n % 6]]
            ligne += [10 + (n * (k + t + 1)) % 90 for k in range(1, MESURES_PAR_TABLE + 1)]
            lignes.append(ligne)
        projets.ajouter_source(racine, id_projet, f"{table}.csv", csv_de(entete, lignes))
        textes: dict[str, tuple[str, str]] = {
            f"{table}_ref": (f"Référence {table}", f"Identifiant d'une ligne de {table}."),
            f"{table}_ville": (f"Ville {table}", f"Ville rattachée à la ligne de {table}."),
            f"{table}_mois": (f"Mois {table}", f"Mois de la ligne de {table}, AAAA-MM."),
        }
        for k in range(1, MESURES_PAR_TABLE + 1):
            textes[f"{table}_m{k:02d}"] = (
                f"Mesure {k:02d} {table}",
                f"Mesure numéro {k:02d} suivie pour {table}, en unités.",
            )
        documenter(racine, id_projet, table, textes)
    projets.definir_termes(
        racine,
        id_projet,
        [
            {
                "terme": f"Terme {n:02d}",
                "definition": f"Définition du terme {n:02d} du glossaire de l'entreprise.",
                "synonymes": [],
                "formule": "",
                "colonnes": [f"{TABLES_LARGES[n % 6]}.{TABLES_LARGES[n % 6]}_m{(n % 22) + 1:02d}"],
            }
            for n in range(1, 61)
        ],
    )
    return id_projet


FABRIQUES: dict[str, Callable[[Path], str]] = {
    "petit": creer_petit,
    "large": creer_large,
    "sale": creer_sale,
}


def questions(nom: str) -> list[dict[str, Any]]:
    return json.loads((DOSSIER / nom / "questions.json").read_text(encoding="utf-8"))


# --- Mesures (volet sans modèle) ---------------------------------------------------------------


def tokens_approches(texte: str) -> int:
    """Approximation sans bibliothèque : un token pour quatre caractères."""
    return math.ceil(len(texte) / 4)


def nomme(texte: str, nom: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9_]){re.escape(nom)}(?![A-Za-z0-9_])", texte) is not None


def tete(racine: Path, id_projet: str) -> str:
    return middleware.tete_projet(racine, id_projet)


def queue(racine: Path, id_projet: str, demande: str) -> str:
    return middleware.queue_du_tour(racine, id_projet, demande=demande, documents=[], jour=JOUR)


def corps_de_queue(texte: str) -> str:
    return texte.removeprefix(middleware.OUVERTURE_QUEUE).removesuffix(middleware.FERMETURE_QUEUE)


def rappel(trouves: int, attendus: int) -> float:
    return 1.0 if attendus == 0 else trouves / attendus


def mesurer(racine: Path, id_projet: str, liste: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Rappels, tailles et stabilité de la tête, pour chaque question du projet."""
    tetes = [tete(racine, id_projet) for _ in liste]
    queues = [queue(racine, id_projet, q["question"]) for q in liste]
    compte = {"colonnes": [0, 0], "valeurs": [0, 0], "termes": [0, 0], "metriques": [0, 0]}
    for q, t, qu in zip(liste, tetes, queues, strict=True):
        for nom in q.get("colonnes", []):
            compte["colonnes"][1] += 1
            compte["colonnes"][0] += nomme(t, nom)
        for valeur in q.get("valeurs", []):
            compte["valeurs"][1] += 1
            compte["valeurs"][0] += valeur in qu
        for terme in q.get("termes", []):
            compte["termes"][1] += 1
            compte["termes"][0] += terme in t or terme in qu
        for id_metrique in q.get("metriques", []):
            compte["metriques"][1] += 1
            compte["metriques"][0] += id_metrique in t or id_metrique in qu
    return {
        **{f"rappel_{nom}": rappel(*c) for nom, c in compte.items()},
        "tete_caracteres": len(tetes[0]),
        "tete_tokens": tokens_approches(tetes[0]),
        "queue_caracteres": max(len(corps_de_queue(qu)) for qu in queues),
        "queue_tokens": max(tokens_approches(qu) for qu in queues),
        "tete_stable": len(set(tetes)) == 1,
        "questions": len(liste),
    }


def chronometrer(racine: Path, id_projet: str, liste: Sequence[dict[str, Any]]) -> dict[str, float]:
    """Temps de construction de la tête, de la queue et d'une requête de référence (ses
    contrôles de la spec 28 compris), en millisecondes. Une mesure, jamais un seuil."""
    debut = time.perf_counter()
    tete(racine, id_projet)
    tete_ms = (time.perf_counter() - debut) * 1000
    debut = time.perf_counter()
    queue(racine, id_projet, liste[0]["question"])
    queue_ms = (time.perf_counter() - debut) * 1000
    debut = time.perf_counter()
    resultat = requetes.interroger(
        racine, id_projet, liste[0]["sql"], "banc-temps", "Requête de référence du banc"
    )
    controles_ms = (time.perf_counter() - debut) * 1000
    assert resultat.ok, resultat.texte
    return {"tete_ms": tete_ms, "queue_ms": queue_ms, "controles_ms": controles_ms}


def lignes_de_reference(racine: Path, id_projet: str, sql: str) -> list[list[str]]:
    """Le tableau d'une requête de référence (en-tête compris), lu dans son analyse."""
    resultat = requetes.interroger(racine, id_projet, sql, "banc-reference", "Référence du banc")
    assert resultat.ok, resultat.texte
    chemin = racine / "projets" / id_projet / "analyses" / "banc-reference.csv"
    with chemin.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))
