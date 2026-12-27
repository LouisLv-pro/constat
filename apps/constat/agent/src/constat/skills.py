"""Skills et commandes `/skill` (spec 18).

Un skill est un fichier Markdown : en-tête YAML (`name`, `description`), puis les consignes.
Trois origines, de la plus faible à la plus forte : `integre` (livré dans le paquet, dossier
`skills_integres/`, lecture seule), `global` (`<racine>/skills/<nom>.md`), `projet`
(`<racine>/projets/<id>/skills/<nom>.md`). À nom égal, la plus forte l'emporte. Un skill se
désactive pour un projet (`skills.json` du projet : `desactives`).

Le nom vient du nom du fichier ; toute clé de l'en-tête autre que `description` est ignorée :
un skill ne déclare ni outil, ni modèle, ni réglage. Un refus lève `ErreurProjet`, sans rien
écrire.
"""

import contextlib
import re
from pathlib import Path
from typing import Any

import yaml

from constat import config
from constat.connaissances import lire_entete
from constat.projets import ErreurProjet, ecrire, ecrire_json, lire_json, projet_existant

PORTEES = ("integre", "global", "projet")
# La portée telle qu'un message de refus la dit (skills et agents).
LIEUX = {"global": "de tous les projets", "projet": "de ce projet"}
RE_NOM = re.compile(r"[a-z0-9-]{2,32}")
# `/nom` tout au début, suivi d'une espace (puis la demande) ou de la fin du message.
RE_APPEL = re.compile(r"/([a-z0-9-]{2,32})(?:\s(.*))?", re.DOTALL)
# Noms des commandes de la saisie traitées par l'interface (spec 43), jamais envoyées à l'agent :
# un skill de ce nom ne pourrait pas être appelé. `definir` les refuse, la lecture les ignore.
NOMS_RESERVES = frozenset({"nouveau", "analyses", "usage", "copier"})
MAX_DESCRIPTION = 200
MAX_CONSIGNES = 4000
DOSSIER = "skills"
FICHIER_DESACTIVES = "skills.json"
INTEGRES = Path(__file__).parent / "skills_integres"


def appel(texte: str) -> tuple[str, str] | None:
    """`(nom, demande)` si `texte` commence par `/nom` suivi d'une espace ou de la fin, sinon
    `None` (un `/` ailleurs qu'au début, un chemin `/tmp/x` ou un nom invalide)."""
    trouve = RE_APPEL.fullmatch(texte)
    if trouve is None:
        return None
    return trouve[1], (trouve[2] or "").strip()


def _valider_nom(nom: object) -> str:
    if not isinstance(nom, str) or not RE_NOM.fullmatch(nom):
        raise ErreurProjet(
            "Nom de skill invalide : 2 à 32 caractères, minuscules, chiffres et tirets."
        )
    return nom


def _dossier(racine: Path, portee: str, id_projet: str | None) -> Path:
    if portee == "global":
        return Path(racine) / DOSSIER
    if portee == "projet":
        if id_projet is None:
            raise ErreurProjet("Un skill de projet demande un projet.")
        return projet_existant(racine, id_projet) / DOSSIER
    if portee == "integre":
        raise ErreurProjet(
            "Un skill intégré ne se modifie ni ne se supprime : désactive-le, ou crée un skill "
            "de même nom pour ce projet ou pour tous."
        )
    raise ErreurProjet(f"Portée de skill inconnue : {portee!r}.")


def _lire_fichier(chemin: Path, origine: str) -> dict[str, Any] | None:
    """Le skill d'un fichier, ou `None` (fichier ignoré, il vaut absent) si son nom n'est pas un
    nom de skill, s'il dépasse `MAX_SKILL_KO`, ne se lit pas ou si son en-tête est illisible."""
    if not RE_NOM.fullmatch(chemin.stem) or chemin.stem in NOMS_RESERVES:
        return None
    limite = config.MAX_SKILL_KO * 1024
    try:
        with chemin.open("rb") as fichier:
            brut = fichier.read(limite + 1)
        # Fins de ligne normalisées comme le faisait `read_text` (un `\r` n'atteint pas le modèle).
        texte = brut.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        lu = lire_entete(texte) if len(brut) <= limite else None
    except (OSError, UnicodeDecodeError):
        return None
    if lu is None:
        return None
    entete, corps = lu
    description = entete.get("description")
    description = "" if description is None else str(description).strip()
    return {
        "nom": chemin.stem,
        "description": description[:MAX_DESCRIPTION],
        "consignes": corps.strip()[:MAX_CONSIGNES],
        "origine": origine,
    }


def _fichiers(racine: Path, id_projet: str | None) -> list[tuple[str, Path]]:
    """Les dossiers à lire, de l'origine la plus faible à la plus forte."""
    dossiers = [("integre", INTEGRES), ("global", Path(racine) / DOSSIER)]
    if id_projet is not None:
        dossiers.append(("projet", projet_existant(racine, id_projet) / DOSSIER))
    return dossiers


def _desactives(racine: Path, id_projet: str | None) -> list[str]:
    if id_projet is None:
        return []
    chemin = projet_existant(racine, id_projet) / FICHIER_DESACTIVES
    if not chemin.is_file():
        return []
    with contextlib.suppress(OSError, ValueError, AttributeError):
        noms = lire_json(chemin).get("desactives")
        if isinstance(noms, list):
            return [n for n in noms if isinstance(n, str)]
    return []


