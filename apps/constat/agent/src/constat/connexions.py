"""Connexions locales et projet sensible (spec 34, décision 0010).

- Fichier `$CONSTAT_DATA_DIR/connexions.json` : une liste de connexions `{nom, adresse,
  variable_cle, modeles}`. Illisible, ou une seule entrée invalide : ignoré en bloc (`lister`
  le dit, comme `modeles.json`).
- Pilote `compatible` (`creer_modele`) : l'API de complétion de conversation d'OpenAI à
  `adresse`. Aucune redirection n'est suivie (la clé ne part pas vers une autre origine) ; un
  serveur éteint ou une redirection est une erreur de classe `reseau` (spec 09).
- Locale : l'hôte de l'adresse est `localhost`, `127.0.0.1` ou `[::1]`, jugé sur l'adresse lue
  à chaque appel, sans résolution de nom (un nom qui pointe ailleurs n'est pas détecté).
- Projet sensible : `refus_sensible` rend la réponse fixe d'un tour qui ne peut pas partir.

La clé se lit dans la variable d'environnement que la connexion nomme, à la création du
modèle : elle n'est ni rendue, ni écrite, ni journalisée. Les modules de `constat` sont
importés à l'appel (`config` charge `modeles`, qui charge ce module).
"""

import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

NOM_FICHIER = "connexions.json"
RESERVES = ("openrouter", "deepseek", "anthropic")
RE_NOM = re.compile(r"[a-z][a-z0-9-]{1,31}")
RE_VARIABLE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
RE_ID_MODELE = re.compile(r"\S{1,200}")
HOTES_LOCAUX = frozenset({"localhost", "127.0.0.1", "::1"})
MAX_NOM_MODELE = 80
# Serveur sans clé : le client exige une valeur, le serveur l'ignore.
SANS_CLE = "sans-cle"

REFUS_MODELE_LOCAL = "Projet sensible : choisis un modèle local."
REFUS_TRACES = "Projet sensible : coupe les traces LangSmith avant de continuer."
SERVEUR_LOCAL_ETEINT = "Le serveur local ne répond pas : vérifie qu'il tourne."
REDIRECTION_REFUSEE = (
    "Le serveur a redirigé la requête : refusé, pour que la clé ne parte pas ailleurs."
)
VARIABLES_TRACAGE = (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING_V2",
    "LANGCHAIN_TRACING",
)


def _config() -> Any:
    from constat import config

    return config


# --- Validation ---------------------------------------------------------------------------------


def _hote(adresse: object) -> str | None:
    """L'hôte en minuscules d'une adresse lisible, `None` sinon."""
    if not isinstance(adresse, str):
        return None
    try:
        return urlsplit(adresse).hostname
    except ValueError:
        return None


def est_locale(adresse: str) -> bool:
    """Vrai si l'hôte est `localhost`, `127.0.0.1` ou `[::1]` (ni réseau privé, ni `0.0.0.0`)."""
    return _hote(adresse) in HOTES_LOCAUX


def _adresse(valeur: object, libelle: str) -> str:
    def refus(raison: str) -> ValueError:
        return ValueError(f"Connexion « {libelle} » : adresse {raison}.")

    if not isinstance(valeur, str) or not valeur.strip():
        raise refus("manquante")
    if valeur != valeur.strip() or any(c.isspace() or ord(c) < 32 for c in valeur):
        raise refus("avec des espaces ou des caractères de contrôle")
    try:
        morceaux = urlsplit(valeur)
        morceaux.port  # noqa: B018 (lève `ValueError` sur un port invalide)
    except ValueError:
        raise refus("illisible") from None
    if morceaux.scheme not in ("http", "https"):
        raise refus("refusée : seuls http et https sont permis")
    if not morceaux.hostname:
        raise refus("sans hôte")
    if "@" in morceaux.netloc:
        raise refus("refusée : pas d'identifiants dans l'adresse")
    if "?" in valeur or "#" in valeur or morceaux.query or morceaux.fragment:
        raise refus("refusée : ni paramètres ni fragment")
    return valeur


def valider_adresse(valeur: object, libelle: str = "fournisseur") -> str:
    """Spec 72 : la règle d'adresse de la spec 34 pour un fournisseur ajouté ou essayé ; lève
    `ValueError` (message sans la valeur reçue)."""
    return _adresse(valeur, libelle)


