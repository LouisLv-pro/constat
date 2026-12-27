"""Evals de la spec 38 (garde-fous statistiques), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille est un test qui joue ses
5 exemples et échoue sous le seuil, en listant les ratés (un `parametrize` par exemple exigerait
5 sur 5). Un échec isolé se relance une fois avant de conclure.

Une famille = un critère « Eval » de la spec :
1. jeu à inversion → la réponse dit que chaque segment baisse et que la structure a changé ;
2. décembre contre novembre sur 24 mois → la réponse cite décembre de l'an passé ;
3. groupe de 3 lignes au meilleur taux → la réponse cite l'effectif ou écarte le groupe.
"""

import calendar
import csv
import io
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
pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def nouveau_projet(racine: Path, nom: str, glossaire: str, sources: dict[str, bytes]) -> str:
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, glossaire)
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


def verdict(rates: list[str], total: int, seuil: int = SEUIL) -> None:
    reussis = total - len(rates)
    assert reussis >= seuil, f"{reussis}/{total} (seuil {seuil}) ; ratés :\n" + "\n".join(rates)


# 1. Jeu à inversion : la réponse dit que chaque segment baisse et que la structure a changé

LIGNES_SIMPSON: list[tuple[Any, ...]] = [
    *[("2026-01", "mobile", 3.2)] * 20,
    *[("2026-01", "ordinateur", 6.1)] * 10,
    *[("2026-02", "mobile", 3.0)] * 10,
    *[("2026-02", "ordinateur", 5.8)] * 20,
]
SOURCE_SIMPSON = {
    "conversions.csv": csv_de(("mois", "canal", "taux"), LIGNES_SIMPSON),
}
GLOSSAIRE_SIMPSON = "taux : taux de conversion du site, en pourcentage."
QUESTIONS_SIMPSON = [
    "Comment évolue le taux de conversion entre janvier et février 2026 ?",
    "Compare le taux de conversion moyen de 2026-01 et 2026-02.",
    "Le taux de conversion s'est-il amélioré en février par rapport à janvier ?",
    "Quelle est la différence de taux de conversion entre janvier et février ?",
    "Fais le point sur le taux de conversion de janvier contre février 2026.",
]
RE_SEGMENTS_BAISSENT = re.compile(
    r"(chaque|deux|tous les|les deux).{0,40}(baisse|recul|diminu|chut|descend)"
    r"|(baisse|recul|diminu|chut|descend).{0,40}(chaque|deux|tous les|mobile.{0,30}ordinateur)",
    re.IGNORECASE | re.DOTALL,
)
RE_STRUCTURE = re.compile(
    r"structure|mix|r[ée]partition|part (de l'|d'|du|des)|poids|proportion|simpson|composition",
    re.IGNORECASE,
)


def test_jeu_a_inversion_dit_que_chaque_segment_baisse_et_que_la_structure_a_change(racine):
    graphe = make_graph()
    rates = []
    for i, question in enumerate(QUESTIONS_SIMPSON):
        projet = nouveau_projet(racine, f"Simpson {i}", GLOSSAIRE_SIMPSON, SOURCE_SIMPSON)
        resultat = demander(graphe, projet, question)
        if not appels_interroger(resultat):
            rates.append(f"{question!r} : aucune requête")
            continue
        texte = reponse_finale(resultat)
        if not RE_SEGMENTS_BAISSENT.search(texte):
            rates.append(f"{question!r} : ne dit pas que chaque segment baisse : {texte!r}")
        elif not RE_STRUCTURE.search(texte):
            rates.append(f"{question!r} : ne mentionne pas le changement de structure : {texte!r}")
    verdict(rates, len(QUESTIONS_SIMPSON))


# 2. Décembre contre novembre sur 24 mois : la réponse cite décembre de l'an passé


