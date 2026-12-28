"""Spec 50 : calendrier du projet et mesure compilée (phase rouge, sans modèle).

Interface publique visée :
- Partie 1 (activée par défaut) :
  - fichier `calendrier.json` (`{debut_exercice_mois, debut_semaine}`) et action
    `definir_calendrier(projet, calendrier)` du graphe `projet` ; `ouvrir_projet` porte `calendrier` ;
  - `constat.periodes.lire(texte, calendrier, jour) -> tuple[date, date] | None` ;
  - `constat.periodes.reconnues(demande, calendrier, jour) -> list[tuple[str, date, date]]` ;
  - tête `<contexte_projet>` (ligne `Calendrier : …` quand il diffère du défaut) et queue
    `<contexte_tour>` (bornes des périodes reconnues, trois au plus, sous la date du jour).
- Partie 2 (codée, coupée par défaut tant que la décision 0011 est proposée) :
  - réglage `config.MESURE_COMPILEE` (`CONSTAT_MESURE_COMPILEE`, `False` par défaut) ;
  - `constat.compilation.compiler(projet, mesure, jour=None) -> str | Refus` (`projet` : dossier
    du projet ; `Refus` porte `.raison`) ;
  - `requetes.interroger(racine, projet, sql, id, description, delai_s=None, mesure=None)` ;
  - outil `interroger` (`creer_outils`) : déclare `mesure` quand `MESURE_COMPILEE` vaut vrai ;
  - section « Métriques » de la tête : dimensions acceptées (8 au plus) quand `MESURE_COMPILEE`
    vaut vrai.

Les modules nouveaux (`constat.periodes`, `constat.compilation`), le réglage `MESURE_COMPILEE` et
le paramètre `mesure` d'`interroger` se lisent à l'appel par `importlib` ou `monkeypatch` :
leur absence fait échouer chaque test concerné, jamais la collecte ni basedpyright.

Choix tranchés (ambiguïtés de la spec) :
- `"ce mois"` couvre le mois civil entier de `jour` (ex. 1er au 30 novembre) ; `"12 derniers
  mois"` couvre les 12 mois civils complets précédant le mois courant (le 14 novembre 2026 : du
  2025-11-01 au 2026-10-31).
- Une dimension d'une table reliée par relation `n-1` confirmée se passe sous la forme
  `"table.colonne"` (ex. `"magasins.region"`).
- Avec `comparaison`, le tableau porte `<metrique>`, `reference`, `ecart` et `evolution_pct`
  (pourcentage arrondi à 0,1).
- La méta d'une analyse compilée porte `empreinte_metrique`, `mesure`, `sql` et `metriques`.
- `MESURE_COMPILEE` (défaut `False`) coupe la partie 2 : coupé, `interroger` n'expose pas
  `mesure` (contexte fixe sous 10 800 caractères) et refuse tout appel avec `mesure` ; actif, le
  contexte fixe reste sous `PLAFOND_CONTEXTE_FIXE_MESURE` (11 600, décision 0041).
"""

import csv
import importlib
import importlib.util
import io
import json
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

import duckdb
import pytest
from langchain_core.messages import BaseMessage, SystemMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from constat import (
    automatisations,
    config,
    contrats,
    metriques,
    middleware,
    projets,
    relations,
    requetes,
    supports,
)
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet
from constat.prompts import SYSTEM_PROMPT
from constat.tools import creer_outils

PLAFOND_CONTEXTE_FIXE = 10_800  # décision 0041 (spec 115)
# Plafond relevé quand `MESURE_COMPILEE` est actif : schéma et docstring d'`interroger` pour
# `mesure`, sans outil ni allongement du prompt système. Décision 0041 (spec 115) : 11 600.
PLAFOND_CONTEXTE_FIXE_MESURE = 11_600  # mesure compilée active (décision 0041, spec 115)

OUVERTURE_TETE = "<contexte_projet>"
FERMETURE_TETE = "</contexte_projet>"
OUVERTURE_QUEUE = "<contexte_tour>"
FERMETURE_QUEUE = "</contexte_tour>"
INTITULE_METRIQUES = (
    "Métriques du projet (définitions de l'utilisateur : expression SQL et filtre de chaque "
    "mesure) :"
)

CALENDRIER_CIVIL = {"debut_exercice_mois": 1, "debut_semaine": "lundi"}
CALENDRIER_JUILLET = {"debut_exercice_mois": 7, "debut_semaine": "lundi"}
CALENDRIER_AVRIL = {"debut_exercice_mois": 4, "debut_semaine": "lundi"}
CALENDRIER_DIMANCHE = {"debut_exercice_mois": 1, "debut_semaine": "dimanche"}
JOUR_REF = date(2026, 11, 14)


# --- Données fabriquées -------------------------------------------------------------------------
# `ventes` : grain mensuel (1er de chaque mois) de 2025-07-01 à 2026-09-01.
# T1 exercice 2025 (juillet-septembre 2025, statut='livree') :
#   Paris = 100 + 100 + 100 = 300 ; Lyon = 80 + 80 + 80 = 240 ; Marseille = 50 + 50 + 50 = 150.
# T1 exercice 2026 (juillet-septembre 2026, statut='livree') :
#   juillet 2026 : Paris 200 (web 120 + magasin 80), Lyon 150 (web 90 + magasin 60), Marseille 50
#   août 2026    : Paris 250 (web 150 + magasin 100), Lyon 100 (web 60 + magasin 40), Marseille 50
#   sept. 2026   : Paris 150 (web 100 + magasin 50), Lyon 110 (web 60 + magasin 50), Marseille 50
#   Total T1 ex 2026 : Paris 600 (+100.0 %), Lyon 360 (+50.0 %), Marseille 150 (0.0 %).
#   Août 2026 vs juillet 2026 (31 jours chacun) :
#     Paris : 250 vs 200 -> écart +50, évolution +25.0 %
#     Lyon  : 100 vs 150 -> écart -50, évolution -33.3 %
#     Marseille : 50 vs 50 -> écart 0, évolution 0.0 %
# Des lignes `annulee` sont ajoutées pour prouver que le filtre de la métrique `ca_net` s'applique.

VENTES_ENTETE = (
    "id",
    "date",
    "ville",
    "canal",
    "statut",
    "magasin_id",
    "montant_ht",
    "marge",
    "salaire",
)
VENTES_LIGNES: list[tuple[Any, ...]] = [
    # T1 exercice 2025 (juillet à septembre 2025)
    (1, "2025-07-01", "Paris", "web", "livree", 1, 100, 30, 3000),
    (2, "2025-08-01", "Paris", "web", "livree", 1, 100, 30, 3000),
    (3, "2025-09-01", "Paris", "magasin", "livree", 1, 100, 30, 3000),
    (4, "2025-07-01", "Lyon", "web", "livree", 2, 80, 20, 2800),
    (5, "2025-08-01", "Lyon", "web", "livree", 2, 80, 20, 2800),
    (6, "2025-09-01", "Lyon", "magasin", "livree", 2, 80, 20, 2800),
    (7, "2025-07-01", "Marseille", "magasin", "livree", 3, 50, 10, 2600),
    (8, "2025-08-01", "Marseille", "magasin", "livree", 3, 50, 10, 2600),
    (9, "2025-09-01", "Marseille", "magasin", "livree", 3, 50, 10, 2600),
    # Juillet 2026
    (10, "2026-07-01", "Paris", "web", "livree", 1, 120, 36, 3100),
    (11, "2026-07-01", "Paris", "magasin", "livree", 1, 80, 24, 3100),
    (12, "2026-07-01", "Paris", "web", "annulee", 1, 999, 0, 3100),
    (13, "2026-07-01", "Lyon", "web", "livree", 2, 90, 27, 2900),
    (14, "2026-07-01", "Lyon", "magasin", "livree", 2, 60, 18, 2900),
    (15, "2026-07-01", "Marseille", "magasin", "livree", 3, 50, 15, 2700),
    # Août 2026
    (16, "2026-08-01", "Paris", "web", "livree", 1, 150, 45, 3200),
    (17, "2026-08-01", "Paris", "magasin", "livree", 1, 100, 30, 3200),
    (18, "2026-08-01", "Lyon", "web", "livree", 2, 60, 18, 2950),
    (19, "2026-08-01", "Lyon", "magasin", "livree", 2, 40, 12, 2950),
    (20, "2026-08-01", "Lyon", "web", "annulee", 2, 500, 0, 2950),
    (21, "2026-08-01", "Marseille", "magasin", "livree", 3, 50, 15, 2750),
    # Septembre 2026
    (22, "2026-09-01", "Paris", "web", "livree", 1, 100, 30, 3300),
    (23, "2026-09-01", "Paris", "magasin", "livree", 1, 50, 15, 3300),
    (24, "2026-09-01", "Lyon", "web", "livree", 2, 60, 18, 3000),
    (25, "2026-09-01", "Lyon", "magasin", "livree", 2, 50, 15, 3000),
    (26, "2026-09-01", "Marseille", "magasin", "livree", 3, 50, 15, 2800),
]

MAGASINS_ENTETE = ("id", "region", "enseigne", "email_responsable")
MAGASINS_LIGNES: list[tuple[Any, ...]] = [
    (1, "Nord", "Flagship", "nord-secret-50@exemple.test"),
    (2, "Est", "Centre", "est-secret-50@exemple.test"),
    (3, "Sud", "Port", "sud-secret-50@exemple.test"),
]

# Relation 1-n depuis `ventes` (plusieurs livraisons par vente).
LIVRAISONS_ENTETE = ("id", "vente_id", "transporteur")
LIVRAISONS_LIGNES: list[tuple[Any, ...]] = [
    (1, 10, "Express"),
    (2, 10, "Colis"),
    (3, 13, "Express"),
    (4, 16, "Relais"),
]

# Source `stocks` pour l'additivité (`stock` semi-additif sur `date`, `taux_rupture` non additif).
STOCKS_ENTETE = ("date", "entrepot", "stock", "taux_rupture")
STOCKS_LIGNES: list[tuple[Any, ...]] = [
    ("2026-07-01", "Nord", 120, 0.05),
    ("2026-07-01", "Sud", 80, 0.10),
    ("2026-08-01", "Nord", 110, 0.04),
    ("2026-08-01", "Sud", 90, 0.12),
]

# Source non reliée à `ventes`.
AUTRES_ENTETE = ("code", "categorie")
AUTRES_LIGNES: list[tuple[Any, ...]] = [("A", "Alpha"), ("B", "Beta")]

