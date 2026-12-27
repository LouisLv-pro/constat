"""Spec 73 : sélecteur de modèle par fournisseur, données rendues par `lister_modeles`.

Interface éprouvée (fixée par la spec) : l'action `lister_modeles` du graphe `projet`
(`modeles.lister`) rend, pour chaque modèle, `fournisseur` (`{id, nom}`) et `disponible`
(booléen), avec `raison` quand il est faux : « clé absente », « clé refusée », « modèle
désactivé » ou « fournisseur retiré ».

Le modèle d'un fil : il vit dans l'état du fil (clé `modele`, lue par `modeles.retenu` et par
`modeleDuFil` côté web) ; `lister_modeles` ne connaît pas le fil. Le front croise donc l'id du fil
avec la liste : un modèle indisponible doit y rester, avec sa raison, au lieu d'en disparaître.

Hypothèses prises au-delà de la spec (à confirmer à l'implémentation) :
- `fournisseur` vaut exactement `{"id": ..., "nom": ...}` ; `nom` est celui du registre (ou celui
  donné à l'ajout) ; pour un fournisseur retiré, seul `id` est vérifié ;
- un modèle disponible n'a pas de `raison` (clé absente ou `None`) ;
- un fournisseur retiré a ses modèles désactivés (spec 72) : la raison rendue est la plus précise,
  « fournisseur retiré », pas « modèle désactivé » ;
- l'ordre des groupes du sélecteur (« ordre de la rubrique Fournisseurs ») ne peut venir, côté
  front, que de l'ordre de `lister_modeles` : les modèles y sont rangés par fournisseur, dans
  l'ordre des cartes de `lister_fournisseurs`.

Ne mocke que le modèle (`connexions.creer_modele`, `init_chat_model` de `tester_cle`) ; aucune
requête ne sort (transports de `httpx` et `httpx2` coupés).
"""

import asyncio
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import httpx2
import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatResult
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from constat import config, connexions, modeles
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet

RAISONS = {"clé absente", "clé refusée", "modèle désactivé", "fournisseur retiré"}
VARIABLES = (
    "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "MISTRAL_API_KEY",
    "GROQ_API_KEY",
    "XAI_API_KEY",
    "TYPESAFE_API_KEY",
    "LANGSMITH_API_KEY",
)
VALEUR = "sk-ess-QzxKmwJhpTrbVfy4f2a"
LOCAL = "mon-local"
ADRESSE_LOCALE = "http://localhost:8080/v1"
PROXY = "mon-proxy"
ADRESSE_PROXY = "https://proxy.exemple.test/v1"


# --- Environnement ------------------------------------------------------------------------------


def _variables_de_cle() -> set[str]:
    return {n for n in os.environ if n in VARIABLES or n.startswith("CONSTAT_CLE_")}


