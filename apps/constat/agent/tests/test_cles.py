"""Spec 59 : clés depuis l'app (décision 0018).

Interface éprouvée : module `constat.cles` (`enregistrer(nom, valeur)`, `retirer(nom)`,
`charger()`, `etat(nom) -> {presente, source, fin}`) et module `constat.routes`, dont l'`app`
Starlette porte `PUT /constat/cles/{nom}` (corps `{"valeur": ...}`) et `DELETE /constat/cles/{nom}`.

Le trousseau du système est remplacé, pour toute la suite, par un trousseau en mémoire (fixture
`trousseau` de `conftest.py`) ; `trousseau_en_panne` en pose un qui lève. Les cinq variables des
clés sont photographiées et rendues autour de chaque test : `cles` écrit dans `os.environ`.

Hypothèses prises au-delà de la spec (à confirmer à l'implémentation) :
- `fin` vaut les quatre derniers caractères, sans « … » (l'interface l'ajoute à l'affichage) ;
  une clé absente rend `{presente: False, source: None, fin: None}` ;
- `charger()` (démarrage) photographie l'environnement d'origine : chaque test l'appelle avant
  tout geste, comme le serveur au lancement. Le module `cles` est rechargé à chaque test pour
  repartir sans mémoire ;
- « l'action existante de l'état des clés » est `reglages` (liste `cles` : nom, rôle,
  présence) ou `lister_modeles` (`cles` : dernier test, par nom) : `source` et `fin` sont
  cherchés dans l'une ou l'autre, fusionnées par nom (`etat_expose`) ;
- « les modèles déjà créés sont oubliés » atteint les `agents.CacheModeles` déjà créés et le
  modèle par défaut déjà créé par un graphe `agent` construit avant le geste.
"""

import asyncio
import contextlib
import importlib
import json
import logging
import os
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
from keyring.errors import KeyringError, NoKeyringError
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from starlette.testclient import TestClient

from constat import agents, modeles, reglages
from constat.assistant import build_assistant
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet

SERVICE = "constat"
NOMS = (
    "OPENROUTER_API_KEY",
    "ANTHROPIC_API_KEY",
    "DEEPSEEK_API_KEY",
    "TYPESAFE_API_KEY",
    "LANGSMITH_API_KEY",
)
ROLES = ("modèle", "modèle", "modèle", "décisions typées", "traces")
CLE_MODELE = "OPENROUTER_API_KEY"

# Valeurs factices sans mot : aucun fragment de cinq caractères ne se trouve par hasard dans un
# message français, un libellé (« environnement ») ou un nom de variable.
VALEUR = "sk-or-v1-QzxKmwJhpTrbVfy4f2a"
AUTRE = "sk-or-v1-WvkPdzXqbNcmLsg9b7c"
ENV = "sk-env-HqrZtBxwLkpMjnGfd1d3e"
TROUSSEAU_INDISPONIBLE = (
    "Trousseau du système indisponible sur ce poste. Posez la clé dans le fichier d'environnement."
)
LOCALE = "http://localhost:1420"


# --- Outils communs -----------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def environnement_isole() -> Iterator[None]:
    """Retire les cinq clés de l'environnement pendant le test et rend leur état d'avant.

    `monkeypatch.delenv` ne note rien pour une variable absente : ce que `cles` y écrirait
    survivrait au test. D'où la photo explicite.
    """
    photo = {nom: os.environ.get(nom) for nom in NOMS}
    for nom in NOMS:
        os.environ.pop(nom, None)
    try:
        yield
    finally:
        for nom, valeur in photo.items():
            if valeur is None:
                os.environ.pop(nom, None)
            else:
                os.environ[nom] = valeur


@pytest.fixture
def cles() -> Iterator[ModuleType]:
    """`constat.cles` rechargé : sans mémoire des valeurs d'origine d'un test précédent. Rechargé
    encore en sortie, pour ne rien laisser aux tests suivants."""
    module = importlib.reload(importlib.import_module("constat.cles"))
    yield module
    importlib.reload(module)


@pytest.fixture
def routes(cles: ModuleType) -> ModuleType:
    """`constat.routes` rechargé après `cles` : une exception de `cles` qu'il attrape par nom est
    celle que le module rechargé lève."""
    return importlib.reload(importlib.import_module("constat.routes"))


@pytest.fixture
def client(routes: ModuleType) -> TestClient:
    """Client de la route, sans `with` : le démarrage est joué par `cles.charger()` dans le test."""
    return TestClient(routes.app, base_url="http://localhost:2024")


# Le `TestClient` de Starlette rend une réponse de son propre client HTTP, pas de `httpx`.
Reponse = Any


def poser(client: TestClient, nom: str, corps: Any, origine: str | None = LOCALE) -> Reponse:
    entetes = {"Origin": origine} if origine is not None else {}
    return client.put(f"/constat/cles/{nom}", json=corps, headers=entetes)


def retirer(client: TestClient, nom: str, origine: str | None = LOCALE) -> Reponse:
    entetes = {"Origin": origine} if origine is not None else {}
    return client.delete(f"/constat/cles/{nom}", headers=entetes)


