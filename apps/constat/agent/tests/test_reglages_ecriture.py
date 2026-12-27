"""Spec 62, relecture : fichier illisible gardé, `ignores` rafraîchi, choix de `MODEL`."""

import asyncio
import importlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from constat import config, modeles
from constat import reglages as module_reglages
from constat.graphe_projet import build_graphe_projet

CASSE = b"{pas du json"


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[pytest.MonkeyPatch]:
    with monkeypatch.context() as m:
        m.delenv("CONSTAT_MODEL", raising=False)
        m.delenv("CONSTAT_MAX_LOGO_KO", raising=False)
        m.setenv("CONSTAT_DATA_DIR", str(tmp_path))
        importlib.reload(config)
        try:
            yield m
        finally:
            m.undo()
            importlib.reload(config)


def agir(tmp_path: Path, **entree: Any) -> dict[str, Any]:
    return asyncio.run(build_graphe_projet(tmp_path).ainvoke(entree))


def test_un_fichier_illisible_est_copie_avant_d_etre_reecrit_et_n_est_plus_signale(env, tmp_path):
    # Bug attrapé : un `reglages.json` cassé à la main est écrasé sans copie ; l'interface
    # affiche encore « fichier illisible » après la réparation.
    (tmp_path / "reglages.json").write_bytes(CASSE)
    importlib.reload(config)
    assert module_reglages.lire_reglages()["ignores"]

    sortie = agir(tmp_path, action="definir_reglages", valeurs={"MAX_LOGO_KO": 64})

    assert sortie["ok"] is True, sortie
    assert (tmp_path / "reglages.json.illisible").read_bytes() == CASSE
    assert (tmp_path / "reglages.json").read_text(encoding="utf-8").count("MAX_LOGO_KO") == 1
    assert module_reglages.lire_reglages()["ignores"] == []
    assert sortie["resultat"]["ignores"] == []


def test_retablir_sur_un_fichier_illisible_le_copie_aussi(env, tmp_path):
    # Bug attrapé : `retablir_reglage` laisse le fichier cassé en place, signalé à vie.
    (tmp_path / "reglages.json").write_bytes(CASSE)
    importlib.reload(config)

    sortie = agir(tmp_path, action="retablir_reglage", nom="MAX_LOGO_KO")

    assert sortie["ok"] is True, sortie
    assert (tmp_path / "reglages.json.illisible").read_bytes() == CASSE
    assert module_reglages.lire_reglages()["ignores"] == []


def test_la_copie_illisible_precedente_est_remplacee(env, tmp_path):
    # Bug attrapé : la première copie gardée, la plus récente perdue.
    (tmp_path / "reglages.json.illisible").write_bytes(b"ancienne")
    (tmp_path / "reglages.json").write_bytes(CASSE)
    importlib.reload(config)

    agir(tmp_path, action="definir_reglages", valeurs={"MAX_LOGO_KO": 64})

    assert (tmp_path / "reglages.json.illisible").read_bytes() == CASSE


def test_les_choix_de_model_ecartent_un_modele_refuse_par_controler_et_gardent_celui_en_usage(
    env,
):
    # Bug attrapé : un modèle sans appel d'outils proposé puis refusé à l'enregistrement ;
    # `CONSTAT_MODEL` hors des modèles permis absent des choix (l'interface ne l'affiche pas).
    for nom in ("OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY"):
        env.setenv(nom, f"sk-essai-{nom.lower()}-qzx")  # spec 72 : fournisseurs connectés
    permis = modeles.permis()
    refuse, accepte = permis[0], permis[1]
    env.setattr(modeles, "acceptable", lambda m: m != refuse)
    env.setattr(config, "MODEL", "openrouter:hors/liste-qzx")

    choix = {r["nom"]: r for r in module_reglages.lire_reglages()["reglages"]}["MODEL"]["choix"]

    assert choix[0] == "openrouter:hors/liste-qzx"
    assert refuse not in choix
    assert accepte in choix
