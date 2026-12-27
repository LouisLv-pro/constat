"""Catalogue de modèles (spec 60) : actions `catalogue_fournisseur` et `definir_modeles_actifs` du
graphe `projet`, modèles permis lus à chaque contrôle, entrées activées dans `modeles.json`.

Réseau : c'est la seule chose simulée. Le faux est posé au niveau du transport HTTP, sur les
classes `httpx.AsyncHTTPTransport` / `HTTPTransport` et leurs jumelles de `httpx2` (sur lesquelles
le SDK `anthropic` 2.x est bâti) : quel que soit le client choisi (SDK, `httpx`, `httpx2`), aucune
requête ne sort, et le test ne dépend d'aucune fonction interne. Le faux exige la clé du
fournisseur dans l'en-tête (`x-api-key` ou `Authorization: Bearer`) pour Anthropic et DeepSeek
(401 sinon), comme leurs API ; l'API publique d'OpenRouter ne l'exige pas. Il note pour chaque
requête synchrone si une boucle asyncio tournait dans son fil.

Les actions passent par `asyncio.run(graphe.ainvoke(...))`, le chemin du serveur : le test
n'impose pas un nœud synchrone ou asynchrone.

Environnement de chaque test : les clés et `CONSTAT_MODELES_PERMIS` retirées,
`CONSTAT_DATA_DIR` posé sur `tmp_path`, `config` rechargé une fois au début (jamais après une
activation : « sans redémarrage »), puis rechargé à la fin, l'environnement rétabli.

Formes fixées par ces tests au-delà de la spec (hypothèses) :
- `catalogue_fournisseur` rend `{"ok": True, "resultat": {fournisseur, mis_a_jour, modeles,
  erreur}}` même en panne ou sans clé (le dernier catalogue reste affiché) ; `erreur` vaut
  `None` ou le dict de `erreurs.erreur` (`classe`, `message`...) ; `mis_a_jour` est une date
  ISO 8601 avec fuseau, ou `None` si le fournisseur n'a jamais été interrogé.
- Un fournisseur inconnu, un modèle sans outils, un `id` inconnu ou la désactivation du modèle
  par défaut donnent `{"ok": False, "erreur": <texte>}` et n'écrivent rien.
- Un modèle inactif est absent de `lister_modeles`, ou y figure avec `permis: False` (ou
  `actif: False`) ; il est absent de l'action `modeles_permis`.
- `modeles.capacites(id)` garde ses clés actuelles (`choix_outil`, `niveaux_raisonnement`).
"""

import asyncio
import importlib
import json
import logging
from collections.abc import Callable, Coroutine, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import anthropic
import httpx
import httpx2
import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from constat import agents, assistant, config, erreurs, graph, modeles, projets, traces
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet

blockbuster = pytest.importorskip("blockbuster")

FOURNISSEURS = ("anthropic", "openrouter", "deepseek")
VARIABLES_CLE = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
}
# Valeurs factices sans mot du français : un fragment trouvé dans une sortie est une fuite.
SECRETS = {
    "ANTHROPIC_API_KEY": "sk-ant-test-Qz7xWv9KmPj2RtB4hN",
    "OPENROUTER_API_KEY": "sk-or-v1-test-Jm4pYc8LdXq6VzF3",
    "DEEPSEEK_API_KEY": "sk-ds-test-Hb2kTn5WqRx9GsM7c",
}
# (hôte, chemin) de chaque API : la spec fixe ces adresses.
ADRESSES = {
    ("api.anthropic.com", "/v1/models"): "anthropic",
    ("openrouter.ai", "/api/v1/models"): "openrouter",
    ("api.deepseek.com", "/models"): "deepseek",
}
NIVEAUX = ("low", "medium", "high", "xhigh", "max")

# Modèles du manifeste livré employés ici (lus dans le fichier : le test suit le manifeste).
LIVRES = {e["id"]: e for e in json.loads(modeles.CHEMIN_LIVRE.read_text(encoding="utf-8"))}
ID_OR_SONNET = "openrouter:anthropic/claude-sonnet-5.5"  # `config.MODEL` par défaut, livré
ID_HAIKU = "anthropic:claude-haiku-5-5"  # livré, avec prix
ID_DS_CHAT = "deepseek:deepseek-chat"  # livré
ID_OPUS = "anthropic:claude-opus-5-5"
ID_FABLE = "anthropic:claude-fable-5-2"
ID_OR_HAIKU = "openrouter:anthropic/claude-haiku-5.5"
ID_OR_DEEPSEEK = "openrouter:deepseek/deepseek-v4"
ID_OR_SANS_OUTILS = "openrouter:meta-llama/llama-5-8b"
ID_OR_HIVER = "openrouter:mistralai/mistral-large-2611"
ID_DS_REASONER = "deepseek:deepseek-reasoner"


def effort(*supportes: str) -> dict[str, Any]:
    """`capabilities.effort` d'un modèle d'Anthropic : chaque niveau porte `supported`."""
    return {"supported": bool(supportes), **{n: {"supported": n in supportes} for n in NIVEAUX}}


def modele_anthropic(id_: str, nom: str, supportes: tuple[str, ...]) -> dict[str, Any]:
    return {
        "type": "model",
        "id": id_,
        "display_name": nom,
        "created_at": "2026-11-01T00:00:00Z",
        "max_input_tokens": 1_000_000,
        "max_tokens": 128_000,
        "capabilities": {"effort": effort(*supportes), "thinking": {"supported": bool(supportes)}},
    }


REPONSE_ANTHROPIC = {
    "data": [
        modele_anthropic("claude-opus-5-5", "Claude Opus 5.5", NIVEAUX),
        # `xhigh` non pris en charge : il ne doit pas figurer dans les niveaux.
        modele_anthropic("claude-fable-5-2", "Claude Fable 5.2", ("low", "medium", "high", "max")),
        modele_anthropic("claude-haiku-5-5", "Claude Haiku 5.5", ()),
    ],
    "has_more": False,
    "first_id": "claude-opus-5-5",
    "last_id": "claude-haiku-5-5",
}