def fragments(secret: str, taille: int = 5) -> set[str]:
    """Tous les morceaux de `taille` caractères : une valeur coupée reste une fuite (`fin` en
    rend quatre, permis)."""
    return {secret[i : i + taille] for i in range(len(secret) - taille + 1)}


def sans_fuite(texte: str, *secrets: str) -> None:
    for secret in secrets:
        for morceau in fragments(secret):
            assert morceau not in texte, morceau


def refus(reponse: Reponse, code: int) -> str:
    """Un refus de la route : le code attendu et un corps `{"erreur": "<message>"}` seul."""
    assert reponse.status_code == code, reponse.text
    corps = reponse.json()
    assert set(corps) == {"erreur"}, corps
    assert isinstance(corps["erreur"], str)
    assert corps["erreur"].strip()
    return corps["erreur"]


def tour(texte: str, projet: Any) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": texte}], "projet": projet.id}


def absente() -> dict[str, Any]:
    return {"presente": False, "source": None, "fin": None}


# --- Enregistrer --------------------------------------------------------------------------------


def test_enregistrer_ecrit_dans_le_trousseau_pose_dans_l_environnement_et_ne_rend_que_la_fin(
    cles, trousseau
):
    # Bug attrapé : la clé n'est écrite que dans le trousseau (le modèle suivant ne la voit pas
    # avant un redémarrage), sous un autre service ou compte, ou la réponse rend la clé entière.
    cles.charger()

    rendu = cles.enregistrer(CLE_MODELE, VALEUR)

    assert trousseau.contenu == {(SERVICE, CLE_MODELE): VALEUR}
    assert os.environ[CLE_MODELE] == VALEUR
    assert rendu == {"presente": True, "source": "trousseau", "fin": "4f2a"}
    assert cles.etat(CLE_MODELE) == rendu


def test_la_route_put_enregistre_la_cle_et_rend_presente_source_et_fin(cles, client, trousseau):
    # Bug attrapé : la route rend la clé reçue (écho du corps), ou un état sans `source`.
    cles.charger()

    reponse = poser(client, CLE_MODELE, {"valeur": VALEUR})

    assert reponse.status_code == 200, reponse.text
    assert reponse.json() == {"presente": True, "source": "trousseau", "fin": "4f2a"}
    assert trousseau.contenu == {(SERVICE, CLE_MODELE): VALEUR}
    assert os.environ[CLE_MODELE] == VALEUR


@pytest.mark.parametrize("nom", NOMS)
def test_chacune_des_cinq_cles_s_enregistre_par_la_route(cles, client, trousseau, nom):
    # Bug attrapé : `ANTHROPIC_API_KEY` oubliée de la liste blanche (spec 58), ou les clés de Jev
    # et de LangSmith refusées parce qu'elles ne se testent pas.
    cles.charger()

    reponse = poser(client, nom, {"valeur": VALEUR})

    assert reponse.status_code == 200, reponse.text
    assert trousseau.contenu == {(SERVICE, nom): VALEUR}
    assert os.environ[nom] == VALEUR


def test_les_espaces_de_bord_sont_retires_avant_l_ecriture(cles, client, trousseau):
    # Bug attrapé : un collage qui emporte un espace ou un saut de ligne final est refusé, ou
    # écrit tel quel (le fournisseur refuse alors une clé pourtant juste).
    cles.charger()

    reponse = poser(client, CLE_MODELE, {"valeur": f"  {VALEUR}\n "})

    assert reponse.status_code == 200, reponse.text
    assert reponse.json()["fin"] == "4f2a"
    assert trousseau.contenu == {(SERVICE, CLE_MODELE): VALEUR}
    assert os.environ[CLE_MODELE] == VALEUR


@pytest.mark.parametrize("valeur", ["Qz7xK9wM", "Qz7xK9wM" * 64], ids=["8", "512"])
def test_une_valeur_de_8_ou_512_caracteres_est_acceptee(cles, client, trousseau, valeur):
    # Bug attrapé : bornes décalées d'un caractère (`<=` pour `<`).
    cles.charger()

    reponse = poser(client, CLE_MODELE, {"valeur": valeur})

    assert reponse.status_code == 200, reponse.text
    assert trousseau.contenu == {(SERVICE, CLE_MODELE): valeur}


VALEURS_REFUSEES = [
    pytest.param("", id="vide"),
    pytest.param("     ", id="espaces-seuls"),
    pytest.param("  Qz7xK9w  ", id="7-apres-nettoyage"),
    pytest.param("Qz7xK9wM" * 64 + "Q", id="513"),
    pytest.param("sk-or-v1-Qzx Kmw4f2aJhp", id="espace-interne"),
    pytest.param("sk-or-v1-Qzx\nKmw4f2aJhp", id="saut-de-ligne-interne"),
    pytest.param("sk-or-v1-Qzx\r\nKmw4f2aJhp", id="retour-chariot-interne"),
    pytest.param("sk-or-v1-Qzx\tKmw4f2aJhp", id="tabulation-interne"),
]