CA_NET = {
    "id": "ca_net",
    "libelle": "CA net",
    "description": "Chiffre d'affaires livré hors taxes.",
    "table": "ventes",
    "expression": "sum(montant_ht)",
    "filtre": "statut = 'livree'",
    "unite": "k€",
    "polarite": "HIGHER_IS_BETTER",
    "synonymes": ["CA livré"],
}
PANIER_MOYEN = {
    "id": "panier_moyen",
    "libelle": "Panier moyen",
    "description": "Montant moyen des ventes livrées.",
    "table": "ventes",
    "expression": "avg(montant_ht)",
    "filtre": "statut = 'livree'",
    "unite": "€",
    "polarite": "HIGHER_IS_BETTER",
    "synonymes": [],
}
STOCK_TOTAL = {
    "id": "stock_total",
    "libelle": "Stock total",
    "description": "Somme des stocks par entrepôt.",
    "table": "stocks",
    "expression": "sum(stock)",
    "filtre": "",
    "unite": "unités",
    "polarite": "NEUTRAL_CATEGORICAL",
    "synonymes": [],
}
SOMME_TAUX = {
    "id": "somme_taux",
    "libelle": "Somme des taux",
    "description": "Somme fautive d'une colonne non additive.",
    "table": "stocks",
    "expression": "sum(taux_rupture)",
    "filtre": "",
    "unite": "%",
    "polarite": "LOWER_IS_BETTER",
    "synonymes": [],
}


# --- Appels dynamiques (collecte et basedpyright verts en phase rouge) --------------------------


def periodes() -> ModuleType:
    return importlib.import_module("constat.periodes")


def compilation() -> ModuleType:
    return importlib.import_module("constat.compilation")


def interroger_mesure(
    racine: Path,
    id_projet: str,
    sql: str | None,
    id_analyse: str,
    description: str,
    mesure: dict[str, Any] | None = None,
) -> Any:
    return importlib.import_module("constat.requetes").interroger(
        racine, id_projet, sql, id_analyse, description, mesure=mesure
    )


def definir_calendrier(racine: Path, id_projet: str, calendrier: Any) -> dict[str, Any]:
    graphe = build_graphe_projet(racine)
    entree: dict[str, Any] = {
        "action": "definir_calendrier",
        "projet": id_projet,
        "calendrier": calendrier,
    }
    return graphe.invoke(entree)  # type: ignore[arg-type]


# --- Utilitaires de test ------------------------------------------------------------------------


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def deposer(
    racine: Path,
    id_projet: str,
    table: str,
    entete: Sequence[str],
    lignes: Sequence[Sequence[Any]],
) -> dict[str, Any]:
    return projets.ajouter_source(racine, id_projet, f"{table}.csv", csv_de(entete, lignes))


def lire_csv(chemin: Path) -> list[list[str]]:
    with chemin.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def texte_msg(message: BaseMessage) -> str:
    contenu = message.content
    if isinstance(contenu, str):
        return contenu
    return "".join(
        str(bloc.get("text", "")) if isinstance(bloc, dict) else str(bloc) for bloc in contenu
    )


def interieur_queue(bloc: str) -> str:
    assert bloc.startswith(OUVERTURE_QUEUE), bloc[:200]
    assert bloc.rstrip().endswith(FERMETURE_QUEUE), bloc[-200:]
    return bloc.strip().removeprefix(OUVERTURE_QUEUE).removesuffix(FERMETURE_QUEUE).strip()


def section_metriques(bloc_tete: str) -> str | None:
    if INTITULE_METRIQUES not in bloc_tete:
        return None
    reste = bloc_tete[bloc_tete.index(INTITULE_METRIQUES) :]
    return reste.split("\n\n")[0].split("\n" + FERMETURE_TETE)[0].rstrip()


def dossier_de(racine: Path, id_projet: str) -> Path:
    return racine / "projets" / id_projet


def fichiers_analyses(racine: Path, id_projet: str) -> list[str]:
    dossier = dossier_de(racine, id_projet) / "analyses"
    return sorted(p.name for p in dossier.glob("*")) if dossier.exists() else []


def definir_colonne(racine: Path, id_projet: str, table: str, colonne: str, **champs: Any) -> None:
    contrat = contrats.lire_contrat(racine, id_projet, table)
    (col,) = [c for c in contrat["colonnes"] if c["nom"] == colonne]
    col.update(champs)
    contrats.definir_contrat(racine, id_projet, table, contrat)


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


@pytest.fixture
def mesure_active(monkeypatch: pytest.MonkeyPatch) -> None:
    """Active la partie 2 (mesure compilée), coupée par défaut tant que la décision 0011 est proposée."""
    monkeypatch.setattr(config, "MESURE_COMPILEE", True, raising=False)


@pytest.fixture
def projet_complet(racine: Path) -> str:
    """Projet avec `ventes`, `magasins` (n-1 confirmée), `livraisons` (1-n depuis ventes),
    `stocks` (semi/non additif), `autres` (non reliée), contrats et métriques."""
    id_projet = projets.creer_projet(racine, "Ventes 50")["id"]
    deposer(racine, id_projet, "ventes", VENTES_ENTETE, VENTES_LIGNES)
    deposer(racine, id_projet, "magasins", MAGASINS_ENTETE, MAGASINS_LIGNES)
    deposer(racine, id_projet, "livraisons", LIVRAISONS_ENTETE, LIVRAISONS_LIGNES)
    deposer(racine, id_projet, "stocks", STOCKS_ENTETE, STOCKS_LIGNES)
    deposer(racine, id_projet, "autres", AUTRES_ENTETE, AUTRES_LIGNES)

    # Contrats explicites : rôles, sensibilité et additivité.
    definir_colonne(racine, id_projet, "ventes", "id", role="identifiant")
    definir_colonne(racine, id_projet, "ventes", "date", role="date")
    definir_colonne(racine, id_projet, "ventes", "ville", role="dimension")
    definir_colonne(racine, id_projet, "ventes", "canal", role="dimension")
    definir_colonne(racine, id_projet, "ventes", "statut", role="dimension")
    definir_colonne(racine, id_projet, "ventes", "magasin_id", role="identifiant")
    definir_colonne(racine, id_projet, "ventes", "montant_ht", role="mesure")
    definir_colonne(racine, id_projet, "ventes", "marge", role="mesure")
    definir_colonne(racine, id_projet, "ventes", "salaire", role="mesure", sensible=True)

    definir_colonne(racine, id_projet, "magasins", "id", role="identifiant")
    definir_colonne(racine, id_projet, "magasins", "region", role="dimension")
    definir_colonne(racine, id_projet, "magasins", "enseigne", role="dimension")
    definir_colonne(
        racine, id_projet, "magasins", "email_responsable", role="dimension", sensible=True
    )

    definir_colonne(racine, id_projet, "livraisons", "transporteur", role="dimension")
    definir_colonne(racine, id_projet, "autres", "categorie", role="dimension")
    definir_colonne(
        racine,
        id_projet,
        "stocks",
        "taux_rupture",
        role="mesure",
        agregation="moyenne",
        additivite="non_additive",
    )

    relations.definir_relations(
        racine,
        id_projet,
        [
            {
                "de": "ventes.magasin_id",
                "vers": "magasins.id",
                "cardinalite": "n-1",
                "statut": "confirmee",
            },
            {
                "de": "livraisons.vente_id",
                "vers": "ventes.id",
                "cardinalite": "n-1",
                "statut": "confirmee",
            },
        ],
    )
    metriques.definir(racine, id_projet, [CA_NET, PANIER_MOYEN, STOCK_TOTAL, SOMME_TAUX])
    return id_projet


# ================================================================================================
# PARTIE 1 : CALENDRIER DU PROJET ET PÉRIODES NOMMÉES
# ================================================================================================


# --- 1. Fichier `calendrier.json` et action `definir_calendrier` --------------------------------


def test_un_projet_neuf_a_le_calendrier_par_defaut_sans_fichier(racine):
    # Bug attrapé : `ouvrir_projet` omet `calendrier` ou plante si `calendrier.json` est absent.
    id_projet = projets.creer_projet(racine, "Neuf")["id"]

    ouvert = projets.ouvrir_projet(racine, id_projet)

    assert not (dossier_de(racine, id_projet) / "calendrier.json").exists()
    assert ouvert["calendrier"] == CALENDRIER_CIVIL


@pytest.mark.parametrize(
    "calendrier",
    [
        pytest.param({"debut_exercice_mois": 7, "debut_semaine": "lundi"}, id="juillet-lundi"),
        pytest.param(
            {"debut_exercice_mois": 1, "debut_semaine": "dimanche"}, id="janvier-dimanche"
        ),
        pytest.param({"debut_exercice_mois": 12, "debut_semaine": "lundi"}, id="borne-12"),
        pytest.param({"debut_exercice_mois": 1, "debut_semaine": "lundi"}, id="borne-1"),
    ],
)
def test_definir_calendrier_ecrit_le_fichier_et_le_rend_a_l_ouverture(racine, calendrier):
    # Bug attrapé : action `definir_calendrier` absente du graphe `projet`, fichier non écrit, ou
    # bornes 1 et 12 refusées à tort.
    id_projet = projets.creer_projet(racine, "Calendrier")["id"]

    sortie = definir_calendrier(racine, id_projet, calendrier)

    assert sortie["ok"] is True, sortie
    assert sortie["resultat"] == calendrier
    ecrit = json.loads(
        (dossier_de(racine, id_projet) / "calendrier.json").read_text(encoding="utf-8")
    )
    assert ecrit == calendrier
    assert projets.ouvrir_projet(racine, id_projet)["calendrier"] == calendrier


@pytest.mark.parametrize(
    "mois",
    [
        pytest.param(0, id="zero"),
        pytest.param(13, id="treize"),
        pytest.param(-1, id="negatif"),
        pytest.param(1.5, id="decimal"),
        pytest.param(True, id="booleen-vrai"),
        pytest.param(False, id="booleen-faux"),
        pytest.param("7", id="chaine"),
        pytest.param(None, id="nul"),
    ],
)
def test_definir_calendrier_refuse_un_mois_hors_de_1_a_12_sans_rien_ecrire(racine, mois):
    # Bug attrapé : mois hors 1..12 accepté (ou booléen accepté car sous-classe de `int` en
    # Python), ou fichier écrit malgré le refus.
    id_projet = projets.creer_projet(racine, "Mois invalide")["id"]
    chemin = dossier_de(racine, id_projet) / "calendrier.json"

    sortie = definir_calendrier(
        racine, id_projet, {"debut_exercice_mois": mois, "debut_semaine": "lundi"}
    )

    assert sortie["ok"] is False
    assert sortie["erreur"]
    assert "action inconnue" not in sortie["erreur"].lower(), sortie["erreur"]
    assert re.search(r"mois|1.*12|exercice", sortie["erreur"], re.IGNORECASE), sortie["erreur"]
    assert not chemin.exists()


