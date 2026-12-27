"""Rubriques Général, Clés et À propos des Paramètres (spec 13), réglages modifiables (spec 62).

Les réglages exposés sont une liste blanche (`reglages_defs.DEFS`) : rien d'autre de `config` ne
sort. Une clé n'est jamais lue pour sa valeur, seulement pour sa présence. Aucun chemin du
disque, aucune autre variable d'environnement n'est renvoyée.
"""

import importlib.metadata
import os
import threading
from pathlib import Path
from typing import Any

from constat import config, reglages_defs

# Lire, modifier, écrire et poser sur `config` : un enregistrement à la fois.
_VERROU = threading.Lock()

# (nom, libellé, défaut) des réglages de la liste blanche.
REGLAGES: tuple[tuple[str, str, str | int | float], ...] = tuple(
    (d.nom, d.libelle, d.defaut) for d in reglages_defs.DEFS
)

# (variable, rôle).
CLES: tuple[tuple[str, str], ...] = (
    ("OPENROUTER_API_KEY", "modèle"),
    ("ANTHROPIC_API_KEY", "modèle"),
    ("DEEPSEEK_API_KEY", "modèle"),
    ("TYPESAFE_API_KEY", "décisions typées"),
    ("LANGSMITH_API_KEY", "traces"),
)

INTROUVABLE = "introuvable"


def _pose(variable: str) -> bool:
    """Vrai si la variable existe et n'est pas vide : sa valeur n'est pas lue plus loin."""
    return bool(os.environ.get(variable, "").strip())


def version_paquet(nom: str) -> str:
    try:
        return importlib.metadata.version(nom)
    except importlib.metadata.PackageNotFoundError:
        return INTROUVABLE


def _lister() -> list[dict[str, Any]]:
    from constat import modeles  # import tardif : `modeles` lit `reglages.CLES`

    reglages = []
    for d in reglages_defs.DEFS:
        variable = f"CONSTAT_{d.nom}"
        surcharge = _pose(variable)
        if surcharge:
            source = "environnement"
        elif d.nom in config.REGLAGES_UTILISATEUR:
            source = "utilisateur"
        else:
            source = "defaut"
        choix: list[str] | None = None
        if d.nom == "MODEL":
            # Seulement ce que `controler` accepterait ; une valeur choisie mais inutilisable
            # est gardée en tête. Spec 94 : la valeur de repli du code n'est pas un choix.
            choix = [m for m in modeles.permis() if modeles.acceptable(m)]
            if modeles.defaut_choisi() and config.MODEL not in choix:
                choix.insert(0, config.MODEL)
        elif d.nom == "NIVEAU_RAISONNEMENT":
            choix = list(reglages_defs.NIVEAUX)
        reglages.append(
            {
                "nom": d.nom,
                "libelle": d.libelle,
                "valeur": getattr(config, d.nom),
                "defaut": d.defaut,
                "source": source,
                "type": d.type,
                "min": d.min,
                "max": d.max,
                "choix": choix,
                "surcharge": surcharge,
                "variable": variable if surcharge else None,
            }
        )
    return reglages


def _etat() -> dict[str, Any]:
    return {"reglages": _lister(), "ignores": list(config.REGLAGES_IGNORES)}


def _refuser(refus: list[str]) -> None:
    from constat.projets import ErreurProjet

    raise ErreurProjet(" ; ".join(refus))


def _fixe(nom: str, d: reglages_defs.Def) -> str:
    return f"{d.libelle} ({nom}) : fixé par l'environnement (CONSTAT_{nom}), non modifiable."


def _contenu_a_reecrire(racine: Path) -> dict[str, Any]:
    """Le fichier lu pour être réécrit. S'il existe et est illisible, il est copié d'abord en
    `reglages.json.illisible` (la copie précédente est remplacée) : une édition à la main
    cassée n'est pas perdue."""
    contenu = reglages_defs.lire_brut(racine)
    if contenu is None:
        reglages_defs.sauvegarder_illisible(racine)
        return {}
    return contenu