REPONSE_OPENROUTER = {
    "data": [
        {
            "id": "anthropic/claude-sonnet-5.5",
            "name": "Anthropic: Claude Sonnet 5.5",
            "context_length": 1_000_000,
            "pricing": {
                "prompt": "0.000002",
                "completion": "0.00001",
                "input_cache_read": "0.0000001",
            },
            "supported_parameters": ["tools", "tool_choice", "reasoning", "max_tokens"],
            # Dans le désordre : rangés de `low` à `max` dans le catalogue.
            "reasoning": {
                "mandatory": True,
                "supported_efforts": ["max", "xhigh", "high", "medium", "low"],
                "default_effort": "high",
            },
        },
        {
            "id": "anthropic/claude-haiku-5.5",
            "name": "Anthropic: Claude Haiku 5.5",
            "context_length": 200_000,
            "pricing": {"prompt": "0.000001", "completion": "0.000005"},
            "supported_parameters": ["tools", "reasoning"],
            "reasoning": {
                "mandatory": False,
                "supported_efforts": ["none", "low", "medium", "high"],
                "default_effort": "medium",
            },
        },
        {
            # Sans champ `reasoning`, mais `reasoning` parmi les paramètres.
            "id": "deepseek/deepseek-v4",
            "name": "DeepSeek: DeepSeek V4",
            "context_length": 128_000,
            "pricing": {"prompt": "0.00000027", "completion": "0.0000011"},
            "supported_parameters": ["tools", "reasoning", "temperature"],
        },
        {
            # Ni outils ni réflexion.
            "id": "meta-llama/llama-5-8b",
            "name": "Meta: Llama 5 8B",
            "context_length": 131_072,
            "pricing": {"prompt": "0.00000005", "completion": "0.0000001"},
            "supported_parameters": ["temperature", "max_tokens"],
        },
        {
            "id": "mistralai/mistral-large-2611",
            "name": "Mistral Large Hiver",
            "context_length": 128_000,
            "pricing": {"prompt": "0.000002", "completion": "0.000006"},
            "supported_parameters": ["tools", "temperature"],
        },
    ]
}

REPONSE_DEEPSEEK = {
    "object": "list",
    "data": [
        {"id": "deepseek-chat", "object": "model", "owned_by": "deepseek"},
        {"id": "deepseek-reasoner", "object": "model", "owned_by": "deepseek"},
    ],
}

REPONSES = {
    "anthropic": REPONSE_ANTHROPIC,
    "openrouter": REPONSE_OPENROUTER,
    "deepseek": REPONSE_DEEPSEEK,
}


# --- Réseau simulé ------------------------------------------------------------------------------


class Coupure:
    """Marque d'une réponse simulée : connexion refusée (le faux lève alors la `ConnectError` de
    la bibliothèque appelée)."""


@dataclass(frozen=True)
class Demande:
    fournisseur: str | None
    url: str
    entetes: dict[str, str]
    synchrone: bool
    sur_la_boucle: bool


@dataclass(frozen=True)
class Simule:
    statut: int
    corps: bytes


def _json(objet: Any) -> bytes:
    return json.dumps(objet).encode()


class Reseau:
    """Faux fournisseurs. `reponses[fournisseur]` : un `Simule`, ou `Coupure` (classe)."""

    def __init__(self) -> None:
        self.reponses: dict[str, Simule | type[Coupure]] = {
            f: Simule(200, _json(r)) for f, r in REPONSES.items()
        }
        self.demandes: list[Demande] = []

    def repondre(self, fournisseur: str, statut: int, corps: Any) -> None:
        brut = corps if isinstance(corps, bytes) else _json(corps)
        self.reponses[fournisseur] = Simule(statut, brut)

    def couper(self, *fournisseurs: str) -> None:
        for fournisseur in fournisseurs or FOURNISSEURS:
            self.reponses[fournisseur] = Coupure

    def vers(self, fournisseur: str) -> list[Demande]:
        return [d for d in self.demandes if d.fournisseur == fournisseur]

    @property
    def inconnues(self) -> list[str]:
        return [d.url for d in self.demandes if d.fournisseur is None]

    def servir(self, requete: Any, synchrone: bool) -> Simule | type[Coupure]:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            sur_la_boucle = False
        else:
            sur_la_boucle = True
        fournisseur = ADRESSES.get((requete.url.host, requete.url.path))
        entetes = {k.lower(): v for k, v in requete.headers.items()}
        self.demandes.append(
            Demande(fournisseur, str(requete.url), entetes, synchrone, sur_la_boucle)
        )
        if fournisseur is None:
            return Simule(404, _json({"error": "adresse inconnue du faux réseau"}))
        if fournisseur in ("anthropic", "deepseek"):
            attendue = SECRETS[VARIABLES_CLE[fournisseur]]
            portee = entetes.get("x-api-key") or entetes.get("authorization", "")
            if attendue not in portee:
                corps = {"type": "error", "error": {"type": "authentication_error"}}
                return Simule(401, _json(corps))
        return self.reponses[fournisseur]


def _reponse(module: Any, requete: Any, simule: Simule | type[Coupure]) -> Any:
    if simule is Coupure:
        raise module.ConnectError("Connection refused", request=requete)
    assert isinstance(simule, Simule)
    entetes = {"content-type": "application/json"}
    return module.Response(simule.statut, content=simule.corps, headers=entetes, request=requete)


@pytest.fixture(autouse=True)
def reseau(monkeypatch: pytest.MonkeyPatch) -> Reseau:
    faux = Reseau()
    for module in (httpx, httpx2):

        async def asynchrone(self: Any, requete: Any, module: Any = module) -> Any:
            return _reponse(module, requete, faux.servir(requete, synchrone=False))

        def synchrone(self: Any, requete: Any, module: Any = module) -> Any:
            return _reponse(module, requete, faux.servir(requete, synchrone=True))

        monkeypatch.setattr(module.AsyncHTTPTransport, "handle_async_request", asynchrone)
        monkeypatch.setattr(module.HTTPTransport, "handle_request", synchrone)
    return faux


# --- Environnement, graphe et aides -------------------------------------------------------------


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[pytest.MonkeyPatch]:
    """Clés et réglages de modèles retirés, données dans `tmp_path`, `config` rechargé."""
    with monkeypatch.context() as m:
        for nom in (*VARIABLES_CLE.values(), "CONSTAT_MODELES_PERMIS", "CONSTAT_MODEL"):
            m.delenv(nom, raising=False)
        m.setenv("CONSTAT_DATA_DIR", str(tmp_path))
        importlib.reload(config)
        # Le rechargement rend leurs défauts aux réglages que `conftest` coupe.
        m.setattr(config, "POINT_DE_CACHE", "non")
        for decision in ("NATURE", "MEMOIRE", "SKILL", "SENSIBLE", "ROLE", "ADDITIVITE"):
            m.setattr(config, f"JEV_{decision}", "coupe", raising=False)
        m.setattr(config, "JEV_COMPOSITION", "coupe", raising=False)
        try:
            yield m
        finally:
            m.undo()
            importlib.reload(config)