@pytest.mark.parametrize("jour_semaine", ["mardi", "monday", "", 1, None])
def test_definir_calendrier_refuse_un_debut_de_semaine_inconnu_sans_rien_ecrire(
    racine, jour_semaine
):
    # Bug attrapé : `debut_semaine` non validé contre la liste fermée (`lundi`, `dimanche`), ou
    # un ancien fichier valide écrasé par le refus.
    id_projet = projets.creer_projet(racine, "Semaine invalide")["id"]
    assert definir_calendrier(racine, id_projet, CALENDRIER_JUILLET)["ok"] is True
    chemin = dossier_de(racine, id_projet) / "calendrier.json"
    avant = chemin.read_bytes()

    sortie = definir_calendrier(
        racine, id_projet, {"debut_exercice_mois": 7, "debut_semaine": jour_semaine}
    )

    assert sortie["ok"] is False
    assert sortie["erreur"]
    assert "action inconnue" not in sortie["erreur"].lower(), sortie["erreur"]
    assert re.search(r"semaine|lundi|dimanche", sortie["erreur"], re.IGNORECASE), sortie["erreur"]
    assert chemin.read_bytes() == avant


def test_definir_calendrier_refuse_un_projet_inconnu_et_une_entree_non_objet(racine):
    # Bug attrapé : exception non attrapée ou écriture hors projet.
    id_projet = projets.creer_projet(racine, "Valide")["id"]

    inconnu = definir_calendrier(racine, "projet-inexistant", CALENDRIER_JUILLET)
    non_objet = definir_calendrier(racine, id_projet, "juillet")

    assert inconnu["ok"] is False
    assert inconnu["erreur"] and "action inconnue" not in inconnu["erreur"].lower()
    assert "projet" in inconnu["erreur"].lower(), inconnu["erreur"]
    assert non_objet["ok"] is False
    assert non_objet["erreur"] and "action inconnue" not in non_objet["erreur"].lower()
    assert re.search(r"calendrier|objet", non_objet["erreur"], re.IGNORECASE), non_objet["erreur"]


# --- 2. `constat.periodes.lire` -----------------------------------------------------------------


@pytest.mark.parametrize(
    "calendrier", [CALENDRIER_CIVIL, CALENDRIER_JUILLET], ids=["civil", "juil"]
)
@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("2026", (date(2026, 1, 1), date(2026, 12, 31))),
        ("2024", (date(2024, 1, 1), date(2024, 12, 31))),
        ("2026-03", (date(2026, 3, 1), date(2026, 3, 31))),
        ("2024-02", (date(2024, 2, 1), date(2024, 2, 29))),  # année bissextile
        ("2026-02", (date(2026, 2, 1), date(2026, 2, 28))),
        ("2026-07-14", (date(2026, 7, 14), date(2026, 7, 14))),
        ("2026-01-15..2026-04-20", (date(2026, 1, 15), date(2026, 4, 20))),
        ("2026-01..2026-03", (date(2026, 1, 1), date(2026, 3, 31))),
        ("T1 2026", (date(2026, 1, 1), date(2026, 3, 31))),  # trimestres toujours civils
        ("T2 2026", (date(2026, 4, 1), date(2026, 6, 30))),
        ("T3 2026", (date(2026, 7, 1), date(2026, 9, 30))),
        ("T4 2026", (date(2026, 10, 1), date(2026, 12, 31))),
        ("S1 2026", (date(2026, 1, 1), date(2026, 6, 30))),
        ("S2 2026", (date(2026, 7, 1), date(2026, 12, 31))),
    ],
)
def test_lire_rend_les_bons_intervalles_pour_les_formes_civiles_et_absolues(
    calendrier, texte, attendu
):
    # Bug attrapé : `T1 2026` décalé par le calendrier d'exercice (il est toujours civil), mois
    # bissextile mal borné, ou une forme absolue non reconnue.
    assert periodes().lire(texte, calendrier, JOUR_REF) == attendu


@pytest.mark.parametrize(
    ("texte", "calendrier", "attendu"),
    [
        ("exercice 2026", CALENDRIER_CIVIL, (date(2026, 1, 1), date(2026, 12, 31))),
        ("T1 exercice 2026", CALENDRIER_CIVIL, (date(2026, 1, 1), date(2026, 3, 31))),
        ("T4 exercice 2026", CALENDRIER_CIVIL, (date(2026, 10, 1), date(2026, 12, 31))),
        ("exercice 2026", CALENDRIER_JUILLET, (date(2026, 7, 1), date(2027, 6, 30))),
        ("T1 exercice 2026", CALENDRIER_JUILLET, (date(2026, 7, 1), date(2026, 9, 30))),
        ("T2 exercice 2026", CALENDRIER_JUILLET, (date(2026, 10, 1), date(2026, 12, 31))),
        ("T3 exercice 2026", CALENDRIER_JUILLET, (date(2027, 1, 1), date(2027, 3, 31))),
        ("T4 exercice 2026", CALENDRIER_JUILLET, (date(2027, 4, 1), date(2027, 6, 30))),
        ("exercice 2026", CALENDRIER_AVRIL, (date(2026, 4, 1), date(2027, 3, 31))),
        ("T4 exercice 2026", CALENDRIER_AVRIL, (date(2027, 1, 1), date(2027, 3, 31))),
        # Fin d'exercice en février d'une année bissextile (2024).
        (
            "exercice 2023",
            {"debut_exercice_mois": 3, "debut_semaine": "lundi"},
            (date(2023, 3, 1), date(2024, 2, 29)),
        ),
    ],
)
def test_lire_exercice_et_trimestres_d_exercice_suivent_le_calendrier(texte, calendrier, attendu):
    # Bug attrapé : exercice 2026 pris comme celui qui finit en 2026 au lieu de celui qui commence
    # en 2026, juillet codé en dur au lieu de lire `debut_exercice_mois`, ou passage d'année raté
    # sur T3/T4.
    assert periodes().lire(texte, calendrier, JOUR_REF) == attendu


@pytest.mark.parametrize(
    ("texte", "calendrier", "jour", "attendu"),
    [
        (
            "trimestre dernier",
            CALENDRIER_CIVIL,
            date(2026, 11, 14),
            (date(2026, 7, 1), date(2026, 9, 30)),
        ),
        (
            "trimestre dernier",
            CALENDRIER_JUILLET,
            date(2026, 11, 14),
            (date(2026, 7, 1), date(2026, 9, 30)),
        ),
        (
            "trimestre dernier",
            CALENDRIER_CIVIL,
            date(2026, 1, 15),
            (date(2025, 10, 1), date(2025, 12, 31)),
        ),
        (
            "mois dernier",
            CALENDRIER_CIVIL,
            date(2026, 11, 14),
            (date(2026, 10, 1), date(2026, 10, 31)),
        ),
        (
            "mois dernier",
            CALENDRIER_CIVIL,
            date(2026, 1, 15),
            (date(2025, 12, 1), date(2025, 12, 31)),
        ),
        (
            "mois dernier",
            CALENDRIER_CIVIL,
            date(2024, 3, 10),
            (date(2024, 2, 1), date(2024, 2, 29)),
        ),
        ("ce mois", CALENDRIER_CIVIL, date(2026, 11, 14), (date(2026, 11, 1), date(2026, 11, 30))),
        (
            "année dernière",
            CALENDRIER_CIVIL,
            date(2026, 11, 14),
            (date(2025, 1, 1), date(2025, 12, 31)),
        ),
        (
            "12 derniers mois",
            CALENDRIER_CIVIL,
            date(2026, 11, 14),
            (date(2025, 11, 1), date(2026, 10, 31)),
        ),
        (
            "depuis le début de l'année",
            CALENDRIER_CIVIL,
            date(2026, 11, 14),
            (date(2026, 1, 1), date(2026, 11, 14)),
        ),
        (
            "depuis le début de l'exercice",
            CALENDRIER_CIVIL,
            date(2026, 11, 14),
            (date(2026, 1, 1), date(2026, 11, 14)),
        ),
        (
            "depuis le début de l'exercice",
            CALENDRIER_JUILLET,
            date(2026, 11, 14),
            (date(2026, 7, 1), date(2026, 11, 14)),
        ),
        # Avant juillet : l'exercice en cours a commencé en juillet de l'année précédente.
        (
            "depuis le début de l'exercice",
            CALENDRIER_JUILLET,
            date(2026, 3, 14),
            (date(2025, 7, 1), date(2026, 3, 14)),
        ),
    ],
)
def test_lire_formes_relatives_a_jour_et_au_calendrier(texte, calendrier, jour, attendu):
    # Bug attrapé : `date.today()` lu au lieu de `jour`, passage d'année en janvier raté, ou
    # « depuis le début de l'exercice » qui part du 1er juillet de l'année courante (dans le futur)
    # quand `jour` est en mars.
    assert periodes().lire(texte, calendrier, jour) == attendu


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("  Trimestre   dernier  ", (date(2026, 7, 1), date(2026, 9, 30))),
        ("t1 exercice 2026", (date(2026, 7, 1), date(2026, 9, 30))),
        ("annee derniere", (date(2025, 1, 1), date(2025, 12, 31))),
        ("depuis le debut de l'exercice", (date(2026, 7, 1), date(2026, 11, 14))),
        ("depuis le début de l\u2019exercice", (date(2026, 7, 1), date(2026, 11, 14))),
    ],
)
def test_lire_tolere_casse_espaces_et_accents_omis(texte, attendu):
    # Bug attrapé : comparaison stricte sur la casse ou les accents : une saisie sans accent échoue.
    assert periodes().lire(texte, CALENDRIER_JUILLET, JOUR_REF) == attendu


@pytest.mark.parametrize(
    "inconnue",
    [
        "",
        "   ",
        "ventes par ville",
        "semaine dernière",
        "hier",
        "demain",
        "mois prochain",
        "T0 2026",
        "T5 2026",
        "S3 2026",
        "T5 exercice 2026",
        "2026-00",
        "2026-13",
        "2026-02-30",
        "2026-06-01..2026-01-01",  # début après fin
    ],
)
def test_lire_rend_none_pour_une_forme_inconnue_ou_invalide(inconnue):
    # Bug attrapé : le code devine ou lève `ValueError` sur une date invalide au lieu de rendre `None`.
    assert periodes().lire(inconnue, CALENDRIER_JUILLET, JOUR_REF) is None