@pytest.fixture(autouse=True)
def environnement(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Clés du poste retirées (une vraie clé fausserait « clé absente »), données dans `tmp_path`,
    traces coupées, liste des modèles permis non imposée, état des tests de clé oublié."""
    photo = {n: os.environ[n] for n in _variables_de_cle()}
    for nom in photo:
        os.environ.pop(nom)
    for nom in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "CONSTAT_MODELES_PERMIS"):
        monkeypatch.delenv(nom, raising=False)
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "MODELES_PERMIS_FIXES", False)
    for nom in VARIABLES:
        modeles.oublier_etat_cle(nom)
    try:
        yield
    finally:
        for nom in _variables_de_cle():
            os.environ.pop(nom, None)
        os.environ.update(photo)
        for nom in VARIABLES:
            modeles.oublier_etat_cle(nom)


@pytest.fixture(autouse=True)
def sans_reseau(monkeypatch: pytest.MonkeyPatch) -> None:
    """Toute requête échoue comme un serveur éteint : rien ne sort du poste."""
    for module in (httpx, httpx2):

        async def asynchrone(self: Any, requete: Any, module: Any = module) -> Any:
            raise module.ConnectError("Réseau coupé dans les tests.", request=requete)

        def synchrone(self: Any, requete: Any, module: Any = module) -> Any:
            raise module.ConnectError("Réseau coupé dans les tests.", request=requete)

        monkeypatch.setattr(module.AsyncHTTPTransport, "handle_async_request", asynchrone)
        monkeypatch.setattr(module.HTTPTransport, "handle_request", synchrone)


# --- Aides --------------------------------------------------------------------------------------


def agir(graphe: Any, **entree: Any) -> dict[str, Any]:
    return asyncio.run(graphe.ainvoke(entree))


def reussite(sortie: dict[str, Any]) -> Any:
    assert sortie["ok"] is True, sortie
    return sortie["resultat"]


def lister(racine: Path) -> dict[str, dict[str, Any]]:
    resultat = reussite(agir(build_graphe_projet(racine), action="lister_modeles"))
    return {m["id"]: m for m in resultat["modeles"]}


def liste_ordonnee(racine: Path) -> list[dict[str, Any]]:
    return reussite(agir(build_graphe_projet(racine), action="lister_modeles"))["modeles"]


def ajouter(racine: Path, id_: str, adresse: str, *, cle_requise: bool = False) -> None:
    reussite(
        agir(
            build_graphe_projet(racine),
            action="ajouter_fournisseur",
            id=id_,
            nom=id_.replace("-", " ").title(),
            adresse=adresse,
            cle_requise=cle_requise,
        )
    )


def retirer(racine: Path, id_: str) -> None:
    reussite(agir(build_graphe_projet(racine), action="retirer_fournisseur", id=id_))


def ecrire_modeles(racine: Path, **actifs: bool) -> None:
    """`modeles.json` de l'utilisateur : `{id: actif}`, entrées du catalogue (spec 60)."""
    entrees = [
        {"id": i, "nom": i, "statut": "courant", "cache": "aucun", "actif": a}
        | {"origine": "catalogue"}
        for i, a in actifs.items()
    ]
    (racine / "modeles.json").write_text(json.dumps(entrees), encoding="utf-8")


def nom_du_registre(id_: str) -> str:
    from constat import fournisseurs

    brut = fournisseurs.REGISTRE
    entrees = brut.values() if isinstance(brut, dict) else brut
    return next(e["nom"] for e in entrees if e["id"] == id_)


def livres(fournisseur: str) -> list[str]:
    return [e["id"] for e in modeles.livrees() if e["id"].startswith(f"{fournisseur}:")]


def indisponible(modele: dict[str, Any]) -> str:
    assert modele["disponible"] is False, modele
    return modele["raison"]


class CleRefuseeError(Exception):
    """Ce que lève un client dont la clé est refusée : un `status_code` 401."""

    status_code = 401


class ModeleQuiLeve(BaseChatModel):
    erreur: Any = None

    @property
    def _llm_type(self) -> str:
        return "faux-modele-qui-leve-73"

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        raise self.erreur


def refuser_la_cle(monkeypatch: pytest.MonkeyPatch, variable: str, racine: Path) -> None:
    """Joue « Tester » sur un natif (spec 59, inchangé) : le fournisseur répond 401."""
    monkeypatch.setattr(
        modeles, "init_chat_model", lambda *a, **k: ModeleQuiLeve(erreur=CleRefuseeError("401"))
    )
    assert modeles.tester_cle(variable, racine)["etat"] == "refusee"


def question(projet: str, **etat: Any) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": "Bonjour"}], "projet": projet, **etat}


def fil(nom: str) -> RunnableConfig:
    return {"configurable": {"thread_id": nom}}


# --- `fournisseur` et `disponible` --------------------------------------------------------------


def test_chaque_modele_porte_son_fournisseur_et_sa_disponibilite_sans_raison_s_il_est_disponible(
    tmp_path,
):
    # Bug attrapé : `fournisseur` absent ou réduit à l'id (le front n'a pas de titre de groupe) ;
    # `disponible` rendu en texte ou absent ; une `raison` laissée sur un modèle disponible (le
    # bandeau d'indisponibilité s'afficherait à tort) ; une raison hors des quatre de la spec.
    os.environ["ANTHROPIC_API_KEY"] = VALEUR
    anthropic = livres("anthropic")
    assert anthropic, "le manifeste livré doit porter au moins un modèle d'Anthropic"

    liste = lister(tmp_path)

    for id_, modele in liste.items():
        assert modele["fournisseur"]["id"] == id_.split(":", 1)[0], modele
        assert isinstance(modele["fournisseur"]["nom"], str), modele
        assert modele["fournisseur"]["nom"].strip(), modele
        assert isinstance(modele["disponible"], bool), modele
        if modele["disponible"]:
            assert modele.get("raison") is None, modele
        else:
            assert modele["raison"] in RAISONS, modele
    for id_ in anthropic:
        assert liste[id_]["fournisseur"] == {"id": "anthropic", "nom": nom_du_registre("anthropic")}
        assert liste[id_]["disponible"] is True, liste[id_]


def test_un_modele_d_un_fournisseur_a_la_cle_refusee_est_indisponible_pour_cle_refusee(
    tmp_path, monkeypatch
):
    # Bug attrapé : `disponible` calculé sur la seule présence de la clé (une clé refusée reste
    # proposée) ; ou la raison dit « clé absente » alors que la clé est là (le lien mène à
    # « Ajouter une clé » au lieu de « Remplacer »).
    os.environ["DEEPSEEK_API_KEY"] = VALEUR
    os.environ["ANTHROPIC_API_KEY"] = VALEUR
    deepseek = livres("deepseek")
    assert deepseek, "le manifeste livré doit porter au moins un modèle de DeepSeek"
    refuser_la_cle(monkeypatch, "DEEPSEEK_API_KEY", tmp_path)

    liste = lister(tmp_path)

    for id_ in deepseek:
        assert liste[id_]["fournisseur"]["id"] == "deepseek"
        assert indisponible(liste[id_]) == "clé refusée"
    for id_ in livres("anthropic"):
        assert liste[id_]["disponible"] is True, liste[id_]


def test_un_modele_dont_la_cle_requise_manque_est_indisponible_pour_cle_absente(tmp_path):
    # Bug attrapé : un fournisseur sans clé compté comme disponible (le sélecteur propose un modèle
    # qui recevra `MODELE_INDISPONIBLE`) ; ou classé « clé refusée » (jamais testé).
    ajouter(tmp_path, PROXY, ADRESSE_PROXY, cle_requise=True)
    ecrire_modeles(tmp_path, **{f"{PROXY}:modele-a": True})
    assert not modeles.acceptable(f"{PROXY}:modele-a")  # coupé dès aujourd'hui (spec 72)

    liste = lister(tmp_path)

    for id_ in livres("anthropic"):
        assert indisponible(liste[id_]) == "clé absente"
    assert indisponible(liste[f"{PROXY}:modele-a"]) == "clé absente"
    assert liste[f"{PROXY}:modele-a"]["fournisseur"]["id"] == PROXY


def test_un_modele_desactive_d_un_fournisseur_connecte_est_indisponible_pour_modele_desactive(
    tmp_path,
):
    # Bug attrapé : `disponible` ne lit que la connexion du fournisseur : un modèle désactivé
    # (spec 60) reste choisissable ; ou tout le fournisseur passe indisponible.
    ajouter(tmp_path, LOCAL, ADRESSE_LOCALE)
    ecrire_modeles(tmp_path, **{f"{LOCAL}:modele-a": True, f"{LOCAL}:modele-b": False})

    liste = lister(tmp_path)

    assert liste[f"{LOCAL}:modele-a"]["disponible"] is True, liste[f"{LOCAL}:modele-a"]
    assert indisponible(liste[f"{LOCAL}:modele-b"]) == "modèle désactivé"
    assert liste[f"{LOCAL}:modele-a"]["fournisseur"] == {"id": LOCAL, "nom": "Mon Local"}


def test_un_modele_d_un_fournisseur_retire_reste_liste_pour_fournisseur_retire(tmp_path):
    # Bug attrapé : le retrait fait disparaître ses modèles de la liste (le fil qui en tenait un
    # n'a plus de quoi afficher le bandeau) ; ou la raison dit « modèle désactivé » (le retrait
    # désactive ses modèles, spec 72) au lieu de la cause réelle.
    ajouter(tmp_path, LOCAL, ADRESSE_LOCALE)
    ecrire_modeles(tmp_path, **{f"{LOCAL}:modele-a": True})
    assert lister(tmp_path)[f"{LOCAL}:modele-a"]["disponible"] is True

    retirer(tmp_path, LOCAL)

    modele = lister(tmp_path)[f"{LOCAL}:modele-a"]
    assert modele["fournisseur"]["id"] == LOCAL
    assert indisponible(modele) == "fournisseur retiré"


# --- Modèle retenu d'un fil ---------------------------------------------------------------------


def _couper_par_retrait(racine: Path) -> None:
    retirer(racine, LOCAL)


def _couper_par_cle(racine: Path) -> None:
    os.environ.pop("CONSTAT_CLE_MON_LOCAL", None)


@pytest.mark.parametrize(
    ("cle_requise", "couper", "raison"),
    [
        (False, _couper_par_retrait, "fournisseur retiré"),
        (True, _couper_par_cle, "clé absente"),
    ],
    ids=["retrait", "cle-retiree"],
)
def test_le_modele_retenu_d_un_fil_devenu_indisponible_est_rendu_avec_sa_raison(
    projet, faux_modele, monkeypatch, cle_requise, couper, raison
):
    # Bug attrapé : `lister_modeles` ne rend que les modèles disponibles : le modèle gardé dans
    # l'état du fil n'y est plus, le sélecteur ne peut dire ni « indisponible » ni pourquoi ; ou
    # la raison est figée au moment où le fil l'a choisi.
    racine = projet.racine
    ajouter(racine, LOCAL, ADRESSE_LOCALE, cle_requise=cle_requise)
    if cle_requise:
        os.environ["CONSTAT_CLE_MON_LOCAL"] = VALEUR
    id_modele = f"{LOCAL}:modele-a"
    ecrire_modeles(racine, **{id_modele: True})
    choisi = faux_modele("Réponse du modèle local.")
    monkeypatch.setattr(connexions, "creer_modele", lambda *a, **k: choisi)
    agent = build_agent(faux_modele("Réponse du défaut."), InMemorySaver(), racine=racine)
    agent.invoke(question(projet.id, modele=id_modele), fil("retenu"))
    assert choisi.appels == 1
    modele_du_fil = agent.get_state(fil("retenu")).values["modele"]
    assert modele_du_fil == id_modele

    couper(racine)
    assert not modeles.acceptable(modele_du_fil)  # coupé dès aujourd'hui (spec 72)

    modele = lister(racine)[modele_du_fil]
    assert modele["fournisseur"]["id"] == LOCAL
    assert indisponible(modele) == raison


# --- Ordre ---------------------------------------------------------------------------------------


def test_les_modeles_sont_ranges_par_fournisseur_dans_l_ordre_des_cartes(tmp_path):
    # Bug attrapé : la liste garde l'ordre du fichier (un personnalisé écrit en tête de
    # `modeles.json` passe avant Anthropic, ou un fournisseur apparaît en deux groupes) : le
    # sélecteur, qui groupe dans l'ordre de la liste, ne suit plus la rubrique Fournisseurs.
    os.environ["ANTHROPIC_API_KEY"] = VALEUR
    ajouter(tmp_path, LOCAL, ADRESSE_LOCALE)
    ecrire_modeles(tmp_path, **{f"{LOCAL}:modele-a": True, f"{LOCAL}:modele-b": True})
    cartes = reussite(agir(build_graphe_projet(tmp_path), action="lister_fournisseurs"))
    ordre_cartes = [c["id"] for c in cartes["fournisseurs"]]

    suite = [m["fournisseur"]["id"] for m in liste_ordonnee(tmp_path)]

    groupes = [f for i, f in enumerate(suite) if i == 0 or suite[i - 1] != f]
    assert len(groupes) == len(set(groupes)), groupes  # un fournisseur, un seul bloc
    connus = [f for f in groupes if f in ordre_cartes]
    assert connus == sorted(connus, key=ordre_cartes.index), (connus, ordre_cartes)
    assert connus.index("anthropic") < connus.index(LOCAL)