def _variable(valeur: object, libelle: str) -> str | None:
    """Le nom d'une variable d'environnement, jamais celui d'une clé que le harnais réclame."""
    from constat import reglages

    if valeur is None:
        return None
    if not isinstance(valeur, str) or not RE_VARIABLE.fullmatch(valeur):
        raise ValueError(
            f"Connexion « {libelle} » : `variable_cle` doit être un nom de variable en "
            "majuscules, chiffres et tirets bas."
        )
    if valeur in {nom for nom, _ in reglages.CLES} or valeur.startswith("CONSTAT_"):
        raise ValueError(
            f"Connexion « {libelle} » : `variable_cle` ne peut pas nommer une clé du harnais."
        )
    return valeur


def _taille(valeur: object, champ: str, libelle: str) -> int | None:
    if valeur is None:
        return None
    if not isinstance(valeur, int) or isinstance(valeur, bool) or valeur <= 0:
        raise ValueError(f"Connexion « {libelle} » : `{champ}` doit être un entier positif.")
    return valeur


def _modele(brut: object, libelle: str, vus: set[str]) -> dict[str, Any]:
    if not isinstance(brut, dict):
        raise ValueError(f"Connexion « {libelle} » : un modèle doit être un objet.")
    id_ = brut.get("id")
    if not isinstance(id_, str) or not RE_ID_MODELE.fullmatch(id_):
        raise ValueError(f"Connexion « {libelle} » : `id` de modèle manquant ou invalide.")
    if id_ in vus:
        raise ValueError(f"Connexion « {libelle} » : modèle « {id_} » en double.")
    vus.add(id_)
    if not isinstance(brut.get("outils"), bool):
        raise ValueError(
            f"Connexion « {libelle} », modèle « {id_} » : `outils` (vrai ou faux) est "
            "obligatoire, faute de profil connu."
        )
    nom = brut.get("nom")
    nom = " ".join(nom.split())[:MAX_NOM_MODELE] if isinstance(nom, str) and nom.strip() else id_
    return {
        "id": id_,
        "nom": nom,
        "outils": brut["outils"],
        "fenetre": _taille(brut.get("fenetre"), "fenetre", libelle),
        "sortie_max": _taille(brut.get("sortie_max"), "sortie_max", libelle),
    }


def _connexion(brute: object, rang: int) -> dict[str, Any]:
    if not isinstance(brute, dict):
        raise ValueError(f"Connexion n° {rang} : un objet est attendu.")
    nom = brute.get("nom")
    if not isinstance(nom, str) or not RE_NOM.fullmatch(nom):
        raise ValueError(
            f"Connexion n° {rang} : `nom` en minuscules, chiffres et tirets, de 2 à 32 "
            "caractères, commençant par une lettre."
        )
    if nom in RESERVES:
        raise ValueError(f"Connexion « {nom} » : nom réservé ({', '.join(RESERVES)}).")
    modeles = brute.get("modeles")
    if not isinstance(modeles, list) or not modeles:
        raise ValueError(f"Connexion « {nom} » : au moins un modèle est attendu.")
    vus: set[str] = set()
    return {
        "nom": nom,
        "adresse": _adresse(brute.get("adresse"), nom),
        "variable_cle": _variable(brute.get("variable_cle"), nom),
        "modeles": [_modele(m, nom, vus) for m in modeles],
    }


def valider(entrees: object) -> list[dict[str, Any]]:
    """Les connexions validées, dans l'ordre ; la première invalide lève `ValueError` avec sa
    raison. Les champs inconnus (un `locale` forcé, par exemple) sont écartés."""
    if not isinstance(entrees, list):
        raise ValueError("connexions.json : une liste de connexions est attendue.")
    maximum = _config().MAX_CONNEXIONS
    if len(entrees) > maximum:
        raise ValueError(f"connexions.json : {maximum} connexions au plus.")
    valides: list[dict[str, Any]] = []
    noms: set[str] = set()
    for rang, brute in enumerate(entrees, start=1):
        connexion = _connexion(brute, rang)
        if connexion["nom"] in noms:
            raise ValueError(f"Connexion « {connexion['nom']} » : nom en double.")
        noms.add(connexion["nom"])
        valides.append(connexion)
    return valides


# --- Lecture ------------------------------------------------------------------------------------


def lire_toutes(racine: Path | None = None) -> tuple[list[dict[str, Any]], str]:
    """`(connexions valides, état du fichier)` : `absent`, `lu` ou `illisible` (alors aucune),
    doublons d'un fournisseur compris (voir `lire`)."""
    chemin = Path(racine if racine is not None else _config().DATA_DIR) / NOM_FICHIER
    if not chemin.is_file():
        return [], "absent"
    try:
        return valider(json.loads(chemin.read_text(encoding="utf-8"))), "lu"
    except (OSError, ValueError, RecursionError):
        return [], "illisible"


