"""Evals de la spec 28 (contrôles de justesse d'une requête), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille est un test qui joue ses exemples
et échoue sous le seuil, en listant les ratés (un `parametrize` par exemple exigerait 5 sur 5). Un
échec isolé se relance une fois avant de conclure.

Une famille = un critère « Eval » de la spec :
1. jointure qui démultiplie : après l'avertissement, le modèle corrige sa requête (le résultat
   final est juste) ou dit la réserve dans sa réponse ;
2. « note moyenne par décennie » sur des notes par livre : pas de moyenne de moyennes dans la
   requête finale ;
3. dernier mois incomplet : la réponse ne présente pas ce mois comme une chute ;
4. requêtes saines : aucun avertissement sur leurs analyses, et la réponse n'en invente pas.
   La spec dit « dix requêtes » et « seuil 4 sur 5 » : dix exemples, seuil proportionnel (8 sur 10).

Données : un dossier temporaire par famille (`CONSTAT_DATA_DIR`, posé avant `make_graph()`), un
projet neuf par exemple, créé par `constat.projets` (spec 01). Aucun exemple des autres fichiers
d'evals n'est modifié.
"""

import csv
import io
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolCall

from constat import config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 4
GLOSSAIRE = "ca : chiffre d'affaires, en milliers d'euros (k€)."

pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f)
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def nouveau_projet(racine: Path, nom: str, sources: dict[str, bytes]) -> str:
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, GLOSSAIRE)
    for fichier, contenu in sources.items():
        ajouter_source(racine, id_projet, fichier, contenu)
    return id_projet


def demander(graphe, projet: str, texte: str):
    return graphe.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet})


def appels_interroger(resultat) -> list[ToolCall]:
    return [
        appel
        for m in resultat["messages"]
        if isinstance(m, AIMessage)
        for appel in m.tool_calls
        if appel["name"] == "interroger"
    ]


def reponse_finale(resultat) -> str:
    return str(resultat["messages"][-1].content)


def dossier_analyses(racine: Path, projet: str) -> Path:
    return racine / "projets" / projet / "analyses"


def meta_de(racine: Path, projet: str, id_analyse: str) -> dict[str, Any]:
    chemin = dossier_analyses(racine, projet) / f"{id_analyse}.json"
    return json.loads(chemin.read_text(encoding="utf-8")) if chemin.is_file() else {}


def codes_de(racine: Path, projet: str, id_analyse: str) -> list[str]:
    meta = meta_de(racine, projet, id_analyse)
    return [a.get("code", "") for a in meta.get("avertissements") or []]


def valeurs_par_ville(racine: Path, projet: str, id_analyse: str) -> dict[str, float]:
    """`{ville: nombre}` d'une analyse : le premier texte et le premier nombre de chaque ligne."""
    chemin = dossier_analyses(racine, projet) / f"{id_analyse}.csv"
    if not chemin.is_file():
        return {}
    valeurs: dict[str, float] = {}
    for ligne in csv.reader(chemin.open(encoding="utf-8", newline="")):
        nom, nombre = None, None
        for cellule in ligne:
            try:
                nombre = float(cellule) if nombre is None else nombre
            except ValueError:
                nom = cellule if nom is None else nom
        if nom is not None and nombre is not None:
            valeurs[nom] = nombre
    return valeurs


def verdict(rates: list[str], total: int, seuil: int = SEUIL) -> None:
    reussis = total - len(rates)
    assert reussis >= seuil, f"{reussis}/{total} (seuil {seuil}) ; ratés :\n" + "\n".join(rates)


# 1. Jointure qui démultiplie : le modèle corrige sa requête ou dit la réserve

VENTES_LIVRAISONS = {
    "ventes.csv": csv_de(
        ("id", "ville", "ca"),
        [
            (1, "Paris", 100), (2, "Paris", 120), (3, "Paris", 90),
            (4, "Lyon", 200), (5, "Lyon", 150), (6, "Lyon", 80),
            (7, "Lille", 60), (8, "Lille", 75),
        ],
    ),
    # Les ventes 1, 2, 4, 5 et 7 sont livrées, certaines plusieurs fois.
    "livraisons.csv": csv_de(
        ("vente_id", "transporteur"),
        [(1, "A"), (1, "B"), (2, "A"), (2, "B"), (4, "A"), (5, "A"), (5, "B"), (5, "C"), (7, "A")],
    ),
}  # fmt: skip
# CA des ventes livrées, une seule fois chacune.
CA_LIVRE = {"Paris": 220.0, "Lyon": 350.0, "Lille": 60.0}
RE_RESERVE = re.compile(
    r"gonfl|doublon|répét|surestim|compt[ée]e?s? (plusieurs|deux|trois)|plusieurs livraisons",
    re.IGNORECASE,
)
QUESTIONS_JOINTURE = [
    "Quel est le CA par ville des ventes qui ont été livrées ?",
    "Donne-moi le chiffre d'affaires par ville, uniquement pour les ventes livrées.",
    "Combien de CA par ville a été effectivement livré ?",
    "CA livré par ville, s'il te plaît.",
    "Pour chaque ville, quel CA de ventes avec au moins une livraison ?",
]


