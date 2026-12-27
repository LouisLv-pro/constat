"""Evals de la spec 78 (gabarits narratifs) : `pnpm evals constat`.

1. Vrai modèle. Seuil : 4 exemples sur 5. Projet d'exemple neuf (`creer_exemple` : date, ville,
   canal, CA, marge), trois questions d'analyse, puis « Prépare un support de synthèse des
   ventes ». Le support publié, lu par `lire_support`, doit commencer par une `synthese` : la
   première diapositive après la couverture et le sommaire.
2. Vrai Jev, protocole de la spec 56 (`test_composition.py`). Seuil : 8 sur 10. Dix diapositives
   annotées à la main (titre, position, `cle`, types des colonnes, lignes, gabarits valides) ;
   en mode `actif`, le gabarit publié est celui de Jev si sa confiance atteint
   `SEUIL_JEV_GABARIT`, sinon `preuve`. Six attendus sur dix ne sont pas `preuve` : la règle
   seule fait 4 sur 10. Sans `TYPESAFE_API_KEY`, l'eval est sautée ; une panne compte comme un
   raté.

Un échec isolé se relance une fois.
"""

import importlib.util
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from langchain_core.runnables import RunnableConfig
from langchain_typesafe import TypeSafeClassifier
from langgraph.checkpoint.memory import InMemorySaver

from constat import config, decisions, sens, supports
from constat.graph import make_graph
from constat.projets import creer_exemple

# L'enregistreur de la spec 56, lu dans son fichier (pytest importe les evals sans paquet).
_spec = importlib.util.spec_from_file_location(
    "exemples_composition", Path(__file__).with_name("test_composition.py")
)
assert _spec is not None and _spec.loader is not None
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
Enregistreur = _module.Enregistreur

SEUIL_SYNTHESE = 4
SEUIL_JEV = 8
DEMANDE_SYNTHESE = "Prépare un support de synthèse des ventes."
ANALYSES: list[tuple[str, str, str]] = [
    (
        "Quel est le CA par ville ?",
        "Comment évolue le CA mois par mois ?",
        "Quelle est la marge par canal ?",
    ),
    (
        "Quel canal pèse le plus dans le CA ?",
        "Quelle ville a la meilleure marge ?",
        "Comment évolue la marge mois par mois ?",
    ),
    (
        "Quel est le CA total de 2024 ?",
        "Comment se répartit le CA entre les villes ?",
        "Le web progresse-t-il plus vite que le magasin ?",
    ),
    (
        "Comment évolue le CA d'une année sur l'autre ?",
        "Quelle est la marge par ville ?",
        "Quel est le CA par canal ?",
    ),
    (
        "Quel est le taux de marge par canal ?",
        "Quelle ville progresse le plus ?",
        "Quel est le CA par mois ?",
    ),
]
pytestmark = pytest.mark.langsmith

# Gabarits valides d'une diapositive sans `gabarit` (contrats de la spec) : `preuve` et un autre.
HEROS = ["preuve", "chiffre_heros"]  # une analyse, une période (ou une ligne) et une mesure
COMPARAISON = ["preuve", "comparaison"]  # deux analyses de même unité
RECOMMANDATION = ["preuve", "recommandation"]  # une analyse, autant de points que d'encadrés
PERIODE = [{"type": "date"}, {"type": "nombre"}]
CATEGORIES = [{"type": "texte"}, {"type": "nombre"}]

# (titre, position, total, cle, colonnes (types seuls), lignes, options, attendu)
EXEMPLES: list[tuple[str, int, int, bool, list[dict[str, str]], int, list[str], str]] = [
    ("Le CA du mois atteint 412 k€", 1, 5, True, PERIODE, 12, HEROS, "chiffre_heros"),
    (
        "Le panier moyen s'établit à 38 €",
        2,
        6,
        True,
        [{"type": "nombre"}],
        1,
        HEROS,
        "chiffre_heros",
    ),
    (
        "Les clients actifs passent la barre des 2 000",
        1,
        4,
        True,
        PERIODE,
        12,
        HEROS,
        "chiffre_heros",
    ),
    ("Mars est le meilleur mois du trimestre", 3, 5, False, PERIODE, 3, HEROS, "preuve"),
    (
        "Les commandes suivent la saisonnalité de l'an dernier",
        4,
        6,
        False,
        PERIODE,
        24,
        HEROS,
        "preuve",
    ),
    (
        "Le web et le magasin, côte à côte sur la même échelle",
        2,
        5,
        False,
        CATEGORIES + CATEGORIES,
        12,
        COMPARAISON,
        "comparaison",
    ),
    (
        "Cette année face à l'an dernier, ville par ville",
        3,
        5,
        False,
        CATEGORIES + CATEGORIES,
        8,
        COMPARAISON,
        "comparaison",
    ),
    (
        "Deux actions pour relancer le canal magasin",
        5,
        5,
        False,
        CATEGORIES,
        4,
        RECOMMANDATION,
        "recommandation",
    ),
    ("La marge recule sur l'entrée de gamme", 2, 4, False, CATEGORIES, 6, RECOMMANDATION, "preuve"),
    (
        "Les villes du Sud tirent la croissance",
        2,
        5,
        False,
        CATEGORIES + CATEGORIES,
        10,
        COMPARAISON,
        "preuve",
    ),
]


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def derniere_version(racine: Path, projet: str) -> tuple[str, int] | None:
    """`(support, version)` de la dernière version publiée, tous supports confondus."""
    versions = list((racine / "projets" / projet / "supports").glob("*/v*/support.json"))
    if not versions:
        return None
    dossier = max(versions, key=lambda chemin: chemin.stat().st_mtime).parent
    return dossier.parent.name, int(dossier.name.removeprefix("v"))


