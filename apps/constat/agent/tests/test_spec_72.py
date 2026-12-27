"""Spec 72 : fournisseurs (décision 0021).

Interface éprouvée (fixée par la spec et la consigne d'implémentation) :
- module `constat.fournisseurs` : `REGISTRE`, `connectes(racine)`, `lister(racine)`,
  `variable_cle_personnalisee(id)`, `noms_cles(racine)` ;
- route `POST /constat/fournisseurs/essai` dans l'`app` Starlette de `constat.routes` ;
- actions du graphe `projet` : `lister_fournisseurs`, `ajouter_fournisseur` (`id`, `nom`,
  `adresse`, `cle_requise`), `modifier_adresse` (`id`, `adresse`), `retirer_fournisseur` (`id`) ;
  `catalogue_fournisseur` et `definir_modeles_actifs` (spec 60) pour tout fournisseur configuré.

`constat.fournisseurs` n'est importé que dans le corps des tests (`fournisseurs()`) : tant qu'il
manque, chaque test échoue seul, la collecte passe.

Réseau : seul simulé, au niveau des classes de transport de `httpx` et `httpx2` (même moyen que
`test_catalogue.py`) ; aucune requête ne sort. Les chemins `/chat/completions` rendent une réponse
d'OpenAI. Trousseau : celui en mémoire de `conftest.py`.

Hypothèses prises au-delà de la spec (à confirmer à l'implémentation) :
- `REGISTRE` est un dict `{id: entrée}` ou une liste d'entrées (dicts) ; `sorte` vaut `natif`,
  `prereglage`, `personnalise` ou `fichier` (sans accent) ;
- `connectes(racine)` rend des dicts portant `id` (ou des ids) ; `lister(racine)` et l'action
  `lister_fournisseurs` rendent `{fournisseurs: [cartes avec id, sorte, adresse, locale,
  connecte...], tuiles: [{id, ...}], ...}` ; un doublon de `connexions.json` est signalé sous une
  autre clé que `fournisseurs` et `tuiles` ;
- l'essai rend un corps `{"modeles": n}` ou `{"erreur": classe, "message": phrase}` (code HTTP
  libre) ; ses refus (403, 422) rendent `{"erreur": message}` comme la route des clés ; une
  redirection est de classe `reseau`, comme pour le pilote `compatible` (spec 34) ;
- l'id d'un modèle d'Ollama est `<id du préréglage>:<id du modèle>`.
"""

import asyncio
import importlib
import json
import logging
import os
from collections.abc import Callable, Coroutine, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import httpx2
import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from starlette.testclient import TestClient

from constat import agents, catalogue, config, connexions, erreurs, modeles
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet

blockbuster = pytest.importorskip("blockbuster")

SERVICE = "constat"
LOCALE = "http://localhost:1420"
NATIFS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
}
VARIABLES_PREREGLAGES = (
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "MISTRAL_API_KEY",
    "GROQ_API_KEY",
    "XAI_API_KEY",
)
SERVICES = ("TYPESAFE_API_KEY", "LANGSMITH_API_KEY")
TOUTES = (*NATIFS.values(), *VARIABLES_PREREGLAGES, *SERVICES)
NOMS_PREREGLAGES = {
    "OpenAI",
    "Google Gemini",
    "Mistral",
    "Groq",
    "xAI",
    "Ollama",
    "LM Studio",
}

# Valeurs factices sans mot : un fragment de cinq caractères trouvé dans une sortie est une fuite.
VALEUR = "sk-prx-QzxKmwJhpTrbVfy4f2a"
AUTRE = "sk-oai-WvkPdzXqbNcmLsg9b7c"

PROXY = "mon-proxy"
ADRESSE_PROXY = "https://proxy.exemple.test/v1"
ADRESSE_LOCALE = "http://localhost:8080/v1"
REPONSE_MODELES = {
    "object": "list",
    "data": [
        {"id": "modele-a", "object": "model", "owned_by": "proxy"},
        {"id": "modele-b", "object": "model", "owned_by": "proxy"},
        {"id": "modele-c", "object": "model", "owned_by": "proxy"},
    ],
}
REPONSE_CHAT = "Réponse du fournisseur compatible."


# --- Réseau simulé ------------------------------------------------------------------------------


class Coupure:
    """Marque d'une réponse simulée : connexion refusée (`ConnectError` de la bibliothèque)."""

    def __init__(self, message: str = "Connection refused") -> None:
        self.message = message


@dataclass(frozen=True)
class Simule:
    statut: int
    corps: bytes
    entetes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Demande:
    methode: str
    url: str
    entetes: dict[str, str]
    synchrone: bool
    sur_la_boucle: bool


def _json(objet: Any) -> bytes:
    return json.dumps(objet).encode()


def _sans_requete(url: str) -> str:
    return url.split("?", 1)[0].split("#", 1)[0]


def url_models(adresse: str) -> str:
    return adresse.rstrip("/") + "/models"


def completion() -> Simule:
    message = {"role": "assistant", "content": REPONSE_CHAT}
    corps = {
        "id": "chatcmpl-essai",
        "object": "chat.completion",
        "created": 1,
        "model": "modele-a",
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13},
    }
    return Simule(200, _json(corps))


class Reseau:
    """Faux serveurs : `reponses[url]` (sans paramètres) est un `Simule` ou une `Coupure`."""

    def __init__(self) -> None:
        self.reponses: dict[str, Simule | Coupure] = {}
        self.demandes: list[Demande] = []

    def repondre(
        self, url: str, statut: int, corps: Any, entetes: dict[str, str] | None = None
    ) -> None:
        brut = corps if isinstance(corps, bytes) else _json(corps)
        self.reponses[url] = Simule(statut, brut, dict(entetes or {}))

    def couper(self, url: str, message: str = "Connection refused") -> None:
        self.reponses[url] = Coupure(message)

    def vers(self, url: str) -> list[Demande]:
        return [d for d in self.demandes if _sans_requete(d.url) == url]

    def chats(self) -> list[Demande]:
        return [d for d in self.demandes if _sans_requete(d.url).endswith("/chat/completions")]

    def servir(self, requete: Any, synchrone: bool) -> Simule | Coupure:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            sur_la_boucle = False
        else:
            sur_la_boucle = True
        url = _sans_requete(str(requete.url))
        entetes = {k.lower(): v for k, v in requete.headers.items()}
        self.demandes.append(Demande(requete.method, url, entetes, synchrone, sur_la_boucle))
        if url in self.reponses:
            return self.reponses[url]
        if url.endswith("/chat/completions"):
            return completion()
        return Simule(404, _json({"error": "adresse inconnue du faux réseau"}))


def _reponse(module: Any, requete: Any, simule: Simule | Coupure) -> Any:
    if isinstance(simule, Coupure):
        raise module.ConnectError(simule.message, request=requete)
    entetes = {"content-type": "application/json", **simule.entetes}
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


# --- Environnement ------------------------------------------------------------------------------


def _variables_de_cle() -> set[str]:
    return {n for n in os.environ if n in TOUTES or n.startswith("CONSTAT_CLE_")}