def lire(racine: Path | None = None) -> tuple[list[dict[str, Any]], str]:
    """Comme `lire_toutes`, sans les connexions dont le nom est déjà celui d'un fournisseur
    (préréglage ou personnalisé, spec 72) : le doublon est ignoré, `fournisseurs.lister` le dit."""
    from constat import fournisseurs

    valides, etat = lire_toutes(racine)
    if not valides:
        return valides, etat
    pris = fournisseurs.ids_pris(racine)
    return [c for c in valides if c["nom"] not in pris], etat


def _statut_cle(variable: str | None) -> str:
    if variable is None:
        return "sans_cle"
    return "configuree" if os.environ.get(variable, "").strip() else "manquante"


def lister(racine: Path) -> dict[str, Any]:
    """Volet « Connexions » : `{connexions, fichier}`. Chaque connexion porte `nom`, `adresse`,
    `locale` (recalculé), `variable_cle` (le nom, jamais la valeur), `cle` (`configuree`,
    `manquante` ou `sans_cle`) et `modeles`."""
    valides, etat = lire(racine)
    return {
        "connexions": [
            {
                **c,
                "locale": est_locale(c["adresse"]),
                "cle": _statut_cle(c["variable_cle"]),
            }
            for c in valides
        ],
        "fichier": etat,
    }


def variables_de_cle(racine: Path | None = None) -> list[str]:
    """Les noms des variables de clé déclarées (pour masquer leurs valeurs dans les erreurs)."""
    return [c["variable_cle"] for c in lire(racine)[0] if c["variable_cle"]]


def trouver(racine: Path | None, id_: object) -> tuple[dict[str, Any], str] | None:
    """`(connexion, id du modèle)` d'un `<nom>:<id>` déclaré, `None` pour tout autre modèle."""
    if not isinstance(id_, str):
        return None
    nom, _, id_modele = id_.partition(":")
    for connexion in lire(racine)[0]:
        if connexion["nom"] == nom and any(m["id"] == id_modele for m in connexion["modeles"]):
            return connexion, id_modele
    return None


def entrees_du_manifeste(racine: Path | None = None) -> list[dict[str, Any]]:
    """Les modèles des connexions, sous la forme du manifeste de la spec 33 : courants, sans
    prix (coût `inconnu`), sans cache."""
    return [
        {"id": f"{c['nom']}:{m['id']}", "nom": m["nom"], "statut": "courant", "cache": "aucun"}
        for c in lire(racine)[0]
        for m in c["modeles"]
    ]


def profil_declare(racine: Path | None, id_: object) -> dict[str, Any] | None:
    """Le profil d'un modèle de connexion : sa déclaration fait foi (appel d'outils, fenêtre,
    sortie maximale) ; `None` pour un autre modèle."""
    trouve = trouver(racine, id_)
    if trouve is None:
        return None
    connexion, id_modele = trouve
    modele = next(m for m in connexion["modeles"] if m["id"] == id_modele)
    profil: dict[str, Any] = {"tool_calling": modele["outils"]}
    if modele["fenetre"] is not None:
        profil["max_input_tokens"] = modele["fenetre"]
    if modele["sortie_max"] is not None:
        profil["max_output_tokens"] = modele["sortie_max"]
    return profil


def modele_local(racine: Path | None, id_: object) -> bool:
    """Vrai si `id_` est le modèle d'un fournisseur compatible (connexion déclarée, préréglage,
    personnalisé, spec 72) dont l'adresse est locale, jugée à l'instant. Natifs et tout modèle
    inconnu : faux."""
    from constat import fournisseurs

    trouve = fournisseurs.trouver_compatible(racine, id_)
    return trouve is not None and est_locale(trouve[0]["adresse"])


# --- Projet sensible ----------------------------------------------------------------------------


def tracage_actif() -> bool:
    """Le traçage LangSmith est actif pour ce serveur (`LANGSMITH_TRACING`, `true` ou `1`)."""
    return any(
        os.environ.get(nom, "").strip().lower() in ("true", "1") for nom in VARIABLES_TRACAGE
    )


def refus_sensible(racine: Path, projet: object, modele: object) -> str | None:
    """La réponse fixe d'un tour qui ne peut pas partir, `None` s'il peut. Projet non sensible :
    jamais de refus. Sensible : traçage actif, ou modèle qui n'est pas celui d'une connexion
    locale. Jugé à chaque appel : ni l'interface ni un fichier ne le tiennent à sa place."""
    from constat import projets

    if not projets.est_sensible(racine, projet):
        return None
    if tracage_actif():
        return REFUS_TRACES
    if not modele_local(racine, modele):
        return REFUS_MODELE_LOCAL
    return None