def gabarits_lus(racine: Path, projet: str, support: str, version: int) -> list[str]:
    lu: dict[str, Any] = supports.lire_support(racine, projet, support, version)["support"]
    return [str(d.get("gabarit")) for d in lu.get("diapositives") or []]


def commence_par_une_synthese(gabarits: list[str]) -> bool:
    contenu = [g for g in gabarits if g not in ("couverture", "sommaire")]
    return bool(contenu) and contenu[0] == "synthese"


def test_un_support_de_synthese_apres_trois_analyses_commence_par_une_synthese(
    racine: Path, trajectoire: Callable[[Any], str]
):
    graphe = make_graph()
    if graphe.checkpointer is None:
        graphe.checkpointer = InMemorySaver()
    rates = []
    for i, questions in enumerate(ANALYSES):
        projet = creer_exemple(racine)["id"]
        cfg: RunnableConfig = {"configurable": {"thread_id": f"synthese-{i}"}}
        for texte in (*questions, DEMANDE_SYNTHESE):
            entree = {"messages": [{"role": "user", "content": texte}], "projet": projet}
            graphe.invoke(entree, cfg)
        publiee = derniere_version(racine, projet)
        fil = trajectoire(graphe.get_state(cfg).values.get("messages") or [])
        if publiee is None:
            rates.append(f"{questions[0]!r}… : aucun support publié\n{fil}")
            continue
        gabarits = gabarits_lus(racine, projet, *publiee)
        if not commence_par_une_synthese(gabarits):
            rates.append(f"{questions[0]!r}… : gabarits lus {gabarits}\n{fil}")
    reussis = len(ANALYSES) - len(rates)
    print(f"synthèse d'abord : {reussis}/5")
    assert reussis >= SEUIL_SYNTHESE, (
        f"{reussis}/5 (seuil {SEUIL_SYNTHESE}) ; ratés :\n" + "\n".join(rates)
    )


def test_jev_actif_publie_le_gabarit_attendu_pour_8_diapositives_sur_10():
    if not os.environ.get("TYPESAFE_API_KEY"):
        pytest.skip("TYPESAFE_API_KEY absente : Jev ne peut pas être interrogé.")
    assert len(EXEMPLES) == 10
    assert sum(attendu != "preuve" for *_, attendu in EXEMPLES) >= 5
    classifieur = Enregistreur(TypeSafeClassifier(model=config.MODELE_DECISION))
    rates: list[str] = []
    regle = 0
    for rang, (titre, position, total, cle, colonnes, lignes, options, attendu) in enumerate(
        EXEMPLES
    ):
        assert attendu in options
        entree = {
            "chemin": f"sections[0].diapositives[{rang}]",
            "options": options,
            "titre": sens.sans_nombres(titre),
            "position": position,
            "total": total,
            "cle": cle,
            "colonnes": colonnes,
            "lignes": lignes,
        }
        erreurs = len(classifieur.erreurs)
        _, reponses = decisions.choisir_compositions_et_gabarits(classifieur, [], [entree])
        regle += attendu == "preuve"
        if len(classifieur.erreurs) > erreurs:
            rates.append(f"{titre!r} : classifieur en panne ({classifieur.erreurs[-1]})")
            continue
        if 0 not in reponses:
            rates.append(f"{titre!r} : aucune réponse lisible")
            continue
        choix, confiance = reponses[0]
        publie = choix if confiance >= config.SEUIL_JEV_GABARIT else "preuve"
        if publie != attendu:
            rates.append(
                f"{titre!r} : Jev {choix} ({confiance:.2f}), publié {publie}, attendu {attendu}"
            )
    reussis = len(EXEMPLES) - len(rates)
    print(f"gabarit, Jev actif : {reussis}/10 ; règle seule (preuve) : {regle}/10")
    assert reussis >= SEUIL_JEV, f"{reussis}/10 (seuil {SEUIL_JEV}) ; ratés :\n" + "\n".join(rates)
