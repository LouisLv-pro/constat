"""Où partent les traces LangSmith, et si LangSmith les accepte (spec 108, décision 0035).

Une clé LangSmith ne vaut que dans la région du compte. La région choisie est dans
`$CONSTAT_DATA_DIR/langsmith.json` ; `LANGSMITH_ENDPOINT`, posée dans l'environnement, l'emporte.
Aucune variable n'est modifiée : `traces.brancher_masquage` donne l'adresse à son client.

Ce que LangSmith a répondu est gardé en mémoire (`Suivi`), jamais la clé ni le contenu d'un envoi.
"""

import os
import threading
from pathlib import Path
from typing import Any

import httpx

from constat import config

NOM_FICHIER = "langsmith.json"
CLE = "LANGSMITH_API_KEY"
VARIABLES_ADRESSE = ("LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT")
VARIABLES_ESPACE = ("LANGSMITH_WORKSPACE_ID", "LANGCHAIN_WORKSPACE_ID")
# id : (nom, préfixe des adresses). https://docs.langchain.com/langsmith/cloud-regions
REGIONS: dict[str, tuple[str, str]] = {
    "us": ("États-Unis", ""),
    "eu": ("Europe", "eu."),
    "apac": ("Asie-Pacifique", "apac."),
    "aws": ("États-Unis (AWS)", "aws."),
    "azure": ("États-Unis (Azure)", "azure."),
}
REGION_PAR_DEFAUT = "us"
ACCEPTEE, REFUSEE, INJOIGNABLE = "acceptee", "refusee", "injoignable"
DELAI_S = 5
# Un lot vide : LangSmith contrôle la clé avant de le refuser (422). Rien n'est créé.
LIMITE = "constat"
LOT_VIDE = f"--{LIMITE}--\r\n".encode()

REFUS_REGION = "Région LangSmith inconnue."
REFUS_FIXEE = "Région fixée par LANGSMITH_ENDPOINT dans l'environnement du serveur."


class Suivi:
    """La réponse de LangSmith pour une clé et une région. Un par client de traces : un envoi
    retardataire de l'ancien client n'écrit que dans le sien."""

    def __init__(self) -> None:
        self.reponse: str | None = None

    def noter(self, code: int) -> None:
        """Le code d'un envoi. Une panne ou une limite passagère ne dit rien de la clé."""
        if code in (401, 403):
            self.reponse = REFUSEE
        elif 200 <= code < 300:
            self.reponse = ACCEPTEE


# Un changement de clé ou de région à la fois : sinon le client garderait l'avant-dernier.
VERROU = threading.RLock()
_suivi = Suivi()
_region: str | None = None
_demarrage: threading.Thread | None = None


def charger(racine: Path | None = None) -> None:
    """Lit la région choisie. Un fichier absent, abîmé ou d'une autre version : aucun choix."""
    from constat.projets import lire_json

    global _region
    try:
        lu = lire_json(Path(racine or config.DATA_DIR) / NOM_FICHIER)
    except (OSError, ValueError):
        lu = None
    region = lu.get("region") if isinstance(lu, dict) else None
    _region = region if isinstance(region, str) and region in REGIONS else None


def _variable(*noms: str) -> str:
    """La première variable posée et non vide, sinon `""`."""
    return next((v for nom in noms if (v := os.environ.get(nom, "").strip())), "")


def _adresse_fixee() -> str | None:
    return _variable(*VARIABLES_ADRESSE).rstrip("/") or None


def _adresse_de(region: str) -> str:
    return config.ADRESSE_LANGSMITH.replace("{prefixe}", REGIONS[region][1]).rstrip("/")


def adresse() -> str:
    """L'adresse où partent les traces."""
    return _adresse_fixee() or _adresse_de(_region or REGION_PAR_DEFAUT)