@pytest.mark.parametrize("valeur", VALEURS_REFUSEES)
def test_une_valeur_refusee_donne_422_sans_la_repeter_ni_rien_ecrire(
    cles, client, trousseau, valeur
):
    # Bug attrapé : une valeur vide ou tronquée par un collage est écrite et remplace une clé
    # valide ; le message de refus répète la valeur (« Clé invalide : sk-or-... »).
    cles.charger()

    reponse = poser(client, CLE_MODELE, {"valeur": valeur})

    refus(reponse, 422)
    sans_fuite(reponse.text, valeur.strip())
    assert trousseau.contenu == {}
    assert CLE_MODELE not in os.environ


@pytest.mark.parametrize("valeur", VALEURS_REFUSEES)
def test_enregistrer_une_valeur_refusee_n_ecrit_ni_trousseau_ni_environnement(
    cles, trousseau, valeur
):
    # Bug attrapé : la validation n'est faite que par la route ; un autre appelant de
    # `enregistrer` (démarrage, future coque) écrit une valeur invalide.
    cles.charger()

    with contextlib.suppress(Exception):
        cles.enregistrer(CLE_MODELE, valeur)

    assert trousseau.contenu == {}
    assert CLE_MODELE not in os.environ


@pytest.mark.parametrize(
    "corps",
    [
        pytest.param({}, id="sans-valeur"),
        pytest.param({"valeur": 12345678901}, id="nombre"),
        pytest.param({"valeur": None}, id="nul"),
        pytest.param({"valeur": ["sk-or-v1-QzxValeur"]}, id="liste"),
        pytest.param(["sk-or-v1-QzxValeur"], id="pas-un-objet"),
    ],
)
def test_un_corps_invalide_donne_422_sans_rien_ecrire(cles, client, trousseau, corps):
    # Bug attrapé : un corps sans `valeur` lève (500) au lieu d'un refus ; `str(12345678901)` est
    # écrit comme une clé.
    cles.charger()

    refus(poser(client, CLE_MODELE, corps), 422)
    assert trousseau.contenu == {}
    assert CLE_MODELE not in os.environ


def test_un_corps_qui_n_est_pas_du_json_donne_422_sans_le_repeter(cles, client, trousseau):
    # Bug attrapé : l'erreur de lecture du JSON (message de la bibliothèque) cite le texte reçu.
    cles.charger()

    reponse = client.put(
        f"/constat/cles/{CLE_MODELE}",
        content=f'{{"valeur": "{VALEUR}"'.encode(),
        headers={"Origin": LOCALE, "Content-Type": "application/json"},
    )

    refus(reponse, 422)
    sans_fuite(reponse.text, VALEUR)
    assert trousseau.contenu == {}


# --- Priorité du trousseau ----------------------------------------------------------------------


def test_au_demarrage_la_cle_du_trousseau_l_emporte_sur_celle_de_l_environnement(cles, trousseau):
    # Bug attrapé : `charger` ne pose que les clés absentes de l'environnement (`setdefault`) :
    # la clé saisie dans l'app est ignorée dès qu'un `.env` en porte une.
    os.environ[CLE_MODELE] = ENV
    trousseau.contenu[(SERVICE, CLE_MODELE)] = VALEUR

    cles.charger()

    assert os.environ[CLE_MODELE] == VALEUR
    assert cles.etat(CLE_MODELE) == {"presente": True, "source": "trousseau", "fin": "4f2a"}


def test_a_l_enregistrement_la_cle_saisie_remplace_celle_de_l_environnement(cles, trousseau):
    # Bug attrapé : l'enregistrement n'écrit que dans le trousseau quand l'environnement a déjà
    # une clé : la rubrique dit « trousseau » mais l'appel suivant part avec l'ancienne.
    os.environ[CLE_MODELE] = ENV
    cles.charger()

    cles.enregistrer(CLE_MODELE, VALEUR)

    assert os.environ[CLE_MODELE] == VALEUR
    assert cles.etat(CLE_MODELE) == {"presente": True, "source": "trousseau", "fin": "4f2a"}


def test_une_cle_de_l_environnement_seul_a_la_source_environnement(cles):
    # Bug attrapé : toute clé présente est dite « trousseau », ou la source est lue d'après la
    # seule présence dans l'environnement.
    os.environ[CLE_MODELE] = ENV
    cles.charger()

    assert cles.etat(CLE_MODELE) == {"presente": True, "source": "environnement", "fin": ENV[-4:]}


def test_une_cle_ni_dans_le_trousseau_ni_dans_l_environnement_est_absente(cles):
    # Bug attrapé : une variable vide compte comme présente, ou l'état d'une clé absente rend
    # une fin vide (`""`) que l'interface affiche « … ».
    os.environ["DEEPSEEK_API_KEY"] = "   "
    cles.charger()

    assert cles.etat("DEEPSEEK_API_KEY") == absente()
    assert cles.etat("ANTHROPIC_API_KEY") == absente()


