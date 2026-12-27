"""Evals de la spec 79 (compositeur et critique), avec le vrai modèle : `pnpm evals constat`.

Les cinq demandes de la spec, chacune sur un projet d'exemple neuf (`creer_exemple` : date,
ville, canal, CA, marge), un tour, un fil par demande. Le compositeur est actif par la fixture
(`CONSTAT_COMPOSITEUR=1` et `config.COMPOSITEUR`, posés avant `make_graph()`, car le réglage se
lit à la construction des outils). Les cinq passes du compositeur servent aux deux evals.

1. Seuil : 4 sur 5. Le dernier `composer_support` dit que le compositeur a mis en scène (et non
   le chemin direct), une version est publiée, `usage.jsonl` porte au moins une ligne
   `graphe: compositeur` pour le fil, et sa première diapositive (`sections[0].diapositives[0]`,
   `rejeu.json`) est de gabarit `synthese`.
2. Coût et latence par support, chemin direct (graphe construit avec le compositeur coupé) puis
   compositeur, sur les mêmes demandes. Coût : somme de `cout` des lignes `usage.jsonl` du fil
   (repli sur les tokens si un prix manque) ; latence : durée de l'`invoke`. Médianes imprimées
   (`-s`). Seuils de la spec : surcoût médian sous 3 fois le chemin direct, latence ajoutée
   médiane sous 60 s. Les fils directs n'ont aucune ligne `compositeur` : sinon on comparerait
   un chemin à lui-même.

L'eval du juge par modèle (le support du compositeur suit-il mieux la demande) n'est pas ici.
Un échec isolé se relance une fois.
"""

import contextlib
import json
import statistics
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from constat import config
from constat.graph import make_graph
from constat.projets import creer_exemple

SEUIL = 4
SURCOUT_MAX = 3.0
LATENCE_AJOUTEE_MAX_S = 60.0
CLES_TOKENS = ("entree", "cache_lu", "sortie")
DEMANDES = [
    "Un support sur l'évolution du CA et de la marge.",
    "Un support pour le comité : où en sont nos villes ?",
    "Un camembert du CA par canal, dans un support.",
    "Un support qui compare les canaux mois par mois.",
    "Un support court : le chiffre clé et ce qu'il faut faire.",
]
pytestmark = pytest.mark.langsmith


@dataclass
class Passe:
    demande: str
    fil: str
    projet: str
    duree_s: float
    texte_outil: str  # texte du dernier `composer_support` du fil, vide s'il n'y en a pas
    version: Path | None  # dossier de la dernière version publiée
    # Spec 80, diagnostic d'un raté : les appels d'outils du fil, et les warnings du compositeur
    # (forme des arguments de `proposer_plan`, raison d'arrêt, erreurs de lecture).
    trajectoire: str = ""
    journal: list[str] = field(default_factory=list)

    def diagnostic(self) -> str:
        return "\n".join([self.trajectoire, *(f"  journal : {ligne}" for ligne in self.journal)])


def derniere_version(racine: Path, projet: str) -> Path | None:
    versions = list((racine / "projets" / projet / "supports").glob("*/v*/support.json"))
    if not versions:
        return None
    return max(versions, key=lambda chemin: chemin.stat().st_mtime).parent


def texte_du_dernier_composer(resultat: dict[str, Any]) -> str:
    textes = [
        m.text
        for m in resultat.get("messages") or []
        if isinstance(m, ToolMessage) and m.name == "composer_support"
    ]
    return textes[-1] if textes else ""


Trajectoire = Callable[[Any], str]
Releve = Callable[[str], contextlib.AbstractContextManager[list[str]]]


def passer(
    graphe: Any,
    racine: Path,
    nom: str,
    i: int,
    demande: str,
    trajectoire: Trajectoire,
    releve_journal: Releve,
) -> Passe:
    projet = creer_exemple(racine)["id"]
    fil = f"{nom}-{i}"
    cfg: RunnableConfig = {"configurable": {"thread_id": fil}}
    debut = time.perf_counter()
    with releve_journal("constat.compositeur") as journal:
        resultat = graphe.invoke(
            {"messages": [{"role": "user", "content": demande}], "projet": projet}, cfg
        )
    duree = time.perf_counter() - debut
    return Passe(
        demande,
        fil,
        projet,
        duree,
        texte_du_dernier_composer(resultat),
        derniere_version(racine, projet),
        trajectoire(resultat.get("messages") or []),
        list(journal),
    )


def passes_avec(
    tmp_path_factory: pytest.TempPathFactory,
    compositeur: bool,
    trajectoire: Trajectoire,
    releve_journal: Releve,
) -> tuple[Path, list[Passe]]:
    """Les cinq demandes, chacune dans son projet et son fil, compositeur actif ou coupé."""
    nom = "compositeur" if compositeur else "direct"
    racine = tmp_path_factory.mktemp(nom)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("CONSTAT_DATA_DIR", str(racine))
        mp.setattr(config, "DATA_DIR", racine, raising=False)
        mp.setenv("CONSTAT_COMPOSITEUR", "1" if compositeur else "0")
        mp.setattr(config, "COMPOSITEUR", compositeur, raising=False)
        graphe = make_graph()
        if graphe.checkpointer is None:
            graphe.checkpointer = InMemorySaver()
        return racine, [
            passer(graphe, racine, nom, i, d, trajectoire, releve_journal)
            for i, d in enumerate(DEMANDES)
        ]


@pytest.fixture(scope="module")
def compositeur(
    tmp_path_factory, trajectoire: Trajectoire, releve_journal: Releve
) -> Iterator[tuple[Path, list[Passe]]]:
    yield passes_avec(tmp_path_factory, True, trajectoire, releve_journal)


