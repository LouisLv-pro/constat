"""Agents de l'utilisateur (spec 20, partie 2) : un réglage de la conversation qui restreint.

Un agent est un fichier `agents/<nom>.json` : global (`<racine>/agents/`) ou du projet
(`<racine>/projets/<id>/agents/`, le projet l'emporte à nom égal). Il porte
`{nom, description, skill, outils, modele}` : un skill existant (pas de prompt libre), un
sous-ensemble non vide des outils de la conversation, un modèle de `config.MODELES_PERMIS` ou
aucun (modèle par défaut). Une définition invalide est refusée et rien n'est écrit ; un fichier
invalide à la lecture vaut absent.

Le modèle d'un agent est créé par `init_chat_model` à la demande, un par nom, gardé dans un
`CacheModeles` : rien ne crée de modèle à l'import.
"""

import contextlib
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from constat import cles, config, connexions, fournisseurs, modeles, skills
from constat.projets import ErreurProjet, ecrire_json, lire_json, projet_existant

PORTEES = ("global", "projet")
OUTILS = ("interroger", "composer_support", "memoriser", "enregistrer")
# Spec 109 : afficher ne montre que ce qu'interroger a calculé ; il le suit, sans case à cocher et
# sans toucher aux agents déjà enregistrés. Spec 112 : un tableau de bord suit de même le support.
# Spec 115 : relire suit interroger, dont le refus le nomme.
SUIVENT = {
    "interroger": ("relire", "afficher"),
    "composer_support": ("composer_tableau_de_bord",),
}
MAX_DESCRIPTION = 200
DOSSIER = "agents"


def _valider_nom(nom: object) -> str:
    if not isinstance(nom, str) or not skills.RE_NOM.fullmatch(nom):
        raise ErreurProjet(
            "Nom d'agent invalide : 2 à 32 caractères, minuscules, chiffres et tirets."
        )
    return nom


def _dossier(racine: Path, portee: object, id_projet: str | None) -> Path:
    if portee == "global":
        return Path(racine) / DOSSIER
    if portee == "projet":
        if not isinstance(id_projet, str):
            raise ErreurProjet("Un agent de projet demande un projet.")
        return projet_existant(racine, id_projet) / DOSSIER
    raise ErreurProjet(f"Portée d'agent inconnue : {portee!r}. Valeurs : global, projet.")


def _outils(outils: object) -> list[str]:
    if not isinstance(outils, list) or not outils:
        raise ErreurProjet(f"Outils : une liste non vide parmi {', '.join(OUTILS)}.")
    inconnus = [o for o in outils if o not in OUTILS]
    if inconnus:
        raise ErreurProjet(
            f"Outil inconnu : {', '.join(map(str, inconnus))}. Valeurs : {', '.join(OUTILS)}."
        )
    return [o for o in OUTILS if o in outils]  # ordre des outils de la conversation


def outils_permis(agent: Mapping[str, Any]) -> set[str]:
    """Les outils donnés au tour : ceux que l'agent coche et ceux qui les suivent (`SUIVENT`)."""
    return {o for coche in agent["outils"] for o in (coche, *SUIVENT.get(coche, ()))}


def _modele(modele: object) -> str | None:
    """Spec 33 : un modèle permis, pas `ancien`, qui appelle des outils (`modeles.controler`)."""
    if modele is None or modele == "":
        return None
    return modeles.controler(modele)


def _raisonnement(niveau: object) -> str | None:
    """Spec 33 : un niveau de raisonnement (mot court en minuscules) ou aucun. Il n'est passé
    au modèle que s'il figure dans son profil (`modeles.niveau_retenu`)."""
    if niveau is None or niveau == "":
        return None
    if not isinstance(niveau, str) or not modeles.RE_NIVEAU.fullmatch(niveau):
        raise ErreurProjet("Niveau de raisonnement invalide : un mot court en minuscules.")
    return niveau


def _description(description: object) -> str:
    if not isinstance(description, str):
        raise ErreurProjet("La description de l'agent doit être un texte.")
    description = " ".join(description.split())
    if len(description) > MAX_DESCRIPTION:
        raise ErreurProjet(f"Description trop longue : {MAX_DESCRIPTION} caractères au plus.")
    return description


def _valider(brut: object) -> dict[str, Any]:
    """Un agent lu sur disque, revalidé comme à l'écriture (le skill excepté)."""
    if not isinstance(brut, dict):
        raise ErreurProjet("Agent illisible.")
    skill = brut.get("skill")
    if not isinstance(skill, str) or not skills.RE_NOM.fullmatch(skill):
        raise ErreurProjet("Agent illisible.")
    return {
        "nom": _valider_nom(brut.get("nom")),
        "description": _description(brut.get("description", "")),
        "skill": skill,
        "outils": _outils(brut.get("outils")),
        "modele": _modele(brut.get("modele")),
        "raisonnement": _raisonnement(brut.get("raisonnement")),
    }


def _lire_fichier(chemin: Path) -> dict[str, Any] | None:
    if not chemin.is_file() or not skills.RE_NOM.fullmatch(chemin.stem):
        return None
    # Trop gros (taille vue avant toute lecture) ou trop imbriqué (`RecursionError`) : absent.
    with contextlib.suppress(OSError, ValueError, RecursionError, ErreurProjet):
        if chemin.stat().st_size > config.MAX_AGENT_KO * 1024:
            return None
        agent = _valider(lire_json(chemin))
        if agent["nom"] == chemin.stem:
            return agent
    return None


