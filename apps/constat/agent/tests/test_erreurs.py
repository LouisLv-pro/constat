"""Spec 09 : `erreurs.classer` range l'échec d'un appel au modèle dans une classe de l'état
`erreur` (`classe`, `message`, `reessayable`, `remise_a`), sans jamais lever.

Les exceptions sont celles des vrais clients (`openai`, SDK `openrouter`, `httpx`), construites
sans réseau. Aucune clé n'est lue : elles se posent et se retirent par `monkeypatch`.
"""

import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import openai
import pytest
from langchain.chat_models import init_chat_model
from openai.types.chat import ChatCompletion
from openrouter.errors import OpenRouterDefaultError

from constat.erreurs import classer

CLE_OPENROUTER = "OPENROUTER_API_KEY"
CLE_DEEPSEEK = "DEEPSEEK_API_KEY"
REESSAYABLE = {
    "cle_absente": False,
    "cle_refusee": False,
    "quota": True,
    "fournisseur": True,
    "reseau": True,
    "validation": False,
    "sortie_coupee": False,
    "inconnue": True,
}
CLASSES_OPENAI: dict[int, type[openai.APIStatusError]] = {
    400: openai.BadRequestError,
    401: openai.AuthenticationError,
    403: openai.PermissionDeniedError,
    404: openai.NotFoundError,
    429: openai.RateLimitError,
}


@pytest.fixture(autouse=True)
def sans_cles(monkeypatch: pytest.MonkeyPatch) -> None:
    for nom in (CLE_OPENROUTER, CLE_DEEPSEEK, "TYPESAFE_API_KEY"):
        monkeypatch.delenv(nom, raising=False)


def _reponse(statut: int, entetes: dict[str, str] | None = None) -> Any:
    requete = httpx.Request("POST", "https://fournisseur.test/v1/chat/completions")
    return httpx.Response(statut, headers=entetes or {}, request=requete)


def erreur_openai(statut: int, message: str = "erreur", entetes: dict | None = None) -> Exception:
    classe = CLASSES_OPENAI.get(statut, openai.InternalServerError)
    return classe(message, response=_reponse(statut, entetes), body=None)


def erreur_openrouter(statut: int, message: str = "erreur", entetes: dict | None = None):
    return OpenRouterDefaultError(message, _reponse(statut, entetes))


def erreur_httpx(statut: int, message: str = "erreur", entetes: dict | None = None) -> Exception:
    reponse = _reponse(statut, entetes)
    return httpx.HTTPStatusError(message, request=reponse.request, response=reponse)


FABRIQUES = [erreur_openai, erreur_openrouter, erreur_httpx]


def test_classer_range_chaque_statut_http_de_chaque_client_dans_sa_classe():
    # Bug attrapé : un 429 pris pour une erreur générique, un 401 pris pour une panne du
    # fournisseur, ou un client dont le statut (attribut ou `response`) n'est pas lu.
    table = {401: "cle_refusee", 403: "cle_refusee", 429: "quota", 400: "validation"}
    table |= {500: "fournisseur", 502: "fournisseur", 503: "fournisseur", 404: "inconnue"}
    for fabrique in FABRIQUES:
        for statut, classe in table.items():
            resultat = classer(fabrique(statut))
            assert resultat["classe"] == classe, (fabrique.__name__, statut)
            assert resultat["reessayable"] is REESSAYABLE[classe]


def test_classer_garde_le_message_du_fournisseur_coupe_a_300_et_rend_quatre_champs():
    # Bug attrapé : un message fixe remplace celui du fournisseur, un message de plusieurs ko
    # entre dans l'état, ou le dict n'a pas la forme de l'état `erreur`.
    resultat = classer(erreur_openai(400, "Le contexte dépasse la limite du modèle"))
    assert "Le contexte dépasse la limite du modèle" in resultat["message"]
    assert set(resultat) == {"classe", "message", "reessayable", "remise_a"}
    for fabrique in FABRIQUES:
        message = classer(fabrique(500, "x" * 1000))["message"]
        assert len(message) <= 300
        assert message.startswith("x" * 200)


def test_classer_une_connexion_impossible_ou_un_delai_depasse_est_reseau():
    # Bug attrapé : une coupure réseau (httpx, ou client `openai` reconnu par le nom de classe)
    # tombe dans `inconnue`.
    requete: Any = httpx.Request("POST", "https://fournisseur.test")
    for exception in (
        httpx.ConnectError("connexion refusée"),
        httpx.ReadTimeout("délai dépassé"),
        openai.APIConnectionError(request=requete),
        openai.APITimeoutError(request=requete),
    ):
        resultat = classer(exception)
        assert resultat["classe"] == "reseau"
        assert resultat["reessayable"] is True