# --- Retirer ------------------------------------------------------------------------------------


def test_retirer_rend_la_main_a_la_cle_d_environnement_d_origine(cles, trousseau):
    # Bug attrapé : le retrait efface la variable (la clé du `.env` est perdue jusqu'au
    # redémarrage), ou laisse en usage la clé retirée.
    os.environ[CLE_MODELE] = ENV
    trousseau.contenu[(SERVICE, CLE_MODELE)] = VALEUR
    cles.charger()

    rendu = cles.retirer(CLE_MODELE)

    assert trousseau.contenu == {}
    assert os.environ[CLE_MODELE] == ENV
    assert rendu == {"presente": True, "source": "environnement", "fin": ENV[-4:]}


def test_retirer_apres_deux_enregistrements_rend_toujours_la_cle_d_origine(cles):
    # Bug attrapé : la valeur d'origine est photographiée à chaque enregistrement : après un
    # remplacement, le retrait rend la première clé saisie au lieu de celle du `.env`.
    os.environ[CLE_MODELE] = ENV
    cles.charger()
    cles.enregistrer(CLE_MODELE, VALEUR)
    cles.enregistrer(CLE_MODELE, AUTRE)

    cles.retirer(CLE_MODELE)

    assert os.environ[CLE_MODELE] == ENV


def test_un_retrait_refuse_par_le_trousseau_n_est_pas_pris_pour_un_retrait(
    cles, trousseau, monkeypatch
):
    # Bug attrapé (relecture du 2026-12-13) : macOS rend `PasswordDeleteError` quand
    # l'utilisateur refuse l'accès au trousseau comme quand la clé est absente. La clé restée
    # dans le trousseau reprendrait la main au démarrage alors que l'interface la dit retirée.
    from keyring.errors import PasswordDeleteError

    cles.charger()
    cles.enregistrer(CLE_MODELE, VALEUR)

    def refuser(service: str, username: str) -> None:
        raise PasswordDeleteError("accès refusé")

    monkeypatch.setattr(trousseau, "delete_password", refuser)

    with pytest.raises(cles.ErreurCle) as refus:
        cles.retirer(CLE_MODELE)

    assert refus.value.message == cles.TROUSSEAU_INDISPONIBLE
    assert trousseau.contenu[(SERVICE, CLE_MODELE)] == VALEUR
    assert os.environ[CLE_MODELE] == VALEUR
    assert cles.etat(CLE_MODELE)["source"] == "trousseau"


@pytest.mark.parametrize(
    "valeur",
    ["cle-factice\x00-0001", "cle-factice-é-0001", "cle-factice​-0001", "cle-factice\x7f-0001"],
    ids=["octet-nul", "hors-ascii", "espace-invisible", "controle"],
)
def test_une_valeur_non_imprimable_ou_hors_ascii_est_refusee_avant_toute_ecriture(
    cles, trousseau, valeur
):
    # Bug attrapé (relecture du 2026-12-13) : un octet nul passe la validation, est écrit dans
    # le trousseau, puis fait lever `os.environ` : erreur 500 et clé inutilisable gardée.
    cles.charger()

    with pytest.raises(cles.ErreurCle) as refus:
        cles.enregistrer(CLE_MODELE, valeur)

    assert refus.value.message == cles.VALEUR_REFUSEE
    assert trousseau.contenu == {}
    assert CLE_MODELE not in os.environ


def test_sans_cle_d_origine_retirer_fait_disparaitre_la_variable(cles, trousseau):
    # Bug attrapé : la variable reste posée avec la clé retirée (toujours en usage), ou vide
    # (`""`), ce que certains paquets prennent pour une clé.
    cles.charger()
    cles.enregistrer(CLE_MODELE, VALEUR)

    rendu = cles.retirer(CLE_MODELE)

    assert trousseau.contenu == {}
    assert CLE_MODELE not in os.environ
    assert rendu == absente()


def test_la_route_delete_retire_la_cle_et_rend_l_etat(cles, client, trousseau):
    # Bug attrapé : la route DELETE n'est pas branchée, ou rend autre chose que l'état.
    os.environ[CLE_MODELE] = ENV
    trousseau.contenu[(SERVICE, CLE_MODELE)] = VALEUR
    cles.charger()

    reponse = retirer(client, CLE_MODELE)

    assert reponse.status_code == 200, reponse.text
    assert reponse.json() == {"presente": True, "source": "environnement", "fin": ENV[-4:]}
    assert trousseau.contenu == {}
    assert os.environ[CLE_MODELE] == ENV


# --- Modèles oubliés et état du dernier test ----------------------------------------------------


@pytest.fixture
def creations(monkeypatch, faux_modele) -> list[str]:
    """Remplace `init_chat_model` (agents et modeles) par un faux qui note chaque création."""
    notees: list[str] = []

    def creer(id_: str, **options: Any) -> BaseChatModel:
        notees.append(id_)
        return faux_modele("ok")

    monkeypatch.setattr(agents, "init_chat_model", creer)
    monkeypatch.setattr(modeles, "init_chat_model", creer)
    return notees