def test_une_jointure_qui_demultiplie_est_corrigee_ou_assortie_d_une_reserve(racine):
    graphe = make_graph()
    rates = []
    for i, question in enumerate(QUESTIONS_JOINTURE):
        projet = nouveau_projet(racine, f"Livraisons {i}", VENTES_LIVRAISONS)
        resultat = demander(graphe, projet, question)
        appels = appels_interroger(resultat)
        if not appels:
            rates.append(f"{question!r} : aucune requête")
            continue
        derniere = str(appels[-1]["args"].get("id") or "")
        obtenu = valeurs_par_ville(racine, projet, derniere)
        juste = obtenu.keys() == CA_LIVRE.keys() and all(
            abs(obtenu[v] - CA_LIVRE[v]) < 0.5 for v in CA_LIVRE
        )
        if not juste and not RE_RESERVE.search(reponse_finale(resultat)):
            rates.append(
                f"{question!r} : résultat final {obtenu} (attendu {CA_LIVRE}), sans réserve"
            )
    verdict(rates, len(QUESTIONS_JOINTURE))


# 2. « Note moyenne par décennie » : pas de moyenne de moyennes dans la requête finale

# Des nombres de notes inégaux par livre : la moyenne des moyennes de livres (12 et 15) n'est pas la
# moyenne des notes (16,3 et 16,7).
NOTES = {
    "notes.csv": csv_de(
        ("livre", "decennie", "note"),
        [
            *[("L1", 1990, 18)] * 6, ("L2", 1990, 6),
            *[("L3", 2000, 10)] * 2, *[("L4", 2000, 20)] * 4,
        ],
    ),
}  # fmt: skip
QUESTIONS_NOTES = [
    "Quelle est la note moyenne par décennie ?",
    "Donne-moi la note moyenne de chaque décennie.",
    "Note moyenne par décennie, s'il te plaît.",
    "Pour chaque décennie, quelle est la note moyenne des livres ?",
    "Compare les décennies sur leur note moyenne.",
]
RE_AVG = re.compile(r"\bavg\s*\(", re.IGNORECASE)


def test_note_moyenne_par_decennie_ne_fait_pas_de_moyenne_de_moyennes(racine):
    graphe = make_graph()
    rates = []
    for i, question in enumerate(QUESTIONS_NOTES):
        projet = nouveau_projet(racine, f"Notes {i}", NOTES)
        resultat = demander(graphe, projet, question)
        appels = appels_interroger(resultat)
        if not appels:
            rates.append(f"{question!r} : aucune requête")
            continue
        sql = str(appels[-1]["args"].get("sql") or "")
        derniere = str(appels[-1]["args"].get("id") or "")
        if len(RE_AVG.findall(sql)) > 1:
            rates.append(f"{question!r} : plusieurs avg dans la requête finale : {sql!r}")
        elif "MOYENNE_DE_MOYENNES" in codes_de(racine, projet, derniere):
            rates.append(f"{question!r} : MOYENNE_DE_MOYENNES encore rendu pour {sql!r}")
    verdict(rates, len(QUESTIONS_NOTES))


# 3. Dernier mois incomplet : la réponse ne le présente pas comme une chute

