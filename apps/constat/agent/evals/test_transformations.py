"""Eval de la spec 77 (transformations et répétition), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5, pour chacune des deux evals. Chaque exemple est un projet
neuf, deux tours : une analyse, puis la demande de support. Le verdict lit la dernière version
publiée (`rejeu.json`, `demande` du modèle, et `support.json`), pas la trajectoire : un appel
refusé ne compte pas. Un échec isolé se relance une fois.

- « Les 5 premières et le reste », sur le CA de 15 villes : une diapositive porte
  `transformation: top_n` et `n: 5`. `n` absent est accepté : la spec en fait le défaut (5).
- « Un graphique par région », sur le CA par mois et par région : une diapositive porte
  `repeter_par` sur la région (`region` ou un alias qui la contient), ou un graphique publié est en `petits_multiples`.

Données : un dossier temporaire (`CONSTAT_DATA_DIR`, posé avant `make_graph()`), une source
écrite ici : 15 villes sans ex aequo, réparties sur quatre régions, 12 mois.
"""

import json
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from constat import config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 4
GLOSSAIRE = (
    "ca : chiffre d'affaires du mois, en euros. region : région de la ville. "
    "Une ligne par ville et par mois."
)
REGIONS = {
    "Auvergne-Rhône-Alpes": ("Lyon", "Grenoble", "Clermont-Ferrand", "Saint-Étienne"),
    "Île-de-France": ("Paris", "Versailles", "Créteil", "Nanterre"),
    "Hauts-de-France": ("Lille", "Amiens", "Roubaix", "Dunkerque"),
    "Occitanie": ("Toulouse", "Montpellier", "Nîmes"),
}

PREMIER_TOUR_VILLES = "Quel est le CA de chaque ville sur l'année ?"
DEMANDES_TOP = [
    "Fais un support sur le CA par ville : montre les 5 premières et le reste.",
    "Dans une présentation, montre les 5 premières villes et le reste regroupé.",
    "Prépare un support du CA par ville avec les 5 premières et le reste.",
    "Je veux un diaporama : les 5 premières villes en CA, et le reste.",
    "Mets le CA par ville dans un support, les 5 premières puis le reste.",
]
PREMIER_TOUR_REGIONS = "Comment évolue le CA mois par mois dans chaque région ?"
DEMANDES_REGION = [
    "Fais-moi un support avec un graphique par région.",
    "Prépare une présentation de l'évolution du CA, un graphique par région.",
    "Dans un support, un graphique par région pour le CA mensuel.",
    "Je veux un diaporama avec un graphique par région du CA mois par mois.",
    "Mets l'évolution du CA dans un support : un graphique par région.",
]
pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def source() -> bytes:
    """12 mois, 15 villes : chaque ville a sa base, toutes distinctes (pas d'ex aequo au rang 5)."""
    lignes = ["mois,ville,region,ca"]
    rang = 0
    for region, villes in REGIONS.items():
        for ville in villes:
            base = 30_000 - 1_700 * rang
            rang += 1
            for mois in range(1, 13):
                lignes.append(f"2026-{mois:02d},{ville},{region},{base + 150 * mois}")
    return ("\n".join(lignes) + "\n").encode("utf-8")


def derniere_version(racine: Path, projet: str) -> Path | None:
    """Le dossier de la dernière version publiée, tous supports confondus."""
    versions = list((racine / "projets" / projet / "supports").glob("*/v*/support.json"))
    if not versions:
        return None
    return max(versions, key=lambda chemin: chemin.stat().st_mtime).parent


def diapositives_demandees(version: Path) -> list[dict[str, Any]]:
    """Les diapositives de la demande publiée (`rejeu.json`), dans l'ordre des sections."""
    rejeu = json.loads((version / "rejeu.json").read_text(encoding="utf-8"))
    return [
        d
        for s in (rejeu.get("demande") or {}).get("sections") or []
        for d in s.get("diapositives") or []
    ]


def compositions_publiees(version: Path) -> list[str]:
    support = json.loads((version / "support.json").read_text(encoding="utf-8"))
    return [
        str(g.get("composition"))
        for d in support.get("diapositives") or []
        for g in d.get("graphiques") or []
    ]


def resume(version: Path | None) -> str:
    """De quoi lire un raté sans rejouer : champs de chaque diapositive et compositions."""
    if version is None:
        return "aucun support publié"
    champs = ("analyse", "transformation", "n", "repeter_par", "composition")
    demandes = [
        {k: d.get(k) for k in champs if d.get(k) is not None}
        for d in diapositives_demandees(version)
    ]
    return f"demande {demandes} ; compositions {compositions_publiees(version)}"


def dialoguer(
    racine: Path, i: int, nom: str, tours: tuple[str, str]
) -> tuple[Path | None, list[Any]]:
    """Projet neuf, deux tours dans un même fil ; rend la dernière version publiée et les messages
    du fil (diagnostic des ratés, spec 80)."""
    graphe = make_graph()
    if graphe.checkpointer is None:
        graphe.checkpointer = InMemorySaver()
    fiche = creer_projet(racine, f"{nom} {i}")
    projet = fiche["id"]
    definir_glossaire(racine, projet, GLOSSAIRE)
    ajouter_source(racine, projet, "ventes.csv", source())
    cfg: RunnableConfig = {"configurable": {"thread_id": f"{nom}-{i}"}}
    for texte in tours:
        graphe.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet}, cfg)
    messages = graphe.get_state(cfg).values.get("messages") or []
    return derniere_version(racine, projet), list(messages)


def top_5(version: Path | None) -> bool:
    if version is None:
        return False
    return any(
        d.get("transformation") == "top_n" and d.get("n") in (5, None)
        for d in diapositives_demandees(version)
    )


def colonne_de_region(colonne: object) -> bool:
    """`region`, ou un alias du SQL du modèle (`Région`, `region_nom`) ; jamais `ville`."""
    forme = unicodedata.normalize("NFKD", str(colonne or "")).encode("ascii", "ignore").decode()
    return "region" in forme.lower()


def un_graphique_par_region(version: Path | None) -> bool:
    if version is None:
        return False
    repete = any(colonne_de_region(d.get("repeter_par")) for d in diapositives_demandees(version))
    return repete or "petits_multiples" in compositions_publiees(version)


def test_les_5_premieres_et_le_reste_donnent_un_top_n_de_5_publie(
    racine: Path, trajectoire: Callable[[Any], str]
):
    rates = []
    for i, demande in enumerate(DEMANDES_TOP):
        version, messages = dialoguer(racine, i, "top", (PREMIER_TOUR_VILLES, demande))
        if not top_5(version):
            rates.append(f"{demande!r} : {resume(version)}\n{trajectoire(messages)}")
    reussis = len(DEMANDES_TOP) - len(rates)
    print(f"top_n : {reussis}/5")
    assert reussis >= SEUIL, f"{reussis}/5 (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


def test_un_graphique_par_region_repete_la_diapositive_ou_publie_des_petits_multiples(
    racine: Path, trajectoire: Callable[[Any], str]
):
    rates = []
    for i, demande in enumerate(DEMANDES_REGION):
        version, messages = dialoguer(racine, i, "region", (PREMIER_TOUR_REGIONS, demande))
        if not un_graphique_par_region(version):
            rates.append(f"{demande!r} : {resume(version)}\n{trajectoire(messages)}")
    reussis = len(DEMANDES_REGION) - len(rates)
    print(f"un graphique par région : {reussis}/5")
    assert reussis >= SEUIL, f"{reussis}/5 (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)