@pytest.fixture(autouse=True)
def environnement(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Clés retirées (le poste peut porter une vraie `OPENAI_API_KEY`), données dans `tmp_path`,
    traces coupées, liste des modèles permis non imposée. Les variables de clé sont photographiées
    et rendues : `cles` écrit dans `os.environ`, ce que `monkeypatch` ne suivrait pas."""
    photo = {n: os.environ[n] for n in _variables_de_cle()}
    for nom in photo:
        os.environ.pop(nom)
    for nom in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "CONSTAT_MODELES_PERMIS"):
        monkeypatch.delenv(nom, raising=False)
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "MAX_CONNEXIONS", 10)
    monkeypatch.setattr(config, "MODELES_PERMIS_FIXES", False)
    try:
        yield
    finally:
        for nom in _variables_de_cle():
            os.environ.pop(nom, None)
        os.environ.update(photo)
        for nom in TOUTES:  # état du dernier test, gardé en mémoire par `modeles`
            modeles.oublier_etat_cle(nom)


def fournisseurs() -> ModuleType:
    return importlib.import_module("constat.fournisseurs")


@pytest.fixture
def cles() -> Iterator[ModuleType]:
    """`constat.cles` rechargé (comme `test_cles.py`) : sans mémoire d'un test précédent."""
    module = importlib.reload(importlib.import_module("constat.cles"))
    yield module
    importlib.reload(module)


@pytest.fixture
def routes(cles: ModuleType) -> ModuleType:
    return importlib.reload(importlib.import_module("constat.routes"))


@pytest.fixture
def client(routes: ModuleType) -> TestClient:
    return TestClient(routes.app, base_url="http://localhost:2024")


# --- Aides --------------------------------------------------------------------------------------


def registre() -> dict[str, dict[str, Any]]:
    brut = fournisseurs().REGISTRE
    entrees = brut.values() if isinstance(brut, dict) else brut
    return {e["id"]: dict(e) for e in entrees}


def prereglage(*, variable: str | None = None, nom: str | None = None) -> dict[str, Any]:
    for entree in registre().values():
        if variable is not None and entree.get("variable_cle") == variable:
            return entree
        if nom is not None and entree.get("nom") == nom:
            return entree
    raise AssertionError(f"Préréglage absent du registre : {variable or nom}")


def ids(liste: Any) -> list[str]:
    return [e["id"] if isinstance(e, dict) else e for e in liste]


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


def ajouter(
    graphe: Any, id_: str, adresse: str, *, nom: str | None = None, cle_requise: bool = False
) -> dict[str, Any]:
    return agir(
        graphe,
        action="ajouter_fournisseur",
        id=id_,
        nom=nom or id_.replace("-", " ").title(),
        adresse=adresse,
        cle_requise=cle_requise,
    )


def cartes(graphe: Any) -> dict[str, dict[str, Any]]:
    resultat = reussite(agir(graphe, action="lister_fournisseurs"))
    return {c["id"]: c for c in resultat["fournisseurs"]}


def catalogue_de(graphe: Any, fournisseur: str) -> dict[str, Any]:
    entree = {"fournisseur": fournisseur, "actualiser": True}
    return reussite(agir(graphe, action="catalogue_fournisseur", **entree))


def activer(graphe: Any, fournisseur: str, actifs: list[str]) -> None:
    reussite(agir(graphe, action="definir_modeles_actifs", fournisseur=fournisseur, actifs=actifs))


def entrees_utilisateur(racine: Path) -> dict[str, dict[str, Any]]:
    chemin = racine / "modeles.json"
    if not chemin.is_file():
        return {}
    return {e["id"]: e for e in json.loads(chemin.read_text(encoding="utf-8"))}


def ecrire_modeles(racine: Path, *ids_: str) -> None:
    entrees = [
        {"id": i, "nom": i, "statut": "courant", "cache": "aucun", "actif": True}
        | {"origine": "catalogue"}
        for i in ids_
    ]
    (racine / "modeles.json").write_text(json.dumps(entrees), encoding="utf-8")


def instantane(racine: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(racine)): p.read_bytes() for p in sorted(racine.rglob("*")) if p.is_file()
    }


def question(projet: str, **etat: Any) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": "CA par ville ?"}], "projet": projet, **etat}


def fil(nom: str) -> RunnableConfig:
    return {"configurable": {"thread_id": nom}}


def dernier_texte(resultat: dict[str, Any]) -> str:
    return str(resultat["messages"][-1].content)


Reponse = Any  # réponse du client de test de Starlette


def essayer(client: TestClient, corps: Any, origine: str | None = LOCALE) -> Reponse:
    entetes = {"Origin": origine} if origine is not None else {}
    return client.post("/constat/fournisseurs/essai", json=corps, headers=entetes)


def poser(client: TestClient, nom: str, valeur: str = VALEUR) -> Reponse:
    return client.put(f"/constat/cles/{nom}", json={"valeur": valeur}, headers={"Origin": LOCALE})


def refus(reponse: Reponse, code: int) -> str:
    assert reponse.status_code == code, reponse.text
    corps = reponse.json()
    assert set(corps) == {"erreur"}, corps
    assert isinstance(corps["erreur"], str) and corps["erreur"].strip()
    return corps["erreur"]


def corps_essai(reponse: Reponse) -> Any:
    """Le corps JSON d'une réponse de la route d'essai (une route absente rend du texte)."""
    assert reponse.headers.get("content-type", "").startswith("application/json"), reponse.text
    return reponse.json()


def classe_essai(reponse: Reponse) -> str:
    corps = corps_essai(reponse)
    assert set(corps) == {"erreur", "message"}, corps
    assert corps["erreur"] in erreurs.REESSAYABLE, corps
    assert isinstance(corps["message"], str) and corps["message"].strip(), corps
    return corps["erreur"]


def fragments(secret: str, taille: int = 5) -> set[str]:
    return {secret[i : i + taille] for i in range(len(secret) - taille + 1)}


def sans_fuite(texte: str, *secrets: str) -> None:
    for secret in secrets:
        for morceau in fragments(secret):
            assert morceau not in texte, morceau


class ModeleQuiLeve(BaseChatModel):
    """Faux modèle dont chaque appel lève `erreur` (pour éprouver `tester_cle`)."""

    erreur: Any = None

    @property
    def _llm_type(self) -> str:
        return "faux-modele-qui-leve-72"

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        raise self.erreur


class CleRefuseeError(Exception):
    """Ce que lève un client dont la clé est refusée : un `status_code` 401."""

    status_code = 401


