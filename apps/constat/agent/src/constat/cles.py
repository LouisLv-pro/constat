"""Clés d'API saisies dans l'app (spec 59, décision 0018).

Le trousseau du système (`keyring`, service `constat`, compte : le nom de la variable) garde la
clé ; l'environnement du processus la porte jusqu'au modèle. Le trousseau l'emporte sur
l'environnement d'origine, qui est gardé pour un retrait. Rien n'est écrit en clair, et aucune
valeur ne figure dans une exception, un message ou un journal.

`keyring` est synchrone : `enregistrer`, `retirer` et `charger` ne s'appellent pas sur la boucle
asynchrone (la route les passe à un fil). `etat` ne lit jamais le trousseau : il lit
l'environnement et la mémoire de ce module, donc la rubrique reste lisible quand le trousseau est
en panne.
"""

import os
import threading
import weakref
from pathlib import Path
from typing import Any

import keyring
from keyring.errors import PasswordDeleteError

from constat import fournisseurs

SERVICE = "constat"
MIN_CARACTERES = 8
MAX_CARACTERES = 512

NOM_INCONNU = "Clé inconnue."
VALEUR_REFUSEE = (
    f"Clé refusée : {MIN_CARACTERES} à {MAX_CARACTERES} caractères, sans espace ni saut de ligne."
)
TROUSSEAU_INDISPONIBLE = (
    "Trousseau du système indisponible sur ce poste. Posez la clé dans le fichier d'environnement."
)