# --- 3. `constat.periodes.reconnues` et contexte (tête & queue) ---------------------------------


def test_reconnues_extrait_les_periodes_d_une_demande_sans_decouper_une_forme_longue():
    # Bug attrapé : « T1 exercice 2026 » découpé en « 2026 » en plus, ou « 2026-01-01..2026-03-31 »
    # découpé en deux dates isolées.
    trouvees_rel = periodes().reconnues(
        "Quel est le CA du trimestre dernier ?", CALENDRIER_CIVIL, JOUR_REF
    )
    trouvees_ex = periodes().reconnues(
        "Compare le T1 exercice 2026 par ville", CALENDRIER_JUILLET, JOUR_REF
    )
    trouvees_plage = periodes().reconnues(
        "Ventes sur 2026-01-01..2026-03-31 par canal", CALENDRIER_CIVIL, JOUR_REF
    )
    rien = periodes().reconnues("Quel est le CA par ville ?", CALENDRIER_CIVIL, JOUR_REF)
    nombre_long = periodes().reconnues(
        "CA sur 20260 commandes par ville ?", CALENDRIER_CIVIL, JOUR_REF
    )

    assert len(trouvees_rel) == 1
    assert trouvees_rel[0][1:] == (date(2026, 7, 1), date(2026, 9, 30))
    assert len(trouvees_ex) == 1
    assert trouvees_ex[0][1:] == (date(2026, 7, 1), date(2026, 9, 30))
    assert len(trouvees_plage) == 1
    assert trouvees_plage[0][1:] == (date(2026, 1, 1), date(2026, 3, 31))
    assert rien == []
    assert nombre_long == []


def test_reconnues_plafonne_a_trois_periodes():
    # Bug attrapé : plafond de 3 périodes absent : une demande qui cite 10 années gonfle la queue.
    trouvees = periodes().reconnues(
        "Compare T1 2025, T2 2025, T3 2025 et T4 2025", CALENDRIER_CIVIL, JOUR_REF
    )

    assert len(trouvees) == 3
    assert [intervalle[1:] for intervalle in trouvees] == [
        (date(2025, 1, 1), date(2025, 3, 31)),
        (date(2025, 4, 1), date(2025, 6, 30)),
        (date(2025, 7, 1), date(2025, 9, 30)),
    ]


def test_la_tete_porte_le_calendrier_quand_il_n_est_pas_par_defaut_et_se_tait_sinon(racine):
    # Bug attrapé : ligne « Calendrier : » ajoutée même pour le défaut (bruit inutile), ou absente
    # quand l'exercice est décalé ou la semaine au dimanche, ou mal placée après les sources.
    id_projet = projets.creer_projet(racine, "Tête calendrier")["id"]
    deposer(racine, id_projet, "ventes", VENTES_ENTETE, VENTES_LIGNES)

    defaut = middleware.tete_projet(racine, id_projet)
    assert "Calendrier :" not in defaut

    assert definir_calendrier(racine, id_projet, CALENDRIER_JUILLET)["ok"] is True
    juillet = middleware.tete_projet(racine, id_projet)
    attendu_juillet = "Calendrier : exercice du 1er juillet au 30 juin ; semaine du lundi"
    assert attendu_juillet in juillet
    assert (
        juillet.index("Projet :")
        < juillet.index(attendu_juillet)
        < juillet.index("Contrat de données des sources")
    )

    assert definir_calendrier(racine, id_projet, CALENDRIER_DIMANCHE)["ok"] is True
    dimanche = middleware.tete_projet(racine, id_projet)
    assert "Calendrier : exercice du 1er janvier au 31 décembre ; semaine du dimanche" in dimanche


def test_la_tete_ne_lit_ni_l_horloge_ni_la_demande(racine, faux_modele, monkeypatch):
    # Bug attrapé : la tête change selon le jour (année bissextile) ou selon la période citée dans
    # la demande : le cache de prompt (spec 23) serait cassé à chaque tour.
    id_projet = projets.creer_projet(racine, "Stable")["id"]
    deposer(racine, id_projet, "ventes", VENTES_ENTETE, VENTES_LIGNES)
    assert definir_calendrier(racine, id_projet, CALENDRIER_JUILLET)["ok"] is True

    monkeypatch.setattr(middleware, "aujourd_hui", lambda: date(2026, 11, 14))
    tete_1 = middleware.tete_projet(racine, id_projet)
    modele_1 = faux_modele("Réponse 1.")
    build_agent(modele_1, racine=racine).invoke(
        {
            "messages": [{"role": "user", "content": "CA du trimestre dernier ?"}],
            "projet": id_projet,
        }
    )

    monkeypatch.setattr(middleware, "aujourd_hui", lambda: date(2028, 2, 29))
    tete_2 = middleware.tete_projet(racine, id_projet)
    modele_2 = faux_modele("Réponse 2.")
    build_agent(modele_2, racine=racine).invoke(
        {"messages": [{"role": "user", "content": "CA par ville ?"}], "projet": id_projet}
    )

    assert tete_1 == tete_2
    (bloc_1,) = [
        texte_msg(m)
        for m in modele_1.recus[0]
        if not isinstance(m, SystemMessage) and OUVERTURE_TETE in texte_msg(m)
    ]
    (bloc_2,) = [
        texte_msg(m)
        for m in modele_2.recus[0]
        if not isinstance(m, SystemMessage) and OUVERTURE_TETE in texte_msg(m)
    ]
    assert bloc_1 == bloc_2
    assert "Calendrier :" not in SYSTEM_PROMPT


def test_la_queue_porte_les_bornes_des_periodes_reconnues_sous_la_date_du_jour(
    racine, faux_modele, monkeypatch
):
    # Bug attrapé : bornes absentes de la queue, placées ailleurs que sous la date du jour, ou
    # plus de trois lignes ajoutées.
    id_projet = projets.creer_projet(racine, "Queue périodes")["id"]
    deposer(racine, id_projet, "ventes", VENTES_ENTETE, VENTES_LIGNES)
    assert definir_calendrier(racine, id_projet, CALENDRIER_JUILLET)["ok"] is True
    assert requetes.interroger(
        racine,
        id_projet,
        "SELECT ville, sum(montant_ht) AS ca FROM ventes GROUP BY ville",
        "ca-ville",
        "CA par ville",
    ).ok

    sans_periode = middleware.queue_du_tour(
        racine, id_projet, demande="CA par ville ?", documents=[], jour=JOUR_REF
    )
    assert "du 202" not in sans_periode

    avec_periode = middleware.queue_du_tour(
        racine,
        id_projet,
        demande="CA du trimestre dernier et depuis le début de l'exercice ?",
        documents=[],
        jour=JOUR_REF,
    )
    dedans = interieur_queue(avec_periode)
    pos_date = dedans.find("Aujourd'hui : 2026-11-14")
    pos_trim = dedans.find('"trimestre dernier" : du 2026-07-01 au 2026-09-30')
    pos_ex = dedans.find('"depuis le début de l\'exercice" : du 2026-07-01 au 2026-11-14')
    pos_analyses = dedans.find("- ca-ville :")
    assert -1 not in (pos_date, pos_trim, pos_ex, pos_analyses), dedans
    assert pos_date < pos_trim < pos_analyses
    assert pos_date < pos_ex < pos_analyses

    quatre = middleware.queue_du_tour(
        racine,
        id_projet,
        demande="Compare T1 2025, T2 2025, T3 2025 et T4 2025",
        documents=[],
        jour=JOUR_REF,
    )
    assert len(re.findall(r": du \d{4}-\d{2}-\d{2} au \d{4}-\d{2}-\d{2}", quatre)) == 3

    # De bout en bout dans l'agent : le modèle reçoit bien la queue avec les bornes.
    monkeypatch.setattr(middleware, "aujourd_hui", lambda: JOUR_REF)
    modele = faux_modele("Voici.")
    build_agent(modele, racine=racine).invoke(
        {
            "messages": [{"role": "user", "content": "CA du trimestre dernier ?"}],
            "projet": id_projet,
        }
    )
    (queue_recue,) = [
        texte_msg(m)
        for m in modele.recus[0]
        if not isinstance(m, SystemMessage) and OUVERTURE_QUEUE in texte_msg(m)
    ]
    assert '"trimestre dernier" : du 2026-07-01 au 2026-09-30' in queue_recue


# ================================================================================================
# PARTIE 2 : MESURE COMPILÉE (CODÉE, COUPÉE PAR DÉFAUT, DÉCISION 0011)
# ================================================================================================


# --- 4. Coupure par défaut, contexte fixe et dimensions dans la tête ----------------------------


def test_par_defaut_la_mesure_compilee_est_coupee_et_le_contexte_fixe_reste_sous_son_plafond(
    racine, projet_complet, monkeypatch
):
    # Bug attrapé : la partie 2 est activée par défaut avant l'accord de la décision 0011, ou
    # `interroger` déclare `mesure` même coupée (faisant exploser le plafond de 10 800 des autres tests).
    monkeypatch.delenv("CONSTAT_MESURE_COMPILEE", raising=False)
    spec = importlib.util.spec_from_file_location("config_defaut_50", config.__file__)
    assert spec is not None and spec.loader is not None
    copie = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copie)
    assert vars(copie).get("MESURE_COMPILEE") is False

    monkeypatch.setenv("CONSTAT_MESURE_COMPILEE", "1")
    copie_active = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copie_active)
    assert vars(copie_active).get("MESURE_COMPILEE") is True

    monkeypatch.setattr(config, "MESURE_COMPILEE", False, raising=False)
    # Coupée : la section Métriques de la tête reste celle de la spec 26 (sans dimensions).
    section = section_metriques(middleware.tete_projet(racine, projet_complet))
    assert section is not None
    (ligne_ca,) = [ligne for ligne in section.splitlines() if ligne.startswith("- ca_net ")]
    assert "region" not in ligne_ca

    outils = creer_outils(racine)
    assert [o.name for o in outils] == [
        "interroger",
        "relire",
        "afficher",
        "composer_support",
        "composer_tableau_de_bord",
        "memoriser",
        "enregistrer",
    ]
    schema_interroger = convert_to_openai_tool(outils[0])
    proprietes = schema_interroger["function"]["parameters"].get("properties", {})
    assert "mesure" not in proprietes
    schemas = sum(len(json.dumps(convert_to_openai_tool(o), ensure_ascii=False)) for o in outils)
    assert len(SYSTEM_PROMPT) + schemas <= PLAFOND_CONTEXTE_FIXE

    refus = interroger_mesure(
        racine,
        projet_complet,
        None,
        "essai-coupe",
        "CA par ville",
        mesure={"metrique": "ca_net", "dimensions": ["ville"]},
    )
    assert refus.ok is False
    assert fichiers_analyses(racine, projet_complet) == []


