"""Spec 90 : sources liées à un fichier CSV du poste, redéposées quand il change.

`liens.json`, dans le dossier du projet : `{table: {chemin_fichier, taille, modifie_ns, sha256}}`.
Le chemin n'entre ni dans le profil (que le modèle voit), ni dans l'export ; `traces` le masque.

Seule lecture de l'app hors du dossier des données. Elle est bornée : fichier ordinaire en
`.csv` ou `.tsv` (jugé après résolution des liens symboliques, à chaque lecture), hors de ce
dossier, jamais écrit. Une source n'est écrite que par `projets.ajouter_source`.
"""

import contextlib
import hashlib
import stat
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb

from constat import projets
from constat.projets import ErreurProjet

NOM_FICHIER = "liens.json"
EXTENSIONS = frozenset({".csv", ".tsv"})

LIENS_ILLISIBLES = (
    "Le fichier des liens du projet (liens.json) est illisible : répare-le ou supprime-le."
)
ACCES_REFUSE = (
    "accès refusé par le système. Sur macOS, autorise l'accès dans Réglages Système, "
    "Confidentialité et sécurité, Fichiers et dossiers"
)
EN_ECRITURE = "le fichier change pendant sa lecture, nouvel essai à la prochaine vérification"

# Tout ce qui écrit une source liée ou son lien le tient. Fermer le sélecteur de fichiers rend le
# focus à la fenêtre : une vérification part donc en même temps qu'un dépôt à la main.
VERROU = threading.RLock()


class _EchecLecture(Exception):  # noqa: N818 (même convention que `ErreurProjet`)
    """Le fichier lié n'a pas été lu : `etat` de la vérification et raison à montrer."""

    def __init__(self, etat: str, raison: str) -> None:
        super().__init__(raison)
        self.etat = etat
        self.raison = raison


# --- liens.json ---------------------------------------------------------------------------------


def _charger(dossier: Path) -> dict | None:
    """Le contenu brut ; `{}` sans fichier, `None` s'il est illisible (il n'est alors pas écrasé)."""
    chemin = projets.sous(dossier, NOM_FICHIER)
    try:
        donnees = projets.lire_json(chemin) if chemin.exists() else {}
    except (OSError, ValueError):
        return None
    return donnees if isinstance(donnees, dict) else None


def _valide(table: Any, entree: Any) -> bool:
    """Le fichier peut être édité à la main : le chemin doit encore viser cette table."""
    chemin = entree.get("chemin_fichier") if isinstance(entree, dict) else None
    if not isinstance(chemin, str) or not Path(chemin).is_absolute():
        return False
    try:
        return projets.nom_de_table(Path(chemin).name) == table
    except ErreurProjet:
        return False


def lire(dossier: Path) -> dict[str, dict]:
    """`{table: entrée}` des liens valides ; vide si `liens.json` est absent ou illisible."""
    return {t: e for t, e in (_charger(dossier) or {}).items() if _valide(t, e)}


def _ecrire(dossier: Path, table: str, entree: dict | None) -> None:
    """Pose l'entrée de `table`, ou la retire (`None`)."""
    donnees = _charger(dossier)
    if donnees is None:
        raise ErreurProjet(LIENS_ILLISIBLES)
    if entree is None:
        donnees.pop(table, None)
    else:
        donnees[table] = entree
    projets.ecrire_json(projets.sous(dossier, NOM_FICHIER), donnees)


def retirer(dossier: Path, table: str) -> bool:
    """Retire le lien de `table` ; vrai s'il y en avait un. Sans lien, rien n'est écrit."""
    with VERROU:
        if table not in (_charger(dossier) or {}):
            return False
        _ecrire(dossier, table, None)
        return True


# --- Lecture du fichier lié ---------------------------------------------------------------------