def definir_reglages(racine: Path, valeurs: Any) -> dict[str, Any]:
    """Spec 62 : tout est validé avant la première écriture ; un refus annule l'ensemble.
    Fichier écrit d'abord, puis valeur posée sur `config` (sans le recharger)."""
    with _VERROU:
        return _definir(racine, valeurs)


def _definir(racine: Path, valeurs: Any) -> dict[str, Any]:
    if not isinstance(valeurs, dict):
        _refuser(["`valeurs` doit être un objet {NOM: valeur}."])
    refus: list[str] = []
    for nom, valeur in valeurs.items():
        d = reglages_defs.PAR_NOM.get(nom) if isinstance(nom, str) else None
        if d is None:
            refus.append(f"Réglage inconnu : {nom!r}.")
        elif reglages_defs.fixe_par_l_environnement(nom):
            refus.append(_fixe(nom, d))
        elif (message := reglages_defs.erreur(nom, valeur, racine)) is not None:
            refus.append(message)
    if refus:
        _refuser(refus)
    if valeurs:
        reglages_defs.ecrire(racine, {**_contenu_a_reecrire(racine), **valeurs})
        config.REGLAGES_IGNORES = reglages_defs.charger(racine)[1]  # fichier réparé : plus ignoré
    for nom, valeur in valeurs.items():
        setattr(config, nom, valeur)
        config.REGLAGES_UTILISATEUR[nom] = valeur
    if set(valeurs) & {"MODEL", "MAX_TOKENS_SORTIE", "MAX_TOKENS_ASSISTANT"}:
        from constat import cles

        # Modèle par défaut déjà créé : ancien `id` (spec 62) ou ancien plafond (spec 81).
        cles.oublier_modeles()
    return _etat()


def retablir_reglage(racine: Path, nom: Any) -> dict[str, Any]:
    """Spec 62 : retire la clé du fichier et rend le défaut de `config.py`."""
    with _VERROU:
        return _retablir(racine, nom)


def _retablir(racine: Path, nom: Any) -> dict[str, Any]:
    d = reglages_defs.PAR_NOM.get(nom) if isinstance(nom, str) else None
    if d is None:
        _refuser([f"Réglage inconnu : {nom!r}."])
        raise AssertionError  # pour le typage : `_refuser` lève toujours
    if reglages_defs.fixe_par_l_environnement(nom):
        _refuser([_fixe(nom, d)])
    contenu = reglages_defs.lire_brut(racine)
    if contenu is None or nom in contenu:
        contenu = _contenu_a_reecrire(racine)
        contenu.pop(nom, None)
        reglages_defs.ecrire(racine, contenu)
        config.REGLAGES_IGNORES = reglages_defs.charger(racine)[1]
    setattr(config, nom, d.defaut)
    config.REGLAGES_UTILISATEUR.pop(nom, None)
    if nom in {"MODEL", "MAX_TOKENS_SORTIE", "MAX_TOKENS_ASSISTANT"}:
        from constat import cles

        cles.oublier_modeles()
    return _etat()


def lire_reglages(racine: Path | None = None) -> dict[str, Any]:
    """Réglages exposés, présence des clés et versions."""
    reglages = _lister()
    from constat import cles as trousseau  # import tardif : `cles` lit `CLES` d'ici
    from constat import envoi_traces, fournisseurs

    # Spec 59 : présence, source (« trousseau », « environnement ») et quatre derniers caractères.
    # Spec 72 : les clés de la liste blanche calculée (natifs, préréglages, personnalisés).
    cles = [
        {"nom": nom, "role": fournisseurs.role(nom), **trousseau.etat(nom)}
        for nom in fournisseurs.noms_cles(racine)
    ]
    versions = {
        "constat": version_paquet("constat-agent"),
        "langgraph": version_paquet("langgraph"),
        "duckdb": version_paquet("duckdb"),
    }
    return {
        "reglages": reglages,
        "ignores": list(config.REGLAGES_IGNORES),
        "cles": cles,
        "trousseau_disponible": trousseau.disponible(),
        "langsmith": envoi_traces.etat(),  # spec 108
        "versions": versions,
    }