def suivre(client: Any) -> None:
    """Note le code de chaque envoi de `client`. Un confort : sans session, les traces partent."""
    suivi = _suivi

    def noter(reponse: Any, *_: Any, **__: Any) -> None:
        if reponse.request.method == "POST":
            suivi.noter(reponse.status_code)

    session = getattr(client, "session", None)
    if session is not None:
        session.hooks["response"].append(noter)


def oublier() -> None:
    """Après un changement de clé ou de région : la réponse d'avant ne vaut plus."""
    global _suivi
    _suivi = Suivi()


def etat() -> dict[str, Any]:
    """`{region, source, reponse, regions}`. `region` est `None` pour une adresse hors de la liste
    (LangSmith hébergé soi-même) : l'adresse n'est pas rendue, elle peut porter un identifiant."""
    fixee = _adresse_fixee()
    if fixee is not None:
        region = next((r for r in REGIONS if _adresse_de(r) == fixee), None)
        source = "environnement"
    else:
        region = _region or REGION_PAR_DEFAUT
        source = "utilisateur" if _region else "defaut"
    return {
        "region": region,
        "source": source,
        "reponse": _suivi.reponse,
        "regions": [
            {"id": id_, "nom": nom, "site": f"{prefixe}smith.langchain.com"}
            for id_, (nom, prefixe) in REGIONS.items()
        ],
    }


def definir_region(racine: Path, region: object) -> dict[str, Any]:
    """Écrit le choix et recrée le client de traces : la région sert tout de suite."""
    from constat import traces
    from constat.projets import ErreurProjet, ecrire_json

    global _region
    if _adresse_fixee() is not None:
        raise ErreurProjet(REFUS_FIXEE)
    if not isinstance(region, str) or region not in REGIONS:
        raise ErreurProjet(REFUS_REGION)
    with VERROU:
        ecrire_json(Path(racine) / NOM_FICHIER, {"region": region})
        _region = region
        oublier()
        traces.rebrancher()
    return etat()


def _envoyer_un_lot_vide(cle: str) -> int:
    """Le code rendu, `0` sans réponse. Mêmes en-têtes que le SDK : guillemets d'une clé collée ôtés,
    espace de travail d'une clé d'organisation."""
    try:
        url = httpx.URL(f"{adresse()}/runs/multipart")
        entetes = {
            "x-api-key": cle.strip("\"'"),
            "content-type": f"multipart/form-data; boundary={LIMITE}",
        }
        if espace := _variable(*VARIABLES_ESPACE).strip("\"'"):
            entetes["x-tenant-id"] = espace
        return httpx.post(
            url.copy_with(userinfo=b""),  # httpx journalise l'adresse : jamais un identifiant
            auth=(url.username, url.password) if url.userinfo else None,
            headers=entetes,
            content=LOT_VIDE,
            timeout=DELAI_S,
        ).status_code
    except Exception:  # jamais le message : il peut répéter la clé
        return 0


def verifier() -> dict[str, Any]:
    """Demande à LangSmith s'il accepte la clé en usage, par un envoi vide : aucune donnée ne part.
    Sans clé, rien n'est demandé. Ne lève pas."""
    suivi, cle = _suivi, _variable(CLE)
    if cle:
        code = _envoyer_un_lot_vide(cle)
        suivi.noter(code)
        if code in (400, 422):
            suivi.reponse = ACCEPTEE
        elif not 200 <= code < 300 and code not in (401, 403):
            suivi.reponse = INJOIGNABLE
    return etat()


def verifier_au_demarrage() -> None:
    """En arrière-plan, sans retenir ni le démarrage ni l'arrêt du serveur."""
    global _demarrage
    _demarrage = threading.Thread(target=verifier, name="langsmith-verification", daemon=True)
    _demarrage.start()


def attendre_le_demarrage() -> None:
    """L'accueil peut demander le diagnostic avant la réponse : il lui laisse une seconde au plus."""
    if _demarrage is not None:
        _demarrage.join(1)


# Lu à l'import, comme `config` : jamais sur la boucle du serveur.
charger()