def poser_cles(env: pytest.MonkeyPatch, *fournisseurs: str) -> None:
    for fournisseur in fournisseurs or FOURNISSEURS:
        nom = VARIABLES_CLE[fournisseur]
        env.setenv(nom, SECRETS[nom])


@pytest.fixture
def graphe(tmp_path: Path) -> Any:
    return build_graphe_projet(tmp_path)


def agir(graphe: Any, **entree: Any) -> dict[str, Any]:
    return asyncio.run(graphe.ainvoke(entree))


def reussite(sortie: dict[str, Any]) -> Any:
    assert sortie["ok"] is True, sortie
    return sortie["resultat"]


def echec(sortie: dict[str, Any]) -> str:
    assert sortie["ok"] is False, sortie
    erreur = sortie["erreur"]
    assert isinstance(erreur, str) and erreur.strip()
    assert "Action inconnue" not in erreur and "Argument manquant" not in erreur, erreur
    return erreur


def catalogue(graphe: Any, fournisseur: str, actualiser: bool = False) -> dict[str, Any]:
    resultat = reussite(
        agir(graphe, action="catalogue_fournisseur", fournisseur=fournisseur, actualiser=actualiser)
    )
    assert resultat["fournisseur"] == fournisseur
    return resultat


def definir_actifs(graphe: Any, fournisseur: str, actifs: Any) -> dict[str, Any]:
    return agir(graphe, action="definir_modeles_actifs", fournisseur=fournisseur, actifs=actifs)