def _tous(racine: Path, id_projet: str | None) -> dict[str, dict[str, Any]]:
    """Tous les skills par nom, la plus forte origine l'emportant, avec `actif`."""
    trouves: dict[str, dict[str, Any]] = {}
    for origine, dossier in _fichiers(racine, id_projet):
        if not dossier.is_dir():
            continue
        for chemin in sorted(dossier.glob("*.md")):
            skill = _lire_fichier(chemin, origine)
            if skill is not None:
                trouves[skill["nom"]] = skill
    desactives = set(_desactives(racine, id_projet))
    for skill in trouves.values():
        skill["actif"] = skill["nom"] not in desactives
    return trouves


def lister(racine: Path, id_projet: str | None = None) -> list[dict[str, Any]]:
    """`{nom, description, origine, actif}` par skill, par ordre alphabétique. Sans projet :
    skills intégrés et globaux, tous actifs."""
    return [
        {cle: skill[cle] for cle in ("nom", "description", "origine", "actif")}
        for _, skill in sorted(_tous(racine, id_projet).items())
    ]


def lire(racine: Path, id_projet: str | None, nom: str) -> dict[str, Any]:
    """`{nom, description, consignes, origine, actif}` du skill qui l'emporte à ce nom."""
    _valider_nom(nom)
    # Le fichier du nom demandé seulement, de l'origine la plus forte à la plus faible ; un
    # fichier ignoré vaut absent, l'origine suivante est lue.
    for origine, dossier in reversed(_fichiers(racine, id_projet)):
        skill = _lire_fichier(dossier / f"{nom}.md", origine)
        if skill is not None:
            skill["actif"] = nom not in _desactives(racine, id_projet)
            return skill
    raise ErreurProjet(f"Skill inconnu : /{nom}.")


def definir(
    racine: Path,
    portee: str,
    id_projet: str | None,
    nom: str,
    description: str,
    consignes: str,
    creation: bool = False,
) -> dict[str, Any]:
    """Écrit un skill global ou de projet. Refuse un nom invalide, la portée intégrée, une
    description ou des consignes vides ou trop longues et, à la création, un nom déjà pris dans
    la même portée ; rien n'est écrit en cas de refus."""
    _valider_nom(nom)
    if nom in NOMS_RESERVES:
        raise ErreurProjet(f"Le nom /{nom} est réservé à une commande de la saisie.")
    dossier = _dossier(racine, portee, id_projet)
    if creation and (dossier / f"{nom}.md").exists():
        raise ErreurProjet(
            f"Le nom /{nom} est déjà pris par un skill {LIEUX[portee]} : choisis-en un autre, ou "
            "modifie ce skill."
        )
    if not isinstance(description, str) or not description.strip():
        raise ErreurProjet("La description du skill est vide.")
    if not isinstance(consignes, str) or not consignes.strip():
        raise ErreurProjet("Les consignes du skill sont vides.")
    description = " ".join(description.split())
    if len(description) > MAX_DESCRIPTION:
        raise ErreurProjet(f"Description trop longue : {MAX_DESCRIPTION} caractères au plus.")
    consignes = consignes.strip()
    if len(consignes) > MAX_CONSIGNES:
        raise ErreurProjet(f"Consignes trop longues : {MAX_CONSIGNES} caractères au plus.")
    entete = yaml.safe_dump(
        {"name": nom, "description": description},
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=10**6,
    )
    # Le nom est validé par sa regex : `<nom>.md` reste dans le dossier.
    ecrire(dossier / f"{nom}.md", f"---\n{entete}---\n{consignes}\n".encode())
    return {"nom": nom, "description": description, "origine": portee}


def supprimer(racine: Path, portee: str, id_projet: str | None, nom: str) -> None:
    """Supprime un skill global ou de projet. Un skill intégré ne se supprime pas ; supprimer
    le skill qui le recouvre le rend."""
    _valider_nom(nom)
    dossier = _dossier(racine, portee, id_projet)
    chemin = dossier / f"{nom}.md"
    if not chemin.is_file():
        if (INTEGRES / f"{nom}.md").is_file():
            raise ErreurProjet(f"Le skill intégré /{nom} ne se supprime pas : désactive-le.")
        raise ErreurProjet(f"Skill inconnu : /{nom}.")
    chemin.unlink()


def activer(racine: Path, id_projet: str, nom: str, actif: bool) -> None:
    """Active ou désactive un skill pour un projet (`skills.json` : `desactives`, trié)."""
    _valider_nom(nom)
    if not isinstance(actif, bool):
        raise ErreurProjet("`actif` doit valoir vrai ou faux.")
    if not isinstance(id_projet, str):
        raise ErreurProjet("Activer un skill demande un projet.")
    dossier = projet_existant(racine, id_projet)
    lire(racine, id_projet, nom)  # un nom inconnu est refusé
    desactives = set(_desactives(racine, id_projet))
    if actif:
        desactives.discard(nom)
    else:
        desactives.add(nom)
    ecrire_json(dossier / FICHIER_DESACTIVES, {"desactives": sorted(desactives)})