def _chemin_saisi(valeur: Any) -> Path:
    """Le chemin collé, sans espaces ni guillemets de bord, `~` développé."""
    texte = valeur.strip().strip("\"'").strip() if isinstance(valeur, str) else ""
    if texte == "~" or texte.startswith("~/"):
        texte = str(Path.home()) + texte[1:]
    if not texte or "\0" in texte or not Path(texte).is_absolute():
        raise ErreurProjet("Chemin invalide : colle le chemin complet du fichier (/… ou ~/…).")
    return Path(texte)


def _dans(dossier: Path, chemin: Path) -> bool:
    """Par identité de dossier : macOS ne distingue pas la casse des noms."""
    if not dossier.exists():
        return False
    return any(parent.exists() and parent.samefile(dossier) for parent in chemin.parents)


def _raison_refus(chemin: Path, racine: Path) -> str | None:
    """Pourquoi ce fichier ne peut pas être lié, ou `None`. Lève `OSError` s'il est absent."""
    reel = chemin.resolve(strict=True)
    if not stat.S_ISREG(reel.stat().st_mode):
        return "ce n'est pas un fichier"
    if chemin.suffix.lower() not in EXTENSIONS or reel.suffix.lower() not in EXTENSIONS:
        return "seul un fichier .csv ou .tsv peut être lié"
    if _dans(racine, reel):
        return "ce fichier est dans le dossier des données de Constat"
    return None


def _lire_octets(chemin: Path) -> bytes:
    return chemin.read_bytes()


def _signature(chemin: Path) -> dict[str, int]:
    etat = chemin.stat()
    return {"taille": etat.st_size, "modifie_ns": etat.st_mtime_ns}


def _lire(chemin: Path, racine: Path, connue: dict | None = None) -> tuple[dict, bytes | None]:
    """Signature du fichier et ses octets, ou `None` si sa signature est celle de `connue` (il
    n'est alors pas lu). Lève `_EchecLecture`, ou `ErreurProjet` s'il est trop gros."""
    try:
        refus = _raison_refus(chemin, racine)
        if refus:
            raise _EchecLecture("refusee", refus)
        avant = _signature(chemin)
        if connue is not None and all(connue.get(cle) == avant[cle] for cle in avant):
            return avant, None
        projets.verifier_taille(avant["taille"])  # avant de charger le fichier en mémoire
        octets = _lire_octets(chemin)
        if _signature(chemin) != avant:
            raise _EchecLecture("en_ecriture", EN_ECRITURE)
    except PermissionError:
        raise _EchecLecture("acces_refuse", ACCES_REFUSE) from None
    except (OSError, RuntimeError):  # absent, volume débranché, boucle de liens symboliques
        raise _EchecLecture("introuvable", "fichier introuvable") from None
    return avant, octets


def _entree(chemin: Path, signature: dict, octets: bytes) -> dict:
    return {
        "chemin_fichier": str(chemin),
        **signature,
        "sha256": hashlib.sha256(octets).hexdigest(),
    }


# --- Actions ------------------------------------------------------------------------------------


def lier(racine: Path, id_projet: str, chemin_fichier: str) -> dict:
    """Dépose le fichier de ce chemin et retient le lien ; rend le profil et son compte rendu. Une
    source du même nom est remplacée comme par un redépôt. Un refus n'écrit rien."""
    dossier = projets.projet_existant(racine, id_projet)
    chemin = _chemin_saisi(chemin_fichier)
    with VERROU:
        if _charger(dossier) is None:
            raise ErreurProjet(LIENS_ILLISIBLES)
        try:
            signature, octets = _lire(chemin, racine)
        except _EchecLecture as echec:
            raise ErreurProjet(f"{_nommer(chemin, echec.raison)}.") from None
        assert octets is not None  # sans signature connue, le fichier est toujours lu
        profil = projets.ajouter_source(racine, id_projet, chemin.name, octets)
        _ecrire(dossier, profil["table"], _entree(chemin, signature, octets))
    return profil


