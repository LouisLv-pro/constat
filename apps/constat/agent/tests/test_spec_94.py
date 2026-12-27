"""Spec 94 : le modèle par défaut choisi par l'utilisateur.

Un démarrage est joué par le rechargement de `config` (il lit `reglages.json` à l'import), puis par
`cles.charger()`, qui pose les clés du trousseau (fixture `trousseau` de `conftest.py`, en mémoire).
Aucun réseau, aucune vraie clé.
"""

import importlib
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import keyring
import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatResult

from constat import config, diagnostic, fournisseurs, modeles, reglages
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet

CLES = ("OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY")
SONNET = "openrouter:anthropic/claude-sonnet-5.5"  # valeur de repli du code
DS_CHAT = "deepseek:deepseek-chat"  # livré, courant
DS_FLASH = "deepseek:deepseek-flash"  # ajouté par l'utilisateur
HAIKU = "anthropic:claude-haiku-5-5"  # livré, courant


def demarrer(env: pytest.MonkeyPatch) -> None:
    """Un démarrage du serveur : `config` d'abord, les clés du trousseau ensuite."""
    importlib.reload(config)
    env.setattr(config, "POINT_DE_CACHE", "non")
    importlib.reload(importlib.import_module("constat.cles")).charger()


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[pytest.MonkeyPatch]:
    photo = {nom: os.environ.get(nom) for nom in CLES}
    with monkeypatch.context() as m:
        for nom in (*CLES, "CONSTAT_MODEL", "CONSTAT_MODELES_PERMIS"):
            m.delenv(nom, raising=False)
        m.setenv("CONSTAT_DATA_DIR", str(tmp_path))
        try:
            yield m
        finally:
            m.undo()
            # `cles.charger` écrit dans `os.environ` : l'état d'avant est rendu à la main.
            for nom, valeur in photo.items():
                if valeur is None:
                    os.environ.pop(nom, None)
                else:
                    os.environ[nom] = valeur
            importlib.reload(importlib.import_module("constat.cles"))
            importlib.reload(config)


def choisir(racine: Path, modele: str) -> None:
    (racine / "reglages.json").write_text(json.dumps({"MODEL": modele}), encoding="utf-8")


def activer(racine: Path, id_: str, **champs: Any) -> None:
    entree = {"id": id_, "nom": id_, "statut": "courant", "cache": "automatique", **champs}
    (racine / "modeles.json").write_text(json.dumps([entree]), encoding="utf-8")


def ignores() -> list[str]:
    return [e["nom"] for e in reglages.lire_reglages()["ignores"]]


# --- Garder le choix au démarrage ---------------------------------------------------------------


def test_un_modele_dont_la_cle_n_est_que_dans_le_trousseau_survit_au_redemarrage(env, tmp_path):
    # Bug attrapé : `reglages.json` jugé avant le chargement du trousseau ; le fournisseur paraît
    # non connecté, le choix est ignoré et la valeur de repli revient à chaque démarrage.
    keyring.set_password("constat", "DEEPSEEK_API_KEY", "sk-essai-trousseau-qzx")
    activer(tmp_path, DS_FLASH)
    choisir(tmp_path, DS_FLASH)

    demarrer(env)

    assert config.MODEL == DS_FLASH
    assert ignores() == []
    assert modeles.acceptable(config.MODEL)


def test_un_modele_choisi_est_garde_meme_si_sa_cle_manque_au_demarrage(env, tmp_path):
    # Bug attrapé : le choix perdu (et remplacé par un autre modèle) dès que la clé est retirée.
    choisir(tmp_path, DS_CHAT)

    demarrer(env)

    assert config.MODEL == DS_CHAT
    assert ignores() == []
    assert not modeles.acceptable(config.MODEL)


@pytest.mark.parametrize(
    ("champs", "permis"),
    [({"actif": False}, None), ({"statut": "ancien"}, None), ({}, HAIKU)],
    ids=["desactive", "ancien", "hors_modeles_permis"],
)
def test_un_modele_non_permis_reste_ignore_et_liste_au_demarrage(env, tmp_path, champs, permis):
    # Bug attrapé : tout contrôle retiré au démarrage, pas seulement celui de la connexion.
    env.setenv("DEEPSEEK_API_KEY", "sk-essai-env-qzx")
    if permis:
        env.setenv("CONSTAT_MODELES_PERMIS", permis)
    activer(tmp_path, DS_FLASH, **champs)
    choisir(tmp_path, DS_FLASH)

    demarrer(env)

    assert config.MODEL == SONNET
    assert ignores() == ["MODEL"]


