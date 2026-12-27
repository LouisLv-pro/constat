"""Tests du module `supports` : preuve des chiffres d'un support, provenance, publication.

Groupe de garde : chaque test est repris tel quel de l'ancienne suite (mêmes entrées, mêmes
assertions), seuls quelques cas paramétrés de même empreinte d'arcs sont retirés. Les aides de
chaque ancien fichier sont recopiées en tête, une seule fois : une aide identique à une autre est
écrite sous le premier nom rencontré, une aide de même nom mais de contenu différent porte le
suffixe de son fichier d'origine (`ProjetS29`, `SUPPORT_S52`, `p_s30`).
"""

import base64
import copy
import csv
import importlib
import importlib.metadata
import io
import json
import os
import shutil
import stat
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import duckdb
import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.messages.ai import UsageMetadata
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_typesafe import ChoiceAnswer, ClassifierResponse
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from pydantic import Field

from constat import (
    automatisations,
    certifiees,
    config,
    connaissances,
    contrats,
    decisions,
    decomposition,
    evenements,
    metriques,
    middleware,
    projets,
    relations,
    requetes,
    supports,
)
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet
from constat.requetes import interroger
from constat.resultat import Resultat
from constat.state import EtatConstat
from constat.supports import composer
from constat.tools import creer_outils
from constat.traces import masquer

# --- Aides reprises de test_automatisations.py ----------------------------------------


ID_PROJET = "ventes"

SUPPORT = "bilan-mensuel"

LIGNES: list[tuple[str, str, int]] = [
    ("Paris", "2026-01", 150),
    ("Paris", "2026-02", 130),
    ("Paris", "2026-03", 140),
    ("Lyon", "2026-01", 100),
    ("Lyon", "2026-02", 110),
    ("Lyon", "2026-03", 100),
    ("Lille", "2026-01", 60),
    ("Lille", "2026-02", 50),
    ("Lille", "2026-03", 70),
]

LYON_PLUS_30 = [(v, m, c + 30 if v == "Lyon" else c) for v, m, c in LIGNES]

PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"

PAR_MOIS = "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois ORDER BY mois"

LILLE = "SELECT mois, sum(ca) AS ca FROM ventes WHERE ville = 'Lille' GROUP BY mois ORDER BY mois"

ANALYSES = {
    "ventes-par-ville": (PAR_VILLE, "CA par ville, en k€"),
    "ca-mensuel": (PAR_MOIS, "CA par mois, en k€"),
    "ca-lille": (LILLE, "CA de Lille par mois, en k€"),
}

# Analyse calculée mais citée par aucune diapositive : son SQL n'entre pas dans `rejeu.json`.
NON_CITEE = ("villes", "SELECT DISTINCT ville FROM ventes ORDER BY ville", "Liste des villes")

TITRE_LYON = "sections[0].diapositives[0].titre"

# Textes sans nombre (hors années) : ils se vérifient quelles que soient les données.
DEMANDE: dict[str, Any] = {
    "titre": "Bilan mensuel",
    "sous_titre": "Premier trimestre 2026",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ventes-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris reste devant.",
                },
                {
                    "analyse": "ca-mensuel",
                    "titre": "Le CA reste stable",
                    "sous_titre": "CA mensuel en k€",
                    "polarite": "HIGHER_IS_BETTER",
                },
                {
                    "analyse": "ca-lille",
                    "titre": "Lille se maintient",
                    "sous_titre": "CA mensuel en k€",
                    "polarite": "HIGHER_IS_BETTER",
                },
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}


def demande_avec_titre_lyon(titre: str) -> dict[str, Any]:
    d = copy.deepcopy(DEMANDE)
    d["sections"][0]["diapositives"][0]["titre"] = titre
    return d


def csv_de(
    lignes: Sequence[Sequence[Any]], entete: Sequence[str] = ("ville", "mois", "ca")
) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f)
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


@pytest.fixture
def automatisations_automatisations() -> ModuleType:
    # Import différé : le module n'existe pas encore, seuls les tests qui l'utilisent échouent.
    return importlib.import_module("constat.automatisations")


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


class Projet:
    """Un projet `ventes` construit par l'interface publique, dans `racine`."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Ventes")["id"]
        assert self.id == ID_PROJET

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    @property
    def analyses(self) -> Path:
        return self.dossier / "analyses"

    def version(self, n: int, support: str = SUPPORT) -> Path:
        return self.dossier / "supports" / support / f"v{n}"

    def versions(self, support: str = SUPPORT) -> list[str]:
        dossier = self.dossier / "supports" / support
        return sorted(p.name for p in dossier.glob("v*")) if dossier.exists() else []

    def deposer(
        self, lignes: Sequence[Sequence[Any]], entete: Sequence[str] = ("ville", "mois", "ca")
    ):
        return projets.ajouter_source(self.racine, self.id, "ventes.csv", csv_de(lignes, entete))

    def interroger(self, *ids: str) -> None:
        for id_analyse in ids or tuple(ANALYSES):
            sql, description = ANALYSES[id_analyse]
            resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
            assert resultat.ok, resultat.texte

    def publier(self, demande: dict[str, Any] | None = None) -> dict[str, Any]:
        resultat = supports.composer(self.racine, self.id, demande or DEMANDE)
        assert resultat.ok, resultat.texte
        assert resultat.fiche is not None
        return resultat.fiche

    def rejeu(self, n: int, support: str = SUPPORT) -> dict[str, Any]:
        return json.loads((self.version(n, support) / "rejeu.json").read_text(encoding="utf-8"))

    def fiche(self, n: int, support: str = SUPPORT) -> dict[str, Any]:
        return json.loads((self.version(n, support) / "fiche.json").read_text(encoding="utf-8"))

    def resolu(self, n: int, support: str = SUPPORT) -> dict[str, Any]:
        """`support.json` de la version (spec 55)."""
        return json.loads((self.version(n, support) / "support.json").read_text(encoding="utf-8"))

    def preuve(self, n: int, rang: int = 0) -> dict[str, Any]:
        """La `rang`-ième diapositive de preuve de `support.json`."""
        return [d for d in self.resolu(n)["diapositives"] if d["gabarit"] == "preuve"][rang]

    def donnees(self, n: int, id_analyse: str, support: str = SUPPORT) -> list[dict[str, str]]:
        chemin = self.version(n, support) / "donnees" / f"{id_analyse}.csv"
        return list(csv.DictReader(io.StringIO(chemin.read_text(encoding="utf-8"))))

    def analyse(self, id_analyse: str) -> list[dict[str, str]]:
        texte = (self.analyses / f"{id_analyse}.csv").read_text(encoding="utf-8")
        return list(csv.DictReader(io.StringIO(texte)))

    def octets_analyses(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in sorted(self.analyses.iterdir()) if p.is_file()}


@pytest.fixture
def projet_automatisations(racine: Path) -> Projet:
    """Projet `ventes` : source déposée et trois analyses calculées, aucun support."""
    p = Projet(racine)
    p.deposer(LIGNES)
    p.interroger()
    return p


@pytest.fixture
def publie(projet_automatisations: Projet) -> Projet:
    """Le projet avec `bilan-mensuel` v1 publié par `composer`."""
    projet_automatisations.publier()
    return projet_automatisations


@pytest.fixture
def automatise(publie: Projet, automatisations_automatisations: ModuleType) -> Projet:
    """`bilan-mensuel` v1 publié et sauvegardé en automatisation `bilan-mensuel`."""
    automatisations_automatisations.creer(
        publie.racine, publie.id, SUPPORT, version=1, titre="Bilan mensuel"
    )
    return publie


def par_ville(lignes: list[dict[str, str]]) -> dict[str, str]:
    return {ligne["ville"]: ligne["ca"] for ligne in lignes}


def texte_de(valeur: Any) -> str:
    return valeur if isinstance(valeur, str) else json.dumps(valeur, ensure_ascii=False)


def colonnes_attendues(sources: Any) -> dict[str, list[dict[str, Any]]]:
    """`sources` de `rejeu.json`, ramené à `{table: [{nom, type}]}`.

    La spec ne fixe pas la forme du conteneur : un dict par table, ou une liste de
    `{table, colonnes}`, sont acceptés tous deux.
    """
    if isinstance(sources, dict):
        return {table: list(colonnes) for table, colonnes in sources.items()}
    return {source["table"]: list(source["colonnes"]) for source in sources}


def nombres_en_texte(nombres: Any) -> list[str]:
    return [str(n) for n in nombres]


@pytest.fixture
def titre_lyon(
    projet_automatisations: Projet, automatisations_automatisations: ModuleType
) -> Projet:
    """v1 titrée « Lyon fait 310 », automatisée, puis source redéposée avec Lyon à 400."""
    projet_automatisations.publier(demande_avec_titre_lyon("Lyon fait 310"))
    automatisations_automatisations.creer(
        projet_automatisations.racine,
        projet_automatisations.id,
        SUPPORT,
        version=1,
        titre="Bilan mensuel",
    )
    projet_automatisations.deposer(LYON_PLUS_30)
    return projet_automatisations


@pytest.fixture
def graphe(racine):
    return importlib.import_module("constat.graphe_projet").build_graphe_projet(racine)


def reussite(sortie: dict):
    assert sortie["ok"] is True, sortie
    assert sortie["erreur"] is None
    return sortie["resultat"]


def echec(sortie: dict) -> str:
    assert sortie["ok"] is False, sortie
    assert isinstance(sortie["erreur"], str)
    assert sortie["erreur"].strip()
    return sortie["erreur"]


def creer_par_le_graphe(graphe, p: Projet, version: int = 1) -> dict:
    return graphe.invoke(
        {
            "action": "creer_automatisation",
            "projet": p.id,
            "support": SUPPORT,
            "version": version,
            "titre": "Bilan mensuel",
        }
    )


# --- Aides reprises de test_correctifs_revue.py ----------------------------------------


AUTOMATISATION = "bilan-mensuel"

MESURE_LYON = "sections[0].diapositives[0].mesure"


def demande_avec(**champs_diapo: str) -> dict[str, Any]:
    """`DEMANDE` dont la première diapositive reçoit `champs_diapo`."""
    d = copy.deepcopy(DEMANDE)
    d["sections"][0]["diapositives"][0].update(champs_diapo)
    return d


def instantane(dossier: Path) -> dict[str, bytes]:
    """Tous les fichiers sous `dossier` (sous-dossiers compris), par chemin relatif."""
    if not dossier.exists():
        return {}
    return {
        str(f.relative_to(dossier)): f.read_bytes()
        for f in sorted(dossier.rglob("*"))
        if f.is_file()
    }


class ProjetCr:
    """Un projet `ventes` construit par l'interface publique, dans `racine`."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Ventes")["id"]
        assert self.id == ID_PROJET

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    @property
    def analyses(self) -> Path:
        return self.dossier / "analyses"

    def version(self, n: int) -> Path:
        return self.dossier / "supports" / SUPPORT / f"v{n}"

    def versions(self) -> list[str]:
        dossier = self.dossier / "supports" / SUPPORT
        return sorted(p.name for p in dossier.glob("v*")) if dossier.exists() else []

    def deposer(self, lignes: Sequence[Sequence[Any]]) -> None:
        projets.ajouter_source(self.racine, self.id, "ventes.csv", csv_de(lignes))

    def interroger(self) -> None:
        for id_analyse, (sql, description) in ANALYSES.items():
            resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
            assert resultat.ok, resultat.texte

    def publier(self, demande: dict[str, Any] | None = None) -> dict[str, Any]:
        resultat = supports.composer(self.racine, self.id, demande or DEMANDE)
        assert resultat.ok, resultat.texte
        assert resultat.fiche is not None
        return resultat.fiche

    def lire(self, n: int, nom: str) -> dict[str, Any]:
        return json.loads((self.version(n) / nom).read_text(encoding="utf-8"))

    def rejeu(self, n: int) -> dict[str, Any]:
        return self.lire(n, "rejeu.json")

    def resolu(self, n: int) -> dict[str, Any]:
        return self.lire(n, "support.json")

    def automatisation(self) -> dict[str, Any]:
        chemin = self.dossier / "automatisations" / f"{AUTOMATISATION}.json"
        return json.loads(chemin.read_text(encoding="utf-8"))

    def automatiser(self, version: int = 1) -> None:
        automatisations.creer(self.racine, self.id, SUPPORT, version=version, titre="Bilan mensuel")

    def rejouer(self, corrections: dict[str, str] | None = None) -> dict[str, Any]:
        return automatisations.rejouer(self.racine, self.id, AUTOMATISATION, corrections)


@pytest.fixture
def projet_cr(racine: Path) -> ProjetCr:
    """Projet `ventes` : source déposée et trois analyses calculées, aucun support."""
    p = ProjetCr(racine)
    p.deposer(LIGNES)
    p.interroger()
    return p


@pytest.fixture
def automatise_cr(projet_cr: ProjetCr) -> ProjetCr:
    """`bilan-mensuel` v1 publié par `composer` et automatisé."""
    projet_cr.publier()
    projet_cr.automatiser()
    return projet_cr


@pytest.fixture
def titre_lyon_cr(projet_cr: ProjetCr) -> ProjetCr:
    """v1 titrée « Lyon fait 310 », automatisée, puis source redéposée avec Lyon à 400."""
    projet_cr.publier(demande_avec(titre="Lyon fait 310"))
    projet_cr.automatiser()
    projet_cr.deposer(LYON_PLUS_30)
    return projet_cr


@pytest.fixture
def mesure_lyon(projet_cr: ProjetCr) -> ProjetCr:
    """v1 dont la mesure de la première diapositive est « Lyon 310 », automatisée, puis source
    redéposée avec Lyon à 400."""
    projet_cr.publier(demande_avec(mesure="Lyon 310"))
    projet_cr.automatiser()
    projet_cr.deposer(LYON_PLUS_30)
    return projet_cr


def _supprimer(meta: Path) -> None:
    meta.unlink()


def _rendre_illisible(meta: Path) -> None:
    meta.write_text("{pas du json", encoding="utf-8")


def _retirer_sql(meta: Path) -> None:
    contenu = json.loads(meta.read_text(encoding="utf-8"))
    assert "sql" in contenu, "précondition : la méta d'une analyse porte son SQL"
    del contenu["sql"]
    meta.write_text(json.dumps(contenu, ensure_ascii=False), encoding="utf-8")


ABIMER_META = pytest.mark.parametrize(
    "abimer",
    [_supprimer, _rendre_illisible, _retirer_sql],
    ids=["meta-absente", "meta-illisible", "meta-sans-sql"],
)


# --- Aides reprises de test_durcissement.py ----------------------------------------


# Même support que `test_supports.py`.
DEMANDE_DURCISSEMENT = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre 2026",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ventes-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€, premier trimestre 2026",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris fait 420, loin devant Lille.",
                },
                {
                    "analyse": "ca-mensuel",
                    "titre": "Le CA reste stable",
                    "sous_titre": "CA mensuel en k€",
                    "polarite": "HIGHER_IS_BETTER",
                },
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}


def demande(**changements: Any) -> dict[str, Any]:
    d = copy.deepcopy(DEMANDE_DURCISSEMENT)
    d.update(changements)
    return d


def diapositive(n: int, **changements: Any) -> dict[str, Any]:
    d = copy.deepcopy(DEMANDE_DURCISSEMENT)
    d["sections"][0]["diapositives"][n].update(changements)
    return d


def section(**changements: Any) -> dict[str, Any]:
    d = copy.deepcopy(DEMANDE_DURCISSEMENT)
    d["sections"][0].update(changements)
    return d


def chemins_de(racine: Path) -> list[str]:
    return sorted({str(racine), str(racine.resolve())})


def sans_chemin(texte: str, racine: Path) -> bool:
    return all(chemin not in texte for chemin in chemins_de(racine))


@pytest.fixture
def analyse_sans_droit(projet_avec_analyses):
    chemin = projet_avec_analyses.analyses / "ventes-par-ville.csv"
    chemin.chmod(0)
    yield projet_avec_analyses
    chemin.chmod(stat.S_IRUSR | stat.S_IWUSR)


def ecrire_version(p, support: str, version: int, titre: str) -> None:
    v = p.supports / support / f"v{version}"
    v.mkdir(parents=True)
    fiche = {
        "support": support,
        "version": version,
        "titre": "Bilan",
        "diapositives": 1,
        "avertissements": [],
    }
    (v / "fiche.json").write_text(json.dumps(fiche), encoding="utf-8")
    resolu = {"format": 1, "titre": titre, "sous_titre": None, "diapositives": []}
    (v / "support.json").write_text(json.dumps(resolu), encoding="utf-8")


# --- Aides reprises de test_edition.py ----------------------------------------


SUPPORT_EDITION = "bilan-des-ventes"

TITRE_DIAPO = "sections[0].diapositives[0].titre"

COMMENTAIRE = "sections[0].diapositives[0].commentaire"


def modifier_textes(*args: Any, **kwargs: Any) -> dict:
    return importlib.import_module("constat.supports").modifier_textes(*args, **kwargs)


def version(projet, n: int) -> Path:
    return projet.supports / SUPPORT_EDITION / f"v{n}"


def html(projet, n: int) -> str:
    """Le texte de `support.json` de la version (spec 55 : il remplace `index.html`)."""
    return (version(projet, n) / "support.json").read_text(encoding="utf-8")


def lire(projet, n: int, nom: str) -> dict:
    return json.loads((version(projet, n) / nom).read_text(encoding="utf-8"))


def nombres_de(fiche: dict, chemin: str) -> str:
    """Les nombres signalés pour `chemin` dans `textes_non_verifies`, en texte ("" si absent)."""
    entrees = [e for e in fiche.get("textes_non_verifies") or [] if e.get("chemin") == chemin]
    return " ".join(str(n) for e in entrees for n in e.get("nombres") or [])


@pytest.fixture
def v1(projet_avec_analyses):
    """Le projet de test avec le support `bilan-des-ventes` publié en version 1."""
    p = projet_avec_analyses
    resultat = composer(p.racine, p.id, copy.deepcopy(DEMANDE_DURCISSEMENT))
    assert resultat.ok is True, resultat.texte
    assert (version(p, 1) / "rejeu.json").is_file(), "composer doit écrire rejeu.json (spec 14)"
    return p


# Sous la limite de 300 caractères de la spec 15, mais refusé par la spec 55 (`TITRE_TROP_LONG`
# au-delà de 140 caractères ; entre 91 et 140, simple avertissement). Aucun chiffre.
TITRE_TROP_LONG = (
    "Paris mène les ventes devant Lyon et Lille sur tout le trimestre, porté par ses grandes "
    "enseignes du centre, tandis que Lille recule nettement faute de nouveaux points de vente"
)


# --- Aides reprises de test_graphe_projet.py ----------------------------------------


@pytest.fixture
def module() -> ModuleType:
    return importlib.import_module("constat.graphe_projet")


@pytest.fixture
def graphe_graphe_projet(module, racine):
    return module.build_graphe_projet(racine)


def ecrire_support(racine: Path, projet: str, support: str, version: int, titre: str) -> None:
    v = racine / "projets" / projet / "supports" / support / f"v{version}"
    v.mkdir(parents=True)
    fiche = {
        "support": support,
        "version": version,
        "titre": "Bilan",
        "diapositives": 1,
        "avertissements": [],
    }
    (v / "fiche.json").write_text(json.dumps(fiche), encoding="utf-8")
    resolu = {"format": 1, "titre": titre, "sous_titre": None, "diapositives": []}
    (v / "support.json").write_text(json.dumps(resolu), encoding="utf-8")


# --- Aides reprises de test_marque.py ----------------------------------------


def support_publie(projet) -> dict:
    """`support.json` de la v1 (spec 55)."""
    v1 = projet.supports / "bilan-des-ventes" / "v1"
    return json.loads((v1 / "support.json").read_text(encoding="utf-8"))


# --- Aides reprises de test_projets.py ----------------------------------------


CSV_SIMPLE = b"ville,ca\nLyon,10\nParis,20\n"


@pytest.fixture
def projets_projets() -> ModuleType:
    return importlib.import_module("constat.projets")


def dossier_projet(racine: Path, id_projet: str) -> Path:
    """Seul endroit où les tests supposent la disposition `<racine>/projets/<id>/`."""
    return racine / "projets" / id_projet


def instantane_projets(dossier: Path) -> dict[str, bytes | None]:
    """Chemins (dossiers compris) et octets de tout ce qui est sous `dossier`."""
    return {
        str(p.relative_to(dossier)): (p.read_bytes() if p.is_file() else None)
        for p in sorted(dossier.rglob("*"))
    }


def ecrire_support_projets(dossier: Path, support: str, version: int, titre: str) -> None:
    v = dossier / "supports" / support / f"v{version}"
    v.mkdir(parents=True)
    fiche = {
        "support": support,
        "version": version,
        "titre": titre,
        "diapositives": 3,
        "avertissements": [],
    }
    (v / "fiche.json").write_text(json.dumps(fiche), encoding="utf-8")
    resolu = {"format": 1, "titre": titre, "sous_titre": None, "diapositives": []}
    (v / "support.json").write_text(json.dumps(resolu), encoding="utf-8")


def lire_support(racine: Path, id_projet: str, support: str, version: int) -> dict:
    """Spec 55 : la lecture d'un support est dans `constat.supports`."""
    return importlib.import_module("constat.supports").lire_support(
        racine, id_projet, support, version
    )


def planter_faux_projet(dossier: Path) -> None:
    """Un projet complet hors de l'emplacement légitime : un code sans validation le lirait."""
    (dossier / "sources").mkdir(parents=True)
    (dossier / "projet.json").write_text(
        json.dumps({"id": "x", "nom": "X", "cree_le": "2026-01-01T00:00:00+00:00"}),
        encoding="utf-8",
    )
    (dossier / "glossaire.md").write_text("secret", encoding="utf-8")
    (dossier / "sources" / "ventes.csv").write_bytes(CSV_SIMPLE)
    (dossier / "sources" / "ventes.profil.json").write_text("{}", encoding="utf-8")
    ecrire_support_projets(dossier, "s", 1, "Secret")


def creer(projets: ModuleType, racine: Path, nom: str = "Ventes") -> str:
    return projets.creer_projet(racine, nom)["id"]


APPELS_PAR_PROJET = {
    "ouvrir_projet": lambda m, r, i: m.ouvrir_projet(r, i),
    "ajouter_source": lambda m, r, i: m.ajouter_source(r, i, "ventes.csv", CSV_SIMPLE),
    "supprimer_source": lambda m, r, i: m.supprimer_source(r, i, "ventes"),
    "definir_glossaire": lambda m, r, i: m.definir_glossaire(r, i, "nouveau"),
    "lire_support": lambda m, r, i: lire_support(r, i, "s", 1),
}


# --- Aides reprises de test_relecture.py ----------------------------------------


# Même support que `test_supports.py`.
DEMANDE_RELECTURE: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre 2026",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ventes-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€, premier trimestre 2026",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris fait 420, loin devant Lille.",
                },
                {
                    "analyse": "ca-mensuel",
                    "titre": "Le CA reste stable",
                    "sous_titre": "CA mensuel en k€",
                    "polarite": "HIGHER_IS_BETTER",
                },
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}

# `marque.json` au format de kit-charts, valide sans avertissement (voir `test_marque.py`).
MARQUE_JSON = {
    "name": "Acme",
    "isDark": False,
    "colors": {
        "primary": "#0B3D91",
        "accent": "#F2A900",
        "text": "#1A1A1A",
        "background": "#FFFFFF",
    },
    "fonts": {"heading": "Montserrat", "body": "Inter"},
}


def chemins_de_relecture(dossier: Path) -> list[str]:
    return sorted({str(dossier), str(dossier.resolve())})


def sans_chemin_relecture(texte: str, *dossiers: Path) -> bool:
    return all(chemin not in texte for d in dossiers for chemin in chemins_de_relecture(d))


def ecrire_marque(projet, marque: dict | None = None) -> Path:
    """Écrit `marque/marque.json` à la main, sans passer par kit-charts."""
    dossier = projet.dossier / "marque"
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / "marque.json"
    chemin.write_text(json.dumps(marque or MARQUE_JSON), encoding="utf-8")
    return chemin


def version_publiee(p, version: int = 1) -> Path:
    return p.supports / "bilan-des-ventes" / f"v{version}"


# --- Aides reprises de test_relecture_lot3_b.py ----------------------------------------


def csv_de_rl3b(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


class ProjetRl3b:
    """Un projet construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path, nom: str = "Ventes") -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, nom)["id"]
        self.support = ""

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, table: str, entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> dict:
        return projets.ajouter_source(
            self.racine, self.id, f"{table}.csv", csv_de_rl3b(entete, lignes)
        )

    def interroger(self, id_analyse: str, sql: str, description: str = "Analyse") -> None:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte

    def certifier(self, id_analyse: str, question: str) -> dict[str, Any]:
        return certifiees.certifier(self.racine, self.id, id_analyse, question)

    def marquer_sensibles(self, table: str, *noms: str) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, table)
        for colonne in contrat["colonnes"]:
            if colonne["nom"] in noms:
                colonne["sensible"] = True
        contrats.definir_contrat(self.racine, self.id, table, contrat)

    def chemin_meta(self, id_analyse: str) -> Path:
        return self.dossier / "analyses" / f"{id_analyse}.json"

    def meta(self, id_analyse: str) -> dict[str, Any]:
        return json.loads(self.chemin_meta(id_analyse).read_text(encoding="utf-8"))

    def csv(self, id_analyse: str) -> bytes:
        return (self.dossier / "analyses" / f"{id_analyse}.csv").read_bytes()

    def composer(self, demande: dict[str, Any]) -> dict[str, Any]:
        resultat = supports.composer(self.racine, self.id, copy.deepcopy(demande))
        assert resultat.ok, resultat.texte
        assert resultat.fiche is not None
        self.support = resultat.fiche["support"]
        return resultat.fiche

    def fiche(self, numero: int = 1) -> dict[str, Any]:
        chemin = self.dossier / "supports" / self.support / f"v{numero}" / "fiche.json"
        return json.loads(chemin.read_text(encoding="utf-8"))

    def graphe(self, **entree: Any) -> dict[str, Any]:
        return build_graphe_projet(self.racine).invoke({"projet": self.id, **entree})  # type: ignore[arg-type]


VENTES = [
    ("Paris", "2026-01", 150),
    ("Paris", "2026-02", 130),
    ("Lyon", "2026-01", 100),
    ("Lyon", "2026-02", 110),
    ("Lille", "2026-01", 60),
    ("Lille", "2026-02", 50),
]

CA_PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"


@pytest.fixture
def ventes(tmp_path: Path) -> ProjetRl3b:
    p = ProjetRl3b(tmp_path / "donnees")
    p.deposer("ventes", ("ville", "mois", "ca"), VENTES)
    return p


MARQUE_I2 = "marqueur-i2"

DEMANDE_UNE_DIAPO: dict[str, Any] = {
    "titre": "Ventes par ville",
    "sections": [
        {
            "titre": "Villes",
            "diapositives": [
                {
                    "analyse": "ca-par-ville",
                    "titre": "Paris mène",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                }
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}

ENTETE_CROISSANCE = ("ville", "evolution_pct")

SQL_EVOLUTION = "SELECT ville, evolution_pct FROM croissance ORDER BY ville"

EVOLUTION = "evolution-par-ville"


def demande_croissance(titre: str, commentaire: str, conclusion: str = "Agir.") -> dict[str, Any]:
    return {
        "titre": titre,
        "sections": [
            {
                "titre": "Villes",
                "diapositives": [
                    {
                        "analyse": EVOLUTION,
                        "titre": "Lyon se distingue",
                        "sous_titre": "Évolution en %",
                        "polarite": "HIGHER_IS_BETTER",
                        "commentaire": commentaire,
                    }
                ],
            }
        ],
        "conclusion": [conclusion],
    }


ENTETE_PRIME = ("ville", "evolution_pct", "prime")

# Nice, hors de l'analyse, garde 0,12 parmi les valeurs sensibles du moment après le redépôt.
SQL_PRIME = (
    "SELECT ville, evolution_pct, prime FROM croissance WHERE ville <> 'Nice' ORDER BY ville"
)

AVANT_PRIME = [("Paris", 5.0, 0.6), ("Lyon", 12.0, 0.12), ("Lille", 3.0, 0.4), ("Nice", 1.0, 0.12)]

APRES_PRIME = [("Paris", 5.0, 0.6), ("Lyon", 9.0, 0.07), ("Lille", 2.0, 0.4), ("Nice", 1.0, 0.12)]

CONCLUSION = "conclusion[0]"


# --- Aides reprises de test_relecture_lot3_c.py ----------------------------------------


def nouveau_projet(racine: Path, nom: str, tables: dict[str, tuple[Sequence[str], Any]]) -> str:
    identifiant = projets.creer_projet(racine, nom)["id"]
    for table, (entete, lignes) in tables.items():
        projets.ajouter_source(racine, identifiant, f"{table}.csv", csv_de_rl3b(entete, lignes))
    return identifiant


def rejouer_classement(racine: Path, nouvelles: list[tuple[str, int]]) -> dict[str, Any]:
    """« Lyon mène les ventes » publié (avertissement) quand Paris est premier, puis rejoué sur
    les villes `nouvelles`."""
    id_projet = nouveau_projet(
        racine,
        "Classement",
        {"villes": (("ville", "ca"), [("Paris", 512), ("Lyon", 430), ("Marseille", 180)])},
    )
    resultat = requetes.interroger(
        racine, id_projet, "SELECT ville, ca FROM villes ORDER BY ca DESC", "ca-villes", "CA"
    )
    assert resultat.ok, resultat.texte
    demande = {
        "titre": "Bilan",
        "sections": [
            {
                "titre": "Villes",
                "diapositives": [
                    {
                        "analyse": "ca-villes",
                        "titre": "Lyon mène les ventes",
                        "sous_titre": "CA en k€",
                        "polarite": "HIGHER_IS_BETTER",
                    }
                ],
            }
        ],
        "conclusion": ["Suivre les villes"],
    }
    v1 = supports.composer(racine, id_projet, demande)
    assert v1.ok and v1.fiche is not None, v1.texte
    assert any(c["nature"] == "superlatif" for c in v1.fiche.get("sens") or [])
    automatisations.creer(racine, id_projet, v1.fiche["support"], version=1, titre="Suivi villes")
    projets.ajouter_source(racine, id_projet, "villes.csv", csv_de_rl3b(("ville", "ca"), nouvelles))
    return automatisations.rejouer(racine, id_projet, "suivi-villes")


# --- Aides reprises de test_relecture_lot3_d.py ----------------------------------------


SQL_CA = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"

LIGNES_VENTES = [
    ("Paris", "2026-01", 150, "a@exemple.test"),
    ("Paris", "2026-02", 130, "b@exemple.test"),
    ("Lyon", "2026-01", 100, "c@exemple.test"),
    ("Lille", "2026-01", 60, "d@exemple.test"),
]

TEXTE_PLAN = "Le plan fixe l'objectif annuel à 4,2 M€ sur le périmètre France.\n"

DEMANDE_BASE: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ca-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris reste devant Lyon.",
                }
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}


def csv_de_rl3d(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    tampon = io.StringIO()
    ecrivain = csv.writer(tampon, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return tampon.getvalue().encode("utf-8")


def demande_avec_commentaire(commentaire: str) -> dict[str, Any]:
    demande = copy.deepcopy(DEMANDE_BASE)
    demande["sections"][0]["diapositives"][0]["commentaire"] = commentaire
    return demande


def deposer_document(racine: Path, id_projet: str, nom_fichier: str, texte: str, titre: str) -> str:
    fiche = connaissances.ajouter_document(racine, id_projet, nom_fichier, texte.encode("utf-8"))
    connaissances.definir_entete(
        racine,
        id_projet,
        fiche["id"],
        {"title": titre, "description": "", "tags": [], "tables": [], "status": "stable"},
    )
    return fiche["id"]


@pytest.fixture
def projet_rl3d(racine: Path) -> str:
    """Projet `ventes` (ville, mois, ca, email), analyse `ca-par-ville`, document `plan-2026`."""
    identifiant = projets.creer_projet(racine, "Ventes D")["id"]
    projets.ajouter_source(
        racine,
        identifiant,
        "ventes.csv",
        csv_de_rl3d(("ville", "mois", "ca", "email"), LIGNES_VENTES),
    )
    resultat = requetes.interroger(racine, identifiant, SQL_CA, "ca-par-ville", "CA, en k€")
    assert resultat.ok, resultat.texte
    deposer_document(racine, identifiant, "plan-2026.md", TEXTE_PLAN, "Plan 2026")
    return identifiant


def _composer_par_l_outil(racine: Path, id_projet: str, classifieur: Any) -> None:
    """Appelle l'outil `composer_support` comme l'agent, par un `ToolNode`."""
    outils = creer_outils(racine, classifieur=classifieur)
    graphe = StateGraph(EtatConstat)
    graphe.add_node("outils", ToolNode(outils))
    graphe.add_edge(START, "outils")
    graphe.add_edge("outils", END)
    demande = {
        "titre": "Bilan du trimestre",
        "sections": [
            {
                "titre": "Analyse",
                "diapositives": [
                    {
                        "analyse": "ca-mensuel",
                        "titre": "Le CA marque le pas",
                        "sous_titre": "CA en k€",
                        "polarite": "HIGHER_IS_BETTER",
                    }
                ],
            }
        ],
        "conclusion": ["Suivre l'activité"],
    }
    appel = AIMessage(
        content="",
        tool_calls=[{"name": "composer_support", "args": demande, "id": "appel-1"}],
    )
    graphe.compile().invoke({"messages": [appel], "projet": id_projet})


# --- Aides reprises de test_relecture_lot3_g.py ----------------------------------------


def csv_de_rl3g(entete: list[str], lignes: list[list[Any]]) -> bytes:
    corps = "\n".join(",".join(str(v) for v in ligne) for ligne in lignes)
    return (",".join(entete) + "\n" + corps + "\n").encode("utf-8")


CSV_VENTES = csv_de_rl3g(
    ["ville", "email", "ca"],
    [["Quimper", "a@exemple.test", 10], ["Brest", "b@exemple.test", 20]],
)

CSV_AGENCES = csv_de_rl3g(["nom", "contact"], [["Gare", "secret-gare@exemple.test"]])


def sensible(racine: Path, id_projet: str, table: str, colonne: str) -> None:
    contrat = contrats.lire_contrat(racine, id_projet, table)
    (col,) = [c for c in contrat["colonnes"] if c["nom"] == colonne]
    col["sensible"] = True
    contrats.definir_contrat(racine, id_projet, table, contrat)


@pytest.fixture
def illisible(tmp_path: Path) -> tuple[Path, str]:
    """Projet dont la source `ventes` (colonne sensible) ne se lit plus ; `agences`, lisible,
    porte aussi une colonne sensible. Une analyse a été calculée avant la panne."""
    racine = tmp_path / "donnees"
    id_projet = projets.creer_projet(racine, "Illisible")["id"]
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_VENTES)
    projets.ajouter_source(racine, id_projet, "agences.csv", CSV_AGENCES)
    sensible(racine, id_projet, "ventes", "email")
    sensible(racine, id_projet, "agences", "contact")
    resultat = requetes.interroger(
        racine,
        id_projet,
        "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville",
        "par-ville",
        "Par ville",
    )
    assert resultat.ok, resultat.texte
    dossier = racine / "projets" / id_projet
    meta = dossier / "analyses" / "par-ville.json"
    donnees = json.loads(meta.read_text(encoding="utf-8"))
    donnees["avertissements"] = [{"code": "X", "texte": "attention Quimper"}]
    donnees["choix"] = {
        "tables": [],
        "filtres": ["ville = 'Quimper'"],
        "groupes": [],
        "agregats": [],
    }
    meta.write_text(json.dumps(donnees), encoding="utf-8")
    (dossier / "sources" / "ventes.csv").unlink()
    return racine, id_projet


# --- Aides reprises de test_spec_22.py ----------------------------------------


LIGNES_VENTES_S22: list[tuple[str, str, int]] = [
    ("Paris", "2026-01", 150),
    ("Paris", "2026-02", 130),
    ("Paris", "2026-03", 140),
    ("Lyon", "2026-01", 100),
    ("Lyon", "2026-02", 110),
    ("Lyon", "2026-03", 100),
    ("Lille", "2026-01", 60),
    ("Lille", "2026-02", 50),
    ("Lille", "2026-03", 70),
]

LYON_PLUS_30_S22 = [(v, m, c + 30 if v == "Lyon" else c) for v, m, c in LIGNES_VENTES_S22]

LIGNES_MAGASINS: list[tuple[str, int]] = [("Paris", 1200), ("Lyon", 900), ("Lille", 600)]

# Troisième source, lue par aucune requête des tests : elle ne doit ni être notée ni bloquer.
LIGNES_STOCKS: list[tuple[str, str, int]] = [("Paris", "pull", 12), ("Lyon", "pull", 7)]

SURFACES = "SELECT ville, surface FROM magasins ORDER BY surface DESC"

CA_AU_M2 = (
    "SELECT v.ville, round(sum(v.ca) * 1000 / any_value(m.surface), 1) AS ca_m2 "
    "FROM ventes v JOIN magasins m USING (ville) GROUP BY v.ville ORDER BY ca_m2 DESC"
)

ANALYSES_S22 = {
    "ca-par-ville": (CA_PAR_VILLE, "CA par ville, en k€"),
    "surfaces": (SURFACES, "Surface des magasins, en m²"),
    "ca-au-m2": (CA_AU_M2, "CA au m², en euros"),
}

REFUS_PERIMEES = "Support refusé, analyses périmées :"

CORRECTIF_PERIMEES = "Relance la requête avec `interroger` (même id), puis recompose."

# Textes sans nombre : ils se vérifient quelles que soient les données.
DEMANDE_S22: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ca-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris reste devant.",
                },
                {
                    "analyse": "surfaces",
                    "titre": "Paris a le plus grand magasin",
                    "sous_titre": "Surface en m²",
                    "polarite": "NEUTRAL_CATEGORICAL",
                },
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}


def csv_de_s22(lignes: Sequence[Sequence[Any]], entete: Sequence[str]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f)
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def diapositive_s22(n: int, **changements: Any) -> dict[str, Any]:
    d = copy.deepcopy(DEMANDE_S22)
    d["sections"][0]["diapositives"][n].update(changements)
    return d


def perimees(dossier: Path) -> dict[str, list[str]]:
    return importlib.import_module("constat.requetes").perimees(dossier)


class ProjetS22:
    """Le projet `ventes`, construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Ventes")["id"]
        assert self.id == ID_PROJET

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def source(self, table: str) -> Path:
        return self.dossier / "sources" / f"{table}.csv"

    def profil(self, table: str) -> dict[str, Any]:
        chemin = self.dossier / "sources" / f"{table}.profil.json"
        return json.loads(chemin.read_text(encoding="utf-8"))

    def meta(self, id_analyse: str) -> dict[str, Any]:
        chemin = self.dossier / "analyses" / f"{id_analyse}.json"
        return json.loads(chemin.read_text(encoding="utf-8"))

    def deposer_ventes(self, lignes: Sequence[Sequence[Any]] = LIGNES_VENTES_S22) -> dict:
        contenu = csv_de_s22(lignes, ("ville", "mois", "ca"))
        return projets.ajouter_source(self.racine, self.id, "ventes.csv", contenu)

    def deposer_magasins(self, lignes: Sequence[Sequence[Any]] = LIGNES_MAGASINS) -> dict:
        contenu = csv_de_s22(lignes, ("ville", "surface"))
        return projets.ajouter_source(self.racine, self.id, "magasins.csv", contenu)

    def deposer_stocks(self) -> dict:
        contenu = csv_de_s22(LIGNES_STOCKS, ("ville", "article", "quantite"))
        return projets.ajouter_source(self.racine, self.id, "stocks.csv", contenu)

    def interroger(self, *ids: str) -> None:
        for id_analyse in ids or tuple(ANALYSES_S22):
            sql, description = ANALYSES_S22[id_analyse]
            resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
            assert resultat.ok, resultat.texte

    def versions(self, support: str = SUPPORT_EDITION) -> list[str]:
        dossier = self.dossier / "supports" / support
        return sorted(p.name for p in dossier.glob("v*")) if dossier.exists() else []

    def rien_publie(self) -> bool:
        dossier = self.dossier / "supports"
        if not dossier.exists():
            return True
        return list(dossier.glob("*/v*")) == [] and list(dossier.rglob("support.json")) == []


@pytest.fixture
def projet_s22(racine: Path) -> ProjetS22:
    """Deux sources déposées, trois analyses calculées, aucun support."""
    p = ProjetS22(racine)
    p.deposer_ventes()
    p.deposer_magasins()
    p.interroger()
    return p


@pytest.fixture
def publie_s22(projet_s22: ProjetS22) -> ProjetS22:
    """Le projet avec `bilan-des-ventes` v1 publié par `composer`."""
    resultat = supports.composer(projet_s22.racine, projet_s22.id, copy.deepcopy(DEMANDE_S22))
    assert resultat.ok, resultat.texte
    return projet_s22


def retirer_cles(chemin: Path, *cles: str) -> None:
    """Ramène un fichier JSON écrit par le code à sa forme d'avant la spec."""
    donnees = json.loads(chemin.read_text(encoding="utf-8"))
    for cle in cles:
        donnees.pop(cle, None)
    chemin.write_text(json.dumps(donnees, ensure_ascii=False), encoding="utf-8")


PAGES = (
    "SELECT * FROM (VALUES ('https://exemple.test/paris', 420), "
    "('https://exemple.test/lyon', 310)) AS t(page, ca)"
)


def demande_sur_pages(commentaire: str) -> dict[str, Any]:
    d = copy.deepcopy(DEMANDE_S22)
    d["sections"][0]["diapositives"] = [
        {
            "analyse": "pages",
            "titre": "La page de Paris mène",
            "sous_titre": "CA en k€",
            "polarite": "HIGHER_IS_BETTER",
            "commentaire": commentaire,
        }
    ]
    return d


CHARGES = {
    "lien-markdown": "[clique](https://exemple.test/piege)",
    "lien-javascript": "[clique](javascript:alert(1))",
}

# Champs que `modifier_textes` accepte sur `DEMANDE`, facultatifs absents de la v1 compris.
CHAMPS_MODIFIABLES = (
    "titre",
    "sous_titre",
    "sections[0].titre",
    "sections[0].diapositives[0].titre",
    "sections[0].diapositives[0].sous_titre",
    "sections[0].diapositives[0].commentaire",
    "sections[0].diapositives[0].mesure",
    "sections[0].diapositives[1].titre",
    "sections[0].diapositives[1].sous_titre",
    "sections[0].diapositives[1].commentaire",
    "conclusion[0]",
)

# Une seule section : son titre n'a pas d'intercalaire (spec 55), il n'est pas affiché.
NON_AFFICHES = ("sections[0].titre",)


def repere(k: int) -> str:
    """Repère sans chiffre (un nombre dans un titre serait signalé)."""
    return "champ-" + "abcdefghijklmnop"[k]


def chaines(valeur: Any) -> list[str]:
    """Toutes les chaînes d'une structure JSON, à toute profondeur."""
    if isinstance(valeur, str):
        return [valeur]
    if isinstance(valeur, dict):
        return [c for v in valeur.values() for c in chaines(v)]
    if isinstance(valeur, list):
        return [c for v in valeur for c in chaines(v)]
    return []


# --- Aides reprises de test_spec_27.py ----------------------------------------


AUJOURD_HUI = date(2026, 11, 14)


@pytest.fixture
def qualite(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Le module `constat.qualite`, dont l'horloge est le 2026-11-14."""
    module = importlib.import_module("constat.qualite")
    monkeypatch.setattr(module, "aujourd_hui", lambda: AUJOURD_HUI)
    return module


@pytest.fixture
def contrats_s27() -> ModuleType:
    return importlib.import_module("constat.contrats")


def csv_de_s27(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f)
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def deposer(
    racine: Path,
    id_projet: str,
    table: str,
    entete: Sequence[str],
    lignes: Sequence[Sequence[Any]],
) -> dict:
    return projets.ajouter_source(racine, id_projet, f"{table}.csv", csv_de_s27(entete, lignes))


def dossier(racine: Path, id_projet: str) -> Path:
    return racine / "projets" / id_projet


def instantane_s27(chemin: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(chemin)): p.read_bytes() for p in sorted(chemin.rglob("*")) if p.is_file()
    }


def creer_s27(racine: Path, nom: str = "Qualite") -> str:
    return projets.creer_projet(racine, nom)["id"]


def declarer(
    contrats: ModuleType, racine: Path, id_projet: str, table: str, *tests: dict
) -> list[dict]:
    """Remplace les tests du contrat ; rend les tests relus (avec leurs ids)."""
    contrat = contrats.lire_contrat(racine, id_projet, table)
    contrat["tests"] = [dict(t) for t in tests]
    contrats.definir_contrat(racine, id_projet, table, contrat)
    return contrats.lire_contrat(racine, id_projet, table)["tests"]


def controle(qualite: ModuleType, racine: Path, id_projet: str, table: str) -> dict:
    relu = qualite.lire_controle(dossier(racine, id_projet), table)
    assert isinstance(relu, dict), relu
    return relu


def resultats_par_id(qualite: ModuleType, racine: Path, id_projet: str, table: str) -> dict:
    return {r["id"]: r for r in controle(qualite, racine, id_projet, table)["resultats"]}


def bloquant(**test: Any) -> dict:
    return {"severite": "bloquant", **test}


LIGNES_VENTES_S27 = [
    ("Paris", "2026-01", 150),
    ("Paris", "2026-02", 130),
    ("Lyon", "2026-01", 100),
    ("Lyon", "2026-02", 110),
]

DEMANDE_S27: dict[str, Any] = {
    "titre": "Bilan mensuel",
    "sous_titre": "Premier trimestre 2026",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ventes-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris reste devant.",
                }
            ],
        }
    ],
    "conclusion": ["Renforcer Lyon"],
}

ENTETE_VENTES = ("ville", "mois", "ca")


class Automatise:
    """Projet `ventes` publié (v1) et automatisé sous `bilan-mensuel`."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = creer_s27(racine, "Ventes")
        deposer(racine, self.id, "ventes", ENTETE_VENTES, LIGNES_VENTES_S27)
        resultat = requetes.interroger(
            racine, self.id, PAR_VILLE, "ventes-par-ville", "CA par ville"
        )
        assert resultat.ok, resultat.texte
        publie = supports.composer(racine, self.id, DEMANDE_S27)
        assert publie.ok, publie.texte
        automatisations = importlib.import_module("constat.automatisations")
        automatisations.creer(racine, self.id, "bilan-mensuel", version=1, titre="Bilan mensuel")
        self.rejouer = lambda: automatisations.rejouer(racine, self.id, "bilan-mensuel")
        self.lister = lambda: automatisations.lister(racine, self.id)

    def redeposer(self, lignes: Sequence[Sequence[Any]]) -> dict:
        return deposer(self.racine, self.id, "ventes", ENTETE_VENTES, lignes)

    def versions(self) -> list[str]:
        dossier_support = dossier(self.racine, self.id) / "supports" / "bilan-mensuel"
        return sorted(p.name for p in dossier_support.glob("v*"))

    def analyses(self) -> dict[str, bytes]:
        return instantane_s27(dossier(self.racine, self.id) / "analyses")


@pytest.fixture
def automatise_s27(racine: Path, contrats_s27: ModuleType) -> Automatise:
    return Automatise(racine)


# --- Aides reprises de test_spec_28.py ----------------------------------------


VILLES = [(1, "Paris", "IDF"), (2, "Lyon", "ARA"), (3, "Lille", "HDF"), (4, "Nice", "PACA")]

RELATION = {
    "de": "ventes.ville_id",
    "vers": "villes.id",
    "cardinalite": "n-1",
    "statut": "confirmee",
}

# Paris 6 lignes (ca 621), Lyon 5 (545), Lille 4 (454) : total 1 620.
VENTES_S28: list[tuple[Any, ...]] = [
    (
        i,
        1 if i <= 6 else 2 if i <= 11 else 3,
        nom,
        "A" if i % 2 else "B",
        100 + i,
        round(0.1 + i / 100, 2),
    )
    for i in range(1, 16)
    for nom in ["Paris" if i <= 6 else "Lyon" if i <= 11 else "Lille"]
]

LIVRAISONS = [(i, vente, 5 + i) for i, vente in enumerate([1, 1, 2, 2, 3, 3, 4, 4, 5, 5], 1)]

RETOURS = [
    (i, vente, "abime" if i % 2 else "erreur") for i, vente in enumerate([1, 1, 2, 2, 3, 3], 1)
]

PLAN = [("Paris", 700), ("Lyon", 500), ("Lille", 400), ("Nice", 100)]

NOTES = [
    ("L1", 1990, 12), ("L1", 1990, 14), ("L2", 1990, 8),
    ("L3", 2000, 15), ("L3", 2000, 16), ("L4", 2000, 10),
    ("L5", 2010, 9), ("L6", 2010, 11), ("L6", 2010, 13), ("L6", 2010, 17),
]  # fmt: skip

STOCKS = [
    ("2026-01-01", "Nord", 120, 0.05, 10),
    ("2026-01-01", "Sud", 80, 0.10, 10),
    ("2026-02-01", "Nord", 110, 0.04, 20),
    ("2026-02-01", "Sud", 90, 0.12, 20),
    ("2026-03-01", "Nord", 130, 0.03, 30),
    ("2026-03-01", "Sud", 70, 0.15, 30),
]

# 20 lignes : `montant` manque 2 fois (10 %, le seuil est atteint), `montant_rare` 1 fois (5 %).
REMISES = [
    (
        i,
        ("Paris", "Lyon", "Lille", "Nice")[i % 4],
        None if i in (3, 11) else 5 + i,
        None if i == 7 else 2 + i,
        1 + i,
    )
    for i in range(1, 21)
]

ZONES = ("alpha", "bravo", "charlie", "delta", "echo")

INCIDENTS_LONGS = [(i, nom + "x" * (60 - len(nom))) for i, nom in enumerate(ZONES, 1)]

INCIDENTS_COURTS = [(i, f"zone-{nom}") for i, nom in enumerate(ZONES, 1)]


def lignes_mensuel(derniere: str) -> list[tuple[str, int]]:
    """Trois ou quatre mois de ventes, la dernière date de la source étant `derniere`."""
    return [("2026-01-10", 10), ("2026-01-20", 20), ("2026-02-10", 30), (derniere, 40)]


# Projet à colonnes sensibles (`email`, `salaire`) : 3 clients à Quimper, 7 à Brest.
NOMS = (
    "marchal",
    "brunet",
    "garnier",
    "lemaire",
    "pelletier",
    "roux",
    "fabre",
    "giraud",
    "perrot",
    "colin",
)

EMAILS = [f"{n}@exemple.fr" for n in NOMS]

SALAIRES = [48213, 51977, 39751, 44059, 47310, 52688, 41925, 45532, 50174, 43861]

CLIENTS = [
    (
        EMAILS[i],
        "Quimper" if i < 3 else "Brest",
        SALAIRES[i],
        None if i in (2, 5) else 1 + i,
        f"2026-01-{5 + i:02d}",
    )
    for i in range(10)
]

VILLES_CLIENTS = [("Quimper", "Cornouaille"), ("Brest", "Leon")]


@dataclass(frozen=True)
class ProjetS28:
    racine: Path
    id: str


def deposer_s28(
    racine: Path, id_projet: str, table: str, entete: Sequence[str], lignes: Sequence[Sequence[Any]]
) -> None:
    projets.ajouter_source(racine, id_projet, f"{table}.csv", csv_de_s27(entete, lignes))


def construire_base(racine: Path) -> str:
    id_projet = projets.creer_projet(racine, "Controles")["id"]
    deposer_s28(racine, id_projet, "villes", ("id", "nom", "region"), VILLES)
    deposer_s28(
        racine,
        id_projet,
        "ventes",
        ("id", "ville_id", "ville", "produit", "ca", "taux_marge"),
        VENTES_S28,
    )
    deposer_s28(racine, id_projet, "livraisons", ("id", "vente_id", "poids"), LIVRAISONS)
    deposer_s28(racine, id_projet, "retours", ("id", "vente_id", "motif"), RETOURS)
    deposer_s28(racine, id_projet, "plan", ("ville", "objectif"), PLAN)
    deposer_s28(racine, id_projet, "notes", ("livre", "decennie", "note"), NOTES)
    deposer_s28(
        racine, id_projet, "stocks", ("date", "entrepot", "stock", "taux_rupture", "ca"), STOCKS
    )
    deposer_s28(
        racine,
        id_projet,
        "remises",
        ("id", "ville", "montant", "montant_rare", "montant_ok"),
        REMISES,
    )
    deposer_s28(racine, id_projet, "incidents", ("id", "zone"), INCIDENTS_LONGS)
    deposer_s28(racine, id_projet, "incidents_courts", ("id", "zone"), INCIDENTS_COURTS)
    deposer_s28(racine, id_projet, "mensuel_12", ("date", "ca"), lignes_mensuel("2026-03-12"))
    deposer_s28(racine, id_projet, "mensuel_fin", ("date", "ca"), lignes_mensuel("2026-03-31"))
    relations.definir_relations(racine, id_projet, [RELATION])
    return id_projet


def construire_sensible(racine: Path) -> str:
    id_projet = projets.creer_projet(racine, "Clients")["id"]
    deposer_s28(
        racine, id_projet, "clients", ("email", "ville", "salaire", "remise", "date"), CLIENTS
    )
    deposer_s28(racine, id_projet, "villes", ("ville", "region"), VILLES_CLIENTS)
    contrat = contrats.lire_contrat(racine, id_projet, "clients")
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] in {"email", "salaire"}
    contrats.definir_contrat(racine, id_projet, "clients", contrat)
    contrat_villes = contrats.lire_contrat(racine, id_projet, "villes")
    for colonne in contrat_villes["colonnes"]:
        colonne["sensible"] = False
    contrats.definir_contrat(racine, id_projet, "villes", contrat_villes)
    return id_projet


@pytest.fixture(scope="module")
def modeles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Les deux projets, construits une fois ; chaque test en reçoit une copie."""
    sortie: dict[str, Path] = {}
    for nom, construire in (("base", construire_base), ("sensible", construire_sensible)):
        racine = tmp_path_factory.mktemp(nom) / "donnees"
        construire(racine)
        sortie[nom] = racine
    return sortie


def copie(modeles: dict[str, Path], nom: str, destination: Path) -> ProjetS28:
    racine = destination / "donnees"
    shutil.copytree(modeles[nom], racine)
    (id_projet,) = [p.name for p in (racine / "projets").iterdir()]
    return ProjetS28(racine, id_projet)


@pytest.fixture
def base(modeles: dict[str, Path], tmp_path: Path) -> ProjetS28:
    return copie(modeles, "base", tmp_path)


def lancer(p: ProjetS28, sql: str, id_: str = "essai") -> Resultat:
    return requetes.interroger(p.racine, p.id, sql, id_, "Contrôle de justesse")


def reussir(p: ProjetS28, sql: str, id_: str = "essai") -> Resultat:
    resultat = lancer(p, sql, id_)
    assert resultat.ok is True, resultat.texte
    return resultat


CA_PAR_VILLE_S28 = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ville"

CA_ET_OBJECTIF = (
    "SELECT ville, sum(ca) AS ca, 777 AS objectif FROM ventes GROUP BY ville ORDER BY ville"
)


def demande_s28(analyse: str, **changements: Any) -> dict[str, Any]:
    """Un support d'une diapositive, sans nombre dans ses textes ; `changements` écrase un champ
    de la diapositive, ou `conclusion` / `sous_titre_support`."""
    diapositive: dict[str, Any] = {
        "analyse": analyse,
        "titre": "Paris mène les ventes",
        "sous_titre": "CA en k€",
        "polarite": "NEUTRAL_CATEGORICAL",
        "commentaire": "Paris reste devant.",
    }
    conclusion = changements.pop("conclusion", ["Renforcer Lille"])
    diapositive.update(changements)
    return {
        "titre": "Bilan des ventes",
        "sous_titre": "Premier trimestre",
        "sections": [{"titre": "Ventes", "diapositives": [diapositive]}],
        "conclusion": conclusion,
    }


def composer_s28(p: ProjetS28, demande_: dict[str, Any]) -> Resultat:
    return supports.composer(p.racine, p.id, demande_)


@pytest.fixture
def analyses_de_chiffres(base: ProjetS28) -> ProjetS28:
    reussir(base, "SELECT 999 AS total", "total-faux")
    reussir(base, CA_PAR_VILLE_S28, "ca-par-ville")
    reussir(base, CA_ET_OBJECTIF, "ca-et-objectif")
    return base


# --- Aides reprises de test_spec_29.py ----------------------------------------


MASQUE = "•••"

TITRE = "sections[0].diapositives[0].titre"

SOUS_TITRE = "sections[0].diapositives[0].sous_titre"

JOURS_ID = "ca-par-jour"

SQL_JOURS = "SELECT ville, sum(ca) AS ca FROM jours GROUP BY ville ORDER BY ville"

DESCRIPTION = "Variation annuelle par ville"

# Triées par ville : Lille (rang 1), Lyon (2), Paris (3).
AVANT = [("Paris", 5.0), ("Lyon", 12.0), ("Lille", 3.0)]

APRES = [("Paris", 5.0), ("Lyon", 9.0), ("Lille", 2.0)]

JOURS = [("2026-03-12", "Paris", 5), ("2026-02-10", "Lyon", 7)]

STOCKS_S29 = [("Paris", "pull", 12), ("Lyon", "pull", 7)]

ANCRE = "Lille progresse de 3 %."

ANCRE_PROPOSEE = "Lille progresse de 2 %."

DEMANDE_NOMINALE: dict[str, Any] = {
    "titre": "Évolution des ventes",
    "sections": [
        {
            "titre": "Villes",
            "diapositives": [
                {
                    "analyse": EVOLUTION,
                    "titre": "Lyon gagne 12 %",
                    "sous_titre": "Évolution en %, année 2026",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris progresse de 5 %.",
                },
                {
                    "analyse": JOURS_ID,
                    "titre": "Lyon devance Paris",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                },
            ],
        }
    ],
    "conclusion": [ANCRE],
}

FRAGMENTS_SENSIBLES = ("marchal", "brunet", "garnier", "lemaire", "@exemple")

CSV_CLIENTS = (
    b"email,ville,salaire,ca\n"
    b"zoe.marchal@exemple.fr,Quimper,48213,10\n"
    b"leo.brunet@exemple.fr,Quimper,51977,20\n"
    b"ines.garnier@exemple.fr,Brest,39751,30\n"
    b"hugo.lemaire@exemple.fr,Brest,44059,40\n"
)

SQL_CONTACTS = "SELECT ville, email, ca FROM clients ORDER BY ca"

DEMANDE_CLIENTS: dict[str, Any] = {
    "titre": "Contacts clients",
    "sections": [
        {
            "titre": "Villes",
            "diapositives": [
                {
                    "analyse": "contacts",
                    "titre": "Brest domine",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Brest fait 30 de CA.",
                }
            ],
        }
    ],
    "conclusion": ["Agir"],
}


def lire_preuves(racine: Path, projet: str, support: str, version: int) -> dict[str, Any]:
    return importlib.import_module("constat.supports").lire_preuves(
        racine, projet, support, version
    )


def lire_analyse(racine: Path, projet: str, analyse: str) -> dict[str, Any]:
    return importlib.import_module("constat.requetes").lire_analyse(racine, projet, analyse)


def masquer_s29(donnees: Any) -> Any:
    return importlib.import_module("constat.traces").masquer(donnees)


def csv_de_s29(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    sortie = [",".join(entete), *(",".join(str(v) for v in ligne) for ligne in lignes)]
    return ("\n".join(sortie) + "\n").encode("utf-8")


def lignes(
    lyon: float, lille: float = 3.0, extra: Sequence[tuple[str, float]] = ()
) -> list[tuple[str, float]]:
    return [("Paris", 5.0), ("Lyon", lyon), ("Lille", lille), *extra]


def retirer_cles_s29(chemin: Path, *cles: str) -> None:
    """Ramène un JSON écrit par le code à sa forme d'avant la spec."""
    donnees = json.loads(chemin.read_text(encoding="utf-8"))
    for cle in cles:
        donnees.pop(cle, None)
    chemin.write_text(json.dumps(donnees, ensure_ascii=False), encoding="utf-8")


def par_chemin(textes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {t["chemin"]: t for t in textes}


def cellules_du_tableau(analyse: dict[str, Any]) -> list[str]:
    """Toutes les cellules d'un tableau rendu, lignes en dictionnaires ou en listes."""
    sortie: list[str] = []
    for ligne in analyse["lignes"]:
        valeurs = ligne.values() if isinstance(ligne, dict) else ligne
        sortie.extend(str(v) for v in valeurs)
    return sortie


def nombres_du_tableau(analyse: dict[str, Any]) -> set[float]:
    sortie: set[float] = set()
    for cellule in cellules_du_tableau(analyse):
        try:
            sortie.add(float(cellule))
        except ValueError:
            continue
    return sortie


def analyse_de(resultat: dict[str, Any], id_analyse: str) -> dict[str, Any]:
    (trouvee,) = [a for a in resultat["analyses"] if a["id"] == id_analyse]
    return trouvee


def nombres_de_s29(fiche: dict[str, Any], chemin: str) -> list[dict[str, Any]]:
    (entree,) = [p for p in fiche["preuves"] if p["chemin"] == chemin]
    return entree["nombres"]


class ProjetS29:
    """Un projet construit par l'interface publique dans `racine`."""

    def __init__(
        self, racine: Path, nom: str = "Ventes", id_projet: str | None = None, support: str = ""
    ) -> None:
        self.racine = racine
        self.id = id_projet or projets.creer_projet(racine, nom)["id"]
        self.support = support

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, table: str, entete: Sequence[str], valeurs: Sequence[Sequence[Any]]) -> dict:
        contenu = csv_de_s29(entete, valeurs)
        return projets.ajouter_source(self.racine, self.id, f"{table}.csv", contenu)

    def profil(self, table: str) -> dict[str, Any]:
        chemin = self.dossier / "sources" / f"{table}.profil.json"
        return json.loads(chemin.read_text(encoding="utf-8"))

    def interroger(self, id_analyse: str, sql: str, description: str = DESCRIPTION) -> None:
        resultat = importlib.import_module("constat.requetes").interroger(
            self.racine, self.id, sql, id_analyse, description
        )
        assert resultat.ok, resultat.texte

    def chemin_meta(self, id_analyse: str) -> Path:
        return self.dossier / "analyses" / f"{id_analyse}.json"

    def meta(self, id_analyse: str) -> dict[str, Any]:
        return json.loads(self.chemin_meta(id_analyse).read_text(encoding="utf-8"))

    def ecrire_meta(self, id_analyse: str, **champs: Any) -> None:
        meta = self.meta(id_analyse)
        meta.update(champs)
        self.chemin_meta(id_analyse).write_text(json.dumps(meta, ensure_ascii=False))

    def composer(self, demande: dict[str, Any]) -> dict[str, Any]:
        resultat = supports.composer(self.racine, self.id, copy.deepcopy(demande))
        assert resultat.ok, resultat.texte
        assert resultat.fiche is not None
        self.support = resultat.fiche["support"]
        return resultat.fiche

    def version(self, numero: int = 1) -> Path:
        return self.dossier / "supports" / self.support / f"v{numero}"

    def fiche(self, numero: int = 1) -> dict[str, Any]:
        return json.loads((self.version(numero) / "fiche.json").read_text(encoding="utf-8"))

    def versions(self) -> list[str]:
        dossier = self.dossier / "supports" / self.support
        return sorted(p.name for p in dossier.glob("v*"))

    def graphe(self, **entree: Any) -> dict[str, Any]:
        return build_graphe_projet(self.racine).invoke({"projet": self.id, **entree})


def copie_s29(source: ProjetS29, tmp_path: Path) -> ProjetS29:
    racine = tmp_path / "donnees"
    shutil.copytree(source.racine, racine)
    return ProjetS29(racine, id_projet=source.id, support=source.support)


def demande_simple(commentaire: str, conclusion: str = ANCRE) -> dict[str, Any]:
    return {
        "titre": "Suivi des villes",
        "sections": [
            {
                "titre": "Villes",
                "diapositives": [
                    {
                        "analyse": EVOLUTION,
                        "titre": "Lyon se distingue",
                        "sous_titre": "Évolution en %",
                        "polarite": "HIGHER_IS_BETTER",
                        "commentaire": commentaire,
                    }
                ],
            }
        ],
        "conclusion": [conclusion],
    }


def construire_nominal(racine: Path) -> ProjetS29:
    """Trois sources (`croissance`, `jours` datée, `stocks` lue par aucune analyse), deux
    analyses, un support v1 dont les textes portent des nombres retrouvés."""
    p = ProjetS29(racine)
    p.deposer("croissance", ENTETE_CROISSANCE, AVANT)
    p.deposer("jours", ("date", "ville", "ca"), JOURS)
    p.deposer("stocks", ("ville", "article", "quantite"), STOCKS_S29)
    p.interroger(EVOLUTION, SQL_EVOLUTION)
    p.interroger(JOURS_ID, SQL_JOURS, "CA par ville")
    p.composer(DEMANDE_NOMINALE)
    return p


def construire_clients(racine: Path) -> ProjetS29:
    """Projet `clients` (email et salaire sensibles), analyse `contacts`, support v1."""
    p = ProjetS29(racine, "Clients")
    projets.ajouter_source(racine, p.id, "clients.csv", CSV_CLIENTS)
    marquer_sensibles(p, "email", "salaire")
    p.interroger("contacts", SQL_CONTACTS, "Contacts")
    p.composer(DEMANDE_CLIENTS)
    return p


def marquer_sensibles(p: ProjetS29, *noms: str, table: str = "clients") -> None:
    contrat = contrats.lire_contrat(p.racine, p.id, table)
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] in noms
    contrats.definir_contrat(p.racine, p.id, table, contrat)


@pytest.fixture(scope="module")
def nominal_fige(tmp_path_factory: pytest.TempPathFactory) -> ProjetS29:
    """Projet nominal publié une fois ; les tests qui le modifient en prennent une copie."""
    return construire_nominal(tmp_path_factory.mktemp("nominal") / "donnees")


@pytest.fixture
def nominal(nominal_fige: ProjetS29, tmp_path: Path) -> ProjetS29:
    return copie_s29(nominal_fige, tmp_path)


@pytest.fixture(scope="module")
def clients_fige(tmp_path_factory: pytest.TempPathFactory) -> ProjetS29:
    return construire_clients(tmp_path_factory.mktemp("clients") / "donnees")


@pytest.fixture
def clients(clients_fige: ProjetS29, tmp_path: Path) -> ProjetS29:
    return copie_s29(clients_fige, tmp_path)


@pytest.fixture(scope="module")
def rejeu_fige(nominal_fige: ProjetS29, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """Nominal, source redéposée (Lyon 9, Lille 2), premier rejeu (textes à revoir), puis rejeu avec
    toutes les propositions reprises."""
    racine = tmp_path_factory.mktemp("rejeu") / "donnees"
    shutil.copytree(nominal_fige.racine, racine)
    p = ProjetS29(racine, id_projet=nominal_fige.id, support=nominal_fige.support)
    automatisations.creer(p.racine, p.id, p.support, version=1, titre="Suivi")
    ancienne = p.profil("croissance")
    # `calculee_le` est à la seconde : sans rendu externe, la version 1 et le rejeu tombaient
    # parfois dans la même seconde, et le test de la date recalculée ne distinguait plus rien.
    time.sleep(1.1)
    p.deposer("croissance", ENTETE_CROISSANCE, APRES)
    premier = automatisations.rejouer(p.racine, p.id, "suivi")
    corrections = {
        t["chemin"]: t["proposition"] for t in premier.get("textes", []) if t.get("proposition")
    }
    second = automatisations.rejouer(p.racine, p.id, "suivi", corrections=corrections)
    return {"projet": p, "premier": premier, "second": second, "ancienne": ancienne}


@pytest.fixture(scope="module")
def avertie_fige(tmp_path_factory: pytest.TempPathFactory) -> ProjetS29:
    p = ProjetS29(tmp_path_factory.mktemp("avertie") / "donnees")
    p.deposer("croissance", ENTETE_CROISSANCE, AVANT)
    p.interroger(EVOLUTION, SQL_EVOLUTION)
    # L'avertissement est écrit à la main : la spec 28 n'est pas nécessaire à ce test.
    p.ecrire_meta(
        EVOLUTION,
        # Spec 74 : une réserve démontrée (la classe décide), pas une hypothèse.
        avertissements=[{"code": "JOINTURE_DEMULTIPLIE", "texte": "jointure qui répète"}],
    )
    p.composer(demande_simple("Paris progresse de 5 %."))
    return p


def sans_fragments(texte: str) -> bool:
    bas = texte.lower()
    return not any(f in bas for f in FRAGMENTS_SENSIBLES)


def rejouer_scenario(
    tmp_path: Path,
    avant: list[tuple[str, float]],
    apres: list[tuple[str, float]],
    texte: str,
    sans_preuves: bool = False,
) -> dict[str, Any]:
    """Publie un support dont le commentaire est `texte`, l'automatise, redépose `apres`, rejoue."""
    p = ProjetS29(tmp_path / "donnees")
    p.deposer("croissance", ENTETE_CROISSANCE, avant)
    p.interroger(EVOLUTION, SQL_EVOLUTION)
    p.composer(demande_simple(texte))
    if sans_preuves:
        retirer_cles_s29(p.version() / "fiche.json", "preuves", "provenance", "confiance")
    automatisations.creer(p.racine, p.id, p.support, version=1, titre="Suivi")
    p.deposer("croissance", ENTETE_CROISSANCE, apres)
    resultat = automatisations.rejouer(p.racine, p.id, "suivi")
    assert resultat["etat"] == "textes_a_revoir", resultat
    return resultat


PROPOSITIONS = [
    pytest.param(
        "Lyon gagne 12 %.", lignes(12.0), lignes(9.0, 2.0), "Lyon gagne 9 %.", id="pourcentage"
    ),
    pytest.param(
        "Lyon gagne 12,5 % cette année.",
        lignes(12.5),
        lignes(9.0, 2.0),
        "Lyon gagne 9,0 % cette année.",
        id="decimales-et-virgule",
    ),
    pytest.param(
        "Lyon fait 310 € de marge.",
        lignes(310.0),
        lignes(400.0, 2.0),
        "Lyon fait 400 € de marge.",
        id="devise",
    ),
    pytest.param(
        "Lyon fait 1 234,5 € de marge.",
        lignes(1234.5),
        lignes(1987.5, 2.0),
        "Lyon fait 1 987,5 € de marge.",
        id="separateur-de-milliers",
    ),
    pytest.param(
        "Lyon gagne 12 %, contre 3 % pour Lille.",
        lignes(12.0),
        lignes(9.0, 3.0),
        "Lyon gagne 9 %, contre 3 % pour Lille.",
        id="un-autre-nombre-du-texte-n-est-pas-en-cause",
    ),
]

SANS_PROPOSITION = [
    pytest.param(
        "Lyon gagne 12 %.",
        lignes(12.0, extra=[("Nice", 12.0)]),
        lignes(9.0, 2.0, extra=[("Nice", 9.0)]),
        id="deux-cellules",
    ),
    pytest.param("Lyon gagne 12 %.", lignes(12.0), lignes(-9.0, 2.0), id="signe-inverse"),
    pytest.param(
        "Lyon recule de -12 %.", lignes(-12.0), lignes(9.0, 2.0), id="signe-inverse-negatif"
    ),
    pytest.param("Lyon pèse 12 k.", lignes(12000.0), lignes(9000.0, 2.0), id="suffixe-k"),
    pytest.param(
        "Lyon gagne 12 %.",
        lignes(12.0),
        [("Paris", 5.0), ("Villeurbanne", 9.0), ("Lille", 2.0)],
        id="repere-disparu",
    ),
    pytest.param(
        "Lyon gagne 12 %, Paris 5 %.",
        [("Paris", 5.0), ("Nice", 5.0), ("Lyon", 12.0), ("Lille", 3.0)],
        [("Paris", 7.0), ("Nice", 7.0), ("Lyon", 9.0), ("Lille", 2.0)],
        id="un-nombre-sur-deux-sans-proposition-donc-aucune",
    ),
]


# --- Aides reprises de test_spec_30.py ----------------------------------------


REGLAGES_s30 = {
    "MAX_REQUETES_CERTIFIEES": 100,
    "MAX_RELANCES_AU_DEPOT": 20,
    "MAX_EXEMPLES": 3,
    "MAX_EXEMPLES_CARACTERES": 2400,
    "MAX_QUEUE_CARACTERES": 6000,
    "MAX_ANALYSES_LISTEES": 50,
    "MAX_SOURCES_CARACTERES": 12_000,
    "MAX_GLOSSAIRE_CARACTERES": 8000,
}


@pytest.fixture
def reglages_s30(monkeypatch: pytest.MonkeyPatch) -> None:
    """Réglages de la spec (et budgets voisins) aux valeurs de la spec, posés explicitement."""
    for nom, valeur in REGLAGES_s30.items():
        monkeypatch.setattr(config, nom, valeur, raising=False)


LIGNES_STOCKS_S30: list[tuple[str, int]] = [("Paris", 12), ("Lyon", 7)]

CA_PAR_VILLE_CROISSANT = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca ASC"

CA_PAR_MOIS = "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois ORDER BY mois"

QUESTION = "quel est le CA net par mois"


def certifiees_s30() -> ModuleType:
    return importlib.import_module("constat.certifiees")


def csv_de_s30(lignes: Sequence[Sequence[Any]], entete: Sequence[str]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


class ProjetS30:
    """Le projet `ventes`, construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Ventes")["id"]
        assert self.id == "ventes"

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer_ventes(self, lignes: Sequence[Sequence[Any]] = LIGNES_VENTES_S22) -> dict:
        contenu = csv_de_s30(lignes, ("ville", "mois", "ca"))
        return projets.ajouter_source(self.racine, self.id, "ventes.csv", contenu)

    def deposer_magasins(self, lignes: Sequence[Sequence[Any]] = LIGNES_MAGASINS) -> dict:
        contenu = csv_de_s30(lignes, ("ville", "surface"))
        return projets.ajouter_source(self.racine, self.id, "magasins.csv", contenu)

    def deposer_stocks(self) -> dict:
        contenu = csv_de_s30(LIGNES_STOCKS_S30, ("ville", "quantite"))
        return projets.ajouter_source(self.racine, self.id, "stocks.csv", contenu)

    def interroger(self, id_analyse: str, sql: str, description: str = "") -> None:
        resultat = requetes.interroger(
            self.racine, self.id, sql, id_analyse, description or f"Analyse {id_analyse}"
        )
        assert resultat.ok, resultat.texte

    def meta(self, id_analyse: str) -> dict[str, Any]:
        chemin = self.dossier / "analyses" / f"{id_analyse}.json"
        return json.loads(chemin.read_text(encoding="utf-8"))

    def lignes_analyse(self, id_analyse: str) -> list[list[str]]:
        chemin = self.dossier / "analyses" / f"{id_analyse}.csv"
        return list(csv.reader(chemin.read_text(encoding="utf-8").splitlines()))

    def fichier_requete(self, id_analyse: str) -> Path:
        return self.dossier / "requetes" / f"{id_analyse}.json"

    def requete(self, id_analyse: str) -> dict[str, Any]:
        return json.loads(self.fichier_requete(id_analyse).read_text(encoding="utf-8"))

    def certifier(self, id_analyse: str, question: str = QUESTION) -> dict[str, Any]:
        return certifiees_s30().certifier(self.racine, self.id, id_analyse, question)

    def dater(self, id_analyse: str, quand: str) -> None:
        """Pose `certifiee_le` : l'ordre « plus récente d'abord » ne dépend pas de l'horloge."""
        contenu = self.requete(id_analyse)
        contenu["certifiee_le"] = quand
        self.fichier_requete(id_analyse).write_text(
            json.dumps(contenu, ensure_ascii=False), encoding="utf-8"
        )

    def etats(self) -> dict[str, str]:
        # Sans `etat`, une requête fraîchement certifiée compte comme à jour (voir l'en-tête).
        return {
            r["id"]: r.get("etat", "a_jour") for r in certifiees_s30().lister(self.racine, self.id)
        }

    def perimees(self) -> dict[str, list[str]]:
        return requetes.perimees(self.dossier)

    def instantane(self) -> dict[str, bytes]:
        return instantane_s30(self.dossier)


def instantane_s30(dossier: Path) -> dict[str, bytes]:
    return {
        str(f.relative_to(dossier)): f.read_bytes()
        for f in sorted(dossier.rglob("*"))
        if f.is_file()
    }


@pytest.fixture
def p(racine: Path) -> ProjetS30:
    """Deux sources déposées, trois analyses calculées (`ca-par-ville`, `ca-par-mois`,
    `surfaces`), aucune certifiée."""
    projet = ProjetS30(racine)
    projet.deposer_ventes()
    projet.deposer_magasins()
    projet.interroger("ca-par-ville", CA_PAR_VILLE, "CA par ville, en k€")
    projet.interroger("ca-par-mois", CA_PAR_MOIS, "CA par mois, en k€")
    projet.interroger("surfaces", SURFACES, "Surface des magasins, en m²")
    return projet


# --- Aides reprises de test_spec_32.py ----------------------------------------


ID_PROJET_S32 = "journal"

# Données reconnaissables : aucune de ces valeurs ne doit atteindre le journal.
VILLES_S32 = ["Quimperlé-7391", "Morlaix-4482", "Vannes-5527"]

CA = {"Quimperlé-7391": [1867530, 1901234], "Morlaix-4482": [2750913, 2688001]}

CA["Vannes-5527"] = [3319457, 3250666]

LIGNES_VENTES_S32 = [(v, f"2026-0{m + 1}", CA[v][m]) for v in VILLES_S32 for m in range(2)]

LIGNES_VENTES_REDEPOSEES = [(v, m, c + 10) for v, m, c in LIGNES_VENTES_S32]

PAR_VILLE_S32 = (
    "SELECT ville, sum(ca) AS total_marqueursqlzz FROM ventes GROUP BY ville ORDER BY ville"
)

DESCRIPTION_S32 = "Description marqueurdescriptionzz du CA par ville."

SQL_VIDE = "SELECT ville FROM ventes WHERE ville = 'Nulle-part'"

MARQUEURS_DONNEES = [
    *VILLES_S32,
    "1867530",
    "3250666",
    "marqueursqlzz",
    "marqueurdescriptionzz",
    "zzcommentairezz",
    "zzconclusionzz",
    "zzreecritzz",
    "marqueuradressezz",
]

DEMANDE_S32: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ca-par-ville",
                    "titre": "Quimperlé mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Quimperlé reste devant zzcommentairezz.",
                }
            ],
        }
    ],
    "conclusion": ["Renforcer Vannes zzconclusionzz"],
}


class ProjetS32:
    """Le projet `journal` : une source `ventes` aux données reconnaissables."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Journal")["id"]
        assert self.id == ID_PROJET_S32
        self.deposer_ventes()

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    @property
    def fichier(self) -> Path:
        return self.dossier / "journal.jsonl"

    def deposer_ventes(self, lignes: Sequence[Sequence[Any]] = LIGNES_VENTES_S32) -> None:
        projets.ajouter_source(
            self.racine, self.id, "ventes.csv", csv_de_s30(lignes, ("ville", "mois", "ca"))
        )

    def interroger(self, sql: str = PAR_VILLE_S32, id_: str = "ca-par-ville") -> Any:
        return requetes.interroger(self.racine, self.id, sql, id_, DESCRIPTION_S32)

    def evenements(self) -> list[dict[str, Any]]:
        if not self.fichier.exists():
            return []
        lignes = self.fichier.read_text(encoding="utf-8").splitlines()
        return [json.loads(ligne) for ligne in lignes if ligne.strip()]

    def du_type(self, type_: str) -> list[dict[str, Any]]:
        return [e for e in self.evenements() if e["type"] == type_]

    def composer(self, demande: dict[str, Any] | None = None) -> Any:
        return supports.composer(self.racine, self.id, copy.deepcopy(demande or DEMANDE_S32))

    def versions(self) -> list[str]:
        return sorted(p.name for p in (self.dossier / "supports" / SUPPORT_EDITION).glob("v*"))


@pytest.fixture
def projet_s32(racine: Path) -> ProjetS32:
    """Une source déposée, aucune analyse, aucun journal."""
    p = ProjetS32(racine)
    assert not p.fichier.exists()
    return p


@pytest.fixture
def avec_analyse(projet_s32: ProjetS32) -> ProjetS32:
    """Le projet avec l'analyse `ca-par-ville` ; le journal de cette préparation est effacé."""
    assert projet_s32.interroger().ok
    projet_s32.fichier.unlink(missing_ok=True)
    return projet_s32


@pytest.fixture
def publie_s32(avec_analyse: ProjetS32) -> ProjetS32:
    """`bilan-des-ventes` v1 publié par `composer` ; journal effacé."""
    resultat = avec_analyse.composer()
    assert resultat.ok, resultat.texte
    avec_analyse.fichier.unlink(missing_ok=True)
    return avec_analyse


def agir(racine: Path, **entree: Any) -> dict[str, Any]:
    return build_graphe_projet(racine).invoke(entree)


def scenario_prive(p: ProjetS32, avec_support: bool) -> None:
    """Une requête, des refus, un avis, et un support puis une réécriture."""
    assert p.interroger().ok
    p.interroger(SQL_VIDE, "refus-vide")
    p.interroger("SELEC ville", "refus-sql")
    p.composer({**DEMANDE_S32, "conclusion": ["Quimperlé fait 999 millions zzconclusionzz"]})
    agir(
        p.racine,
        action="donner_avis",
        projet=p.id,
        fil="fil-prive",
        message="message-1",
        avis="haut",
        motif="",
        cible="reponse",
    )
    if avec_support:
        assert p.composer().ok
        supports.modifier_textes(
            p.racine,
            p.id,
            SUPPORT_EDITION,
            1,
            [{"chemin": COMMENTAIRE, "texte": "Quimperlé garde la tête zzreecritzz."}],
        )


def verifier_confidentialite(p: ProjetS32) -> None:
    brut = p.fichier.read_text(encoding="utf-8")
    for marqueur in MARQUEURS_DONNEES:
        assert marqueur not in brut, marqueur
    assert "SELECT" not in brut.upper()
    assert " FROM " not in brut.upper()


@pytest.fixture(params=["dossier"])
def journal_inecrivable(request, projet_s32: ProjetS32) -> ProjetS32:
    """Un `journal.jsonl` sur lequel l'ajout échoue : un dossier, ou un fichier en lecture seule
    (ignoré si l'on est root, qui écrit malgré les droits)."""
    if request.param == "dossier":
        projet_s32.fichier.mkdir()
    else:
        if os.geteuid() == 0:
            pytest.skip("root écrit malgré la lecture seule")
        projet_s32.fichier.write_text("", encoding="utf-8")
        projet_s32.fichier.chmod(0o444)
    return projet_s32


# --- Aides reprises de test_spec_40.py ----------------------------------------


SQL_PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"


def fil(nom: str = "fil-40") -> RunnableConfig:
    return {"configurable": {"thread_id": nom}}


def question(texte: str, id_projet: str | None, agent: str | None = None) -> dict[str, Any]:
    entree: dict[str, Any] = {"messages": [{"role": "user", "content": texte}], "projet": id_projet}
    if agent is not None:
        entree["agent_utilisateur"] = agent
    return entree


def etat_du_fil(graphe: Any, config_fil: RunnableConfig) -> dict[str, Any]:
    return dict(graphe.get_state(config_fil).values)


def chiffres_du_tour(graphe: Any, config_fil: RunnableConfig) -> dict[str, Any]:
    etat = etat_du_fil(graphe, config_fil)
    assert "chiffres_du_tour" in etat, f"clé `chiffres_du_tour` absente de l'état : {list(etat)}"
    valeur = etat["chiffres_du_tour"]
    assert isinstance(valeur, dict), f"`chiffres_du_tour` doit être un dict, reçu {valeur!r}"
    return valeur


def appel_interroger(
    appel_outil: Any,
    id_analyse: str = "ca-par-ville",
    sql: str = SQL_PAR_VILLE,
    description: str = "CA par ville",
) -> AIMessage:
    return appel_outil("interroger", {"sql": sql, "id": id_analyse, "description": description})


# --- Aides reprises de test_spec_47.py ----------------------------------------


TITRE_DIAPO_0 = "sections[0].diapositives[0].titre"

COMMENTAIRE_0 = "sections[0].diapositives[0].commentaire"

TITRE_DIAPO_1 = "sections[0].diapositives[1].titre"

# Valeur de cellule non sensible présente dans `ventes` et dans l'analyse, mais jamais dans les
# titres, commentaires ni SQL : prouve que la méthode n'exporte aucune valeur de cellule.
VILLE_CELLULE_TEMOIN = "CarcassonneTemoin47"

LIGNES_VENTES_S47: list[tuple[str, str, int]] = [
    ("2026-01-15", "Paris", 420),
    ("2026-02-15", "Lyon", 310),
    ("2026-03-15", VILLE_CELLULE_TEMOIN, 180),
]

LIGNES_VENTES_MODIFIEES: list[tuple[str, str, int]] = [
    ("2026-01-15", "Paris", 420),
    ("2026-02-15", "Lyon", 400),
    ("2026-03-15", VILLE_CELLULE_TEMOIN, 180),
]

LIGNES_VENTES_PLUS_DE_LIGNES: list[tuple[str, str, int]] = [
    *LIGNES_VENTES_S47,
    ("2026-03-28", "Bordeaux", 250),
]

LIGNES_MAGASINS_S47: list[tuple[str, int]] = [
    ("Paris", 1200),
    ("Lyon", 900),
    (VILLE_CELLULE_TEMOIN, 600),
]

LIGNES_STOCKS_MODIFIES: list[tuple[str, int]] = [("Paris", 99), ("Lyon", 7)]

SQL_CA_PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"

SQL_CA_MOYEN = "SELECT ville, avg(ca) AS ca_moyen FROM ventes GROUP BY ville ORDER BY ca_moyen DESC"

SQL_SURFACES = "SELECT ville, surface FROM magasins ORDER BY surface DESC"

DEMANDE_BASE_S47: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ca-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris atteint 420, devant Lyon.",
                },
                {
                    "analyse": "surfaces",
                    "titre": "Paris a le plus grand magasin",
                    "sous_titre": "Surface en m²",
                    "polarite": "NEUTRAL_CATEGORICAL",
                },
            ],
        }
    ],
    "conclusion": ["Suivre les magasins régionaux"],
}

# Projet sensible pour tester le masquage des constantes SQL et des cellules dans la méthode.
EMAIL_FILTRE = "zoe.marchal@exemple.fr"

EMAIL_AUTRE = "leo.brunet@exemple.fr"

SALAIRE_FILTRE = "48213"

SALAIRE_AUTRE = "51977"

LIGNES_CLIENTS: list[tuple[str, str, int, int]] = [
    (EMAIL_FILTRE, "Quimper", 48213, 10),
    (EMAIL_AUTRE, "Brest", 51977, 30),
    ("ines.garnier@exemple.fr", "Nantes", 39751, 20),
    ("hugo.lemaire@exemple.fr", "Brest", 44059, 40),
]

SQL_CLIENTS_FILTRE = (
    f"SELECT ville, count(*) AS nb, avg(ca) AS ca_moyen FROM clients "
    f"WHERE email <> '{EMAIL_FILTRE}' AND salaire < {SALAIRE_FILTRE} AND ville <> 'Nantes' "
    f"GROUP BY ville ORDER BY nb DESC"
)

DEMANDE_CLIENTS_S47: dict[str, Any] = {
    "titre": "Suivi des clients",
    "sections": [
        {
            "titre": "Répartition",
            "diapositives": [
                {
                    "analyse": "clients-filtres",
                    "titre": "Brest concentre les clients",
                    "sous_titre": "Effectif et CA moyen",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Le CA moyen reste stable.",
                }
            ],
        }
    ],
    "conclusion": ["Poursuivre le suivi"],
}


def comparer_versions(
    racine: Path, projet: str, support: str, version_a: int, version_b: int
) -> dict[str, Any]:
    return importlib.import_module("constat.supports").comparer_versions(
        racine, projet, support, version_a, version_b
    )


def restaurer(racine: Path, projet: str, support: str, version: int) -> dict[str, Any]:
    return importlib.import_module("constat.supports").restaurer(racine, projet, support, version)


def methode(racine: Path, projet: str, support: str, version: int) -> str:
    return importlib.import_module("constat.supports").methode(racine, projet, support, version)


def date_heure_utc(valeur: Any) -> datetime:
    """Date-heure ISO 8601 avec décalage UTC explicite."""
    assert isinstance(valeur, str) and valeur.strip(), f"date ISO attendue, reçu {valeur!r}"
    dt = datetime.fromisoformat(valeur)
    decalage = dt.utcoffset()
    assert decalage is not None, f"décalage absent : {valeur!r}"
    assert decalage.total_seconds() == 0, f"UTC attendu : {valeur!r}"
    return dt


def instantane_s47(dossier: Path) -> dict[str, bytes]:
    """Tous les fichiers sous `dossier`, par chemin relatif."""
    if not dossier.exists():
        return {}
    return {
        str(f.relative_to(dossier)): f.read_bytes()
        for f in sorted(dossier.rglob("*"))
        if f.is_file()
    }


def texte_par_chemin(resultat: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {t["chemin"]: t for t in resultat["textes"]}


def analyse_par_id(resultat: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {a["id"]: a for a in resultat["analyses"]}


class ProjetS47:
    """Projet construit par l'interface publique."""

    def __init__(
        self, racine: Path, nom: str = "Ventes 47", id_projet: str | None = None, support: str = ""
    ) -> None:
        self.racine = racine
        self.id = id_projet or projets.creer_projet(racine, nom)["id"]
        self.support = support or SUPPORT_EDITION

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, table: str, entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> dict:
        return projets.ajouter_source(
            self.racine, self.id, f"{table}.csv", csv_de_rl3d(entete, lignes)
        )

    def interroger(self, id_analyse: str, sql: str, description: str) -> None:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte

    def composer(self, demande: dict[str, Any]) -> dict[str, Any]:
        resultat = supports.composer(self.racine, self.id, copy.deepcopy(demande))
        assert resultat.ok, resultat.texte
        assert resultat.fiche is not None
        self.support = resultat.fiche["support"]
        return resultat.fiche

    def version(self, numero: int, support: str | None = None) -> Path:
        return self.dossier / "supports" / (support or self.support) / f"v{numero}"

    def fiche(self, numero: int, support: str | None = None) -> dict[str, Any]:
        return json.loads(
            (self.version(numero, support) / "fiche.json").read_text(encoding="utf-8")
        )

    def rejeu(self, numero: int, support: str | None = None) -> dict[str, Any]:
        return json.loads(
            (self.version(numero, support) / "rejeu.json").read_text(encoding="utf-8")
        )

    def html(self, numero: int, support: str | None = None) -> str:
        """Le texte de `support.json` de la version (spec 55 : il remplace `index.html`)."""
        return (self.version(numero, support) / "support.json").read_text(encoding="utf-8")

    def versions(self, support: str | None = None) -> list[str]:
        dossier = self.dossier / "supports" / (support or self.support)
        return sorted(p.name for p in dossier.glob("v*")) if dossier.exists() else []

    def graphe(self, **entree: Any) -> dict[str, Any]:
        return build_graphe_projet(self.racine).invoke({"projet": self.id, **entree})


def copie_s47(source: ProjetS47, tmp_path: Path) -> ProjetS47:
    racine = tmp_path / "donnees"
    shutil.copytree(source.racine, racine)
    return ProjetS47(racine, id_projet=source.id, support=source.support)


def construire_base_s47(racine: Path) -> ProjetS47:
    """Trois sources (`ventes` datée, `magasins`, `stocks` non lue), trois analyses, support v1."""
    p = ProjetS47(racine, "Ventes 47")
    p.deposer("ventes", ("date", "ville", "ca"), LIGNES_VENTES_S47)
    p.deposer("magasins", ("ville", "surface"), LIGNES_MAGASINS_S47)
    p.deposer("stocks", ("ville", "quantite"), LIGNES_STOCKS_S30)
    p.interroger("ca-par-ville", SQL_CA_PAR_VILLE, "Chiffre d'affaires par ville")
    p.interroger("ca-moyen", SQL_CA_MOYEN, "CA moyen par ville (sans effectif)")
    p.interroger("surfaces", SQL_SURFACES, "Surface des magasins")
    p.composer(DEMANDE_BASE_S47)
    return p


def construire_sensible_s47(racine: Path) -> ProjetS47:
    """Projet avec colonnes sensibles (`email`, `salaire`) et requête qui filtre dessus."""
    p = ProjetS47(racine, "Clients 47")
    p.deposer("clients", ("email", "ville", "salaire", "ca"), LIGNES_CLIENTS)
    contrat = contrats.lire_contrat(racine, p.id, "clients")
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] in {"email", "salaire"}
    contrats.definir_contrat(racine, p.id, "clients", contrat)
    p.interroger("clients-filtres", SQL_CLIENTS_FILTRE, "Clients filtrés par ville")
    p.composer(DEMANDE_CLIENTS_S47)
    return p


@pytest.fixture(scope="module")
def base_figee(tmp_path_factory: pytest.TempPathFactory) -> ProjetS47:
    return construire_base_s47(tmp_path_factory.mktemp("base47") / "donnees")


@pytest.fixture
def projet_s47(base_figee: ProjetS47, tmp_path: Path) -> ProjetS47:
    return copie_s47(base_figee, tmp_path)


@pytest.fixture(scope="module")
def sensible_fige(tmp_path_factory: pytest.TempPathFactory) -> ProjetS47:
    return construire_sensible_s47(tmp_path_factory.mktemp("sensible47") / "donnees")


@pytest.fixture
def projet_sensible(sensible_fige: ProjetS47, tmp_path: Path) -> ProjetS47:
    return copie_s47(sensible_fige, tmp_path)


def _automatisation_ouverte(projet: ProjetS47, id_auto: str = "bilan") -> dict[str, Any]:
    ouvert = projets.ouvrir_projet(projet.racine, projet.id)
    (auto,) = [a for a in ouvert["automatisations"] if a["id"] == id_auto]
    return auto


# --- Aides reprises de test_spec_51.py ----------------------------------------


# Document en cinq sections (5 passages) : `4,2 M€` apparaît au passage 3 ET au passage 5 ;
# `7,8 M€` figure aussi dans le document pour tester les bornes de phrase.
TEXTE_PLAN_S51 = (
    "## Introduction\n\n"
    + ("Le plan stratégique présente les priorités commerciales du réseau national. " * 6)
    + "\n\n## Contexte du marché\n\n"
    + ("La demande évolue sur l'ensemble des régions couvertes par les agences. " * 6)
    + "\n\n## Objectifs commerciaux\n\n"
    + "L'objectif du plan est fixé à 4,2 M€ sur le périmètre France. "
    + "Le budget d'investissement annexe s'élève à 7,8 M€.\n\n"
    + "## Organisation\n\n"
    + ("Chaque direction régionale suit un calendrier trimestriel dédié. " * 6)
    + "\n\n## Rappel de la cible\n\n"
    + "La cible retenue reste de 4,2 M€ pour la fin d'exercice.\n"
)

CSV_CLIENTS_S51 = (
    b"email,ville,ca\nzoe.marchal@exemple.fr,Quimper,120\nleo.brunet@exemple.fr,Brest,240\n"
)


def composer_s51(
    racine: Path,
    id_projet: str,
    demande: dict[str, Any],
    *,
    documents: Sequence[str] | None = None,
) -> Any:
    """Appelle `supports.composer` avec l'argument `documents` de la spec 51, chargé à l'appel."""
    module = importlib.import_module("constat.supports")
    if documents is None:
        return module.composer(racine, id_projet, copy.deepcopy(demande))
    return module.composer(racine, id_projet, copy.deepcopy(demande), documents=list(documents))


def demande_avec_s51(**modifications: Any) -> dict[str, Any]:
    """Une copie de `DEMANDE_BASE` avec des champs remplacés sur la 1re diapositive ou le support."""
    d = copy.deepcopy(DEMANDE_BASE)
    for cle, valeur in modifications.items():
        if cle in ("titre_support",):
            d["titre"] = valeur
        elif cle == "sous_titre_support":
            d["sous_titre"] = valeur
        elif cle == "titre_section":
            d["sections"][0]["titre"] = valeur
        elif cle == "conclusion":
            d["conclusion"] = valeur
        else:
            d["sections"][0]["diapositives"][0][cle] = valeur
    return d


def nombre_de(fiche: dict[str, Any], chemin: str, motif: str) -> dict[str, Any]:
    """L'unique entrée de `preuves` pour `chemin` dont `nombre` contient `motif`.

    Un repère comme `@plan-2026` (ou son titre `(Plan 2026)`) contient une année `2026` qui peut
    apparaître en plus comme `exempte` selon que le repère est masqué avant `preuves` ou non :
    sélectionner par `motif` évite d'imposer ce détail non fixé par la spec.
    """
    trouves = [n for n in nombres_de_s29(fiche, chemin) if motif in str(n["nombre"])]
    assert len(trouves) == 1, (
        f"{motif!r} introuvable ou ambigu dans {nombres_de_s29(fiche, chemin)!r}"
    )
    return trouves[0]


class ProjetS51:
    """Projet construit par l'interface publique (`ventes`, analyse `ca-par-ville`, documents)."""

    def __init__(self, racine: Path, nom: str = "Ventes 51") -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, nom)["id"]
        projets.ajouter_source(
            racine, self.id, "ventes.csv", csv_de_rl3d(("ville", "mois", "ca"), LIGNES_VENTES_S22)
        )
        res = requetes.interroger(racine, self.id, SQL_CA, "ca-par-ville", "CA par ville, en k€")
        assert res.ok, res.texte

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer_doc(
        self,
        nom_fichier: str,
        texte: str,
        *,
        titre: str,
        stale_after: str | None = None,
    ) -> dict[str, Any]:
        fiche = connaissances.ajouter_document(
            self.racine, self.id, nom_fichier, texte.encode("utf-8")
        )
        entete: dict[str, Any] = {
            "title": titre,
            "description": "",
            "tags": [],
            "tables": [],
            "status": "stable",
        }
        if stale_after is not None:
            entete["stale_after"] = stale_after
        connaissances.definir_entete(self.racine, self.id, fiche["id"], entete)
        return connaissances.lire_document(self.racine, self.id, fiche["id"])

    def premier_passage(self, id_doc: str, motif: str) -> int:
        for passage in connaissances.passages(self.racine, self.id, id_doc):
            if motif in passage["texte"]:
                return int(passage["n"])
        raise AssertionError(f"{motif!r} absent des passages de {id_doc}")

    def version(self, support: str, numero: int = 1) -> Path:
        return self.dossier / "supports" / support / f"v{numero}"

    def lire_json(self, support: str, numero: int, nom: str) -> dict[str, Any]:
        return json.loads((self.version(support, numero) / nom).read_text(encoding="utf-8"))

    def rien_publie(self) -> bool:
        dossier = self.dossier / "supports"
        if not dossier.exists():
            return True
        return list(dossier.glob("*/v*")) == [] and list(dossier.rglob("support.json")) == []


@pytest.fixture
def projet_s51(racine: Path) -> ProjetS51:
    p = ProjetS51(racine)
    p.deposer_doc("plan-2026.md", TEXTE_PLAN_S51, titre="Plan 2026")
    return p


def preuve_de(resolu: dict[str, Any]) -> dict[str, Any]:
    """La première diapositive de preuve d'un support (spec 55)."""
    return next(d for d in resolu["diapositives"] if d["gabarit"] == "preuve")


# --- Aides reprises de test_spec_52.py ----------------------------------------


SUPPORT_S52 = "bilan-ventes"

ANALYSE_VILLES = "ventes-par-ville"

ANALYSE_MOIS = "ca-par-mois"

EMAILS_S52 = (
    "zoe.marchal@exemple.fr",
    "leo.brunet@exemple.fr",
    "ines.garnier@exemple.fr",
    "hugo.lemaire@exemple.fr",
)

SALAIRES_S52 = ("48213", "51977", "39751", "44059")

CSV_VENTES_S52 = (
    "ville,mois,ca,contact,salaire\n"
    f"Paris,2026-01,150,{EMAILS_S52[0]},{SALAIRES_S52[0]}\n"
    f"Paris,2026-02,160,{EMAILS_S52[1]},{SALAIRES_S52[1]}\n"
    f"Lyon,2026-01,100,{EMAILS_S52[2]},{SALAIRES_S52[2]}\n"
    f"Lyon,2026-02,102,{EMAILS_S52[3]},{SALAIRES_S52[3]}\n"
).encode()

LIGNES_VILLES = [
    {"ville": "Paris", "ca": "310"},
    {"ville": "Lyon", "ca": "202"},
]

LIGNES_MOIS = [
    {"mois": "2026-01", "ca": "250"},
    {"mois": "2026-02", "ca": "262"},
]

SQL_VILLES = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"

SQL_MOIS = "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois ORDER BY mois"


class FauxModeleRelecture(BaseChatModel):
    """Rend les réponses prévues, dans l'ordre. Garde `outils_lies`, `recus` et `appels`."""

    reponses: list[AIMessage] = Field(default_factory=list)
    appels: int = 0
    recus: list[list[BaseMessage]] = Field(default_factory=list)
    outils_lies: list[str] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "faux-modele-relecture"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "FauxModeleRelecture":
        self.outils_lies = [convert_to_openai_tool(t)["function"]["name"] for t in tools]
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        self.appels += 1
        self.recus.append(list(messages))
        return ChatResult(generations=[ChatGeneration(message=self.reponses.pop(0))])


def proposer(
    args: Any,
    nom: str = "proposer",
    usage: tuple[int, int] | None = None,
    n: int = 1,
) -> AIMessage:
    meta: UsageMetadata | None = None
    if usage is not None:
        entree, sortie = usage
        meta = UsageMetadata(
            input_tokens=entree, output_tokens=sortie, total_tokens=entree + sortie
        )
    return AIMessage(
        content="",
        tool_calls=[{"name": nom, "args": args, "id": f"appel-{n}", "type": "tool_call"}],
        usage_metadata=meta,
    )


def modele(*reponses: AIMessage) -> FauxModeleRelecture:
    return FauxModeleRelecture(reponses=list(reponses))


def _csv_bytes(lignes: Sequence[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    ecrivain = csv.DictWriter(buf, fieldnames=list(lignes[0]))
    ecrivain.writeheader()
    ecrivain.writerows(lignes)
    return buf.getvalue().encode("utf-8")


def _ecrire_analyse(
    dossier_projet: Path,
    id_analyse: str,
    lignes: Sequence[dict[str, Any]],
    *,
    sql: str,
    description: str,
    choix: dict[str, Any] | None = None,
    avertissements: list[dict[str, str]] | None = None,
    colonnes_hors_donnees: list[str] | None = None,
) -> None:
    analyses = dossier_projet / "analyses"
    analyses.mkdir(parents=True, exist_ok=True)
    (analyses / f"{id_analyse}.csv").write_bytes(_csv_bytes(lignes))
    meta: dict[str, Any] = {
        "sql": sql,
        "description": description,
        "choix": choix or {},
        "avertissements": avertissements or [],
    }
    if colonnes_hors_donnees:
        meta["colonnes_hors_donnees"] = colonnes_hors_donnees
    (analyses / f"{id_analyse}.json").write_text(
        json.dumps(meta, ensure_ascii=False), encoding="utf-8"
    )


def demande_nominale(
    *,
    titre_support: str = "Bilan des ventes",
    titre_0: str = "Paris mène largement les ventes",
    comm_0: str = "Paris réalise 310 k€ contre 202 k€ pour Lyon.",
    titre_1: str = "Forte hausse du chiffre d'affaires",
    conclusion: list[str] | None = None,
    annexes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    diapositives: list[dict[str, Any]] = [
        {
            "analyse": ANALYSE_VILLES,
            "titre": titre_0,
            "sous_titre": "CA en k€, début 2026",
            "polarite": "HIGHER_IS_BETTER",
            "commentaire": comm_0,
        },
        {
            "analyse": ANALYSE_MOIS,
            "titre": titre_1,
            "sous_titre": "CA mensuel en k€",
            "polarite": "HIGHER_IS_BETTER",
        },
        *(annexes or []),
    ]
    return {
        "titre": titre_support,
        "sous_titre": "Périmètre France, janvier à février 2026",
        "sections": [{"titre": "Résultats", "diapositives": diapositives}],
        "conclusion": conclusion or ["Renforcer la prospection à Lyon."],
    }


def ecrire_support_s52(
    racine: Path,
    id_projet: str,
    *,
    support: str = SUPPORT_S52,
    version: int = 1,
    demande: dict[str, Any] | None = None,
    analyses: dict[str, tuple[Sequence[dict[str, Any]], dict[str, Any]]] | None = None,
    avec_rejeu: bool = True,
    sens: list[dict[str, Any]] | None = None,
    avertissements_kit: list[str] | None = None,
    textes_non_verifies: list[dict[str, Any]] | None = None,
    preuves: list[dict[str, Any]] | None = None,
) -> Path:
    """Écrit une version complète de support sur disque (`rejeu.json`, `fiche.json`, `donnees/`)."""
    dossier_projet = racine / "projets" / id_projet
    demande_ = demande if demande is not None else demande_nominale()
    analyses_ = (
        analyses
        if analyses is not None
        else {
            ANALYSE_VILLES: (
                LIGNES_VILLES,
                {
                    "sql": SQL_VILLES,
                    "description": "Chiffre d'affaires cumulé par ville",
                    "choix": {"agregats": ["sum(ca)"]},
                    "avertissements": [],
                },
            ),
            ANALYSE_MOIS: (
                LIGNES_MOIS,
                {
                    "sql": SQL_MOIS,
                    "description": "Évolution mensuelle du chiffre d'affaires",
                    "choix": {"filtres": ["mois >= '2026-01'"]},
                    "avertissements": [
                        {"code": "PETIT_EFFECTIF", "texte": "Deux mois seulement observés."}
                    ],
                },
            ),
        }
    )
    dossier_version = dossier_projet / "supports" / support / f"v{version}"
    dossier_donnees = dossier_version / "donnees"
    dossier_donnees.mkdir(parents=True, exist_ok=True)
    requetes_rejeu: list[dict[str, Any]] = []
    provenance_analyses: list[dict[str, Any]] = []
    for id_analyse, (lignes, meta) in analyses_.items():
        _ecrire_analyse(
            dossier_projet,
            id_analyse,
            lignes,
            sql=meta["sql"],
            description=meta["description"],
            choix=meta.get("choix"),
            avertissements=meta.get("avertissements"),
            colonnes_hors_donnees=meta.get("colonnes_hors_donnees"),
        )
        (dossier_donnees / f"{id_analyse}.csv").write_bytes(_csv_bytes(lignes))
        requetes_rejeu.append(
            {"id": id_analyse, "sql": meta["sql"], "description": meta["description"]}
        )
        provenance_analyses.append(
            {
                "id": id_analyse,
                "calculee_le": "2026-02-28T10:00:00+00:00",
                "certifiee": False,
                "avertissements": meta.get("avertissements") or [],
            }
        )
    if avec_rejeu:
        rejeu = {
            "demande": demande_,
            "requetes": requetes_rejeu,
            "sources": {
                "ventes": [{"nom": "ville", "type": "texte"}, {"nom": "ca", "type": "nombre"}]
            },
            "textes_saisis": [],
        }
        (dossier_version / "rejeu.json").write_text(
            json.dumps(rejeu, ensure_ascii=False), encoding="utf-8"
        )
    fiche: dict[str, Any] = {
        "support": support,
        "version": version,
        "titre": demande_["titre"],
        "diapositives": sum(len(s["diapositives"]) for s in demande_["sections"]),
        "avertissements": avertissements_kit or [],
        "preuves": preuves or [],
        "provenance": {
            "sources": [],
            "analyses": provenance_analyses,
            "outils": {"duckdb": "1.0.0", "kit_charts": "1.3.0"},
        },
        "confiance": "verifie",
    }
    if sens is not None:
        fiche["sens"] = sens
    if textes_non_verifies:
        fiche["textes_non_verifies"] = textes_non_verifies
        fiche["confiance"] = "non_verifie"
    (dossier_version / "fiche.json").write_text(
        json.dumps(fiche, ensure_ascii=False), encoding="utf-8"
    )
    (dossier_version / "index.html").write_text("<html><body>ok</body></html>", encoding="utf-8")
    return dossier_version


def rejete(rejets: list[str], *mots: str) -> bool:
    return any(all(mot in str(r) for mot in mots) for r in rejets)


@pytest.fixture
def assistant() -> ModuleType:
    return importlib.import_module("constat.assistant")


@pytest.fixture
def racine_s52(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    dossier = tmp_path / "donnees"
    dossier.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", dossier, raising=False)
    return dossier


@pytest.fixture
def projet_support(racine_s52: Path) -> str:
    """Projet avec source `ventes` (`contact` et `salaire` sensibles), un événement daté et un
    support `bilan-ventes` v1."""
    id_projet = projets.creer_projet(racine_s52, "Ventes 2026")["id"]
    projets.definir_glossaire(
        racine_s52, id_projet, "Le CA net (marqueur-glossaire-qzx) est en k€."
    )
    projets.ajouter_source(racine_s52, id_projet, "ventes.csv", CSV_VENTES_S52)
    contrat = contrats.lire_contrat(racine_s52, id_projet, "ventes")
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] in {"contact", "salaire"}
    contrats.definir_contrat(racine_s52, id_projet, "ventes", contrat)
    evenements.definir(
        racine_s52,
        id_projet,
        [
            {
                "debut": "2026-02",
                "fin": "2026-02",
                "titre": "Campagne promotionnelle de février",
                "description": "Remise de lancement en magasin.",
            },
            {
                "debut": "2024-06",
                "fin": "2024-06",
                "titre": "Événement ancien hors période",
                "description": "Ne recoupe pas janvier-février 2026.",
            },
        ],
    )
    ecrire_support_s52(racine_s52, id_projet)
    return id_projet


# --- Aides reprises de test_spec_55_bascule.py ----------------------------------------


MARQUE = {
    "name": "Acme",
    "isDark": False,
    "colors": {"primary": "#0B3D91", "text": "#1A1A1A", "background": "#FFFFFF"},
    "fonts": {"heading": "Montserrat", "body": "Inter"},
}

LOGO_A = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="120" viewBox="0 0 400 120">'
    b'<rect width="400" height="120" fill="#0B3D91"/></svg>'
)

LOGO_B = LOGO_A.replace(b"#0B3D91", b"#112233")

CSV_VENTES_S55_BASCULE = (
    b"ville,mois,ca\n"
    b"Paris,2026-01,150\nParis,2026-02,130\nParis,2026-04,140\n"
    b"Lyon,2026-01,100\nLyon,2026-02,110\nLyon,2026-04,100\n"
    b"Lille,2026-01,60\nLille,2026-02,50\nLille,2026-04,70\n"
)

# Mois dans le désordre, mars absent : le tri et la période manquante sont faits à la lecture.
SQL_MOIS_S55_BASCULE = "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois ORDER BY ca"

GRAPHIQUE = "sections[0].diapositives[0].graphiques[0]"

DEMANDE_S55_BASCULE: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre 2026",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ventes-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris fait 420, loin devant Lille.",
                },
                {
                    "analyse": "ca-mensuel",
                    "titre": "Le CA progresse en avril",
                    "sous_titre": "CA mensuel en k€",
                    "polarite": "HIGHER_IS_BETTER",
                },
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}


class ProjetS55Bascule:
    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Ventes")["id"]
        projets.ajouter_source(racine, self.id, "ventes.csv", CSV_VENTES_S55_BASCULE)
        self.libelles()
        self.interroger("ventes-par-ville", SQL_VILLES)
        self.interroger("ca-mensuel", SQL_MOIS_S55_BASCULE)
        self.support = "bilan-des-ventes"

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def interroger(self, id_analyse: str, sql: str) -> None:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, "Analyse")
        assert resultat.ok, resultat.texte

    def composer(self, demande: dict[str, Any] | None = None) -> dict[str, Any]:
        resultat = supports.composer(
            self.racine, self.id, copy.deepcopy(demande or DEMANDE_S55_BASCULE)
        )
        assert resultat.ok, resultat.texte
        assert resultat.fiche is not None
        return resultat.fiche

    def version(self, numero: int = 1) -> Path:
        return self.dossier / "supports" / self.support / f"v{numero}"

    def json_de(self, numero: int, nom: str) -> Any:
        return json.loads((self.version(numero) / nom).read_text(encoding="utf-8"))

    def graphe(self, **entree: Any) -> dict[str, Any]:
        return build_graphe_projet(self.racine).invoke({"projet": self.id, **entree})

    def lire(self, numero: int = 1) -> dict[str, Any]:
        sortie = self.graphe(action="lire_support", support=self.support, version=numero)
        assert sortie["ok"], sortie["erreur"]
        return sortie["resultat"]

    def marque(self, logo: bytes | None = LOGO_A) -> None:
        contenu = json.dumps(MARQUE).encode()
        projets.definir_marque(self.racine, self.id, "marque.json", contenu)
        if logo is not None:
            projets.definir_logo(self.racine, self.id, "logo.svg", logo)

    def sensible(self, *noms: str) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, "ventes")
        for colonne in contrat["colonnes"]:
            colonne["sensible"] = colonne["nom"] in noms
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat)

    def libelles(self, **par_nom: str) -> None:
        """Les libellés du contrat (vides par défaut : le prérempli dit le type, « Montant »)."""
        contrat = contrats.lire_contrat(self.racine, self.id, "ventes")
        for colonne in contrat["colonnes"]:
            colonne["libelle"] = par_nom.get(colonne["nom"], "")
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat)


@pytest.fixture
def p_s55_bascule(tmp_path: Path) -> ProjetS55Bascule:
    return ProjetS55Bascule(tmp_path / "donnees")


def graphiques(support: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        g["chemin"]: g
        for d in support["diapositives"]
        if d["gabarit"] == "preuve"
        for g in d["graphiques"]
    }


def changer(p: ProjetS55Bascule, composition: str, chemin: str = GRAPHIQUE) -> dict[str, Any]:
    return p.graphe(
        action="changer_composition", support=p.support, chemin=chemin, composition=composition
    )


def composition_de(p: ProjetS55Bascule, numero: int, chemin: str = GRAPHIQUE) -> tuple[str, str]:
    graphique = graphiques(p.json_de(numero, "support.json"))[chemin]
    return graphique["composition"], graphique["choisie_par"]


def _imposer(p: ProjetS55Bascule, composition: str, origine: str) -> None:
    rejeu = p.json_de(1, "rejeu.json")
    rejeu["compositions"][GRAPHIQUE] = composition
    rejeu["origines"][GRAPHIQUE] = origine
    (p.version() / "rejeu.json").write_text(json.dumps(rejeu), encoding="utf-8")


# --- Aides reprises de test_spec_55_controles.py ----------------------------------------


# `ventes-par-ville` : Paris 420, Lyon 310, Lille 180 ; `ca-mensuel` : 310, 290, 310.
DEMANDE_S55_CONTROLES: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre 2026",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ventes-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris fait 420, loin devant Lille.",
                },
                {
                    "analyse": "ca-mensuel",
                    "titre": "Le CA progresse en mars",
                    "sous_titre": "CA mensuel en k€",
                    "polarite": "HIGHER_IS_BETTER",
                },
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}


def demande_s55_controles(**support: Any) -> dict[str, Any]:
    d = copy.deepcopy(DEMANDE_S55_CONTROLES)
    d.update(support)
    return d


def diapo(n: int = 0, **champs: Any) -> dict[str, Any]:
    d = copy.deepcopy(DEMANDE_S55_CONTROLES)
    d["sections"][0]["diapositives"][n].update(champs)
    return d


def titre_de(n: int) -> str:
    """Un titre-constat de `n` caractères, sans chiffre."""
    return ("Paris mène les ventes " + "x" * 300)[:n]


def mots(n: int, debut: str = "Paris reste devant Lille") -> str:
    """Un texte de `n` mots (séparés par des espaces), sans chiffre."""
    tete = debut.split()
    return " ".join([*tete, *["nettement"] * (n - len(tete))])


def composer_s55_controles(p: Any, d: dict[str, Any], **options: Any) -> Any:
    return supports.composer(p.racine, p.id, copy.deepcopy(d), **options)


def evenements_s55_controles(p: Any) -> list[dict[str, Any]]:
    fichier = p.dossier / "journal.jsonl"
    if not fichier.exists():
        return []
    return [json.loads(ligne) for ligne in fichier.read_text(encoding="utf-8").splitlines()]


def sans_familles(details: dict[str, Any]) -> dict[str, Any]:
    """Spec 85 : un refus journalise aussi la liste de ses familles de fautes (des noms, au moins
    un) ; le reste du détail se compare comme avant."""
    familles = details.get("familles")
    assert isinstance(familles, list) and familles, details
    assert all(isinstance(f, str) for f in familles), details
    return {k: v for k, v in details.items() if k != "familles"}


def refus_du_journal(p: Any) -> dict[str, Any]:
    (evenement,) = [e for e in evenements_s55_controles(p) if e["type"] == "refus_support"]
    return sans_familles(evenement["details"])


def passe_les_controles(resultat: Any) -> bool:
    """Constat n'a rien refusé : le support est publié (spec 55, sans commande externe)."""
    return resultat.ok is True


def _avec_cles(n: int) -> dict[str, Any]:
    d = copy.deepcopy(DEMANDE_S55_CONTROLES)
    modele = d["sections"][0]["diapositives"]
    d["sections"][0]["diapositives"] = [
        {**copy.deepcopy(modele[k % 2]), "cle": True} for k in range(n)
    ]
    return d


A_LA_LIMITE = [
    pytest.param(demande_s55_controles(titre=titre_de(140)), id="titre-support"),
    pytest.param(
        demande_s55_controles(
            sections=[{**DEMANDE_S55_CONTROLES["sections"][0], "titre": titre_de(140)}]
        ),
        id="titre-section",
    ),
    pytest.param(diapo(titre=titre_de(140)), id="titre-diapositive"),
    pytest.param(diapo(commentaire=mots(60)), id="commentaire"),
    pytest.param(demande_s55_controles(conclusion=[mots(25, "Renforcer Lille")]), id="action"),
    pytest.param(_avec_cles(3), id="cles"),
]


def _six_preuves() -> dict[str, Any]:
    d = copy.deepcopy(DEMANDE_S55_CONTROLES)
    modele = d["sections"][0]["diapositives"]
    d["sections"][0]["diapositives"] = [copy.deepcopy(modele[k % 2]) for k in range(6)]
    return d


AVERTIES = [
    pytest.param(diapo(titre=titre_de(91)), "TITRE_LONG", id="titre"),
    pytest.param(diapo(commentaire=mots(31)), "COMMENTAIRE_LONG", id="commentaire"),
    pytest.param(
        demande_s55_controles(conclusion=[mots(16, "Renforcer Lille")]),
        "ACTION_LONGUE",
        id="action",
    ),
    pytest.param(_six_preuves(), "SECTION_LONGUE", id="section"),
    pytest.param(
        diapo(1, analyse="ventes-par-ville", titre="Lyon suit Paris"),
        "ANALYSE_EN_DOUBLE",
        id="analyse-en-double",
    ),
    pytest.param(diapo(titre="Ventes par ville"), "TITRE_SUJET", id="titre-sujet"),
]


def demande_lue() -> supports.DemandeSupport:
    return supports.DemandeSupport.model_validate(copy.deepcopy(DEMANDE_S55_CONTROLES))


def _version_ecrite_a_la_main(p: Any) -> None:
    dossier = p.supports / SUPPORT_EDITION / "v1"
    dossier.mkdir(parents=True)
    rejeu = {"demande": DEMANDE_S55_CONTROLES, "requetes": [], "sources": {}, "textes_saisis": []}
    (dossier / "rejeu.json").write_text(json.dumps(rejeu), encoding="utf-8")


@pytest.fixture
def v1_s55_controles(projet_avec_analyses):
    resultat = composer_s55_controles(projet_avec_analyses, DEMANDE_S55_CONTROLES)
    assert resultat.ok is True, resultat.texte
    return projet_avec_analyses


# --- Aides reprises de test_spec_55_relecture.py ----------------------------------------


CSV_VENTES_S55_RELECTURE = (
    b"ville,mois,ca\n"
    b"Paris,2026-01,150\nParis,2026-02,130\nParis,2026-03,140\n"
    b"Lyon,2026-01,100\nLyon,2026-02,110\nLyon,2026-03,100\n"
    b"Lille,2026-01,60\nLille,2026-02,50\nLille,2026-03,70\n"
)

DEMANDE_S55_RELECTURE: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ventes-par-ville",
                    "titre": "Lyon résiste face à la baisse",
                    "polarite": "HIGHER_IS_BETTER",
                }
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}


class ProjetS55Relecture:
    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Ventes")["id"]
        projets.ajouter_source(racine, self.id, "ventes.csv", CSV_VENTES_S55_RELECTURE)
        self.interroger("ventes-par-ville", SQL_VILLES)

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def interroger(self, id_analyse: str, sql: str) -> None:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, "Analyse")
        assert resultat.ok, resultat.texte

    def composer(self, contenu: dict[str, Any] | None = None, **options: Any) -> dict[str, Any]:
        resultat = supports.composer(
            self.racine, self.id, copy.deepcopy(contenu or DEMANDE_S55_RELECTURE), **options
        )
        assert resultat.ok, resultat.texte
        assert resultat.fiche is not None
        return resultat.fiche

    def graphe(self, **entree: Any) -> dict[str, Any]:
        return build_graphe_projet(self.racine).invoke({"projet": self.id, **entree})

    def lire(self, version: int = 1) -> dict[str, Any]:
        sortie = self.graphe(action="lire_support", support=SUPPORT_EDITION, version=version)
        assert sortie["ok"], sortie["erreur"]
        return sortie["resultat"]

    def versions(self) -> list[str]:
        return sorted(f.name for f in (self.dossier / "supports" / SUPPORT_EDITION).glob("v*"))

    def sensible(self, table_: str, *noms: str) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, table_)
        for colonne in contrat["colonnes"]:
            colonne["sensible"] = colonne["nom"] in noms
        contrats.definir_contrat(self.racine, self.id, table_, contrat)


@pytest.fixture
def p_s55_relecture(tmp_path: Path) -> ProjetS55Relecture:
    return ProjetS55Relecture(tmp_path / "donnees")


# --- Aides reprises de test_spec_56.py ----------------------------------------


# Valeurs de cellule des deux analyses : aucune ne doit partir chez Jev.
CELLULES = ("310", "420", "180", "2026-01", "2026-02", "2026-03", "Paris", "Lyon", "Lille")

TITRE_MOIS = "Février pèse 290 dans le trimestre"

VILLES_S56 = "sections[0].diapositives[0].graphiques[0]"

MOIS = "sections[0].diapositives[1].graphiques[0]"


def diapositive_mois(titre: str = TITRE_MOIS, **autres: Any) -> dict[str, Any]:
    return {"analyse": "ca-mensuel", "titre": titre, "polarite": "HIGHER_IS_BETTER", **autres}


def demande_s56(*diapositives: dict[str, Any]) -> dict[str, Any]:
    """Un support d'une section : la diapositive des villes, puis celles données (par défaut,
    celle du mois)."""
    villes = {
        "analyse": "ventes-par-ville",
        "titre": "Paris mène les ventes",
        "polarite": "HIGHER_IS_BETTER",
        "commentaire": "Paris fait 420, loin devant Lille.",
    }
    return {
        "titre": "Bilan des ventes",
        "sections": [
            {"titre": "Ventes", "diapositives": [villes, *(diapositives or [diapositive_mois()])]}
        ],
        "conclusion": ["Renforcer Lille"],
    }


class ProjetS56:
    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Ventes")["id"]
        projets.ajouter_source(racine, self.id, "ventes.csv", CSV_VENTES_S55_RELECTURE)
        for id_analyse, sql in (("ventes-par-ville", SQL_VILLES), ("ca-mensuel", SQL_MOIS)):
            resultat = requetes.interroger(racine, self.id, sql, id_analyse, "Analyse")
            assert resultat.ok, resultat.texte

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def composer(self, classifieur: Any, contenu: dict[str, Any] | None = None) -> dict[str, Any]:
        resultat = supports.composer(
            self.racine, self.id, copy.deepcopy(contenu or demande_s56()), classifieur=classifieur
        )
        assert resultat.ok, resultat.texte
        assert resultat.fiche is not None
        return resultat.fiche

    def json_de(self, version: int, nom: str) -> Any:
        chemin = self.dossier / "supports" / SUPPORT_EDITION / f"v{version}" / nom
        return json.loads(chemin.read_text(encoding="utf-8"))

    def graphique(self, version: int, chemin: str) -> dict[str, Any]:
        resolu = self.json_de(version, "support.json")
        return next(
            g
            for d in resolu["diapositives"]
            if d["gabarit"] == "preuve"
            for g in d["graphiques"]
            if g["chemin"] == chemin
        )

    def composition(self, version: int, chemin: str = MOIS) -> tuple[str, str]:
        g = self.graphique(version, chemin)
        return g["composition"], g["choisie_par"]

    def evenements_jev(self) -> list[dict[str, Any]]:
        lignes = (self.dossier / "journal.jsonl").read_text(encoding="utf-8").splitlines()
        return [
            e["details"]
            for e in map(json.loads, lignes)
            if e["type"] == "jev" and e["details"].get("decision") == "composition"
        ]

    def sensible(self, *noms: str) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, "ventes")
        for colonne in contrat["colonnes"]:
            colonne["sensible"] = colonne["nom"] in noms
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat)


class ClassifieurDicte(Runnable[dict, ClassifierResponse]):
    """Répond à toute question `Choice` `choix`, avec la probabilité et la confiance données."""

    def __init__(self, choix: str, probabilite: float, confiance: float) -> None:
        self.choix = choix
        self.probabilite = probabilite
        self.confiance = confiance
        self.requetes: list[dict[str, Any]] = []

    def invoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        self.requetes.append(input)
        reponses: dict[str, Any] = {}
        for id_question, question in dict(input["questions"]).items():
            libelles = list(question.criteria)
            reste = (1 - self.probabilite) / max(len(libelles) - 1, 1)
            reponses[id_question] = ChoiceAnswer(
                type="choice",
                choice=self.choix,
                probabilities={x: self.probabilite if x == self.choix else reste for x in libelles},
                confidence=self.confiance,
            )
        return ClassifierResponse(model="faux-jev", answers=reponses)


def texte_de_s56(valeur: Any) -> str:
    def defaut(objet: Any) -> Any:
        return objet.model_dump() if hasattr(objet, "model_dump") else str(objet)

    return json.dumps(valeur, default=defaut, ensure_ascii=False)


@pytest.fixture
def p_s56(tmp_path: Path) -> ProjetS56:
    return ProjetS56(tmp_path / "donnees")


@pytest.fixture
def actif(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "JEV_COMPOSITION", "actif", raising=False)
    # Spec 78 : les tests de la spec 56 portent sur le mois (une période et une mesure), où
    # `chiffre_heros` est un second gabarit valide : la question de gabarit est coupée ici.
    monkeypatch.setattr(config, "JEV_GABARIT", "coupe", raising=False)


# --- Aides reprises de test_spec_57.py ----------------------------------------


CHEMIN = "sections[0].diapositives[0].graphiques[0]"

TITRE_S57 = "Les ventes progressent"

CSV_VENTES_S57 = (
    b"date,ville,ca\n"
    b"2026-01-10,Paris,150\n2026-01-10,Lyon,100\n"
    b"2026-02-10,Paris,130\n2026-02-10,Lyon,110\n2026-02-10,Lille,50\n"
    b"2026-03-10,Paris,170\n2026-03-10,Lyon,100\n2026-03-10,Lille,70\n"
)

CSV_MENSUEL = b"mois,ca\n2026-01,250\n2026-02,290\n2026-03,340\n"

CA_S57 = {
    "id": "ca",
    "libelle": "Chiffre d'affaires",
    "description": "Métrique de test.",
    "table": "ventes",
    "expression": "sum(ca)",
    "filtre": "",
    "unite": "k€",
    "polarite": "HIGHER_IS_BETTER",
    "synonymes": [],
}

SUPPORT_S57 = "bilan"


class ProjetS57:
    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Ventes")["id"]
        projets.ajouter_source(racine, self.id, "ventes.csv", CSV_VENTES_S57)
        projets.ajouter_source(racine, self.id, "mensuel.csv", CSV_MENSUEL)
        sql = "SELECT mois, sum(ca) AS ca FROM mensuel GROUP BY mois ORDER BY mois"
        resultat = requetes.interroger(racine, self.id, sql, "ca-mensuel", "CA par mois")
        assert resultat.ok, resultat.texte

    def composer(self, analyse: str) -> None:
        contenu = {
            "titre": "Bilan",
            "sections": [
                {
                    "titre": "Ventes",
                    "diapositives": [
                        {"analyse": analyse, "titre": TITRE_S57, "polarite": "HIGHER_IS_BETTER"}
                    ],
                }
            ],
            "conclusion": ["Agir."],
        }
        resultat = supports.composer(self.racine, self.id, copy.deepcopy(contenu))
        assert resultat.ok, resultat.texte

    def graphe(self, **entree: Any) -> dict[str, Any]:
        return build_graphe_projet(self.racine).invoke({"projet": self.id, **entree})

    def changer(self, composition: str) -> dict[str, Any]:
        return self.graphe(
            action="changer_composition",
            support=SUPPORT_S57,
            chemin=CHEMIN,
            composition=composition,
        )

    def resolu(self, version: int) -> dict[str, Any]:
        chemin = self.racine / "projets" / self.id / "supports" / SUPPORT_S57 / f"v{version}"
        support = json.loads((chemin / "support.json").read_text(encoding="utf-8"))
        return next(g for d in support["diapositives"] for g in d.get("graphiques") or [])

    def lu(self, version: int) -> dict[str, Any]:
        sortie = self.graphe(action="lire_support", support=SUPPORT_S57, version=version)
        assert sortie["ok"], sortie["erreur"]
        support = sortie["resultat"]["support"]
        return next(g for d in support["diapositives"] for g in d.get("graphiques") or [])


@pytest.fixture
def p_s57(tmp_path: Path) -> ProjetS57:
    return ProjetS57(tmp_path / "donnees")


# --- Aides reprises de test_supports.py ----------------------------------------


def demande_supports(**changements):
    d = copy.deepcopy(DEMANDE_DURCISSEMENT)
    d.update(changements)
    return d


def diapositive_supports(n, **changements):
    d = copy.deepcopy(DEMANDE_DURCISSEMENT)
    d["sections"][0]["diapositives"][n].update(changements)
    return d


def rien_publie(projet):
    """Aucune version publiée (`supports/<id>/v<n>/`) ni page HTML sous `supports/`."""
    if not projet.supports.exists():
        return True
    return list(projet.supports.glob("*/v*")) == [] and list(projet.supports.rglob("*.html")) == []


# --- Tests repris de test_automatisations.py ----------------------------------------


def test_une_version_publiee_porte_rejeu_json_avec_la_demande_validee(projet_automatisations):
    # Bug attrapé : `composer` n'écrit pas `rejeu.json`, ou y met la demande brute non validée.
    projet_automatisations.publier()

    rejeu = projet_automatisations.rejeu(1)

    # Spec 85 : la polarité envoyée est ignorée, le moteur écrit celle du projet.
    sans_polarite = {"sections": {"__all__": {"diapositives": {"__all__": {"polarite"}}}}}
    assert supports.DemandeSupport.model_validate(rejeu["demande"]).model_dump(
        exclude=sans_polarite
    ) == supports.DemandeSupport.model_validate(DEMANDE).model_dump(exclude=sans_polarite)
    assert rejeu["textes_saisis"] == []


def test_rejeu_json_garde_le_sql_des_seules_analyses_citees(projet_automatisations):
    # Bug attrapé : on copie tout `analyses/` (une analyse non citée serait relancée au rejeu).
    id_villes, sql_villes, description_villes = NON_CITEE
    assert requetes.interroger(
        projet_automatisations.racine,
        projet_automatisations.id,
        sql_villes,
        id_villes,
        description_villes,
    ).ok
    projet_automatisations.publier()

    requetes_gardees = sorted(projet_automatisations.rejeu(1)["requetes"], key=lambda r: r["id"])

    assert requetes_gardees == sorted(
        (
            {"id": id_analyse, "sql": sql, "description": description}
            for id_analyse, (sql, description) in ANALYSES.items()
        ),
        key=lambda r: r["id"],
    )


def test_rejeu_json_garde_les_colonnes_des_tables_lues_d_apres_le_profil(projet_automatisations):
    # Bug attrapé : les sources attendues sont toutes les sources du projet, ou sans le type.
    # Une seconde source, lue par aucune requête : elle n'est pas attendue au rejeu.
    projets.ajouter_source(
        projet_automatisations.racine,
        projet_automatisations.id,
        "budget.csv",
        b"poste,montant\nA,1\n",
    )
    profil = next(
        s
        for s in projets.ouvrir_projet(projet_automatisations.racine, projet_automatisations.id)[
            "sources"
        ]
        if s["table"] == "ventes"
    )
    projet_automatisations.publier()

    sources = colonnes_attendues(projet_automatisations.rejeu(1)["sources"])

    assert sources == {"ventes": [{"nom": c["nom"], "type": c["type"]} for c in profil["colonnes"]]}


def test_rejeu_json_ne_porte_aucun_chemin_du_disque(projet_automatisations, tmp_path):
    # Bug attrapé : `rejeu.json` garde le chemin du CSV ou du dossier du projet.
    projet_automatisations.publier()

    texte = (projet_automatisations.version(1) / "rejeu.json").read_text(encoding="utf-8")

    for chemin in {str(tmp_path), str(tmp_path.resolve()), str(Path.home())}:
        assert chemin not in texte
    assert "ventes.csv" not in texte


def test_creer_une_automatisation_ecrit_son_fichier_avec_les_champs_de_la_spec(
    publie, automatisations_automatisations
):
    # Bug attrapé : l'automatisation ne recopie pas la recette de `rejeu.json`.
    creee = automatisations_automatisations.creer(
        publie.racine, publie.id, SUPPORT, version=1, titre="Bilan mensuel"
    )

    chemin = publie.dossier / "automatisations" / "bilan-mensuel.json"
    sur_disque = json.loads(chemin.read_text(encoding="utf-8"))
    rejeu = publie.rejeu(1)
    assert creee["id"] == "bilan-mensuel"
    assert sur_disque["id"] == "bilan-mensuel"
    assert sur_disque["titre"] == "Bilan mensuel"
    assert sur_disque["support"] == SUPPORT
    assert isinstance(sur_disque["creee_le"], str)
    assert sur_disque["derniere_execution"] is None
    for cle in ("demande", "requetes", "sources", "textes_saisis"):
        assert sur_disque[cle] == rejeu[cle], cle


def test_l_id_de_l_automatisation_est_le_titre_assaini(publie, automatisations_automatisations):
    # Bug attrapé : l'id reprend le titre brut (espaces, accents, ponctuation dans un nom de fichier).
    creee = automatisations_automatisations.creer(
        publie.racine, publie.id, SUPPORT, titre="Bilan Été : régions !"
    )

    assert creee["id"] == "bilan-ete-regions"
    assert (publie.dossier / "automatisations" / f"{creee['id']}.json").is_file()


def test_supprimer_une_automatisation_la_retire_de_la_liste(
    automatise, automatisations_automatisations
):
    # Bug attrapé : `supprimer` ne retire pas le fichier.
    automatisations_automatisations.supprimer(automatise.racine, automatise.id, "bilan-mensuel")

    assert automatisations_automatisations.lister(automatise.racine, automatise.id) == []
    assert not (automatise.dossier / "automatisations" / "bilan-mensuel.json").exists()


def test_automatiser_un_support_inconnu_est_refuse(racine, automatisations_automatisations):
    # Bug attrapé : un support absent donne une exception non prévue (FileNotFoundError).
    p = Projet(racine)

    with pytest.raises(ErreurProjet):
        automatisations_automatisations.creer(p.racine, p.id, "inconnu", version=1, titre="Inconnu")


def test_rejouer_sur_la_meme_source_publie_la_version_suivante_du_meme_support(
    automatise, automatisations_automatisations
):
    # Bug attrapé : le rejeu crée un nouveau support, ou écrase la v1.
    v1 = {f.name: f.read_bytes() for f in automatise.version(1).iterdir() if f.is_file()}

    resultat = automatisations_automatisations.rejouer(
        automatise.racine, automatise.id, "bilan-mensuel"
    )

    assert resultat["etat"] == "publie", resultat
    assert resultat["fiche"]["support"] == SUPPORT
    assert resultat["fiche"]["version"] == 2
    assert automatise.versions() == ["v1", "v2"]
    assert (automatise.version(2) / "support.json").is_file()
    assert {f.name: f.read_bytes() for f in automatise.version(1).iterdir() if f.is_file()} == v1


def test_la_fiche_d_un_rejeu_porte_son_origine_et_son_automatisation(
    automatise, automatisations_automatisations
):
    # Bug attrapé : la fiche d'un rejeu ne se distingue pas d'une composition par le modèle.
    resultat = automatisations_automatisations.rejouer(
        automatise.racine, automatise.id, "bilan-mensuel"
    )

    fiche = automatise.fiche(2)
    assert fiche == resultat["fiche"]
    assert fiche["origine"] == "rejeu"
    assert fiche["automatisation"] == "bilan-mensuel"
    assert fiche.get("textes_non_verifies") in (None, [])


def test_un_rejeu_reussi_met_a_jour_la_derniere_execution(
    automatise, automatisations_automatisations
):
    # Bug attrapé : `derniere_execution` reste à null, l'interface affiche « jamais ».
    automatisations_automatisations.rejouer(automatise.racine, automatise.id, "bilan-mensuel")

    (automatisation,) = automatisations_automatisations.lister(automatise.racine, automatise.id)
    assert isinstance(automatisation["derniere_execution"], str)
    assert automatisation["derniere_execution"]


def test_apres_un_depot_aux_valeurs_changees_le_rejeu_publie_les_nouvelles_donnees(
    automatise, automatisations_automatisations
):
    # Bug attrapé : le rejeu republie les CSV d'analyses d'octobre sans relancer les requêtes.
    automatise.deposer(LYON_PLUS_30)

    resultat = automatisations_automatisations.rejouer(
        automatise.racine, automatise.id, "bilan-mensuel"
    )

    assert resultat["etat"] == "publie", resultat
    assert par_ville(automatise.donnees(2, "ventes-par-ville")) == {
        "Paris": "420",
        "Lyon": "400",
        "Lille": "180",
    }
    assert [ligne["ca"] for ligne in automatise.donnees(2, "ca-mensuel")] == ["340", "320", "340"]
    assert par_ville(automatise.donnees(1, "ventes-par-ville"))["Lyon"] == "310"


def test_le_rejeu_relance_chaque_requete_sous_le_meme_id(
    automatise, automatisations_automatisations
):
    # Bug attrapé : les analyses relancées prennent un nouvel id, l'ancienne reste périmée.
    automatise.deposer(LYON_PLUS_30)

    automatisations_automatisations.rejouer(automatise.racine, automatise.id, "bilan-mensuel")

    assert par_ville(automatise.analyse("ventes-par-ville"))["Lyon"] == "400"
    meta = json.loads((automatise.analyses / "ventes-par-ville.json").read_text(encoding="utf-8"))
    assert meta["sql"] == PAR_VILLE


def test_une_colonne_attendue_absente_arrete_le_rejeu_sans_rien_ecrire(
    automatise, automatisations_automatisations
):
    # Bug attrapé : la requête est lancée et échoue (`requete_en_echec`) au lieu du contrôle de forme.
    automatise.deposer([(v, m) for v, m, _ in LIGNES], entete=("ville", "mois"))
    avant = automatise.octets_analyses()

    resultat = automatisations_automatisations.rejouer(
        automatise.racine, automatise.id, "bilan-mensuel"
    )

    assert resultat["etat"] == "forme_changee", resultat
    ecarts = [texte_de(e) for e in resultat["ecarts"]]
    assert len(ecarts) == 1
    assert "ventes" in ecarts[0]
    assert "ca" in ecarts[0]
    assert automatise.versions() == ["v1"]
    assert automatise.octets_analyses() == avant


def test_une_colonne_en_plus_ne_bloque_pas_le_rejeu(automatise, automatisations_automatisations):
    # Bug attrapé : la forme est comparée à l'égalité stricte des colonnes.
    automatise.deposer(
        [(v, m, c, "magasin") for v, m, c in LIGNES], entete=("ville", "mois", "ca", "canal")
    )

    resultat = automatisations_automatisations.rejouer(
        automatise.racine, automatise.id, "bilan-mensuel"
    )

    assert resultat["etat"] == "publie", resultat
    assert automatise.versions() == ["v1", "v2"]


def test_un_rejeu_arrete_ne_met_pas_a_jour_la_derniere_execution(
    automatise, automatisations_automatisations
):
    # Bug attrapé : `derniere_execution` est écrite avant de savoir si le rejeu publie.
    automatise.deposer([(v, m) for v, m, _ in LIGNES], entete=("ville", "mois"))

    automatisations_automatisations.rejouer(automatise.racine, automatise.id, "bilan-mensuel")

    (automatisation,) = automatisations_automatisations.lister(automatise.racine, automatise.id)
    assert automatisation["derniere_execution"] is None


def test_un_titre_dont_le_nombre_ne_se_verifie_plus_est_liste_a_revoir(
    titre_lyon, automatisations_automatisations
):
    # Bug attrapé : le rejeu ne recontrôle pas les textes et publie « Lyon fait 310 » faux.
    resultat = automatisations_automatisations.rejouer(
        titre_lyon.racine, titre_lyon.id, "bilan-mensuel"
    )

    assert resultat["etat"] == "textes_a_revoir", resultat
    (texte,) = resultat["textes"]
    assert texte["chemin"] == TITRE_LYON
    assert texte["texte"] == "Lyon fait 310"
    assert nombres_en_texte(texte["nombres"]) == ["310"]


def test_des_textes_a_revoir_ne_publient_rien_mais_gardent_les_analyses_relancees(
    titre_lyon, automatisations_automatisations
):
    # Bug attrapé : une version partielle est publiée, ou les analyses sont remises à l'ancien état.
    automatisations_automatisations.rejouer(titre_lyon.racine, titre_lyon.id, "bilan-mensuel")

    assert titre_lyon.versions() == ["v1"]
    assert par_ville(titre_lyon.analyse("ventes-par-ville"))["Lyon"] == "400"
    (automatisation,) = automatisations_automatisations.lister(titre_lyon.racine, titre_lyon.id)
    assert automatisation["derniere_execution"] is None


def test_le_meme_rejeu_avec_une_correction_publie_le_texte_corrige(
    titre_lyon, automatisations_automatisations
):
    # Bug attrapé : la correction est acceptée mais le support garde l'ancien titre.
    resultat = automatisations_automatisations.rejouer(
        titre_lyon.racine, titre_lyon.id, "bilan-mensuel", corrections={TITRE_LYON: "Lyon fait 400"}
    )

    assert resultat["etat"] == "publie", resultat
    assert titre_lyon.preuve(2)["titre"] == "Lyon fait 400"
    assert TITRE_LYON in titre_lyon.rejeu(2)["textes_saisis"]


def test_une_correction_verifiee_ne_figure_pas_dans_les_textes_non_verifies(
    titre_lyon, automatisations_automatisations
):
    # Bug attrapé : tout texte saisi est marqué non vérifié, même quand son nombre se retrouve.
    automatisations_automatisations.rejouer(
        titre_lyon.racine, titre_lyon.id, "bilan-mensuel", corrections={TITRE_LYON: "Lyon fait 400"}
    )

    assert titre_lyon.fiche(2).get("textes_non_verifies") in (None, [])


def test_un_nombre_non_verifie_d_une_correction_publie_et_figure_dans_la_fiche(
    titre_lyon, automatisations_automatisations
):
    # Bug attrapé : un texte saisi est bloqué comme un texte du modèle (contraire à la décision 0006),
    # ou publié sans être signalé.
    resultat = automatisations_automatisations.rejouer(
        titre_lyon.racine,
        titre_lyon.id,
        "bilan-mensuel",
        corrections={TITRE_LYON: "Lyon vise 999"},
    )

    assert resultat["etat"] == "publie", resultat
    assert TITRE_LYON in titre_lyon.rejeu(2)["textes_saisis"]
    (signale,) = titre_lyon.fiche(2)["textes_non_verifies"]
    assert signale["chemin"] == TITRE_LYON
    assert nombres_en_texte(signale["nombres"]) == ["999"]


def test_un_texte_saisi_reste_saisi_au_rejeu_suivant(titre_lyon, automatisations_automatisations):
    # Bug attrapé : `textes_saisis` repart de l'automatisation d'origine à chaque rejeu.
    automatisations_automatisations.rejouer(
        titre_lyon.racine, titre_lyon.id, "bilan-mensuel", corrections={TITRE_LYON: "Lyon vise 999"}
    )
    automatisations_automatisations.creer(
        titre_lyon.racine, titre_lyon.id, SUPPORT, version=2, titre="Bilan mensuel"
    )

    resultat = automatisations_automatisations.rejouer(
        titre_lyon.racine, titre_lyon.id, "bilan-mensuel"
    )

    assert resultat["etat"] == "publie", resultat
    assert TITRE_LYON in titre_lyon.rejeu(3)["textes_saisis"]


def test_chaque_chemin_de_texte_de_la_spec_est_accepte_en_correction(
    projet_automatisations, automatisations_automatisations
):
    # Bug attrapé : l'analyseur de chemins ne connaît que `titre` ou oublie les indices.
    projet_automatisations.publier()
    automatisations_automatisations.creer(
        projet_automatisations.racine,
        projet_automatisations.id,
        SUPPORT,
        version=1,
        titre="Bilan mensuel",
    )
    corrections = {
        "titre": "Bilan mensuel des ventes",
        "sous_titre": "Trimestre clos en 2026",
        "conclusion[0]": "Soutenir Lille",
        "sections[0].titre": "Les ventes",
        "sections[0].diapositives[0].titre": "Paris reste en tête",
        "sections[0].diapositives[0].sous_titre": "CA cumulé en k€",
        "sections[0].diapositives[0].commentaire": "Paris garde la main.",
    }

    resultat = automatisations_automatisations.rejouer(
        projet_automatisations.racine,
        projet_automatisations.id,
        "bilan-mensuel",
        corrections=corrections,
    )

    assert resultat["etat"] == "publie", resultat
    resolu = projet_automatisations.resolu(2)
    slide = projet_automatisations.preuve(2)
    assert resolu["titre"] == "Bilan mensuel des ventes"
    assert resolu["sous_titre"] == "Trimestre clos en 2026"
    assert resolu["diapositives"][-1]["actions"] == ["Soutenir Lille"]
    # Une seule section : pas d'intercalaire (spec 55), le titre reste dans la demande.
    assert projet_automatisations.rejeu(2)["demande"]["sections"][0]["titre"] == "Les ventes"
    assert slide["titre"] == "Paris reste en tête"
    assert slide["sous_titre"] == "CA cumulé en k€"
    assert slide["commentaire"] == "Paris garde la main."
    assert sorted(projet_automatisations.rejeu(2)["textes_saisis"]) == sorted(corrections)
    # Le titre change, le support reste le même (pas de nouvel id dérivé du nouveau titre).
    assert resultat["fiche"]["support"] == SUPPORT
    assert sorted(p.name for p in (projet_automatisations.dossier / "supports").iterdir()) == [
        SUPPORT
    ]


@pytest.mark.parametrize(
    "chemin",
    [
        "sections[0].diapositives[0].analyse",
        "sections[9].titre",
    ],
)
def test_une_correction_sur_un_chemin_hors_liste_est_refusee(
    automatise, automatisations_automatisations, chemin
):
    # Bug attrapé : une correction peut changer l'analyse citée (et contourner le contrôle des chiffres).
    with pytest.raises(ErreurProjet):
        automatisations_automatisations.rejouer(
            automatise.racine, automatise.id, "bilan-mensuel", corrections={chemin: "ca-lille"}
        )

    assert automatise.versions() == ["v1"]


def test_ouvrir_projet_liste_les_automatisations_creees_par_le_graphe(graphe, publie):
    # Bug attrapé : l'action est absente du graphe, ou `ouvrir` ne lit pas `automatisations/`.
    reussite(creer_par_le_graphe(graphe, publie))

    ouvert = reussite(graphe.invoke({"action": "ouvrir", "projet": publie.id}))

    (automatisation,) = ouvert["automatisations"]
    assert automatisation["id"] == "bilan-mensuel"
    assert automatisation["titre"] == "Bilan mensuel"
    assert automatisation["support"] == SUPPORT
    assert automatisation["derniere_execution"] is None
    # Sources attendues : la clé n'est pas fixée par la spec, seule la table est vérifiée.
    assert "ventes" in json.dumps(
        {k: v for k, v in automatisation.items() if k not in {"id", "titre", "support"}}
    )


def test_supprimer_automatisation_par_le_graphe_la_retire_d_ouvrir(graphe, publie):
    # Bug attrapé : l'action `supprimer_automatisation` n'est pas branchée.
    reussite(creer_par_le_graphe(graphe, publie))

    reussite(
        graphe.invoke(
            {
                "action": "supprimer_automatisation",
                "projet": publie.id,
                "automatisation": "bilan-mensuel",
            }
        )
    )

    assert (
        reussite(graphe.invoke({"action": "ouvrir", "projet": publie.id}))["automatisations"] == []
    )


def test_rejouer_par_le_graphe_renvoie_l_etat_et_la_fiche(graphe, publie):
    # Bug attrapé : l'action `rejouer` n'est pas branchée ou perd les corrections en route.
    reussite(creer_par_le_graphe(graphe, publie))

    resultat = reussite(
        graphe.invoke(
            {
                "action": "rejouer",
                "projet": publie.id,
                "automatisation": "bilan-mensuel",
                "corrections": {"titre": "Bilan des ventes"},
            }
        )
    )

    assert resultat["etat"] == "publie", resultat
    assert resultat["fiche"]["version"] == 2
    assert publie.resolu(2)["titre"] == "Bilan des ventes"
    assert resultat["fiche"]["support"] == SUPPORT


def test_rejouer_par_le_graphe_avec_un_chemin_refuse_renvoie_ok_false(graphe, publie):
    # Bug attrapé : l'`ErreurProjet` du chemin refusé fait planter le graphe au lieu d'un `ok: false`.
    reussite(creer_par_le_graphe(graphe, publie))

    echec(
        graphe.invoke(
            {
                "action": "rejouer",
                "projet": publie.id,
                "automatisation": "bilan-mensuel",
                "corrections": {"sections[0].diapositives[0].analyse": "ca-lille"},
            }
        )
    )

    assert publie.versions() == ["v1"]


def test_une_demande_a_composer_qui_porte_textes_saisis_ne_marque_aucun_texte(
    projet_automatisations,
):
    # Bug attrapé : `composer` recopie un `textes_saisis` venu de la demande dans `rejeu.json`.
    resultat = supports.composer(
        projet_automatisations.racine,
        projet_automatisations.id,
        {**DEMANDE, "textes_saisis": ["titre"]},
    )

    if resultat.ok:
        assert projet_automatisations.rejeu(1)["textes_saisis"] == []
    else:
        assert "textes_saisis" in resultat.texte
        assert projet_automatisations.versions() == []


# --- Tests repris de test_correctifs_revue.py ----------------------------------------


@ABIMER_META
def test_une_analyse_citee_sans_sql_lisible_publie_une_version_sans_rejeu_json(projet_cr, abimer):
    # Bug attrapé : `rejeu.json` est écrit sans la requête de `ca-lille` ; un rejeu ne la
    # relancerait pas et publierait ses anciens chiffres sous l'étiquette « rejeu ».
    abimer(projet_cr.analyses / "ca-lille.json")

    fiche = projet_cr.publier()

    assert fiche["version"] == 1
    assert (projet_cr.version(1) / "support.json").is_file()
    assert not (projet_cr.version(1) / "rejeu.json").exists()


@ABIMER_META
def test_automatiser_une_version_publiee_sans_sql_lisible_est_refuse_avec_le_correctif(
    projet_cr, abimer
):
    # Bug attrapé : une automatisation incomplète est créée (une analyse citée sans requête).
    abimer(projet_cr.analyses / "ca-lille.json")
    projet_cr.publier()

    with pytest.raises(ErreurProjet, match=r"(?i)recomposer le support une fois"):
        projet_cr.automatiser()

    assert automatisations.lister(projet_cr.racine, projet_cr.id) == []


def test_une_mesure_dont_le_nombre_ne_se_verifie_plus_est_listee_a_revoir(mesure_lyon):
    # Bug attrapé : la mesure n'est pas recontrôlée au rejeu, ou l'est sous un chemin que la
    # correction ne peut pas viser.
    resultat = mesure_lyon.rejouer()

    assert resultat["etat"] == "textes_a_revoir", resultat
    (texte,) = resultat["textes"]
    assert texte["chemin"] == MESURE_LYON
    assert texte["texte"] == "Lyon 310"
    assert nombres_en_texte(texte["nombres"]) == ["310"]
    assert mesure_lyon.versions() == ["v1"]


def test_une_correction_sur_le_chemin_de_la_mesure_publie(mesure_lyon):
    # Bug attrapé : `.mesure` refusé (« Chemin de texte refusé ») : le rejeu reste bloqué sans issue.
    resultat = mesure_lyon.rejouer({MESURE_LYON: "Lyon 400"})

    assert resultat["etat"] == "publie", resultat
    rejeu = mesure_lyon.rejeu(2)
    assert rejeu["demande"]["sections"][0]["diapositives"][0]["mesure"] == "Lyon 400"
    assert MESURE_LYON in rejeu["textes_saisis"]


def test_apres_un_rejeu_corrige_le_rejeu_suivant_publie_sans_recreer_l_automatisation(
    titre_lyon_cr,
):
    # Bug attrapé : l'automatisation garde l'ancienne recette ; chaque rejeu s'arrête de nouveau
    # sur « Lyon fait 310 » (ou bloque « Lyon vise 999 » faute de le savoir saisi).
    premier = titre_lyon_cr.rejouer({TITRE_LYON: "Lyon vise 999"})
    assert premier["etat"] == "publie", premier

    second = titre_lyon_cr.rejouer()

    assert second["etat"] == "publie", second
    assert second["fiche"]["version"] == 3
    preuves = [d for d in titre_lyon_cr.resolu(3)["diapositives"] if d["gabarit"] == "preuve"]
    assert preuves[0]["titre"] == "Lyon vise 999"
    assert TITRE_LYON in titre_lyon_cr.rejeu(3)["textes_saisis"]


def test_un_rejeu_corrige_ecrit_le_texte_et_son_chemin_dans_l_automatisation(titre_lyon_cr):
    # Bug attrapé : seul `derniere_execution` est réécrit, `demande` et `textes_saisis` non.
    resultat = titre_lyon_cr.rejouer({TITRE_LYON: "Lyon vise 999"})
    assert resultat["etat"] == "publie", resultat

    sur_disque = titre_lyon_cr.automatisation()

    assert sur_disque["demande"]["sections"][0]["diapositives"][0]["titre"] == "Lyon vise 999"
    assert sur_disque["textes_saisis"] == [TITRE_LYON]


def test_une_correction_egale_au_texte_en_place_au_rejeu_reste_bloquante(titre_lyon_cr):
    # Bug attrapé : une espace ajoutée fait de « Lyon fait 310 » un texte saisi, signalé au lieu
    # de bloqué : le rejeu publie un chiffre faux.
    resultat = titre_lyon_cr.rejouer({TITRE_LYON: " Lyon fait 310 "})

    assert resultat["etat"] == "textes_a_revoir", resultat
    (texte,) = resultat["textes"]
    assert texte["chemin"] == TITRE_LYON
    assert texte["texte"] == "Lyon fait 310"
    assert titre_lyon_cr.versions() == ["v1"]
    assert titre_lyon_cr.automatisation()["textes_saisis"] == []


def test_une_correction_egale_au_texte_en_place_n_entre_pas_dans_textes_saisis(automatise_cr):
    # Bug attrapé : le chemin d'une correction sans effet est marqué saisi et échappe ensuite au
    # contrôle bloquant.
    resultat = automatise_cr.rejouer({"titre": "  Bilan mensuel  "})

    assert resultat["etat"] == "publie", resultat
    assert automatise_cr.rejeu(2)["textes_saisis"] == []


def test_au_rejeu_seule_la_correction_qui_change_un_texte_entre_dans_textes_saisis(automatise_cr):
    # Bug attrapé : tout le lot de corrections est marqué saisi, même le texte laissé tel quel.
    resultat = automatise_cr.rejouer(
        {"titre": "Bilan des ventes", "sous_titre": " Premier trimestre 2026 "}
    )

    assert resultat["etat"] == "publie", resultat
    assert automatise_cr.rejeu(2)["textes_saisis"] == ["titre"]


@pytest.mark.parametrize("texte", ["Bilan mensuel", "  Bilan mensuel  "], ids=repr)
def test_modifier_textes_sans_aucun_texte_change_est_refuse_sans_version(projet_cr, texte):
    # Bug attrapé : une version identique est publiée, et le titre du modèle devient « saisi ».
    projet_cr.publier()
    avant = instantane(projet_cr.dossier / "supports")

    with pytest.raises(ErreurProjet, match=r"(?i)aucun texte modifié"):
        supports.modifier_textes(
            projet_cr.racine, projet_cr.id, SUPPORT, 1, [{"chemin": "titre", "texte": texte}]
        )

    assert projet_cr.versions() == ["v1"]
    assert instantane(projet_cr.dossier / "supports") == avant


def test_modifier_textes_ne_marque_saisi_que_le_texte_qui_change(projet_cr):
    # Bug attrapé : le sous-titre renvoyé tel quel (avec une espace) devient un texte saisi.
    projet_cr.publier()

    fiche = supports.modifier_textes(
        projet_cr.racine,
        projet_cr.id,
        SUPPORT,
        1,
        [
            {"chemin": "titre", "texte": "Bilan des ventes"},
            {"chemin": "sous_titre", "texte": "Premier trimestre 2026 "},
        ],
    )

    assert fiche["version"] == 2
    rejeu = projet_cr.rejeu(2)
    assert rejeu["textes_saisis"] == ["titre"]
    assert rejeu["demande"]["titre"] == "Bilan des ventes"
    assert rejeu["demande"]["sous_titre"] == "Premier trimestre 2026"


# --- Tests repris de test_durcissement.py ----------------------------------------


@pytest.mark.parametrize(
    "fabrique",
    [
        pytest.param(lambda: diapositive(0, sous_titre="CA en k€, 999 magasins"), id="sous-titre"),
        pytest.param(lambda: diapositive(0, mesure="CA sur 999 jours"), id="mesure"),
        pytest.param(lambda: section(titre="Ventes de 999 magasins"), id="titre-section"),
        pytest.param(lambda: demande(titre="Bilan des 999 magasins"), id="titre-support"),
        pytest.param(lambda: demande(sous_titre="Sur 999 magasins"), id="sous-titre-support"),
    ],
)
def test_un_texte_libre_du_support_citant_un_nombre_absent_bloque_et_le_nomme(
    projet_avec_analyses, fabrique
):
    p = projet_avec_analyses

    resultat = composer(p.racine, p.id, fabrique())

    assert resultat.ok is False
    assert "999" in resultat.texte


def test_le_sous_titre_d_une_diapositive_est_controle_contre_ses_propres_analyses(
    projet_avec_analyses,
):
    # 290 est dans `ca-mensuel`, pas dans `ventes-par-ville` que cite la diapositive 0.
    p = projet_avec_analyses
    d = diapositive(0, sous_titre="CA en k€, plancher à 290")

    resultat = composer(p.racine, p.id, d)

    assert resultat.ok is False
    assert "290" in resultat.texte


def test_une_annee_dans_les_textes_libres_du_support_passe(projet_avec_analyses):
    p = projet_avec_analyses
    d = demande(titre="Bilan des ventes 2026", sous_titre="Exercice 2026")
    d["sections"][0]["titre"] = "Ventes 2026"
    d["sections"][0]["diapositives"][0]["mesure"] = "CA 2026"

    resultat = composer(p.racine, p.id, d)

    assert resultat.ok is True, resultat.texte


def test_une_analyse_binaire_donne_un_refus_sans_chemin_ni_exception(projet_avec_analyses):
    p = projet_avec_analyses
    (p.analyses / "ventes-par-ville.csv").write_bytes(b"\xff\xfe\x00\x00 pas du csv \x00\x00")

    resultat = composer(p.racine, p.id, DEMANDE_DURCISSEMENT)

    assert resultat.ok is False
    assert sans_chemin(resultat.texte, p.racine), resultat.texte


def test_une_analyse_sans_droit_de_lecture_donne_un_refus_sans_chemin(analyse_sans_droit):
    p = analyse_sans_droit

    resultat = composer(p.racine, p.id, DEMANDE_DURCISSEMENT)

    assert resultat.ok is False
    assert sans_chemin(resultat.texte, p.racine), resultat.texte


def test_versions_vaut_le_plus_grand_numero_de_version(projet):
    ecrire_version(projet, "bilan", 1, "Premier")
    ecrire_version(projet, "bilan", 3, "Troisième")
    graphe = build_graphe_projet(projet.racine)

    sortie = graphe.invoke({"action": "ouvrir", "projet": projet.id})

    assert sortie["ok"] is True, sortie
    (support,) = sortie["resultat"]["supports"]
    assert support["versions"] == 3


def test_la_version_3_est_lisible_quand_la_2_manque(projet):
    ecrire_version(projet, "bilan", 1, "Premier")
    ecrire_version(projet, "bilan", 3, "Troisième")
    graphe = build_graphe_projet(projet.racine)

    sortie = graphe.invoke(
        {"action": "lire_support", "projet": projet.id, "support": "bilan", "version": 3}
    )

    assert sortie["ok"] is True, sortie
    assert sortie["resultat"]["support"]["titre"] == "Troisième"


# --- Tests repris de test_edition.py ----------------------------------------


def test_modifier_un_titre_de_diapositive_publie_la_version_suivante_avec_le_nouveau_titre(v1):
    # Bug visé : le texte remplacé n'atteint pas le rendu, ou la version écrase v1.
    p = v1
    assert "Paris mène les ventes" in html(p, 1)
    avant = instantane(version(p, 1))

    fiche = modifier_textes(
        p.racine,
        p.id,
        SUPPORT_EDITION,
        1,
        [{"chemin": TITRE_DIAPO, "texte": "Paris devance Lyon et Lille"}],
    )

    assert fiche["support"] == SUPPORT_EDITION
    assert fiche["version"] == 2
    assert fiche["origine"] == "edition"
    assert lire(p, 2, "fiche.json") == fiche
    assert "Paris devance Lyon et Lille" in html(p, 2)
    assert "Paris mène les ventes" not in html(p, 2)
    assert instantane(version(p, 1)) == avant


def test_modifier_le_titre_du_support_garde_le_meme_support(v1):
    # Bug visé : l'id du support est recalculé depuis le nouveau titre (nouveau support créé).
    p = v1
    assert "Bilan des ventes" in html(p, 1)

    fiche = modifier_textes(
        p.racine, p.id, SUPPORT_EDITION, 1, [{"chemin": "titre", "texte": "Ventes du trimestre"}]
    )

    assert fiche["support"] == SUPPORT_EDITION
    assert fiche["version"] == 2
    assert [d.name for d in p.supports.iterdir() if not d.name.startswith(".")] == [SUPPORT_EDITION]
    assert "Ventes du trimestre" in html(p, 2)


def test_la_demande_modifiee_est_gardee_dans_le_rejeu_de_la_nouvelle_version(v1):
    # Bug visé : `rejeu.json` de v2 recopie la demande d'origine (le rejeu perdrait l'édition).
    p = v1

    modifier_textes(
        p.racine,
        p.id,
        SUPPORT_EDITION,
        1,
        [{"chemin": TITRE_DIAPO, "texte": "Paris devance Lyon et Lille"}],
    )

    rejeu = lire(p, 2, "rejeu.json")
    diapo = rejeu["demande"]["sections"][0]["diapositives"][0]
    assert diapo["titre"] == "Paris devance Lyon et Lille"
    assert diapo["commentaire"] == "Paris fait 420, loin devant Lille."
    assert TITRE_DIAPO in rejeu["textes_saisis"]


def test_les_donnees_de_la_nouvelle_version_sont_celles_de_la_version_modifiee(v1):
    # Bug visé : le rendu relit `analyses/` du moment au lieu des `donnees/` de la version.
    p = v1
    donnees_v1 = instantane(version(p, 1) / "donnees")
    assert donnees_v1, "la version 1 doit garder ses données dans donnees/"
    refaite = interroger(
        p.racine,
        p.id,
        "SELECT ville, SUM(ca) * 10 AS ca FROM ventes GROUP BY ville ORDER BY ca DESC",
        "ventes-par-ville",
        "Analyse refaite avec d'autres valeurs",
    )
    assert refaite.ok is True, refaite.texte
    analyses_avant = instantane(p.analyses)

    fiche = modifier_textes(
        p.racine,
        p.id,
        SUPPORT_EDITION,
        1,
        [{"chemin": TITRE_DIAPO, "texte": "Paris devance Lyon et Lille"}],
    )

    assert fiche["version"] == 2
    assert instantane(version(p, 2) / "donnees") == donnees_v1
    # Modifier un texte ne rejoue aucune requête.
    assert instantane(p.analyses) == analyses_avant


def test_un_nombre_saisi_absent_des_donnees_publie_et_est_signale(v1):
    # Bug visé : le texte saisi est contrôlé comme un texte du modèle (refus), ou rien n'est signalé.
    p = v1

    fiche = modifier_textes(
        p.racine,
        p.id,
        SUPPORT_EDITION,
        1,
        [{"chemin": COMMENTAIRE, "texte": "Paris fait 777, loin devant."}],
    )

    assert fiche["version"] == 2
    assert lire(p, 2, "fiche.json") == fiche
    assert "777" in nombres_de(fiche, COMMENTAIRE)
    assert COMMENTAIRE in lire(p, 2, "rejeu.json")["textes_saisis"]


def test_un_texte_saisi_sans_nombre_faux_n_est_pas_signale(v1):
    # Bug visé : tout texte saisi est listé comme non vérifié, même sans nombre.
    p = v1

    fiche = modifier_textes(
        p.racine,
        p.id,
        SUPPORT_EDITION,
        1,
        [{"chemin": TITRE_DIAPO, "texte": "Paris devance Lyon et Lille"}],
    )

    assert not fiche.get("textes_non_verifies")


def test_un_texte_saisi_garde_son_statut_quand_un_autre_texte_est_modifie(v1):
    # Bug visé : `textes_saisis` repart de la seule modification du jour ; le commentaire saisi
    # redevient un texte du modèle et bloque la version 3.
    p = v1
    modifier_textes(
        p.racine,
        p.id,
        SUPPORT_EDITION,
        1,
        [{"chemin": COMMENTAIRE, "texte": "Paris fait 777, loin devant."}],
    )

    fiche = modifier_textes(
        p.racine,
        p.id,
        SUPPORT_EDITION,
        2,
        [{"chemin": TITRE_DIAPO, "texte": "Paris devance Lyon et Lille"}],
    )

    assert fiche["version"] == 3
    saisis = lire(p, 3, "rejeu.json")["textes_saisis"]
    assert COMMENTAIRE in saisis
    assert TITRE_DIAPO in saisis
    assert "777" in nombres_de(fiche, COMMENTAIRE)
    assert "Paris fait 777, loin devant." in html(p, 3)


@pytest.mark.parametrize(
    "modifications",
    [
        [{"chemin": "sections[0].diapositives[0].analyse", "texte": "ca-mensuel"}],
        [{"chemin": "sections[0].diapositives[5].titre", "texte": "Diapositive absente"}],
        [{"chemin": "sections[3].titre", "texte": "Section absente"}],
        [{"chemin": "conclusion[3]", "texte": "Action absente"}],
        [{"chemin": "titre", "texte": ""}],
        [{"chemin": TITRE_DIAPO, "texte": ""}],
        [{"chemin": TITRE_DIAPO, "texte": "x" * 301}],
        [{"chemin": COMMENTAIRE, "texte": "x" * 601}],
        [],
        # Une modification valide ne fait pas passer la liste : tout ou rien.
        [
            {"chemin": TITRE_DIAPO, "texte": "Paris devance Lyon et Lille"},
            {"chemin": "sections[0].diapositives[0].analyse", "texte": "ca-mensuel"},
        ],
    ],
    ids=[
        "chemin-hors-liste-analyse",
        "diapositive-absente",
        "section-absente",
        "conclusion-absente",
        "titre-du-support-vide",
        "titre-de-diapositive-vide",
        "titre-de-301-caracteres",
        "commentaire-de-601-caracteres",
        "liste-vide",
        "une-valide-une-refusee",
    ],
)
def test_une_modification_invalide_est_refusee_sans_creer_de_version(v1, modifications):
    # Bug visé : un contrôle manquant, ou un refus qui laisse une version (ou un brouillon) écrite.
    p = v1
    avant = instantane(p.supports)

    with pytest.raises(ErreurProjet):
        modifier_textes(p.racine, p.id, SUPPORT_EDITION, 1, modifications)

    assert not version(p, 2).exists()
    assert instantane(p.supports) == avant


def test_une_version_sans_rejeu_est_refusee_sans_creer_de_version(v1):
    # Bug visé : sans `rejeu.json`, la demande est reconstruite d'ailleurs (deck.json) ou plante.
    p = v1
    (version(p, 1) / "rejeu.json").unlink()
    avant = instantane(p.supports)

    with pytest.raises(ErreurProjet):
        modifier_textes(
            p.racine,
            p.id,
            SUPPORT_EDITION,
            1,
            [{"chemin": TITRE_DIAPO, "texte": "Paris devance Lyon et Lille"}],
        )

    assert not version(p, 2).exists()
    assert instantane(p.supports) == avant


def test_un_titre_trop_long_revient_en_refus_sans_creer_de_version(v1):
    # Bug visé : le refus est avalé (version publiée quand même), rendu sans son correctif, ou
    # laisse un dossier de travail sous `supports/`.
    p = v1
    assert 140 < len(TITRE_TROP_LONG) <= 300
    avant = instantane(p.supports)

    with pytest.raises(ErreurProjet) as erreur:
        modifier_textes(
            p.racine, p.id, SUPPORT_EDITION, 1, [{"chemin": TITRE_DIAPO, "texte": TITRE_TROP_LONG}]
        )

    message = str(erreur.value)
    assert f"Titre de {len(TITRE_TROP_LONG)} caractères" in message
    assert "Correctif" in message
    assert "raccourcir" in message
    assert not version(p, 2).exists()
    assert instantane(p.supports) == avant


@pytest.mark.parametrize(
    ("chemin", "ancien"),
    [
        ("sous_titre", "Premier trimestre 2026"),
        (COMMENTAIRE, "Paris fait 420, loin devant Lille."),
    ],
    ids=["sous-titre-du-support", "commentaire"],
)
def test_vider_un_texte_facultatif_le_retire_du_support(v1, chemin, ancien):
    # Bug visé : le texte vidé est refusé comme un titre vide, ou rendu comme une chaîne vide.
    p = v1
    assert ancien in html(p, 1)

    fiche = modifier_textes(p.racine, p.id, SUPPORT_EDITION, 1, [{"chemin": chemin, "texte": ""}])

    assert fiche["version"] == 2
    assert ancien not in html(p, 2)


def test_vider_le_sous_titre_le_retire_du_support_et_de_la_demande(v1):
    # Bug visé : sous-titre vide publié comme une chaîne vide, ou gardé dans la demande.
    p = v1

    modifier_textes(p.racine, p.id, SUPPORT_EDITION, 1, [{"chemin": "sous_titre", "texte": ""}])

    assert lire(p, 2, "support.json").get("sous_titre") is None
    assert lire(p, 2, "rejeu.json")["demande"].get("sous_titre") is None


def test_l_action_modifier_textes_du_graphe_rend_la_fiche_de_la_nouvelle_version(v1):
    # Bug visé : action non branchée, ou `modifications` perdu par le schéma d'entrée du graphe.
    p = v1
    graphe = build_graphe_projet(p.racine)

    sortie = graphe.invoke(
        {
            "action": "modifier_textes",
            "projet": p.id,
            "support": SUPPORT_EDITION,
            "version": 1,
            "modifications": [{"chemin": TITRE_DIAPO, "texte": "Paris devance Lyon et Lille"}],
        }
    )

    assert sortie["ok"] is True, sortie
    assert sortie["resultat"] == lire(p, 2, "fiche.json")
    assert sortie["resultat"]["origine"] == "edition"


def test_l_action_modifier_textes_refusee_renvoie_ok_false_avec_le_message(v1):
    # Bug visé : l'`ErreurProjet` remonte en exception au lieu d'une sortie `ok: false`.
    p = v1
    graphe = build_graphe_projet(p.racine)

    sortie = graphe.invoke(
        {
            "action": "modifier_textes",
            "projet": p.id,
            "support": SUPPORT_EDITION,
            "version": 1,
            "modifications": [{"chemin": TITRE_DIAPO, "texte": ""}],
        }
    )

    assert sortie["ok"] is False, sortie
    assert isinstance(sortie["erreur"], str)
    assert sortie["erreur"].strip()
    assert not version(p, 2).exists()


def test_l_action_lire_textes_rend_les_textes_de_la_version_dans_l_ordre_du_support(v1):
    # Bug visé : textes lus ailleurs que dans la demande, ordre du dictionnaire, facultatif vide listé.
    p = v1
    graphe = build_graphe_projet(p.racine)

    sortie = graphe.invoke(
        {"action": "lire_textes", "projet": p.id, "support": SUPPORT_EDITION, "version": 1}
    )

    assert sortie["ok"] is True, sortie
    # Spec 55 : chaque texte porte en plus sa limite bloquante (`limite`, vérifiée dans
    # `test_spec_55_controles.py`) ; ici, la forme et l'ordre des textes.
    textes = sortie["resultat"]["textes"]
    assert set(sortie["resultat"]) == {"textes"}
    assert all(set(t) == {"chemin", "texte", "limite"} for t in textes)
    assert {"textes": [{"chemin": t["chemin"], "texte": t["texte"]} for t in textes]} == {
        "textes": [
            {"chemin": "titre", "texte": "Bilan des ventes"},
            {"chemin": "sous_titre", "texte": "Premier trimestre 2026"},
            {"chemin": "sections[0].titre", "texte": "Ventes"},
            {"chemin": TITRE_DIAPO, "texte": "Paris mène les ventes"},
            {
                "chemin": "sections[0].diapositives[0].sous_titre",
                "texte": "CA en k€, premier trimestre 2026",
            },
            {"chemin": COMMENTAIRE, "texte": "Paris fait 420, loin devant Lille."},
            {"chemin": "sections[0].diapositives[1].titre", "texte": "Le CA reste stable"},
            {"chemin": "sections[0].diapositives[1].sous_titre", "texte": "CA mensuel en k€"},
            {"chemin": "conclusion[0]", "texte": "Renforcer Lille"},
        ]
    }


def test_l_action_lire_textes_rend_le_texte_modifie_de_la_version_suivante(v1):
    # Bug visé : les textes viennent toujours de la première version.
    p = v1
    modifier_textes(
        p.racine,
        p.id,
        SUPPORT_EDITION,
        1,
        [{"chemin": TITRE_DIAPO, "texte": "Paris devance Lille"}],
    )
    graphe = build_graphe_projet(p.racine)

    sortie = graphe.invoke(
        {"action": "lire_textes", "projet": p.id, "support": SUPPORT_EDITION, "version": 2}
    )

    assert sortie["ok"] is True, sortie
    textes = {t["chemin"]: t["texte"] for t in sortie["resultat"]["textes"]}
    assert textes[TITRE_DIAPO] == "Paris devance Lille"


def test_l_action_lire_textes_refuse_une_version_sans_rejeu(v1):
    # Bug visé : la liste est reconstruite depuis le deck, et l'interface offre une édition impossible.
    p = v1
    (version(p, 1) / "rejeu.json").unlink()
    graphe = build_graphe_projet(p.racine)

    sortie = graphe.invoke(
        {"action": "lire_textes", "projet": p.id, "support": SUPPORT_EDITION, "version": 1}
    )

    assert sortie["ok"] is False, sortie
    assert sortie["erreur"].strip()


# --- Tests repris de test_graphe_projet.py ----------------------------------------


def test_lire_support_renvoie_le_support_et_le_logo(graphe_graphe_projet, racine):
    graphe_graphe_projet.invoke({"action": "creer", "nom": "Ventes"})
    ecrire_support(racine, "ventes", "bilan", 1, "Bilan v1")

    sortie = graphe_graphe_projet.invoke(
        {"action": "lire_support", "projet": "ventes", "support": "bilan", "version": 1}
    )

    lu = reussite(sortie)
    assert set(lu) == {"support", "logo"}
    assert lu["support"]["titre"] == "Bilan v1"
    assert lu["logo"] is None


# --- Tests repris de test_marque.py ----------------------------------------


def test_composer_sans_marque_publie_une_marque_neutre_et_la_fiche_porte_marque_nulle(
    projet_avec_analyses,
):
    from constat.supports import composer

    p = projet_avec_analyses

    resultat = composer(p.racine, p.id, copy.deepcopy(DEMANDE_DURCISSEMENT))

    assert resultat.ok is True, resultat.texte
    marque = support_publie(p)["marque"]
    assert marque["nom"] is None
    assert marque["couleurs"] == {}
    assert marque["logo"] is None
    assert resultat.fiche is not None
    assert resultat.fiche["marque"] is None


# --- Tests repris de test_projets.py ----------------------------------------


@pytest.mark.parametrize("fonction", ["lire_support"])
@pytest.mark.parametrize("id_invalide", ["Ventes"])
def test_un_id_de_projet_invalide_est_refuse_sans_rien_lire_ni_ecrire(
    projets_projets, racine, tmp_path, fonction, id_invalide
):
    # Des cibles réelles là où mènerait chaque id invalide : sans validation, l'appel réussirait.
    planter_faux_projet(racine / "x")
    planter_faux_projet(tmp_path / "ailleurs")
    for faux in ["Ventes", "-x", "a" * 61, "a/b"]:
        planter_faux_projet(dossier_projet(racine, faux))
    if id_invalide == "ABSOLU":
        id_invalide = str(tmp_path / "ailleurs")
    avant = instantane_projets(tmp_path)

    with pytest.raises(projets_projets.ErreurProjet):
        APPELS_PAR_PROJET[fonction](projets_projets, racine, id_invalide)

    assert instantane_projets(tmp_path) == avant


@pytest.mark.parametrize("support", ["../autre"])
def test_lire_support_refuse_un_id_de_support_invalide(projets_projets, racine, tmp_path, support):
    id_projet = creer(projets_projets, racine)
    dossier = dossier_projet(racine, id_projet)
    # Cibles réelles : `supports/../autre/v1/support.json` et `supports/../../x/...`.
    hors_supports = dossier / "autre" / "v1"
    hors_supports.mkdir(parents=True)
    (hors_supports / "support.json").write_text('{"diapositives": []}', encoding="utf-8")
    autre_projet = dossier_projet(racine, "x") / "v1"
    autre_projet.mkdir(parents=True)
    (autre_projet / "support.json").write_text('{"diapositives": []}', encoding="utf-8")
    ecrire_support_projets(dossier, "S", 1, "majuscules")
    avant = instantane_projets(tmp_path)

    with pytest.raises(projets_projets.ErreurProjet):
        lire_support(racine, id_projet, support, 1)

    assert instantane_projets(tmp_path) == avant


def test_ouvrir_projet_rend_la_derniere_version_de_chaque_support(projets_projets, racine):
    id_projet = creer(projets_projets, racine)
    dossier = dossier_projet(racine, id_projet)
    for n in range(1, 11):  # v9 < v10 : un tri alphabétique rendrait v9
        ecrire_support_projets(dossier, "bilan", n, f"Bilan v{n}")
    ecrire_support_projets(dossier, "synthese", 1, "Synthèse")

    supports = {
        s["support"]: s for s in projets_projets.ouvrir_projet(racine, id_projet)["supports"]
    }

    assert set(supports) == {"bilan", "synthese"}
    assert supports["bilan"]["titre"] == "Bilan v10"
    assert supports["bilan"]["version"] == 10
    assert supports["bilan"]["versions"] == 10
    assert supports["synthese"]["versions"] == 1


def test_lire_support_rend_le_support_de_la_version_demandee(projets_projets, racine):
    id_projet = creer(projets_projets, racine)
    dossier = dossier_projet(racine, id_projet)
    ecrire_support_projets(dossier, "bilan", 1, "Premier")
    ecrire_support_projets(dossier, "bilan", 2, "Second")

    assert lire_support(racine, id_projet, "bilan", 1)["support"]["titre"] == "Premier"
    assert lire_support(racine, id_projet, "bilan", 2)["support"]["titre"] == "Second"


@pytest.mark.parametrize(("support", "version"), [("bilan", 3), ("bilan", 0)])
def test_lire_un_support_ou_une_version_inconnus_est_refuse(
    projets_projets, racine, support, version
):
    id_projet = creer(projets_projets, racine)
    ecrire_support_projets(dossier_projet(racine, id_projet), "bilan", 1, "Premier")

    with pytest.raises(projets_projets.ErreurProjet):
        lire_support(racine, id_projet, support, version)


# --- Tests repris de test_relecture.py ----------------------------------------


@pytest.mark.parametrize("fichier", ["support.json", "rejeu.json", "fiche.json"])
def test_r6_aucun_fichier_publie_ne_contient_le_chemin_du_dossier_des_donnees(
    projet_avec_analyses, fichier
):
    p = projet_avec_analyses
    ecrire_marque(p)

    resultat = composer(p.racine, p.id, copy.deepcopy(DEMANDE_RELECTURE))

    assert resultat.ok is True, resultat.texte
    contenu = (version_publiee(p) / fichier).read_text(encoding="utf-8")
    assert sans_chemin_relecture(contenu, p.racine)


# --- Tests repris de test_relecture_lot3_b.py ----------------------------------------


def test_i2_la_provenance_d_une_analyse_sans_sources_ne_lie_rien(ventes, monkeypatch):
    # Bug attrapé : `_tables_lues` (provenance, spec 29) et la recette (spec 14) lisent les tables
    # d'un SQL par `duckdb.get_table_names`, qui le lie sur une connexion non verrouillée (un
    # `read_csv('/chemin')` ou une URL serait ouvert).
    ventes.interroger("ca-par-ville", CA_PAR_VILLE)
    meta = ventes.meta("ca-par-ville")
    meta.pop("sources")
    meta["sql"] = f"{CA_PAR_VILLE} -- {MARQUE_I2}"
    ventes.chemin_meta("ca-par-ville").write_text(json.dumps(meta), encoding="utf-8")
    liees: list[str] = []
    reel = duckdb.get_table_names

    def espion(sql: str, *args: Any, **kwargs: Any) -> Any:
        if MARQUE_I2 in str(sql):
            liees.append(str(sql)[:60])
        return reel(sql, *args, **kwargs)

    monkeypatch.setattr(duckdb, "get_table_names", espion)

    fiche = ventes.composer(DEMANDE_UNE_DIAPO)

    assert liees == []
    assert [s["table"] for s in fiche["provenance"]["sources"]] == ["ventes"]


def test_i3_la_tete_ne_masque_aucune_preuve_et_ouvrir_lit_les_valeurs_une_fois(
    tmp_path, monkeypatch
):
    # Bug attrapé : chaque construction de la tête (donc chaque appel du modèle) rouvre le projet
    # avec les preuves masquées de chaque support : une connexion DuckDB et une relecture des
    # sources sensibles par support, pour rien (la tête ne lit pas les supports).
    p = ProjetRl3b(tmp_path / "donnees")
    p.deposer("croissance", ENTETE_CROISSANCE, [("Paris", 5.0), ("Lyon", 12.0)])
    p.interroger(EVOLUTION, SQL_EVOLUTION)
    p.composer(demande_croissance("Suivi des villes", "Paris progresse de 5 %."))
    p.composer(demande_croissance("Bilan des villes", "Lyon gagne 12 %."))
    appels: list[int] = []
    reel = requetes.masquage

    def espion(dossier: Path, sqls: Any, *copies: Any) -> requetes.Masquage:
        appels.append(len(sqls))
        return reel(dossier, sqls, *copies)

    monkeypatch.setattr(requetes, "masquage", espion)

    middleware.tete_projet(p.racine, p.id)
    assert appels == []

    ouvert = p.graphe(action="ouvrir")["resultat"]
    assert len(appels) == 1
    assert len(ouvert["supports"]) == 2
    assert all(s["preuves"] for s in ouvert["supports"])


@pytest.mark.parametrize("moment", ["a-la-publication", "apres-la-publication"])
def test_m7_un_nombre_prouve_aussi_par_une_cellule_cachee_n_a_pas_de_proposition(tmp_path, moment):
    # Bug attrapé : « 12 % » est prouvé par une cellule visible (evolution_pct) ET une cellule
    # cachée (prime 0,12, colonne sensible) ; la condition « une seule cellule » ne compte que la
    # visible et propose « 9 % » d'après une cellule choisie à l'aveugle.
    p = ProjetRl3b(tmp_path / "donnees")
    p.deposer("croissance", ENTETE_PRIME, AVANT_PRIME)
    if moment == "a-la-publication":
        p.marquer_sensibles("croissance", "prime")
    p.interroger(EVOLUTION, SQL_PRIME)
    p.composer(
        demande_croissance("Suivi des villes", "Lyon gagne 12 %.", "Lille progresse de 3 %.")
    )
    if moment == "apres-la-publication":
        p.marquer_sensibles("croissance", "prime")
    automatisations.creer(p.racine, p.id, p.support, version=1, titre="Suivi")
    p.deposer("croissance", ENTETE_PRIME, APRES_PRIME)

    resultat = automatisations.rejouer(p.racine, p.id, "suivi")

    assert resultat["etat"] == "textes_a_revoir", resultat
    textes = {t["chemin"]: t for t in resultat["textes"]}
    assert not textes[COMMENTAIRE].get("proposition")
    assert textes[CONCLUSION]["proposition"] == "Lille progresse de 2 %."  # témoin


def test_m8_un_nombre_absent_d_un_titre_de_diapositive_refuse_le_support(tmp_path):
    # Spec 55 (règle changée) : les titres de diapositive sont contrôlés par constat comme les
    # autres textes. Un nombre qu'aucune cellule ne porte refuse le support avant le rendu, au
    # lieu d'être publié « à titre d'information ».
    p = ProjetRl3b(tmp_path / "donnees")
    p.deposer("croissance", ENTETE_CROISSANCE, [("Paris", 5.0), ("Lyon", 12.0)])
    p.interroger(EVOLUTION, SQL_EVOLUTION)
    demande = demande_croissance("Suivi des villes", "Paris progresse de 5 %.")
    # Part de Lyon (12 / 17) : aucune cellule ne la porte.
    demande["sections"][0]["diapositives"][0]["titre"] = "Lyon pèse 71 %"

    resultat = supports.composer(p.racine, p.id, copy.deepcopy(demande))

    assert resultat.ok is False
    assert "TITLE_NUMBER_UNVERIFIED" in resultat.texte
    assert "71 %" in resultat.texte


def test_m9_certifier_apres_la_publication_marque_l_analyse_dans_la_provenance_lue(tmp_path):
    # Bug attrapé : `certifiee` est figé à la publication : une analyse certifiée ensuite n'est
    # pas marquée dans « Preuves » ni dans la fiche du support (spec 30, interface).
    p = ProjetRl3b(tmp_path / "donnees")
    p.deposer("croissance", ENTETE_CROISSANCE, [("Paris", 5.0), ("Lyon", 12.0)])
    p.interroger(EVOLUTION, SQL_EVOLUTION)
    p.composer(demande_croissance("Suivi des villes", "Paris progresse de 5 %."))

    p.certifier(EVOLUTION, "evolution par ville")

    lues = supports.lire_preuves(p.racine, p.id, p.support, 1)
    assert {a["id"]: a["certifiee"] for a in lues["provenance"]["analyses"]} == {EVOLUTION: True}
    (support,) = projets.ouvrir_projet(p.racine, p.id)["supports"]
    assert support["provenance"]["analyses"][0]["certifiee"] is True
    certifiees.retirer(p.racine, p.id, EVOLUTION)
    lues = supports.lire_preuves(p.racine, p.id, p.support, 1)
    assert lues["provenance"]["analyses"][0]["certifiee"] is False


def test_m6_une_analyse_d_une_seule_ligne_sans_texte_recoit_sa_proposition(tmp_path):
    # Bug attrapé : un repère vide empêche toute proposition, donc rien pour une analyse d'une
    # seule ligne (« Le total atteint 480 € »), alors que la ligne est sans ambiguïté.
    p = ProjetRl3b(tmp_path / "donnees")
    p.deposer("ventes", ("ville", "ca"), [("Paris", 300), ("Lyon", 180)])
    # Une ligne, sans cellule de texte (l'année est un nombre) : le repère de 480 est vide.
    p.interroger("total", "SELECT 2026 AS annee, sum(ca) AS ca FROM ventes", "CA total")
    demande = demande_croissance("Total des ventes", "Le total atteint 480 €.")
    demande["sections"][0]["diapositives"][0]["analyse"] = "total"
    p.composer(demande)
    automatisations.creer(p.racine, p.id, p.support, version=1, titre="Total")
    p.deposer("ventes", ("ville", "ca"), [("Paris", 340), ("Lyon", 180)])

    resultat = automatisations.rejouer(p.racine, p.id, "total")

    assert resultat["etat"] == "textes_a_revoir", resultat
    textes = {t["chemin"]: t for t in resultat["textes"]}
    assert textes[COMMENTAIRE]["proposition"] == "Le total atteint 520 €."


# --- Tests repris de test_relecture_lot3_c.py ----------------------------------------


def test_au_rejeu_une_contradiction_qui_a_change_revient_en_revue(racine):
    # Bug attrapé : le filtre « déjà signalé » ne compare que `(chemin, nature)` : « Lyon mène »,
    # signalé quand Paris était premier, n'est pas revu quand Marseille passe premier.
    rejeu = rejouer_classement(racine, [("Paris", 300), ("Lyon", 430), ("Marseille", 900)])

    assert rejeu["etat"] == "textes_a_revoir", rejeu
    (texte,) = rejeu["textes"]
    assert texte["raison"] == "sens" and "Marseille" in texte["constat"]


def test_au_rejeu_la_meme_contradiction_avec_d_autres_chiffres_ne_revient_pas(racine):
    # Bug attrapé : la comparaison du texte du constat inclut ses chiffres : la contradiction
    # déjà publiée (Paris reste premier) revient en revue à chaque nouvelle donnée.
    rejeu = rejouer_classement(racine, [("Paris", 600), ("Lyon", 450), ("Marseille", 200)])

    assert rejeu["etat"] == "publie", rejeu


# --- Tests repris de test_relecture_lot3_d.py ----------------------------------------


def test_un_repere_valide_masque_toujours_l_identifiant_de_son_document(
    racine: Path, projet_rl3d: str
):
    # Contrôle : le correctif ne casse pas la citation ; `@plan-2026` couvre « 4,2 M€ ».
    resultat = supports.composer(
        racine,
        projet_rl3d,
        demande_avec_commentaire("L'objectif du plan est de 4,2 M€ (@plan-2026)."),
        documents=["plan-2026"],
    )

    assert resultat.ok, resultat.texte  # tous les contrôles passés


@pytest.mark.parametrize("sensible", [False, True], ids=["non-sensible", "sensible"])
def test_le_sens_par_jev_n_est_jamais_demande_pour_un_projet_sensible(
    racine: Path, faux_classifieur: Any, monkeypatch: pytest.MonkeyPatch, sensible: bool
):
    # Bug attrapé : `composer_support` passe le classifieur à `supports.composer` même pour un
    # projet sensible ; avec `SENS_PAR_JEV`, ses phrases partent vers TypeSafe.
    monkeypatch.setattr(config, "SENS_PAR_JEV", True)
    identifiant = projets.creer_projet(racine, "Mensuel")["id"]
    projets.ajouter_source(
        racine,
        identifiant,
        "mensuel.csv",
        csv_de_rl3d(("mois", "ca"), [("2026-01", 420), ("2026-02", 400), ("2026-03", 388)]),
    )
    resultat = requetes.interroger(
        racine, identifiant, "SELECT mois, ca FROM mensuel ORDER BY mois", "ca-mensuel", "CA"
    )
    assert resultat.ok, resultat.texte
    projets.definir_sensibilite(racine, identifiant, sensible)
    classifieur = faux_classifieur(illisible=True)

    _composer_par_l_outil(racine, identifiant, classifieur)

    if sensible:
        assert classifieur.appels == 0
    else:
        assert classifieur.appels >= 1  # contrôle : le même support consulte Jev ailleurs


# --- Tests repris de test_relecture_lot3_g.py ----------------------------------------


def test_une_composition_tardive_ne_recree_pas_le_dossier_du_projet_supprime(
    projet_avec_analyses, monkeypatch: pytest.MonkeyPatch
):
    # Bug attrapé : le projet est supprimé pendant les contrôles, `supports/` est recréé sous
    # `projets/<id>` et le projet réapparaît sans `projet.json`.
    p = projet_avec_analyses
    original = supports._recette

    def supprime_puis_recette(*args: Any, **kwargs: Any) -> Any:
        projets.supprimer_projet(p.racine, p.id, "Ventes test")
        return original(*args, **kwargs)

    monkeypatch.setattr(supports, "_recette", supprime_puis_recette)
    demande = {
        "titre": "Bilan des ventes",
        "sections": [
            {
                "titre": "Ventes",
                "diapositives": [
                    {
                        "analyse": "ventes-par-ville",
                        "titre": "Paris mène les ventes",
                        "polarite": "HIGHER_IS_BETTER",
                    }
                ],
            }
        ],
        "conclusion": ["Renforcer Lille"],
    }

    resultat = supports.composer(p.racine, p.id, demande)

    assert resultat.ok is False, resultat.texte
    assert (p.racine / "corbeille").exists(), resultat.texte  # la suppression a eu lieu
    assert not p.dossier.exists(), sorted(p.dossier.rglob("*"))


def test_la_liste_des_supports_garde_l_etat_illisible_pour_masquer_les_avertissements(
    illisible,
):
    # Bug attrapé : `fiches_lisibles` reconstruit un `Masquage` sans `illisible`.
    racine, id_projet = illisible
    version = racine / "projets" / id_projet / "supports" / "bilan" / "v1"
    (version / "donnees").mkdir(parents=True)
    (version / "donnees" / "par-ville.csv").write_text("ville,ca\nA,1\n", encoding="utf-8")
    (version / "rejeu.json").write_text(
        json.dumps({"requetes": [{"id": "par-ville", "sql": "SELECT 1"}]}), encoding="utf-8"
    )
    fiche = {
        "support": "bilan",
        "version": 1,
        "preuves": [],
        "provenance": {
            "analyses": [
                {"id": "par-ville", "avertissements": [{"code": "X", "texte": "attention Quimper"}]}
            ],
            "sources": [],
        },
    }
    (version / "fiche.json").write_text(json.dumps(fiche), encoding="utf-8")

    (support,) = projets.ouvrir_projet(racine, id_projet)["supports"]

    assert "Quimper" not in json.dumps(support["provenance"])


# --- Tests repris de test_spec_22.py ----------------------------------------


def test_les_analyses_d_avant_la_spec_ne_bloquent_pas_composer(projet_s22):
    # Bug attrapé : `composer` refuse toute analyse sans `sources`, les projets existants cassent.
    for id_analyse in ANALYSES_S22:
        retirer_cles(
            projet_s22.dossier / "analyses" / f"{id_analyse}.json", "sources", "calculee_le"
        )
    projet_s22.deposer_ventes(LYON_PLUS_30_S22)
    assert perimees(projet_s22.dossier) == {}

    resultat = supports.composer(projet_s22.racine, projet_s22.id, copy.deepcopy(DEMANDE_S22))

    assert REFUS_PERIMEES not in resultat.texte
    assert resultat.ok, resultat.texte


def test_composer_refuse_un_support_qui_cite_une_analyse_perimee_et_nomme_analyse_et_table(
    projet_s22,
):
    # Bug attrapé : le support d'octobre repart avec les chiffres d'octobre, qui passent le contrôle.
    projet_s22.deposer_ventes(LYON_PLUS_30_S22)

    resultat = supports.composer(projet_s22.racine, projet_s22.id, copy.deepcopy(DEMANDE_S22))

    assert resultat.ok is False
    assert REFUS_PERIMEES in resultat.texte
    (ligne,) = [ligne for ligne in resultat.texte.splitlines() if "ca-par-ville" in ligne]
    assert "ventes" in ligne
    assert "surfaces" not in resultat.texte  # l'analyse à jour n'est pas nommée
    assert CORRECTIF_PERIMEES in resultat.texte
    assert projet_s22.rien_publie()


def test_le_refus_dit_la_peremption_et_le_chiffre_faux_ensemble(projet_s22):
    # Bug attrapé : le modèle corrige un chiffre refusé, puis repart sur l'analyse périmée ; ou
    # (spec 85) le refus tait l'une des deux familles.
    projet_s22.deposer_ventes(LYON_PLUS_30_S22)
    demande = diapositive_s22(0, commentaire="Paris fait 999.")

    resultat = supports.composer(projet_s22.racine, projet_s22.id, demande)

    assert resultat.ok is False
    assert "périm" in resultat.texte.lower(), resultat.texte
    assert "ca-par-ville" in resultat.texte
    assert "999" in resultat.texte
    assert projet_s22.rien_publie()


def test_composer_ne_relance_aucune_requete_lui_meme(projet_s22):
    # Bug attrapé : `composer` recalcule l'analyse en silence, le texte du modèle ne suit pas.
    projet_s22.deposer_ventes(LYON_PLUS_30_S22)
    avant = (projet_s22.dossier / "analyses" / "ca-par-ville.csv").read_bytes()

    supports.composer(projet_s22.racine, projet_s22.id, copy.deepcopy(DEMANDE_S22))

    assert (projet_s22.dossier / "analyses" / "ca-par-ville.csv").read_bytes() == avant
    assert perimees(projet_s22.dossier) == {"ca-par-ville": ["ventes"], "ca-au-m2": ["ventes"]}


def test_apres_un_nouvel_interroger_du_meme_id_le_support_est_publie(projet_s22):
    # Bug attrapé : le refus reste collé (empreinte de l'analyse jamais mise à jour).
    projet_s22.deposer_ventes(LYON_PLUS_30_S22)
    refus = supports.composer(projet_s22.racine, projet_s22.id, copy.deepcopy(DEMANDE_S22))
    assert REFUS_PERIMEES in refus.texte

    projet_s22.interroger("ca-par-ville")
    resultat = supports.composer(projet_s22.racine, projet_s22.id, copy.deepcopy(DEMANDE_S22))

    assert resultat.ok is True, resultat.texte
    assert projet_s22.versions() == ["v1"]


def test_rejouer_publie_apres_un_redepot_sans_refus_de_peremption(publie_s22):
    # Bug attrapé : le rejeu passe par le contrôle de péremption avant de relancer ses requêtes.
    automatisations = importlib.import_module("constat.automatisations")
    automatisations.creer(
        publie_s22.racine, publie_s22.id, SUPPORT_EDITION, version=1, titre="Bilan des ventes"
    )
    publie_s22.deposer_ventes(LYON_PLUS_30_S22)
    assert "ca-par-ville" in perimees(publie_s22.dossier)

    resultat = automatisations.rejouer(publie_s22.racine, publie_s22.id, "bilan-des-ventes")

    assert resultat["etat"] == "publie", resultat
    assert publie_s22.versions() == ["v1", "v2"]


def test_modifier_textes_publie_alors_que_les_analyses_citees_sont_perimees(publie_s22):
    # Bug attrapé : l'édition contrôle les analyses du projet au lieu des données figées de la version.
    publie_s22.deposer_ventes(LYON_PLUS_30_S22)
    assert "ca-par-ville" in perimees(publie_s22.dossier)

    fiche = supports.modifier_textes(
        publie_s22.racine,
        publie_s22.id,
        SUPPORT_EDITION,
        1,
        [{"chemin": COMMENTAIRE, "texte": "Paris garde la tête."}],
    )

    assert fiche["version"] == 2
    assert publie_s22.versions() == ["v1", "v2"]


def test_composer_accepte_une_adresse_qui_est_une_cellule_de_l_analyse_citee(projet_s22):
    # Bug attrapé : toute adresse refusée, même celle que les données portent telle quelle.
    resultat = requetes.interroger(projet_s22.racine, projet_s22.id, PAGES, "pages", "CA par page")
    assert resultat.ok, resultat.texte

    resultat = supports.composer(
        projet_s22.racine, projet_s22.id, demande_sur_pages("Détail sur https://exemple.test/paris")
    )

    assert resultat.ok is True, resultat.texte


def test_modifier_textes_accepte_une_adresse_saisie_par_l_utilisateur(publie_s22):
    # Bug attrapé : le contrôle des adresses appliqué à l'édition, contre la décision 0006.
    texte = "Voir [le rapport](https://exemple.test/rapport)."

    fiche = supports.modifier_textes(
        publie_s22.racine,
        publie_s22.id,
        SUPPORT_EDITION,
        1,
        [{"chemin": COMMENTAIRE, "texte": texte}],
    )

    assert fiche["version"] == 2
    assert publie_s22.versions() == ["v1", "v2"]


@pytest.mark.parametrize("charge", list(CHARGES.values()), ids=list(CHARGES))
def test_le_support_publie_ne_fabrique_aucun_lien_ni_balise_a_partir_d_un_texte(publie_s22, charge):
    # Garde. Bug attrapé : un texte est interprété en Markdown ou en HTML (lien cliquable vers
    # l'extérieur, `javascript:`, script), découpé, ou transformé en une autre structure.
    textes = {
        chemin: f"Paris mène les ventes, voir {charge} {repere(k)}"
        for k, chemin in enumerate(CHAMPS_MODIFIABLES)
    }
    modifications = [{"chemin": c, "texte": t} for c, t in textes.items()]

    fiche = supports.modifier_textes(
        publie_s22.racine, publie_s22.id, SUPPORT_EDITION, 1, modifications
    )

    assert fiche["version"] == 2
    fichier = publie_s22.dossier / "supports" / SUPPORT_EDITION / "v2" / "support.json"
    lu = supports.lire_support(publie_s22.racine, publie_s22.id, SUPPORT_EDITION, 2)
    for structure in (json.loads(fichier.read_text(encoding="utf-8")), lu):
        presentes = chaines(structure)
        for chemin, texte in textes.items():
            if chemin not in NON_AFFICHES:
                assert texte in presentes, f"{chemin} absent ou transformé"
        # La charge n'apparaît que dans le texte saisi, entier.
        assert all(t in textes.values() for t in presentes if charge in t)


# --- Tests repris de test_spec_27.py ----------------------------------------


def test_un_test_bloquant_en_echec_d_une_source_non_attendue_n_arrete_pas_le_rejeu(
    qualite, contrats_s27, automatise_s27
):
    # Bug attrapé : le rejeu relit les contrôles de toutes les sources du projet, pas seulement
    # de celles que le support attend.
    deposer(automatise_s27.racine, automatise_s27.id, "agences", ("nom",), [("Nord",), ("Sud",)])
    (declare,) = declarer(
        contrats_s27,
        automatise_s27.racine,
        automatise_s27.id,
        "agences",
        bloquant(type="lignes_min", minimum=100),
    )
    assert (
        resultats_par_id(qualite, automatise_s27.racine, automatise_s27.id, "agences")[
            declare["id"]
        ]["etat"]
        == "echec"
    )

    resultat = automatise_s27.rejouer()

    assert resultat["etat"] == "publie", resultat


# --- Tests repris de test_spec_28.py ----------------------------------------


@pytest.mark.parametrize(
    "texte",
    [
        pytest.param({"titre": "Le total atteint 999 ce trimestre"}, id="titre-de-diapositive"),
    ],
)
def test_un_support_qui_ecrit_999_d_apres_select_999_est_refuse_pour_chiffre_non_verifie(
    analyses_de_chiffres, texte
):
    # Bug attrapé : `SELECT 999 AS total` prouve le « 999 » d'un commentaire, d'un sous-titre ou
    # d'une conclusion, ou le titre de la diapositive échappe au contrôle de constat.
    resultat = composer_s28(analyses_de_chiffres, demande_s28("total-faux", **texte))

    assert resultat.ok is False
    assert "999" in resultat.texte
    if "commentaire" in texte:
        assert "non vérifié" in resultat.texte


def test_la_colonne_hors_donnees_ne_prouve_rien_mais_une_vraie_colonne_de_la_meme_analyse_si(
    analyses_de_chiffres,
):
    # Bug attrapé : toute l'analyse est écartée dès qu'une de ses colonnes est hors données (le
    # CA de Paris, lui, est un vrai résultat), ou aucune colonne ne l'est (« 777 » passe).
    refuse = composer_s28(
        analyses_de_chiffres,
        demande_s28("ca-et-objectif", commentaire="L'objectif de 777 approche."),
    )
    accepte = composer_s28(
        analyses_de_chiffres, demande_s28("ca-et-objectif", commentaire="Paris fait 621.")
    )

    assert refuse.ok is False
    assert "777" in refuse.texte
    assert accepte.ok, accepte.texte


def test_un_nombre_d_une_vraie_analyse_passe_dans_le_commentaire_et_dans_le_titre(
    analyses_de_chiffres,
):
    # Bug attrapé : le contrôle du titre refuse tout nombre dès qu'une analyse du support est hors
    # données, ou le commentaire d'une analyse saine est refusé.
    commentaire = composer_s28(
        analyses_de_chiffres, demande_s28("ca-par-ville", commentaire="Paris fait 621.")
    )
    titre = composer_s28(
        analyses_de_chiffres, demande_s28("ca-par-ville", titre="Paris atteint 621")
    )

    assert commentaire.ok, commentaire.texte
    assert titre.ok, titre.texte


def test_le_titre_d_une_analyse_saine_est_refuse_par_constat_une_seule_fois(analyses_de_chiffres):
    # Spec 55 : constat contrôle tous les titres de diapositive (`TITLE_NUMBER_UNVERIFIED`), et
    # le refus le nomme une seule fois.
    resultat = composer_s28(
        analyses_de_chiffres, demande_s28("ca-par-ville", titre="Le total atteint 999")
    )

    assert resultat.ok is False
    assert resultat.texte.count("TITLE_NUMBER_UNVERIFIED") == 1


# --- Tests repris de test_spec_29.py ----------------------------------------


def test_la_fiche_garde_les_preuves_des_seuls_textes_qui_portent_un_nombre(nominal):
    # Bug attrapé : un chemin par texte, nombre ou non (fiche gonflée), ou un texte chiffré oublié.
    fiche = nominal.fiche()

    assert {p["chemin"] for p in fiche["preuves"]} == {TITRE, SOUS_TITRE, COMMENTAIRE, CONCLUSION}


def test_le_commentaire_est_prouve_contre_l_analyse_de_sa_diapositive_seulement(nominal):
    # Bug attrapé : périmètre de tout le support pour un commentaire (le 5 de `ca-par-jour`
    # serait cité à tort) ; ligne comptée dans l'ordre du fichier source au lieu de l'analyse.
    (nombre,) = nombres_de_s29(nominal.fiche(), COMMENTAIRE)

    assert (nombre["nombre"], nombre["etat"]) == ("5 %", "retrouve")
    assert nombre["cellules"] == [
        {"analyse": EVOLUTION, "colonne": "evolution_pct", "ligne": 3, "repere": {"ville": "Paris"}}
    ]


def test_la_conclusion_est_prouvee_contre_les_analyses_du_support(nominal):
    # Bug attrapé : la conclusion est prouvée contre une seule analyse, ou pas du tout.
    (nombre,) = nombres_de_s29(nominal.fiche(), CONCLUSION)

    assert (nombre["nombre"], nombre["etat"]) == ("3 %", "retrouve")
    assert [(c["analyse"], c["ligne"]) for c in nombre["cellules"]] == [(EVOLUTION, 1)]


def test_une_annee_du_sous_titre_est_exemptee_avec_sa_raison_dans_la_fiche(nominal):
    # Bug attrapé : l'année est « absente » (support classé non vérifié à tort) ou sans raison.
    (nombre,) = nombres_de_s29(nominal.fiche(), SOUS_TITRE)

    assert (nombre["nombre"], nombre["etat"]) == ("2026", "exempte")
    assert nombre["raison"].strip()


def test_la_provenance_ne_liste_que_les_tables_lues_par_les_analyses_citees(nominal):
    # Bug attrapé : toutes les sources du projet sont listées (`stocks`, lue par personne).
    sources = nominal.fiche()["provenance"]["sources"]

    assert sorted(s["table"] for s in sources) == ["croissance", "jours"]


def test_la_provenance_d_une_source_reprend_empreinte_depot_et_nombre_de_lignes(nominal):
    # Bug attrapé : empreinte recalculée sur autre chose que le profil du dépôt, `depose_le` perdu.
    sources = {s["table"]: s for s in nominal.fiche()["provenance"]["sources"]}

    for table, lignes_attendues in (("croissance", 3), ("jours", 2)):
        profil = nominal.profil(table)
        assert sources[table]["empreinte"] == profil["empreinte"]
        assert sources[table]["depose_le"] == profil["depose_le"]
        assert sources[table]["lignes"] == lignes_attendues


def test_date_max_est_le_maximum_des_colonnes_de_date_ou_null(nominal):
    # Bug attrapé : `date_max` prend la date du dépôt, ou une chaîne vide au lieu de `null`.
    sources = {s["table"]: s for s in nominal.fiche()["provenance"]["sources"]}

    assert sources["croissance"]["date_max"] is None
    assert str(sources["jours"]["date_max"]).startswith("2026-03-12")


def test_la_provenance_des_analyses_garde_id_date_de_calcul_certification_et_avertissements(
    nominal,
):
    # Bug attrapé : `calculee_le` remplacé par la date de publication, `certifiee` vrai avant la
    # spec 30, avertissements d'analyse perdus.
    analyses = {a["id"]: a for a in nominal.fiche()["provenance"]["analyses"]}

    assert sorted(analyses) == [JOURS_ID, EVOLUTION]
    for id_analyse, analyse in analyses.items():
        assert analyse["calculee_le"] == nominal.meta(id_analyse)["calculee_le"]
        assert analyse["certifiee"] is False
        assert analyse["avertissements"] == []


def test_la_provenance_garde_les_versions_de_duckdb_et_du_rendu(nominal):
    # Bug attrapé : version écrite en dur, ou outils absents : on ne saurait plus avec quoi le
    # chiffre a été calculé. Spec 55 : le rendu est celui de constat.
    outils = nominal.fiche()["provenance"]["outils"]

    assert outils["duckdb"] == duckdb.__version__
    assert outils["rendu"] == f"constat {importlib.metadata.version('constat-agent')}"


def test_confiance_verifie_sans_nombre_absent_ni_avertissement_d_analyse(nominal):
    # Bug attrapé : une année exemptée ou un nombre retrouvé fait baisser la confiance.
    fiche = nominal.fiche()

    # Spec 55 : « Lyon devance Paris » n'a pas de verbe du lexique de la spec 31 (`TITRE_SUJET`,
    # simple avertissement, sans effet sur la confiance). Aucun autre.
    assert [a for a in fiche["avertissements"] if not a.startswith("TITRE_SUJET : ")] == []
    assert fiche["confiance"] == "verifie"


def test_confiance_a_verifier_quand_une_analyse_citee_a_un_avertissement(avertie_fige):
    # Bug attrapé : seuls les nombres absents baissent la confiance : le support semble sûr alors
    # que sa requête a levé une réserve démontrée (spec 74 : jointure qui démultiplie).
    assert avertie_fige.fiche()["confiance"] == "a_verifier"


def test_la_provenance_garde_les_avertissements_de_l_analyse(avertie_fige):
    # Bug attrapé : les avertissements de la méta ne sont pas copiés dans la fiche.
    (analyse,) = avertie_fige.fiche()["provenance"]["analyses"]

    assert analyse["avertissements"] == [
        {"code": "JOINTURE_DEMULTIPLIE", "texte": "jointure qui répète"}
    ]


def test_confiance_non_verifie_quand_un_texte_saisi_porte_un_nombre_absent(nominal):
    # Bug attrapé : un texte saisi non vérifié (décision 0006) laisse la confiance à `verifie`.
    fiche = supports.modifier_textes(
        nominal.racine,
        nominal.id,
        nominal.support,
        1,
        [{"chemin": COMMENTAIRE, "texte": "Paris progresse de 999 %."}],
    )

    assert fiche["confiance"] == "non_verifie"
    assert nominal.fiche(2)["confiance"] == "non_verifie"
    (nombre,) = nombres_de_s29(nominal.fiche(2), COMMENTAIRE)
    assert (nombre["nombre"], nombre["etat"]) == ("999 %", "absent")


def test_l_edition_recalcule_la_preuve_du_texte_modifie(nominal):
    # Bug attrapé : la version éditée recopie les preuves de la précédente : le nouveau nombre n'a
    # aucune preuve, l'ancien en garde une.
    supports.modifier_textes(
        nominal.racine,
        nominal.id,
        nominal.support,
        1,
        [{"chemin": COMMENTAIRE, "texte": "Lille progresse de 3 %."}],
    )

    (nombre,) = nombres_de_s29(nominal.fiche(2), COMMENTAIRE)
    assert nombre["nombre"] == "3 %"
    assert nombre["cellules"][0]["repere"] == {"ville": "Lille"}
    assert nombre["cellules"][0]["ligne"] == 1


def test_l_edition_garde_provenance_et_cellules_des_donnees_figees_de_la_version(nominal):
    # Bug attrapé : la provenance de la version éditée est relue sur les sources et analyses du
    # moment : elle décrit des données que la version ne montre pas (spec 15 : données figées).
    ancienne = nominal.fiche()
    nominal.deposer("croissance", ENTETE_CROISSANCE, APRES)
    nominal.interroger(EVOLUTION, SQL_EVOLUTION)

    supports.modifier_textes(
        nominal.racine,
        nominal.id,
        nominal.support,
        1,
        [{"chemin": CONCLUSION, "texte": "Soutenir Lille."}],
    )

    nouvelle = nominal.fiche(2)
    assert nouvelle["provenance"]["sources"] == ancienne["provenance"]["sources"]
    assert nouvelle["provenance"]["analyses"] == ancienne["provenance"]["analyses"]
    assert nombres_de_s29(nouvelle, TITRE) == nombres_de_s29(ancienne, TITRE)


def test_modifier_une_version_sans_preuves_publie_une_version_qui_en_a(nominal):
    # Bug attrapé : l'édition d'une version d'avant la spec échoue faute de preuves à recopier, ou
    # recopie leur absence dans la version suivante.
    retirer_cles_s29(nominal.version() / "fiche.json", "preuves", "provenance", "confiance")

    supports.modifier_textes(
        nominal.racine,
        nominal.id,
        nominal.support,
        1,
        [{"chemin": CONCLUSION, "texte": "Soutenir Lille."}],
    )

    fiche = nominal.fiche(2)
    assert {p["chemin"] for p in fiche["preuves"]} == {TITRE, SOUS_TITRE, COMMENTAIRE}
    assert fiche["confiance"] in {"verifie", "a_verifier"}


def test_lire_preuves_rend_preuves_provenance_et_confiance_de_la_version(nominal_fige):
    # Bug attrapé : l'action recalcule au lieu de lire la version, ou oublie un des trois blocs.
    p = nominal_fige
    fiche = p.fiche()

    resultat = lire_preuves(p.racine, p.id, p.support, 1)

    assert resultat["preuves"] == fiche["preuves"]
    assert resultat["provenance"] == fiche["provenance"]
    assert resultat["confiance"] == fiche["confiance"]
    assert resultat.get("etat") != "non_disponibles"


def test_lire_preuves_rend_pour_chaque_analyse_citee_son_sql_sa_description_et_ses_choix(
    nominal_fige,
):
    # Bug attrapé : une analyse non citée (ou citée deux fois) dans la liste ; SQL ou description
    # perdus (le lecteur ne peut plus relire la requête).
    p = nominal_fige

    resultat = lire_preuves(p.racine, p.id, p.support, 1)

    assert sorted(a["id"] for a in resultat["analyses"]) == [JOURS_ID, EVOLUTION]
    evolution = analyse_de(resultat, EVOLUTION)
    assert evolution["sql"] == SQL_EVOLUTION
    assert evolution["description"] == DESCRIPTION
    assert isinstance(evolution["choix"], dict)


def test_lire_preuves_rend_le_tableau_fige_de_la_version_pas_l_analyse_du_moment(nominal):
    # Bug attrapé : le tableau est relu dans `analyses/` : après un rejeu, il contredit les
    # preuves de la version affichée.
    p = nominal
    p.deposer("croissance", ENTETE_CROISSANCE, APRES)
    p.interroger(EVOLUTION, SQL_EVOLUTION)

    fige = analyse_de(lire_preuves(p.racine, p.id, p.support, 1), EVOLUTION)
    du_moment = lire_analyse(p.racine, p.id, EVOLUTION)

    assert 12.0 in nombres_du_tableau(fige)
    assert 9.0 not in nombres_du_tableau(fige)
    assert 9.0 in nombres_du_tableau(du_moment)
    assert 12.0 not in nombres_du_tableau(du_moment)


def test_lire_preuves_borne_le_tableau_a_deux_cents_lignes(nominal):
    # Bug attrapé : un tableau de plusieurs milliers de lignes part dans la réponse (et la trace).
    donnees = nominal.version() / "donnees" / f"{EVOLUTION}.csv"
    corps = "\n".join(f"Ville{i:03d},{i}.0" for i in range(250))
    donnees.write_text("ville,evolution_pct\n" + corps + "\n", encoding="utf-8")

    resultat = lire_preuves(nominal.racine, nominal.id, nominal.support, 1)

    assert len(analyse_de(resultat, EVOLUTION)["lignes"]) == 200


def test_lire_preuves_d_une_version_sans_preuves_rend_non_disponibles_sans_erreur(nominal):
    # Bug attrapé : KeyError ou refus sur une version publiée avant la spec.
    retirer_cles_s29(nominal.version() / "fiche.json", "preuves", "provenance", "confiance")

    resultat = lire_preuves(nominal.racine, nominal.id, nominal.support, 1)

    assert resultat["etat"] == "non_disponibles"


def test_lire_preuves_refuse_une_version_inconnue_sans_chemin(nominal_fige):
    # Bug attrapé : FileNotFoundError qui cite un chemin du poste.
    p = nominal_fige

    with pytest.raises(ErreurProjet) as refus:
        lire_preuves(p.racine, p.id, p.support, 9)

    assert str(p.racine) not in str(refus.value)


def test_l_action_lire_preuves_rend_ce_que_rend_la_fonction(nominal_fige):
    # Bug attrapé : action absente ou branchée sur une autre fonction (version ignorée).
    p = nominal_fige

    sortie = p.graphe(action="lire_preuves", support=p.support, version=1)

    assert sortie["ok"] is True, sortie
    assert sortie["resultat"] == lire_preuves(p.racine, p.id, p.support, 1)


def test_l_action_lire_preuves_d_une_version_inconnue_donne_ok_false_sans_chemin(nominal_fige):
    # Bug attrapé : le graphe lève, ou son message cite le dossier des données.
    p = nominal_fige

    sortie = p.graphe(action="lire_preuves", support=p.support, version=9)

    assert sortie["ok"] is False
    assert "Action inconnue" not in sortie["erreur"]
    assert str(p.racine) not in json.dumps(sortie, ensure_ascii=False, default=str)


def test_le_repere_d_une_preuve_ne_porte_jamais_une_colonne_sensible(clients_fige):
    # Bug attrapé : le repère prend toutes les cellules de texte de la ligne, `email` comprise : la
    # fiche écrite sur disque (et lue par l'interface) contient des adresses.
    fiche = clients_fige.fiche()

    (nombre,) = nombres_de_s29(fiche, COMMENTAIRE)
    assert [c["repere"] for c in nombre["cellules"]] == [{"ville": "Brest"}]
    assert sans_fragments(json.dumps(fiche, ensure_ascii=False))


def test_lire_preuves_masque_les_valeurs_d_une_colonne_sensible_et_garde_les_autres(clients_fige):
    # Bug attrapé : le tableau d'une version est rendu en clair (`donnees/` garde les adresses).
    p = clients_fige

    resultat = lire_preuves(p.racine, p.id, p.support, 1)

    contacts = analyse_de(resultat, "contacts")
    cellules = cellules_du_tableau(contacts)
    assert sans_fragments(json.dumps(resultat, ensure_ascii=False))
    assert MASQUE in cellules
    assert {"Brest", "Quimper", "10", "40"} <= set(cellules)


def test_lire_preuves_masque_une_colonne_devenue_sensible_apres_le_calcul(clients):
    # Bug attrapé : le verrou est lu une fois, à la publication : une colonne marquée sensible
    # ensuite reste lisible dans le tableau et le repère déjà écrits dans la fiche.
    marquer_sensibles(clients, "email", "salaire", "ville")

    resultat = lire_preuves(clients.racine, clients.id, clients.support, 1)

    texte = json.dumps(resultat, ensure_ascii=False)
    assert "Brest" not in texte
    assert "Quimper" not in texte
    assert {"10", "40"} <= set(cellules_du_tableau(analyse_de(resultat, "contacts")))
    for nombre in resultat["preuves"][0]["nombres"]:
        for cellule in nombre["cellules"]:
            assert "ville" not in cellule["repere"]


def test_la_liste_des_supports_du_projet_ne_rend_aucune_valeur_devenue_sensible(clients):
    # Bug attrapé : `ouvrir_projet` rend la fiche telle qu'écrite (repère compris) : une cellule
    # d'une colonne devenue sensible sort par une action qui n'a rien masqué (règle commune du lot).
    marquer_sensibles(clients, "email", "salaire", "ville")

    ouvert = projets.ouvrir_projet(clients.racine, clients.id)

    assert "Brest" not in json.dumps(ouvert["supports"], ensure_ascii=False)


def test_les_traces_ne_gardent_aucune_cellule_de_la_vraie_sortie_de_lire_preuves(nominal_fige):
    # Bug attrapé : le masquage ne reconnaît pas la forme réelle de la réponse (champ renommé,
    # profondeur inattendue) : une cellule reste lisible dans la trace.
    p = nominal_fige
    sortie = p.graphe(action="lire_preuves", support=p.support, version=1)
    assert sortie["ok"] is True, sortie

    masque = masquer_s29(sortie)

    texte = json.dumps(masque, ensure_ascii=False)
    for valeur in ("Lyon", "Paris", "Lille"):
        assert valeur not in texte
    assert masque["resultat"]["confiance"] == sortie["resultat"]["confiance"]
    assert analyse_de(masque["resultat"], EVOLUTION)["sql"] == SQL_EVOLUTION


def test_une_conclusion_dont_la_cellule_unique_a_change_recoit_sa_proposition(rejeu_fige):
    # Bug attrapé : la proposition n'est faite que pour les textes d'une diapositive.
    textes = par_chemin(rejeu_fige["premier"]["textes"])

    assert textes[CONCLUSION]["proposition"] == ANCRE_PROPOSEE


def test_un_texte_dont_le_nombre_se_retrouve_toujours_n_est_pas_liste(rejeu_fige):
    # Bug attrapé : toute proposition possible est listée, même pour un texte qui n'a pas changé.
    textes = par_chemin(rejeu_fige["premier"]["textes"])

    assert COMMENTAIRE not in textes
    # Ancre : les textes dont le nombre a changé sont bien listés, avec leur proposition.
    assert textes[CONCLUSION]["proposition"] == ANCRE_PROPOSEE


def test_aucune_proposition_n_est_appliquee_seule(nominal):
    # Bug attrapé : la proposition est publiée sans l'accord de l'utilisateur, ou écrite dans la
    # recette de l'automatisation.
    # Projet à part : le rejeu du module est suivi d'un second rejeu qui publie.
    p = nominal
    automatisations.creer(p.racine, p.id, p.support, version=1, titre="Suivi")
    p.deposer("croissance", ENTETE_CROISSANCE, APRES)

    resultat = automatisations.rejouer(p.racine, p.id, "suivi")

    assert resultat["etat"] == "textes_a_revoir", resultat
    assert par_chemin(resultat["textes"])[TITRE]["proposition"] == "Lyon gagne 9 %"
    assert p.versions() == ["v1"]
    recette = json.loads((p.dossier / "automatisations" / "suivi.json").read_text(encoding="utf-8"))
    assert recette["demande"]["sections"][0]["diapositives"][0]["titre"] == "Lyon gagne 12 %"
    assert recette["textes_saisis"] == []
    assert recette["derniere_execution"] is None


def test_au_rejeu_d_une_version_avec_intention_les_propositions_sont_faites(tmp_path):
    # Bug attrapé : `_version_d_origine` compare la demande corrigée au rejeu brut avec
    # `intention`, ou `propositions` valide sans retirer `intention` : plus aucune proposition.
    p = construire_nominal(tmp_path / "donnees")
    chemin = p.version(1) / "rejeu.json"
    rejeu = json.loads(chemin.read_text(encoding="utf-8"))
    for section in rejeu["demande"]["sections"]:
        for diapositive in section["diapositives"]:
            diapositive["intention"] = "comparison"
    chemin.write_text(json.dumps(rejeu, ensure_ascii=False), encoding="utf-8")
    automatisations.creer(p.racine, p.id, p.support, version=1, titre="Suivi")
    time.sleep(1.1)
    p.deposer("croissance", ENTETE_CROISSANCE, APRES)

    resultat = automatisations.rejouer(p.racine, p.id, "suivi")

    assert resultat["etat"] == "textes_a_revoir", resultat
    assert any(t.get("proposition") for t in resultat["textes"]), resultat


def test_au_rejeu_avec_une_partie_des_propositions_le_texte_restant_garde_la_sienne(tmp_path):
    # Bug attrapé : au second rejeu, la demande porte la correction et ne correspond plus au
    # rejeu.json d'origine : les textes restants perdent leur proposition.
    p = construire_nominal(tmp_path / "donnees")
    automatisations.creer(p.racine, p.id, p.support, version=1, titre="Suivi")
    time.sleep(1.1)
    p.deposer("croissance", ENTETE_CROISSANCE, APRES)
    premier = automatisations.rejouer(p.racine, p.id, "suivi")
    assert premier["etat"] == "textes_a_revoir", premier
    avec = {t["chemin"]: t["proposition"] for t in premier["textes"] if t.get("proposition")}
    assert len(avec) >= 2, avec
    (chemin_corrige, texte_corrige), *reste = list(avec.items())

    second = automatisations.rejouer(
        p.racine, p.id, "suivi", corrections={chemin_corrige: texte_corrige}
    )

    assert second["etat"] == "textes_a_revoir", second
    restants = par_chemin(second["textes"])
    for chemin, proposition in reste:
        assert chemin in restants, (chemin, second)
        assert restants[chemin].get("proposition") == proposition


def test_une_proposition_reprise_passe_par_corrections_et_le_texte_devient_saisi(rejeu_fige):
    # Bug attrapé : la reprise est publiée comme texte du modèle (bloquant au rejeu suivant), ou le
    # chemin n'entre pas dans `textes_saisis`.
    p = rejeu_fige["projet"]
    second = rejeu_fige["second"]

    assert second["etat"] == "publie", second
    rejeu = json.loads((p.version(2) / "rejeu.json").read_text(encoding="utf-8"))
    assert {TITRE, CONCLUSION} <= set(rejeu["textes_saisis"])
    assert rejeu["demande"]["sections"][0]["diapositives"][0]["titre"] == "Lyon gagne 9 %"
    assert rejeu["demande"]["conclusion"] == [ANCRE_PROPOSEE]
    recette = json.loads((p.dossier / "automatisations" / "suivi.json").read_text(encoding="utf-8"))
    assert {TITRE, CONCLUSION} <= set(recette["textes_saisis"])


def test_une_proposition_reprise_est_verifiee_dans_la_version_publiee(rejeu_fige):
    # Bug attrapé : la reprise est signalée non vérifiée alors que son nombre se retrouve.
    p = rejeu_fige["projet"]
    assert rejeu_fige["second"]["etat"] == "publie", rejeu_fige["second"]

    fiche = p.fiche(2)

    assert not fiche.get("textes_non_verifies")
    (nombre,) = nombres_de_s29(fiche, TITRE)
    assert (nombre["nombre"], nombre["etat"]) == ("9 %", "retrouve")
    assert nombre["cellules"][0]["ligne"] == 2


def test_le_rejeu_ecrit_la_provenance_de_la_nouvelle_empreinte_et_garde_celle_de_la_version_d_origine(
    rejeu_fige,
):
    # Bug attrapé : la provenance du rejeu recopie celle de la version d'origine (la source
    # redéposée n'apparaît pas), ou la v1 est réécrite.
    p = rejeu_fige["projet"]
    anciennes = rejeu_fige["ancienne"]
    assert rejeu_fige["second"]["etat"] == "publie", rejeu_fige["second"]

    nouvelle = {s["table"]: s for s in p.fiche(2)["provenance"]["sources"]}
    d_origine = {s["table"]: s for s in p.fiche(1)["provenance"]["sources"]}

    assert nouvelle["croissance"]["empreinte"] == p.profil("croissance")["empreinte"]
    assert nouvelle["croissance"]["empreinte"] != anciennes["empreinte"]
    assert d_origine["croissance"]["empreinte"] == anciennes["empreinte"]
    assert nouvelle["jours"]["empreinte"] == d_origine["jours"]["empreinte"]


def test_le_rejeu_recalcule_la_date_de_calcul_des_analyses(rejeu_fige):
    # Bug attrapé : `calculee_le` recopié de la version d'origine : le support rejoué paraît calculé
    # avant le redépôt.
    p = rejeu_fige["projet"]
    assert rejeu_fige["second"]["etat"] == "publie", rejeu_fige["second"]

    avant = {a["id"]: a for a in p.fiche(1)["provenance"]["analyses"]}
    apres = {a["id"]: a for a in p.fiche(2)["provenance"]["analyses"]}

    assert apres[EVOLUTION]["calculee_le"] == p.meta(EVOLUTION)["calculee_le"]
    assert apres[EVOLUTION]["calculee_le"] != avant[EVOLUTION]["calculee_le"]


@pytest.mark.parametrize(("texte", "avant", "apres", "attendue"), PROPOSITIONS)
def test_au_rejeu_une_cellule_unique_changee_donne_une_proposition_ecrite_comme_l_original(
    tmp_path, texte, avant, apres, attendue
):
    # Bug attrapé : la proposition perd les décimales, la virgule, le séparateur de milliers ou la
    # devise de l'original, ou remplace un nombre qui n'est pas en cause.
    resultat = rejouer_scenario(tmp_path, avant, apres, texte)

    assert par_chemin(resultat["textes"])[COMMENTAIRE]["proposition"] == attendue


@pytest.mark.parametrize(("texte", "avant", "apres"), SANS_PROPOSITION)
def test_au_rejeu_pas_de_proposition_quand_une_condition_manque_mais_le_texte_reste_liste(
    tmp_path, texte, avant, apres
):
    # Bug attrapé : une proposition devinée (deux cellules, signe inversé, échelle changée, ligne
    # disparue) : l'utilisateur reprendrait en un clic un chiffre faux.
    resultat = rejouer_scenario(tmp_path, avant, apres, texte)

    textes = par_chemin(resultat["textes"])
    assert COMMENTAIRE in textes
    assert not textes[COMMENTAIRE].get("proposition")
    # Ancre : dans le même rejeu, un texte voisin remplit les conditions et reçoit la sienne.
    assert textes[CONCLUSION]["proposition"] == ANCRE_PROPOSEE


def test_au_rejeu_d_une_version_sans_preuves_le_texte_est_liste_sans_proposition(tmp_path):
    # Bug attrapé : la proposition se base sur la ligne de la nouvelle analyse sans preuve de la
    # version d'origine (condition 1) ; ou le rejeu d'une version d'avant la spec échoue.
    avant, apres = lignes(12.0), lignes(9.0, 2.0)
    avec = rejouer_scenario(tmp_path / "a", avant, apres, "Lyon gagne 12 %.")
    assert par_chemin(avec["textes"])[COMMENTAIRE]["proposition"] == "Lyon gagne 9 %."

    sans = rejouer_scenario(tmp_path / "b", avant, apres, "Lyon gagne 12 %.", sans_preuves=True)

    textes = par_chemin(sans["textes"])
    assert COMMENTAIRE in textes
    assert all(not t.get("proposition") for t in textes.values())


# --- Tests repris de test_spec_30.py ----------------------------------------


@pytest.mark.usefixtures("reglages_s30")
def test_le_rejeu_d_une_automatisation_publie_sa_version_puis_l_analyse_redevient_la_certifiee(
    p, racine
):
    # Bug attrapé : le rejeu échoue sur la réserve (« id certifié »), ou après lui l'analyse reste
    # celle de la recette : le résultat certifié ne reprend pas sa place.
    assert supports.composer(racine, p.id, copy.deepcopy(DEMANDE_S22)).ok
    automatisations.creer(racine, p.id, SUPPORT_EDITION, version=1, titre="Bilan des ventes")
    p.interroger("ca-par-ville", CA_PAR_VILLE_CROISSANT)  # l'id prend un autre SQL que la recette
    p.certifier("ca-par-ville")
    assert certifiees_s30().est_reserve(p.dossier, "ca-par-ville", CA_PAR_VILLE) is True

    resultat = automatisations.rejouer(racine, p.id, SUPPORT_EDITION)

    assert resultat["etat"] == "publie", resultat
    assert sorted(d.name for d in (p.dossier / "supports" / SUPPORT_EDITION).glob("v*")) == [
        "v1",
        "v2",
    ]
    assert p.meta("ca-par-ville")["sql"] == CA_PAR_VILLE_CROISSANT
    assert p.lignes_analyse("ca-par-ville")[1][0] == "Lille"  # croissant : Lille d'abord
    assert p.etats()["ca-par-ville"] == "a_jour"


@pytest.mark.usefixtures("reglages_s30")
def test_la_provenance_d_un_support_marque_certifiees_les_analyses_certifiees(p, racine):
    # Bug attrapé : `certifiee` reste faux (champ jamais lu depuis `requetes/`), ou vrai pour
    # toutes les analyses citées.
    p.certifier("ca-par-ville")
    resultat = supports.composer(racine, p.id, copy.deepcopy(DEMANDE_S22))
    assert resultat.ok, resultat.texte

    fiche = json.loads(
        (p.dossier / "supports" / SUPPORT_EDITION / "v1" / "fiche.json").read_text(encoding="utf-8")
    )

    analyses = {a["id"]: a for a in fiche["provenance"]["analyses"]}
    assert analyses["ca-par-ville"]["certifiee"] is True
    assert analyses["surfaces"]["certifiee"] is False


# --- Tests repris de test_spec_32.py ----------------------------------------


@pytest.mark.parametrize(
    ("motif", "preparer", "demande"),
    [
        ("forme", None, {"titre": "Sans sections"}),
        (
            "chiffres",
            None,
            {
                **DEMANDE_S32,
                "conclusion": ["Quimperlé fait 999 millions"],
            },
        ),
        ("perimee", "redeposer", None),
        (
            "adresse",
            None,
            {
                "titre": "Bilan des ventes",
                "sections": [
                    {
                        "titre": "Ventes",
                        "diapositives": [
                            {
                                **DEMANDE_S32["sections"][0]["diapositives"][0],
                                "commentaire": "Voir http://exemple.test/marqueuradressezz",
                            }
                        ],
                    }
                ],
                "conclusion": ["Renforcer Vannes"],
            },
        ),
    ],
)
def test_composer_refuse_ecrit_refus_support_avec_motif_et_sans_regle(
    avec_analyse, motif, preparer, demande
):
    # Bug attrapé : refus non journalisé, motif libre, ou `regles` rempli par autre chose que
    # des codes de règle (ici aucun : le refus tombe avant les règles de la spec 55).
    if preparer == "redeposer":
        avec_analyse.deposer_ventes(LIGNES_VENTES_REDEPOSEES)
        avec_analyse.fichier.unlink(missing_ok=True)

    resultat = avec_analyse.composer(demande)

    assert not resultat.ok
    (evenement,) = avec_analyse.evenements()
    assert evenement["type"] == "refus_support"
    assert sans_familles(evenement["details"]) == {"motif": motif, "regles": []}
    assert avec_analyse.versions() == []


def test_composer_publie_ecrit_support_avec_version_confiance_et_analyses_certifiees(avec_analyse):
    # Bug attrapé : publication non journalisée, ou nombre d'analyses certifiées faux (zéro ici).
    resultat = avec_analyse.composer()

    assert resultat.ok, resultat.texte
    (evenement,) = avec_analyse.evenements()
    assert evenement["type"] == "support"
    assert set(evenement["details"]) == {"support", "version", "confiance", "certifiees"}
    assert evenement["details"]["support"] == SUPPORT_EDITION
    assert evenement["details"]["version"] == 1
    assert evenement["details"]["certifiees"] == 0


def test_composer_compte_les_analyses_certifiees_citees(avec_analyse):
    # Bug attrapé : le compteur de la rubrique « supports à requête certifiée » reste à zéro.
    certifiees_s30().certifier(
        avec_analyse.racine, avec_analyse.id, "ca-par-ville", "CA par ville ?"
    )
    avec_analyse.fichier.unlink(missing_ok=True)

    resultat = avec_analyse.composer()

    assert resultat.ok, resultat.texte
    assert avec_analyse.du_type("support")[0]["details"]["certifiees"] == 1


def test_modifier_textes_ecrit_texte_reecrit_avec_les_chemins_et_rien_de_plus(publie_s32):
    # Bug attrapé : le texte réécrit entre dans le journal (donnée du projet), ou la réécriture
    # écrit aussi un événement `support` (c'est `composer` qui l'écrit, pas l'édition).
    supports.modifier_textes(
        publie_s32.racine,
        publie_s32.id,
        SUPPORT_EDITION,
        1,
        [{"chemin": COMMENTAIRE, "texte": "Quimperlé garde la tête zzreecritzz."}],
    )

    (evenement,) = publie_s32.evenements()
    assert evenement["type"] == "texte_reecrit"
    assert set(evenement["details"]) == {"support", "version", "chemins"}
    assert evenement["details"]["support"] == SUPPORT_EDITION
    assert evenement["details"]["version"] == 2
    assert evenement["details"]["chemins"] == [COMMENTAIRE]


def test_rejouer_ecrit_un_evenement_rejeu_avec_l_automatisation_et_l_etat(publie_s32):
    # Bug attrapé : rejeu non journalisé, ou `etat` traduit au lieu de reprendre le code de
    # `rejouer` (`publie`).
    automatisations.creer(
        publie_s32.racine, publie_s32.id, SUPPORT_EDITION, version=1, titre="Bilan des ventes"
    )
    publie_s32.fichier.unlink(missing_ok=True)

    resultat = automatisations.rejouer(publie_s32.racine, publie_s32.id, SUPPORT_EDITION)

    assert resultat["etat"] == "publie", resultat
    (evenement,) = publie_s32.du_type("rejeu")
    assert evenement["details"] == {"automatisation": SUPPORT_EDITION, "etat": "publie"}


def test_un_rejeu_qui_echoue_est_journalise_avec_son_etat(publie_s32):
    # Bug attrapé : seuls les rejeux réussis sont notés, les échecs (cas d'eval) disparaissent.
    automatisations.creer(
        publie_s32.racine, publie_s32.id, SUPPORT_EDITION, version=1, titre="Bilan des ventes"
    )
    contenu = csv_de_s30([(v, m, c) for v, m, c in LIGNES_VENTES_S32], ("ville", "mois", "montant"))
    projets.ajouter_source(publie_s32.racine, publie_s32.id, "ventes.csv", contenu)
    publie_s32.fichier.unlink(missing_ok=True)

    resultat = automatisations.rejouer(publie_s32.racine, publie_s32.id, SUPPORT_EDITION)

    assert resultat["etat"] == "forme_changee", resultat
    assert [e["details"] for e in publie_s32.du_type("rejeu")] == [
        {"automatisation": SUPPORT_EDITION, "etat": "forme_changee"}
    ]


def test_apres_support_et_reecriture_le_journal_ne_contient_aucune_donnee_du_projet(projet_s32):
    # Bug attrapé : le texte réécrit ou le commentaire publié entre dans le journal.
    scenario_prive(projet_s32, avec_support=True)

    assert {e["type"] for e in projet_s32.evenements()} >= {"support", "texte_reecrit"}
    verifier_confidentialite(projet_s32)


def test_un_journal_inecrivable_ne_fait_pas_echouer_composer(journal_inecrivable):
    # Bug attrapé : un refus de support qui lève au lieu de rendre son texte (le modèle ne
    # recevrait plus les corrections).
    assert journal_inecrivable.interroger().ok

    resultat = journal_inecrivable.composer({"titre": "Sans sections"})

    assert not resultat.ok
    assert "Support" in resultat.texte or "support" in resultat.texte


def test_un_journal_inecrivable_ne_fait_pas_echouer_la_publication(journal_inecrivable):
    # Bug attrapé : la publication réussit mais l'écriture du journal la fait échouer ensuite.
    assert journal_inecrivable.interroger().ok

    resultat = journal_inecrivable.composer()

    assert resultat.ok, resultat.texte
    assert journal_inecrivable.versions() == ["v1"]


def test_un_sens_contredit_en_mode_bloquant_ecrit_le_motif_sens(avec_analyse, monkeypatch):
    # Bug attrapé : le refus de la spec 31 est noté `autre`, ou noté deux fois. Le titre dit que
    # la première ville mène, alors que la troisième est première dans l'analyse.
    monkeypatch.setattr(config, "CONTROLE_SENS", "bloquant", raising=False)
    diapositive = {
        **DEMANDE_S32["sections"][0]["diapositives"][0],
        "titre": f"{VILLES_S32[0]} mène les ventes",
        "commentaire": f"{VILLES_S32[0]} domine le classement.",
    }
    demande = {
        **DEMANDE_S32,
        "sections": [{"titre": "Ventes", "diapositives": [diapositive]}],
        "conclusion": ["Renforcer la troisième ville"],
    }

    resultat = avec_analyse.composer(demande)

    assert not resultat.ok
    assert [sans_familles(e["details"]) for e in avec_analyse.du_type("refus_support")] == [
        {"motif": "sens", "regles": []}
    ]


# --- Tests repris de test_spec_40.py ----------------------------------------


def test_une_analyse_supprimee_en_cours_de_fil_ne_fait_pas_planter_le_controle(
    projet, faux_modele, appel_outil, reponse
):
    # Bug attrapé : `FileNotFoundError` si un fichier `analyses/<id>.csv` cité par `analyses_du_fil`
    # a disparu avant le contrôle : le tour échoue au lieu d'ignorer l'analyse manquante.
    modele = faux_modele(
        appel_interroger(appel_outil),
        reponse("Paris fait 420."),
        reponse("Paris fait 420."),
    )
    agent = build_agent(modele, InMemorySaver(), racine=projet.racine)
    agent.invoke(question("CA par ville ?", projet.id), fil())
    assert chiffres_du_tour(agent, fil())["nombres"][0]["etat"] == "retrouve"

    (projet.analyses / "ca-par-ville.csv").unlink()
    agent.invoke(question("Répète le CA de Paris.", projet.id), fil())

    etat = etat_du_fil(agent, fil())
    assert etat["messages"][-1].content == "Paris fait 420."
    (nombre,) = chiffres_du_tour(agent, fil())["nombres"]
    assert (nombre["nombre"], nombre["etat"]) == ("420", "absent")


# --- Tests repris de test_spec_47.py ----------------------------------------


def test_la_fiche_d_une_edition_porte_origine_edition_et_sa_date(projet_s47):
    # Bug attrapé : `modifier_textes` écrit `origine` mais omet `publie_le`.
    avant = datetime.now(UTC).replace(microsecond=0)

    fiche = supports.modifier_textes(
        projet_s47.racine,
        projet_s47.id,
        projet_s47.support,
        1,
        [{"chemin": TITRE_DIAPO_0, "texte": "Paris devance Lyon"}],
    )

    assert fiche["origine"] == "edition"
    assert fiche == projet_s47.fiche(2)
    publie_le = date_heure_utc(fiche["publie_le"])
    assert avant <= publie_le <= datetime.now(UTC)


def test_la_fiche_d_un_rejeu_porte_origine_rejeu_et_sa_date(projet_s47):
    # Bug attrapé : `rejouer` écrit `origine: "rejeu"` mais omet `publie_le`.
    automatisations.creer(
        projet_s47.racine, projet_s47.id, projet_s47.support, version=1, titre="Bilan"
    )
    avant = datetime.now(UTC).replace(microsecond=0)

    resultat = automatisations.rejouer(projet_s47.racine, projet_s47.id, "bilan")

    assert resultat["etat"] == "publie", resultat
    fiche = resultat["fiche"]
    assert fiche["origine"] == "rejeu"
    assert fiche == projet_s47.fiche(2)
    publie_le = date_heure_utc(fiche["publie_le"])
    assert avant <= publie_le <= datetime.now(UTC)


def test_comparer_versions_marque_modifie_un_titre_change_et_inchange_le_reste(projet_s47):
    # Bug attrapé : tous les chemins marqués modifiés, ou ancien/nouveau inversés, ou chemins
    # inchangés absents du résultat.
    supports.modifier_textes(
        projet_s47.racine,
        projet_s47.id,
        projet_s47.support,
        1,
        [{"chemin": TITRE_DIAPO_0, "texte": "Paris reste en tête"}],
    )

    diff = comparer_versions(projet_s47.racine, projet_s47.id, projet_s47.support, 1, 2)

    assert diff["version_a"] == 1
    assert diff["version_b"] == 2
    par_chemin = texte_par_chemin(diff)
    assert par_chemin[TITRE_DIAPO_0] == {
        "chemin": TITRE_DIAPO_0,
        "etat": "modifie",
        "avant": "Paris mène les ventes",
        "apres": "Paris reste en tête",
    }
    assert par_chemin["titre"]["etat"] == "inchange"
    assert par_chemin["titre"]["avant"] == "Bilan des ventes"
    assert par_chemin["titre"]["apres"] == "Bilan des ventes"
    assert par_chemin["conclusion[0]"]["etat"] == "inchange"
    assert diff["structure"] == {
        "sections_avant": 1,
        "sections_apres": 1,
        "diapositives_avant": 2,
        "diapositives_apres": 2,
    }


def test_comparer_versions_marque_ajoute_pour_une_diapositive_ajoutee(projet_s47):
    # Bug attrapé : la comparaison n'itère que sur les chemins de `version_a` et manque tout ce qui
    # a été ajouté dans `version_b`, ou compte mal la structure.
    demande_v2 = copy.deepcopy(DEMANDE_BASE_S47)
    demande_v2["sections"][0]["diapositives"].append(
        {
            "analyse": "ca-moyen",
            "titre": "Le CA moyen reste élevé",
            "sous_titre": "Moyenne par ville",
            "polarite": "HIGHER_IS_BETTER",
        }
    )
    projet_s47.composer(demande_v2)

    diff = comparer_versions(projet_s47.racine, projet_s47.id, projet_s47.support, 1, 2)

    par_chemin = texte_par_chemin(diff)
    assert par_chemin["sections[0].diapositives[2].titre"] == {
        "chemin": "sections[0].diapositives[2].titre",
        "etat": "ajoute",
        "avant": None,
        "apres": "Le CA moyen reste élevé",
    }
    assert par_chemin[TITRE_DIAPO_0]["etat"] == "inchange"
    assert diff["structure"] == {
        "sections_avant": 1,
        "sections_apres": 1,
        "diapositives_avant": 2,
        "diapositives_apres": 3,
    }


def test_comparer_versions_marque_retire_pour_une_diapositive_otee(projet_s47):
    # Bug attrapé : la comparaison n'itère que sur `version_b` et oublie les chemins retirés.
    demande_v2 = copy.deepcopy(DEMANDE_BASE_S47)
    demande_v2["sections"][0]["diapositives"].pop()
    projet_s47.composer(demande_v2)

    diff = comparer_versions(projet_s47.racine, projet_s47.id, projet_s47.support, 1, 2)

    par_chemin = texte_par_chemin(diff)
    assert par_chemin[TITRE_DIAPO_1] == {
        "chemin": TITRE_DIAPO_1,
        "etat": "retire",
        "avant": "Paris a le plus grand magasin",
        "apres": None,
    }
    assert par_chemin[TITRE_DIAPO_0]["etat"] == "inchange"
    assert diff["structure"] == {
        "sections_avant": 1,
        "sections_apres": 1,
        "diapositives_avant": 2,
        "diapositives_apres": 1,
    }


def test_une_diapositive_deplacee_dans_une_autre_section_compte_pour_un_retrait_et_un_ajout(
    projet_s47,
):
    # Bug attrapé : état non prévu (`deplace`), ou tentative d'appariement par titre qui masque le
    # changement de place.
    demande_v2 = copy.deepcopy(DEMANDE_BASE_S47)
    deplacee = demande_v2["sections"][0]["diapositives"].pop(1)
    demande_v2["sections"].append({"titre": "Magasins", "diapositives": [deplacee]})
    projet_s47.composer(demande_v2)

    diff = comparer_versions(projet_s47.racine, projet_s47.id, projet_s47.support, 1, 2)

    par_chemin = texte_par_chemin(diff)
    assert par_chemin["sections[0].diapositives[1].titre"]["etat"] == "retire"
    assert par_chemin["sections[1].diapositives[0].titre"] == {
        "chemin": "sections[1].diapositives[0].titre",
        "etat": "ajoute",
        "avant": None,
        "apres": "Paris a le plus grand magasin",
    }
    assert diff["structure"] == {
        "sections_avant": 1,
        "sections_apres": 2,
        "diapositives_avant": 2,
        "diapositives_apres": 2,
    }


def test_vider_un_commentaire_le_marque_retire(projet_s47):
    # Bug attrapé : un champ facultatif retiré apparaît comme `modifie` vers `""` au lieu de `retire`.
    supports.modifier_textes(
        projet_s47.racine,
        projet_s47.id,
        projet_s47.support,
        1,
        [{"chemin": COMMENTAIRE_0, "texte": ""}],
    )

    diff = comparer_versions(projet_s47.racine, projet_s47.id, projet_s47.support, 1, 2)

    assert texte_par_chemin(diff)[COMMENTAIRE_0] == {
        "chemin": COMMENTAIRE_0,
        "etat": "retire",
        "avant": "Paris atteint 420, devant Lyon.",
        "apres": None,
    }


def test_comparer_une_version_a_elle_meme_rend_tout_inchange(projet_s47):
    # Cas voisin où la règle se tait à raison : aucune différence fictive sur deux versions égales.
    diff = comparer_versions(projet_s47.racine, projet_s47.id, projet_s47.support, 1, 1)

    assert all(t["etat"] == "inchange" for t in diff["textes"])
    assert all(a["etat"] == "inchangee" for a in diff["analyses"])


def test_une_analyse_aux_donnees_figees_changees_est_changee_meme_a_nombre_de_lignes_egal(
    projet_s47,
):
    # Bug attrapé : la comparaison ne compare que le nombre de lignes et manque une valeur changée
    # dans un tableau de même taille, ou marque toutes les analyses changées dès qu'une l'est.
    automatisations.creer(
        projet_s47.racine, projet_s47.id, projet_s47.support, version=1, titre="Bilan"
    )
    projet_s47.deposer("ventes", ("date", "ville", "ca"), LIGNES_VENTES_MODIFIEES)
    rejeu = automatisations.rejouer(projet_s47.racine, projet_s47.id, "bilan")
    assert rejeu["etat"] == "publie", rejeu

    diff = comparer_versions(projet_s47.racine, projet_s47.id, projet_s47.support, 1, 2)

    analyses = analyse_par_id(diff)
    assert analyses["ca-par-ville"] == {
        "id": "ca-par-ville",
        "etat": "changee",
        "lignes_avant": 3,
        "lignes_apres": 3,
    }
    assert analyses["surfaces"] == {
        "id": "surfaces",
        "etat": "inchangee",
        "lignes_avant": 3,
        "lignes_apres": 3,
    }


def test_une_analyse_avec_plus_de_lignes_porte_ses_comptes_avant_et_apres(projet_s47):
    # Bug attrapé : l'en-tête CSV est comptée comme une ligne de données, ou `lignes_avant` et
    # `lignes_apres` lisent toutes les deux `analyses/` du moment au lieu des `donnees/` figées.
    automatisations.creer(
        projet_s47.racine, projet_s47.id, projet_s47.support, version=1, titre="Bilan"
    )
    projet_s47.deposer("ventes", ("date", "ville", "ca"), LIGNES_VENTES_PLUS_DE_LIGNES)
    rejeu = automatisations.rejouer(projet_s47.racine, projet_s47.id, "bilan")
    assert rejeu["etat"] == "publie", rejeu

    diff = comparer_versions(projet_s47.racine, projet_s47.id, projet_s47.support, 1, 2)

    assert analyse_par_id(diff)["ca-par-ville"] == {
        "id": "ca-par-ville",
        "etat": "changee",
        "lignes_avant": 3,
        "lignes_apres": 4,
    }


def test_une_analyse_ajoutee_en_v2_est_changee_avec_none_avant(projet_s47):
    # Bug attrapé : une analyse absente d'une des deux versions fait planter la lecture de `donnees/`.
    demande_v2 = copy.deepcopy(DEMANDE_BASE_S47)
    demande_v2["sections"][0]["diapositives"].append(
        {
            "analyse": "ca-moyen",
            "titre": "Le CA moyen reste élevé",
            "sous_titre": "Moyenne par ville",
            "polarite": "HIGHER_IS_BETTER",
        }
    )
    projet_s47.composer(demande_v2)

    diff = comparer_versions(projet_s47.racine, projet_s47.id, projet_s47.support, 1, 2)

    assert analyse_par_id(diff)["ca-moyen"] == {
        "id": "ca-moyen",
        "etat": "changee",
        "lignes_avant": None,
        "lignes_apres": 3,
    }


def test_l_action_comparer_versions_du_graphe_rend_le_resultat_sans_modele(projet_s47):
    # Bug attrapé : action `comparer_versions` absente du graphe `projet` ou arguments `version_a` /
    # `version_b` perdus par `Entree`.
    supports.modifier_textes(
        projet_s47.racine,
        projet_s47.id,
        projet_s47.support,
        1,
        [{"chemin": TITRE_DIAPO_0, "texte": "Paris reste en tête"}],
    )

    sortie = projet_s47.graphe(
        action="comparer_versions", support=projet_s47.support, version_a=1, version_b=2
    )

    assert sortie["ok"] is True, sortie
    assert texte_par_chemin(sortie["resultat"])[TITRE_DIAPO_0]["etat"] == "modifie"


@pytest.mark.parametrize("sans_rejeu", [1, 2], ids=["version-a-sans-rejeu", "version-b-sans-rejeu"])
def test_comparer_versions_refuse_si_une_version_n_a_pas_de_rejeu_json(projet_s47, sans_rejeu):
    # Bug attrapé : la comparaison essaie de lire `deck.json`, plante en FileNotFoundError, ou
    # ne vérifie que `version_a`.
    supports.modifier_textes(
        projet_s47.racine,
        projet_s47.id,
        projet_s47.support,
        1,
        [{"chemin": TITRE_DIAPO_0, "texte": "Paris reste en tête"}],
    )
    (projet_s47.version(sans_rejeu) / "rejeu.json").unlink()

    with pytest.raises(ErreurProjet, match=r"(?i)rejeu|recomposer"):
        comparer_versions(projet_s47.racine, projet_s47.id, projet_s47.support, 1, 2)

    sortie = projet_s47.graphe(
        action="comparer_versions", support=projet_s47.support, version_a=1, version_b=2
    )
    assert sortie["ok"] is False
    assert sortie["erreur"] and str(projet_s47.racine) not in sortie["erreur"]


def test_restaurer_refuse_une_version_sans_rejeu_json_sans_rien_publier(projet_s47):
    # Bug attrapé : restauration tentée sans `rejeu.json` ou laissant une version partielle.
    (projet_s47.version(1) / "rejeu.json").unlink()
    avant = instantane_s47(projet_s47.dossier / "supports")

    with pytest.raises(ErreurProjet, match=r"(?i)rejeu|recomposer"):
        restaurer(projet_s47.racine, projet_s47.id, projet_s47.support, 1)

    assert instantane_s47(projet_s47.dossier / "supports") == avant

    sortie = projet_s47.graphe(action="restaurer_version", support=projet_s47.support, version=1)
    assert sortie["ok"] is False
    assert sortie["erreur"] and str(projet_s47.racine) not in sortie["erreur"]
    assert instantane_s47(projet_s47.dossier / "supports") == avant


def test_restaurer_publie_une_version_de_plus_d_origine_restauration_sans_toucher_l_historique(
    projet_s47,
):
    # Bug attrapé : restaurer écrase la dernière version, supprime v2, garde les textes de v2,
    # ou met une autre origine que `"restauration"`.
    supports.modifier_textes(
        projet_s47.racine,
        projet_s47.id,
        projet_s47.support,
        1,
        [{"chemin": TITRE_DIAPO_0, "texte": "Titre temporaire v2"}],
    )
    v1_avant = instantane_s47(projet_s47.version(1))
    v2_avant = instantane_s47(projet_s47.version(2))
    avant = datetime.now(UTC).replace(microsecond=0)

    fiche = restaurer(projet_s47.racine, projet_s47.id, projet_s47.support, 1)

    assert fiche["support"] == projet_s47.support
    assert fiche["version"] == 3
    assert fiche["origine"] == "restauration"
    assert avant <= date_heure_utc(fiche["publie_le"]) <= datetime.now(UTC)
    assert projet_s47.versions() == ["v1", "v2", "v3"]
    assert projet_s47.fiche(3) == fiche
    assert "Paris mène les ventes" in projet_s47.html(3)
    assert "Titre temporaire v2" not in projet_s47.html(3)
    assert projet_s47.rejeu(3)["demande"] == projet_s47.rejeu(1)["demande"]
    assert instantane_s47(projet_s47.version(1)) == v1_avant
    assert instantane_s47(projet_s47.version(2)) == v2_avant


def test_restaurer_reprend_les_donnees_figees_de_la_version_choisie_sans_relancer_de_requete(
    projet_s47,
):
    # Bug attrapé : restaurer lit `analyses/` du moment (nouvelles données de v2) au lieu des
    # `donnees/` figées de v1, ou relance les requêtes SQL.
    donnees_v1 = instantane_s47(projet_s47.version(1) / "donnees")
    automatisations.creer(
        projet_s47.racine, projet_s47.id, projet_s47.support, version=1, titre="Bilan"
    )
    projet_s47.deposer("ventes", ("date", "ville", "ca"), LIGNES_VENTES_PLUS_DE_LIGNES)
    rejeu = automatisations.rejouer(projet_s47.racine, projet_s47.id, "bilan")
    assert rejeu["etat"] == "publie", rejeu
    assert instantane_s47(projet_s47.version(2) / "donnees") != donnees_v1
    analyses_avant = instantane_s47(projet_s47.dossier / "analyses")

    fiche = restaurer(projet_s47.racine, projet_s47.id, projet_s47.support, 1)

    assert fiche["version"] == 3
    assert instantane_s47(projet_s47.version(3) / "donnees") == donnees_v1
    assert instantane_s47(projet_s47.dossier / "analyses") == analyses_avant


def test_restaurer_conserve_les_textes_saisis_de_la_version_choisie(projet_s47):
    # Bug attrapé : `restaurer` oublie `textes_saisis` ; un texte saisi en v2 avec un nombre
    # non vérifié (décision 0006) bloquerait la restauration de v2 au lieu d'être publié et signalé.
    supports.modifier_textes(
        projet_s47.racine,
        projet_s47.id,
        projet_s47.support,
        1,
        [{"chemin": COMMENTAIRE_0, "texte": "Objectif interne : 777."}],
    )
    supports.modifier_textes(
        projet_s47.racine,
        projet_s47.id,
        projet_s47.support,
        2,
        [{"chemin": COMMENTAIRE_0, "texte": "Paris atteint 420, devant Lyon."}],
    )

    fiche = restaurer(projet_s47.racine, projet_s47.id, projet_s47.support, 2)

    assert fiche["version"] == 4
    assert fiche["origine"] == "restauration"
    assert COMMENTAIRE_0 in projet_s47.rejeu(4)["textes_saisis"]
    non_verifies = fiche.get("textes_non_verifies") or []
    assert any(e["chemin"] == COMMENTAIRE_0 and "777" in str(e["nombres"]) for e in non_verifies)


def test_l_action_restaurer_version_du_graphe_publie_et_rend_la_fiche(projet_s47):
    # Bug attrapé : action `restaurer_version` absente du graphe `projet`.
    supports.modifier_textes(
        projet_s47.racine,
        projet_s47.id,
        projet_s47.support,
        1,
        [{"chemin": TITRE_DIAPO_0, "texte": "Titre v2"}],
    )

    sortie = projet_s47.graphe(action="restaurer_version", support=projet_s47.support, version=1)

    assert sortie["ok"] is True, sortie
    assert sortie["resultat"] == projet_s47.fiche(3)
    assert sortie["resultat"]["origine"] == "restauration"


def test_la_methode_porte_en_tete_sources_diapositives_sql_choix_avertissements_et_sans_cellule(
    projet_s47,
):
    # Bug attrapé : oubli d'une rubrique de la spec (sources, dernière date, choix, SQL,
    # avertissements, textes saisis), fuite de valeur de cellule ou de chemin du disque.
    demande = copy.deepcopy(DEMANDE_BASE_S47)
    demande["sections"][0]["diapositives"].append(
        {
            "analyse": "ca-moyen",
            "titre": "Paris domine le CA moyen",
            "sous_titre": "Moyenne par ville",
            "polarite": "HIGHER_IS_BETTER",
        }
    )
    projet_s47.composer(demande)
    # v3 : édition avec un chiffre non vérifié pour couvrir aussi « textes saisis » et
    # « nombres non vérifiés ».
    fiche_v3 = supports.modifier_textes(
        projet_s47.racine,
        projet_s47.id,
        projet_s47.support,
        2,
        [{"chemin": COMMENTAIRE_0, "texte": "Objectif interne : 777."}],
    )
    profil_ventes = json.loads(
        (projet_s47.dossier / "sources" / "ventes.profil.json").read_text(encoding="utf-8")
    )

    md = methode(projet_s47.racine, projet_s47.id, projet_s47.support, 3)

    assert isinstance(md, str) and md.strip()
    # En-tête : titre, version, date, origine, niveau de confiance.
    assert "Bilan des ventes" in md
    assert "v3" in md or "3" in md
    assert fiche_v3["publie_le"][:10] in md
    assert "édition" in md.lower() or "edition" in md.lower()
    assert "non" in md.lower() and "vérifi" in md.lower()
    # Sources lues : table, date du dépôt, nombre de lignes, dernière date des données ;
    # la source non lue (`stocks`) ne figure pas.
    assert "ventes" in md
    assert "magasins" in md
    assert "stocks" not in md
    assert profil_ventes["depose_le"][:10] in md
    assert "2026-03-15" in md  # dernière date des données de `ventes`
    assert "3" in md  # nombre de lignes
    # Par diapositive : titre, analyses citées, description, choix (spec 28), SQL, avertissements.
    assert "Paris mène les ventes" in md
    assert "Paris domine le CA moyen" in md
    assert "ca-par-ville" in md
    assert "ca-moyen" in md
    assert "Chiffre d'affaires par ville" in md
    assert "CA moyen par ville (sans effectif)" in md
    assert "sum(ca)" in md.lower()
    assert "avg(ca)" in md.lower()
    assert "effectif" in md.lower()  # avertissement MOYENNE_SANS_EFFECTIF de `ca-moyen`
    # Textes saisis à la main et nombres non vérifiés.
    assert "Objectif interne : 777." in md
    assert "777" in md
    # Aucune valeur de cellule et aucun chemin du poste.
    assert VILLE_CELLULE_TEMOIN not in md
    assert str(projet_s47.racine) not in md


def test_la_methode_masque_les_constantes_comparees_a_une_colonne_sensible_et_garde_les_autres(
    projet_sensible,
):
    # Bug attrapé : le SQL brut ou les choix recopient la constante comparée à `email` ou
    # `salaire`, ou une valeur de cellule sensible fuit dans le Markdown. À l'inverse, une
    # constante sur une colonne non sensible (`ville <> 'Nantes'`) doit rester lisible.
    md = methode(projet_sensible.racine, projet_sensible.id, projet_sensible.support, 1)

    for secret in (EMAIL_FILTRE, EMAIL_AUTRE, SALAIRE_FILTRE, SALAIRE_AUTRE, "marchal", "brunet"):
        assert secret not in md, f"valeur sensible présente dans la méthode : {secret}"
    assert "•••" in md
    assert "Nantes" in md  # constante sur colonne non sensible : gardée
    assert "Quimper" not in md  # valeur de cellule non citée dans les titres ni dans le SQL


def test_la_methode_masque_une_colonne_marquee_sensible_apres_le_calcul(projet_sensible):
    # Bug attrapé : la méthode ne lit que les choix figés au moment du calcul sans recalculer le
    # masquage contre le contrat du moment (règle commune des colonnes sensibles).
    contrat = contrats.lire_contrat(projet_sensible.racine, projet_sensible.id, "clients")
    for colonne in contrat["colonnes"]:
        if colonne["nom"] == "ville":
            colonne["sensible"] = True
    contrats.definir_contrat(projet_sensible.racine, projet_sensible.id, "clients", contrat)

    md = methode(projet_sensible.racine, projet_sensible.id, projet_sensible.support, 1)

    assert "Nantes" not in md


def test_la_methode_d_une_version_sans_rejeu_est_refusee(projet_s47):
    # Bug attrapé : planter en FileNotFoundError au lieu d'une `ErreurProjet` exploitable.
    (projet_s47.version(1) / "rejeu.json").unlink()

    with pytest.raises(ErreurProjet):
        methode(projet_s47.racine, projet_s47.id, projet_s47.support, 1)


def test_l_action_exporter_methode_du_graphe_rend_le_markdown_sans_modele(projet_s47):
    # Bug attrapé : action `exporter_methode` absente du graphe `projet` ou mauvaise clé de sortie.
    sortie = projet_s47.graphe(action="exporter_methode", support=projet_s47.support, version=1)

    assert sortie["ok"] is True, sortie
    assert isinstance(sortie["resultat"], dict)
    assert isinstance(sortie["resultat"].get("markdown"), str)
    assert "Bilan des ventes" in sortie["resultat"]["markdown"]
    assert "ca-par-ville" in sortie["resultat"]["markdown"]


def test_sources_plus_recentes_est_faux_juste_apres_creation(projet_s47):
    # Bug attrapé : `sources_plus_recentes` absent de `ouvrir_projet`, ou vrai dès la création
    # alors qu'aucune source n'a été redéposée.
    automatisations.creer(
        projet_s47.racine, projet_s47.id, projet_s47.support, version=1, titre="Bilan"
    )

    auto = _automatisation_ouverte(projet_s47)

    assert auto["sources_plus_recentes"] is False


def test_sources_plus_recentes_devient_vrai_apres_redepot_change_et_faux_apres_rejeu(projet_s47):
    # Bug attrapé : les empreintes ne sont pas comparées au redépôt, ou ne sont pas mises à jour
    # après un rejeu réussi (le bandeau « Données plus récentes » reste collé pour toujours).
    automatisations.creer(
        projet_s47.racine, projet_s47.id, projet_s47.support, version=1, titre="Bilan"
    )
    projet_s47.deposer("ventes", ("date", "ville", "ca"), LIGNES_VENTES_MODIFIEES)

    assert _automatisation_ouverte(projet_s47)["sources_plus_recentes"] is True
    # Aussi visible par l'action `ouvrir` du graphe `projet`.
    ouvert_graphe = projet_s47.graphe(action="ouvrir")
    assert ouvert_graphe["ok"] is True, ouvert_graphe
    assert ouvert_graphe["resultat"]["automatisations"][0]["sources_plus_recentes"] is True

    rejeu = automatisations.rejouer(projet_s47.racine, projet_s47.id, "bilan")
    assert rejeu["etat"] == "publie", rejeu

    assert _automatisation_ouverte(projet_s47)["sources_plus_recentes"] is False


def test_sources_plus_recentes_reste_faux_apres_redepot_du_meme_contenu(projet_s47):
    # Cas voisin où la règle se tait à raison : comparer `depose_le` au lieu de l'empreinte
    # SHA-256 déclencherait un faux bandeau sur un redépôt identique.
    automatisations.creer(
        projet_s47.racine, projet_s47.id, projet_s47.support, version=1, titre="Bilan"
    )
    projet_s47.deposer("ventes", ("date", "ville", "ca"), LIGNES_VENTES_S47)

    assert _automatisation_ouverte(projet_s47)["sources_plus_recentes"] is False


def test_sources_plus_recentes_reste_faux_quand_une_source_non_attendue_est_redeposee(projet_s47):
    # Cas voisin où la règle se tait à raison : `stocks` n'est lue par aucune requête de `bilan`,
    # son redépôt ne doit pas proposer de rejouer `bilan`.
    automatisations.creer(
        projet_s47.racine, projet_s47.id, projet_s47.support, version=1, titre="Bilan"
    )
    projet_s47.deposer("stocks", ("ville", "quantite"), LIGNES_STOCKS_MODIFIES)

    assert _automatisation_ouverte(projet_s47)["sources_plus_recentes"] is False


def test_sources_plus_recentes_reste_vrai_apres_un_rejeu_arrete(projet_s47):
    # Bug attrapé : les empreintes sont mises à jour avant le contrôle de forme ou des textes,
    # un rejeu en échec fait disparaître l'invitation à rejouer.
    automatisations.creer(
        projet_s47.racine, projet_s47.id, projet_s47.support, version=1, titre="Bilan"
    )
    # Redépôt qui retire la colonne `ca` : le rejeu s'arrête en `forme_changee`.
    projet_s47.deposer("ventes", ("date", "ville"), [("2026-01-15", "Paris")])
    arrete = automatisations.rejouer(projet_s47.racine, projet_s47.id, "bilan")
    assert arrete["etat"] == "forme_changee"

    assert _automatisation_ouverte(projet_s47)["sources_plus_recentes"] is True


def test_une_automatisation_sans_empreinte_enregistree_ne_se_dit_pas_plus_recente(projet_s47):
    # Cas « ne sait pas » : une automatisation créée avant la spec 47 n'a pas d'empreinte
    # enregistrée et ne doit pas lever ni afficher un bandeau faux.
    automatisations.creer(
        projet_s47.racine, projet_s47.id, projet_s47.support, version=1, titre="Bilan"
    )
    chemin = projet_s47.dossier / "automatisations" / "bilan.json"
    donnees = json.loads(chemin.read_text(encoding="utf-8"))
    for cle in ("empreintes", "sources_empreintes"):
        donnees.pop(cle, None)
    chemin.write_text(json.dumps(donnees, ensure_ascii=False), encoding="utf-8")

    assert _automatisation_ouverte(projet_s47)["sources_plus_recentes"] is False


# --- Tests repris de test_spec_51.py ----------------------------------------


def test_commentaire_avec_repere_valide_est_accepte_et_ecrit_citation_passage_preuves_et_provenance(
    projet_s51: ProjetS51,
):
    # Bug attrapé : nombre cité bloqué malgré un repère valide et le document chargé, ou fiche
    # sans `citations`, mauvais numéro de passage (dernier au lieu du premier), état `retrouve`
    # au lieu de `cite`, ou `provenance.documents` manquant / pollué par un document non cité.
    projet_s51.deposer_doc(
        "autre-note.txt", "Note sans rapport avec le support.", titre="Autre note"
    )
    passages_42 = [
        int(p["n"])
        for p in connaissances.passages(projet_s51.racine, projet_s51.id, "plan-2026")
        if "4,2 M€" in p["texte"]
    ]
    assert len(passages_42) >= 2 and passages_42[0] == 3  # 1er passage (pas 1, pas le dernier)
    passage_attendu = passages_42[0]

    demande = demande_avec_s51(commentaire="L'objectif du plan était de 4,2 M€ (@plan-2026).")
    resultat = composer_s51(
        projet_s51.racine, projet_s51.id, demande, documents=["plan-2026", "autre-note"]
    )

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    support = resultat.fiche["support"]
    fiche = projet_s51.lire_json(support, 1, "fiche.json")

    assert len(fiche["citations"]) == 1
    citation = fiche["citations"][0]
    assert citation["chemin"] == COMMENTAIRE
    assert "4,2 M" in citation["nombre"]
    assert citation["document"] == "plan-2026"
    assert citation["passage"] == passage_attendu

    entree = nombre_de(fiche, COMMENTAIRE, "4,2 M")
    assert entree["etat"] == "cite"
    assert entree.get("cellules", []) == []
    assert all(n["etat"] != "absent" for n in nombres_de_s29(fiche, COMMENTAIRE))

    docs_provenance = fiche["provenance"]["documents"]
    assert [d["id"] for d in docs_provenance] == ["plan-2026"]
    doc = docs_provenance[0]
    assert doc["titre"] == "Plan 2026"
    assert isinstance(doc["depose_le"], str) and doc["depose_le"]
    assert doc["perime"] is False

    # `lire_preuves` (fonction et action du graphe `projet`) expose la citation et la provenance.
    lues = supports.lire_preuves(projet_s51.racine, projet_s51.id, support, 1)
    assert lues["citations"] == fiche["citations"]
    assert lues["provenance"]["documents"] == docs_provenance
    assert lues["confiance"] == fiche["confiance"]
    graphe = build_graphe_projet(projet_s51.racine).invoke(
        {"action": "lire_preuves", "projet": projet_s51.id, "support": support, "version": 1}
    )
    assert graphe["ok"] is True
    assert graphe["resultat"]["citations"] == fiche["citations"]


@pytest.mark.parametrize(
    ("nom_fichier", "id_doc"),
    [
        pytest.param("plan-2026.md", "plan-2026", id="annee-dans-id"),
    ],
)
def test_un_repere_sans_nombre_a_couvrir_ne_bloque_rien(
    projet_s51: ProjetS51, nom_fichier: str, id_doc: str
):
    # Bug attrapé : un repère posé dans une phrase sans chiffre fait échouer le contrôle, ou les
    # chiffres de son identifiant (`500` dans `@note-500`, hors années et hors analyses) sont lus
    # par `RE_NOMBRE` comme un nombre non vérifié.
    if id_doc != "plan-2026":
        projet_s51.deposer_doc(
            nom_fichier, "Note interne sans chiffre d'objectif.", titre="Note 500"
        )
    demande = demande_avec_s51(commentaire=f"La priorité nationale reste confirmée (@{id_doc}).")

    resultat = composer_s51(projet_s51.racine, projet_s51.id, demande, documents=[id_doc])

    assert resultat.ok, resultat.texte


@pytest.mark.parametrize(
    ("ecrit", "dans_doc"),
    [
        pytest.param("4,2 M€", "L'objectif est de 4,2 M€.", id="identique"),
        pytest.param("4,2 M€", "L'objectif est de 4.2 M€.", id="point-decimal"),
        pytest.param("4,2 M€", "L'objectif est de 4,2 millions d'euros.", id="millions"),
        pytest.param("4,2 M€", "L'objectif est de 4.2 millions.", id="point-et-millions"),
        pytest.param("4,2 millions", "L'objectif est de 4,2 M€.", id="millions-dans-support"),
        pytest.param("1 250", "Le réseau compte 1250 points de vente.", id="sans-espace-milliers"),
        pytest.param(
            "1250",
            "Le réseau compte 1\N{NARROW NO-BREAK SPACE}250 points de vente.",
            id="espace-fine-milliers",
        ),
        pytest.param("340 k€", "Le budget atteint 340 milliers d'euros.", id="k-et-milliers"),
        pytest.param("1,5 Md€", "Le marché pèse 1.5 milliards.", id="md-et-milliards"),
        pytest.param("14,2 %", "Le taux visé est de 14.2%.", id="pourcentage"),
    ],
)
def test_correspondance_a_l_ecriture_pres_accepte_les_graphies_equivalentes(
    racine: Path, ecrit: str, dans_doc: str
):
    # Bug attrapé : comparaison par sous-chaîne brute (`4,2 M` ne retrouve ni `4.2 M€` ni
    # `4,2 millions`, ni `1 250` contre `1250`).
    p = ProjetS51(racine, "Graphies")
    p.deposer_doc("doc.txt", dans_doc, titre="Document")
    demande = demande_avec_s51(commentaire=f"La cible retenue est de {ecrit} (@doc).")

    resultat = composer_s51(p.racine, p.id, demande, documents=["doc"])

    assert resultat.ok, f"{ecrit!r} contre {dans_doc!r} : {resultat.texte}"


def test_un_nombre_retrouve_dans_une_analyse_n_est_pas_range_comme_citation(racine: Path):
    # Bug attrapé : un nombre qui vient de l'analyse (420) et figure aussi dans le document cité
    # est rangé `cite` au lieu de `retrouve`, dégradant `confiance` en `verifie_avec_citations`.
    p = ProjetS51(racine, "Analyse prioritaire")
    p.deposer_doc(
        "plan-2026.txt",
        "Paris doit réaliser 420 k€ selon le plan 2026.",
        titre="Plan 2026",
    )
    demande = demande_avec_s51(commentaire="Paris réalise 420 k€ (@plan-2026).")

    resultat = composer_s51(p.racine, p.id, demande, documents=["plan-2026"])

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    fiche = p.lire_json(resultat.fiche["support"], 1, "fiche.json")
    entree = nombre_de(fiche, COMMENTAIRE, "420")
    assert entree["etat"] == "retrouve"
    assert entree["cellules"]  # prouvé par la cellule d'analyse
    assert all(n["etat"] != "cite" for n in nombres_de_s29(fiche, COMMENTAIRE))
    assert not fiche.get("citations")
    assert fiche["confiance"] != "verifie_avec_citations"


def test_support_json_porte_le_titre_du_document_et_rejeu_garde_le_repere(
    projet_s51: ProjetS51,
):
    # Bug attrapé : `@plan-2026` reste brut dans le diaporama rendu, ou le repère est écrasé dans
    # `rejeu.json` (ce qui casserait le recontrôle au rejeu).
    demande = demande_avec_s51(commentaire="L'objectif du plan était de 4,2 M€ selon @plan-2026.")

    resultat = composer_s51(projet_s51.racine, projet_s51.id, demande, documents=["plan-2026"])

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    support = resultat.fiche["support"]
    resolu = projet_s51.lire_json(support, 1, "support.json")
    rejeu = projet_s51.lire_json(support, 1, "rejeu.json")
    lu = supports.lire_support(projet_s51.racine, projet_s51.id, support, 1)["support"]

    commentaire = preuve_de(resolu)["commentaire"]
    commentaire_rejeu = rejeu["demande"]["sections"][0]["diapositives"][0]["commentaire"]

    assert "(Plan 2026)" in commentaire
    assert "@plan-2026" not in commentaire
    assert "(Plan 2026)" in preuve_de(lu)["commentaire"]
    assert "@plan-2026" not in json.dumps(lu, ensure_ascii=False)
    assert "@plan-2026" in commentaire_rejeu


def test_avec_citation_et_avertissement_d_analyse_la_confiance_reste_a_verifier(
    projet_s51: ProjetS51,
):
    # Bug attrapé : `verifie_avec_citations` passe avant `a_verifier` alors qu'un avertissement
    # d'analyse est moins sûr qu'un support vérifié avec citations.
    meta = projet_s51.dossier / "analyses" / "ca-par-ville.json"
    contenu = json.loads(meta.read_text(encoding="utf-8"))
    contenu["avertissements"] = [{"code": "JOINTURE_DEMULTIPLIE", "texte": "jointure"}]
    meta.write_text(json.dumps(contenu), encoding="utf-8")
    demande = demande_avec_s51(commentaire="L'objectif du plan était de 4,2 M€ (@plan-2026).")

    resultat = composer_s51(projet_s51.racine, projet_s51.id, demande, documents=["plan-2026"])

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    assert resultat.fiche["confiance"] == "a_verifier"


def test_un_document_perime_laisse_passer_la_citation_et_la_fiche_le_marque(racine: Path):
    # Bug attrapé : un document périmé (`stale_after` dépassé) bloque la citation, ou passe sans
    # que la fiche ne le signale (« document périmé » et `provenance.documents[0].perime`).
    p = ProjetS51(racine, "Perime 51")
    p.deposer_doc(
        "ancien-plan.txt",
        "L'objectif historique était de 4,2 M€.",
        titre="Ancien plan",
        stale_after="2020-01-01",
    )
    demande = demande_avec_s51(commentaire="L'objectif historique était de 4,2 M€ (@ancien-plan).")

    resultat = composer_s51(p.racine, p.id, demande, documents=["ancien-plan"])

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    fiche = p.lire_json(resultat.fiche["support"], 1, "fiche.json")
    assert fiche["provenance"]["documents"][0]["perime"] is True
    marque = json.dumps(
        {"citations": fiche.get("citations"), "avertissements": fiche.get("avertissements")},
        ensure_ascii=False,
    ).lower()
    assert "document périmé" in marque


def test_au_rejeu_une_citation_toujours_valide_publie_hors_tour(projet_s51: ProjetS51):
    # Bug attrapé : la condition 2 (« document chargé dans le tour ») n'est pas levée au rejeu,
    # bloquant tout rejeu d'un support qui cite un document.
    demande = demande_avec_s51(commentaire="L'objectif du plan était de 4,2 M€ (@plan-2026).")
    publie = composer_s51(projet_s51.racine, projet_s51.id, demande, documents=["plan-2026"])
    assert publie.ok and publie.fiche is not None
    support = publie.fiche["support"]
    automatisations.creer(projet_s51.racine, projet_s51.id, support, version=1, titre="Suivi plan")

    rejeu = automatisations.rejouer(projet_s51.racine, projet_s51.id, "suivi-plan")

    assert rejeu["etat"] == "publie", rejeu
    assert rejeu["fiche"]["version"] == 2
    fiche_v2 = projet_s51.lire_json(support, 2, "fiche.json")
    assert len(fiche_v2["citations"]) == 1
    assert fiche_v2["citations"][0]["document"] == "plan-2026"
    commentaire_v2 = preuve_de(projet_s51.lire_json(support, 2, "support.json"))["commentaire"]
    rejeu_v2 = projet_s51.lire_json(support, 2, "rejeu.json")
    assert "(Plan 2026)" in commentaire_v2
    assert "@plan-2026" not in commentaire_v2
    assert "@plan-2026" in rejeu_v2["demande"]["sections"][0]["diapositives"][0]["commentaire"]


def test_au_rejeu_un_document_redepose_sans_le_nombre_est_liste_avec_raison_citation(
    projet_s51: ProjetS51,
):
    # Bug attrapé : au rejeu, le nombre cité n'est pas recontrôlé contre le nouveau texte du
    # document, ou le texte à revoir n'a pas `raison: "citation"`.
    demande = demande_avec_s51(commentaire="L'objectif du plan était de 4,2 M€ (@plan-2026).")
    publie = composer_s51(projet_s51.racine, projet_s51.id, demande, documents=["plan-2026"])
    assert publie.ok and publie.fiche is not None
    support = publie.fiche["support"]
    automatisations.creer(projet_s51.racine, projet_s51.id, support, version=1, titre="Suivi plan")

    # Redépôt du même document sans `4,2 M€`.
    connaissances.ajouter_document(
        projet_s51.racine,
        projet_s51.id,
        "plan-2026.md",
        "## Objectifs\n\nL'objectif révisé est passé à 5,0 M€.\n".encode(),
    )

    rejeu = automatisations.rejouer(projet_s51.racine, projet_s51.id, "suivi-plan")

    assert rejeu["etat"] == "textes_a_revoir", rejeu
    assert not projet_s51.version(support, 2).exists()
    (a_revoir,) = [t for t in rejeu["textes"] if t["chemin"] == COMMENTAIRE]
    assert a_revoir["raison"] == "citation"
    assert any("4,2 M" in str(n) for n in a_revoir["nombres"])


def test_au_rejeu_un_document_supprime_est_liste_avec_raison_citation(projet_s51: ProjetS51):
    # Bug attrapé : document supprimé fait lever une exception non gérée au rejeu au lieu de
    # renvoyer `textes_a_revoir` avec `raison: "citation"`.
    demande = demande_avec_s51(commentaire="L'objectif du plan était de 4,2 M€ (@plan-2026).")
    publie = composer_s51(projet_s51.racine, projet_s51.id, demande, documents=["plan-2026"])
    assert publie.ok and publie.fiche is not None
    support = publie.fiche["support"]
    automatisations.creer(projet_s51.racine, projet_s51.id, support, version=1, titre="Suivi plan")

    connaissances.supprimer_document(projet_s51.racine, projet_s51.id, "plan-2026")

    rejeu = automatisations.rejouer(projet_s51.racine, projet_s51.id, "suivi-plan")

    assert rejeu["etat"] == "textes_a_revoir", rejeu
    assert not projet_s51.version(support, 2).exists()
    (a_revoir,) = [t for t in rejeu["textes"] if t["chemin"] == COMMENTAIRE]
    assert a_revoir["raison"] == "citation"


def test_en_edition_un_repere_valide_est_accepte_hors_tour_comme_citation(projet_s51: ProjetS51):
    # Bug attrapé : un repère ajouté en édition est traité comme un chiffre non vérifié (parce
    # qu'hors tour `documents` est vide) au lieu d'être contrôlé et rangé comme citation.
    publie = supports.composer(projet_s51.racine, projet_s51.id, copy.deepcopy(DEMANDE_BASE))
    assert publie.ok and publie.fiche is not None
    support = publie.fiche["support"]

    fiche = supports.modifier_textes(
        projet_s51.racine,
        projet_s51.id,
        support,
        1,
        [{"chemin": COMMENTAIRE, "texte": "L'objectif du plan était de 4,2 M€ (@plan-2026)."}],
    )

    assert fiche["version"] == 2
    assert not fiche.get("textes_non_verifies")
    fiche_v2 = projet_s51.lire_json(support, 2, "fiche.json")
    assert len(fiche_v2["citations"]) == 1
    assert fiche_v2["citations"][0]["document"] == "plan-2026"
    entree = nombre_de(fiche_v2, COMMENTAIRE, "4,2 M")
    assert entree["etat"] == "cite"
    assert all(n["etat"] != "absent" for n in nombres_de_s29(fiche_v2, COMMENTAIRE))
    assert fiche_v2["confiance"] != "verifie"
    assert fiche_v2["confiance"] != "non_verifie"
    resolu = projet_s51.lire_json(support, 2, "support.json")
    rejeu = projet_s51.lire_json(support, 2, "rejeu.json")
    assert "(Plan 2026)" in preuve_de(resolu)["commentaire"]
    assert "@plan-2026" in rejeu["demande"]["sections"][0]["diapositives"][0]["commentaire"]


@pytest.mark.parametrize(
    ("texte_edite", "nombre_attendu"),
    [
        pytest.param("L'objectif était de 4,5 M€ (@plan-2026).", "4,5 M", id="nombre-absent"),
        pytest.param("L'objectif était de 4,2 M€ (@inexistant).", "4,2 M", id="document-inconnu"),
    ],
)
def test_en_edition_un_repere_invalide_est_signale_et_la_version_est_publiee(
    projet_s51: ProjetS51, texte_edite: str, nombre_attendu: str
):
    # Bug attrapé : en édition (décision 0006), un repère invalide bloque la publication au lieu
    # de publier en signalant le nombre, ou le range à tort comme `cite`.
    publie = supports.composer(projet_s51.racine, projet_s51.id, copy.deepcopy(DEMANDE_BASE))
    assert publie.ok and publie.fiche is not None
    support = publie.fiche["support"]

    fiche = supports.modifier_textes(
        projet_s51.racine,
        projet_s51.id,
        support,
        1,
        [{"chemin": COMMENTAIRE, "texte": texte_edite}],
    )

    assert fiche["version"] == 2
    assert fiche["confiance"] == "non_verifie"
    signales = fiche.get("textes_non_verifies") or []
    assert any(
        s["chemin"] == COMMENTAIRE and any(nombre_attendu in str(n) for n in s["nombres"])
        for s in signales
    ), signales
    fiche_v2 = projet_s51.lire_json(support, 2, "fiche.json")
    entree = nombre_de(fiche_v2, COMMENTAIRE, nombre_attendu)
    assert entree["etat"] == "absent"
    assert not fiche_v2.get("citations")


def test_en_edition_une_citation_valide_avec_un_autre_chiffre_absent_donne_confiance_non_verifie(
    projet_s51: ProjetS51,
):
    # Bug attrapé : `verifie_avec_citations` l'emporte sur `non_verifie` quand une version éditée
    # porte à la fois une citation valide et un repère invalide signalé.
    publie = supports.composer(projet_s51.racine, projet_s51.id, copy.deepcopy(DEMANDE_BASE))
    assert publie.ok and publie.fiche is not None
    support = publie.fiche["support"]

    fiche = supports.modifier_textes(
        projet_s51.racine,
        projet_s51.id,
        support,
        1,
        [
            {"chemin": COMMENTAIRE, "texte": "L'objectif était de 4,2 M€ (@plan-2026)."},
            {"chemin": CONCLUSION, "texte": "Viser 4,5 M€ (@plan-2026)."},
        ],
    )

    assert fiche["version"] == 2
    assert fiche["confiance"] == "non_verifie"
    fiche_v2 = projet_s51.lire_json(support, 2, "fiche.json")
    assert len(fiche_v2["citations"]) == 1
    assert fiche_v2["citations"][0]["chemin"] == COMMENTAIRE
    assert nombre_de(fiche_v2, COMMENTAIRE, "4,2 M")["etat"] == "cite"
    assert nombre_de(fiche_v2, CONCLUSION, "4,5 M")["etat"] == "absent"
    assert any(s["chemin"] == CONCLUSION for s in fiche.get("textes_non_verifies") or [])


def test_aucune_valeur_de_colonne_sensible_ne_fuite_dans_une_fiche_ou_preuve_avec_citation(
    racine: Path,
):
    # Bug attrapé : le calcul des citations ou la mise à jour de `lire_preuves` contourne le
    # masquage des colonnes sensibles (spec 08 / spec 29).
    id_projet = projets.creer_projet(racine, "Clients 51")["id"]
    projets.ajouter_source(racine, id_projet, "clients.csv", CSV_CLIENTS_S51)
    contrat = contrats.lire_contrat(racine, id_projet, "clients")
    for col in contrat["colonnes"]:
        if col["nom"] == "email":
            col["sensible"] = True
    contrats.definir_contrat(racine, id_projet, "clients", contrat)
    res = requetes.interroger(
        racine, id_projet, "SELECT ville, email, ca FROM clients ORDER BY ca", "contacts", "CA"
    )
    assert res.ok, res.texte
    connaissances.ajouter_document(
        racine, id_projet, "plan-2026.txt", "Objectif de 4,2 M€.".encode()
    )

    demande = {
        "titre": "Contacts",
        "sections": [
            {
                "titre": "Villes",
                "diapositives": [
                    {
                        "analyse": "contacts",
                        "titre": "Brest domine",
                        "sous_titre": "CA en k€",
                        "polarite": "HIGHER_IS_BETTER",
                        "commentaire": "Brest fait 240 ; l'objectif était de 4,2 M€ (@plan-2026).",
                    }
                ],
            }
        ],
        "conclusion": ["Agir"],
    }
    publie = composer_s51(racine, id_projet, demande, documents=["plan-2026"])

    assert publie.ok is True, publie.texte
    assert publie.fiche is not None
    support = publie.fiche["support"]
    fiche_brute = (
        racine / "projets" / id_projet / "supports" / support / "v1" / "fiche.json"
    ).read_text(encoding="utf-8")
    preuves_lues = json.dumps(
        supports.lire_preuves(racine, id_projet, support, 1), ensure_ascii=False
    )
    for secret in ("marchal", "brunet", "exemple.fr"):
        assert secret not in fiche_brute.lower()
        assert secret not in preuves_lues.lower()


# --- Tests repris de test_spec_52.py ----------------------------------------


@pytest.mark.parametrize(
    ("entree", "nomme"),
    [
        ({"cible": {"support": SUPPORT_S52, "version": 0}}, ""),
        ({"cible": {"support": "../" + SUPPORT_S52, "version": 1}}, ""),
    ],
    ids=["version-zero", "support-chemin"],
)
def test_support_version_ou_projet_inconnus_sont_refuses_sans_appel(
    assistant, racine_s52, projet_support, entree, nomme
):
    # Bug attrapé : un support ou une version absents déclenchent quand même un appel payant au
    # modèle, ou une traversée de chemin (`../`) lit hors du projet.
    faux = modele(proposer({"remarques": []}))

    sortie = assistant.build_assistant(faux, racine=racine_s52).invoke(
        {"assistant": "relire", "projet": projet_support, **entree}
    )

    assert sortie["etat"] == "refuse"
    assert not sortie["proposition"]
    assert sortie["rejets"]
    assert not rejete(sortie["rejets"], "Assistant inconnu")
    assert rejete(sortie["rejets"], nomme)
    assert faux.appels == 0


# --- Tests repris de test_spec_55_bascule.py ----------------------------------------


def test_le_rejeu_garde_les_compositions_et_leur_origine_par_chemin_de_graphique(p_s55_bascule):
    # Bug attrapé : `rejeu.json` sans `compositions`, ou une origine perdue.
    p_s55_bascule.composer()
    rejeu = p_s55_bascule.json_de(1, "rejeu.json")
    resolu = graphiques(p_s55_bascule.json_de(1, "support.json"))
    assert rejeu["compositions"] == {c: g["composition"] for c, g in resolu.items()}
    assert rejeu["origines"] == {c: g["choisie_par"] for c, g in resolu.items()}
    assert rejeu["compositions"][GRAPHIQUE] == "barres"


def test_lire_support_rend_le_support_et_le_logo_de_la_version_en_adresse_data(p_s55_bascule):
    # Bug attrapé : `lire_support` rend encore `{html}`, ou le logo actuel de la marque.
    p_s55_bascule.marque()
    p_s55_bascule.composer()
    p_s55_bascule.marque(LOGO_B)
    lu = p_s55_bascule.lire()
    assert set(lu) == {"support", "logo"}
    assert lu["logo"] == "data:image/svg+xml;base64," + base64.b64encode(LOGO_A).decode()
    assert lu["support"]["titre"] == "Bilan des ventes"


def test_une_version_sans_support_json_est_refusee_puis_republiee_par_la_restauration(
    p_s55_bascule,
):
    # Bug attrapé : une version de l'ancien moteur casse la lecture au lieu d'un refus clair.
    p_s55_bascule.composer()
    (p_s55_bascule.version() / "support.json").unlink()
    sortie = p_s55_bascule.graphe(action="lire_support", support=p_s55_bascule.support, version=1)
    assert not sortie["ok"]
    assert sortie["erreur"] == (
        "Cette version a été publiée par l'ancien moteur. Restaure-la pour l'ouvrir."
    )
    restauree = p_s55_bascule.graphe(
        action="restaurer_version", support=p_s55_bascule.support, version=1
    )
    assert restauree["ok"], restauree["erreur"]
    assert restauree["resultat"]["version"] == 2
    assert p_s55_bascule.lire(2)["support"]["titre"] == "Bilan des ventes"


def test_aucun_chemin_du_poste_dans_la_lecture(p_s55_bascule):
    p_s55_bascule.marque()
    p_s55_bascule.composer()
    texte = json.dumps(p_s55_bascule.lire(), ensure_ascii=False)
    assert str(p_s55_bascule.racine) not in texte


def test_changer_composition_publie_une_version_d_edition_choisie_par_l_utilisateur(p_s55_bascule):
    p_s55_bascule.composer()
    sortie = changer(p_s55_bascule, "tableau")
    assert sortie["ok"], sortie["erreur"]
    fiche = sortie["resultat"]
    assert fiche["version"] == 2
    assert fiche["origine"] == "edition"
    assert composition_de(p_s55_bascule, 2) == ("tableau", "utilisateur")
    assert p_s55_bascule.json_de(2, "rejeu.json")["origines"][GRAPHIQUE] == "utilisateur"


def test_changer_composition_refuse_une_composition_hors_des_candidates(p_s55_bascule):
    # Bug attrapé : une composition quelconque est publiée, ou retombe en silence sur le défaut.
    p_s55_bascule.composer()
    sortie = changer(p_s55_bascule, "courbe")
    assert not sortie["ok"]
    assert "courbe" in sortie["erreur"]
    assert not p_s55_bascule.version(2).exists()


def test_changer_composition_refuse_un_chemin_inconnu(p_s55_bascule):
    p_s55_bascule.composer()
    sortie = changer(p_s55_bascule, "tableau", "sections[3].diapositives[0].graphiques[0]")
    assert not sortie["ok"]
    assert not p_s55_bascule.version(2).exists()


def test_l_edition_des_textes_garde_la_composition_choisie(p_s55_bascule):
    p_s55_bascule.composer()
    changer(p_s55_bascule, "tableau")
    sortie = p_s55_bascule.graphe(
        action="modifier_textes",
        support=p_s55_bascule.support,
        version=2,
        modifications=[{"chemin": "conclusion[0]", "texte": "Soutenir Lille"}],
    )
    assert sortie["ok"], sortie["erreur"]
    assert composition_de(p_s55_bascule, 3) == ("tableau", "utilisateur")


def test_la_restauration_garde_la_composition_de_la_version_restauree(p_s55_bascule):
    p_s55_bascule.composer()
    changer(p_s55_bascule, "tableau")
    sortie = p_s55_bascule.graphe(
        action="restaurer_version", support=p_s55_bascule.support, version=2
    )
    assert sortie["ok"], sortie["erreur"]
    assert composition_de(p_s55_bascule, 3) == ("tableau", "utilisateur")


def test_le_rejeu_d_une_automatisation_garde_la_composition_choisie(p_s55_bascule):
    p_s55_bascule.composer()
    changer(p_s55_bascule, "tableau")
    resume = automatisations.creer(p_s55_bascule.racine, p_s55_bascule.id, p_s55_bascule.support, 2)
    fichier = p_s55_bascule.dossier / "automatisations" / f"{resume['id']}.json"
    assert json.loads(fichier.read_text(encoding="utf-8"))["compositions"][GRAPHIQUE] == "tableau"
    sortie = p_s55_bascule.graphe(action="rejouer", automatisation=resume["id"], corrections={})
    assert sortie["ok"], sortie["erreur"]
    assert sortie["resultat"]["etat"] == "publie"
    assert composition_de(p_s55_bascule, 3) == ("tableau", "utilisateur")
    # Le rejeu suivant repart de la recette mise à jour : la composition tient encore.
    assert json.loads(fichier.read_text(encoding="utf-8"))["compositions"][GRAPHIQUE] == "tableau"


def test_changer_composition_refuse_une_composition_que_les_donnees_ne_permettent_plus(
    p_s55_bascule,
):
    # Bug attrapé : la composition demandée retombe en silence sur `tableau` et une version
    # identique est publiée sous l'étiquette « choisie par l'utilisateur ».
    p_s55_bascule.composer()
    changer(p_s55_bascule, "tableau")
    p_s55_bascule.sensible("ville")
    sortie = changer(p_s55_bascule, "barres")
    assert not sortie["ok"]
    assert "barres" in sortie["erreur"]
    assert not p_s55_bascule.version(3).exists()


def test_la_trace_de_lire_support_ne_laisse_lire_ni_cellule_ni_logo(p_s55_bascule):
    # Bug attrapé : la sortie réelle de l'action part dans LangSmith avec ses données.
    p_s55_bascule.marque()
    p_s55_bascule.composer()
    sortie = p_s55_bascule.graphe(action="lire_support", support=p_s55_bascule.support, version=1)
    assert sortie["ok"], sortie["erreur"]
    trace = json.dumps(masquer(sortie), ensure_ascii=False)
    logo = base64.b64encode(LOGO_A).decode()
    for lisible in ("Lyon", "Lille", "2026-03", '"420"', logo[:40]):
        assert lisible not in trace
    assert '"support": "[masqué' in trace


def test_une_composition_qui_n_est_plus_candidate_retombe_sur_le_defaut_au_rejeu(p_s55_bascule):
    # Bug attrapé : une composition imposée est gardée alors que les données ne la permettent plus.
    p_s55_bascule.composer()
    rejeu = p_s55_bascule.json_de(1, "rejeu.json")
    rejeu["compositions"][GRAPHIQUE] = "courbe"
    (p_s55_bascule.version() / "rejeu.json").write_text(json.dumps(rejeu), encoding="utf-8")
    sortie = p_s55_bascule.graphe(
        action="restaurer_version", support=p_s55_bascule.support, version=1
    )
    assert sortie["ok"], sortie["erreur"]
    assert composition_de(p_s55_bascule, 2) == ("barres", "regle")


def test_les_graphiques_de_support_json_ne_portent_aucune_cellule_hors_mise_en_avant(p_s55_bascule):
    # Bug attrapé : les données à dessiner sont figées dans `support.json` (hors masquage).
    p_s55_bascule.composer()
    resolu = graphiques(p_s55_bascule.json_de(1, "support.json"))
    assert resolu[GRAPHIQUE]["mise_en_avant"] == "Paris"
    texte = json.dumps(
        [{k: v for k, v in g.items() if k != "mise_en_avant"} for g in resolu.values()]
    )
    for valeur in ("420", "310", "180", "Paris", "Lyon", "Lille", "2026-01"):
        assert valeur not in texte
    assert all("donnees" not in g for g in resolu.values())


def test_une_serie_sans_libelle_donne_par_l_utilisateur_porte_le_nom_lisible_de_la_colonne(
    p_s55_bascule,
):
    # Bug attrapé : la série d'un contrat jamais édité s'appelle « Montant ».
    projets.ajouter_source(
        p_s55_bascule.racine,
        p_s55_bascule.id,
        "marge.csv",
        b"ville,taux_de_marge\nParis,10\nLyon,20\n",
    )
    p_s55_bascule.interroger("marge", "SELECT ville, taux_de_marge FROM marge")
    demande = copy.deepcopy(DEMANDE_S55_BASCULE)
    demande["sections"][0]["diapositives"][0].update(analyse="marge", commentaire="Paris fait 10.")
    p_s55_bascule.composer(demande)
    graphique = graphiques(p_s55_bascule.lire()["support"])[GRAPHIQUE]
    assert graphique["donnees"]["series"][0]["nom"] == "Taux de marge"


def test_une_composition_choisie_par_la_regle_est_recalculee_a_la_restauration(p_s55_bascule):
    # Bug attrapé : un tableau par défaut reste tableau alors que les données font un graphique.
    p_s55_bascule.composer()
    _imposer(p_s55_bascule, "tableau", "regle")
    sortie = p_s55_bascule.graphe(
        action="restaurer_version", support=p_s55_bascule.support, version=1
    )
    assert sortie["ok"], sortie["erreur"]
    assert composition_de(p_s55_bascule, 2) == ("barres", "regle")


@pytest.mark.parametrize("origine", ["modele"])
def test_une_composition_choisie_par_un_autre_que_la_regle_est_reprise_a_la_restauration(
    p_s55_bascule, origine
):
    # Bug attrapé : le filtre écarte aussi les choix du modèle, de Jev ou de l'utilisateur.
    p_s55_bascule.composer()
    _imposer(p_s55_bascule, "tableau", origine)
    sortie = p_s55_bascule.graphe(
        action="restaurer_version", support=p_s55_bascule.support, version=1
    )
    assert sortie["ok"], sortie["erreur"]
    assert composition_de(p_s55_bascule, 2) == ("tableau", origine)


# --- Tests repris de test_spec_55_controles.py ----------------------------------------


def test_un_nombre_present_dans_l_analyse_de_la_diapositive_passe(projet_avec_analyses):
    # Bug attrapé : tout nombre d'un titre est refusé.
    resultat = composer_s55_controles(projet_avec_analyses, diapo(titre="Paris atteint 420"))

    assert passe_les_controles(resultat), resultat.texte


def test_le_titre_se_verifie_contre_l_analyse_de_sa_seule_diapositive(projet_avec_analyses):
    # Bug attrapé : le titre est prouvé par toutes les analyses du support (le 290 de
    # `ca-mensuel` couvrirait le titre de la diapositive des villes).
    resultat = composer_s55_controles(projet_avec_analyses, diapo(titre="Paris atteint 290"))

    assert resultat.ok is False
    assert "TITLE_NUMBER_UNVERIFIED" in resultat.texte


def test_une_annee_dans_un_titre_est_exemptee(projet_avec_analyses):
    # Bug attrapé : l'exemption des années (spec 28) ne vaut pas pour les titres.
    resultat = composer_s55_controles(
        projet_avec_analyses, diapo(titre="Paris mène les ventes en 2026")
    )

    assert passe_les_controles(resultat), resultat.texte


def test_une_colonne_hors_donnees_ne_prouve_pas_le_nombre_d_un_titre(projet_avec_analyses):
    # Bug attrapé : `SELECT 999 AS objectif` prouve le nombre d'un titre.
    p = projet_avec_analyses
    (p.analyses / "objectifs.csv").write_text("ville,ca,objectif\nParis,420,999\n", "utf-8")
    meta = {"sql": "SELECT 1", "description": "Objectifs", "colonnes_hors_donnees": ["objectif"]}
    (p.analyses / "objectifs.json").write_text(json.dumps(meta), encoding="utf-8")

    refuse = composer_s55_controles(p, diapo(analyse="objectifs", titre="Paris vise 999"))
    accepte = composer_s55_controles(p, diapo(analyse="objectifs", titre="Paris atteint 420"))

    assert refuse.ok is False
    assert "TITLE_NUMBER_UNVERIFIED" in refuse.texte
    assert passe_les_controles(accepte), accepte.texte


def test_un_repere_de_document_dans_un_titre_n_exempte_rien(projet_avec_analyses):
    # Bug attrapé : un repère `@id` couvre le nombre d'un titre comme celui d'un commentaire.
    from constat import connaissances

    p = projet_avec_analyses
    fiche = connaissances.ajouter_document(
        p.racine, p.id, "objectifs.md", "# Objectifs\n\nParis doit atteindre 999 k€.\n".encode()
    )
    titre = f"Paris vise 999 k€ (@{fiche['id']})"

    resultat = composer_s55_controles(p, diapo(titre=titre), documents=[fiche["id"]])

    assert resultat.ok is False
    assert "TITLE_NUMBER_UNVERIFIED" in resultat.texte
    assert "999" in resultat.texte


def test_un_refus_de_chiffres_et_de_regle_journalise_les_deux_familles(projet_avec_analyses):
    # Bug attrapé (spec 85) : le refus s'arrête aux chiffres et tait la règle enfreinte (le titre),
    # ou la règle notée sans la famille des chiffres.
    p = projet_avec_analyses
    resultat = composer_s55_controles(
        p, diapo(titre="Paris atteint 999", commentaire="Paris fait 888.")
    )

    assert resultat.ok is False
    assert "888" in resultat.texte and "999" in resultat.texte
    assert refus_du_journal(p)["regles"] == ["TITLE_NUMBER_UNVERIFIED"]
    (evenement,) = [e for e in evenements_s55_controles(p) if e["type"] == "refus_support"]
    assert len(set(evenement["details"]["familles"])) == 2, evenement


@pytest.mark.parametrize("d", A_LA_LIMITE)
def test_un_texte_a_la_limite_bloquante_passe(projet_avec_analyses, d):
    # Bug attrapé : une borne stricte au lieu d'inclusive (140 caractères refusés).
    resultat = composer_s55_controles(projet_avec_analyses, d)

    assert passe_les_controles(resultat), resultat.texte


def test_un_refus_liste_toutes_les_corrections_et_tous_les_codes(projet_avec_analyses):
    # Bug attrapé : seule la première règle enfreinte est rendue, le modèle s'y reprend à
    # plusieurs fois.
    p = projet_avec_analyses
    d = diapo(titre="Paris atteint 999", commentaire=mots(61))
    d["conclusion"] = [mots(34, "Renforcer Lille")]

    resultat = composer_s55_controles(p, d)

    assert resultat.ok is False
    for code in ("TITLE_NUMBER_UNVERIFIED", "COMMENTAIRE_TROP_LONG", "ACTION_TROP_LONGUE"):
        assert code in resultat.texte
    assert set(refus_du_journal(p)["regles"]) == {
        "TITLE_NUMBER_UNVERIFIED",
        "COMMENTAIRE_TROP_LONG",
        "ACTION_TROP_LONGUE",
    }


def test_une_regle_retiree_du_reglage_ne_bloque_plus(projet_avec_analyses, monkeypatch):
    # Bug attrapé : `REGLES_BLOQUANTES` ignoré, les codes de constat bloquent toujours.
    monkeypatch.setattr(config, "REGLES_BLOQUANTES", ["TITRE_TROP_LONG"])

    resultat = composer_s55_controles(projet_avec_analyses, diapo(commentaire=mots(61)))

    assert passe_les_controles(resultat), resultat.texte


@pytest.mark.parametrize(("d", "code"), AVERTIES)
def test_chaque_limite_d_avertissement_publie_et_avertit(projet_avec_analyses, d, code):
    # Bug attrapé : un avertissement bloque, ou n'est ni dans la fiche ni rendu au modèle.
    p = projet_avec_analyses
    resultat = composer_s55_controles(p, d)

    assert resultat.ok is True, resultat.texte
    assert any(code in a for a in resultat.fiche["avertissements"])
    assert code in resultat.texte


def test_la_confiance_compte_le_nombre_absent_d_un_titre(projet_avec_analyses, monkeypatch):
    # Bug attrapé : `_confiance` ignore encore les nombres absents des titres de diapositive.
    monkeypatch.setattr(config, "REGLES_BLOQUANTES", [])

    resultat = composer_s55_controles(projet_avec_analyses, diapo(titre="Paris atteint 999"))

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche["confiance"] == "non_verifie"
    assert any("TITLE_NUMBER_UNVERIFIED" in a for a in resultat.fiche["avertissements"])


@pytest.mark.parametrize(
    ("chemin", "texte"),
    [
        pytest.param("titre", titre_de(141), id="titre-support"),
        pytest.param("sections[0].titre", titre_de(141), id="titre-section"),
        pytest.param(TITRE_DIAPO, titre_de(141), id="titre-diapositive"),
        pytest.param("sections[0].diapositives[0].commentaire", mots(61), id="commentaire"),
        pytest.param("conclusion[0]", mots(34, "Renforcer Lille"), id="action"),
    ],
)
def test_chaque_limite_bloquante_refuse_aussi_a_l_edition(chemin, texte):
    # Bug attrapé : l'édition contourne les limites que la composition impose.
    with pytest.raises(ErreurProjet):
        supports.remplacer_textes(demande_lue(), {chemin: texte})


@pytest.mark.parametrize(
    ("chemin", "texte"),
    [
        pytest.param(TITRE_DIAPO, titre_de(140), id="titre-diapositive"),
        pytest.param("sections[0].diapositives[0].commentaire", mots(60), id="commentaire"),
        pytest.param("conclusion[0]", mots(33, "Renforcer Lille"), id="action"),
    ],
)
def test_un_texte_edite_a_la_limite_passe(chemin, texte):
    # Bug attrapé : la limite d'édition est plus stricte que celle de la composition.
    supports.remplacer_textes(demande_lue(), {chemin: texte})


def test_le_plafond_en_caracteres_reste_sur_un_commentaire_d_un_seul_mot():
    # Bug attrapé : la limite en mots remplace le plafond en caractères (un mot géant passe).
    with pytest.raises(ErreurProjet):
        supports.remplacer_textes(
            demande_lue(), {"sections[0].diapositives[0].commentaire": "x" * 50_000}
        )


def test_lire_textes_rend_la_limite_bloquante_de_chaque_champ(projet_avec_analyses):
    # Bug attrapé : l'interface compte un commentaire en caractères alors que la règle compte
    # des mots, ou la limite d'un titre est le plafond de 300 caractères.
    p = projet_avec_analyses
    _version_ecrite_a_la_main(p)

    textes = supports.lire_textes(p.racine, p.id, SUPPORT_EDITION, 1)["textes"]
    limites = {t["chemin"]: t["limite"] for t in textes}

    assert (textes[0]["chemin"], textes[0]["texte"]) == ("titre", "Bilan des ventes")
    assert limites["titre"] == {"max": 140, "unite": "caracteres"}
    assert limites["sections[0].titre"] == {"max": 140, "unite": "caracteres"}
    assert limites[TITRE_DIAPO] == {"max": 140, "unite": "caracteres"}
    assert limites["sections[0].diapositives[0].commentaire"] == {"max": 60, "unite": "mots"}
    assert limites["conclusion[0]"] == {"max": 33, "unite": "mots"}
    assert limites["sous_titre"] == {"max": supports.LONGUEUR_TEXTE, "unite": "caracteres"}


def test_un_titre_saisi_au_nombre_calcule_est_quand_meme_signale(v1_s55_controles):
    # Bug attrapé : le signalement dépend d'un autre contrôle que celui de constat. La part de
    # Lyon (310 / 910, soit 34 %) est calculée ; aucune cellule ne la porte.
    fiche = supports.modifier_textes(
        v1_s55_controles.racine,
        v1_s55_controles.id,
        SUPPORT_EDITION,
        1,
        [{"chemin": TITRE_DIAPO, "texte": "Lyon pèse 34 %"}],
    )

    assert fiche["textes_non_verifies"] == [{"chemin": TITRE_DIAPO, "nombres": ["34 %"]}]
    assert fiche["confiance"] == "non_verifie"


def test_les_annexes_ne_comptent_pas_dans_les_preuves_d_une_section(projet_avec_analyses):
    # Bug attrapé : `SECTION_LONGUE` compte les annexes, alors que son correctif dit d'y passer
    # des diapositives : suivre le conseil ne lève jamais l'avertissement.
    d = _six_preuves()
    d["sections"][0]["diapositives"][5]["annexe"] = True

    resultat = composer_s55_controles(projet_avec_analyses, d)

    assert resultat.ok is True, resultat.texte
    assert not any("SECTION_LONGUE" in a for a in resultat.fiche["avertissements"])


# --- Tests repris de test_spec_55_relecture.py ----------------------------------------


def test_un_alias_qui_porte_une_valeur_sensible_ne_part_pas_chez_jev(
    p_s55_relecture, monkeypatch, faux_classifieur
):
    # Bug attrapé : la garde ne vérifie que le titre et la mesure, alors que Jev reçoit aussi
    # les noms de colonnes (`AS "Paris"` : une valeur de la colonne sensible `ville`).
    monkeypatch.setattr(config, "JEV_COMPOSITION", "actif", raising=False)
    p_s55_relecture.sensible("ventes", "ville")
    p_s55_relecture.interroger(
        "ca-alias", 'SELECT mois, sum(ca) AS "Paris" FROM ventes GROUP BY mois'
    )
    contenu = copy.deepcopy(DEMANDE_S55_RELECTURE)
    contenu["sections"][0]["diapositives"] = [
        {
            "analyse": "ca-alias",
            "titre": "Le chiffre progresse depuis janvier",
            "mesure": "CA",
            "polarite": "HIGHER_IS_BETTER",
        }
    ]
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.95)
    p_s55_relecture.composer(contenu, classifieur=classifieur)
    assert classifieur.appels == 0


def test_changer_composition_refuse_une_version_qui_n_est_plus_la_derniere(p_s55_relecture):
    # Bug attrapé : l'utilisateur regarde la v1, le changement part de la v2 sans le dire.
    p_s55_relecture.composer()
    premier = p_s55_relecture.graphe(
        action="changer_composition",
        support=SUPPORT_EDITION,
        chemin=GRAPHIQUE,
        composition="tableau",
    )
    assert premier["ok"], premier["erreur"]
    assert p_s55_relecture.versions() == ["v1", "v2"]
    sortie = p_s55_relecture.graphe(
        action="changer_composition",
        support=SUPPORT_EDITION,
        chemin=GRAPHIQUE,
        composition="barres",
        version=1,
    )
    assert not sortie["ok"]
    assert sortie["erreur"] == "Une version plus récente existe : rouvre le support."
    assert p_s55_relecture.versions() == ["v1", "v2"]


def test_changer_composition_accepte_la_derniere_version_ou_aucune(p_s55_relecture):
    p_s55_relecture.composer()
    avec = p_s55_relecture.graphe(
        action="changer_composition",
        support=SUPPORT_EDITION,
        chemin=GRAPHIQUE,
        composition="tableau",
        version=1,
    )
    assert avec["ok"], avec["erreur"]
    sans = p_s55_relecture.graphe(
        action="changer_composition",
        support=SUPPORT_EDITION,
        chemin=GRAPHIQUE,
        composition="barres",
    )
    assert sans["ok"], sans["erreur"]
    assert p_s55_relecture.versions() == ["v1", "v2", "v3"]


def test_lire_un_support_dont_le_csv_manque_rend_un_refus_clair(p_s55_relecture):
    # Bug attrapé : un tableau à zéro colonne, sans rien dire.
    p_s55_relecture.composer()
    (
        p_s55_relecture.dossier
        / "supports"
        / SUPPORT_EDITION
        / "v1"
        / "donnees"
        / "ventes-par-ville.csv"
    ).unlink()
    sortie = p_s55_relecture.graphe(action="lire_support", support=SUPPORT_EDITION, version=1)
    assert not sortie["ok"]
    assert sortie["erreur"] == (
        "Les données de cette version sont incomplètes : restaure-la ou recompose le support."
    )


# --- Tests repris de test_spec_56.py ----------------------------------------


def test_en_mode_actif_a_confiance_0_8_la_composition_de_jev_est_publiee(
    p_s56, actif, faux_classifieur
):
    # Bug attrapé : la réponse de Jev lue mais jamais publiée, `choisie_par` resté `regle`, ou
    # le rejeu qui ne garde pas le choix.
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.8)
    p_s56.composer(classifieur)

    assert classifieur.appels == 1
    assert p_s56.composition(1) == ("barres", "jev")
    assert p_s56.graphique(1, MOIS)["encodage"]["categorie"] == "mois"
    # Spec 76 : le graphique des villes a plusieurs candidates hors tableau, Jev le choisit aussi.
    assert p_s56.composition(1, VILLES_S56) == ("barres", "jev")
    rejeu = p_s56.json_de(1, "rejeu.json")
    assert rejeu["compositions"][MOIS] == "barres"
    assert rejeu["origines"][MOIS] == "jev"


def test_a_confiance_0_5_le_defaut_de_la_regle_reste(p_s56, actif, faux_classifieur):
    # Bug attrapé : la réponse de Jev publiée quelle que soit sa confiance.
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.5)
    p_s56.composer(classifieur)

    assert classifieur.appels == 1
    assert p_s56.composition(1) == ("courbe", "regle")
    assert p_s56.json_de(1, "rejeu.json")["origines"][MOIS] == "regle"


@pytest.mark.parametrize(
    ("probabilite", "confiance", "attendue"),
    [(0.4, 0.9, ("barres", "jev")), (0.95, 0.3, ("courbe", "regle"))],
)
def test_le_seuil_se_compare_a_la_confiance_pas_a_la_probabilite_de_l_option(
    p_s56, actif, probabilite, confiance, attendue
):
    # Bug attrapé : le seuil lu sur `probabilities[choix]` au lieu de `confidence`.
    classifieur = ClassifieurDicte("barres", probabilite, confiance)
    p_s56.composer(classifieur)

    assert len(classifieur.requetes) == 1
    assert p_s56.composition(1) == attendue


def test_le_seuil_est_un_reglage_de_config_a_0_6(p_s56, actif, faux_classifieur, monkeypatch):
    # Bug attrapé : seuil codé en dur, ou comparaison stricte qui refuse une confiance égale.
    assert pytest.approx(0.6) == config.SEUIL_JEV_COMPOSITION
    p_s56.composer(faux_classifieur(polarite_defaut="barres", confiance=0.6))
    assert p_s56.composition(1) == ("barres", "jev")

    monkeypatch.setattr(config, "SEUIL_JEV_COMPOSITION", 0.95, raising=False)
    p_s56.composer(faux_classifieur(polarite_defaut="barres", confiance=0.9))
    assert p_s56.composition(2) == ("courbe", "regle")


@pytest.mark.parametrize("composition", ["courbe", "barres"])
def test_une_composition_envoyee_par_le_modele_est_ignoree_et_jev_choisit(
    p_s56, actif, faux_classifieur, composition
):
    # Bug attrapé (spec 85) : la composition envoyée par habitude fait encore taire Jev, ou
    # l'emporte sur son choix (origine `modele`).
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.95)
    contenu = demande_s56(diapositive_mois(composition=composition))
    contenu["sections"][0]["diapositives"] = contenu["sections"][0]["diapositives"][1:]
    p_s56.composer(classifieur, contenu)

    assert classifieur.appels == 1
    assert p_s56.composition(1, "sections[0].diapositives[0].graphiques[0]") == ("barres", "jev")


def test_un_seul_graphique_candidat_a_cote_de_tableau_ne_pose_aucune_question(
    p_s56, actif, faux_classifieur
):
    # Bug attrapé : Jev interrogé pour choisir entre un graphique et `tableau` (il dégraderait un
    # graphique valide). Spec 76 : une analyse à un seul graphique (chiffre clé), pas des barres
    # par ville qui en proposent maintenant quatre.
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.95)
    resultat = requetes.interroger(
        p_s56.racine,
        p_s56.id,
        "SELECT sum(ca) AS ca FROM ventes",
        "ca-total",
        "CA total",
    )
    assert resultat.ok, resultat.texte
    contenu = demande_s56()
    contenu["sections"][0]["diapositives"] = [
        {
            "analyse": "ca-total",
            "titre": "Le CA atteint 910",
            "polarite": "HIGHER_IS_BETTER",
        }
    ]
    p_s56.composer(classifieur, contenu)

    assert classifieur.appels == 0
    assert p_s56.composition(1, "sections[0].diapositives[0].graphiques[0]") == (
        "chiffre_cle",
        "regle",
    )


def test_jev_ne_recoit_que_les_candidates_hors_tableau_avec_une_phrase_fixe(
    p_s56, actif, faux_classifieur
):
    # Bug attrapé : `tableau` proposé à Jev, ou des options sans description fixe.
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.8)
    p_s56.composer(classifieur)

    questions = [q for _, q in classifieur.questions("choice")]
    assert len(questions) == 2
    mois = next(q for q in questions if "courbe" in q.criteria)
    # Spec 76 : `aire` s'ajoute aux options d'une série sans trou.
    assert set(mois.criteria) == {"courbe", "barres", "aire", "kpi_tendance"}
    for question in questions:
        assert "tableau" not in question.criteria
        for option, phrase in question.criteria.items():
            assert phrase == decisions.CRITERES_COMPOSITION[option]


def test_l_ordre_des_options_change_d_un_graphique_a_l_autre(p_s56, actif, faux_classifieur):
    # Bug attrapé : options toujours dans le même ordre (biais de la première option de Jev).
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.8)
    contenu = demande_s56(*[diapositive_mois() for _ in range(6)])
    contenu["sections"][0]["diapositives"] = contenu["sections"][0]["diapositives"][1:]
    p_s56.composer(classifieur, contenu)

    ordres = {tuple(q.criteria) for _, q in classifieur.questions("choice")}
    assert len(classifieur.questions("choice")) == 6
    assert len(ordres) > 1
    assert {frozenset(o) for o in ordres} == {
        frozenset({"courbe", "barres", "aire", "kpi_tendance"})
    }


def test_trois_graphiques_partent_en_une_seule_requete(p_s56, actif, faux_classifieur):
    # Bug attrapé : une requête par graphique. La diapositive des villes en ajoute une quatrième.
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.8)
    p_s56.composer(classifieur, demande_s56(*[diapositive_mois() for _ in range(3)]))

    assert classifieur.appels == 1
    assert len(classifieur.questions("choice")) == 4
    for j in (1, 2, 3):
        assert p_s56.composition(1, f"sections[0].diapositives[{j}].graphiques[0]") == (
            "barres",
            "jev",
        )


def test_au_dela_de_questions_par_requete_les_questions_partent_par_lots(
    p_s56, actif, faux_classifieur, monkeypatch
):
    # Bug attrapé : un lot qui dépasse la limite de l'API, ou des réponses perdues entre lots.
    monkeypatch.setattr(decisions, "QUESTIONS_PAR_REQUETE", 2)
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.8)
    p_s56.composer(classifieur, demande_s56(*[diapositive_mois() for _ in range(3)]))

    assert classifieur.appels == 2
    assert [len(r["questions"]) for r in classifieur.requetes] == [2, 2]
    for j in (1, 2, 3):
        assert p_s56.composition(1, f"sections[0].diapositives[{j}].graphiques[0]") == (
            "barres",
            "jev",
        )


def test_la_demande_n_a_ni_valeur_de_cellule_ni_nombre_du_titre_et_les_donnees_sont_dans_l_etat(
    p_s56, actif, faux_classifieur
):
    # Bug attrapé : le titre brut (avec ses nombres) envoyé, des cellules dans l'état, ou les
    # données de la diapositive glissées dans la consigne.
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.8)
    p_s56.composer(classifieur, demande_s56(diapositive_mois(mesure="CA")))

    (requete,) = classifieur.requetes
    texte = texte_de_s56(requete)
    assert "290" not in texte
    for cellule in CELLULES:
        assert cellule not in texte, cellule
    etat = texte_de_s56(requete["state"])
    assert "Février pèse N dans le trimestre" in etat
    assert '"mesure": "CA"' in etat
    assert '"nom": "mois"' in etat and '"nom": "ca"' in etat
    assert '"type": "date"' in etat and '"type": "nombre"' in etat
    assert '"lignes": 3' in etat
    questions = classifieur.questions("choice")
    assert len(questions) == 2
    for _, question in questions:
        consigne = texte_de_s56(question.instructions)
        for donnee in ("Février", "trimestre", "mois", '"CA"', "N dans"):
            assert donnee not in consigne, donnee


def test_jev_ne_voit_aucune_valeur_de_colonne_texte_ni_la_serie_de_l_analyse(
    p_s56, actif, faux_classifieur
):
    # Bug attrapé : seules les modalités de la colonne de catégorie sont masquées ; au rang 7 la
    # série est une colonne texte séparée et ses villes partent au service externe.
    resultat = requetes.interroger(
        p_s56.racine,
        p_s56.id,
        "SELECT mois, ville, sum(ca) AS ca FROM ventes GROUP BY mois, ville ORDER BY mois, ville",
        "ca-mensuel-ville",
        "CA par mois et ville",
    )
    assert resultat.ok, resultat.texte
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.8)
    p_s56.composer(
        classifieur,
        demande_s56(
            {
                "analyse": "ca-mensuel-ville",
                "titre": "Paris accélère face à Lyon",
                "mesure": "CA de Paris et Lyon",
                "polarite": "HIGHER_IS_BETTER",
            }
        ),
    )

    texte = texte_de_s56(classifieur.requetes)
    assert "Paris accélère face à Lyon" not in texte
    assert "CA de Paris et Lyon" not in texte
    assert "X accélère face à X" in texte
    assert "CA de X et X" in texte
    for valeur in ("Paris", "Lyon", "Lille"):
        assert valeur not in texte, valeur


def test_un_titre_qui_nomme_une_valeur_sensible_ne_part_pas(p_s56, actif, faux_classifieur):
    # Bug attrapé : une valeur d'une colonne sensible envoyée au service externe.
    p_s56.sensible("ville")
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.95)
    p_s56.composer(classifieur, demande_s56(diapositive_mois("Paris pèse 290 dans le trimestre")))

    assert classifieur.appels == 0
    assert p_s56.composition(1) == ("courbe", "regle")


def test_une_mesure_qui_nomme_une_valeur_sensible_ne_part_pas(p_s56, actif, faux_classifieur):
    p_s56.sensible("ville")
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.95)
    p_s56.composer(classifieur, demande_s56(diapositive_mois(mesure="CA de Lyon")))

    assert classifieur.appels == 0
    assert p_s56.composition(1) == ("courbe", "regle")


def test_un_masquage_illisible_ne_pose_aucune_question(p_s56, actif, faux_classifieur):
    # Bug attrapé : une source sensible illisible (valeurs à masquer inconnues) laisse partir
    # le titre.
    projets.ajouter_source(p_s56.racine, p_s56.id, "clients.csv", b"nom,ville\nAlice,Paris\n")
    contrat = contrats.lire_contrat(p_s56.racine, p_s56.id, "clients")
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] == "nom"
    contrats.definir_contrat(p_s56.racine, p_s56.id, "clients", contrat)
    (p_s56.dossier / "sources" / "clients.csv").write_bytes(b"\xff\xfe\x00illisible")
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.95)
    resultat = supports.composer(p_s56.racine, p_s56.id, demande_s56(), classifieur=classifieur)

    assert classifieur.appels == 0
    assert p_s56.evenements_jev() == []
    # Échec fermé du moteur : tout passe en tableau, et rien n'est choisi par Jev.
    assert resultat.ok, resultat.texte
    assert p_s56.composition(1) == ("tableau", "regle")


def test_un_projet_sensible_ne_consulte_pas_jev(p_s56, actif, faux_classifieur):
    # Bug attrapé : la garde du projet sensible (spec 34) n'existe que dans l'outil ; un appel
    # direct de `composer` consulte Jev.
    projets.definir_sensibilite(p_s56.racine, p_s56.id, True)
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.95)
    p_s56.composer(classifieur)

    assert classifieur.appels == 0
    assert p_s56.composition(1) == ("courbe", "regle")


def test_sans_classifieur_le_defaut_s_applique_sans_erreur(p_s56, actif):
    fiche = p_s56.composer(None)
    assert p_s56.composition(1) == ("courbe", "regle")
    assert not any("Jev" in a for a in fiche["avertissements"])


def test_une_reponse_hors_des_options_est_ignoree(p_s56, actif):
    # Bug attrapé : une composition que la règle ne déclare pas valide publiée sur la foi de Jev.
    classifieur = ClassifieurDicte("barres_empilees", 0.9, 0.9)
    p_s56.composer(classifieur)

    assert p_s56.composition(1) == ("courbe", "regle")
    assert p_s56.evenements_jev() == []


def test_en_mode_ombre_la_reponse_est_au_journal_et_le_defaut_est_publie(
    p_s56, faux_classifieur, monkeypatch
):
    # Bug attrapé : en ombre, la réponse de Jev publiée, ou jamais notée.
    monkeypatch.setattr(config, "JEV_COMPOSITION", "ombre", raising=False)
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.95)
    p_s56.composer(classifieur)

    assert classifieur.appels == 1
    assert p_s56.composition(1) == ("courbe", "regle")
    evenements = [e for e in p_s56.evenements_jev() if e["cible"] == MOIS]
    (evenement,) = evenements
    assert evenement["reponse"] == "barres"
    assert evenement["code"] == "courbe"


def test_en_mode_coupe_aucune_requete(p_s56, faux_classifieur, monkeypatch):
    monkeypatch.setattr(config, "JEV_COMPOSITION", "coupe", raising=False)
    monkeypatch.setattr(config, "JEV_GABARIT", "coupe", raising=False)
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.95)
    p_s56.composer(classifieur)

    assert classifieur.appels == 0
    assert p_s56.composition(1) == ("courbe", "regle")


def test_rejeu_edition_restauration_et_changement_ne_font_aucune_requete_et_gardent_le_choix(
    p_s56, actif, faux_classifieur
):
    # Bug attrapé : Jev réinterrogé au rejeu ou à l'édition (choix qui change sans demande), ou
    # le choix de Jev perdu par une version suivante.
    p_s56.composer(faux_classifieur(polarite_defaut="barres", confiance=0.9))
    assert p_s56.composition(1) == ("barres", "jev")
    evenements = len(p_s56.evenements_jev())
    espion = faux_classifieur(polarite_defaut="courbe", confiance=0.99)
    graphe = build_graphe_projet(p_s56.racine, classifieur=espion)

    def action(**entree: Any) -> dict[str, Any]:
        sortie = graphe.invoke({"projet": p_s56.id, **entree})
        assert sortie["ok"], sortie["erreur"]
        return sortie["resultat"]

    action(
        action="modifier_textes",
        support=SUPPORT_EDITION,
        version=1,
        modifications=[{"chemin": "conclusion[0]", "texte": "Soutenir Lille"}],
    )
    assert p_s56.composition(2) == ("barres", "jev")
    action(action="restaurer_version", support=SUPPORT_EDITION, version=1)
    assert p_s56.composition(3) == ("barres", "jev")
    resume = automatisations.creer(p_s56.racine, p_s56.id, SUPPORT_EDITION, 3)
    rejoue = action(action="rejouer", automatisation=resume["id"], corrections={})
    assert rejoue["etat"] == "publie"
    assert p_s56.composition(4) == ("barres", "jev")
    action(action="changer_composition", support=SUPPORT_EDITION, chemin=MOIS, composition="courbe")
    assert p_s56.composition(5) == ("courbe", "utilisateur")

    assert espion.appels == 0
    assert len(p_s56.evenements_jev()) == evenements


def test_le_journal_porte_la_decision_sans_titre_ni_valeur(p_s56, actif, faux_classifieur):
    # Bug attrapé : le titre de la diapositive ou une valeur écrits dans le journal, ou un
    # événement sans la cible ni le défaut de la règle.
    p_s56.sensible("ville")
    p_s56.composer(faux_classifieur(polarite_defaut="barres", confiance=0.8))

    (evenement,) = p_s56.evenements_jev()
    assert evenement == {
        "decision": "composition",
        "cible": MOIS,
        "reponse": "barres",
        "probabilite": pytest.approx(0.8),
        "code": "courbe",
    }
    journal = (p_s56.dossier / "journal.jsonl").read_text(encoding="utf-8")
    assert "Février" not in journal and "290" not in journal
    for cellule in CELLULES:
        assert cellule not in journal, cellule


# --- Tests repris de test_spec_57.py ----------------------------------------


def test_changer_composition_accepte_kpi_tendance_et_refuse_une_composition_non_candidate(p_s57):
    p_s57.composer("ca-mensuel")
    refus = p_s57.changer("cascade")
    assert not refus["ok"]
    assert "cascade" in refus["erreur"]
    sortie = p_s57.changer("kpi_tendance")
    assert sortie["ok"], sortie["erreur"]
    g = p_s57.resolu(2)
    assert (g["composition"], g["choisie_par"]) == ("kpi_tendance", "utilisateur")
    donnees = p_s57.lu(2)["donnees"]
    assert (donnees["periode"], donnees["valeur"], donnees["precedente"]) == ("2026-03", 340, 290)


def test_le_rejeu_garde_une_composition_nouvelle_choisie_par_l_utilisateur(p_s57):
    p_s57.composer("ca-mensuel")
    assert p_s57.changer("kpi_tendance")["ok"]
    sortie = p_s57.graphe(action="restaurer_version", support=SUPPORT_S57, version=2)
    assert sortie["ok"], sortie["erreur"]
    g = p_s57.resolu(3)
    assert (g["composition"], g["choisie_par"]) == ("kpi_tendance", "utilisateur")


def test_contributions_choisie_par_jev_a_l_encodage_de_contributions(
    p_s57, faux_classifieur, monkeypatch
):
    # Bug attrapé : la réponse de Jev change le nom de la composition sans recalculer
    # l'encodage, et `contributions` hérite des trois colonnes de la cascade.
    monkeypatch.setattr(config, "JEV_COMPOSITION", "actif", raising=False)
    metriques.definir(p_s57.racine, p_s57.id, [CA_S57])
    decomposition.decomposer(p_s57.racine, p_s57.id, "ca", "2026-02", "2026-03", ["ville"])
    contenu = {
        "titre": "Bilan",
        "sections": [
            {
                "titre": "Ventes",
                "diapositives": [
                    {
                        "analyse": "pourquoi-ca-ville",
                        "titre": TITRE_S57,
                        "polarite": "HIGHER_IS_BETTER",
                    }
                ],
            }
        ],
        "conclusion": ["Agir."],
    }
    classifieur = faux_classifieur(polarite_defaut="contributions", confiance=0.8)
    resultat = supports.composer(p_s57.racine, p_s57.id, contenu, classifieur=classifieur)
    assert resultat.ok, resultat.texte
    g = p_s57.resolu(1)
    assert (g["composition"], g["choisie_par"]) == ("contributions", "jev")
    assert g["encodage"]["valeurs"] == ["contribution"]
    assert len(p_s57.lu(1)["donnees"]["series"]) == 1


# --- Tests repris de test_supports.py ----------------------------------------


def test_une_polarite_envoyee_meme_inconnue_est_ignoree_sans_refus(projet_avec_analyses):
    # Spec 85 : la polarité n'est plus au schéma ; le moteur prend celle de la mesure, sinon
    # neutre. Une valeur envoyée par habitude ne refuse ni n'entre dans le support.
    p = projet_avec_analyses
    resultat = composer(p.racine, p.id, diapositive_supports(0, polarite="PLUS_C_EST_MIEUX"))

    assert isinstance(resultat, Resultat)
    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    support = (p.supports / resultat.fiche["support"] / "v1" / "support.json").read_text(
        encoding="utf-8"
    )
    assert "PLUS_C_EST_MIEUX" not in support


def test_une_section_sans_diapositive_est_refusee(projet_avec_analyses):
    p = projet_avec_analyses
    resultat = composer(
        p.racine, p.id, demande_supports(sections=[{"titre": "Vide", "diapositives": []}])
    )

    assert resultat.ok is False
    assert "diapositive" in resultat.texte.lower()
    assert rien_publie(p)


def test_un_support_sans_section_est_refuse(projet_avec_analyses):
    p = projet_avec_analyses
    resultat = composer(p.racine, p.id, demande_supports(sections=[]))

    assert resultat.ok is False
    assert "section" in resultat.texte.lower() or "diapositive" in resultat.texte.lower()
    assert rien_publie(p)


def test_une_diapositive_sans_titre_est_refusee(projet_avec_analyses):
    p = projet_avec_analyses
    d = copy.deepcopy(DEMANDE_DURCISSEMENT)
    del d["sections"][0]["diapositives"][0]["titre"]

    resultat = composer(p.racine, p.id, d)

    assert resultat.ok is False
    assert "titre" in resultat.texte.lower()
    assert rien_publie(p)


def test_une_conclusion_de_plus_de_trois_actions_est_refusee(projet_avec_analyses):
    # `DemandeSupport` borne la conclusion à trois actions.
    p = projet_avec_analyses
    actions = ["Renforcer Lille", "Suivre Lyon", "Garder Paris", "Revoir les prix"]

    resultat = composer(p.racine, p.id, demande_supports(conclusion=actions))

    assert resultat.ok is False
    assert "conclusion" in resultat.texte.lower() or "actions" in resultat.texte.lower()
    assert rien_publie(p)


def test_une_analyse_inconnue_est_refusee_et_nommee(projet_avec_analyses):
    p = projet_avec_analyses
    resultat = composer(p.racine, p.id, diapositive_supports(1, analyse="marge-par-ville"))

    assert resultat.ok is False
    assert "marge-par-ville" in resultat.texte
    assert rien_publie(p)


def test_une_comparaison_avec_une_analyse_inconnue_est_refusee(projet_avec_analyses):
    p = projet_avec_analyses
    d = copy.deepcopy(DEMANDE_DURCISSEMENT)
    slide = d["sections"][0]["diapositives"][1]
    del slide["analyse"]
    slide["analyses"] = ["ca-mensuel", "ca-mensuel-2025"]

    resultat = composer(p.racine, p.id, d)

    assert resultat.ok is False
    assert "ca-mensuel-2025" in resultat.texte
    assert rien_publie(p)


@pytest.mark.parametrize("id_analyse", ["../sources/ventes"])
def test_un_id_d_analyse_qui_ressemble_a_un_chemin_est_refuse(projet_avec_analyses, id_analyse):
    p = projet_avec_analyses
    resultat = composer(p.racine, p.id, diapositive_supports(1, analyse=id_analyse))

    assert resultat.ok is False
    assert id_analyse in resultat.texte or "analyse" in resultat.texte.lower()
    assert rien_publie(p)


@pytest.mark.parametrize("id_projet", ["../x", "inconnu"])
def test_un_projet_invalide_ou_inconnu_est_refuse(projet_avec_analyses, id_projet):
    resultat = composer(projet_avec_analyses.racine, id_projet, DEMANDE_DURCISSEMENT)

    assert resultat.ok is False
    assert "projet" in resultat.texte.lower()
    assert resultat.fiche is None


def test_un_commentaire_qui_cite_un_nombre_absent_bloque_et_le_nomme(projet_avec_analyses):
    p = projet_avec_analyses
    d = diapositive_supports(0, commentaire="Paris fait 999, loin devant Lille.")

    resultat = composer(p.racine, p.id, d)

    assert resultat.ok is False
    assert "999" in resultat.texte
    assert resultat.fiche is None
    assert rien_publie(p)


def test_un_commentaire_est_controle_contre_les_analyses_de_sa_diapositive(projet_avec_analyses):
    # 420 est dans `ventes-par-ville`, pas dans `ca-mensuel` qu'illustre cette diapositive.
    p = projet_avec_analyses
    d = diapositive_supports(1, commentaire="Le mois de mars atteint 420.")

    resultat = composer(p.racine, p.id, d)

    assert resultat.ok is False
    assert "420" in resultat.texte
    assert rien_publie(p)


def test_une_conclusion_qui_cite_un_nombre_absent_bloque(projet_avec_analyses):
    p = projet_avec_analyses
    resultat = composer(p.racine, p.id, demande_supports(conclusion=["Porter Lille à 777"]))

    assert resultat.ok is False
    assert "777" in resultat.texte
    assert rien_publie(p)


def test_un_support_valide_cree_la_version_1(projet_avec_analyses):
    p = projet_avec_analyses

    resultat = composer(p.racine, p.id, DEMANDE_DURCISSEMENT)

    assert resultat.ok is True, resultat.texte
    dossier = p.supports / "bilan-des-ventes" / "v1"
    resolu = json.loads((dossier / "support.json").read_text(encoding="utf-8"))
    assert resolu["format"] == 1
    assert not (dossier / "index.html").exists()
    assert not (dossier / "deck.json").exists()
    fiche = json.loads((dossier / "fiche.json").read_text(encoding="utf-8"))
    assert fiche == resultat.fiche
    assert fiche["support"] == "bilan-des-ventes"
    assert fiche["version"] == 1
    assert fiche["titre"] == "Bilan des ventes"
    # Spec 55 : « Le CA reste stable » n'a ni nombre ni verbe du lexique de la spec 31, d'où
    # `TITRE_SUJET`, simple avertissement. Aucun autre.
    assert [a for a in fiche["avertissements"] if not a.startswith("TITRE_SUJET : ")] == []
    # Couverture, deux preuves et conclusion : la fiche compte les diapositives de `support.json`.
    assert fiche["diapositives"] == len(resolu["diapositives"]) == 4


def test_support_json_reprend_les_champs_de_la_demande(projet_avec_analyses):
    p = projet_avec_analyses

    composer(p.racine, p.id, DEMANDE_DURCISSEMENT)

    resolu = json.loads(
        (p.supports / "bilan-des-ventes" / "v1" / "support.json").read_text(encoding="utf-8")
    )
    assert resolu["titre"] == "Bilan des ventes"
    assert resolu["sous_titre"] == "Premier trimestre 2026"
    assert resolu["diapositives"][-1] == {
        "gabarit": "conclusion",
        "chemin": "conclusion",
        "actions": ["Renforcer Lille"],
    }
    preuve = resolu["diapositives"][1]
    assert preuve["graphiques"][0]["analyse"] == "ventes-par-ville"
    assert preuve["titre"] == "Paris mène les ventes"
    # Spec 85 : la polarité vient du projet (aucune ici), plus de la demande : neutre.
    assert preuve["polarite"] == "NEUTRAL_CATEGORICAL"
    assert preuve["commentaire"] == "Paris fait 420, loin devant Lille."


def test_un_second_support_de_meme_titre_cree_v2_sans_toucher_v1(projet_avec_analyses):
    p = projet_avec_analyses
    composer(p.racine, p.id, DEMANDE_DURCISSEMENT)
    v1 = p.supports / "bilan-des-ventes" / "v1"
    avant = {f.name: f.read_bytes() for f in v1.iterdir() if f.is_file()}

    resultat = composer(
        p.racine, p.id, diapositive_supports(1, titre="Le CA de mars rejoint janvier")
    )

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    assert resultat.fiche["version"] == 2
    assert (p.supports / "bilan-des-ventes" / "v2" / "support.json").exists()
    assert {f.name: f.read_bytes() for f in v1.iterdir() if f.is_file()} == avant


def test_un_nombre_de_conclusion_present_dans_une_analyse_du_support_passe(projet_avec_analyses):
    p = projet_avec_analyses
    resultat = composer(
        p.racine, p.id, demande_supports(conclusion=["Porter Lille au niveau de 310"])
    )

    assert resultat.ok is True, resultat.texte


def test_un_titre_dont_le_chiffre_est_faux_bloque_et_ne_publie_rien(projet_avec_analyses):
    p = projet_avec_analyses
    d = diapositive_supports(0, titre="Paris atteint 999 de CA")
    del d["sections"][0]["diapositives"][0]["commentaire"]

    resultat = composer(p.racine, p.id, d)

    assert resultat.ok is False
    assert "999" in resultat.texte
    assert resultat.fiche is None
    assert rien_publie(p)


# --- Limites de la spec 55 et composition sans commande externe ----------------------------
# Repris de l'ancien `test_spec_55_controles.py` et `test_spec_55_bascule.py` (sans mention de
# l'ancien moteur de rendu). Projet `projet_avec_analyses` du conftest.

# `ventes-par-ville` : Paris 420, Lyon 310, Lille 180 ; `ca-mensuel` : 310, 290, 310.
DEMANDE_LIMITES: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre 2026",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ventes-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris fait 420, loin devant Lille.",
                },
                {
                    "analyse": "ca-mensuel",
                    "titre": "Le CA progresse en mars",
                    "sous_titre": "CA mensuel en k€",
                    "polarite": "HIGHER_IS_BETTER",
                },
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}


def demande_limites(**support: Any) -> dict[str, Any]:
    d = copy.deepcopy(DEMANDE_LIMITES)
    d.update(support)
    return d


def diapo_limites(n: int = 0, **champs: Any) -> dict[str, Any]:
    d = copy.deepcopy(DEMANDE_LIMITES)
    d["sections"][0]["diapositives"][n].update(champs)
    return d


def composer_limites(p: Any, d: dict[str, Any]) -> Any:
    return supports.composer(p.racine, p.id, copy.deepcopy(d))


def refus_du_journal_limites(p: Any) -> dict[str, Any]:
    lignes = (p.dossier / "journal.jsonl").read_text(encoding="utf-8").splitlines()
    (evenement,) = [e for e in map(json.loads, lignes) if e["type"] == "refus_support"]
    return sans_familles(evenement["details"])


def rien_publie_limites(p: Any) -> bool:
    return not p.supports.exists() or list(p.supports.glob("*/v*")) == []


def _avec_cles_limites(n: int) -> dict[str, Any]:
    d = copy.deepcopy(DEMANDE_LIMITES)
    modele = d["sections"][0]["diapositives"]
    d["sections"][0]["diapositives"] = [
        {**copy.deepcopy(modele[k % 2]), "cle": True} for k in range(n)
    ]
    return d


TROP_LONGS = [
    pytest.param(demande_limites(titre=titre_de(141)), "TITRE_TROP_LONG", id="titre-support"),
    pytest.param(
        demande_limites(sections=[{**DEMANDE_LIMITES["sections"][0], "titre": titre_de(141)}]),
        "TITRE_TROP_LONG",
        id="titre-section",
    ),
    pytest.param(diapo_limites(titre=titre_de(141)), "TITRE_TROP_LONG", id="titre-diapositive"),
    pytest.param(diapo_limites(commentaire=mots(61)), "COMMENTAIRE_TROP_LONG", id="commentaire"),
    pytest.param(
        demande_limites(conclusion=[mots(34, "Renforcer Lille")]),
        "ACTION_TROP_LONGUE",
        id="action",
    ),
    pytest.param(_avec_cles_limites(4), "TROP_DE_CLES", id="cles"),
]


@pytest.mark.parametrize(("d", "code"), TROP_LONGS)
def test_chaque_limite_bloquante_refuse_le_support(projet_avec_analyses, d, code):
    # Bug attrapé : une limite oubliée, comptée en caractères au lieu de mots (ou l'inverse), ou
    # un refus noté sans son code au journal.
    p = projet_avec_analyses
    resultat = composer_limites(p, d)

    assert resultat.ok is False
    assert code in resultat.texte
    assert resultat.texte.startswith("Support refusé")
    assert refus_du_journal_limites(p) == {"motif": "regle", "regles": [code]}
    assert rien_publie_limites(p)


def test_un_support_sans_defaut_n_a_aucun_avertissement_de_constat(projet_avec_analyses):
    # Bug attrapé : un titre-constat (« mène », « progresse ») pris pour un titre-sujet, ou un
    # avertissement levé sans défaut.
    resultat = composer_limites(projet_avec_analyses, DEMANDE_LIMITES)

    assert resultat.ok is True, resultat.texte
    codes = ("TITRE_SUJET", "TITRE_LONG", "ANALYSE_EN_DOUBLE", "COMPOSITION_IMPOSSIBLE")
    assert not [a for a in resultat.fiche["avertissements"] if any(c in a for c in codes)]


def test_aucun_sous_processus_n_est_lance_pour_composer_un_support(
    projet_avec_analyses, monkeypatch
):
    # Bug attrapé : la composition (rendu, version, contrôle) lance une commande externe
    # (décision 0016).
    def interdit(*_: Any, **__: Any) -> Any:
        raise AssertionError("sous-processus lancé")

    monkeypatch.setattr(subprocess, "run", interdit)
    monkeypatch.setattr(subprocess, "Popen", interdit)

    resultat = composer_limites(projet_avec_analyses, DEMANDE_LIMITES)

    assert resultat.ok is True, resultat.texte