def par_id(entrees: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {e["id"]: e for e in entrees}


def classe(erreur: Any) -> str:
    assert isinstance(erreur, dict), erreur
    assert erreur["classe"] in erreurs.REESSAYABLE, erreur
    return erreur["classe"]


def liste(graphe: Any) -> dict[str, Any]:
    return reussite(agir(graphe, action="lister_modeles"))


def propose(graphe: Any, id_: str) -> bool:
    """Le modèle est proposé aux sélecteurs : listé, permis, non inactif, et dans `modeles_permis`."""
    entree = par_id(liste(graphe)["modeles"]).get(id_)
    listee = entree is not None and entree["permis"] is True and entree.get("actif") is not False
    dans_permis = id_ in reussite(agir(graphe, action="modeles_permis"))
    assert listee == dans_permis, (id_, entree, dans_permis)
    return listee


def permis(id_: str) -> bool:
    try:
        return modeles.controler(id_) == id_
    except ErreurProjet:
        return False


def entrees_utilisateur(racine: Path) -> dict[str, dict[str, Any]]:
    chemin = racine / "modeles.json"
    if not chemin.is_file():
        return {}
    return par_id(json.loads(chemin.read_text(encoding="utf-8")))


def prix_connus(prix: Any) -> dict[str, float]:
    return {k: v for k, v in (prix or {}).items() if v is not None}


def date_entre(texte: Any, avant: datetime, apres: datetime) -> None:
    assert isinstance(texte, str) and texte, texte
    moment = datetime.fromisoformat(texte)
    assert moment.tzinfo is not None, texte
    assert avant.replace(microsecond=0) <= moment <= apres, (avant, texte, apres)


def actualise(graphe: Any, fournisseur: str) -> dict[str, Any]:
    resultat = catalogue(graphe, fournisseur, actualiser=True)
    assert resultat["erreur"] is None, resultat
    assert resultat["modeles"], resultat
    return resultat


# --- Catalogue d'un fournisseur -----------------------------------------------------------------


def test_le_catalogue_d_anthropic_lit_les_niveaux_de_capabilities_effort_et_le_prix_livre(
    graphe, reseau, env
):
    # Bug attrapé : `id` sans le préfixe `anthropic:` (inutilisable par `init_chat_model`) ; un
    # niveau `supported: false` gardé (erreur 400 à l'appel) ; le prix du manifeste livré oublié
    # pour Haiku, ou un prix inventé pour Opus ; `outils` laissé inconnu pour un modèle Claude.
    poser_cles(env, "anthropic")

    resultat = actualise(graphe, "anthropic")

    entrees = par_id(resultat["modeles"])
    assert set(entrees) == {ID_OPUS, ID_FABLE, ID_HAIKU}
    opus, fable, haiku = entrees[ID_OPUS], entrees[ID_FABLE], entrees[ID_HAIKU]
    assert (opus["nom"], opus["contexte"], opus["outils"]) == ("Claude Opus 5.5", 1_000_000, True)
    assert opus["niveaux_reflexion"] == ["low", "medium", "high", "xhigh", "max"]
    assert fable["niveaux_reflexion"] == ["low", "medium", "high", "max"]
    assert haiku["niveaux_reflexion"] == []
    # Spec 82 : Opus 5.5 n'a pas de prix dans le manifeste livré ; sa fiche relevée le donne.
    fiche_opus = modeles.fiche(ID_OPUS)
    assert fiche_opus is not None
    assert prix_connus(opus.get("prix")) == pytest.approx(fiche_opus["prix"])
    assert prix_connus(haiku.get("prix")) == LIVRES[ID_HAIKU]["prix"]
    assert all(e["outils"] is True for e in entrees.values())
    (demande,) = reseau.vers("anthropic")
    assert not demande.synchrone
    assert reseau.inconnues == []


def test_le_catalogue_d_openrouter_lit_outils_niveaux_defaut_et_prix_par_million(
    graphe, reseau, env
):
    # Bug attrapé : `none` gardé comme niveau ; niveaux dans l'ordre de l'API au lieu de `low` à
    # `max` ; défaut ignoré ; sans champ `reasoning`, aucun niveau alors que `reasoning` est
    # accepté (ou des niveaux pour un modèle sans réflexion) ; prix laissé par token (un million
    # de fois trop bas) ; `outils` vrai pour un modèle sans `tools`.
    poser_cles(env, "openrouter")

    entrees = par_id(actualise(graphe, "openrouter")["modeles"])

    sonnet = entrees[ID_OR_SONNET]
    assert "Claude Sonnet 5.5" in sonnet["nom"]
    assert (sonnet["contexte"], sonnet["outils"]) == (1_000_000, True)
    assert sonnet["niveaux_reflexion"] == ["low", "medium", "high", "xhigh", "max"]
    assert sonnet["reflexion_defaut"] == "high"
    assert prix_connus(sonnet["prix"]) == pytest.approx(
        {"entree": 2.0, "sortie": 10.0, "cache_lu": 0.1}
    )
    haiku = entrees[ID_OR_HAIKU]
    assert haiku["niveaux_reflexion"] == ["low", "medium", "high"]
    assert haiku["reflexion_defaut"] == "medium"
    assert prix_connus(haiku["prix"]) == pytest.approx({"entree": 1.0, "sortie": 5.0})
    deepseek = entrees[ID_OR_DEEPSEEK]
    assert deepseek["niveaux_reflexion"] == ["low", "medium", "high"]
    assert deepseek.get("reflexion_defaut") is None
    assert prix_connus(deepseek["prix"]) == pytest.approx({"entree": 0.27, "sortie": 1.1})
    llama = entrees[ID_OR_SANS_OUTILS]
    assert (llama["outils"], llama["niveaux_reflexion"]) == (False, [])
    assert llama.get("reflexion_defaut") is None
    assert len(entrees) == len(REPONSE_OPENROUTER["data"])


def test_le_catalogue_de_deepseek_a_des_outils_inconnus_sans_prix_ni_niveaux(graphe, reseau, env):
    # Bug attrapé : `outils` mis à faux (le modèle ne s'activerait plus) ou à vrai (affirmé sans
    # preuve) ; des niveaux ou un prix inventés ; `id` sans le préfixe `deepseek:`.
    poser_cles(env, "deepseek")

    entrees = par_id(actualise(graphe, "deepseek")["modeles"])

    assert set(entrees) == {ID_DS_CHAT, ID_DS_REASONER}
    for entree in entrees.values():
        assert entree["outils"] is None
        assert entree["niveaux_reflexion"] == []
        assert prix_connus(entree.get("prix")) == {}
        assert isinstance(entree["nom"], str) and entree["nom"].strip()
    (demande,) = reseau.vers("deepseek")
    assert demande.url.startswith("https://api.deepseek.com/models")


def test_un_modele_aux_outils_inconnus_s_active_avec_un_cache_automatique(graphe, tmp_path, env):
    # Bug attrapé : `outils` inconnu traité comme faux (aucun modèle DeepSeek activable) ; un
    # cache `explicite` posé sur un modèle qui n'est pas Claude.
    poser_cles(env, "deepseek")
    actualise(graphe, "deepseek")
    assert not permis(ID_DS_REASONER)

    reussite(definir_actifs(graphe, "deepseek", [ID_DS_CHAT, ID_DS_REASONER]))

    entree = entrees_utilisateur(tmp_path)[ID_DS_REASONER]
    assert (entree["statut"], entree["actif"], entree["cache"]) == ("courant", True, "automatique")
    assert entree["origine"] == "catalogue"
    assert permis(ID_DS_REASONER)
    assert propose(graphe, ID_DS_REASONER)


def test_le_catalogue_est_garde_avec_sa_date_et_relu_sans_reseau(graphe, reseau, tmp_path, env):
    # Bug attrapé : le catalogue gardé en mémoire seulement (perdu au redémarrage) ; relu, il
    # rappelle le réseau ; la date manque ou change à la relecture ; actualiser un fournisseur
    # efface celui d'un autre ; un fournisseur jamais demandé lève au lieu de rendre une liste vide.
    poser_cles(env)
    avant = datetime.now(UTC)
    anthropic = actualise(graphe, "anthropic")
    actualise(graphe, "openrouter")
    apres = datetime.now(UTC)
    date_entre(anthropic["mis_a_jour"], avant, apres)
    texte = (tmp_path / "catalogue.json").read_text(encoding="utf-8")
    json.loads(texte)
    assert anthropic["mis_a_jour"] in texte
    assert all(e["id"] in texte for e in anthropic["modeles"])

    actualise(graphe, "openrouter")
    reseau.couper()
    demandes = len(reseau.demandes)
    relu = catalogue(build_graphe_projet(tmp_path), "anthropic")

    assert len(reseau.demandes) == demandes
    assert relu["erreur"] is None
    assert relu["mis_a_jour"] == anthropic["mis_a_jour"]
    assert relu["modeles"] == anthropic["modeles"]
    jamais = catalogue(graphe, "deepseek")
    assert (jamais["modeles"], jamais["mis_a_jour"], jamais["erreur"]) == ([], None, None)
    assert len(reseau.demandes) == demandes


PANNES: list[tuple[str, Callable[[Reseau], None], str | None]] = [
    ("openrouter", lambda r: r.couper("openrouter"), "reseau"),
    (
        "openrouter",
        lambda r: r.repondre("openrouter", 503, {"error": "indisponible"}),
        "fournisseur",
    ),
    (
        "deepseek",
        lambda r: r.repondre("deepseek", 401, {"error": {"message": "bad key"}}),
        "cle_refusee",
    ),
    ("openrouter", lambda r: r.repondre("openrouter", 200, b"<html>pas du json"), None),
    ("openrouter", lambda r: r.repondre("openrouter", 200, {"data": "pas une liste"}), None),
]


@pytest.mark.parametrize(
    ("fournisseur", "panne", "attendue"),
    PANNES,
    ids=["coupure", "erreur-503", "cle-refusee", "pas-du-json", "forme-inattendue"],
)
def test_une_panne_garde_le_dernier_catalogue_et_rend_une_erreur_classee(
    graphe, reseau, tmp_path, env, fournisseur, panne, attendue
):
    # Bug attrapé : une panne vide le catalogue affiché ou écrase `catalogue.json` ; l'exception
    # remonte au lieu d'un message classé ; une coupure classée « clé refusée » ; une réponse
    # illisible donne un catalogue vide sans erreur.
    poser_cles(env, fournisseur)
    bon = actualise(graphe, fournisseur)
    contenu = (tmp_path / "catalogue.json").read_bytes()

    panne(reseau)
    resultat = catalogue(graphe, fournisseur, actualiser=True)

    obtenue = classe(resultat["erreur"])
    if attendue is not None:
        assert obtenue == attendue
    assert resultat["modeles"] == bon["modeles"]
    assert resultat["mis_a_jour"] == bon["mis_a_jour"]
    assert (tmp_path / "catalogue.json").read_bytes() == contenu


def test_une_panne_sans_catalogue_precedent_rend_une_liste_vide_et_l_erreur(graphe, reseau, env):
    # Bug attrapé : sans catalogue gardé, la panne lève (rubrique cassée) ou écrit un catalogue
    # vide daté (affiché « à jour » alors que rien n'a été lu).
    poser_cles(env, "openrouter")
    reseau.couper("openrouter")

    resultat = catalogue(graphe, "openrouter", actualiser=True)

    assert classe(resultat["erreur"]) == "reseau"
    assert (resultat["modeles"], resultat["mis_a_jour"]) == ([], None)
    assert len(reseau.vers("openrouter")) >= 1


@pytest.mark.parametrize("fournisseur", FOURNISSEURS)
def test_sans_cle_le_catalogue_n_interroge_pas_le_reseau_et_rend_cle_absente(
    graphe, reseau, env, fournisseur
):
    # Bug attrapé : la requête part sans clé (401 classé « clé refusée », ou catalogue public
    # d'OpenRouter lu alors que la rubrique renvoie à Clés) ; aucune erreur rendue.
    autres = [f for f in FOURNISSEURS if f != fournisseur]
    poser_cles(env, *autres)

    resultat = catalogue(graphe, fournisseur, actualiser=True)

    assert classe(resultat["erreur"]) == "cle_absente"
    assert resultat["modeles"] == []
    assert reseau.demandes == []


def test_un_fournisseur_inconnu_est_refuse_sans_reseau(graphe, reseau, tmp_path, env):
    # Bug attrapé : un fournisseur hors des trois ouvre une adresse construite à partir de
    # l'entrée, ou écrit une section inconnue dans `catalogue.json` ou `modeles.json`.
    poser_cles(env)
    actualise(graphe, "openrouter")
    demandes = len(reseau.demandes)
    avant = {p.name: p.read_bytes() for p in tmp_path.glob("*.json")}

    for fournisseur in ("mistral", "", "../anthropic"):
        sortie = agir(
            graphe, action="catalogue_fournisseur", fournisseur=fournisseur, actualiser=True
        )
        echec(sortie)
        echec(definir_actifs(graphe, fournisseur, []))

    assert len(reseau.demandes) == demandes
    assert {p.name: p.read_bytes() for p in tmp_path.glob("*.json")} == avant


# --- Activer et désactiver ----------------------------------------------------------------------


def test_activer_un_modele_anthropic_ecrit_son_entree_et_le_rend_permis_sans_recharger(
    graphe, projet, tmp_path, env
):
    # Bug attrapé : modèles permis figés à l'import (activé, il reste refusé jusqu'au
    # redémarrage) ; `reflexion_liee`, `choix_outil: false` ou `cache: explicite` oubliés (erreur
    # 400 d'Opus sur un choix d'outil forcé, réflexion renvoyée) ; niveaux non recopiés ; une
    # entrée que `valider` refuse (tout `modeles.json` ignoré) ; l'entrée de l'utilisateur écrasée ;
    # `capacites` qui lit le profil du paquet avant l'entrée.
    perso = {"id": "openrouter:essai/perso", "nom": "Perso", "statut": "courant", "cache": "aucun"}
    (tmp_path / "modeles.json").write_text(json.dumps([perso]), encoding="utf-8")
    poser_cles(env, "anthropic", "openrouter")  # spec 72 : `perso` permis si OpenRouter connecté
    actualise(graphe, "anthropic")
    assert not permis(ID_OPUS)
    assert not propose(graphe, ID_OPUS)

    reussite(definir_actifs(graphe, "anthropic", [ID_OPUS, ID_FABLE, ID_HAIKU]))

    ecrites = entrees_utilisateur(tmp_path)
    opus = ecrites[ID_OPUS]
    assert opus["nom"] == "Claude Opus 5.5"
    assert (opus["statut"], opus["actif"], opus["origine"]) == ("courant", True, "catalogue")
    assert (opus["cache"], opus["reflexion_liee"], opus["choix_outil"]) == (
        "explicite",
        True,
        False,
    )
    assert opus["niveaux_reflexion"] == ["low", "medium", "high", "xhigh", "max"]
    assert prix_connus(opus.get("prix")) == {}
    assert {k: ecrites[perso["id"]].get(k) for k in perso} == perso
    assert liste(graphe)["fichier_utilisateur"] == "lu"
    assert permis(ID_OPUS) and permis(ID_FABLE) and permis(perso["id"])
    assert propose(graphe, ID_OPUS) and propose(graphe, perso["id"])
    reussite(agir(graphe, action="definir_modele_projet", projet=projet.id, modele=ID_OPUS))
    capacites = modeles.capacites(ID_OPUS)
    assert capacites["choix_outil"] is False
    assert modeles.capacites(ID_FABLE)["niveaux_raisonnement"] == ["low", "medium", "high", "max"]


def test_activer_un_modele_d_openrouter_regle_cache_et_choix_d_outil_selon_qu_il_est_claude(
    graphe, tmp_path, env
):
    # Bug attrapé : un Claude passé par OpenRouter (`openrouter:anthropic/`) pris pour un autre
    # modèle (cache automatique, choix d'outil forcé refusé) ; `reflexion_liee` posé hors
    # `anthropic:` ; un modèle non Claude privé du choix d'outil ; prix du catalogue non recopié.
    poser_cles(env, "openrouter")
    actualise(graphe, "openrouter")

    reussite(definir_actifs(graphe, "openrouter", [ID_OR_SONNET, ID_OR_HAIKU, ID_OR_DEEPSEEK]))

    ecrites = entrees_utilisateur(tmp_path)
    haiku, deepseek = ecrites[ID_OR_HAIKU], ecrites[ID_OR_DEEPSEEK]
    assert (haiku["cache"], haiku["choix_outil"]) == ("explicite", False)
    assert haiku.get("reflexion_liee") is not True
    assert haiku["niveaux_reflexion"] == ["low", "medium", "high"]
    assert prix_connus(haiku["prix"]) == pytest.approx({"entree": 1.0, "sortie": 5.0})
    assert deepseek["cache"] == "automatique"
    assert deepseek.get("choix_outil") is not False
    assert deepseek.get("reflexion_liee") is not True
    assert {haiku["origine"], deepseek["origine"]} == {"catalogue"}
    assert permis(ID_OR_HAIKU) and permis(ID_OR_DEEPSEEK) and permis(ID_OR_SONNET)


def test_desactiver_un_modele_livre_le_retire_des_permis_et_des_listes_et_le_reactiver_le_rend(
    graphe, tmp_path, env
):
    # Bug attrapé : la désactivation n'écrit rien pour un modèle livré (sans entrée de
    # l'utilisateur) ; l'entrée créée remplace la livrée sans son prix ; la liste d'un fournisseur
    # désactive ceux des autres ; le modèle reste proposé ou permis ; réactivé, il reste exclu.
    poser_cles(env)  # spec 72 : seul un fournisseur connecté a des modèles permis
    assert permis(ID_HAIKU) and propose(graphe, ID_HAIKU)

    reussite(definir_actifs(graphe, "anthropic", []))

    assert entrees_utilisateur(tmp_path)[ID_HAIKU]["actif"] is False
    assert liste(graphe)["fichier_utilisateur"] == "lu"
    assert not permis(ID_HAIKU)
    assert not propose(graphe, ID_HAIKU)
    assert permis(ID_DS_CHAT) and propose(graphe, ID_DS_CHAT)
    assert permis(ID_OR_SONNET)

    reussite(definir_actifs(graphe, "anthropic", [ID_HAIKU]))

    assert permis(ID_HAIKU) and propose(graphe, ID_HAIKU)
    rendu = par_id(liste(graphe)["modeles"])[ID_HAIKU]
    assert prix_connus(rendu["prix"]) == LIVRES[ID_HAIKU]["prix"]


def test_un_modele_sans_outils_un_id_inconnu_et_la_desactivation_du_defaut_sont_refuses(
    graphe, tmp_path, env
):
    # Bug attrapé : un modèle sans appel d'outils activé (la conversation ne pourrait plus
    # interroger) ; un `id` inventé écrit dans `modeles.json` ; le modèle par défaut désactivé
    # (plus aucun modèle pour le harnais) ; un refus qui écrit quand même une partie de la liste.
    assert config.MODEL == ID_OR_SONNET
    poser_cles(env, "openrouter")
    actualise(graphe, "openrouter")
    reussite(definir_actifs(graphe, "openrouter", [ID_OR_SONNET, ID_OR_DEEPSEEK]))
    fichier = (tmp_path / "modeles.json").read_bytes()

    assert "outils" in echec(
        definir_actifs(graphe, "openrouter", [ID_OR_SONNET, ID_OR_SANS_OUTILS])
    )
    echec(definir_actifs(graphe, "openrouter", [ID_OR_SONNET, "openrouter:inconnu/modele-qzx"]))
    assert "défaut" in echec(definir_actifs(graphe, "openrouter", [ID_OR_DEEPSEEK])).lower()
    echec(definir_actifs(graphe, "openrouter", "pas-une-liste"))

    assert (tmp_path / "modeles.json").read_bytes() == fichier
    assert not permis(ID_OR_SANS_OUTILS)
    assert permis(ID_OR_SONNET) and permis(ID_OR_DEEPSEEK)


def test_constat_modeles_permis_pose_l_emporte_sur_les_modeles_actifs(graphe, tmp_path, env):
    # Bug attrapé : la liste fixée par l'environnement ignorée dès qu'un modèle est activé, ou un
    # modèle désactivé retiré d'une liste que l'environnement impose.
    livre_haiku = LIVRES[ID_HAIKU]
    opus = {
        "id": ID_OPUS,
        "nom": "Claude Opus 5.5",
        "statut": "courant",
        "actif": True,
        "cache": "explicite",
        "reflexion_liee": True,
        "choix_outil": False,
        "niveaux_reflexion": ["low", "medium", "high"],
        "origine": "catalogue",
    }
    entrees = [livre_haiku | {"actif": False}, opus]
    (tmp_path / "modeles.json").write_text(json.dumps(entrees), encoding="utf-8")
    poser_cles(env)  # spec 72 : seul un fournisseur connecté a des modèles permis
    assert (permis(ID_OPUS), permis(ID_HAIKU)) == (True, False)

    env.setenv("CONSTAT_MODELES_PERMIS", f"{ID_OR_SONNET},{ID_HAIKU}")
    importlib.reload(config)

    assert (permis(ID_OPUS), permis(ID_HAIKU), permis(ID_OR_SONNET)) == (False, True, True)
    assert sorted(reussite(agir(graphe, action="modeles_permis"))) == sorted(
        [ID_OR_SONNET, ID_HAIKU]
    )


# --- Fil, projet et assistant -------------------------------------------------------------------


class FauxModeleOutils(BaseChatModel):
    """Rend les réponses prévues, puis « Réponse de <nom>. ». Garde appels et arguments de
    `bind_tools`. `profile` est réglable : celui que le paquet d'intégration porterait."""

    reponses: list[AIMessage] = Field(default_factory=list)
    nom: str = "faux"
    appels: int = 0
    kwargs_bind: list[dict[str, Any]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "faux-modele-catalogue"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "FauxModeleOutils":
        self.kwargs_bind.append(dict(kwargs))
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        self.appels += 1
        reponse = self.reponses.pop(0) if self.reponses else AIMessage(f"Réponse de {self.nom}.")
        return ChatResult(generations=[ChatGeneration(message=reponse)])


class Fabrique:
    """Remplace `init_chat_model` : un faux par `id` demandé, créé une fois."""

    def __init__(self) -> None:
        self.modeles: dict[str, FauxModeleOutils] = {}

    def __call__(self, nom: str, **kwargs: Any) -> FauxModeleOutils:
        return self.modeles.setdefault(nom, FauxModeleOutils(nom=nom))


@pytest.fixture
def fabrique(monkeypatch: pytest.MonkeyPatch) -> Fabrique:
    faux = Fabrique()
    for module in (agents, assistant, graph, modeles):
        monkeypatch.setattr(module, "init_chat_model", faux)
    return faux


def question(projet: str, **etat: Any) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": "CA par ville ?"}], "projet": projet, **etat}


@pytest.mark.parametrize("porte_par", ["fil", "projet"])
def test_un_fil_ou_un_projet_dont_le_modele_devient_inactif_recoit_modele_indisponible(
    graphe, projet, fabrique, env, porte_par
):
    # Bug attrapé : le modèle désactivé reste appelé (liste des permis gardée en mémoire, ou
    # modèle gardé en cache par le fil) ; la réponse n'est pas la phrase fixe.
    poser_cles(env, "anthropic")
    actualise(graphe, "anthropic")
    reussite(definir_actifs(graphe, "anthropic", [ID_OPUS, ID_HAIKU]))
    defaut = FauxModeleOutils(nom="defaut")
    agent = build_agent(defaut, InMemorySaver(), racine=projet.racine)
    fil: RunnableConfig = {"configurable": {"thread_id": "fil-1"}}
    if porte_par == "projet":
        reussite(agir(graphe, action="definir_modele_projet", projet=projet.id, modele=ID_OPUS))
        entree = question(projet.id)
    else:
        entree = question(projet.id, modele=ID_OPUS)

    premier = agent.invoke(entree, fil)
    assert str(premier["messages"][-1].content) == f"Réponse de {ID_OPUS}."
    reussite(definir_actifs(graphe, "anthropic", [ID_HAIKU]))
    second = agent.invoke(entree, fil)

    assert second["messages"][-1].content == modeles.MODELE_INDISPONIBLE
    assert (fabrique.modeles[ID_OPUS].appels, defaut.appels) == (1, 0)


CSV_VENTES = b"ville,mois,ca\nQuimper,2026-01,120\nBrest,2026-01,60\n"
DOC = {
    "titre": "Ventes",
    "description": "Chiffre d'affaires mensuel.",
    "grain": "une ligne = une ville pour un mois",
    "colonnes": [
        {"nom": "ca", "libelle": "CA", "description": "CA du mois.", "unite": "k€"},
        {"nom": "ville", "libelle": "Ville", "description": "Ville.", "unite": ""},
    ],
}


def test_un_assistant_dont_le_modele_porte_choix_outil_false_n_impose_pas_d_outil(
    graphe, tmp_path, env
):
    # Bug attrapé : seul le profil du paquet est lu (il ne dit pas qu'Opus refuse un choix
    # d'outil forcé) : `tool_choice="proposer"` part et Opus rend une erreur 400 ; ou le choix
    # n'est plus imposé à aucun modèle.
    poser_cles(env, "anthropic")
    actualise(graphe, "anthropic")
    reussite(definir_actifs(graphe, "anthropic", [ID_OPUS, ID_HAIKU]))
    id_projet = projets.creer_projet(tmp_path, "Ventes")["id"]
    projets.ajouter_source(tmp_path, id_projet, "ventes.csv", CSV_VENTES)
    vus: dict[str, list[Any]] = {}
    for id_modele in (ID_DS_CHAT, ID_OPUS):
        env.setattr(config, "MODEL", id_modele)
        appel = {"name": "proposer", "args": DOC, "id": "appel-1", "type": "tool_call"}
        faux = FauxModeleOutils(reponses=[AIMessage(content="", tool_calls=[appel])])
        faux.profile = {"tool_calling": True, "tool_choice": True}
        entree = {"assistant": "documenter", "projet": id_projet, "cible": "ventes"}

        sortie = assistant.build_assistant(faux, racine=tmp_path).invoke(entree)

        assert sortie["etat"] == "propose", sortie
        vus[id_modele] = [k.get("tool_choice") for k in faux.kwargs_bind]

    assert vus == {ID_DS_CHAT: ["proposer"], ID_OPUS: [None]}


# --- Secrets et boucle --------------------------------------------------------------------------


def fragments(secret: str, taille: int = 8) -> set[str]:
    """Tous les morceaux de `taille` caractères : une clé coupée reste une fuite."""
    return {secret[i : i + taille] for i in range(len(secret) - taille + 1)}


def en_texte(objet: Any) -> str:
    return json.dumps(objet, ensure_ascii=False, default=str)


def test_aucune_cle_dans_catalogue_json_les_fichiers_les_sorties_les_traces_ni_les_journaux(
    graphe, reseau, tmp_path, env, caplog
):
    # Bug attrapé : la clé recopiée dans une entrée, dans `catalogue.json`, dans le message
    # d'une erreur (corps d'un 401 qui la répète, même coupée), dans la sortie tracée d'une
    # action ou dans un journal (client créé avec la clé et journalisé).
    caplog.set_level(logging.DEBUG)
    poser_cles(env)
    sorties: list[Any] = []
    entrees: list[dict[str, Any]] = []

    def tracer(**entree: Any) -> dict[str, Any]:
        sortie = agir(graphe, **entree)
        entrees.append(entree)
        sorties.append(sortie)
        return sortie

    for fournisseur in FOURNISSEURS:
        tracer(action="catalogue_fournisseur", fournisseur=fournisseur, actualiser=True)
    reussite(tracer(action="definir_modeles_actifs", fournisseur="anthropic", actifs=[ID_OPUS]))
    reussite(tracer(action="lister_modeles"))
    secret = SECRETS["ANTHROPIC_API_KEY"]
    echo = {"error": {"type": "authentication_error", "message": f"invalid key {secret[:20]}…"}}
    reseau.repondre("anthropic", 401, echo)
    refus = reussite(
        tracer(action="catalogue_fournisseur", fournisseur="anthropic", actualiser=True)
    )

    assert classe(refus["erreur"]) == "cle_refusee"
    assert all(reussite(s)["erreur"] is None for s in sorties[:3])
    fichiers = "\n".join(
        p.read_text(encoding="utf-8", errors="replace") for p in tmp_path.rglob("*") if p.is_file()
    )
    assert "catalogue.json" in {p.name for p in tmp_path.iterdir()}
    textes = {
        "fichiers": fichiers,
        "sorties": en_texte(sorties),
        "traces": en_texte(
            [traces.masquer(e) for e in entrees] + [traces.masquer(s) for s in sorties]
        ),
        "journaux": caplog.text,
    }
    for nom, valeur in SECRETS.items():
        for morceau in fragments(valeur):
            for lieu, texte in textes.items():
                assert morceau not in texte, (nom, lieu, morceau)


def sous_surveillance[T](lancer: Callable[[], Coroutine[Any, Any, T]]) -> T:
    """`asyncio.run(lancer())`, `blockbuster` actif pendant toute la boucle seulement."""
    surveillant = blockbuster.BlockBuster()
    surveillant.activate()
    try:
        return asyncio.run(lancer())
    finally:
        surveillant.deactivate()


def test_actualiser_et_activer_ne_bloquent_pas_la_boucle(graphe, reseau, env):
    # Bug attrapé : un client HTTP synchrone appelé sur la boucle du serveur (tout le serveur
    # attend le fournisseur) ; `catalogue.json` ou `modeles.json` lu ou écrit sur la boucle.
    poser_cles(env)
    # Réchauffage hors surveillance : la première création d'un client du SDK `anthropic`
    # importe `truststore`, dont l'import lit un fichier du système sur macOS
    # (`platform.mac_ver`, une seule fois par processus). Sans lui, le verdict dépendrait des
    # tests passés avant dans le même processus. Il n'appelle aucune fonction de l'app.
    anthropic.AsyncAnthropic(api_key="sk-rechauffage-sans-usage")

    for fournisseur in FOURNISSEURS:
        entree = {"action": "catalogue_fournisseur", "fournisseur": fournisseur, "actualiser": True}
        sortie = sous_surveillance(lambda entree=entree: graphe.ainvoke(entree))
        resultat = reussite(sortie)
        assert resultat["erreur"] is None and resultat["modeles"], resultat
    lu = {"action": "catalogue_fournisseur", "fournisseur": "anthropic", "actualiser": False}
    assert reussite(sous_surveillance(lambda: graphe.ainvoke(lu)))["modeles"]
    activer = {"action": "definir_modeles_actifs", "fournisseur": "anthropic", "actifs": [ID_OPUS]}
    reussite(sous_surveillance(lambda: graphe.ainvoke(activer)))

    assert {d.fournisseur for d in reseau.demandes} == set(FOURNISSEURS)
    assert [d.url for d in reseau.demandes if d.synchrone and d.sur_la_boucle] == []


# --- Relecture : périmètre de la désactivation, assistants, avertissements ----------------------


def test_une_entree_ecrite_a_la_main_survit_a_une_bascule_du_volet(graphe, tmp_path, env):
    # Bug attrapé : tout `id` du préfixe absent de `actifs` désactivé, dont une entrée que
    # l'utilisateur a écrite à la main et que le catalogue ne liste pas.
    perso = {
        "id": "openrouter:perso/mon-modele",
        "nom": "Mon",
        "statut": "courant",
        "cache": "aucun",
    }
    (tmp_path / "modeles.json").write_text(json.dumps([perso]), encoding="utf-8")
    poser_cles(env, "openrouter")
    actualise(graphe, "openrouter")

    reussite(definir_actifs(graphe, "openrouter", [ID_OR_SONNET, ID_OR_HAIKU]))

    assert entrees_utilisateur(tmp_path)[perso["id"]].get("actif") is not False
    assert permis(perso["id"]) and propose(graphe, perso["id"])


def test_un_modele_livre_que_le_catalogue_ne_liste_pas_n_est_pas_desactive(
    graphe, reseau, tmp_path, env
):
    # Bug attrapé : Haiku, livré mais absent de la réponse de l'API (ou coupé par la borne de
    # taille), reçoit `actif: false` dès qu'on coche Opus.
    poser_cles(env, "anthropic")
    reseau.repondre(
        "anthropic", 200, {"data": [modele_anthropic("claude-opus-5-5", "Opus", NIVEAUX)]}
    )
    actualise(graphe, "anthropic")

    reussite(definir_actifs(graphe, "anthropic", [ID_OPUS]))

    assert permis(ID_HAIKU) and permis(ID_OPUS)
    assert entrees_utilisateur(tmp_path).get(ID_HAIKU, {}).get("actif") is not False


def test_un_modele_par_defaut_hors_manifeste_n_empeche_pas_une_bascule(graphe, env):
    # Bug attrapé : `config.MODEL` hors manifeste et hors catalogue (réglé par l'environnement)
    # fait refuser toute bascule du volet de son fournisseur.
    env.setattr(config, "MODEL", "openrouter:perso/defaut-hors-catalogue")
    poser_cles(env, "openrouter")
    actualise(graphe, "openrouter")

    reussite(definir_actifs(graphe, "openrouter", [ID_OR_SONNET, ID_OR_HAIKU]))

    assert permis(ID_OR_HAIKU)


def test_reactiver_un_modele_livre_retire_sa_copie_figee_du_fichier(graphe, tmp_path, env):
    # Bug attrapé : l'entrée livrée recopiée à la désactivation reste dans le fichier de
    # l'utilisateur et masque pour toujours les mises à jour du manifeste livré.
    poser_cles(env, "anthropic")  # spec 72 : seul un fournisseur connecté a des modèles permis
    reussite(definir_actifs(graphe, "anthropic", []))
    assert entrees_utilisateur(tmp_path)[ID_HAIKU]["actif"] is False

    reussite(definir_actifs(graphe, "anthropic", [ID_HAIKU]))

    assert ID_HAIKU not in entrees_utilisateur(tmp_path)
    assert permis(ID_HAIKU)


def test_moins_cher_ignore_les_inactifs_et_les_prix_nuls(tmp_path):
    # Bug attrapé : le test d'une clé part sur un modèle désactivé, ou sur un modèle `:free`.
    def entree(id_: str, prix: dict[str, float], **plus: Any) -> dict[str, Any]:
        base = {"id": id_, "nom": id_, "statut": "courant", "cache": "aucun", "prix": prix}
        return base | plus

    entrees = [
        entree("deepseek:eteint", {"entree": 0.1, "sortie": 0.1}, actif=False),
        entree("deepseek:gratuit", {"entree": 0, "sortie": 0}),
        entree("deepseek:cher", {"entree": 1, "sortie": 2}),
    ]
    (tmp_path / "modeles.json").write_text(json.dumps(entrees), encoding="utf-8")
    assert modeles.moins_cher("deepseek", tmp_path) == "deepseek:cher"
    entrees[2]["actif"] = False
    (tmp_path / "modeles.json").write_text(json.dumps(entrees), encoding="utf-8")
    assert modeles.moins_cher("deepseek", tmp_path) == ID_DS_CHAT


def test_relire_avec_un_modele_du_projet_desactive_rend_modele_indisponible(graphe, tmp_path, env):
    # Bug attrapé : l'assistant `relire` crée et appelle le modèle du projet même désactivé.
    poser_cles(env, "anthropic")
    actualise(graphe, "anthropic")
    reussite(definir_actifs(graphe, "anthropic", [ID_OPUS, ID_HAIKU]))
    id_projet = projets.creer_projet(tmp_path, "Ventes")["id"]
    reussite(agir(graphe, action="definir_modele_projet", projet=id_projet, modele=ID_OPUS))
    reussite(definir_actifs(graphe, "anthropic", [ID_HAIKU]))
    faux = FauxModeleOutils()

    sortie = assistant.build_assistant(faux, racine=tmp_path).invoke(
        {"assistant": "relire", "projet": id_projet, "cible": {"support": "x", "version": 1}}
    )

    assert sortie["etat"] == "refuse"
    assert sortie["rejets"] == [modeles.MODELE_INDISPONIBLE]
    assert faux.appels == 0


def test_invoke_depuis_une_boucle_active_rend_une_erreur_au_lieu_de_lever(graphe, env):
    # Bug attrapé : `asyncio.run` dans une boucle active lève `RuntimeError`, hors des erreurs
    # que le graphe rend.
    async def principale() -> dict[str, Any]:
        entree = {"action": "catalogue_fournisseur", "fournisseur": "deepseek", "actualiser": True}
        return graphe.invoke(entree)

    assert "ainvoke" in echec(asyncio.run(principale()))


def test_une_reponse_demesuree_est_refusee_avec_une_erreur_classee(graphe, reseau, tmp_path, env):
    # Bug attrapé : la réponse entière d'un fournisseur lue sans borne.
    poser_cles(env, "openrouter")
    reseau.repondre("openrouter", 200, b" " * (9 * 1024 * 1024) + b'{"data": []}')

    resultat = catalogue(graphe, "openrouter", actualiser=True)

    classe(resultat["erreur"])
    assert resultat["modeles"] == []
    assert not (tmp_path / "catalogue.json").exists()
