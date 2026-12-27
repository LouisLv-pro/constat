"""Échec d'un appel au modèle, classé pour l'état `erreur` du fil (spec 09).

`classer(exception)` est pure : elle rend `{classe, message, reessayable, remise_a}`. Le statut
HTTP est lu par attributs (`status_code`, `response`) : les clients `openai` (DeepSeek), le SDK
`openrouter` et `httpx` le portent ainsi, sans importer leurs paquets ici.
"""

import os
import re
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx

from constat import config, connexions
from constat.diagnostic import CLES_FOURNISSEUR
from constat.resultat import sans_chemins

LONGUEUR_MESSAGE = 300
# Nom d'une variable d'environnement qui porte un secret.
RE_SECRET = re.compile("KEY|TOKEN|SECRET", re.IGNORECASE)
# Une valeur plus courte n'est pas masquée : elle se confondrait avec des mots du message.
LONGUEUR_MIN_SECRET = 8
MASQUE = "[clé masquée]"
SORTIE_COUPEE = "Réponse coupée par la limite de tokens de sortie."
# Spec 97.
APPEL_ILLISIBLE = "Le modèle a envoyé plusieurs fois un appel d'outil illisible."
REPONSE_VIDE = "Le modèle n'a rien répondu."

# « Réessayer », selon le tableau de la spec.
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
# Exceptions de connexion des clients sans `httpx` commun (noms de classe) : `openai`
# (`APIConnectionError`, mère de `APITimeoutError`) et le SDK `openrouter` (`NoResponseError`).
RESEAU_PAR_NOM = frozenset({"APIConnectionError", "NoResponseError"})


def _nettoye(texte: str) -> str:
    """Sans chemin du poste ni valeur d'une clé de l'environnement, puis coupé (dans cet ordre)."""
    texte = sans_chemins(texte, Path(config.DATA_DIR))
    # Spec 34 : la clé d'une connexion se masque aussi, quel que soit le nom de sa variable.
    declarees = set(connexions.variables_de_cle(Path(config.DATA_DIR)))
    for nom, valeur in os.environ.items():
        valeur = valeur.strip()
        # Spec 72 : la clé d'un fournisseur personnalisé (`CONSTAT_CLE_<ID>`) se masque aussi.
        secret = RE_SECRET.search(nom) or nom in declarees or nom.startswith("CONSTAT_CLE_")
        if secret and len(valeur) >= LONGUEUR_MIN_SECRET:
            texte = texte.replace(valeur, MASQUE)
    return " ".join(texte.split())[:LONGUEUR_MESSAGE]


def erreur(classe: str, message: str, remise_a: str | None = None) -> dict[str, Any]:
    """La valeur de l'état `erreur` (message nettoyé et coupé)."""
    return {
        "classe": classe,
        "message": _nettoye(message),
        "reessayable": REESSAYABLE[classe],
        "remise_a": remise_a,
    }


def _statut(exception: BaseException) -> int | None:
    statut = getattr(exception, "status_code", None)
    if not isinstance(statut, int):
        statut = getattr(getattr(exception, "response", None), "status_code", None)
    return statut if isinstance(statut, int) else None


def _remise_a(exception: BaseException) -> str | None:
    """L'heure donnée par `Retry-After` (secondes ou date HTTP), ISO 8601 avec fuseau ; sinon
    `None`, jamais une heure inventée."""
    entetes = getattr(exception, "headers", None)
    if entetes is None:
        entetes = getattr(getattr(exception, "response", None), "headers", None)
    valeur = str(entetes.get("retry-after") or "").strip() if entetes is not None else ""
    if valeur.isdigit():
        return (datetime.now(UTC) + timedelta(seconds=int(valeur))).isoformat()
    try:
        remise = parsedate_to_datetime(valeur)
    except (TypeError, ValueError, IndexError):
        return None
    return (remise if remise.tzinfo else remise.replace(tzinfo=UTC)).isoformat()


def _cle_absente(texte: str) -> str | None:
    """La clé du fournisseur que la création du modèle réclame (« … must be set »)."""
    if "must be set" not in texte:
        return None
    return next((cle for cle in CLES_FOURNISSEUR.values() if cle in texte), None)


def _classe_http(statut: int) -> str:
    if statut in (401, 403):
        return "cle_refusee"
    if statut == 429:
        return "quota"
    if statut == 400:
        return "validation"
    if statut >= 500:
        return "fournisseur"
    return "inconnue"  # un code que le tableau ne nomme pas


def _reseau(exception: BaseException) -> bool:
    if isinstance(exception, (httpx.TransportError, ConnectionError, TimeoutError)):
        return True
    return any(classe.__name__ in RESEAU_PAR_NOM for classe in type(exception).__mro__)


def _phrase_fixe(exception: BaseException) -> str | None:
    """`phrase_constat` de l'exception ou de ses causes (quelques niveaux), sinon `None`."""
    courante: BaseException | None = exception
    for _ in range(5):
        if courante is None:
            return None
        phrase = getattr(courante, "phrase_constat", None)
        if isinstance(phrase, str):
            return phrase
        courante = courante.__cause__ or courante.__context__
    return None


def classer(exception: BaseException) -> dict[str, Any]:
    """Classe l'échec d'un appel au modèle (tableau de la spec 09). Ne lève jamais."""
    texte = str(exception) or type(exception).__name__
    # Spec 34 : la variable de clé d'une connexion absente (son nom, jamais sa valeur).
    if isinstance(variable := getattr(exception, "variable_cle", None), str):
        return erreur("cle_absente", f"Clé de modèle absente : {variable}.")
    if cle := _cle_absente(texte):
        return erreur("cle_absente", f"Clé de modèle absente : {cle}.")
    if type(exception).__name__ == "LengthFinishReasonError":  # client `openai`
        return erreur("sortie_coupee", SORTIE_COUPEE)
    statut = _statut(exception)
    if statut is not None:
        classe = _classe_http(statut)
        return erreur(classe, texte, _remise_a(exception) if classe == "quota" else None)
    if _reseau(exception):
        # Spec 34 : le client enveloppe l'échec (« Connection error. ») ; la phrase fixe du
        # pilote `compatible` (serveur éteint, redirection refusée) se lit dans la chaîne.
        return erreur("reseau", _phrase_fixe(exception) or texte)
    return erreur("inconnue", texte)