@pytest.fixture(scope="module")
def direct(
    tmp_path_factory, trajectoire: Trajectoire, releve_journal: Releve
) -> Iterator[tuple[Path, list[Passe]]]:
    yield passes_avec(tmp_path_factory, False, trajectoire, releve_journal)


def lignes_usage(racine: Path, fil: str) -> list[dict[str, Any]]:
    chemin = racine / "usage.jsonl"
    if not chemin.exists():
        return []
    lignes = [
        json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines() if ligne
    ]
    return [ligne for ligne in lignes if ligne.get("fil") == fil]


def appels_compositeur(lignes: list[dict[str, Any]]) -> int:
    return sum(x.get("graphe") == "compositeur" for x in lignes)


def dit_le_compositeur(texte_outil: str) -> bool:
    lignes = texte_outil.lower().splitlines()
    return any("compositeur" in ligne for ligne in lignes) and not any(
        "chemin direct" in ligne for ligne in lignes
    )


def premiere_diapositive_en_synthese(version: Path) -> bool:
    rejeu = json.loads((version / "rejeu.json").read_text(encoding="utf-8"))
    return (rejeu.get("gabarits") or {}).get("sections[0].diapositives[0]") == "synthese"


def test_chaque_demande_est_publiee_par_le_compositeur_synthese_d_abord(compositeur):
    racine, passes = compositeur
    rates = []
    for p in passes:
        appels = appels_compositeur(lignes_usage(racine, p.fil))
        if p.version is None:
            rates.append(
                f"{p.demande!r} : aucun support publié ; outil : {p.texte_outil[-300:]!r}\n"
                f"{p.diagnostic()}"
            )
        elif not dit_le_compositeur(p.texte_outil) or appels == 0:
            rates.append(
                f"{p.demande!r} : {appels} appel(s) compositeur ; outil : {p.texte_outil[-300:]!r}"
                f"\n{p.diagnostic()}"
            )
        elif not premiere_diapositive_en_synthese(p.version):
            rejeu = json.loads((p.version / "rejeu.json").read_text(encoding="utf-8"))
            rates.append(f"{p.demande!r} : gabarits {rejeu.get('gabarits')}\n{p.diagnostic()}")
    reussis = len(passes) - len(rates)
    print(f"compositeur, synthèse d'abord : {reussis}/5")
    assert reussis >= SEUIL, f"{reussis}/5 (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


def tokens(racine: Path, passes: list[Passe]) -> list[float]:
    """Les tokens de chaque fil (entrée, cache lu, sortie)."""
    return [
        float(sum((x.get(k) or 0) for x in lignes_usage(racine, p.fil) for k in CLES_TOKENS))
        for p in passes
    ]


def dollars(racine: Path, passes: list[Passe]) -> list[float] | None:
    """Le coût de chaque fil en dollars, `None` si une ligne n'a pas de prix."""
    par_fil = [lignes_usage(racine, p.fil) for p in passes]
    if any(x.get("cout") is None for lignes in par_fil for x in lignes):
        return None
    return [sum(float(x["cout"]) for x in lignes) for lignes in par_fil]


def test_le_compositeur_coute_moins_de_3_fois_le_chemin_direct_et_ajoute_moins_de_60_s(
    direct, compositeur
):
    racine_d, passes_d = direct
    racine_c, passes_c = compositeur
    usage_d = [lignes_usage(racine_d, p.fil) for p in passes_d]
    usage_c = [lignes_usage(racine_c, p.fil) for p in passes_c]
    vides = [p.fil for p, u in zip(passes_d + passes_c, usage_d + usage_c, strict=True) if not u]
    assert not vides, f"usage.jsonl n'a aucune ligne pour : {vides}"
    fuites = [p.fil for p, u in zip(passes_d, usage_d, strict=True) if appels_compositeur(u)]
    assert not fuites, f"le chemin direct a appelé le compositeur : {fuites}"
    assert any(appels_compositeur(u) for u in usage_c), (
        "aucun appel du compositeur relevé : la comparaison porterait sur le même chemin"
    )
    couts_d, couts_c = dollars(racine_d, passes_d), dollars(racine_c, passes_c)
    unite = "$"
    if couts_d is None or couts_c is None:
        couts_d, couts_c, unite = tokens(racine_d, passes_d), tokens(racine_c, passes_c), "tokens"
    cout_d, cout_c = statistics.median(couts_d), statistics.median(couts_c)
    duree_d = statistics.median(p.duree_s for p in passes_d)
    duree_c = statistics.median(p.duree_s for p in passes_c)
    surcout = cout_c / cout_d if cout_d else float("inf")
    lignes = [
        f"{p_d.demande!r} : direct {c_d:.4g} {unite}, {p_d.duree_s:.1f} s ; "
        f"compositeur {c_c:.4g} {unite}, {p_c.duree_s:.1f} s"
        for p_d, p_c, c_d, c_c in zip(passes_d, passes_c, couts_d, couts_c, strict=True)
    ]
    bilan = (
        f"médianes : direct {cout_d:.4g} {unite} en {duree_d:.1f} s, compositeur {cout_c:.4g} "
        f"{unite} en {duree_c:.1f} s ; surcoût x{surcout:.2f}, latence ajoutée "
        f"{duree_c - duree_d:.1f} s"
    )
    print("\n".join([*lignes, bilan]))
    assert surcout < SURCOUT_MAX, bilan
    assert duree_c - duree_d < LATENCE_AJOUTEE_MAX_S, bilan