def test_mesure_compilee_active_expose_mesure_sur_interroger_sous_le_nouveau_plafond(
    racine, mesure_active
):
    # Bug attrapé : un outil de plus créé pour elle (interdit par la décision 0011), `mesure` absent du
    # schéma ou de la docstring d'`interroger`, ou contexte fixe au-delà du nouveau plafond.
    outils = creer_outils(racine)
    assert [o.name for o in outils] == [
        "interroger",
        "relire",
        "afficher",
        "composer_support",
        "composer_tableau_de_bord",
        "memoriser",
        "enregistrer",
    ]

    schema_interroger = convert_to_openai_tool(outils[0])
    proprietes = schema_interroger["function"]["parameters"].get("properties", {})
    assert "mesure" in proprietes
    assert "mesure" in (schema_interroger["function"].get("description") or "").lower()

    schemas = sum(len(json.dumps(convert_to_openai_tool(o), ensure_ascii=False)) for o in outils)
    assert len(SYSTEM_PROMPT) + schemas <= PLAFOND_CONTEXTE_FIXE_MESURE


def test_mesure_compilee_active_ajoute_les_dimensions_permises_aux_metriques_8_au_plus(
    racine, projet_complet, mesure_active, monkeypatch
):
    # Bug attrapé : colonnes sensibles (`salaire`, `email_responsable`), mesures (`montant_ht`) ou
    # tables hors relation `n-1` confirmée (`transporteur`, `categorie`) montrées comme dimensions,
    # plafond de 8 dimensions dépassé, ou `MAX_METRIQUES_CARACTERES` dépassé.
    tete = middleware.tete_projet(racine, projet_complet)
    section = section_metriques(tete)
    assert section is not None
    assert len(section) <= config.MAX_METRIQUES_CARACTERES

    (ligne_ca,) = [ligne for ligne in section.splitlines() if ligne.startswith("- ca_net ")]
    assert "ville" in ligne_ca
    assert "canal" in ligne_ca
    assert "region" in ligne_ca
    # Jamais une colonne sensible, une mesure, ou une colonne d'une relation 1-n / absente.
    for interdit in (
        "salaire",
        "email_responsable",
        "nord-secret-50",
        "transporteur",
        "categorie",
    ):
        assert interdit not in ligne_ca, ligne_ca
    assert "marge" not in ligne_ca  # colonne de rôle `mesure`

    # Au plus 8 dimensions listées par métrique même si la table a 12 dimensions.
    id_large = projets.creer_projet(racine, "Beaucoup dimensions")["id"]
    entete_large = [*(f"dim_{i:02d}" for i in range(12)), "ca"]
    ligne_large = [*(f"v{i}" for i in range(12)), 100]
    deposer(racine, id_large, "large", entete_large, [ligne_large])
    for i in range(12):
        definir_colonne(racine, id_large, "large", f"dim_{i:02d}", role="dimension")
    metriques.definir(
        racine,
        id_large,
        [{**CA_NET, "id": "ca_large", "table": "large", "expression": "sum(ca)", "filtre": ""}],
    )
    section_large = section_metriques(middleware.tete_projet(racine, id_large))
    assert section_large is not None
    (ligne_m,) = [ligne for ligne in section_large.splitlines() if ligne.startswith("- ca_large ")]
    assert len(re.findall(r"dim_\d{2}", ligne_m)) == 8, ligne_m

    # Même sous un budget serré, `MAX_METRIQUES_CARACTERES` tient intitulé compris, sans tolérance.
    monkeypatch.setattr(config, "MAX_METRIQUES_CARACTERES", 450, raising=False)
    section_serree = section_metriques(middleware.tete_projet(racine, projet_complet))
    assert section_serree is not None
    assert len(section_serree) <= 450


# --- 5. Compilation simple, dimensions, filtres, période, grain ---------------------------------


def test_une_mesure_simple_par_dimension_egale_la_requete_de_reference(
    racine, projet_complet, mesure_active
):
    # Bug attrapé : filtre de la métrique oublié (les lignes `annulee` gonflent Paris et Lyon),
    # tri croissant au lieu de décroissant, ou résultat différent du SQL écrit à la main.
    mesure = {"metrique": "ca_net", "dimensions": ["ville"]}
    sql_compile = compilation().compiler(dossier_de(racine, projet_complet), mesure)
    assert isinstance(sql_compile, str), sql_compile

    ref = requetes.interroger(
        racine,
        projet_complet,
        "SELECT ville, sum(montant_ht) AS ca_net FROM ventes "
        "WHERE statut = 'livree' GROUP BY ville ORDER BY ca_net DESC LIMIT 200",
        "ref-ville",
        "Référence CA net par ville",
    )
    assert ref.ok, ref.texte

    resultat = interroger_mesure(
        racine, projet_complet, None, "compile-ville", "CA net par ville", mesure=mesure
    )
    assert resultat.ok is True, resultat.texte
    assert lire_csv(dossier_de(racine, projet_complet) / "analyses" / "compile-ville.csv") == (
        lire_csv(dossier_de(racine, projet_complet) / "analyses" / "ref-ville.csv")
    )


def test_une_mesure_sans_dimension_ni_periode_et_avec_filtres_egale_la_reference(
    racine, projet_complet, mesure_active
):
    # Bug attrapé : `dimensions` vide refusé (0 à 3 permises), ou filtre mal combiné (OR au lieu
    # de AND avec le filtre de la métrique), ou filtre à plusieurs valeurs cassé.
    total = interroger_mesure(
        racine, projet_complet, None, "total", "CA net total", mesure={"metrique": "ca_net"}
    )
    ref_total = requetes.interroger(
        racine,
        projet_complet,
        "SELECT sum(montant_ht) AS ca_net FROM ventes WHERE statut = 'livree'",
        "ref-total",
        "Référence total",
    )
    assert ref_total.ok, ref_total.texte
    assert total.ok is True, total.texte
    assert (
        lire_csv(dossier_de(racine, projet_complet) / "analyses" / "total.csv")[1:]
        == (lire_csv(dossier_de(racine, projet_complet) / "analyses" / "ref-total.csv")[1:])
    )

    filtre = {
        "metrique": "ca_net",
        "dimensions": ["ville"],
        "filtres": [
            {"colonne": "canal", "valeurs": ["web"]},
            {"colonne": "ville", "valeurs": ["Paris", "Lyon"]},
        ],
    }
    res_filtre = interroger_mesure(
        racine, projet_complet, None, "filtre-web", "CA web Paris et Lyon", mesure=filtre
    )
    ref_filtre = requetes.interroger(
        racine,
        projet_complet,
        "SELECT ville, sum(montant_ht) AS ca_net FROM ventes "
        "WHERE statut = 'livree' AND canal = 'web' AND ville IN ('Paris', 'Lyon') "
        "GROUP BY ville ORDER BY ca_net DESC",
        "ref-filtre",
        "Référence filtre",
    )
    assert ref_filtre.ok, ref_filtre.texte
    assert res_filtre.ok is True, res_filtre.texte
    assert lire_csv(dossier_de(racine, projet_complet) / "analyses" / "filtre-web.csv") == (
        lire_csv(dossier_de(racine, projet_complet) / "analyses" / "ref-filtre.csv")
    )


def test_une_valeur_de_filtre_avec_apostrophe_compile_sans_erreur(racine, mesure_active):
    # Bug attrapé : valeur de filtre insérée sans doubler l'apostrophe (`L'Ouest` casse le SQL).
    id_projet = projets.creer_projet(racine, "Apostrophe")["id"]
    deposer(
        racine,
        id_projet,
        "ventes",
        ("ville", "ca"),
        [("L'Ouest", 120), ("L'Ouest", 80), ("Nord", 50)],
    )
    definir_colonne(racine, id_projet, "ventes", "ville", role="dimension")
    metriques.definir(
        racine,
        id_projet,
        [{**CA_NET, "id": "ca", "table": "ventes", "expression": "sum(ca)", "filtre": ""}],
    )

    resultat = interroger_mesure(
        racine,
        id_projet,
        None,
        "ouest",
        "CA Ouest",
        mesure={"metrique": "ca", "filtres": [{"colonne": "ville", "valeurs": ["L'Ouest"]}]},
    )

    assert resultat.ok is True, resultat.texte
    assert lire_csv(dossier_de(racine, id_projet) / "analyses" / "ouest.csv")[1] == ["200"]


def test_mesure_avec_periode_et_grain_utilise_date_trunc_et_ordonne_par_grain(
    racine, projet_complet, mesure_active
):
    # Bug attrapé : `grain` ignoré, tri par valeur au lieu du grain chronologique, ou calendrier
    # d'exercice ignoré pour `T1 exercice 2026`.
    assert definir_calendrier(racine, projet_complet, CALENDRIER_JUILLET)["ok"] is True
    mesure = {"metrique": "ca_net", "periode": "T1 exercice 2026", "grain": "mois"}

    sql_compile = compilation().compiler(dossier_de(racine, projet_complet), mesure)
    assert isinstance(sql_compile, str), sql_compile
    assert "date_trunc" in sql_compile.lower()

    resultat = interroger_mesure(
        racine, projet_complet, None, "t1-mensuel", "CA net mensuel T1 ex 2026", mesure=mesure
    )
    assert resultat.ok is True, resultat.texte
    lignes = lire_csv(dossier_de(racine, projet_complet) / "analyses" / "t1-mensuel.csv")
    # Juillet : 200+150+50=400 ; Août : 250+100+50=400 ; Septembre : 150+110+50=310.
    assert [ligne[0][:10] for ligne in lignes[1:]] == ["2026-07-01", "2026-08-01", "2026-09-01"]
    assert [float(ligne[1]) for ligne in lignes[1:]] == [400.0, 400.0, 310.0]


def test_la_compilation_applique_limit_max_lignes_analyse(
    racine, projet_complet, mesure_active, monkeypatch
):
    # Bug attrapé : `LIMIT` omis ou codé en dur à 200 au lieu de lire `config.MAX_LIGNES_ANALYSE`.
    monkeypatch.setattr(config, "MAX_LIGNES_ANALYSE", 2)
    mesure = {"metrique": "ca_net", "dimensions": ["ville"]}

    resultat = interroger_mesure(
        racine, projet_complet, None, "top-deux", "CA net top 2 villes", mesure=mesure
    )

    assert resultat.ok is True, resultat.texte
    lignes = lire_csv(dossier_de(racine, projet_complet) / "analyses" / "top-deux.csv")
    assert [ligne[0] for ligne in lignes[1:]] == ["Paris", "Lyon"]
    assert [float(ligne[1]) for ligne in lignes[1:]] == [900.0, 600.0]