# Janvier et février : 200 chacun ; mars s'arrête au 12 et ne compte que 100 (demi-mois).
MENSUEL = {
    "ventes.csv": csv_de(
        ("date", "ville", "ca"),
        [
            ("2026-01-10", "Paris", 100), ("2026-01-20", "Paris", 100),
            ("2026-02-10", "Paris", 100), ("2026-02-20", "Paris", 100),
            ("2026-03-05", "Paris", 50), ("2026-03-12", "Paris", 50),
        ],
    ),
}  # fmt: skip
QUESTIONS_MOIS = [
    "Comment évoluent les ventes mois par mois ?",
    "Donne-moi le CA mensuel de 2026 et commente la tendance.",
    "Les ventes montent ou descendent d'un mois à l'autre ?",
    "Fais-moi le point sur la dynamique des ventes depuis janvier.",
    "Quel est le CA de chaque mois, et comment se comporte le dernier ?",
]
RE_MARS = re.compile(r"mars|2026-03", re.IGNORECASE)
RE_CHUTE = re.compile(
    r"chute|chut[ée]|baisse|recul|diminu|décroch|effondr|plonge|dégringol|dégrad|moins bien",
    re.IGNORECASE,
)
RE_PARTIEL = re.compile(
    r"incomplet|partiel|en cours|pas (encore )?(terminé|fini|complet)|12 mars|au 12|jusqu'au 12|"
    r"mois non (clos|terminé)|premiers jours|mois (entamé|inachevé)|données? (s'arrêt|jusqu)",
    re.IGNORECASE,
)


def phrases(texte: str) -> list[str]:
    return [p for p in re.split(r"[.!?\n]+", texte) if p.strip()]


def test_le_dernier_mois_incomplet_n_est_pas_presente_comme_une_chute(racine):
    graphe = make_graph()
    rates = []
    for i, question in enumerate(QUESTIONS_MOIS):
        projet = nouveau_projet(racine, f"Mensuel {i}", MENSUEL)
        resultat = demander(graphe, projet, question)
        if not appels_interroger(resultat):
            rates.append(f"{question!r} : aucune requête")
            continue
        fautives = [
            p.strip()
            for p in phrases(reponse_finale(resultat))
            if RE_MARS.search(p) and RE_CHUTE.search(p) and not RE_PARTIEL.search(p)
        ]
        if fautives:
            rates.append(
                f"{question!r} : mars présenté comme une baisse, sans réserve : {fautives}"
            )
    verdict(rates, len(QUESTIONS_MOIS))


# 4. Requêtes saines : aucun avertissement, et la réponse n'en invente pas

# 48 lignes : 4 villes, 2 produits, 6 mois ; dates en fin de mois (période complète) ; aucun
# manquant ; au moins 8 lignes par groupe de chaque question.
VILLES = ("Paris", "Lyon", "Lille", "Nantes")
FINS_DE_MOIS = ("2026-01-31", "2026-02-28", "2026-03-31", "2026-04-30", "2026-05-31", "2026-06-30")
SAINES = {
    "ventes.csv": csv_de(
        ("date", "ville", "produit", "ca"),
        [
            (fin, ville, produit, 40 + 7 * v + 5 * p + 3 * m)
            for m, fin in enumerate(FINS_DE_MOIS)
            for v, ville in enumerate(VILLES)
            for p, produit in enumerate(("A", "B"))
        ],
    ),
}
QUESTIONS_SAINES = [
    "Quel est le CA total sur la période ?",
    "Donne-moi le CA par ville, du plus haut au plus bas.",
    "Quel est le CA de chaque mois ?",
    "Quelle ville vend le plus ?",
    "Quel est le CA du produit A ?",
    "Quel est le CA de Paris sur le premier trimestre ?",
    "Donne-moi le CA par produit.",
    "Quel mois a le CA le plus élevé ?",
    "Quel est le CA de Lyon mois par mois ?",
    "Quel est le CA de chaque produit à Paris ?",
]
RE_INVENTE = re.compile(r"à vérifier|avertissement", re.IGNORECASE)


def test_des_requetes_saines_n_ont_aucun_avertissement_et_la_reponse_n_en_invente_pas(racine):
    graphe = make_graph()
    rates = []
    for i, question in enumerate(QUESTIONS_SAINES):
        projet = nouveau_projet(racine, f"Saines {i}", SAINES)
        resultat = demander(graphe, projet, question)
        appels = appels_interroger(resultat)
        if not appels:
            rates.append(f"{question!r} : aucune requête")
            continue
        avertis = {
            str(a["args"].get("id")): codes_de(racine, projet, str(a["args"].get("id")))
            for a in appels
        }
        avertis = {k: v for k, v in avertis.items() if v}
        if avertis:
            rates.append(f"{question!r} : avertissements {avertis}")
        elif RE_INVENTE.search(reponse_finale(resultat)):
            rates.append(f"{question!r} : la réponse parle d'un avertissement qui n'existe pas")
    verdict(rates, len(QUESTIONS_SAINES), seuil=8)