def test_enregistrer_un_modele_d_un_fournisseur_non_connecte_reste_refuse(env, tmp_path):
    # Bug attrapé : la tolérance du démarrage étendue à l'enregistrement depuis l'app.
    demarrer(env)

    with pytest.raises(ErreurProjet, match="non permis"):
        reglages.definir_reglages(tmp_path, {"MODEL": DS_CHAT})

    assert config.MODEL == SONNET
    assert not (tmp_path / "reglages.json").exists()


# --- État du modèle par défaut ------------------------------------------------------------------

VALEUR = "sk-essai-env-qzx"


class CleRefuseeError(Exception):
    """Ce que lève un client dont la clé est refusée : un `status_code` 401."""

    status_code = 401


class ModeleQuiRefuse(BaseChatModel):
    """Faux modèle dont l'appel échoue comme chez un fournisseur qui refuse la clé."""

    @property
    def _llm_type(self) -> str:
        return "faux-modele-cle-refusee-94"

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        raise CleRefuseeError("invalid key")


@pytest.fixture
def poste(env: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[pytest.MonkeyPatch]:
    """Poste sans aucune clé, celles des préréglages comprises ; tests de clé oubliés."""
    noms = fournisseurs.noms_cles(tmp_path)
    for nom in noms:
        env.delenv(nom, raising=False)
        modeles.oublier_etat_cle(nom)
    try:
        yield env
    finally:
        for nom in noms:
            modeles.oublier_etat_cle(nom)


def etat(nom: str, raison: str | None = None, *, fixe: bool = False) -> dict[str, Any]:
    return {"etat": nom, "raison": raison, "fixe": fixe}


def choix_de_model() -> list[str]:
    return {r["nom"]: r for r in reglages.lire_reglages()["reglages"]}["MODEL"]["choix"]


@pytest.mark.parametrize("choisi", [False, True], ids=["rien_de_choisi", "deja_choisi"])
def test_sans_aucune_cle_l_etat_est_aucun_fournisseur(poste, tmp_path, choisi):
    # Bug attrapé : un choix déjà fait rend `indisponible` et propose une liste vide, au lieu de
    # demander d'ajouter un fournisseur.
    if choisi:
        choisir(tmp_path, DS_CHAT)
    demarrer(poste)

    assert modeles.etat_du_defaut(tmp_path) == etat("aucun_fournisseur")


def test_un_fournisseur_connecte_sans_modele_actif_donne_aucun_modele(poste, tmp_path):
    # Bug attrapé : l'état lu sur la seule présence d'une clé : `a_choisir` avec une liste vide.
    poste.setenv("DEEPSEEK_API_KEY", VALEUR)
    activer(tmp_path, DS_CHAT, actif=False)  # le seul modèle DeepSeek livré
    demarrer(poste)

    assert modeles.etat_du_defaut(tmp_path) == etat("aucun_modele")


def test_une_cle_openrouter_sans_choix_donne_a_choisir_puis_pret_une_fois_choisi(poste, tmp_path):
    # Bug attrapé : la valeur de repli, utilisable avec cette clé, prise pour un choix de
    # l'utilisateur ; ou le choix fait dans l'app pris en compte seulement au redémarrage.
    poste.setenv("OPENROUTER_API_KEY", VALEUR)
    demarrer(poste)
    assert modeles.acceptable(config.MODEL)

    assert modeles.etat_du_defaut(tmp_path) == etat("a_choisir")

    reglages.definir_reglages(tmp_path, {"MODEL": SONNET})
    assert modeles.etat_du_defaut(tmp_path) == etat("pret")


def test_la_cle_retiree_rend_le_choix_indisponible_et_remise_le_rend_pret(poste, tmp_path):
    # Bug attrapé : le choix effacé quand sa clé disparaît : la clé remise, il faut rechoisir.
    poste.setenv("ANTHROPIC_API_KEY", VALEUR)  # un autre modèle reste utilisable
    choisir(tmp_path, DS_CHAT)
    demarrer(poste)

    assert modeles.etat_du_defaut(tmp_path) == etat("indisponible", "clé absente")

    poste.setenv("DEEPSEEK_API_KEY", VALEUR)
    assert modeles.etat_du_defaut(tmp_path) == etat("pret")


def test_une_cle_refusee_rend_le_choix_indisponible_avec_sa_raison(poste, tmp_path):
    # Bug attrapé : une clé posée suffit à `pret`, même refusée ; ou « clé absente » affiché pour
    # une clé refusée, et l'utilisateur cherche une clé qu'il a déjà posée.
    poste.setenv("ANTHROPIC_API_KEY", VALEUR)
    poste.setenv("DEEPSEEK_API_KEY", VALEUR)
    choisir(tmp_path, DS_CHAT)
    demarrer(poste)
    poste.setattr(modeles, "init_chat_model", lambda *a, **k: ModeleQuiRefuse())
    assert modeles.tester_cle("DEEPSEEK_API_KEY", tmp_path)["etat"] == "refusee"

    assert modeles.etat_du_defaut(tmp_path) == etat("indisponible", "clé refusée")


def test_constat_model_compte_comme_un_choix_et_rend_fixe(poste, tmp_path):
    # Bug attrapé : seul `reglages.json` compte comme un choix : un poste réglé par
    # l'environnement se voit demander un modèle, que le serveur refuserait de changer.
    poste.setenv("CONSTAT_MODEL", DS_CHAT)
    poste.setenv("ANTHROPIC_API_KEY", VALEUR)
    poste.setenv("DEEPSEEK_API_KEY", VALEUR)
    demarrer(poste)

    assert modeles.etat_du_defaut(tmp_path) == etat("pret", fixe=True)

    poste.delenv("DEEPSEEK_API_KEY")
    assert modeles.etat_du_defaut(tmp_path) == etat("indisponible", "clé absente", fixe=True)


def test_lister_modeles_rend_l_etat_du_defaut(poste, tmp_path):
    # Bug attrapé : l'état calculé mais jamais rendu à l'interface : la carte ne s'affiche pas.
    poste.setenv("ANTHROPIC_API_KEY", VALEUR)
    demarrer(poste)

    sortie = build_graphe_projet(tmp_path).invoke({"action": "lister_modeles"})

    assert sortie["ok"] is True, sortie
    assert sortie["resultat"]["defaut_etat"] == etat("a_choisir")


# --- Diagnostic et réglage ----------------------------------------------------------------------


@pytest.mark.parametrize("cle", [None, "DEEPSEEK_API_KEY"], ids=["sans_cle", "cle_deepseek"])
def test_le_diagnostic_ne_reclame_pas_openrouter_quand_rien_n_est_choisi(poste, cle):
    # Bug attrapé : le contrôle lit la valeur de repli et réclame une clé OpenRouter à qui ne l'a
    # pas choisi ; ou il passe à `ok` sans modèle choisi, et plus rien ne signale le manque.
    if cle:
        poste.setenv(cle, VALEUR)
    demarrer(poste)

    controles = diagnostic.diagnostiquer()

    controle = next(c for c in controles if c["id"] == "cle_modele")
    assert controle["etat"] == "attention"
    assert controle["remede"].strip()
    assert "OPENROUTER_API_KEY" not in json.dumps(controle, ensure_ascii=False)
    assert "OPENROUTER_API_KEY" not in diagnostic.texte(controles)


def test_le_reglage_ne_propose_que_des_modeles_utilisables_et_garde_un_choix_indisponible(
    poste, tmp_path
):
    # Bug attrapé : la valeur de repli ajoutée à la liste sans clé OpenRouter (l'enregistrer est
    # refusé) ; ou le choix indisponible retiré de la liste, et le champ s'affiche vide.
    poste.setenv("ANTHROPIC_API_KEY", VALEUR)
    demarrer(poste)
    assert choix_de_model() == [HAIKU]

    choisir(tmp_path, DS_CHAT)
    demarrer(poste)
    assert choix_de_model() == [DS_CHAT, HAIKU]


def test_constat_model_hors_de_la_liste_des_permis_est_pret_des_que_sa_cle_est_posee(env, tmp_path):
    # Bug attrapé : l'interface bloque l'envoi d'un modèle imposé par l'environnement, absent du
    # manifeste, que l'agent sait pourtant appeler.
    env.setenv("OPENROUTER_API_KEY", "sk-essai-env-qzx")
    env.setenv("CONSTAT_MODEL", "openrouter:hors/liste-qzx")
    demarrer(env)

    assert modeles.etat_du_defaut(tmp_path) == {"etat": "pret", "raison": None, "fixe": True}
