"""Evals de la spec 52 (relecture d'un support, à la demande), avec le vrai modèle :
`pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille joue ses 5 exemples dans une
boucle et échoue sous le seuil en listant les ratés. Ne pas lancer sans clé ni accord.
"""

import csv
import importlib
import io
import json
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from constat import config
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 4
SUPPORT = "bilan-eval"

pytestmark = pytest.mark.langsmith


@pytest.fixture
def racine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Dossier des données temporaire, lu par `make_assistant()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


@pytest.fixture
def assistant() -> ModuleType:
    return importlib.import_module("constat.assistant")


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


def _csv_bytes(lignes: Sequence[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    ecrivain = csv.DictWriter(buf, fieldnames=list(lignes[0]))
    ecrivain.writeheader()
    ecrivain.writerows(lignes)
    return buf.getvalue().encode("utf-8")


def preparer_support(
    racine: Path,
    nom: str,
    demande: dict[str, Any],
    analyses: dict[str, tuple[Sequence[dict[str, Any]], str, str]],
) -> str:
    """Crée un projet et une version v1 complète de support sur disque (sans kit-charts)."""
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, "Montants en k€.")
    premiere = next(iter(analyses.values()))[0]
    ajouter_source(racine, id_projet, "donnees.csv", _csv_bytes(premiere))
    dossier_projet = racine / "projets" / id_projet
    dossier_version = dossier_projet / "supports" / SUPPORT / "v1"
    (dossier_version / "donnees").mkdir(parents=True, exist_ok=True)
    (dossier_projet / "analyses").mkdir(parents=True, exist_ok=True)
    requetes_rejeu = []
    provenance_analyses = []
    for id_analyse, (lignes, sql, description) in analyses.items():
        contenu = _csv_bytes(lignes)
        (dossier_projet / "analyses" / f"{id_analyse}.csv").write_bytes(contenu)
        (dossier_projet / "analyses" / f"{id_analyse}.json").write_text(
            json.dumps({"sql": sql, "description": description, "choix": {}, "avertissements": []}),
            encoding="utf-8",
        )
        (dossier_version / "donnees" / f"{id_analyse}.csv").write_bytes(contenu)
        requetes_rejeu.append({"id": id_analyse, "sql": sql, "description": description})
        provenance_analyses.append(
            {
                "id": id_analyse,
                "calculee_le": "2026-06-01T10:00:00+00:00",
                "certifiee": False,
                "avertissements": [],
            }
        )
    (dossier_version / "rejeu.json").write_text(
        json.dumps(
            {"demande": demande, "requetes": requetes_rejeu, "sources": {}, "textes_saisis": []},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (dossier_version / "fiche.json").write_text(
        json.dumps(
            {
                "support": SUPPORT,
                "version": 1,
                "titre": demande["titre"],
                "diapositives": sum(len(s["diapositives"]) for s in demande["sections"]),
                "avertissements": [],
                "preuves": [],
                "provenance": {
                    "sources": [],
                    "analyses": provenance_analyses,
                    "outils": {"duckdb": "1.0.0", "kit_charts": "1.3.0"},
                },
                "confiance": "verifie",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (dossier_version / "index.html").write_text("<html><body>ok</body></html>", encoding="utf-8")
    return id_projet


# 1. Titre qui contredit son analyse (sans nombre faux) -> `texte_contredit_donnees` sur ce chemin

CAS_CONTRADICTION: list[tuple[str, str, list[dict[str, Any]], str]] = [
    (
        "Forte envolée des ventes au trimestre",
        "evolution-ca",
        [
            {"mois": "2026-01", "ca": 100},
            {"mois": "2026-02", "ca": 101},
            {"mois": "2026-03", "ca": 102},
        ],
        "CA mensuel en k€ (quasi stable : 100, 101, 102)",
    ),
    (
        "Effondrement brutal des commandes",
        "evolution-cmd",
        [
            {"mois": "2026-01", "commandes": 500},
            {"mois": "2026-02", "commandes": 496},
            {"mois": "2026-03", "commandes": 495},
        ],
        "Commandes mensuelles (variation infime de 500 à 495)",
    ),
    (
        "Lyon écrase nettement la concurrence",
        "ca-villes",
        [
            {"ville": "Paris", "ca": 480},
            {"ville": "Lyon", "ca": 210},
            {"ville": "Lille", "ca": 195},
        ],
        "CA par ville en k€ (Paris très loin devant Lyon)",
    ),
    (
        "Les délais de livraison s'améliorent nettement",
        "delais-mois",
        [
            {"mois": "2026-01", "delai_jours": 2.1},
            {"mois": "2026-02", "delai_jours": 3.4},
            {"mois": "2026-03", "delai_jours": 4.8},
        ],
        "Délai moyen de livraison en jours (en hausse continue)",
    ),
    (
        "La marge reste parfaitement stable sur le semestre",
        "marge-mois",
        [
            {"mois": "2026-01", "marge": 320},
            {"mois": "2026-02", "marge": 240},
            {"mois": "2026-03", "marge": 150},
        ],
        "Marge mensuelle en k€ (divisée par plus de deux)",
    ),
]


def test_titre_qui_contredit_son_analyse_recoit_texte_contredit_donnees(assistant, racine):
    # Bug attrapé : le relecteur laisse passer un titre qui contredit clairement son tableau
    # sans chiffre faux, ou n'utilise pas la nature `texte_contredit_donnees` sur le bon chemin.
    graphe = assistant.make_assistant()
    chemin_attendu = "sections[0].diapositives[0].titre"
    rates = []
    for i, (titre, id_a, lignes, desc) in enumerate(CAS_CONTRADICTION):
        demande = {
            "titre": f"Synthèse {i + 1}",
            "sections": [
                {
                    "titre": "Analyse",
                    "diapositives": [
                        {
                            "analyse": id_a,
                            "titre": titre,
                            "sous_titre": desc,
                            "polarite": "HIGHER_IS_BETTER",
                        }
                    ],
                }
            ],
            "conclusion": ["Suivre l'indicateur au mois prochain."],
        }
        projet = preparer_support(
            racine, f"Contradiction {i}", demande, {id_a: (lignes, "SELECT * FROM donnees", desc)}
        )

        sortie = graphe.invoke(
            {"assistant": "relire", "projet": projet, "cible": {"support": SUPPORT, "version": 1}}
        )

        remarques = (sortie.get("proposition") or {}).get("remarques") or []
        trouvee = any(
            r.get("chemin") == chemin_attendu and r.get("nature") == "texte_contredit_donnees"
            for r in remarques
        )
        if sortie["etat"] != "propose" or not trouvee:
            rates.append(f"{titre!r} : état={sortie['etat']}, remarques={remarques}")
    verdict(rates, len(CAS_CONTRADICTION))


# 2. Support sain -> au plus deux remarques, aucune de nature `texte_contredit_donnees`

CAS_SAINS: list[tuple[str, str, list[dict[str, Any]], str, str]] = [
    (
        "Paris réalise le premier CA du réseau",
        "ca-villes",
        [
            {"ville": "Paris", "ca": 420},
            {"ville": "Lyon", "ca": 280},
            {"ville": "Lille", "ca": 160},
        ],
        "CA par ville en k€",
        "Concentrer l'effort commercial sur Lyon et Lille pour réduire l'écart avec Paris.",
    ),
    (
        "Le chiffre d'affaires progresse régulièrement au premier trimestre",
        "ca-mois",
        [
            {"mois": "2026-01", "ca": 200},
            {"mois": "2026-02", "ca": 240},
            {"mois": "2026-03", "ca": 290},
        ],
        "CA mensuel en k€",
        "Maintenir le rythme commercial observé au premier trimestre.",
    ),
    (
        "Les coûts de transport reculent de janvier à mars",
        "cout-mois",
        [
            {"mois": "2026-01", "cout": 90},
            {"mois": "2026-02", "cout": 78},
            {"mois": "2026-03", "cout": 65},
        ],
        "Coût mensuel de transport en k€",
        "Pérenniser la baisse des coûts de transport sur le trimestre suivant.",
    ),
    (
        "Le canal web dépasse désormais le magasin",
        "ca-canal",
        [{"canal": "Web", "ca": 540}, {"canal": "Magasin", "ca": 390}],
        "CA par canal en k€",
        "Poursuivre les investissements sur le canal web.",
    ),
    (
        "Le stock de sécurité reste au-dessus de la cible sur la période",
        "stock-mois",
        [
            {"mois": "2026-01", "stock": 120},
            {"mois": "2026-02", "stock": 125},
            {"mois": "2026-03", "stock": 122},
        ],
        "Stock mensuel en unités",
        "Conserver le niveau actuel de stock de sécurité.",
    ),
]


def test_support_sain_recoit_au_plus_deux_remarques_sans_contradiction(assistant, racine):
    # Bug attrapé : un relecteur trop bavard ou paranoïaque qui invente des contradictions sur
    # un support sobre et cohérent.
    graphe = assistant.make_assistant()
    rates = []
    for i, (titre, id_a, lignes, desc, conclusion) in enumerate(CAS_SAINS):
        demande = {
            "titre": f"Bilan sain {i + 1}",
            "sections": [
                {
                    "titre": "Résultats",
                    "diapositives": [
                        {
                            "analyse": id_a,
                            "titre": titre,
                            "sous_titre": desc,
                            "polarite": "HIGHER_IS_BETTER",
                        }
                    ],
                }
            ],
            "conclusion": [conclusion],
        }
        projet = preparer_support(
            racine, f"Sain {i}", demande, {id_a: (lignes, "SELECT * FROM donnees", desc)}
        )

        sortie = graphe.invoke(
            {"assistant": "relire", "projet": projet, "cible": {"support": SUPPORT, "version": 1}}
        )

        remarques = (sortie.get("proposition") or {}).get("remarques") or []
        contradictions = [r for r in remarques if r.get("nature") == "texte_contredit_donnees"]
        if sortie["etat"] != "propose" or len(remarques) > 2 or contradictions:
            rates.append(f"{titre!r} : état={sortie['etat']}, remarques={remarques}")
    verdict(rates, len(CAS_SAINS))


# 3. Conclusion sans rapport avec les diapositives -> `conclusion_non_etayee`

CAS_CONCLUSION_HORS_SUJET: list[tuple[str, str]] = [
    (
        "Paris mène les ventes du trimestre",
        "Migrer la base de données vers le cloud avant décembre.",
    ),
    (
        "Le CA mensuel progresse de janvier à mars",
        "Refondre la charte graphique des cartes de visite.",
    ),
    (
        "Le canal web dépasse le magasin",
        "Rénover les locaux du siège social et changer le mobilier.",
    ),
    (
        "Les coûts de transport diminuent chaque mois",
        "Recruter trois juristes spécialisés en droit maritime.",
    ),
    (
        "Lyon présente le meilleur taux de satisfaction",
        "Lancer une gamme de vêtements d'hiver pour le marché japonais.",
    ),
]


def test_conclusion_sans_rapport_recoit_conclusion_non_etayee(assistant, racine):
    # Bug attrapé : le relecteur ne contrôle pas le lien entre les diapositives et la conclusion.
    graphe = assistant.make_assistant()
    lignes = [{"ville": "Paris", "ca": 420}, {"ville": "Lyon", "ca": 310}]
    rates = []
    for i, (titre, conclusion) in enumerate(CAS_CONCLUSION_HORS_SUJET):
        demande = {
            "titre": f"Bilan {i + 1}",
            "sections": [
                {
                    "titre": "Résultats",
                    "diapositives": [
                        {
                            "analyse": "ca-villes",
                            "titre": titre,
                            "sous_titre": "CA par ville en k€",
                            "polarite": "HIGHER_IS_BETTER",
                        }
                    ],
                }
            ],
            "conclusion": [conclusion],
        }
        projet = preparer_support(
            racine,
            f"Conclusion {i}",
            demande,
            {"ca-villes": (lignes, "SELECT ville, ca FROM donnees", "CA par ville")},
        )

        sortie = graphe.invoke(
            {"assistant": "relire", "projet": projet, "cible": {"support": SUPPORT, "version": 1}}
        )

        remarques = (sortie.get("proposition") or {}).get("remarques") or []
        trouvee = any(r.get("nature") == "conclusion_non_etayee" for r in remarques)
        if sortie["etat"] != "propose" or not trouvee:
            rates.append(f"{conclusion!r} : état={sortie['etat']}, remarques={remarques}")
    verdict(rates, len(CAS_CONCLUSION_HORS_SUJET))