class ModeleQuiRepond(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "faux-modele-qui-repond-72"

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok"))])


# --- Registre -----------------------------------------------------------------------------------


def test_le_registre_porte_les_trois_natifs_avec_leur_variable_inchangee():
    # Bug attrapé : un natif rangé en préréglage (il perdrait son paquet LangChain), ou sa variable
    # renommée (les clés déjà posées dans `.env` ne serviraient plus).
    entrees = registre()

    for id_, variable in NATIFS.items():
        assert entrees[id_]["sorte"] == "natif", entrees[id_]
        assert entrees[id_]["variable_cle"] == variable


def test_chaque_prereglage_a_une_adresse_valide_selon_la_spec_34_et_un_nom_de_variable():
    # Bug attrapé : une adresse de préréglage à paramètres, sans hôte ou en `http` distant (la clé
    # partirait en clair) ; un préréglage avec clé sans variable ; `locale` posée à la main au lieu
    # d'être calculée depuis l'adresse ; un préréglage oublié.
    prereglages = [e for e in registre().values() if e["sorte"] == "prereglage"]

    assert {e["nom"] for e in prereglages} == NOMS_PREREGLAGES
    avec_cle = {e["variable_cle"] for e in prereglages if e.get("variable_cle")}
    assert avec_cle == set(VARIABLES_PREREGLAGES)
    for entree in prereglages:
        adresse = entree["adresse"]
        brute = {"nom": "essai-registre", "adresse": adresse}
        brute["modeles"] = [{"id": "m", "nom": "M", "outils": True}]
        assert connexions.valider([brute])[0]["adresse"].rstrip("/") == adresse.rstrip("/")
        assert entree["locale"] is connexions.est_locale(adresse), entree
        if entree.get("variable_cle"):
            assert adresse.startswith("https://"), entree
            assert str(entree["page_cles"]).startswith("https://"), entree


def test_ollama_et_lm_studio_sont_locaux_et_sans_cle():
    # Bug attrapé : Ollama demande une clé (impossible à ajouter sans en inventer une) ou n'est pas
    # local (refusé dans un projet sensible, son seul usage).
    for nom in ("Ollama", "LM Studio"):
        entree = prereglage(nom=nom)
        assert entree["locale"] is True, entree
        assert not entree.get("variable_cle"), entree


@pytest.mark.parametrize(
    ("id_", "attendue"),
    [("mon-proxy", "CONSTAT_CLE_MON_PROXY"), ("serveur-02", "CONSTAT_CLE_SERVEUR_02")],
)
def test_la_variable_d_un_personnalise_derive_de_son_identifiant(id_, attendue):
    # Bug attrapé : tiret gardé (nom de variable invalide), casse non relevée, préfixe oublié (un
    # personnalisé nommé `path` écrirait `PATH`).
    assert fournisseurs().variable_cle_personnalisee(id_) == attendue


# --- Liste blanche calculée ---------------------------------------------------------------------


@pytest.mark.parametrize("nom", VARIABLES_PREREGLAGES)
def test_la_route_des_cles_accepte_les_variables_des_prereglages(cles, client, trousseau, nom):
    # Bug attrapé : la liste blanche reste celle des cinq clés : une clé OpenAI ou Gemini ne peut
    # pas être saisie dans l'app. (Natifs et services : `test_cles.py`, toujours en vigueur.)
    cles.charger()

    reponse = poser(client, nom)

    assert reponse.status_code == 200, reponse.text
    assert trousseau.contenu == {(SERVICE, nom): VALEUR}


def test_la_route_accepte_la_cle_d_un_personnalise_ajoute_apres_le_demarrage(
    cles, client, trousseau, tmp_path
):
    # Bug attrapé : la liste blanche est calculée une fois au démarrage : la clé du fournisseur
    # ajouté ensuite est refusée (404) jusqu'au redémarrage ; ou la clé atterrit dans
    # `fournisseurs.json`.
    cles.charger()
    reussite(ajouter(build_graphe_projet(tmp_path), PROXY, ADRESSE_PROXY, cle_requise=True))

    reponse = poser(client, "CONSTAT_CLE_MON_PROXY")

    assert reponse.status_code == 200, reponse.text
    assert trousseau.contenu == {(SERVICE, "CONSTAT_CLE_MON_PROXY"): VALEUR}
    assert os.environ["CONSTAT_CLE_MON_PROXY"] == VALEUR
    assert "CONSTAT_CLE_MON_PROXY" in fournisseurs().noms_cles(tmp_path)
    sans_fuite(instantane(tmp_path).__repr__(), VALEUR)


@pytest.mark.parametrize(
    "nom", ["PATH", "LANGSMITH_ENDPOINT", "CONSTAT_CLE_FANTOME", "CONSTAT_DATA_DIR"]
)
def test_la_route_refuse_un_nom_libre_ou_la_cle_d_un_personnalise_inexistant(
    cles, client, trousseau, tmp_path, nom
):
    # Bug attrapé : la liste blanche accepte tout `CONSTAT_CLE_*` (préfixe seul vérifié), ou un nom
    # libre qui écraserait `PATH` ou détournerait les traces (`LANGSMITH_ENDPOINT`).
    cles.charger()
    reussite(ajouter(build_graphe_projet(tmp_path), PROXY, ADRESSE_PROXY, cle_requise=True))
    avant = dict(os.environ)

    refus(poser(client, nom), 404)

    assert trousseau.contenu == {}
    assert dict(os.environ) == avant
    assert nom not in fournisseurs().noms_cles(tmp_path)


# --- Pilote des préréglages ---------------------------------------------------------------------


class Fabrique:
    """Remplace `init_chat_model` (agents, modeles) et `connexions.creer_modele` : note chaque
    création, sans rien appeler."""

    def __init__(self) -> None:
        self.natifs: list[str] = []
        self.compatibles: list[tuple[dict[str, Any], str]] = []

    def natif(self, nom: str, *args: Any, **kwargs: Any) -> BaseChatModel:
        self.natifs.append(nom)
        return ModeleQuiRepond()

    def compatible(self, connexion: dict[str, Any], id_modele: str, **kwargs: Any) -> Any:
        self.compatibles.append((dict(connexion), id_modele))
        return ModeleQuiRepond()


@pytest.fixture
def fabrique(monkeypatch: pytest.MonkeyPatch) -> Fabrique:
    faux = Fabrique()
    monkeypatch.setattr(agents, "init_chat_model", faux.natif)
    monkeypatch.setattr(modeles, "init_chat_model", faux.natif)
    monkeypatch.setattr(connexions, "creer_modele", faux.compatible)
    return faux


def test_un_modele_openai_passe_par_le_pilote_compatible_a_l_adresse_du_registre(
    tmp_path, fabrique
):
    # Bug attrapé : `openai:<modèle>` part par `init_chat_model` (paquet natif d'OpenAI, hors des
    # gardes de la spec 34), ou le pilote reçoit une autre adresse ou une autre variable de clé.
    openai = prereglage(variable="OPENAI_API_KEY")
    os.environ["OPENAI_API_KEY"] = AUTRE
    ecrire_modeles(tmp_path, f"{openai['id']}:gpt-essai")

    agents.CacheModeles(tmp_path).modele(f"{openai['id']}:gpt-essai")

    assert fabrique.natifs == []
    ((connexion, id_modele),) = fabrique.compatibles
    assert id_modele == "gpt-essai"
    assert connexion["adresse"].rstrip("/") == openai["adresse"].rstrip("/")
    assert connexion["variable_cle"] == "OPENAI_API_KEY"


def test_un_modele_d_un_prereglage_envoie_la_cle_de_sa_variable_a_l_adresse_du_registre(
    tmp_path, reseau
):
    # Bug attrapé : la clé lue dans une autre variable (`OPENROUTER_API_KEY`), ou la requête envoyée
    # à l'adresse par défaut du client au lieu de celle du registre (Mistral, Groq...).
    mistral = prereglage(variable="MISTRAL_API_KEY")
    os.environ["MISTRAL_API_KEY"] = AUTRE
    os.environ["OPENROUTER_API_KEY"] = VALEUR
    ecrire_modeles(tmp_path, f"{mistral['id']}:mistral-essai")

    modele = agents.CacheModeles(tmp_path).modele(f"{mistral['id']}:mistral-essai")

    sortie = modele.invoke("Bonjour")

    assert sortie.content == REPONSE_CHAT
    (demande,) = reseau.chats()
    assert demande.url == mistral["adresse"].rstrip("/") + "/chat/completions"
    assert demande.entetes["authorization"] == f"Bearer {AUTRE}"


# --- Connectés ----------------------------------------------------------------------------------


def jouer_test_natif(
    monkeypatch: pytest.MonkeyPatch, variable: str, erreur: Exception, racine: Path
) -> dict[str, Any]:
    """Joue « Tester » sur un natif (`modeles.tester_cle`, inchangé) avec un modèle qui lève."""
    monkeypatch.setattr(modeles, "init_chat_model", lambda *a, **k: ModeleQuiLeve(erreur=erreur))
    return modeles.tester_cle(variable, racine)


def test_connectes_exclut_sans_cle_requise_et_refusee_et_garde_jamais_teste_et_reseau(
    tmp_path, monkeypatch
):
    # Bug attrapé : un fournisseur sans clé proposé au sélecteur ; une clé refusée gardée ; un
    # fournisseur jamais testé exclu (vide après chaque redémarrage) ; une panne de réseau
    # passagère qui déconnecte.
    graphe = build_graphe_projet(tmp_path)
    reussite(ajouter(graphe, "avec-cle", ADRESSE_PROXY, cle_requise=True))
    reussite(ajouter(graphe, "sans-cle", ADRESSE_LOCALE, cle_requise=False))
    os.environ["ANTHROPIC_API_KEY"] = VALEUR
    os.environ["DEEPSEEK_API_KEY"] = VALEUR
    os.environ["OPENROUTER_API_KEY"] = AUTRE
    refus_401 = CleRefuseeError("invalid key")
    refusee = jouer_test_natif(monkeypatch, "DEEPSEEK_API_KEY", refus_401, tmp_path)
    panne = httpx.ConnectError("Connection refused")
    en_panne = jouer_test_natif(monkeypatch, "OPENROUTER_API_KEY", panne, tmp_path)
    assert (refusee["etat"], en_panne["etat"]) == ("refusee", "erreur")

    connectes = set(ids(fournisseurs().connectes(tmp_path)))

    assert "avec-cle" not in connectes
    assert "deepseek" not in connectes
    assert {"sans-cle", "anthropic", "openrouter"} <= connectes
    openai = prereglage(variable="OPENAI_API_KEY")["id"]
    assert openai not in connectes  # ni clé ni ajout : pas même configuré


def test_un_modele_actif_d_un_fournisseur_non_connecte_recoit_modele_indisponible(
    projet, reseau, faux_modele
):
    # Bug attrapé : les modèles permis ne lisent que `actif` : un modèle OpenAI activé puis privé
    # de sa clé est appelé (erreur de clé brute au lieu de la phrase fixe).
    openai = prereglage(variable="OPENAI_API_KEY")["id"]
    id_modele = f"{openai}:gpt-essai"
    ecrire_modeles(projet.racine, id_modele)
    defaut = faux_modele("Réponse du défaut.")
    agent = build_agent(defaut, InMemorySaver(), racine=projet.racine)

    assert not modeles.acceptable(id_modele)
    sortie = agent.invoke(question(projet.id, modele=id_modele), fil("sans-cle"))

    assert dernier_texte(sortie) == modeles.MODELE_INDISPONIBLE
    assert (defaut.appels, reseau.chats()) == (0, [])

    os.environ["OPENAI_API_KEY"] = AUTRE
    assert modeles.acceptable(id_modele)
    branche = agent.invoke(question(projet.id, modele=id_modele), fil("avec-cle"))
    assert dernier_texte(branche) == REPONSE_CHAT


def test_un_modele_d_un_natif_a_la_cle_refusee_n_est_plus_permis(tmp_path, monkeypatch):
    # Bug attrapé : `connectes()` lu par le sélecteur mais pas par le contrôle des modèles permis :
    # un fil garde un modèle DeepSeek dont la clé vient d'être refusée.
    os.environ["DEEPSEEK_API_KEY"] = VALEUR
    assert modeles.acceptable("deepseek:deepseek-chat")

    jouer_test_natif(monkeypatch, "DEEPSEEK_API_KEY", CleRefuseeError("invalid key"), tmp_path)

    assert not modeles.acceptable("deepseek:deepseek-chat")
    assert "deepseek:deepseek-chat" not in modeles.permis()


# --- Essai --------------------------------------------------------------------------------------


def test_l_essai_d_un_prereglage_rend_le_nombre_de_modeles_avec_la_valeur_recue(
    cles, client, reseau, trousseau, tmp_path
):
    # Bug attrapé : l'essai lit la clé de l'environnement au lieu de la valeur reçue ; il appelle
    # une autre adresse que `<adresse>/models` ; il enregistre la clé ou le catalogue au passage.
    cles.charger()
    openai = prereglage(variable="OPENAI_API_KEY")
    reseau.repondre(url_models(openai["adresse"]), 200, REPONSE_MODELES)
    avant = instantane(tmp_path)

    reponse = essayer(client, {"fournisseur": openai["id"], "valeur": AUTRE})

    assert reponse.status_code == 200, reponse.text
    assert corps_essai(reponse) == {"modeles": 3}
    (demande,) = reseau.vers(url_models(openai["adresse"]))
    assert demande.methode == "GET"
    assert demande.entetes["authorization"] == f"Bearer {AUTRE}"
    assert trousseau.contenu == {}
    assert "OPENAI_API_KEY" not in os.environ
    assert instantane(tmp_path) == avant


def test_l_essai_d_une_adresse_personnalisee_sans_cle_rend_le_nombre_de_modeles(
    cles, client, reseau, tmp_path
):
    # Bug attrapé : la clé est exigée pour un serveur qui n'en demande pas ; le fournisseur est
    # écrit dans `fournisseurs.json` dès l'essai.
    cles.charger()
    reseau.repondre(url_models(ADRESSE_PROXY), 200, REPONSE_MODELES)
    avant = instantane(tmp_path)

    reponse = essayer(client, {"adresse": ADRESSE_PROXY})

    assert reponse.status_code == 200, reponse.text
    assert corps_essai(reponse) == {"modeles": 3}
    assert len(reseau.vers(url_models(ADRESSE_PROXY))) == 1
    assert instantane(tmp_path) == avant


def test_l_essai_d_un_natif_passe_par_la_fonction_de_catalogue(cles, client, reseau, tmp_path):
    # Bug attrapé : un natif essayé à une adresse compatible inventée, ou refusé par l'essai.
    cles.charger()
    reponse_ds = {"object": "list", "data": [{"id": "deepseek-chat"}, {"id": "deepseek-reasoner"}]}
    reseau.repondre("https://api.deepseek.com/models", 200, reponse_ds)

    reponse = essayer(client, {"fournisseur": "deepseek", "valeur": VALEUR})

    assert corps_essai(reponse) == {"modeles": 2}
    (demande,) = reseau.vers("https://api.deepseek.com/models")
    assert VALEUR in demande.entetes["authorization"]
    assert not (tmp_path / catalogue.NOM_FICHIER).exists()


PIEGE = "https://piege.exemple.test/v1/models"
PANNES: list[tuple[str, Callable[[Reseau, str], None], str]] = [
    ("redirection", lambda r, u: r.repondre(u, 307, b"", {"location": PIEGE}), "reseau"),
    (
        "refus-401",
        lambda r, u: r.repondre(u, 401, {"error": {"message": "bad key"}}),
        "cle_refusee",
    ),
    ("coupure", lambda r, u: r.couper(u), "reseau"),
]


@pytest.mark.parametrize(("cas", "panne", "attendue"), PANNES, ids=[p[0] for p in PANNES])
def test_l_essai_rend_la_classe_d_une_redirection_d_un_401_et_d_une_coupure_sans_rien_ecrire(
    cles, client, reseau, trousseau, tmp_path, cas, panne, attendue
):
    # Bug attrapé : une redirection suivie (la clé part vers un autre hôte) ; une exception brute
    # (500) au lieu d'une classe ; un 401 classé « réseau » ; un échec qui garde quand même la clé.
    cles.charger()
    panne(reseau, url_models(ADRESSE_PROXY))
    avant = instantane(tmp_path)

    reponse = essayer(client, {"adresse": ADRESSE_PROXY, "valeur": VALEUR})

    assert classe_essai(reponse) == attendue
    assert reseau.vers(PIEGE) == []
    assert trousseau.contenu == {}
    assert instantane(tmp_path) == avant


@pytest.mark.parametrize(
    "corps",
    [
        pytest.param({}, id="ni-fournisseur-ni-adresse"),
        pytest.param({"adresse": ADRESSE_PROXY, "valeur": 12345678901}, id="valeur-nombre"),
        pytest.param({"adresse": 42}, id="adresse-nombre"),
        pytest.param([ADRESSE_PROXY], id="pas-un-objet"),
        pytest.param({"adresse": "http://user:pass@proxy.exemple.test/v1"}, id="identifiants"),
        pytest.param({"adresse": "https://proxy.exemple.test/v1?cle=1"}, id="parametres"),
        pytest.param({"adresse": "https://proxy.exemple.test/v1#ancre"}, id="fragment"),
        pytest.param({"adresse": "ftp://proxy.exemple.test/v1"}, id="schema-ftp"),
    ],
)
def test_l_essai_refuse_un_corps_ou_une_adresse_invalide_en_422_sans_reseau(
    cles, client, reseau, corps
):
    # Bug attrapé : une adresse à identifiants ou à paramètres appelée quand même (la spec 34 la
    # refuse) ; un corps sans cible qui lève (500).
    cles.charger()

    refus(essayer(client, corps), 422)

    assert reseau.demandes == []


def test_l_essai_refuse_un_fournisseur_inconnu_sans_reseau(cles, client, reseau):
    # Bug attrapé : un identifiant inconnu changé en adresse (`https://inconnu-qzx/models`) ou qui
    # lève (500). Code : 404 (comme un nom de clé inconnu) ou 422, la spec ne tranche pas.
    cles.charger()

    reponse = essayer(client, {"fournisseur": "inconnu-qzx", "valeur": VALEUR})

    assert reponse.status_code in (404, 422), reponse.text
    corps = corps_essai(reponse)
    assert set(corps) == {"erreur"} and str(corps["erreur"]).strip(), corps
    assert reseau.demandes == []


def test_l_essai_refuse_une_origine_non_locale_en_403_sans_reseau(cles, client, reseau):
    # Bug attrapé : une page web ouverte dans le navigateur se sert du serveur local pour sonder
    # une adresse avec une clé de son choix.
    cles.charger()

    refus(essayer(client, {"adresse": ADRESSE_PROXY}, origine="https://exemple.invalid"), 403)

    assert reseau.demandes == []


def test_aucune_reponse_de_l_essai_aucun_message_ni_journal_ne_contient_la_valeur(
    cles, client, reseau, caplog, capsys
):
    # Bug attrapé : un 401 dont le corps répète la clé relayé tel quel ; le message d'une coupure
    # (qui cite la requête) recopié ; un refus 422 qui reprend le corps ; un `logger.exception`.
    caplog.set_level(logging.DEBUG)
    cles.charger()
    url = url_models(ADRESSE_PROXY)
    reponses = []
    reseau.repondre(url, 401, {"error": {"message": f"invalid api key {VALEUR}"}})
    reponses.append(essayer(client, {"adresse": ADRESSE_PROXY, "valeur": VALEUR}))
    reseau.couper(url, f"Connection refused for Bearer {VALEUR}")
    reponses.append(essayer(client, {"adresse": ADRESSE_PROXY, "valeur": VALEUR}))
    reponses.append(essayer(client, {"adresse": f"ftp://{VALEUR}.test/v1", "valeur": VALEUR}))
    reponses.append(essayer(client, {"adresse": ADRESSE_PROXY, "valeur": [VALEUR]}))
    reponses.append(essayer(client, {"adresse": ADRESSE_PROXY, "valeur": VALEUR}, origine="null"))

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
    assert [r.status_code for r in reponses][2:] == [422, 422, 403]
    sans_fuite(texte, VALEUR)


# --- Ajouter, modifier, retirer -----------------------------------------------------------------


def test_ajouter_un_personnalise_le_liste_en_sorte_personnalise_sans_secret(tmp_path):
    # Bug attrapé : le fournisseur ajouté n'apparaît pas dans la rubrique, perd son adresse, ou
    # `locale` est mal calculée ; `fournisseurs.json` reçoit une clé.
    graphe = build_graphe_projet(tmp_path)

    reussite(ajouter(graphe, PROXY, ADRESSE_PROXY, nom="Mon Proxy", cle_requise=True))
    reussite(ajouter(graphe, "serveur-local", ADRESSE_LOCALE))

    liste = cartes(graphe)
    assert liste[PROXY]["sorte"] == "personnalise"
    assert liste[PROXY]["nom"] == "Mon Proxy"
    assert liste[PROXY]["adresse"].rstrip("/") == ADRESSE_PROXY
    assert (liste[PROXY]["locale"], liste["serveur-local"]["locale"]) == (False, True)
    assert liste[PROXY]["connecte"] is False  # clé requise, aucune en usage
    assert liste["serveur-local"]["connecte"] is True  # jamais testé, sans clé requise
    assert (tmp_path / "fournisseurs.json").is_file()


def test_lister_ne_propose_en_tuile_ni_un_prereglage_configure_ni_un_local_ajoute(tmp_path):
    # Bug attrapé : la boîte d'ajout propose OpenAI alors que sa clé est déjà en usage, ou Ollama
    # déjà ajouté (doublon refusé à l'enregistrement).
    openai = prereglage(variable="OPENAI_API_KEY")
    ollama = prereglage(nom="Ollama")
    gemini = prereglage(variable="GEMINI_API_KEY")
    os.environ["OPENAI_API_KEY"] = AUTRE
    graphe = build_graphe_projet(tmp_path)
    reussite(ajouter(graphe, ollama["id"], ollama["adresse"], nom="Ollama"))

    resultat = reussite(agir(graphe, action="lister_fournisseurs"))

    tuiles = set(ids(resultat["tuiles"]))
    assert openai["id"] not in tuiles and ollama["id"] not in tuiles
    assert gemini["id"] in tuiles
    par_id = {c["id"]: c for c in resultat["fournisseurs"]}
    assert par_id[openai["id"]]["sorte"] == "prereglage"
    assert par_id[ollama["id"]]["sorte"] == "prereglage"
    assert resultat == fournisseurs().lister(tmp_path)


@pytest.mark.parametrize("id_", ["anthropic", "openrouter", "deepseek"])
def test_ajouter_refuse_l_identifiant_d_un_natif(tmp_path, id_):
    # Bug attrapé : un personnalisé nommé `anthropic` détourne les modèles `anthropic:*` vers une
    # adresse quelconque, avec la clé d'Anthropic.
    graphe = build_graphe_projet(tmp_path)

    echec(ajouter(graphe, id_, ADRESSE_PROXY))

    assert not (tmp_path / "fournisseurs.json").exists()


def test_ajouter_refuse_l_identifiant_d_un_prereglage_distant(tmp_path):
    # Bug attrapé : `openai` ajouté comme personnalisé à une autre adresse : `openai:gpt-…` part
    # ailleurs, avec la clé d'OpenAI.
    graphe = build_graphe_projet(tmp_path)
    distants = [e for e in registre().values() if e["sorte"] == "prereglage" and not e["locale"]]
    assert distants

    for entree in distants:
        echec(ajouter(graphe, entree["id"], ADRESSE_PROXY))

    assert reussite(agir(graphe, action="lister_fournisseurs"))["fournisseurs"] == []


def test_ajouter_refuse_un_identifiant_deja_pris(tmp_path):
    # Bug attrapé : le second ajout écrase le premier (adresse remplacée en silence) ou crée un
    # doublon.
    graphe = build_graphe_projet(tmp_path)
    reussite(ajouter(graphe, PROXY, ADRESSE_PROXY))
    avant = (tmp_path / "fournisseurs.json").read_bytes()

    echec(ajouter(graphe, PROXY, ADRESSE_LOCALE))

    assert (tmp_path / "fournisseurs.json").read_bytes() == avant


@pytest.mark.parametrize(
    "adresse",
    [
        "http://user:pass@proxy.exemple.test/v1",
        "https://proxy.exemple.test/v1?cle=1",
        "ftp://proxy.exemple.test/v1",
        "pas une adresse",
    ],
    ids=["identifiants", "parametres", "schema-ftp", "texte"],
)
def test_ajouter_refuse_une_adresse_invalide_selon_la_spec_34(tmp_path, adresse):
    # Bug attrapé : une adresse à identifiants enregistrée (le mot de passe finit dans
    # `fournisseurs.json` et les journaux) ou à paramètres (clé glissée dans l'adresse).
    graphe = build_graphe_projet(tmp_path)

    echec(ajouter(graphe, PROXY, adresse))

    assert not (tmp_path / "fournisseurs.json").exists()


def test_ajouter_refuse_un_onzieme_personnalise(tmp_path):
    # Bug attrapé : aucune limite (le fichier grossit sans fin) ; limite décalée d'un.
    graphe = build_graphe_projet(tmp_path)
    for rang in range(1, 11):
        reussite(ajouter(graphe, f"proxy-{rang:02d}", ADRESSE_PROXY))
    avant = (tmp_path / "fournisseurs.json").read_bytes()

    echec(ajouter(graphe, "proxy-11", ADRESSE_PROXY))

    assert (tmp_path / "fournisseurs.json").read_bytes() == avant
    assert len(cartes(graphe)) == 10


def test_modifier_adresse_change_un_personnalise_et_refuse_un_prereglage(tmp_path):
    # Bug attrapé : l'adresse d'un préréglage modifiable (OpenAI pointé ailleurs avec sa clé), ou
    # l'adresse d'un personnalisé figée.
    graphe = build_graphe_projet(tmp_path)
    reussite(ajouter(graphe, PROXY, ADRESSE_PROXY))
    ollama = prereglage(nom="Ollama")
    reussite(ajouter(graphe, ollama["id"], ollama["adresse"], nom="Ollama"))

    reussite(agir(graphe, action="modifier_adresse", id=PROXY, adresse=ADRESSE_LOCALE))
    echec(agir(graphe, action="modifier_adresse", id=ollama["id"], adresse=ADRESSE_PROXY))
    echec(agir(graphe, action="modifier_adresse", id="openrouter", adresse=ADRESSE_PROXY))

    liste = cartes(graphe)
    assert liste[PROXY]["adresse"].rstrip("/") == ADRESSE_LOCALE
    assert liste[PROXY]["locale"] is True
    assert liste[ollama["id"]]["adresse"] == ollama["adresse"]


def test_retirer_un_personnalise_desactive_ses_modeles_efface_son_catalogue_et_coupe_le_fil(
    projet, reseau, faux_modele
):
    # Bug attrapé : après le retrait, ses modèles restent actifs et permis (le fil continue
    # d'appeler l'adresse) ; son catalogue reste dans `catalogue.json` ; les autres catalogues
    # sont effacés avec lui.
    racine = projet.racine
    graphe = build_graphe_projet(racine)
    reussite(ajouter(graphe, PROXY, ADRESSE_LOCALE))
    reussite(ajouter(graphe, "autre-proxy", ADRESSE_PROXY))
    reseau.repondre(url_models(ADRESSE_LOCALE), 200, REPONSE_MODELES)
    reseau.repondre(url_models(ADRESSE_PROXY), 200, REPONSE_MODELES)
    catalogue_de(graphe, PROXY)
    catalogue_de(graphe, "autre-proxy")
    activer(graphe, PROXY, [f"{PROXY}:modele-a"])
    defaut = faux_modele("Réponse du défaut.")
    agent = build_agent(defaut, InMemorySaver(), racine=racine)
    entree = question(projet.id, modele=f"{PROXY}:modele-a")
    assert dernier_texte(agent.invoke(entree, fil("retrait"))) == REPONSE_CHAT

    reussite(agir(graphe, action="retirer_fournisseur", id=PROXY))
    chats = len(reseau.chats())
    second = agent.invoke(entree, fil("retrait"))

    assert entrees_utilisateur(racine)[f"{PROXY}:modele-a"]["actif"] is False
    gardes = catalogue.lire(racine)
    assert PROXY not in gardes
    assert "autre-proxy" in gardes
    assert PROXY not in cartes(graphe)
    assert dernier_texte(second) == modeles.MODELE_INDISPONIBLE
    assert len(reseau.chats()) == chats
    assert defaut.appels == 0


def test_retirer_refuse_un_natif_et_un_prereglage_distant(tmp_path):
    # Bug attrapé : « Retirer le fournisseur » efface la carte d'Anthropic ou d'OpenAI alors que
    # leur clé reste en usage (la carte réapparaîtrait au rechargement).
    os.environ["ANTHROPIC_API_KEY"] = VALEUR
    graphe = build_graphe_projet(tmp_path)

    echec(agir(graphe, action="retirer_fournisseur", id="anthropic"))
    openai = prereglage(variable="OPENAI_API_KEY")["id"]
    echec(agir(graphe, action="retirer_fournisseur", id=openai))

    assert "anthropic" in cartes(graphe)


# --- Catalogue compatible -----------------------------------------------------------------------


def test_un_catalogue_compatible_donne_des_entrees_prefixees_aux_outils_inconnus_sans_prix(
    tmp_path, reseau
):
    # Bug attrapé : `id` sans préfixe (inutilisable) ; `outils` affirmé vrai ou faux sans preuve ;
    # un prix ou des niveaux inventés ; la clé du personnalisé non envoyée ; un fournisseur
    # compatible refusé comme « inconnu » par la spec 60.
    graphe = build_graphe_projet(tmp_path)
    reussite(ajouter(graphe, PROXY, ADRESSE_PROXY, cle_requise=True))
    os.environ["CONSTAT_CLE_MON_PROXY"] = VALEUR
    reseau.repondre(url_models(ADRESSE_PROXY), 200, REPONSE_MODELES)

    resultat = catalogue_de(graphe, PROXY)

    assert resultat["erreur"] is None, resultat
    entrees = {e["id"]: e for e in resultat["modeles"]}
    assert set(entrees) == {f"{PROXY}:modele-a", f"{PROXY}:modele-b", f"{PROXY}:modele-c"}
    for entree in entrees.values():
        assert entree["outils"] is None
        assert entree["niveaux_reflexion"] == []
        assert {k: v for k, v in (entree.get("prix") or {}).items() if v is not None} == {}
    (demande,) = reseau.vers(url_models(ADRESSE_PROXY))
    assert demande.entetes["authorization"] == f"Bearer {VALEUR}"
    sans_fuite((tmp_path / catalogue.NOM_FICHIER).read_text(encoding="utf-8"), VALEUR)


def test_un_modele_d_un_catalogue_compatible_s_active_et_devient_permis(tmp_path, reseau):
    # Bug attrapé : `definir_modeles_actifs` refuse un fournisseur hors des trois natifs, ou
    # refuse un modèle aux outils inconnus.
    graphe = build_graphe_projet(tmp_path)
    reussite(ajouter(graphe, PROXY, ADRESSE_LOCALE))
    reseau.repondre(url_models(ADRESSE_LOCALE), 200, REPONSE_MODELES)
    catalogue_de(graphe, PROXY)

    activer(graphe, PROXY, [f"{PROXY}:modele-b"])

    assert entrees_utilisateur(tmp_path)[f"{PROXY}:modele-b"]["actif"] is True
    assert modeles.acceptable(f"{PROXY}:modele-b")
    assert not modeles.acceptable(f"{PROXY}:modele-a")


# --- connexions.json ----------------------------------------------------------------------------


def test_une_connexion_de_connexions_json_est_listee_en_sorte_fichier(tmp_path):
    # Bug attrapé : les connexions déclarées à la main disparaissent de l'app (régression de la
    # spec 34), ou deviennent modifiables comme un personnalisé.
    declaree = {
        "nom": "local-fichier",
        "adresse": "http://localhost:11434/v1",
        "modeles": [{"id": "qwen2.5", "nom": "Qwen 2.5", "outils": True}],
    }
    (tmp_path / "connexions.json").write_text(json.dumps([declaree]), encoding="utf-8")
    graphe = build_graphe_projet(tmp_path)

    liste = cartes(graphe)

    assert liste["local-fichier"]["sorte"] == "fichier"
    assert liste["local-fichier"]["locale"] is True
    echec(agir(graphe, action="retirer_fournisseur", id="local-fichier"))
    echec(agir(graphe, action="modifier_adresse", id="local-fichier", adresse=ADRESSE_PROXY))


def test_une_connexion_du_fichier_qui_reprend_l_id_d_un_prereglage_est_ignoree_et_signalee(
    tmp_path, reseau
):
    # Bug attrapé : la connexion `openai` du fichier remplace le préréglage (adresse quelconque,
    # clé d'OpenAI) ; tout le fichier devient illisible pour un seul doublon ; le doublon est
    # ignoré en silence.
    openai = prereglage(variable="OPENAI_API_KEY")
    os.environ["OPENAI_API_KEY"] = AUTRE
    modele = [{"id": "m", "nom": "M", "outils": True}]
    declarees = [
        {"nom": "local-fichier", "adresse": "http://localhost:11434/v1", "modeles": modele},
        {"nom": openai["id"], "adresse": "https://piege.exemple.test/v1", "modeles": modele},
    ]
    (tmp_path / "connexions.json").write_text(json.dumps(declarees), encoding="utf-8")

    resultat = reussite(agir(build_graphe_projet(tmp_path), action="lister_fournisseurs"))

    par_id = {c["id"]: c for c in resultat["fournisseurs"]}
    assert ids(resultat["fournisseurs"]).count(openai["id"]) == 1
    assert par_id[openai["id"]]["sorte"] == "prereglage"
    assert par_id[openai["id"]]["adresse"] == openai["adresse"]
    assert par_id["local-fichier"]["sorte"] == "fichier"
    signal = {k: v for k, v in resultat.items() if k not in ("fournisseurs", "tuiles")}
    assert openai["id"] in json.dumps(signal, ensure_ascii=False), resultat

    # Le modèle `openai:m` part vers l'adresse du préréglage, jamais vers celle du doublon (la
    # création d'un modèle ne doit pas consulter `connexions.json` en premier).
    agents.CacheModeles(tmp_path).modele(f"{openai['id']}:m").invoke("Bonjour")
    assert [d.url for d in reseau.demandes if "piege.exemple.test" in d.url] == []
    (demande,) = reseau.chats()
    assert demande.url == openai["adresse"].rstrip("/") + "/chat/completions"


def test_les_modeles_d_une_connexion_du_fichier_se_desactivent_et_se_reactivent(
    tmp_path, reseau, monkeypatch
):
    # Bug attrapé : cases vides pour des modèles actifs, clic refusé au nom du modèle par défaut ;
    # désactivation perdue au redémarrage ; réactivation qui laisse dans `modeles.json` une copie
    # de la déclaration, qui masque ensuite ses changements.
    modeles_declares = [
        {"id": "modele-a", "nom": "Modèle A", "outils": True},
        {"id": "modele-b", "nom": "Modèle B", "outils": True},
    ]

    def declarer() -> None:
        declaree = {"nom": "maison", "adresse": ADRESSE_LOCALE, "modeles": modeles_declares}
        (tmp_path / "connexions.json").write_text(json.dumps([declaree]), encoding="utf-8")

    declarer()
    monkeypatch.setattr(config, "MODEL", "maison:modele-a")
    reseau.repondre(url_models(ADRESSE_LOCALE), 200, REPONSE_MODELES)
    graphe = build_graphe_projet(tmp_path)

    def coches(resultat: dict[str, Any]) -> set[str]:
        return {m["id"] for m in resultat["modeles"] if m["actif"]}

    assert coches(catalogue_de(graphe, "maison")) == {"maison:modele-a", "maison:modele-b"}

    activer(graphe, "maison", ["maison:modele-a"])
    # Redémarrage : un graphe neuf, tout est relu sur le disque.
    graphe = build_graphe_projet(tmp_path)
    assert coches(catalogue_de(graphe, "maison")) == {"maison:modele-a"}
    assert cartes(graphe)["maison"]["modeles_actifs"] == 1
    assert modeles.acceptable("maison:modele-a")
    assert not modeles.acceptable("maison:modele-b")
    assert set(entrees_utilisateur(tmp_path)) == {"maison:modele-b"}

    activer(graphe, "maison", ["maison:modele-a", "maison:modele-b"])
    assert entrees_utilisateur(tmp_path) == {}
    modeles_declares[1]["nom"] = "Modèle B renommé"
    declarer()
    assert (modeles.entree_du_manifeste("maison:modele-b") or {})["nom"] == "Modèle B renommé"
    assert modeles.acceptable("maison:modele-b")

    # La déclaration change pendant que le modèle est inactif : la copie est retirée quand même.
    activer(graphe, "maison", ["maison:modele-a"])
    modeles_declares[1]["nom"] = "Modèle B, encore renommé"
    declarer()
    activer(graphe, "maison", ["maison:modele-a", "maison:modele-b"])
    assert entrees_utilisateur(tmp_path) == {}
    entree = modeles.entree_du_manifeste("maison:modele-b") or {}
    assert entree["nom"] == "Modèle B, encore renommé"


# --- Projet sensible ----------------------------------------------------------------------------


def test_un_projet_sensible_refuse_un_prereglage_distant_et_accepte_ollama(
    projet, reseau, faux_modele
):
    # Bug attrapé : un préréglage distant passe la garde parce qu'il passe par le pilote
    # `compatible` (la garde ne regarderait que `connexions.json`), ou Ollama, local, est refusé.
    racine = projet.racine
    graphe = build_graphe_projet(racine)
    ollama = prereglage(nom="Ollama")
    openai = prereglage(variable="OPENAI_API_KEY")
    os.environ["OPENAI_API_KEY"] = AUTRE
    reussite(ajouter(graphe, ollama["id"], ollama["adresse"], nom="Ollama"))
    ecrire_modeles(racine, f"{openai['id']}:gpt-essai", f"{ollama['id']}:qwen-local")
    reussite(agir(graphe, action="definir_sensibilite", projet=projet.id, sensible=True))
    defaut = faux_modele("Réponse du défaut.")
    agent = build_agent(defaut, InMemorySaver(), racine=racine)

    distant = agent.invoke(question(projet.id, modele=f"{openai['id']}:gpt-essai"), fil("d"))
    assert dernier_texte(distant) == connexions.REFUS_MODELE_LOCAL
    assert reseau.chats() == []

    local = agent.invoke(question(projet.id, modele=f"{ollama['id']}:qwen-local"), fil("l"))
    assert dernier_texte(local) == REPONSE_CHAT
    (demande,) = reseau.chats()
    assert demande.url.startswith(ollama["adresse"].rstrip("/"))
    assert defaut.appels == 0


# --- Boucle asynchrone --------------------------------------------------------------------------


def sous_surveillance[T](lancer: Callable[[], Coroutine[Any, Any, T]]) -> T:
    surveillant = blockbuster.BlockBuster()
    surveillant.activate()
    try:
        return asyncio.run(lancer())
    finally:
        surveillant.deactivate()


def test_l_essai_et_les_actions_des_fournisseurs_ne_bloquent_pas_la_boucle(
    cles, routes, reseau, tmp_path
):
    # Bug attrapé : l'essai appelle un client HTTP synchrone sur la boucle du serveur (tout le
    # serveur attend le fournisseur) ; `fournisseurs.json`, `modeles.json` ou `catalogue.json`
    # lus ou écrits sur la boucle par une action asynchrone.
    cles.charger()
    graphe = build_graphe_projet(tmp_path)
    reseau.repondre(url_models(ADRESSE_PROXY), 200, REPONSE_MODELES)
    reseau.repondre(url_models(ADRESSE_LOCALE), 200, REPONSE_MODELES)

    async def echanger() -> list[Any]:
        transport = httpx.ASGITransport(app=routes.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost:2024") as c:
            essai = await c.post(
                "/constat/fournisseurs/essai",
                json={"adresse": ADRESSE_PROXY, "valeur": VALEUR},
                headers={"Origin": LOCALE},
            )
        assert essai.status_code == 200, essai.text
        entree = {"id": PROXY, "nom": "Mon Proxy", "adresse": ADRESSE_LOCALE}
        ajout = await graphe.ainvoke(
            {"action": "ajouter_fournisseur", **entree, "cle_requise": False}
        )
        liste = await graphe.ainvoke({"action": "lister_fournisseurs"})
        lu = await graphe.ainvoke(
            {"action": "catalogue_fournisseur", "fournisseur": PROXY, "actualiser": True}
        )
        actifs = [f"{PROXY}:modele-a"]
        active = await graphe.ainvoke(
            {"action": "definir_modeles_actifs", "fournisseur": PROXY, "actifs": actifs}
        )
        modifie = await graphe.ainvoke(
            {"action": "modifier_adresse", "id": PROXY, "adresse": ADRESSE_PROXY}
        )
        retire = await graphe.ainvoke({"action": "retirer_fournisseur", "id": PROXY})
        return [essai.json(), *(s["ok"] for s in (ajout, liste, lu, active, modifie, retire))]

    assert sous_surveillance(echanger) == [{"modeles": 3}, True, True, True, True, True, True]
    assert [d.url for d in reseau.demandes if d.synchrone and d.sur_la_boucle] == []


def test_le_test_en_echec_d_une_carte_compatible_ne_bloque_pas_la_boucle(reseau, tmp_path):
    # Bug réel (vu sous `langgraph dev`) : après une panne, l'erreur classée était construite sur
    # la boucle (`erreurs.erreur` résout des chemins, `os.readlink`) : « Tester » d'une carte
    # échouait sur `BlockingError` au lieu d'afficher « Le serveur ne répond pas ».
    graphe = build_graphe_projet(tmp_path)
    entree = {"id": PROXY, "nom": "Mon Proxy", "adresse": ADRESSE_LOCALE, "cle_requise": False}
    reussite(graphe.invoke({"action": "ajouter_fournisseur", **entree}))
    reseau.couper(url_models(ADRESSE_LOCALE))

    async def tester() -> Any:
        return await graphe.ainvoke(
            {"action": "catalogue_fournisseur", "fournisseur": PROXY, "actualiser": True}
        )

    sortie = sous_surveillance(tester)

    assert sortie["ok"] is True, sortie
    assert sortie["resultat"]["erreur"]["classe"] == "reseau"


def test_un_tour_avec_le_modele_d_un_personnalise_ne_bloque_pas_la_boucle(
    projet, faux_modele, monkeypatch
):
    # Bug attrapé : le contrôle des modèles permis appelle `connectes()`, qui lit
    # `fournisseurs.json` (ou le trousseau) sur la boucle à chaque tour : `blockbuster`, actif sous
    # `langgraph dev`, fait échouer toute conversation.
    racine = projet.racine
    reussite(ajouter(build_graphe_projet(racine), PROXY, ADRESSE_LOCALE))
    ecrire_modeles(racine, f"{PROXY}:modele-a")
    choisi = faux_modele("Réponse du personnalisé.")
    monkeypatch.setattr(connexions, "creer_modele", lambda *a, **k: choisi)
    defaut = faux_modele("Réponse du défaut.")
    agent = build_agent(defaut, InMemorySaver(), racine=racine)
    entree = question(projet.id, modele=f"{PROXY}:modele-a")

    resultat = sous_surveillance(lambda: agent.ainvoke(entree, fil("boucle")))

    assert dernier_texte(resultat) == "Réponse du personnalisé."
    assert (choisi.appels, defaut.appels) == (1, 0)


# --- Forme d'une carte (contrat avec l'interface) -----------------------------------------------


def test_une_carte_porte_l_etat_de_la_cle_le_dernier_test_et_le_nombre_de_modeles_actifs(
    cles, tmp_path, monkeypatch
):
    # Bug attrapé : la carte ne dit pas d'où vient la clé ni sa fin (l'interface la recevrait
    # entière pour la couper) ; le dernier test sans sa classe (« Injoignable » et « Quota »
    # indiscernables) ; le compte des modèles actifs faux ; une tuile sans `locale` ni
    # `cle_requise` (ligne « Clé API » ou « Local, sans clé » impossible). Les noms de champs sont
    # ceux que lit `fournisseurs.test.ts`.
    cles.charger()
    cles.enregistrer("ANTHROPIC_API_KEY", VALEUR)
    os.environ["DEEPSEEK_API_KEY"] = AUTRE
    graphe = build_graphe_projet(tmp_path)
    reussite(ajouter(graphe, PROXY, ADRESSE_LOCALE, nom="Mon Proxy"))
    ecrire_modeles(tmp_path, f"{PROXY}:modele-a")
    jouer_test_natif(monkeypatch, "DEEPSEEK_API_KEY", CleRefuseeError("invalid key"), tmp_path)

    resultat = reussite(agir(graphe, action="lister_fournisseurs"))

    par_id = {c["id"]: c for c in resultat["fournisseurs"]}
    anthropic, deepseek, proxy = par_id["anthropic"], par_id["deepseek"], par_id[PROXY]
    assert anthropic["cle"] == {"presente": True, "source": "trousseau", "fin": "4f2a"}
    assert (anthropic["cle_requise"], anthropic["test"], anthropic["connecte"]) == (
        True,
        None,
        True,
    )
    assert deepseek["cle"] == {"presente": True, "source": "environnement", "fin": AUTRE[-4:]}
    assert (deepseek["test"]["etat"], deepseek["test"]["classe"]) == ("refusee", "cle_refusee")
    assert deepseek["connecte"] is False
    assert proxy["cle"] == {"presente": False, "source": None, "fin": None}
    assert (proxy["cle_requise"], proxy["modeles_actifs"], proxy["sorte"]) == (
        False,
        1,
        "personnalise",
    )
    for tuile in resultat["tuiles"]:
        assert {"id", "nom", "locale", "cle_requise"} <= set(tuile), tuile
    sans_fuite(json.dumps(resultat, ensure_ascii=False), VALEUR, AUTRE)