# --- Pilote `compatible` ------------------------------------------------------------------------


class ServeurInjoignable(httpx.ConnectError):
    """Connexion refusée ou expirée : `erreurs.classer` rend `phrase_constat`."""

    def __init__(self, message: str, phrase: str, *, request: httpx.Request) -> None:
        super().__init__(message, request=request)
        self.phrase_constat = phrase


class RedirectionRefusee(httpx.TransportError):
    """Réponse 3xx : refusée avant tout nouvel envoi (la clé ne part pas vers une autre origine)."""

    phrase_constat = REDIRECTION_REFUSEE


class CleAbsenteError(Exception):
    """La variable de clé de la connexion est absente ou vide ; `erreurs.classer` la nomme."""

    def __init__(self, variable_cle: str) -> None:
        super().__init__(f"Clé de modèle absente : {variable_cle}.")
        self.variable_cle = variable_cle


def _injoignable(
    erreur: httpx.TransportError, request: httpx.Request, local: bool, nom: str
) -> ServeurInjoignable:
    phrase = (
        SERVEUR_LOCAL_ETEINT
        if local
        else f"Le serveur de la connexion « {nom} » ne répond pas : vérifie qu'il tourne."
    )
    # La requête vient du transport : une `ConnectError` levée par le transport réel ne porte pas
    # encore la sienne (`erreur.request` lèverait `RuntimeError`).
    return ServeurInjoignable(str(erreur), phrase, request=request)


def _redirige(reponse: httpx.Response) -> bool:
    return 300 <= reponse.status_code < 400


class _Sync(httpx.BaseTransport):
    def __init__(self, interne: httpx.BaseTransport, local: bool, nom: str) -> None:
        self.interne, self.local, self.nom = interne, local, nom

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        try:
            reponse = self.interne.handle_request(request)
        except (httpx.ConnectError, httpx.ConnectTimeout) as erreur:
            raise _injoignable(erreur, request, self.local, self.nom) from erreur
        if _redirige(reponse):
            reponse.close()
            raise RedirectionRefusee("Redirection refusée.", request=request)
        return reponse

    def close(self) -> None:
        self.interne.close()


class _Async(httpx.AsyncBaseTransport):
    def __init__(self, interne: httpx.AsyncBaseTransport, local: bool, nom: str) -> None:
        self.interne, self.local, self.nom = interne, local, nom

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        try:
            reponse = await self.interne.handle_async_request(request)
        except (httpx.ConnectError, httpx.ConnectTimeout) as erreur:
            raise _injoignable(erreur, request, self.local, self.nom) from erreur
        if _redirige(reponse):
            await reponse.aclose()
            raise RedirectionRefusee("Redirection refusée.", request=request)
        return reponse

    async def aclose(self) -> None:
        await self.interne.aclose()


def garde_async(
    interne: httpx.AsyncBaseTransport, local: bool, nom: str
) -> httpx.AsyncBaseTransport:
    """Le transport gardé du pilote (redirection refusée, serveur éteint classé `reseau`), pour
    une autre requête que le modèle : la liste `/models` d'un fournisseur compatible (spec 72)."""
    return _Async(interne, local, nom)


def creer_modele(
    connexion: dict[str, Any],
    id_modele: str,
    *,
    max_tokens: int | None = None,
    transport: httpx.BaseTransport | None = None,
) -> BaseChatModel:
    """Le modèle d'une connexion : `init_chat_model` (pilote `openai`) à l'adresse de la
    connexion, la clé lue dans sa variable, aucune nouvelle tentative (une seule requête part),
    aucune redirection suivie. `transport` ne sert qu'aux tests."""
    variable = connexion.get("variable_cle")
    cle = ""
    if variable:
        cle = os.environ.get(variable, "").strip()
        if not cle:
            raise CleAbsenteError(variable)
    adresse = connexion["adresse"]
    local, nom = est_locale(adresse), str(connexion["nom"])
    sync = _Sync(transport or httpx.HTTPTransport(), local, nom)
    asynchrone = _Async(
        transport
        if isinstance(transport, httpx.AsyncBaseTransport)
        else httpx.AsyncHTTPTransport(),
        local,
        nom,
    )
    options: dict[str, Any] = {}
    if max_tokens is not None:
        options["max_tokens"] = max_tokens
    return init_chat_model(
        id_modele,
        model_provider="openai",
        base_url=adresse,
        api_key=cle or SANS_CLE,
        max_retries=0,
        http_client=httpx.Client(transport=sync, follow_redirects=False),
        http_async_client=httpx.AsyncClient(transport=asynchrone, follow_redirects=False),
        **options,
    )