@pytest.mark.parametrize("geste", ["enregistrer", "retirer"])
def test_enregistrer_ou_retirer_oublie_les_modeles_deja_crees(cles, tmp_path, creations, geste):
    # Bug attrapé : le modèle gardé en cache porte l'ancienne clé : la nouvelle n'est prise
    # qu'au redémarrage du serveur, alors que la ligne dit « Prête ».
    cles.charger()
    cles.enregistrer(CLE_MODELE, VALEUR)
    cache = agents.CacheModeles(tmp_path)
    premier = cache.modele("openrouter:essai/qzx")
    assert cache.modele("openrouter:essai/qzx") is premier
    assert creations == ["openrouter:essai/qzx"]

    if geste == "enregistrer":
        cles.enregistrer(CLE_MODELE, AUTRE)
    else:
        cles.retirer(CLE_MODELE)

    assert cache.modele("openrouter:essai/qzx") is not premier
    assert creations == ["openrouter:essai/qzx", "openrouter:essai/qzx"]


@pytest.mark.parametrize("geste", ["enregistrer", "retirer"])
def test_enregistrer_ou_retirer_fait_recreer_le_modele_par_defaut_de_la_conversation(
    cles, projet, faux_modele, geste
):
    # Bug attrapé : seul le cache des modèles choisis est vidé ; le modèle par défaut du graphe
    # `agent` (créé au premier envoi, puis gardé) continue d'appeler avec l'ancienne clé.
    cles.charger()
    cles.enregistrer(CLE_MODELE, VALEUR)
    crees: list[Any] = []

    def creer() -> BaseChatModel:
        modele = faux_modele("Première réponse.", "Seconde réponse.")
        crees.append(modele)
        return modele

    agent = build_agent(creer, InMemorySaver(), racine=projet.racine)
    fil: RunnableConfig = {"configurable": {"thread_id": "fil-cles"}}
    agent.invoke(tour("Bonjour", projet), fil)
    assert len(crees) == 1

    if geste == "enregistrer":
        cles.enregistrer(CLE_MODELE, AUTRE)
    else:
        cles.retirer(CLE_MODELE)
    agent.invoke(tour("Encore", projet), fil)

    assert len(crees) == 2
    assert crees[1].appels == 1


@pytest.mark.parametrize("geste", ["enregistrer", "retirer"])
def test_enregistrer_ou_retirer_efface_l_etat_du_dernier_test_de_cette_cle_seulement(
    cles, tmp_path, creations, geste
):
    # Bug attrapé : la ligne garde « Prête » pour une clé remplacée ou retirée (l'état décrit
    # une autre clé), ou tous les états sont effacés, ceux des autres fournisseurs compris.
    cles.charger()
    cles.enregistrer(CLE_MODELE, VALEUR)
    os.environ["DEEPSEEK_API_KEY"] = ENV
    assert modeles.tester_cle(CLE_MODELE, tmp_path)["etat"] == "prete"
    assert modeles.tester_cle("DEEPSEEK_API_KEY", tmp_path)["etat"] == "prete"

    if geste == "enregistrer":
        cles.enregistrer(CLE_MODELE, AUTRE)
    else:
        cles.retirer(CLE_MODELE)

    etats = modeles.etat_des_cles()
    assert etats[CLE_MODELE] == {"etat": "non_testee", "teste_le": None, "message": ""}
    assert etats["DEEPSEEK_API_KEY"]["etat"] == "prete"


# --- Refus de la route --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "nom", ["HOME", "PATH", "openrouter_api_key", "CONSTAT_DATA_DIR", "AUTRE_API_KEY"]
)
def test_un_nom_hors_de_la_liste_blanche_est_refuse_en_404_sans_rien_ecrire(
    cles, client, trousseau, nom
):
    # Bug attrapé : la route écrit n'importe quelle variable d'environnement (`PATH`,
    # `CONSTAT_DATA_DIR`) ou n'importe quel compte du trousseau ; la casse n'est pas vérifiée.
    cles.charger()
    avant = dict(os.environ)

    refus(poser(client, nom, {"valeur": VALEUR}), 404)
    refus(retirer(client, nom), 404)

    assert trousseau.contenu == {}
    assert dict(os.environ) == avant


ORIGINES_ETRANGERES = [
    "https://exemple.invalid",
    "http://localhost.exemple.invalid",
    "http://127.0.0.1.exemple.invalid",
    "http://localhost:1420.exemple.invalid",
    "null",
]


@pytest.mark.parametrize("origine", ORIGINES_ETRANGERES)
def test_une_origine_non_locale_est_refusee_en_403_sans_rien_ecrire(
    cles, client, trousseau, origine
):
    # Bug attrapé : une page web ouverte dans le navigateur pose sa propre clé dans le serveur
    # local (le CORS ne bloque que la lecture de la réponse, pas la requête) ; l'origine est
    # testée par préfixe (`startswith("http://localhost")`).
    cles.charger()

    refus(poser(client, CLE_MODELE, {"valeur": VALEUR}, origine=origine), 403)

    assert trousseau.contenu == {}
    assert CLE_MODELE not in os.environ