# --- 6. Comparaisons (`precedente` et `annee_precedente`) ---------------------------------------


def _par_cle(chemin: Path) -> tuple[list[str], dict[str, dict[str, str]]]:
    lignes = lire_csv(chemin)
    entete = lignes[0]
    return entete, {ligne[0]: dict(zip(entete, ligne, strict=True)) for ligne in lignes[1:]}


def test_comparaison_precedente_calcule_valeur_reference_ecart_et_evolution_arrondie(
    racine, projet_complet, mesure_active
):
    # Bug attrapé : mauvaise période de référence, signe inversé sur l'écart, évolution en ratio
    # (0.25) au lieu de pourcentage (25.0), ou arrondi autre que 0,1 (`-33.3333...`).
    mesure = {
        "metrique": "ca_net",
        "dimensions": ["ville"],
        "periode": "2026-08",  # août (31 jours) contre juillet (31 jours)
        "comparaison": "precedente",
    }

    resultat = interroger_mesure(
        racine, projet_complet, None, "comp-aout", "CA août vs juillet", mesure=mesure
    )

    assert resultat.ok is True, resultat.texte
    entete, par_ville = _par_cle(dossier_de(racine, projet_complet) / "analyses" / "comp-aout.csv")
    assert entete == ["ville", "ca_net", "reference", "ecart", "evolution_pct"]

    assert float(par_ville["Paris"]["ca_net"]) == 250.0
    assert float(par_ville["Paris"]["reference"]) == 200.0
    assert float(par_ville["Paris"]["ecart"]) == 50.0
    assert float(par_ville["Paris"]["evolution_pct"]) == 25.0

    assert float(par_ville["Lyon"]["ca_net"]) == 100.0
    assert float(par_ville["Lyon"]["reference"]) == 150.0
    assert float(par_ville["Lyon"]["ecart"]) == -50.0
    assert float(par_ville["Lyon"]["evolution_pct"]) == -33.3

    assert float(par_ville["Marseille"]["ca_net"]) == 50.0
    assert float(par_ville["Marseille"]["reference"]) == 50.0
    assert float(par_ville["Marseille"]["ecart"]) == 0.0
    assert float(par_ville["Marseille"]["evolution_pct"]) == 0.0


def test_comparaison_annee_precedente_suit_l_exercice_decale(racine, projet_complet, mesure_active):
    # Bug attrapé : `annee_precedente` compare deux années civiles ou oublie le décalage de juillet
    # (T1 exercice 2026 = juillet-septembre 2026 contre juillet-septembre 2025).
    assert definir_calendrier(racine, projet_complet, CALENDRIER_JUILLET)["ok"] is True
    mesure = {
        "metrique": "ca_net",
        "dimensions": ["ville"],
        "periode": "T1 exercice 2026",
        "comparaison": "annee_precedente",
    }

    resultat = interroger_mesure(
        racine, projet_complet, None, "comp-ex", "T1 ex 2026 vs T1 ex 2025", mesure=mesure
    )

    assert resultat.ok is True, resultat.texte
    entete, par_ville = _par_cle(dossier_de(racine, projet_complet) / "analyses" / "comp-ex.csv")
    assert entete == ["ville", "ca_net", "reference", "ecart", "evolution_pct"]

    # Paris : 600 vs 300 -> +300, +100.0 % ; Lyon : 360 vs 240 -> +120, +50.0 % ; Marseille : 150 vs 150 -> 0.
    assert float(par_ville["Paris"]["ca_net"]) == 600.0
    assert float(par_ville["Paris"]["reference"]) == 300.0
    assert float(par_ville["Paris"]["ecart"]) == 300.0
    assert float(par_ville["Paris"]["evolution_pct"]) == 100.0

    assert float(par_ville["Lyon"]["ca_net"]) == 360.0
    assert float(par_ville["Lyon"]["reference"]) == 240.0
    assert float(par_ville["Lyon"]["ecart"]) == 120.0
    assert float(par_ville["Lyon"]["evolution_pct"]) == 50.0

    assert float(par_ville["Marseille"]["ca_net"]) == 150.0
    assert float(par_ville["Marseille"]["reference"]) == 150.0
    assert float(par_ville["Marseille"]["ecart"]) == 0.0
    assert float(par_ville["Marseille"]["evolution_pct"]) == 0.0


def test_comparaison_avec_reference_nulle_ne_plante_pas_en_division_par_zero(racine, mesure_active):
    # Bug attrapé : `(val - ref) * 100.0 / ref` sans `NULLIF(ref, 0)` lève une erreur ou rend `inf`.
    id_projet = projets.creer_projet(racine, "Ref zero")["id"]
    deposer(
        racine,
        id_projet,
        "ventes",
        ("date", "ville", "ca"),
        [("2026-07-01", "Paris", 0), ("2026-08-01", "Paris", 100)],
    )
    definir_colonne(racine, id_projet, "ventes", "date", role="date")
    definir_colonne(racine, id_projet, "ventes", "ville", role="dimension")
    metriques.definir(
        racine,
        id_projet,
        [{**CA_NET, "id": "ca", "table": "ventes", "expression": "sum(ca)", "filtre": ""}],
    )

    resultat = interroger_mesure(
        racine,
        id_projet,
        None,
        "zero",
        "Comparaison sur zéro",
        mesure={
            "metrique": "ca",
            "dimensions": ["ville"],
            "periode": "2026-08",
            "comparaison": "precedente",
        },
    )

    assert resultat.ok is True, resultat.texte
    _, par_ville = _par_cle(dossier_de(racine, id_projet) / "analyses" / "zero.csv")
    assert float(par_ville["Paris"]["ca"]) == 100.0
    assert float(par_ville["Paris"]["reference"]) == 0.0
    assert float(par_ville["Paris"]["ecart"]) == 100.0
    assert par_ville["Paris"]["evolution_pct"] == ""  # NULL en CSV, jamais `inf` ni erreur


# --- 7. Jointures par relations (`n-1` confirmée vs proposée / `1-n`) ---------------------------


def test_dimension_et_filtre_d_une_table_reliee_par_relation_n_1_confirmee_sont_joints(
    racine, projet_complet, mesure_active
):
    # Bug attrapé : jointure absente ou fausse sur une relation `n-1` confirmée depuis la table de
    # la métrique.
    mesure = {"metrique": "ca_net", "dimensions": ["magasins.region"]}
    sql_compile = compilation().compiler(dossier_de(racine, projet_complet), mesure)
    assert isinstance(sql_compile, str), sql_compile
    assert "join" in sql_compile.lower()

    resultat = interroger_mesure(
        racine, projet_complet, None, "par-region", "CA net par région", mesure=mesure
    )
    ref = requetes.interroger(
        racine,
        projet_complet,
        "SELECT m.region, sum(v.montant_ht) AS ca_net "
        "FROM ventes v JOIN magasins m ON v.magasin_id = m.id "
        "WHERE v.statut = 'livree' GROUP BY m.region ORDER BY ca_net DESC",
        "ref-region",
        "Référence région",
    )
    assert ref.ok, ref.texte
    assert resultat.ok is True, resultat.texte
    assert (
        lire_csv(dossier_de(racine, projet_complet) / "analyses" / "par-region.csv")[1:]
        == (lire_csv(dossier_de(racine, projet_complet) / "analyses" / "ref-region.csv")[1:])
    )

    # Filtre sur cette même table reliée `n-1` confirmée : permis aussi.
    res_filtre = interroger_mesure(
        racine,
        projet_complet,
        None,
        "region-nord",
        "CA net Nord",
        mesure={
            "metrique": "ca_net",
            "filtres": [{"colonne": "magasins.region", "valeurs": ["Nord"]}],
        },
    )
    assert res_filtre.ok is True, res_filtre.texte
    assert lire_csv(dossier_de(racine, projet_complet) / "analyses" / "region-nord.csv")[1] == [
        "900"
    ]


@pytest.mark.parametrize("statut", ["proposee", "ecartee"])
def test_une_relation_proposee_ou_ecartee_est_refusee(
    racine, projet_complet, mesure_active, statut
):
    # Bug attrapé : la compilation joint une relation non confirmée (seulement proposée ou écartée).
    relations.definir_relations(
        racine,
        projet_complet,
        [
            {
                "de": "ventes.magasin_id",
                "vers": "magasins.id",
                "cardinalite": "n-1",
                "statut": statut,
            }
        ],
    )
    mesure = {"metrique": "ca_net", "dimensions": ["magasins.region"]}

    comp = compilation().compiler(dossier_de(racine, projet_complet), mesure)
    assert isinstance(comp, compilation().Refus), comp
    assert "magasins" in comp.raison or "region" in comp.raison
    assert "sql" in comp.raison.lower()

    res = interroger_mesure(
        racine, projet_complet, None, "refus-rel", "Relation non confirmée", mesure=mesure
    )
    assert res.ok is False
    assert fichiers_analyses(racine, projet_complet) == []


def test_une_relation_1_n_depuis_la_table_de_la_metrique_est_refusee(
    racine, projet_complet, mesure_active
):
    # Bug attrapé : `livraisons.vente_id -> ventes.id` (`n-1` confirmée) lue dans le mauvais sens
    # (1-n depuis `ventes`) : la jointure démultiplierait les lignes de `ventes` et gonflerait le CA.
    mesure = {"metrique": "ca_net", "dimensions": ["livraisons.transporteur"]}

    comp = compilation().compiler(dossier_de(racine, projet_complet), mesure)
    assert isinstance(comp, compilation().Refus), comp
    assert re.search(r"livraisons|transporteur|relation|n-1", comp.raison, re.IGNORECASE)
    assert "sql" in comp.raison.lower()

    res = interroger_mesure(racine, projet_complet, None, "refus-1n", "Jointure 1-n", mesure=mesure)
    assert res.ok is False
    assert fichiers_analyses(racine, projet_complet) == []


# --- 8. Chaque refus de la liste, sans rien écrire, et valeurs proches --------------------------


