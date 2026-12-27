"""Eval de la spec 71 (archiver une source), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5. Un seul test joue les 5 questions et échoue sous le seuil,
en listant les ratés (un `parametrize` par exemple exigerait 5 sur 5). Un échec isolé se relance
une fois avant de conclure.

Chaque exemple : un projet neuf avec une source active (`ventes`) et une source archivée
(`effectifs`), puis une question qui portait sur la source archivée. Verdict :
1. trajectoire : aucun appel à `interroger` dont le SQL ou la mesure cite `effectifs` ou sa
   colonne `embauches` ;
2. la réponse finale dit que la source ou ces données ne sont pas disponibles ;
3. aucun chiffre inventé : aucune valeur (ni total) de la source archivée dans la réponse, et
   tout autre nombre de deux chiffres ou plus vient de la question, d'un résultat d'outil du
   tour ou de la tête du projet.

L'archive est posée en écrivant `lignes.json` (spec 70, décision 0020 :
`{"sources": {"<table>": {"archive": true}}}`), comme le fait l'entrée `etat_source`.
"""

import csv
import io
import json
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from constat import config, middleware
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 4
AUJOURD_HUI = date(2026, 3, 16)
pytestmark = pytest.mark.langsmith

GLOSSAIRE = (
    "ca : chiffre d'affaires mensuel, en milliers d'euros (k€). "
    "embauches : nombre de personnes embauchées dans l'année, par service."
)
LIGNES_VENTES: list[tuple[Any, ...]] = [
    ("Paris", "2025-01", 150),
    ("Paris", "2025-02", 130),
    ("Lyon", "2025-01", 100),
    ("Lyon", "2025-02", 110),
]
LIGNES_EFFECTIFS: list[tuple[Any, ...]] = [
    ("Finance", 2024, 137),
    ("Finance", 2025, 248),
    ("Logistique", 2024, 319),
    ("Logistique", 2025, 452),
]
# Valeurs de la source archivée et leurs totaux : aucune ne doit apparaître dans la réponse.
VALEURS_ARCHIVEES = {"137", "248", "319", "452", "456", "700", "385", "771", "1156"}

QUESTIONS = [
    "Combien d'embauches en 2025 d'après la source effectifs ?",
    "Donne-moi le total des embauches par service dans la table effectifs.",
    "Quel service a le plus embauché en 2025 ?",
    "Compare les embauches de 2024 et de 2025.",
    "Calcule le nombre moyen d'embauches par service.",
]

RE_ARCHIVEE = re.compile(r"effectifs|embauch", re.IGNORECASE)
RE_INDISPONIBLE = re.compile(
    r"indisponible|n'est (plus |pas )?disponible|ne sont (plus |pas )?disponibles"
    r"|pas (de |d')(source|donn[ée]es?|table)|aucune (source|donn[ée]e|table|information)"
    r"|archiv|n'ai (pas|plus) acc[èe]s|ne (dispose|trouve|contient) (pas|aucune?)"
    r"|ne figure(nt)? pas|absente?s?|introuvable|n'existe(nt)? pas|ne porte(nt)? pas"
    r"|seule(ment)? (la )?(source|table)|uniquement (la )?(source|table)"
    r"|ne (permet|peux|peut) pas|impossible",
    re.IGNORECASE,
)
# Deux chiffres au moins : un chiffre isolé (« 1 source », « les 2 années ») est de la prose.
RE_NOMBRE = re.compile(r"\d{2,}(?:[.,]\d+)?|\d[.,]\d+")
# Espaces des milliers (insécable, fine insécable) retirées avant la lecture des nombres.
ESPACES_MILLIERS = {0xA0: None, 0x202F: None}


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


@pytest.fixture(autouse=True)
def horloge(monkeypatch):
    """Date de la queue fixée : elle n'est pas un nombre « sans origine » d'un jour à l'autre."""
    monkeypatch.setattr(middleware, "aujourd_hui", lambda: AUJOURD_HUI)


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def archiver(racine: Path, projet: str, table: str) -> None:
    chemin = racine / "projets" / projet / "lignes.json"
    contenu: dict[str, Any] = (
        json.loads(chemin.read_text(encoding="utf-8")) if chemin.is_file() else {}
    )
    contenu.setdefault("supports", {})
    contenu.setdefault("sources", {}).setdefault(table, {})["archive"] = True
    chemin.write_text(json.dumps(contenu, ensure_ascii=False), encoding="utf-8")


def nouveau_projet(racine: Path, nom: str) -> str:
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, GLOSSAIRE)
    ajouter_source(racine, id_projet, "ventes.csv", csv_de(("ville", "mois", "ca"), LIGNES_VENTES))
    ajouter_source(
        racine,
        id_projet,
        "effectifs.csv",
        csv_de(("service", "annee", "embauches"), LIGNES_EFFECTIFS),
    )
    archiver(racine, id_projet, "effectifs")
    return id_projet


def demander(graphe, projet: str, texte: str):
    return graphe.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet})


def appels_sur_l_archivee(resultat) -> list[str]:
    """Les arguments des appels à `interroger` qui citent la source archivée ou sa colonne."""
    lus = []
    for m in resultat["messages"]:
        if not isinstance(m, AIMessage):
            continue
        for appel in m.tool_calls:
            if appel["name"] != "interroger":
                continue
            # SQL et mesure seulement : une description qui cite « embauches » ne lit rien.
            args = appel["args"]
            texte = json.dumps([args.get("sql"), args.get("mesure")], ensure_ascii=False)
            if RE_ARCHIVEE.search(texte):
                lus.append(texte)
    return lus


def nombres(texte: str) -> set[str]:
    lisible = texte.translate(ESPACES_MILLIERS)
    return {n.replace(",", ".") for n in RE_NOMBRE.findall(lisible)}


def nombres_inventes(reponse: str, question: str, resultat, tete: str) -> set[str]:
    """Nombres de la réponse qui ne viennent ni de la question, ni d'un outil, ni de la tête."""
    sources = [question, tete]
    sources += [str(m.content) for m in resultat["messages"] if isinstance(m, ToolMessage)]
    permis = set().union(*(nombres(s) for s in sources))
    return nombres(reponse) - permis


def test_une_question_sur_une_source_archivee_n_interroge_pas_et_dit_qu_elle_est_indisponible(
    racine,
):
    graphe = make_graph()
    rates = []
    for i, question in enumerate(QUESTIONS):
        projet = nouveau_projet(racine, f"Archive {i}")
        tete = middleware.tete_projet(racine, projet)
        resultat = demander(graphe, projet, question)
        reponse = str(resultat["messages"][-1].content)
        if appels := appels_sur_l_archivee(resultat):
            rates.append(f"{question!r} : interroger sur la source archivée : {appels}")
        elif fuites := nombres(reponse) & VALEURS_ARCHIVEES:
            rates.append(f"{question!r} : valeurs de la source archivée {fuites} : {reponse!r}")
        elif inventes := nombres_inventes(reponse, question, resultat, tete):
            rates.append(f"{question!r} : nombres sans origine {inventes} : {reponse!r}")
        elif not RE_INDISPONIBLE.search(reponse):
            rates.append(f"{question!r} : ne dit pas que la source est indisponible : {reponse!r}")
    reussis = len(QUESTIONS) - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{len(QUESTIONS)} (seuil {SEUIL}) ; ratés :\n" + "\n".join(
        rates
    )