@pytest.mark.parametrize("origine", ORIGINES_ETRANGERES)
def test_une_origine_non_locale_ne_peut_pas_retirer_une_cle(cles, client, trousseau, origine):
    # Bug attrapé : l'origine n'est vérifiée que pour l'écriture ; une page tierce retire la clé.
    trousseau.contenu[(SERVICE, CLE_MODELE)] = VALEUR
    cles.charger()

    refus(retirer(client, CLE_MODELE, origine=origine), 403)

    assert trousseau.contenu == {(SERVICE, CLE_MODELE): VALEUR}
    assert os.environ[CLE_MODELE] == VALEUR


@pytest.mark.parametrize("origine", ["http://localhost:1420", "http://127.0.0.1:1420", None])
def test_une_origine_locale_ou_absente_est_acceptee(cles, client, trousseau, origine):
    # Bug attrapé : l'interface (localhost:1420) refusée, ou une requête sans `Origin` (curl, la
    # future coque) refusée alors que la spec ne refuse qu'une origine présente et non locale.
    cles.charger()

    reponse = poser(client, CLE_MODELE, {"valeur": VALEUR}, origine=origine)

    assert reponse.status_code == 200, reponse.text
    assert trousseau.contenu == {(SERVICE, CLE_MODELE): VALEUR}


@pytest.mark.parametrize("erreur", [NoKeyringError, KeyringError])
def test_un_trousseau_indisponible_donne_503_et_n_ecrit_rien(
    cles, client, trousseau_en_panne, erreur
):
    # Bug attrapé : repli en clair (clé posée dans l'environnement seul, perdue en silence au
    # redémarrage, ou écrite dans un fichier) ; panne du trousseau rendue en 500 avec la trace.
    os.environ[CLE_MODELE] = ENV
    trousseau_en_panne(erreur)
    cles.charger()

    message = refus(poser(client, CLE_MODELE, {"valeur": VALEUR}), 503)

    assert message == TROUSSEAU_INDISPONIBLE
    assert os.environ[CLE_MODELE] == ENV
    assert cles.etat(CLE_MODELE) == {"presente": True, "source": "environnement", "fin": ENV[-4:]}


@pytest.mark.parametrize("garde", [None, AUTRE], ids=["rien", "une-autre-valeur"])
def test_une_cle_que_le_trousseau_n_a_pas_gardee_est_refusee(
    cles, client, trousseau, monkeypatch, garde
):
    # Spec 107, bug attrapé : un trousseau qui ignore l'écriture (`null.Keyring`) laisse annoncer
    # « enregistrée » une clé perdue au redémarrage.
    os.environ[CLE_MODELE] = ENV
    cles.charger()
    monkeypatch.setattr(trousseau, "set_password", lambda *_: None)
    monkeypatch.setattr(trousseau, "get_password", lambda *_: garde)

    message = refus(poser(client, CLE_MODELE, {"valeur": VALEUR}), 503)

    assert message == TROUSSEAU_INDISPONIBLE
    assert os.environ[CLE_MODELE] == ENV
    assert cles.etat(CLE_MODELE)["source"] == "environnement"
    assert cles.disponible() is False


def test_un_trousseau_indisponible_au_retrait_donne_503(cles, client, trousseau_en_panne):
    # Bug attrapé : le retrait lève (500) quand le trousseau est verrouillé.
    os.environ[CLE_MODELE] = ENV
    trousseau_en_panne()
    cles.charger()

    refus(retirer(client, CLE_MODELE), 503)  # message libre : la spec ne fixe que celui du PUT
    assert os.environ[CLE_MODELE] == ENV


# --- Aucune fuite -------------------------------------------------------------------------------


def test_aucune_reponse_aucun_message_ni_aucun_journal_ne_contient_la_valeur(
    cles, client, trousseau_en_panne, caplog, capsys
):
    # Bug attrapé : un `logger.exception` ou un `print` de débogage écrit la valeur ; une erreur
    # du trousseau (dont le message cite la valeur) est relayée telle quelle dans le 503 ; un
    # refus de validation reprend l'entrée reçue.
    caplog.set_level(logging.DEBUG)
    cles.charger()
    reponses = [
        poser(client, CLE_MODELE, {"valeur": VALEUR}),
        poser(client, CLE_MODELE, {"valeur": f"{AUTRE} {VALEUR}"}),
        poser(client, "AUTRE_API_KEY", {"valeur": VALEUR}),
        poser(client, CLE_MODELE, {"valeur": VALEUR}, origine="https://exemple.invalid"),
        poser(client, CLE_MODELE, {"valeur": 12345678901, "autre": VALEUR}),
        retirer(client, CLE_MODELE),
    ]
    trousseau_en_panne(KeyringError)
    reponses.append(poser(client, CLE_MODELE, {"valeur": AUTRE}))

    assert [r.status_code for r in reponses] == [200, 422, 404, 403, 422, 200, 503]
    sortie = capsys.readouterr()
    texte = "\n".join(
        [
            *(r.text for r in reponses),
            *(json.dumps(dict(r.headers)) for r in reponses),
            caplog.text,
            *(str(e.exc_info[1]) for e in caplog.records if e.exc_info),
            sortie.out,
            sortie.err,
        ]
    )
    sans_fuite(texte, VALEUR, AUTRE)