def test_classer_une_sortie_coupee_par_la_limite_de_tokens_n_est_pas_reessayable():
    # Bug attrapé : on propose « Réessayer » : la même demande sera coupée au même endroit.
    completion = ChatCompletion(id="c", choices=[], created=0, model="m", object="chat.completion")

    resultat = classer(openai.LengthFinishReasonError(completion=completion))

    assert resultat["classe"] == "sortie_coupee"
    assert resultat["reessayable"] is False


def test_classer_une_exception_quelconque_est_inconnue_et_reessayable():
    # Bug attrapé : une exception inattendue est relancée au lieu d'être classée.
    resultat = classer(ValueError("x"))

    assert resultat["classe"] == "inconnue"
    assert resultat["reessayable"] is True
    assert resultat["remise_a"] is None


def test_classer_la_creation_d_un_modele_sans_cle_est_cle_absente_et_nomme_cette_cle():
    # Bug attrapé : le message nomme les deux clés ou aucune, au lieu de celle du fournisseur.
    for modele, cle, autre in (
        ("openrouter:anthropic/claude-sonnet-5.5", CLE_OPENROUTER, CLE_DEEPSEEK),
        ("deepseek:deepseek-chat", CLE_DEEPSEEK, CLE_OPENROUTER),
    ):
        with pytest.raises(Exception) as sortie:
            init_chat_model(modele)

        resultat = classer(sortie.value)

        assert resultat["classe"] == "cle_absente"
        assert resultat["reessayable"] is False
        assert cle in resultat["message"]
        assert autre not in resultat["message"]
        for mot in (".env", "langgraph dev", "config.py"):
            assert mot not in resultat["message"]


def test_classer_un_429_avec_retry_after_en_secondes_donne_l_heure_de_remise():
    # Bug attrapé : `remise_a` vide alors que le fournisseur donne le délai (en-têtes lus sur
    # l'exception ou sur sa réponse), ou le délai en secondes pris pour une heure.
    for fabrique in FABRIQUES:
        avant = datetime.now(UTC)
        resultat = classer(fabrique(429, "trop de requêtes", {"Retry-After": "120"}))
        apres = datetime.now(UTC)

        assert resultat["classe"] == "quota"
        remise = datetime.fromisoformat(resultat["remise_a"])
        assert remise.tzinfo is not None
        delai, marge = timedelta(seconds=120), timedelta(seconds=1)
        assert avant + delai - marge <= remise <= apres + delai + marge


def test_classer_un_429_avec_retry_after_en_date_http_donne_cette_heure():
    # Bug attrapé : seul le format en secondes est lu.
    resultat = classer(
        erreur_openai(429, "quota", {"Retry-After": "Wed, 21 Oct 2037 07:28:00 GMT"})
    )

    assert datetime.fromisoformat(resultat["remise_a"]) == datetime(2037, 10, 21, 7, 28, tzinfo=UTC)


def test_classer_un_429_sans_retry_after_lisible_n_invente_pas_d_heure_de_remise():
    # Bug attrapé : une heure de remise inventée, ou une exception sur un en-tête illisible.
    for entetes in ({}, {"Retry-After": "bientot"}):
        resultat = classer(erreur_openai(429, "quota", entetes))

        assert resultat["classe"] == "quota"
        assert resultat["remise_a"] is None


def test_classer_retire_les_chemins_du_message(tmp_path):
    # Bug attrapé : un chemin du poste (dossier personnel, dossier temporaire) sort vers
    # l'interface et les traces.
    chemin_temp = tmp_path / "projets" / "ventes" / "sources" / "ventes.csv"
    chemin_perso = Path.home() / ".constat" / "projets" / "ventes"

    resultat = classer(erreur_openai(500, f"échec sur {chemin_temp} puis sur {chemin_perso} fin"))

    assert str(chemin_temp) not in resultat["message"]
    assert str(tmp_path) not in resultat["message"]
    assert str(chemin_perso) not in resultat["message"]
    assert str(Path.home()) not in resultat["message"]
    assert "échec sur" in resultat["message"]


def test_classer_retire_le_chemin_avant_de_couper_pas_apres():
    # Bug attrapé : le message est coupé au milieu d'un chemin, puis nettoyé : le début du
    # chemin reste dans le message.
    chemin = Path(tempfile.gettempdir()) / "constat-secret" / "dossier" / "fichier.csv"

    resultat = classer(erreur_openai(500, "a" * 285 + f" {chemin}"))

    assert len(resultat["message"]) <= 300
    assert str(chemin)[:10] not in resultat["message"]


def test_classer_retire_la_valeur_d_une_cle_de_l_environnement_du_message(monkeypatch):
    # Bug attrapé : un fournisseur qui répète la clé dans son message de refus la fait sortir
    # vers l'interface et les traces.
    cle = "sk-or-v1-0123456789abcdef-valeur-factice"
    monkeypatch.setenv(CLE_OPENROUTER, cle)

    resultat = classer(erreur_openai(401, f"Clé invalide : {cle} (vérifie ton compte)"))

    assert cle not in resultat["message"]
    assert "Clé invalide" in resultat["message"]