class ErreurCle(Exception):  # noqa: N818 (même convention que `ErreurProjet`)
    """Un refus à message fixe : jamais la valeur reçue."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


_verrou = threading.RLock()
_verrou_gardiens = threading.Lock()
_charge = False
# Valeur de l'environnement au démarrage, par nom (`None` : variable absente).
_origine: dict[str, str | None] = {}
# Noms dont la clé en usage vient du trousseau.
_trousseau: set[str] = set()
# Faux dès qu'un appel au trousseau échoue, vrai dès qu'un appel réussit.
_disponible = True
# Objets qui gardent un modèle créé (méthode `oublier()`), sans les retenir en vie.
_gardiens: list[weakref.ReferenceType[Any]] = []


def noms(racine: Path | None = None) -> tuple[str, ...]:
    """Liste blanche calculée à chaque appel (spec 72, décision 0021) : natifs, préréglages,
    services et `CONSTAT_CLE_<ID>` des personnalisés existants. Lit `fournisseurs.json` : hors
    de la boucle asynchrone."""
    return fournisseurs.noms_cles(racine)


def a_oublier(objet: Any) -> None:
    """Inscrit un objet qui garde des modèles : `objet.oublier()` les jette à chaque changement
    de clé (le modèle porte l'ancienne)."""
    # Verrou à part : appelé sur la boucle par les fabriques de graphes, il ne doit jamais
    # attendre `_verrou`, tenu pendant un appel au trousseau (boîte d'accès du système).
    with _verrou_gardiens:
        _gardiens[:] = [r for r in _gardiens if r() is not None]
        _gardiens.append(weakref.ref(objet))


def _photographier(*ajoutes: str) -> None:
    """L'environnement d'origine, nom par nom, une seule fois chacun (un personnalisé ajouté
    après le démarrage est photographié à sa première clé)."""
    for nom in (*(noms() if not _origine else ()), *ajoutes):
        _origine.setdefault(nom, os.environ.get(nom))


def charger() -> None:
    """Démarrage : photographie l'environnement d'origine (une seule fois) et pose dans
    l'environnement chaque clé du trousseau. Un trousseau en panne ne bloque rien."""
    global _charge, _disponible
    if _charge:  # sans verrou : les fabriques de graphes l'appellent à chaque run, sur la boucle
        return
    with _verrou:
        if _charge:
            return
        _charge = True
        _photographier()
        for nom in noms():
            try:
                valeur = keyring.get_password(SERVICE, nom)
            except Exception:  # trousseau absent, verrouillé ou en panne : l'environnement sert
                _disponible = False
                continue
            if isinstance(valeur, str) and _valide(valeur.strip()):
                os.environ[nom] = valeur.strip()
                _trousseau.add(nom)


def disponible() -> bool:
    """Faux quand le dernier appel au trousseau a échoué : la rubrique Clés le dit. Lu en
    mémoire, sans interroger le trousseau."""
    return _disponible


def etat(nom: str) -> dict[str, Any]:
    """`{presente, source, fin}` : `fin` = les quatre derniers caractères, jamais plus."""
    valeur = os.environ.get(nom, "").strip()
    if not valeur:
        return {"presente": False, "source": None, "fin": None}
    source = "trousseau" if nom in _trousseau else "environnement"
    return {"presente": True, "source": source, "fin": valeur[-4:]}


def _controler_nom(nom: object) -> str:
    if not isinstance(nom, str) or nom not in noms():
        raise ErreurCle(NOM_INCONNU)
    return nom


def _valide(propre: str) -> bool:
    """ASCII imprimable, sans blanc : un octet nul ferait lever `os.environ`, un caractère hors
    ASCII casserait l'en-tête HTTP du fournisseur."""
    return (
        MIN_CARACTERES <= len(propre) <= MAX_CARACTERES
        and propre.isascii()
        and propre.isprintable()
        and " " not in propre
    )


def valeur_valide(valeur: str) -> bool:
    """Spec 72 : même règle pour la valeur d'un essai que pour une clé enregistrée."""
    return _valide(valeur.strip())


def _controler_valeur(valeur: object) -> str:
    if not isinstance(valeur, str):
        raise ErreurCle(VALEUR_REFUSEE)
    propre = valeur.strip()
    if not _valide(propre):
        raise ErreurCle(VALEUR_REFUSEE)
    return propre


def oublier_modeles() -> None:
    """Les gardiens inscrits jettent leur modèle créé (changement de clé, spec 62 : de `MODEL` ou
    d'un plafond de sortie, spec 81)."""
    with _verrou_gardiens:
        gardiens = list(_gardiens)
    for ref in gardiens:
        gardien = ref()
        if gardien is not None:
            gardien.oublier()


def _changee(nom: str) -> None:
    """Après un changement de clé : modèles oubliés, état du dernier test de cette clé effacé.
    Spec 108 : la clé LangSmith sert tout de suite."""
    from constat import envoi_traces, modeles, traces

    oublier_modeles()
    modeles.oublier_etat_cle(nom)
    if nom == envoi_traces.CLE:
        envoi_traces.oublier()
        traces.rebrancher()


def enregistrer(nom: str, valeur: str) -> dict[str, Any]:
    """Écrit la clé dans le trousseau, la pose dans l'environnement et rend son état. Refus :
    `ErreurCle` (nom ou valeur, message fixe, trousseau indisponible compris).

    La clé est relue (spec 107) : un trousseau peut ignorer l'écriture sans lever, et la clé
    serait perdue au redémarrage."""
    global _disponible
    nom = _controler_nom(nom)
    propre = _controler_valeur(valeur)
    with _verrou:
        _photographier(nom)
        panne = False
        try:
            keyring.set_password(SERVICE, nom, propre)
            panne = keyring.get_password(SERVICE, nom) != propre
        except Exception:  # le message du pilote peut citer la valeur : rien n'en est gardé
            panne = True
        _disponible = not panne
        if panne:
            raise ErreurCle(TROUSSEAU_INDISPONIBLE)
        os.environ[nom] = propre
        _trousseau.add(nom)
        _changee(nom)
        return etat(nom)


def retirer(nom: str) -> dict[str, Any]:
    """Retire la clé du trousseau ; l'environnement d'origine redevient la clé en usage, sinon la
    variable disparaît."""
    global _disponible
    nom = _controler_nom(nom)
    with _verrou:
        _photographier(nom)
        panne = False
        try:
            keyring.delete_password(SERVICE, nom)
        except PasswordDeleteError:
            # « Déjà absente », ou accès refusé : macOS rend la même erreur pour les deux. Une
            # clé encore lisible n'a pas été retirée et reprendrait la main au démarrage.
            try:
                panne = keyring.get_password(SERVICE, nom) is not None
            except Exception:
                panne = True
        except Exception:
            panne = True
        _disponible = not panne
        if panne:
            raise ErreurCle(TROUSSEAU_INDISPONIBLE)
        _trousseau.discard(nom)
        origine = _origine.get(nom)
        if origine is None:
            os.environ.pop(nom, None)
        else:
            os.environ[nom] = origine
        _changee(nom)
        return etat(nom)