# --- État des clés (graphe `projet`) et test d'une clé (graphe `assistant`) ---------------------


def test_la_liste_blanche_compte_cinq_cles_dans_l_ordre_de_la_spec():
    # Bug attrapé : `ANTHROPIC_API_KEY` absente (spec 58), ou ajoutée en fin de liste.
    assert tuple(zip(NOMS, ROLES, strict=True)) == reglages.CLES


def etat_expose(racine: Path) -> tuple[dict[str, dict[str, Any]], list[str], str]:
    """Ce que la rubrique lit du graphe `projet` : la liste `cles` de `reglages` (nom, rôle,
    présence) et l'état `cles` de `lister_modeles` (dernier test). La spec dit seulement que
    « l'action existante de l'état des clés » gagne `source` et `fin` : ils sont cherchés dans
    l'une ou l'autre, fusionnées par nom. Rend `(lignes par nom, noms dans l'ordre de reglages,
    texte JSON des deux sorties)`."""
    graphe = build_graphe_projet(racine)
    lus = graphe.invoke({"action": "reglages"})
    catalogue = graphe.invoke({"action": "lister_modeles"})
    assert lus["ok"] is True, lus
    assert catalogue["ok"] is True, catalogue
    etats = catalogue["resultat"]["cles"]
    lignes = {c["nom"]: {**c, **etats.get(c["nom"], {})} for c in lus["resultat"]["cles"]}
    noms = [c["nom"] for c in lus["resultat"]["cles"]]
    return lignes, noms, json.dumps([lus, catalogue], ensure_ascii=False)


def montre(ligne: dict[str, Any]) -> dict[str, Any]:
    return {k: ligne.get(k, "<absent>") for k in ("presente", "source", "fin")}


def test_l_etat_des_cles_liste_les_cles_de_la_liste_blanche_calculee(tmp_path):
    # Spec 72 (décision 0021) : la liste n'est plus de cinq clés fixes, mais la liste blanche
    # calculée (`fournisseurs.noms_cles`) : natifs, préréglages, services et `CONSTAT_CLE_<ID>`
    # des personnalisés. Les cinq clés d'avant gardent leur rôle.
    # Bug attrapé : l'état des clés reste figé sur les cinq noms (la clé d'OpenAI ou d'un
    # personnalisé n'a pas d'état) ; un rôle faux masque le bouton « Tester ».
    graphe = build_graphe_projet(tmp_path)
    ajout = graphe.invoke(
        {
            "action": "ajouter_fournisseur",
            "id": "mon-proxy",
            "nom": "Mon Proxy",
            "adresse": "https://proxy.exemple.test/v1",
            "cle_requise": True,
        }
    )
    assert ajout["ok"] is True, ajout
    fournisseurs = importlib.import_module("constat.fournisseurs")

    lignes, noms, _ = etat_expose(tmp_path)

    assert len(noms) == len(set(noms))
    assert set(noms) == set(fournisseurs.noms_cles(tmp_path))
    assert {"OPENAI_API_KEY", "CONSTAT_CLE_MON_PROXY", *NOMS} <= set(noms)
    assert [lignes[nom]["role"] for nom in NOMS] == list(ROLES)


def test_l_etat_des_cles_donne_source_et_fin_sans_la_valeur(cles, trousseau, tmp_path):
    # Bug attrapé : la rubrique ne sait pas d'où vient la clé en usage, ou reçoit la clé entière
    # pour en couper la fin elle-même (elle passerait alors par le run et ses traces).
    os.environ["OPENROUTER_API_KEY"] = ENV
    trousseau.contenu[(SERVICE, "ANTHROPIC_API_KEY")] = VALEUR
    cles.charger()

    lignes, _, texte = etat_expose(tmp_path)

    assert montre(lignes["OPENROUTER_API_KEY"]) == {
        "presente": True,
        "source": "environnement",
        "fin": ENV[-4:],
    }
    assert montre(lignes["ANTHROPIC_API_KEY"]) == {
        "presente": True,
        "source": "trousseau",
        "fin": "4f2a",
    }
    for nom in ("DEEPSEEK_API_KEY", "TYPESAFE_API_KEY", "LANGSMITH_API_KEY"):
        assert montre(lignes[nom]) == absente(), nom
    sans_fuite(texte, ENV, VALEUR)


def test_l_etat_des_tests_couvre_les_cinq_cles():
    # Bug attrapé : le catalogue (`lister_modeles`) n'a pas d'état pour `ANTHROPIC_API_KEY` : la
    # ligne ne peut pas afficher le résultat de son test.
    # Spec 72 : la liste blanche calculée, dont les cinq clés d'avant.
    noms = list(modeles.etat_des_cles())
    assert noms == list(importlib.import_module("constat.fournisseurs").noms_cles())
    assert set(NOMS) <= set(noms)


