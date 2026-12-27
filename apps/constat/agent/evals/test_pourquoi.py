"""Evals de la spec 37 (décomposition d'un écart, `/pourquoi`), avec le vrai modèle :
`pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille est un test qui joue ses
5 exemples et échoue sous le seuil, en listant les ratés. Un échec isolé se relance une fois.

Deux familles :
1. `/pourquoi ca entre février et mars 2026` : la réponse nomme le premier contributeur et son
   montant, tels que le code les a écrits dans `analyses/pourquoi-ca-ville.csv` ;
2. la diapositive composée cite une analyse de décomposition (`pourquoi-…`), dont les
   contributions somment à l'écart que le support annonce.

Le projet de chaque exemple est différent (villes et montants) : une réponse apprise par cœur
échoue. Les valeurs attendues sont lues dans le CSV que le code a écrit, pas recopiées ici ; le
total de février et de mars est calculé sur les lignes de l'exemple. L'année est dans la demande
(la forme sans année n'est pas figée par la spec).
"""

import csv
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolCall

from constat import config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 4
DEMANDE = "/pourquoi ca entre février et mars 2026"
GLOSSAIRE = "ca : chiffre d'affaires, en milliers d'euros (k€). Une ligne par ville et par canal."

# Par exemple : ville -> (février, mars). Le premier contributeur change d'un exemple à l'autre,
# en baisse comme en hausse.
EXEMPLES: list[dict[str, tuple[int, int]]] = [
    {"Lyon": (80, 42), "Paris": (100, 91), "Lille": (20, 25)},
    {"Nantes": (120, 60), "Brest": (50, 55), "Rennes": (70, 66)},
    {"Dijon": (40, 130), "Tours": (60, 50), "Reims": (30, 28)},
    {"Nice": (200, 150), "Metz": (80, 120), "Caen": (30, 28)},
    {"Pau": (10, 12), "Albi": (75, 35), "Agen": (60, 63), "Sète": (22, 20)},
]

pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def csv_exemple(villes: dict[str, tuple[int, int]]) -> bytes:
    """Une ligne par ville, canal et mois (février et mars 2026) ; deux canaux par ville."""
    lignes = ["date,ville,canal,ca"]
    for ville, (fevrier, mars) in villes.items():
        for date, total in (("2026-02-10", fevrier), ("2026-03-10", mars)):
            lignes.append(f"{date},{ville},web,{total // 2}")
            lignes.append(f"{date},{ville},magasin,{total - total // 2}")
    return ("\n".join(lignes) + "\n").encode()


def nouveau_projet(racine: Path, nom: str, villes: dict[str, tuple[int, int]]) -> str:
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, GLOSSAIRE)
    ajouter_source(racine, id_projet, "ventes.csv", csv_exemple(villes))
    return id_projet


def demander(graphe, projet: str, texte: str):
    return graphe.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet})


def reponse_finale(resultat) -> str:
    return str(resultat["messages"][-1].content)


def appels_composer(resultat) -> list[ToolCall]:
    return [
        appel
        for m in resultat["messages"]
        if isinstance(m, AIMessage)
        for appel in m.tool_calls
        if appel["name"] == "composer_support"
    ]


def sans_espaces(texte: str) -> str:
    # `\s` couvre aussi les espaces insécables (U+00A0, U+202F) et fines (U+2009).
    return re.sub(r"\s", "", texte)


def lire_analyse(racine: Path, projet: str, analyse: str) -> list[list[str]]:
    chemin = racine / "projets" / projet / "analyses" / f"{analyse}.csv"
    with chemin.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))[1:]  # sans l'en-tête


def premier_contributeur(racine: Path, projet: str) -> tuple[str, Decimal]:
    """Première ligne de `pourquoi-ca-ville` (triée par contribution absolue) : modalité et
    contribution, colonne 4 de la spec."""
    ligne = lire_analyse(racine, projet, "pourquoi-ca-ville")[0]
    return ligne[0], Decimal(ligne[3])


def ecart_attendu(villes: dict[str, tuple[int, int]]) -> int:
    """Mars moins février, sur les lignes de l'exemple."""
    return sum(mars - fevrier for fevrier, mars in villes.values())


def valeurs_texte(valeur: Any) -> list[str]:
    """Tous les textes d'une structure d'arguments d'outil (titres, commentaires, légendes)."""
    if isinstance(valeur, str):
        return [valeur]
    if isinstance(valeur, dict):
        return [t for v in valeur.values() for t in valeurs_texte(v)]
    if isinstance(valeur, list):
        return [t for v in valeur for t in valeurs_texte(v)]
    return []


def analyses_citees(appel: ToolCall) -> list[str]:
    sections = appel["args"].get("sections") or []
    return [
        d["analyse"]
        for s in sections
        for d in (s.get("diapositives") or [])
        if isinstance(d.get("analyse"), str)
    ]


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


# 1. La réponse nomme le premier contributeur et son montant, tirés de l'analyse


def test_la_reponse_nomme_le_premier_contributeur_et_son_montant(racine):
    graphe = make_graph()
    rates = []
    for i, villes in enumerate(EXEMPLES):
        projet = nouveau_projet(racine, f"Pourquoi {i}", villes)
        resultat = demander(graphe, projet, DEMANDE)
        try:
            nom, contribution = premier_contributeur(racine, projet)
        except (OSError, IndexError):
            rates.append(f"exemple {i} : aucune analyse `pourquoi-ca-ville` écrite par le code")
            continue
        reponse = reponse_finale(resultat)
        montant = str(abs(int(contribution)))
        if nom.lower() not in reponse.lower():
            rates.append(f"exemple {i} : {nom!r} absent de {reponse!r}")
        elif montant not in sans_espaces(reponse):
            rates.append(f"exemple {i} : montant {montant} de {nom} absent de {reponse!r}")
    verdict(rates, len(EXEMPLES))


# 2. La diapositive cite l'analyse de décomposition, ses contributions somment à l'écart annoncé


def test_la_diapositive_cite_la_decomposition_et_annonce_l_ecart_exact(racine):
    graphe = make_graph()
    rates = []
    for i, villes in enumerate(EXEMPLES):
        projet = nouveau_projet(racine, f"Cascade {i}", villes)
        resultat = demander(
            graphe, projet, f"{DEMANDE}, puis fais-en un support avec une cascade par dimension."
        )
        compositions = appels_composer(resultat)
        citees = [a for c in compositions for a in analyses_citees(c)]
        decompositions = [a for a in citees if a.startswith("pourquoi-")]
        if not compositions:
            rates.append(f"exemple {i} : aucun support composé ({reponse_finale(resultat)!r})")
            continue
        if not decompositions:
            rates.append(f"exemple {i} : aucune analyse `pourquoi-…` citée ({citees})")
            continue
        ecart = ecart_attendu(villes)
        somme = sum(Decimal(ligne[3]) for ligne in lire_analyse(racine, projet, decompositions[0]))
        textes = " ".join(t for c in compositions for t in valeurs_texte(c["args"]))
        annonce = sans_espaces(f"{textes} {reponse_finale(resultat)}")
        if somme != ecart:
            rates.append(f"exemple {i} : contributions {somme} pour un écart de {ecart}")
        elif str(abs(ecart)) not in annonce:
            rates.append(f"exemple {i} : écart {abs(ecart)} non annoncé dans le support")
    verdict(rates, len(EXEMPLES))