def _dossiers(racine: Path, id_projet: str | None) -> list[tuple[str, Path]]:
    """Du plus faible au plus fort : global, puis projet."""
    dossiers = [("global", Path(racine) / DOSSIER)]
    if id_projet is not None:
        dossiers.append(("projet", projet_existant(racine, id_projet) / DOSSIER))
    return dossiers


def lister(racine: Path, id_projet: str | None = None) -> list[dict[str, Any]]:
    """`{nom, description, skill, outils, modele, portee}` par agent, par ordre alphabétique ;
    à nom égal, l'agent du projet l'emporte."""
    trouves: dict[str, dict[str, Any]] = {}
    for portee, dossier in _dossiers(racine, id_projet):
        if not dossier.is_dir():
            continue
        for chemin in sorted(dossier.glob("*.json")):
            agent = _lire_fichier(chemin)
            if agent is not None:
                trouves[agent["nom"]] = {**agent, "portee": portee}
    return [trouves[nom] for nom in sorted(trouves)]


def lire(racine: Path, id_projet: str | None, nom: str) -> dict[str, Any]:
    """L'agent retenu à ce nom (le projet, sinon le global) ; inconnu : `ErreurProjet`."""
    _valider_nom(nom)
    for portee, dossier in reversed(_dossiers(racine, id_projet)):
        agent = _lire_fichier(dossier / f"{nom}.json")
        if agent is not None:
            return {**agent, "portee": portee}
    raise ErreurProjet(f"Agent inconnu : {nom}.")


def definir(
    racine: Path,
    portee: str,
    id_projet: str | None,
    nom: str,
    description: str,
    skill: str,
    outils: list[str],
    modele: str | None = None,
    raisonnement: str | None = None,
    creation: bool = False,
) -> dict[str, Any]:
    """Écrit un agent global ou de projet. Refuse un nom invalide, un skill inconnu, un outil
    inconnu, une liste vide, un modèle hors `MODELES_PERMIS` (ou ancien, ou sans appel
    d'outils, spec 33), un niveau de raisonnement illisible, une description trop longue et, à la
    création, un nom déjà pris dans la même portée ; rien n'est écrit en cas de refus. Un skill
    désactivé est accepté (le tour le refusera)."""
    _valider_nom(nom)
    dossier = _dossier(racine, portee, id_projet)
    if creation and (dossier / f"{nom}.json").exists():
        raise ErreurProjet(
            f"Le nom {nom} est déjà pris par un agent {skills.LIEUX[portee]} : choisis-en un "
            "autre, ou modifie cet agent."
        )
    agent = {
        "nom": nom,
        "description": _description(description),
        "skill": skill,
        "outils": _outils(outils),
        "modele": _modele(modele),
        "raisonnement": _raisonnement(raisonnement),
    }
    if not isinstance(skill, str):
        raise ErreurProjet("Un agent demande un skill.")
    # Un agent global ne voit que les skills de tous les projets (intégrés et globaux).
    skills.lire(racine, id_projet if portee == "projet" else None, skill)
    # Le nom est validé par sa regex : `<nom>.json` reste dans le dossier.
    ecrire_json(dossier / f"{nom}.json", agent)
    return {**agent, "portee": portee}


def supprimer(racine: Path, portee: str, id_projet: str | None, nom: str) -> None:
    _valider_nom(nom)
    chemin = _dossier(racine, portee, id_projet) / f"{nom}.json"
    if not chemin.is_file():
        raise ErreurProjet(f"Agent inconnu : {nom}.")
    chemin.unlink()


class CacheModeles:
    """Le modèle d'un agent, créé à la première demande par `init_chat_model` et gardé, un par
    nom. Même plafond de sortie que le modèle de la conversation, borné par le modèle (spec 81) :
    un agent ne relâche rien. `max_tokens` est un entier fixe ou une fonction sans argument lue à
    la création, pour qu'un changement de réglage s'applique au message suivant après oubli."""

    def __init__(
        self,
        racine: Path | None = None,
        max_tokens: int | Callable[[], int] | None = None,
    ) -> None:
        self._modeles: dict[str, BaseChatModel] = {}
        self._racine = racine
        self._max_tokens = max_tokens
        # Appelé dans un fil en async (relecture lot 3) : un seul modèle créé par nom.
        self._verrou = threading.Lock()
        cles.a_oublier(self)  # spec 59 : un modèle porte la clé d'avant

    def oublier(self) -> None:
        with self._verrou:
            self._modeles.clear()

    def modele(self, nom: str) -> BaseChatModel:
        with self._verrou:
            return self._modele(nom)

    def _modele(self, nom: str) -> BaseChatModel:
        if nom not in self._modeles:
            reglage = self._max_tokens() if callable(self._max_tokens) else self._max_tokens
            max_tokens = modeles.plafond_sortie_du_modele(nom, reglage or config.MAX_TOKENS_SORTIE)
            # Spec 34 et 72 : le modèle d'un fournisseur compatible (préréglage, personnalisé,
            # connexion déclarée) passe par le pilote `compatible` ; un natif par `init_chat_model`.
            trouve = fournisseurs.trouver_compatible(self._racine, nom)
            if trouve is not None:
                self._modeles[nom] = connexions.creer_modele(*trouve, max_tokens=max_tokens)
            else:
                self._modeles[nom] = init_chat_model(nom, max_tokens=max_tokens)
        return self._modeles[nom]