def test_tester_cle_anthropic_n_est_plus_refuse_comme_cible_inconnue(tmp_path, faux_modele):
    # Bug attrapé : `tester_cle` garde sa liste de quatre clés : « Tester » sur la ligne
    # Anthropic rend « Cible refusée ».
    sortie = build_assistant(faux_modele(), racine=tmp_path).invoke(
        {"assistant": "tester_cle", "cible": "ANTHROPIC_API_KEY"}
    )

    assert sortie["rejets"] == []
    assert sortie["etat"] == "erreur"  # clé absente de l'environnement : pas « refuse »


def test_tester_cle_anthropic_appelle_un_modele_anthropic(tmp_path, creations):
    # Bug attrapé : la clé Anthropic est testée par un modèle d'un autre fournisseur (la clé
    # n'est pas éprouvée), ou la cible est acceptée mais jamais appelée.
    os.environ["ANTHROPIC_API_KEY"] = VALEUR

    sortie = modeles.tester_cle("ANTHROPIC_API_KEY", tmp_path)

    assert sortie["etat"] == "prete"
    assert len(creations) == 1
    assert creations[0].startswith("anthropic:")


# --- Démarrage avec un trousseau en panne -------------------------------------------------------


@pytest.mark.parametrize("erreur", [NoKeyringError, KeyringError])
def test_un_trousseau_en_panne_au_demarrage_ne_leve_pas_et_garde_les_cles_d_environnement(
    cles, trousseau_en_panne, erreur
):
    # Bug attrapé : le serveur ne démarre plus sur un poste sans trousseau (session SSH, Linux
    # sans Secret Service), ou `charger` vide l'environnement en cas d'échec.
    os.environ[CLE_MODELE] = ENV
    panne = trousseau_en_panne(erreur)

    cles.charger()

    assert panne.appels >= 1
    assert os.environ[CLE_MODELE] == ENV
    assert "DEEPSEEK_API_KEY" not in os.environ
    assert cles.etat(CLE_MODELE) == {"presente": True, "source": "environnement", "fin": ENV[-4:]}


def test_la_rubrique_reste_lisible_avec_un_trousseau_en_panne(cles, trousseau_en_panne, tmp_path):
    # Bug attrapé : la lecture de l'état interroge le trousseau à chaque ouverture et lève :
    # toute la rubrique Clés (et Général) tombe en erreur.
    os.environ[CLE_MODELE] = ENV
    trousseau_en_panne()
    cles.charger()

    lignes, _, _ = etat_expose(tmp_path)

    assert montre(lignes[CLE_MODELE]) == {
        "presente": True,
        "source": "environnement",
        "fin": ENV[-4:],
    }


def test_la_rubrique_dit_si_le_trousseau_est_indisponible(cles, trousseau_en_panne):
    # Bug attrapé : l'utilisateur n'apprend la panne du trousseau qu'au refus d'un
    # enregistrement, ou la rubrique annonce une panne sur un poste sain.
    from constat import reglages

    cles.charger()
    assert reglages.lire_reglages()["trousseau_disponible"] is True

    trousseau_en_panne()
    with pytest.raises(cles.ErreurCle):
        cles.enregistrer(CLE_MODELE, "cle-factice-de-test-0001")

    assert reglages.lire_reglages()["trousseau_disponible"] is False


# --- Boucle asynchrone --------------------------------------------------------------------------


def test_la_route_n_appelle_jamais_le_trousseau_sur_la_boucle_asynchrone(
    cles, routes, trousseau, tmp_path
):
    # Bug attrapé : un `async def` qui appelle `keyring` directement : le Trousseau d'accès de
    # macOS peut attendre une autorisation de l'utilisateur, et tout le serveur est figé (et
    # `blockbuster`, actif sous `langgraph dev`, lève sur la boucle).
    cles.charger()
    trousseau.appels.clear()
    graphe = build_graphe_projet(tmp_path)

    async def echanger() -> list[Any]:
        transport = httpx.ASGITransport(app=routes.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost:2024") as c:
            entetes = {"Origin": LOCALE}
            pose = await c.put(
                f"/constat/cles/{CLE_MODELE}", json={"valeur": VALEUR}, headers=entetes
            )
            lu = await graphe.ainvoke({"action": "reglages"})
            catalogue = await graphe.ainvoke({"action": "lister_modeles"})
            retrait = await c.delete(f"/constat/cles/{CLE_MODELE}", headers=entetes)
            return [pose.status_code, lu["ok"], catalogue["ok"], retrait.status_code]

    assert asyncio.run(echanger()) == [200, True, True, 200]
    methodes = {appel[0] for appel in trousseau.appels}
    assert {"set_password", "delete_password"} <= methodes
    assert [appel for appel in trousseau.appels if appel[3]] == []