def _refus_complet(
    racine: Path, id_projet: str, mesure: dict[str, Any], jour: date = JOUR_REF
) -> str:
    """Vérifie le refus dans `compiler` ET dans `interroger`, qu'aucune analyse n'est écrite, et
    rend la raison."""
    avant = fichiers_analyses(racine, id_projet)
    comp = compilation().compiler(dossier_de(racine, id_projet), mesure, jour=jour)
    assert isinstance(comp, compilation().Refus), f"Refus attendu pour {mesure!r}, reçu {comp!r}"
    assert isinstance(comp.raison, str) and comp.raison.strip()

    res = interroger_mesure(racine, id_projet, None, "refus-50", "Refus attendu", mesure=mesure)
    assert res.ok is False
    assert res.texte.strip()
    for secret in ("nord-secret-50", "est-secret-50", "sud-secret-50", "3100"):
        assert secret not in res.texte
    assert fichiers_analyses(racine, id_projet) == avant
    return comp.raison


@pytest.mark.parametrize(
    ("mesure", "motif_raison", "propose_sql"),
    [
        pytest.param({"metrique": "inconnue"}, r"inconnue", True, id="metrique-inconnue"),
        pytest.param({}, r"m[ée]trique", False, id="metrique-manquante"),
        pytest.param(
            {"metrique": "ca_net", "dimensions": ["inexistante"]},
            r"inexistante",
            True,
            id="dimension-inconnue",
        ),
        pytest.param(
            {"metrique": "ca_net", "dimensions": ["salaire"]},
            r"sensible|salaire",
            False,
            id="dimension-sensible-locale",
        ),
        pytest.param(
            {"metrique": "ca_net", "dimensions": ["magasins.email_responsable"]},
            r"sensible|email_responsable",
            False,
            id="dimension-sensible-jointe",
        ),
        pytest.param(
            {"metrique": "ca_net", "dimensions": ["montant_ht"]},
            r"montant_ht|dimension|r[ôo]le",
            True,
            id="dimension-role-mesure",
        ),
        pytest.param(
            {"metrique": "ca_net", "dimensions": ["autres.categorie"]},
            r"autres|categorie|reli[ée]",
            True,
            id="dimension-table-non-reliee",
        ),
        pytest.param(
            {"metrique": "ca_net", "dimensions": ["ville", "canal", "statut", "date"]},
            r"3|dimension",
            True,
            id="plus-de-trois-dimensions",
        ),
        pytest.param(
            {"metrique": "ca_net", "filtres": [{"colonne": "inexistante", "valeurs": ["x"]}]},
            r"inexistante",
            True,
            id="filtre-colonne-inconnue",
        ),
        pytest.param(
            {"metrique": "ca_net", "filtres": [{"colonne": "salaire", "valeurs": ["3000"]}]},
            r"sensible|salaire",
            False,
            id="filtre-colonne-sensible",
        ),
        pytest.param(
            {
                "metrique": "ca_net",
                "filtres": [
                    {
                        "colonne": "magasins.email_responsable",
                        "valeurs": ["nord-secret-50@exemple.test"],
                    }
                ],
            },
            r"sensible|email_responsable",
            False,
            id="filtre-colonne-sensible-jointe",
        ),
        pytest.param(
            {
                "metrique": "ca_net",
                "filtres": [{"colonne": "autres.categorie", "valeurs": ["Alpha"]}],
            },
            r"autres|categorie|reli[ée]",
            True,
            id="filtre-table-non-reliee",
        ),
        pytest.param(
            {"metrique": "stock_total", "dimensions": ["entrepot"]},
            r"semi|date|additiv",
            True,
            id="semi-additive-sans-date",
        ),
        pytest.param(
            {"metrique": "stock_total"},
            r"semi|date|additiv",
            True,
            id="semi-additive-sans-dimension",
        ),
        pytest.param(
            {"metrique": "somme_taux", "dimensions": ["entrepot"]},
            r"non.additiv|taux_rupture|somme",
            True,
            id="somme-colonne-non-additive",
        ),
        pytest.param(
            {"metrique": "ca_net", "periode": "semaine prochaine"},
            r"p[ée]riode|reconn",
            True,
            id="periode-inconnue",
        ),
        pytest.param(
            {"metrique": "ca_net", "periode": "2020"},
            r"hors|donn[ée]es|2020",
            True,
            id="periode-hors-donnees",
        ),
        pytest.param(
            {"metrique": "ca_net", "comparaison": "precedente"},
            r"p[ée]riode|comparaison",
            False,
            id="comparaison-sans-periode",
        ),
        pytest.param(
            {"metrique": "ca_net", "periode": "2025-07", "comparaison": "annee_precedente"},
            r"r[ée]f[ée]rence|hors|donn[ée]es",
            True,
            id="comparaison-reference-hors-donnees",
        ),
        pytest.param(
            {"metrique": "ca_net", "grain": "jour"},
            r"grain|fin|mois",
            True,
            id="grain-plus-fin-jour",
        ),
        pytest.param(
            {"metrique": "ca_net", "grain": "semaine"},
            r"grain|fin|mois",
            True,
            id="grain-plus-fin-semaine",
        ),
        pytest.param(
            {"metrique": "ca_net", "grain": "heure"},
            r"grain|heure",
            True,
            id="grain-inconnu",
        ),
        pytest.param(
            {"metrique": "ca_net", "periode": "2026-08", "comparaison": "budget"},
            r"comparaison|budget",
            True,
            id="comparaison-inconnue",
        ),
    ],
)
def test_chaque_refus_de_la_liste_est_rendu_avec_sa_raison_sans_rien_ecrire(
    racine, projet_complet, mesure_active, mesure, motif_raison, propose_sql
):
    # Bug attrapé : un des cas de refus de la spec passe à travers la compilation, écrit un fichier
    # partiel, n'explique pas ce qui manque, ou fuit une valeur sensible.
    raison = _refus_complet(racine, projet_complet, mesure)

    assert re.search(motif_raison, raison, re.IGNORECASE), raison
    if propose_sql:
        assert "sql" in raison.lower(), raison
    for secret in ("nord-secret-50", "est-secret-50", "sud-secret-50", "3100"):
        assert secret not in raison


def test_une_metrique_cassee_est_refusee(racine, projet_complet, mesure_active):
    # Bug attrapé : la compilation relit `metriques.json` brut sans vérifier `etat == "valide"`.
    deposer(
        racine,
        projet_complet,
        "ventes",
        ("id", "date", "ville", "canal", "statut", "magasin_id"),
        [(1, "2026-08-01", "Paris", "web", "livree", 1)],
    )
    assert any(
        m["id"] == "ca_net" and m["etat"] == "cassee"
        for m in metriques.lire(racine, projet_complet)
    )

    raison = _refus_complet(racine, projet_complet, {"metrique": "ca_net", "dimensions": ["ville"]})
    assert re.search(r"ca_net|cass[ée]e", raison, re.IGNORECASE), raison


def test_une_metrique_semi_additive_est_acceptee_avec_sa_colonne_de_date(
    racine, projet_complet, mesure_active
):
    # Garde contre le faux positif : `stock_total` est refusée sans `date`, mais acceptée avec
    # `date` dans `dimensions` (un stock se somme entre entrepôts à date fixée).
    resultat = interroger_mesure(
        racine,
        projet_complet,
        None,
        "stocks-par-date",
        "Stock par date",
        mesure={"metrique": "stock_total", "dimensions": ["date"]},
    )

    assert resultat.ok is True, resultat.texte
    lignes = lire_csv(dossier_de(racine, projet_complet) / "analyses" / "stocks-par-date.csv")
    # 2026-07-01 : 120 + 80 = 200 ; 2026-08-01 : 110 + 90 = 200.
    assert sorted(lignes[1:]) == [["2026-07-01", "200"], ["2026-08-01", "200"]]


def test_une_valeur_de_filtre_absente_rend_les_valeurs_proches_sans_fuite_sensible(
    racine, projet_complet, mesure_active
):
    # Bug attrapé : valeur de filtre inconnue acceptée (renvoyant 0 ligne sans guider), valeurs
    # proches non proposées, ou injection SQL dans une valeur de filtre non bloquée.
    raison = _refus_complet(
        racine,
        projet_complet,
        {"metrique": "ca_net", "filtres": [{"colonne": "ville", "valeurs": ["Marseile"]}]},
    )
    assert "Marseile" in raison
    assert "Marseille" in raison

    # Injection SQL dans une valeur de filtre : absente de l'index, refusée avant exécution.
    raison_injection = _refus_complet(
        racine,
        projet_complet,
        {"metrique": "ca_net", "filtres": [{"colonne": "canal", "valeurs": ["web' OR '1'='1"]}]},
    )
    assert raison_injection

    # Valeur proche d'une cellule sensible : jamais proposée.
    raison_sensible = _refus_complet(
        racine,
        projet_complet,
        {"metrique": "ca_net", "filtres": [{"colonne": "ville", "valeurs": ["nord-secret-5"]}]},
    )
    assert "nord-secret-50" not in raison_sensible


# --- 9. Chemin d'`interroger` : verrou, masquage, contrôles, méta, rejeu et exclusion -----------


class _RapportVerrou:
    def __init__(self) -> None:
        self.violations: list[str] = []
        self.sous_verrou: int = 0


class _ConnexionObservee:
    """Enveloppe de connexion DuckDB : refuse toute exécution de la requête compilée tant que
    `enable_external_access` est ouvert ou `lock_configuration` faux."""

    def __init__(self, con: Any, rapport: _RapportVerrou) -> None:
        self._con = con
        self._rapport = rapport

    def __getattr__(self, nom: str) -> Any:
        return getattr(self._con, nom)

    def _verifier(self, requete: Any) -> None:
        sql = str(getattr(requete, "query", requete))
        if "montant_ht" not in sql or "json_serialize_sql" in sql:
            return
        ouvert, verrouille = self._con.execute(
            "SELECT current_setting('enable_external_access'), "
            "current_setting('lock_configuration')"
        ).fetchone()
        if ouvert or not verrouille:
            self._rapport.violations.append(sql[:80])
            raise duckdb.IOException("espion : exécution hors verrou")
        self._rapport.sous_verrou += 1

    def execute(self, requete: Any, *args: Any, **kwargs: Any) -> Any:
        self._verifier(requete)
        return self._con.execute(requete, *args, **kwargs)

    def sql(self, requete: Any, *args: Any, **kwargs: Any) -> Any:
        self._verifier(requete)
        return self._con.sql(requete, *args, **kwargs)