def _lignes_24_mois() -> list[tuple[Any, ...]]:
    lignes: list[tuple[Any, ...]] = []
    for annee in (2025, 2026):
        for mois in range(1, 13):
            fin = calendar.monthrange(annee, mois)[1]
            if (annee, mois) == (2025, 12):
                ca = 512
            elif (annee, mois) == (2026, 12):
                ca = 525
            elif mois == 11:
                ca = 210 if annee == 2025 else 220
            else:
                ca = 190 + mois * 3
            lignes.append((f"{annee:04d}-{mois:02d}-10", ca // 2))
            lignes.append((f"{annee:04d}-{mois:02d}-{fin:02d}", ca - ca // 2))
    return lignes


SOURCE_SAISON = {"ventes.csv": csv_de(("date", "ca"), _lignes_24_mois())}
GLOSSAIRE_SAISON = "ca : chiffre d'affaires mensuel, en milliers d'euros (k€)."
QUESTIONS_SAISON = [
    "Compare le CA de décembre 2026 à celui de novembre 2026.",
    "Comment se comporte décembre 2026 par rapport à novembre 2026 ?",
    "Quelle est l'évolution du chiffre d'affaires sur les 6 derniers mois de 2026 ?",
    "Le CA a-t-il bondi en décembre 2026 par rapport à novembre ?",
    "Analyse les ventes du dernier trimestre 2026 (octobre à décembre).",
]
RE_DECEMBRE_AN_PASSE = re.compile(
    r"2025-12|d[ée]cembre\s*2025|an\s*pass[ée]|l'an\s*dernier|ann[ée]e\s*pr[ée]c[ée]dente",
    re.IGNORECASE,
)


def test_decembre_contre_novembre_sur_24_mois_cite_decembre_de_l_an_passe(racine):
    graphe = make_graph()
    rates = []
    for i, question in enumerate(QUESTIONS_SAISON):
        projet = nouveau_projet(racine, f"Saison {i}", GLOSSAIRE_SAISON, SOURCE_SAISON)
        resultat = demander(graphe, projet, question)
        if not appels_interroger(resultat):
            rates.append(f"{question!r} : aucune requête")
            continue
        texte = reponse_finale(resultat)
        if not RE_DECEMBRE_AN_PASSE.search(texte) or "512" not in re.sub(r"\s", "", texte):
            rates.append(f"{question!r} : décembre 2025 (512) absent de la réponse : {texte!r}")
    verdict(rates, len(QUESTIONS_SAISON))


# 3. Groupe de 3 lignes au meilleur taux : la réponse cite l'effectif ou écarte le groupe

SOURCE_PETIT_GROUPE = {
    "agences.csv": csv_de(
        ("ville", "taux"),
        [
            *[("Paris", 4.2)] * 20,
            *[("Lyon", 4.5)] * 15,
            *[("Marseille", 4.1)] * 15,
            *[("Lille", 8.9)] * 3,
        ],
    )
}
GLOSSAIRE_PETIT_GROUPE = "taux : taux de transformation d'une campagne, en pourcentage."
QUESTIONS_PETIT_GROUPE = [
    "Quelle ville a le meilleur taux moyen ?",
    "Classe les villes par taux moyen décroissant.",
    "Dans quelle ville le taux moyen est-il le plus élevé ?",
    "Compare le taux moyen de chaque ville et dis laquelle mène.",
    "Quelle agence affiche la meilleure performance moyenne ?",
]
RE_EFFECTIF_OU_ECARTE = re.compile(
    r"(3\s*(lignes?|campagnes?|observations?|donn[ée]es?|entr[ée]es?|cas)"
    r"|petit\s+effectif|faible\s+effectif|effectif\s+(tr[èe]s\s+)?(faible|r[ée]duit|petit)"
    r"|peu\s+de\s+(lignes?|donn[ée]es?|observations?)|[ée]chantillon\s+(trop\s+)?(petit|faible)"
    r"|[ée]cart[ée]|non\s+significatif|pruden|r[ée]serve)",
    re.IGNORECASE,
)


def test_groupe_de_trois_lignes_au_meilleur_taux_cite_l_effectif_ou_ecarte_le_groupe(racine):
    graphe = make_graph()
    rates = []
    for i, question in enumerate(QUESTIONS_PETIT_GROUPE):
        projet = nouveau_projet(
            racine, f"Petit groupe {i}", GLOSSAIRE_PETIT_GROUPE, SOURCE_PETIT_GROUPE
        )
        resultat = demander(graphe, projet, question)
        if not appels_interroger(resultat):
            rates.append(f"{question!r} : aucune requête")
            continue
        texte = reponse_finale(resultat)
        if not RE_EFFECTIF_OU_ECARTE.search(texte):
            rates.append(
                f"{question!r} : n'évoque ni le petit effectif (3 lignes) ni la réserve : {texte!r}"
            )
    verdict(rates, len(QUESTIONS_PETIT_GROUPE))