def deposer_a_la_main(
    racine: Path, id_projet: str, nom_fichier: str, contenu: bytes, feuille: str | None = None
) -> dict:
    """`projets.ajouter_source`, qui délie la source remplacée (`lien_retire`) : sinon son fichier
    écraserait plus tard ce dépôt."""
    with VERROU:
        rendu = projets.ajouter_source(racine, id_projet, nom_fichier, contenu, feuille=feuille)
        if rendu.get("etat") == "feuille_a_choisir":
            return rendu
        if retirer(projets.projet_existant(racine, id_projet), rendu["table"]):
            rendu = {**rendu, "lien_retire": True}
    return rendu


def supprimer_source(racine: Path, id_projet: str, table: str) -> None:
    """`projets.supprimer_source`, et son lien. Un `liens.json` illisible n'empêche pas de
    supprimer : il ne lie plus rien."""
    with VERROU:
        projets.supprimer_source(racine, id_projet, table)
        retirer(projets.projet_existant(racine, id_projet), table)


def delier(racine: Path, id_projet: str, table: str) -> None:
    """La source et ses données restent ; elle ne suit plus son fichier."""
    dossier = projets.projet_existant(racine, id_projet)
    if not isinstance(table, str) or not retirer(dossier, table):
        raise ErreurProjet("Cette source n'est pas liée à un fichier.")


def actualiser(racine: Path, id_projet: str) -> list[dict]:
    """Redépose chaque source liée dont le fichier a changé. Un résultat par source liée non
    archivée : `{table, etat, message}`, et `source` (profil et compte rendu) si elle a changé. Un
    échec garde les données en place, le lien, et n'arrête pas les autres sources."""
    dossier = projets.projet_existant(racine, id_projet)
    with VERROU:
        profils = projets.profils_des_sources(dossier)
        archivees = projets.sources_archivees(dossier)
        return [
            _actualiser_une(racine, id_projet, dossier, table, entree, profils[table])
            for table, entree in lire(dossier).items()
            if table in profils and table not in archivees
        ]


def _actualiser_une(
    racine: Path, id_projet: str, dossier: Path, table: str, entree: dict, profil: dict
) -> dict:
    chemin = Path(entree["chemin_fichier"])

    def echec(etat: str, raison: str) -> dict:
        message = f"{_nommer(chemin, raison)}. {_donnees_gardees(profil)}"
        return {"table": table, "etat": etat, "message": message}

    try:
        signature, octets = _lire(chemin, racine, connue=entree)
        if octets is None:
            return {"table": table, "etat": "a_jour", "message": ""}
        nouvelle = _entree(chemin, signature, octets)
        if nouvelle["sha256"] == entree.get("sha256"):
            _ecrire(dossier, table, nouvelle)  # la date seule a changé : ne plus relire
            return {"table": table, "etat": "a_jour", "message": ""}
        source = projets.ajouter_source(racine, id_projet, chemin.name, octets)
        # La source est à jour même si le lien ne s'écrit pas : la prochaine vérification relira.
        with contextlib.suppress(OSError, ErreurProjet):
            _ecrire(dossier, table, nouvelle)
    except _EchecLecture as e:
        return echec(e.etat, e.raison)
    except ErreurProjet as e:
        return echec("refusee", str(e))
    except (OSError, ValueError, KeyError, duckdb.Error):
        return echec("refusee", "la mise à jour a échoué")
    return {
        "table": table,
        "etat": "actualisee",
        "message": "mise à jour depuis le fichier lié",
        "source": source,
    }


def _nommer(chemin: Path, raison: str) -> str:
    """Le nom du fichier, jamais son dossier (le message part dans les traces)."""
    return f"« {chemin.name} » : {raison.rstrip('.')}"


def _donnees_gardees(profil: dict) -> str:
    try:
        jour = datetime.fromisoformat(profil["depose_le"]).astimezone().strftime("%d/%m/%Y")
    except (KeyError, TypeError, ValueError):
        return "Les données en place sont gardées."
    return f"Les données du {jour} sont gardées."