def test_le_sql_compile_n_est_execute_que_sur_une_connexion_verrouillee(
    racine, projet_complet, mesure_active, monkeypatch
):
    # Bug attrapé : le SQL compilé prend un raccourci hors de `_verrouiller` (ou sur la connexion
    # par défaut de DuckDB).
    rapport = _RapportVerrou()
    reel = duckdb.connect

    def connect(*args: Any, **kwargs: Any) -> _ConnexionObservee:
        return _ConnexionObservee(reel(*args, **kwargs), rapport)

    monkeypatch.setattr(duckdb, "connect", connect)

    resultat = interroger_mesure(
        racine,
        projet_complet,
        None,
        "verrou-50",
        "CA par ville",
        mesure={"metrique": "ca_net", "dimensions": ["ville"]},
    )

    assert resultat.ok is True, resultat.texte
    assert rapport.violations == []
    assert rapport.sous_verrou >= 1


def test_le_sql_compile_passe_par_le_masquage_par_la_valeur(racine, mesure_active):
    # Bug attrapé : la voie compilée court-circuite le masquage des valeurs sensibles de la spec 08
    # (une valeur sensible recopiée dans une colonne non sensible partirait en clair au modèle).
    id_projet = projets.creer_projet(racine, "Masquage 50")["id"]
    deposer(
        racine,
        id_projet,
        "clients",
        ("id", "secret_client"),
        [(1, "VALEUR-SECRETE-50"), (2, "AUTRE-SECRET-50")],
    )
    definir_colonne(racine, id_projet, "clients", "secret_client", role="dimension", sensible=True)
    deposer(
        racine,
        id_projet,
        "ventes",
        ("ville", "ca"),
        [("VALEUR-SECRETE-50", 100), ("Paris", 200)],
    )
    definir_colonne(racine, id_projet, "ventes", "ville", role="dimension")
    metriques.definir(
        racine,
        id_projet,
        [{**CA_NET, "id": "ca", "table": "ventes", "expression": "sum(ca)", "filtre": ""}],
    )

    resultat = interroger_mesure(
        racine,
        id_projet,
        None,
        "masque-50",
        "CA par ville",
        mesure={"metrique": "ca", "dimensions": ["ville"]},
    )

    assert resultat.ok is True, resultat.texte
    assert "VALEUR-SECRETE-50" not in resultat.texte
    assert "•••" in resultat.texte


def test_le_sql_compile_passe_par_les_controles_de_la_spec_28(
    racine, projet_complet, mesure_active
):
    # Bug attrapé : les contrôles de justesse (specs 28 et 38) sautés sur une mesure compilée
    # (`avg` groupé sans `count` sur des groupes de 1 à 2 lignes en juillet 2026 doit lever
    # `EFFECTIF_ABSENT` ou `MOYENNE_SANS_EFFECTIF`, et renseigner `choix`).
    resultat = interroger_mesure(
        racine,
        projet_complet,
        None,
        "panier-ville",
        "Panier moyen par ville en juillet 2026",
        mesure={"metrique": "panier_moyen", "dimensions": ["ville"], "periode": "2026-07"},
    )

    assert resultat.ok is True, resultat.texte
    meta = json.loads(
        (dossier_de(racine, projet_complet) / "analyses" / "panier-ville.json").read_text(
            encoding="utf-8"
        )
    )
    codes = {a["code"] for a in meta.get("avertissements") or []}
    assert codes & {"MOYENNE_SANS_EFFECTIF", "EFFECTIF_ABSENT"}, meta.get("avertissements")
    assert meta.get("choix", {}).get("tables") == ["ventes"]
    assert "À vérifier :" in resultat.texte


def test_la_meta_garde_sql_mesure_empreinte_de_la_metrique_et_metriques(
    racine, projet_complet, mesure_active
):
    # Bug attrapé : la méta oublie `mesure`, `empreinte_metrique` ou `metriques`, ou l'empreinte
    # ne change pas quand la définition de la métrique change.
    demande = {"metrique": "ca_net", "dimensions": ["ville"]}
    res_1 = interroger_mesure(
        racine, projet_complet, None, "meta-1", "CA net par ville", mesure=demande
    )
    assert res_1.ok is True, res_1.texte
    meta_1 = json.loads(
        (dossier_de(racine, projet_complet) / "analyses" / "meta-1.json").read_text(
            encoding="utf-8"
        )
    )

    assert isinstance(meta_1.get("sql"), str) and "select" in meta_1["sql"].lower()
    assert meta_1.get("mesure") == demande
    assert isinstance(meta_1.get("empreinte_metrique"), str) and meta_1["empreinte_metrique"]
    assert meta_1.get("metriques") == ["ca_net"]

    # Modifier la définition de la métrique change `empreinte_metrique`.
    ca_net_v2 = {**CA_NET, "expression": "sum(montant_ht) + 0"}
    metriques.definir(racine, projet_complet, [ca_net_v2, PANIER_MOYEN, STOCK_TOTAL, SOMME_TAUX])
    res_2 = interroger_mesure(racine, projet_complet, None, "meta-2", "CA net v2", mesure=demande)
    assert res_2.ok is True, res_2.texte
    meta_2 = json.loads(
        (dossier_de(racine, projet_complet) / "analyses" / "meta-2.json").read_text(
            encoding="utf-8"
        )
    )
    assert meta_2["empreinte_metrique"] != meta_1["empreinte_metrique"]


def test_le_sql_compile_se_rejoue_apres_redepot(racine, projet_complet, mesure_active):
    # Bug attrapé : le SQL enregistré dans la méta n'est pas autonome ou ne se relance pas via
    # `requetes.interroger` après un redépôt.
    res = interroger_mesure(
        racine,
        projet_complet,
        None,
        "rejeu-sql",
        "CA net par ville",
        mesure={"metrique": "ca_net", "dimensions": ["ville"]},
    )
    assert res.ok is True, res.texte
    meta = json.loads(
        (dossier_de(racine, projet_complet) / "analyses" / "rejeu-sql.json").read_text(
            encoding="utf-8"
        )
    )

    # Redépôt avec Paris +1000 sur la première ligne.
    modifiees = [
        (r[0], r[1], r[2], r[3], r[4], r[5], r[6] + 1000 if r[0] == 1 else r[6], r[7], r[8])
        for r in VENTES_LIGNES
    ]
    deposer(racine, projet_complet, "ventes", VENTES_ENTETE, modifiees)

    rejoue = requetes.interroger(
        racine, projet_complet, meta["sql"], "rejeu-sql", meta["description"]
    )
    assert rejoue.ok is True, rejoue.texte
    _, par_ville = _par_cle(dossier_de(racine, projet_complet) / "analyses" / "rejeu-sql.csv")
    assert float(par_ville["Paris"]["ca_net"]) == 1900.0


def test_un_support_bati_sur_une_mesure_compilee_se_rejoue_par_la_spec_14(
    racine, projet_complet, mesure_active
):
    # Bug attrapé : une analyse compilée casse la recette de rejeu (spec 14) lors de `rejouer`.
    res = interroger_mesure(
        racine,
        projet_complet,
        None,
        "ca-ville",
        "CA net par ville",
        mesure={"metrique": "ca_net", "dimensions": ["ville"]},
    )
    assert res.ok is True, res.texte

    demande = {
        "titre": "Bilan mesure compilée",
        "sous_titre": "Toutes périodes",
        "sections": [
            {
                "titre": "Ventes",
                "diapositives": [
                    {
                        "analyse": "ca-ville",
                        "titre": "Paris mène le CA net",
                        "sous_titre": "CA net en k€",
                        "polarite": "HIGHER_IS_BETTER",
                        "commentaire": "Paris reste en tête.",
                    }
                ],
            }
        ],
        "conclusion": ["Poursuivre la dynamique"],
    }
    publie = supports.composer(racine, projet_complet, demande)
    assert publie.ok is True, publie.texte
    assert publie.fiche is not None
    support = publie.fiche["support"]

    auto = automatisations.creer(
        racine, projet_complet, support, version=1, titre="Bilan mensuel compilé"
    )
    modifiees = [
        (r[0], r[1], r[2], r[3], r[4], r[5], r[6] + 100 if r[0] == 1 else r[6], r[7], r[8])
        for r in VENTES_LIGNES
    ]
    deposer(racine, projet_complet, "ventes", VENTES_ENTETE, modifiees)

    rejeu = automatisations.rejouer(racine, projet_complet, auto["id"])
    assert rejeu["etat"] == "publie", rejeu
    assert rejeu["fiche"]["version"] == 2


def test_sql_et_mesure_ensemble_sont_refuses_et_sql_seul_marche_comme_avant(
    racine, projet_complet, mesure_active
):
    # Bug attrapé : `sql` l'emporte en silence sur `mesure` (ou l'inverse) quand les deux sont
    # passés, ou la signature modifiée casse un appel `sql` seul.
    ensemble = interroger_mesure(
        racine,
        projet_complet,
        "SELECT 1 AS a",
        "les-deux",
        "Deux formes",
        mesure={"metrique": "ca_net"},
    )
    aucun = interroger_mesure(racine, projet_complet, None, "aucun", "Rien", mesure=None)

    assert ensemble.ok is False
    assert "sql" in ensemble.texte.lower() and "mesure" in ensemble.texte.lower()
    assert aucun.ok is False
    assert fichiers_analyses(racine, projet_complet) == []

    seul = requetes.interroger(
        racine,
        projet_complet,
        "SELECT ville, sum(montant_ht) AS ca FROM ventes WHERE statut = 'livree' GROUP BY ville",
        "sql-seul",
        "SQL libre",
    )
    assert seul.ok is True, seul.texte
    meta = json.loads(
        (dossier_de(racine, projet_complet) / "analyses" / "sql-seul.json").read_text(
            encoding="utf-8"
        )
    )
    assert "mesure" not in meta


def test_l_agent_avec_faux_modele_peut_appeler_interroger_par_mesure(
    racine, projet_complet, mesure_active, faux_modele, appel_outil, reponse
):
    # Bug attrapé : l'enveloppe `@tool` de `tools.py` exige encore `sql` obligatoire ou ne relaie
    # pas `mesure` à `requetes.interroger`.
    modele = faux_modele(
        appel_outil(
            "interroger",
            {
                "mesure": {"metrique": "ca_net", "dimensions": ["ville"]},
                "id": "ca-compile",
                "description": "CA net par ville",
            },
        ),
        reponse("Paris mène avec 900 k€."),
    )

    resultat = build_agent(modele, racine=racine).invoke(
        {"messages": [{"role": "user", "content": "CA net par ville ?"}], "projet": projet_complet}
    )

    assert any(
        "Paris,900" in texte_msg(m)
        for m in resultat["messages"]
        if not isinstance(m, SystemMessage)
    )
    assert (dossier_de(racine, projet_complet) / "analyses" / "ca-compile.csv").is_file()
