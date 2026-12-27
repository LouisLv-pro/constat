"""Projets, sources, profils, glossaire et supports d'un projet (spec 01, décision 0002).

Tout est stocké dans des fichiers sous `<racine>/projets/<id>/`. Toute fonction publique prend
la racine en premier argument et lève `ErreurProjet` (message destiné à l'utilisateur) pour une
erreur prévue. Les limites sont lues dans `config` au moment de l'appel.

Format des sources : le fichier déposé est décodé (UTF-8 avec ou sans BOM, sinon Windows-1252),
lu par DuckDB (séparateur détecté, en-tête obligatoire), puis rangé en `sources/<table>.csv`
sous une forme normalisée : UTF-8, virgule, point décimal, en-têtes d'origine. Un simple
`read_csv` de DuckDB relit donc ce fichier avec les types du profil.
"""

import base64
import binascii
import contextlib
import csv
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import threading
import time
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, TypeGuard, get_args

import duckdb

from constat import config, journal
from constat.resultat import sans_chemins

RE_PROJET = re.compile(r"[a-z0-9][a-z0-9-]{0,59}")
RE_TABLE = re.compile(r"[a-z_][a-z0-9_]{0,59}")
RE_VERSION = re.compile(r"v(\d+)")
# Nombre à la française : blancs (espace, insécable) en séparateur de milliers, virgule décimale.
RE_NOMBRE_FR = re.compile(r"[+-]?(?:\d{1,3}(?:\s\d{3})+|\d+)(?:,\d+)?")
RE_MARQUE_FR = re.compile(r"[,\s]")
TYPES_NOMBRE = {
    "TINYINT",
    "SMALLINT",
    "INTEGER",
    "BIGINT",
    "HUGEINT",
    "UTINYINT",
    "USMALLINT",
    "UINTEGER",
    "UBIGINT",
    "UHUGEINT",
    "FLOAT",
    "DOUBLE",
}
LONGUEUR_EXEMPLE = 40
NB_EXEMPLES = 5
# Les 4 polarités d'une diapositive (spec 05) : un support et un profil parlent la même langue.
Polarite = Literal["HIGHER_IS_BETTER", "LOWER_IS_BETTER", "TARGET_BASED", "NEUTRAL_CATEGORICAL"]
POLARITES: tuple[str, ...] = get_args(Polarite)


class ErreurProjet(Exception):  # noqa: N818 (nom imposé par la spec)
    """Erreur prévue : le message est destiné à l'utilisateur."""


class EcritureHorsDeLaFile(Exception):  # noqa: N818 (même convention que `ErreurProjet`)
    """Spec 96 : une lecture servie hors de la file des runs a voulu écrire. N'hérite pas
    d'`OSError`, que des lectures ignorent : la demande doit repasser par la file."""


_LECTURE_SEULE: ContextVar[bool] = ContextVar("constat_lecture_seule", default=False)


@contextlib.contextmanager
def lecture_seule() -> Iterator[None]:
    """Spec 96, décision 0030 : dans ce bloc (fils de `asyncio.to_thread` compris), `ecrire` lève
    `EcritureHorsDeLaFile`. Les écritures gardent ainsi leur ordre, celui de la file."""
    jeton = _LECTURE_SEULE.set(True)
    try:
        yield
    finally:
        _LECTURE_SEULE.reset(jeton)


# --- Chemins et écritures -----------------------------------------------------------------------


def _dossier_projet(racine: Path, id_projet: str) -> Path:
    """Valide l'id par sa regex avant tout accès disque, puis renvoie le dossier du projet."""
    if not isinstance(id_projet, str) or not RE_PROJET.fullmatch(id_projet):
        raise ErreurProjet(f"Identifiant de projet invalide : {id_projet!r}.")
    base = (racine / "projets").resolve()
    dossier = (base / id_projet).resolve()
    if dossier.parent != base:
        raise ErreurProjet(f"Identifiant de projet invalide : {id_projet!r}.")
    return dossier


def sous(dossier: Path, *parties: str) -> Path:
    """Chemin sous `dossier`, vérifié après résolution."""
    chemin = dossier.joinpath(*parties).resolve()
    if not chemin.is_relative_to(dossier):
        raise ErreurProjet("Chemin hors du projet refusé.")
    return chemin


def projet_existant(racine: Path, id_projet: str) -> Path:
    dossier = _dossier_projet(racine, id_projet)
    if not sous(dossier, "projet.json").is_file():
        raise ErreurProjet(f"Projet inconnu : {id_projet}.")
    return dossier


def _projet_supprime(dossier: Path) -> Path | None:
    """Le dossier de projet (`<racine>/projets/<id>`) que créer `dossier` recréerait alors que le
    projet a été supprimé, sinon `None`. Supprimé : absent, et `<racine>/corbeille` existe
    (`supprimer_projet` la crée avant de déplacer le dossier). Sans corbeille, un dossier de
    données placé sous un dossier nommé `projets` n'est jamais pris pour un projet."""
    for parent in (dossier, *dossier.parents):
        if parent.parent.name == "projets":
            if parent.is_dir() or not (parent.parent.parent / "corbeille").is_dir():
                return None
            return parent
    return None


def creer_dossier(dossier: Path) -> None:
    """Crée `dossier` (parents compris) s'il manque.

    Spec 46 : un tour qui écrit après la suppression de son projet ne recrée pas le dossier du
    projet hors de la corbeille (refus classé, `ErreurProjet`)."""
    if not dossier.is_dir():
        supprime = _projet_supprime(dossier)
        if supprime is not None:
            raise ErreurProjet(f"Projet inconnu : {supprime.name} (supprimé). Rien n'est écrit.")
        dossier.mkdir(parents=True, exist_ok=True)


def ecrire(chemin: Path, contenu: bytes) -> None:
    """Écrit puis renomme : aucun fichier partiel n'est visible sous le nom final.

    Un dossier manquant est créé par `creer_dossier` (refus pour un projet supprimé)."""
    if _LECTURE_SEULE.get():
        raise EcritureHorsDeLaFile(chemin.name)
    creer_dossier(chemin.parent)
    descripteur, brut = tempfile.mkstemp(
        prefix=f".{chemin.name}.", suffix=".tmp", dir=chemin.parent
    )
    temporaire = Path(brut)
    try:
        with os.fdopen(descripteur, "wb") as fichier:
            fichier.write(contenu)
        temporaire.replace(chemin)
    except BaseException:
        temporaire.unlink(missing_ok=True)
        raise


def ecrire_json(chemin: Path, donnees: Any) -> None:
    ecrire(chemin, json.dumps(donnees, ensure_ascii=False, indent=2).encode("utf-8"))


def lire_json(chemin: Path) -> Any:
    return json.loads(chemin.read_text(encoding="utf-8"))


# --- Identifiants -------------------------------------------------------------------------------


def _assainir(texte: str, separateur: str) -> str:
    sans_accent = unicodedata.normalize("NFKD", texte)
    sans_accent = "".join(c for c in sans_accent if not unicodedata.combining(c))
    brut = re.sub(r"[^a-z0-9]+", separateur, sans_accent.lower())
    return brut.strip(separateur)


def id_depuis_nom(nom: str) -> str:
    return _assainir(nom, "-")[:60].strip("-")


def nom_de_table(nom_fichier: str, feuille: str | None = None) -> str:
    base = _assainir(Path(nom_fichier).stem, "_")
    if base and feuille is not None:
        # Spec 21 : `<fichier>_<feuille>`. Une feuille sans caractère utilisable est refusée
        # (sa table prendrait le nom du fichier seul).
        suffixe = _assainir(feuille, "_")
        if not suffixe:
            raise ErreurProjet("Le nom de la feuille ne permet pas de dériver un nom de table.")
        base = f"{base}_{suffixe}"
    if not base:
        raise ErreurProjet("Le nom du fichier ne permet pas de dériver un nom de table.")
    if base[0].isdigit():
        base = f"t_{base}"
    table = base[:60].rstrip("_")
    if not RE_TABLE.fullmatch(table):
        raise ErreurProjet("Le nom du fichier ne permet pas de dériver un nom de table.")
    return table


# --- Projets ------------------------------------------------------------------------------------


MAX_NOM_PROJET = 80
# Un projet dans la corbeille (`supprimer_projet`) : `<id>-<date>`, puis `-<n>` si le nom est pris.
RE_CORBEILLE = re.compile(r"(.+)-\d{4}-\d{2}-\d{2}(?:-\d+)?")


def _ids_en_corbeille(racine: Path) -> set[str]:
    corbeille = racine / "corbeille"
    noms = [d.name for d in corbeille.iterdir()] if corbeille.is_dir() else []
    return {trouve[1] for nom in noms if (trouve := RE_CORBEILLE.fullmatch(nom))}


def creer_projet(racine: Path, nom: str) -> dict:
    """L'identifiant d'un projet de la corbeille n'est pas repris : ses conversations, restées sur
    le serveur (spec 46), apparaîtraient dans le nouveau projet."""
    nom = nom.strip() if isinstance(nom, str) else ""
    base = id_depuis_nom(nom)
    if not base:
        raise ErreurProjet("Le nom du projet doit contenir au moins une lettre ou un chiffre.")
    parent = racine / "projets"
    parent.mkdir(parents=True, exist_ok=True)
    supprimes = _ids_en_corbeille(racine)
    n = 1
    while True:
        suffixe = "" if n == 1 else f"-{n}"
        id_projet = base[: 60 - len(suffixe)].rstrip("-") + suffixe
        if id_projet in supprimes:
            n += 1
            continue
        dossier = _dossier_projet(racine, id_projet)
        try:
            dossier.mkdir()
        except FileExistsError:
            n += 1
            continue
        break
    fiche = {"id": id_projet, "nom": nom, "cree_le": datetime.now(UTC).isoformat()}
    ecrire_json(dossier / "projet.json", fiche)
    return fiche


def creer_projet_nomme(racine: Path, nom: str) -> dict:
    """`creer_projet` pour un nom saisi, borné comme au renommage (`renommer`)."""
    if isinstance(nom, str) and len(nom.strip()) > MAX_NOM_PROJET:
        raise ErreurProjet(f"Le nom du projet fait {MAX_NOM_PROJET} caractères au plus.")
    return creer_projet(racine, nom)


def _fiche(dossier: Path) -> dict:
    donnees = lire_json(dossier / "projet.json")
    fiche = {"id": donnees["id"], "nom": donnees["nom"], "cree_le": donnees["cree_le"]}
    # Spec 45 : la pastille « exemple » ; le champ est absent des autres projets.
    if donnees.get("exemple") is True:
        fiche["exemple"] = True
    # Spec 33 : le modèle du projet (`definir_modele_projet`), absent s'il n'y en a pas.
    if isinstance(donnees.get("modele"), str) and donnees["modele"]:
        fiche["modele"] = donnees["modele"]
    # Spec 34 : absent tant que `definir_sensibilite` n'a pas été appelé (faux par défaut).
    if isinstance(donnees.get("sensible"), bool):
        fiche["sensible"] = donnees["sensible"]
    # Spec 46 : épinglé et archivé, absents tant que `definir_etat` n'a rien posé.
    for cle in ("epingle", "archive"):
        if isinstance(donnees.get(cle), bool):
            fiche[cle] = donnees[cle]
    # Décision 0020 : clé d'ordre d'un projet épinglé, absente tant qu'elle n'est pas posée.
    if ordre_valide(donnees.get("ordre")):
        fiche["ordre"] = donnees["ordre"]
    return fiche


# Spec 104 : un geste de rangement s'écrit hors de la file, peut-être en même temps que le modèle ou
# la sensibilité du même projet.
_VERROU_FICHE = threading.Lock()


@contextlib.contextmanager
def fiche_a_ecrire(racine: Path, id_projet: str) -> Iterator[dict]:
    """`projet.json` à modifier sur place, écrit à la sortie : lecture, changement et écriture d'un
    seul tenant. Une exception n'écrit rien."""
    with _VERROU_FICHE:
        chemin = projet_existant(racine, id_projet) / "projet.json"
        fiche = lire_json(chemin)
        yield fiche
        ecrire_json(chemin, fiche)


def est_sensible(racine: Path, id_projet: object) -> bool:
    """Spec 34 : le projet est marqué sensible. Un projet inconnu ne l'est pas ; un `projet.json`
    illisible est tenu pour sensible (la garde échoue fermée)."""
    try:
        dossier = projet_existant(racine, id_projet)  # type: ignore[arg-type]
    except ErreurProjet:
        return False
    try:
        return lire_json(dossier / "projet.json").get("sensible") is True
    except (OSError, ValueError, AttributeError, RecursionError):
        return True


def definir_sensibilite(racine: Path, id_projet: str, sensible: object) -> dict:
    """Écrit `sensible` dans `projet.json` (booléen strict ; les autres champs sont gardés).
    Marquer ou démarquer est permis traçage actif : c'est l'usage d'un projet sensible que la
    garde refuse (`connexions.refus_sensible`)."""
    if not isinstance(sensible, bool):
        raise ErreurProjet("Sensible : vrai ou faux attendu.")
    with fiche_a_ecrire(racine, id_projet) as fiche:
        fiche["sensible"] = sensible
    return {"projet": id_projet, "sensible": sensible}


# Caractères invisibles ou qui coupent la ligne : contrôle (Cc), format (Cf : sens d'écriture,
# largeur nulle, U+FEFF), séparateurs de ligne et de paragraphe (Zl, Zp).
CATEGORIES_INVISIBLES = frozenset({"Cc", "Cf", "Zl", "Zp"})


def renommer(racine: Path, id_projet: str, nom: str) -> dict:
    """Spec 46 : change le nom affiché (1 à 80 caractères, une ligne, sans caractère invisible).
    L'identifiant et le dossier ne changent pas ; les autres champs de `projet.json` sont gardés."""
    nom = nom.strip() if isinstance(nom, str) else ""
    if (
        not nom
        or len(nom) > MAX_NOM_PROJET
        or any(unicodedata.category(c) in CATEGORIES_INVISIBLES for c in nom)
    ):
        raise ErreurProjet(
            f"Le nom du projet fait de 1 à {MAX_NOM_PROJET} caractères, sur une seule ligne, "
            "sans caractère invisible."
        )
    with fiche_a_ecrire(racine, id_projet) as donnees:
        donnees["nom"] = nom
    return _fiche(projet_existant(racine, id_projet))


def definir_etat(
    racine: Path,
    id_projet: str,
    *,
    epingle: bool | None = None,
    archive: bool | None = None,
    ordre: str | None = None,
) -> dict:
    """Spec 46 : écrit `epingle` et `archive` (booléens stricts ; `None` laisse la valeur)
    sans toucher aux autres clés de `projet.json`. Un projet archivé reste ouvrable.
    Décision 0020 : `ordre`, clé base 62 de 1 à 64 caractères (`verifier_ordre`)."""
    for valeur in (epingle, archive):
        if valeur is not None and not isinstance(valeur, bool):
            raise ErreurProjet("Épinglé et archivé : vrai ou faux attendu.")
    if ordre is not None:
        verifier_ordre(ordre)
    with fiche_a_ecrire(racine, id_projet) as donnees:
        if epingle is not None:
            donnees["epingle"] = epingle
        if archive is not None:
            donnees["archive"] = archive
        if ordre is not None:
            donnees["ordre"] = ordre
    return _fiche(projet_existant(racine, id_projet))


def supprimer_projet(racine: Path, id_projet: str, confirmation: str) -> None:
    """Spec 46 : déplace le dossier du projet dans `<racine>/corbeille/<id>-<date>` (rien n'est
    effacé). `confirmation` doit égaler exactement le nom du projet. Seul le dossier résolu par
    `projet_existant` est déplacé : un lien symbolique en tient lieu de refus, et ceux qu'il
    contient sont déplacés tels quels, jamais suivis."""
    dossier = projet_existant(racine, id_projet)
    if (racine / "projets" / id_projet).is_symlink():
        raise ErreurProjet(f"Identifiant de projet invalide : {id_projet!r}.")
    nom = lire_json(dossier / "projet.json").get("nom")
    if not isinstance(nom, str) or confirmation != nom:
        raise ErreurProjet("Confirmation refusée : retape le nom exact du projet.")
    corbeille = racine / "corbeille"
    corbeille.mkdir(parents=True, exist_ok=True)
    if not corbeille.resolve().is_relative_to(racine.resolve()):
        raise ErreurProjet("Corbeille hors du dossier des données refusée.")
    jour = datetime.now(UTC).strftime("%Y-%m-%d")
    cible = corbeille / f"{id_projet}-{jour}"
    n = 1
    while cible.exists() or cible.is_symlink():
        n += 1
        cible = corbeille / f"{id_projet}-{jour}-{n}"
    with _VERROU_FICHE:  # jamais au milieu de l'écriture d'un geste (spec 104)
        dossier.rename(cible)


def lister_projets(racine: Path, inclure_archives: bool = False) -> list[dict]:
    parent = racine / "projets"
    if not parent.is_dir():
        return []
    fiches = []
    for dossier in parent.iterdir():
        if not RE_PROJET.fullmatch(dossier.name) or not (dossier / "projet.json").is_file():
            continue
        with contextlib.suppress(OSError, ValueError, KeyError):
            fiche = _fiche(dossier)
            # Spec 46 : un projet archivé quitte la liste, sauf demande.
            if inclure_archives or not fiche.get("archive"):
                fiches.append({**fiche, **_activite(dossier, fiche["cree_le"])})
    return sorted(fiches, key=lambda f: f["cree_le"], reverse=True)


def _date(texte: Any) -> datetime | None:
    """Date ISO 8601 avec fuseau (UTC si absent), ou `None` si illisible."""
    if not isinstance(texte, str):
        return None
    try:
        quand = datetime.fromisoformat(texte)
    except ValueError:
        return None
    return quand if quand.tzinfo else quand.replace(tzinfo=UTC)


def _activite(dossier: Path, cree_le: str) -> dict:
    """Spec 69 : `nb_supports` (supports publiés dont la dernière fiche est lisible) et
    `derniere_activite` (ISO), la plus récente des dates enregistrées : création du projet,
    publication de la dernière version de chaque support, dépôt de chaque source. Les fils de
    conversation, hors du dossier du projet, n'y entrent pas. Support par support : une fiche
    illisible ou d'une autre forme n'est pas comptée, les autres le sont, et le projet reste
    dans la liste."""
    # Résolu : `sous` compare des chemins résolus (dossier des données derrière un lien).
    dossier = dossier.resolve()
    dates = [d for d in (_date(cree_le),) if d is not None]
    nb_supports = 0
    enfants: list[Path] = []
    with contextlib.suppress(OSError):  # sans dossier `supports` : aucun support
        enfants = sorted((dossier / "supports").iterdir())
    for dossier_support in enfants:
        with contextlib.suppress(OSError, ValueError, TypeError):
            if not RE_PROJET.fullmatch(dossier_support.name) or not dossier_support.is_dir():
                continue
            versions = versions_support(dossier_support)
            if not versions:
                continue
            fiche = lire_json(versions[max(versions)] / "fiche.json")
            if not isinstance(fiche, dict):
                continue
            nb_supports += 1
            quand = _date(fiche.get("publie_le"))
            if quand is not None:
                dates.append(quand)
    with contextlib.suppress(OSError, ValueError, TypeError, AttributeError, ErreurProjet):
        for profil in profils_des_sources(dossier).values():
            quand = _date(profil.get("depose_le"))
            if quand is not None:
                dates.append(quand)
    derniere = max(dates).isoformat() if dates else cree_le
    return {"nb_supports": nb_supports, "derniere_activite": derniere}


def creer_exemple(racine: Path) -> dict:
    """Spec 45 : un projet neuf « Exemple : ventes » (suffixe si le nom est pris), rempli par
    les fonctions habituelles à partir du dossier `exemple/` du paquet, qui n'est que copié.
    Un échec en cours de route retire le projet à moitié créé."""
    # Imports différés : ces modules importent celui-ci.
    from constat import contrats, evenements, metriques

    donnees = Path(__file__).parent / "exemple"

    def lu(nom: str) -> bytes:
        return (donnees / nom).read_bytes()

    pris = {f["nom"] for f in lister_projets(racine)}
    nom, n = config.NOM_EXEMPLE, 1
    while nom in pris:
        n += 1
        nom = f"{config.NOM_EXEMPLE} {n}"
    fiche = creer_projet(racine, nom)
    id_projet = fiche["id"]
    try:
        ecrire_json(_dossier_projet(racine, id_projet) / "projet.json", {**fiche, "exemple": True})
        ajouter_source(racine, id_projet, "ventes.csv", lu("ventes.csv"))
        contrats.definir_contrat(racine, id_projet, "ventes", json.loads(lu("contrat.json")))
        definir_termes(racine, id_projet, json.loads(lu("termes.json")))
        evenements.definir(racine, id_projet, json.loads(lu("evenements.json")))
        # Spec 26 : `metriques.json` de l'exemple est la donnée d'entrée de `definir`, qui juge
        # et exécute la métrique et écrit son verdict.
        metriques.definir(racine, id_projet, json.loads(lu("metriques.json")))
        definir_marque(racine, id_projet, "marque.json", lu("marque.json"))
        # Polarités fixées dans les données (aucun Jev ici), puis contrat tenu par l'utilisateur :
        # l'exemple s'ouvre sans pastille « à confirmer ».
        for colonne, polarite in json.loads(lu("polarites.json")).items():
            definir_polarite(racine, id_projet, "ventes", colonne, polarite)
        contrats.confirmer(racine, id_projet, "ventes")
        # Spec 32 : la préparation de l'exemple n'est pas une correction de l'utilisateur ; le
        # projet commence sans journal.
        (_dossier_projet(racine, id_projet) / journal.FICHIER).unlink(missing_ok=True)
    except BaseException:
        shutil.rmtree(_dossier_projet(racine, id_projet), ignore_errors=True)
        raise
    return {**fiche, "exemple": True}


# Spec 84 : dernier texte de progression de la création de l'exemple riche, par racine.
_PROGRESSION_EXEMPLE_RICHE: dict[Path, str] = {}
_VERROU_PROGRESSION_RICHE = threading.Lock()


def noter_progression_exemple_riche(racine: Path, texte: str) -> None:
    """Range le dernier texte de progression de la création de l'exemple riche."""
    with _VERROU_PROGRESSION_RICHE:
        _PROGRESSION_EXEMPLE_RICHE[racine] = texte


def lire_progression_exemple_riche(racine: Path) -> dict[str, str | None]:
    """Le dernier texte de progression, ou `None` s'il n'y en a pas."""
    with _VERROU_PROGRESSION_RICHE:
        return {"texte": _PROGRESSION_EXEMPLE_RICHE.get(racine)}


# Spec 84 : sources de l'exemple riche, petites tables d'abord puis les grosses.
SOURCES_EXEMPLE_RICHE = (
    ("magasins", "magasins.csv"),
    ("fournisseurs", "fournisseurs.csv"),
    ("produits", "produits.csv"),
    ("campagnes", "campagnes.csv"),
    ("objectifs", "objectifs.csv"),
    ("clients", "clients.parquet"),
    ("commandes", "commandes.parquet"),
    ("lignes_commande", "lignes_commande.parquet"),
    ("retours", "retours.parquet"),
)


def creer_exemple_riche(racine: Path, progression: Callable[[str], None] | None = None) -> dict:
    """Spec 84 : un projet neuf « Exemple : Orvane » (suffixe si le nom est pris), rempli par
    les fonctions habituelles depuis les données générées dans un dossier temporaire.
    Un échec en cours de route retire le projet à moitié créé."""
    # Imports différés : ces modules importent celui-ci.
    from constat import contrats, evenements, metriques, relations
    from constat.exemple_riche import generateur

    annoncer = progression if progression is not None else (lambda texte: None)
    preparer = Path(__file__).parent / "exemple_riche"

    def lu(nom: str) -> bytes:
        return (preparer / nom).read_bytes()

    pris = {f["nom"] for f in lister_projets(racine)}
    nom, n = config.NOM_EXEMPLE_RICHE, 1
    while nom in pris:
        n += 1
        nom = f"{config.NOM_EXEMPLE_RICHE} {n}"
    fiche = creer_projet(racine, nom)
    id_projet = fiche["id"]
    try:
        ecrire_json(_dossier_projet(racine, id_projet) / "projet.json", {**fiche, "exemple": True})
        annoncer("Génération des données…")
        with tempfile.TemporaryDirectory() as tmp:
            dossier = Path(tmp)
            generateur.generer(dossier)
            for _, nom_fichier in SOURCES_EXEMPLE_RICHE:
                annoncer(f"Dépôt de {Path(nom_fichier).stem}…")
                ajouter_source(racine, id_projet, nom_fichier, (dossier / nom_fichier).read_bytes())
        annoncer("Préparation du projet…")
        contrats_lus = json.loads(lu("contrats.json"))
        for table, _ in SOURCES_EXEMPLE_RICHE:
            contrats.definir_contrat(racine, id_projet, table, contrats_lus[table])
            contrats.confirmer(racine, id_projet, table)
        relations.definir_relations(racine, id_projet, json.loads(lu("relations.json")))
        definir_termes(racine, id_projet, json.loads(lu("termes.json")))
        evenements.definir(racine, id_projet, json.loads(lu("evenements.json")))
        metriques.definir(racine, id_projet, json.loads(lu("metriques.json")))
        for table, colonnes in json.loads(lu("polarites.json")).items():
            for colonne, polarite in colonnes.items():
                definir_polarite(racine, id_projet, table, colonne, polarite)
        definir_marque(racine, id_projet, "marque.json", lu("marque.json"))
        definir_logo(racine, id_projet, "logo.svg", lu("logo.svg"))
        (_dossier_projet(racine, id_projet) / journal.FICHIER).unlink(missing_ok=True)
    except BaseException:
        shutil.rmtree(_dossier_projet(racine, id_projet), ignore_errors=True)
        raise
    finally:
        with _VERROU_PROGRESSION_RICHE:
            _PROGRESSION_EXEMPLE_RICHE.pop(racine, None)
    return {**fiche, "exemple": True}


def creer_depuis_fichier(racine: Path, nom_fichier: str, contenu_b64: str) -> dict:
    """Spec 45 : crée un projet au nom du fichier (sans sa dernière extension, coupé à
    `MAX_NOM_PROJET` ; suffixe d'id si pris) et y dépose la source. Un dépôt refusé retire le
    projet tout juste créé et relève `ErreurProjet` ; un classeur à plusieurs feuilles n'est pas un
    refus : le projet reste, sans source, et les feuilles sont rendues. Rend `{projet, source}`."""
    try:
        contenu = base64.b64decode(contenu_b64, validate=True)
    except (binascii.Error, ValueError, TypeError):
        raise ErreurProjet("Contenu du fichier invalide : base64 attendu.") from None
    nom = Path(str(nom_fichier).replace("\\", "/")).stem.strip()[:MAX_NOM_PROJET]
    fiche = creer_projet(racine, nom)
    try:
        source = ajouter_source(racine, fiche["id"], nom_fichier, contenu)
    except BaseException:
        shutil.rmtree(_dossier_projet(racine, fiche["id"]), ignore_errors=True)
        raise
    return {"projet": fiche, "source": source}


def ouvrir_projet(racine: Path, id_projet: str, *, preuves: bool = True) -> dict:
    """Le projet et tout ce qu'il porte. `sources` : les profils, tels que le dépôt les rend ;
    `contrats` : `{table: {contrat, completude}}` (spec 08), prérempli en mémoire sans contrat ;
    `automatisations` : leur résumé (spec 14) ; `documents` : les fiches de la base de
    connaissances, sans leur texte (spec 17). `preuves=False` (tête du contexte, qui ne lit pas
    les supports) : les fiches des supports sans `preuves`, `provenance` ni `sens`, donc sans
    le masquage qui relit les sources sensibles."""
    # Imports différés : ces modules importent celui-ci.
    from constat import (
        automatisations,
        certifiees,
        connaissances,
        contrats,
        enregistrements,
        evenements,
        liens,
        metriques,
        periodes,
        qualite,
        relations,
        supports,
        tableaux_de_bord,
    )

    dossier = projet_existant(racine, id_projet)
    # Décision 0020 : l'état des lignes est fusionné dans une copie, après `_avec_empreinte`
    # (qui réécrit le profil) : il n'entre jamais dans `profil.json` ni dans `fiche.json`.
    lignes = lire_lignes(dossier)
    sources = [
        _avec_etat(_avec_empreinte(dossier, p, lire_json(p)), lignes["sources"], "table")
        for p in sorted((dossier / "sources").glob("*.profil.json"))
    ]
    glossaire = dossier / "glossaire.md"
    texte = glossaire.read_text(encoding="utf-8") if glossaire.is_file() else ""
    contrats_par_table = {}
    for profil in sources:
        table = profil.get("table") if isinstance(profil, dict) else None
        if isinstance(table, str) and RE_TABLE.fullmatch(table):
            contrat = contrats.contrat_de(dossier, table)
            contrats_par_table[table] = {
                "contrat": contrat,
                "completude": contrats.completude(contrat),
            }
    return {
        **_fiche(dossier),
        "sources": sources,
        "glossaire": texte,
        "termes": _lire_termes(dossier),
        "contrats": contrats_par_table,
        "relations": relations.lire_relations(racine, id_projet),
        # Spec 29 : preuves masquées d'après le contrat du moment, comme `lire_preuves`.
        # Valeurs sensibles lues une fois pour tous les supports (relecture du lot 3).
        "supports": [
            _avec_etat(f, lignes["supports"], "support")
            for f in (
                supports.fiches_lisibles(dossier, _supports(dossier))
                if preuves
                else [
                    {k: v for k, v in f.items() if k not in ("preuves", "provenance", "sens")}
                    for f in _supports(dossier)
                ]
            )
        ],
        # Spec 112 : la tête du contexte n'en parle pas (`preuves=False`).
        "tableaux_de_bord": tableaux_de_bord.lister(racine, id_projet) if preuves else [],
        "automatisations": automatisations.lister(racine, id_projet),
        "marque": avec_palette(lire_marque(dossier)),
        "memoire": _lire_memoire(dossier),
        "evenements": evenements.lire(racine, id_projet),
        "documents": connaissances.lister(racine, id_projet),
        # Spec 26 : avec leur état (`valide` ou `cassee`), jugé sur les sources du moment.
        "metriques": metriques.lire(racine, id_projet),
        # Spec 27 : le dernier contrôle de qualité de chaque source qui en a un.
        "qualite": qualite.controles_du_projet(dossier, list(contrats_par_table)),
        # Spec 30 : requêtes certifiées, avec leur état et, si cassée, sa raison.
        "certifiees": certifiees.lister(racine, id_projet),
        # Spec 50 : calendrier du projet (celui par défaut sans `calendrier.json`).
        "calendrier": periodes.lire_calendrier(dossier),
        # Spec 90 : le fichier que suit chaque source liée (aucun n'est lu ici).
        "liens": {
            table: {"chemin_fichier": entree["chemin_fichier"]}
            for table, entree in liens.lire(dossier).items()
        },
        # Spec 92 : ajouts de l'agent annulés, par fil. Le journal n'est pas lu pour la tête.
        "annules": enregistrements.annules(dossier) if preuves else {},
    }


def empreinte_fichier(chemin: Path) -> str:
    """Spec 22 : SHA-256 hexadécimal des octets du fichier (le CSV normalisé d'une source)."""
    return hashlib.sha256(chemin.read_bytes()).hexdigest()


def empreinte_source(dossier: Path, table: str, profil: dict) -> str | None:
    """Empreinte d'une source : celle du profil, à défaut celle de `sources/<table>.csv`
    (dépôt d'avant la spec 22) ; `None` si le fichier ne se lit pas."""
    empreinte = profil.get("empreinte")
    if isinstance(empreinte, str) and empreinte:
        return empreinte
    try:
        return empreinte_fichier(sous(dossier, "sources", f"{table}.csv"))
    except (OSError, ErreurProjet):
        return None


def _avec_empreinte(dossier: Path, chemin: Path, profil: Any) -> Any:
    """Spec 22 : un profil sans `empreinte` en reçoit une, écrite dans son fichier. Jamais
    d'échec : CSV absent ou disque refusé, le profil est rendu tel quel."""
    if not isinstance(profil, dict) or profil.get("empreinte"):
        return profil
    table = profil.get("table")
    if not isinstance(table, str) or not RE_TABLE.fullmatch(table):
        return profil
    empreinte = empreinte_source(dossier, table, profil)
    if empreinte is None:
        return profil
    profil = {**profil, "empreinte": empreinte}
    with contextlib.suppress(OSError):
        ecrire_json(chemin, profil)
    return profil


def profils_des_sources(dossier: Path) -> dict[str, dict]:
    """`{table: profil}` des sources du projet (profils illisibles ignorés)."""
    profils: dict[str, dict] = {}
    parent = sous(dossier, "sources")
    if not parent.is_dir():
        return profils
    for chemin in sorted(parent.glob("*.profil.json")):
        with contextlib.suppress(OSError, ValueError):
            profil = lire_json(chemin)
            table = profil.get("table") if isinstance(profil, dict) else None
            if isinstance(table, str) and RE_TABLE.fullmatch(table):
                profils[table] = profil
    return profils


# --- Marque (spec 03) ---------------------------------------------------------------------------


def lire_marque(dossier: Path) -> dict | None:
    """Contenu de `marque/marque.json`, ou `None` sans marque (ou si le fichier est illisible)."""
    fichier = dossier / "marque" / "marque.json"
    try:
        donnees = lire_json(fichier)
    except (OSError, ValueError):
        return None
    return donnees if isinstance(donnees, dict) else None


def avec_palette(marque: dict | None) -> dict | None:
    """La marque et ses couleurs de série (`series`), calculées à la lecture, jamais écrites."""
    if marque is None:
        return None
    from constat import marque as modele_marque  # import différé : ce module y est importé

    return {**marque, "series": modele_marque.palette(marque)}


def definir_marque(racine: Path, id_projet: str, nom_fichier: str, contenu: bytes) -> dict:
    """Voir `constat.marque.definir_marque` (import différé : ce module y est importé)."""
    from constat import marque

    rendu = marque.definir_marque(racine, id_projet, nom_fichier, contenu)
    return {**rendu, "marque": avec_palette(rendu["marque"])}


def definir_logo(racine: Path, id_projet: str, nom_fichier: str, contenu: bytes) -> dict:
    """Voir `constat.marque.definir_logo` (import différé : ce module y est importé)."""
    from constat import marque

    return marque.definir_logo(racine, id_projet, nom_fichier, contenu)


def supprimer_marque(racine: Path, id_projet: str) -> None:
    dossier = projet_existant(racine, id_projet)
    shutil.rmtree(sous(dossier, "marque"), ignore_errors=True)


def versions_support(dossier_support: Path) -> dict[int, Path]:
    """Versions publiées d'un support (`v1`, `v2`...), par numéro."""
    versions = {}
    for enfant in dossier_support.iterdir():
        trouve = RE_VERSION.fullmatch(enfant.name)
        if trouve and enfant.is_dir():
            versions[int(trouve.group(1))] = enfant
    return versions


def _supports(dossier: Path) -> list[dict]:
    """Fiche de la dernière version de chaque support (tri numérique des versions)."""
    parent = dossier / "supports"
    if not parent.is_dir():
        return []
    fiches = []
    for dossier_support in sorted(parent.iterdir()):
        if not RE_PROJET.fullmatch(dossier_support.name) or not dossier_support.is_dir():
            continue
        versions = versions_support(dossier_support)
        if not versions:
            continue
        fichier = versions[max(versions)] / "fiche.json"
        if fichier.is_file():
            # Le plus grand numéro, pas le nombre de dossiers : `v1` et `v3` donnent 3.
            fiches.append({**lire_json(fichier), "versions": max(versions)})
    return fiches


# --- Décision 0020 : état des lignes de la barre (specs 69 et 70) --------------------------------

FICHIER_LIGNES = "lignes.json"
SECTIONS_LIGNES = ("supports", "sources", "tableaux_de_bord")  # la troisième : spec 112
RE_ORDRE = re.compile(r"[0-9A-Za-z]{1,64}")
MAX_TITRE_SUPPORT = 120
# Lecture, fusion et écriture de `lignes.json` d'un seul tenant : le serveur exécute les actions
# dans des fils (`asyncio.to_thread`), et le front peut écrire plusieurs lignes d'affilée.
_VERROU_LIGNES = threading.Lock()


def ordre_valide(ordre: Any) -> bool:
    """Clé d'ordre fractionnaire : 1 à 64 chiffres base 62, comparée lexicographiquement."""
    return isinstance(ordre, str) and RE_ORDRE.fullmatch(ordre) is not None


def verifier_ordre(ordre: Any) -> None:
    if not ordre_valide(ordre):
        raise ErreurProjet("Ordre invalide : 1 à 64 caractères parmi 0-9, A-Z et a-z.")


def _entree_lue(brute: Any, titre: bool) -> dict:
    """Les seules clés valides d'une entrée (le fichier peut être édité à la main)."""
    if not isinstance(brute, dict):
        return {}
    entree = {cle: brute[cle] for cle in ("epingle", "archive") if isinstance(brute.get(cle), bool)}
    if titre and isinstance(brute.get("titre"), str) and brute["titre"].strip():
        entree["titre"] = brute["titre"]
    if ordre_valide(brute.get("ordre")):
        entree["ordre"] = brute["ordre"]
    return entree


def lire_lignes(dossier: Path) -> dict[str, dict[str, dict]]:
    """`{"supports": {id: entree}, "sources": {table: entree}, "tableaux_de_bord": {id: entree}}`,
    entrées filtrées. Sans fichier, ou fichier illisible, tout est vide : le projet s'ouvre (projets
    d'avant la décision 0020)."""
    try:
        brut = lire_json(sous(dossier, FICHIER_LIGNES))
    except (OSError, ValueError):
        brut = {}
    lignes: dict[str, dict[str, dict]] = {section: {} for section in SECTIONS_LIGNES}
    for section in lignes:
        donnees = brut.get(section) if isinstance(brut, dict) else None
        if isinstance(donnees, dict):
            lignes[section] = {
                ident: entree
                for ident, brute in donnees.items()
                if (entree := _entree_lue(brute, titre=section != "sources"))
            }
    return lignes


LIGNES_ILLISIBLES = (
    "L'état des sources de ce projet (lignes.json) est illisible : réparez ou supprimez ce fichier."
)


def _forme_lignes(donnees: Any) -> TypeGuard[dict]:
    return isinstance(donnees, dict) and all(
        isinstance(donnees.get(s, {}), dict) for s in SECTIONS_LIGNES
    )


def lignes_illisibles(dossier: Path) -> bool:
    """Spec 71 : vrai si `lignes.json` existe mais ne se lit pas (JSON invalide ou forme
    inattendue). Sans fichier : faux (projet d'avant la décision 0020)."""
    chemin = sous(dossier, FICHIER_LIGNES)
    if not chemin.exists():
        return False
    try:
        return not _forme_lignes(lire_json(chemin))
    except (OSError, ValueError):
        return True


def sources_archivees(dossier: Path) -> frozenset[str]:
    """Spec 71 : les tables archivées (`archive: true` dans `lignes.json`) qui ont un profil,
    relues à chaque appel (aucun cache : l'interface écrit le fichier entre deux tours). Le
    fichier, le profil et le contrat d'une source archivée ne changent pas. Échec fermé : un
    `lignes.json` illisible rend toutes les sources archivées (aucune n'est proposée au modèle ;
    `requetes.interroger` refuse alors avec `LIGNES_ILLISIBLES`)."""
    if lignes_illisibles(dossier):
        return frozenset(profils_des_sources(dossier))
    archivees = {t for t, e in lire_lignes(dossier)["sources"].items() if e.get("archive") is True}
    return frozenset(archivees & set(profils_des_sources(dossier))) if archivees else frozenset()


def _avec_etat(fiche: Any, etats: dict[str, dict], cle: str) -> Any:
    """Copie de `fiche` (profil de source ou fiche de support) avec l'état de sa ligne."""
    if not isinstance(fiche, dict):
        return fiche
    etat = etats.get(fiche.get(cle))  # type: ignore[arg-type]
    return {**fiche, **etat} if etat else fiche


def _ecrire_ligne(dossier: Path, section: str, ident: str, champs: dict) -> dict:
    """Fusionne `champs` dans l'entrée `ident` de `section`, écrit par renommage, rend l'entrée.
    Un `lignes.json` illisible n'est pas écrasé (erreur de disque rendue par le graphe)."""
    chemin = sous(dossier, FICHIER_LIGNES)
    with _VERROU_LIGNES:
        try:
            donnees = lire_json(chemin) if chemin.exists() else {}
        except (OSError, ValueError):
            donnees = None
        if not _forme_lignes(donnees):
            raise ErreurProjet(LIGNES_ILLISIBLES)
        partie = donnees.setdefault(section, {})
        ancienne = partie.get(ident)
        entree = {**(ancienne if isinstance(ancienne, dict) else {}), **champs}
        partie[ident] = entree
        ecrire_json(chemin, donnees)
    return entree


def _retirer_ligne(dossier: Path, section: str, ident: str) -> None:
    """L'entrée d'une ligne supprimée part avec elle : une ligne recréée sous le même
    identifiant n'hérite pas d'un état périmé. Sans fichier ou fichier illisible : rien."""
    chemin = sous(dossier, FICHIER_LIGNES)
    with _VERROU_LIGNES, contextlib.suppress(OSError, ValueError):
        donnees = lire_json(chemin)
        partie = donnees.get(section) if isinstance(donnees, dict) else None
        if isinstance(partie, dict) and ident in partie:
            del partie[ident]
            ecrire_json(chemin, donnees)


def _champs_de_ligne(
    epingle: Any, archive: Any, ordre: Any, titre: Any = None, *, avec_titre: bool = False
) -> dict:
    """Champs passés, vérifiés avant tout accès au disque (`None` : non passé)."""
    champs: dict[str, Any] = {}
    for cle, valeur in (("epingle", epingle), ("archive", archive)):
        if valeur is not None:
            if not isinstance(valeur, bool):
                raise ErreurProjet("Épinglé et archivé : vrai ou faux attendu.")
            champs[cle] = valeur
    if avec_titre and titre is not None:
        titre = titre.strip() if isinstance(titre, str) else ""
        if (
            not titre
            or len(titre) > MAX_TITRE_SUPPORT
            or any(unicodedata.category(c) in CATEGORIES_INVISIBLES for c in titre)
        ):
            raise ErreurProjet(
                f"Le titre fait de 1 à {MAX_TITRE_SUPPORT} caractères, sur une seule ligne, sans "
                "caractère invisible."
            )
        champs["titre"] = titre
    if ordre is not None:
        verifier_ordre(ordre)
        champs["ordre"] = ordre
    if not champs:
        raise ErreurProjet("Rien à changer : épinglé, archivé, titre ou ordre attendu.")
    return champs


def _dossier_support(dossier: Path, support: Any) -> Path:
    """Dossier d'un support publié du projet (identifiant vérifié par sa regex d'abord)."""
    if not isinstance(support, str) or not RE_PROJET.fullmatch(support):
        raise ErreurProjet(f"Identifiant de support invalide : {support!r}.")
    chemin = sous(dossier, "supports", support)
    if not chemin.is_dir() or not versions_support(chemin):
        raise ErreurProjet(f"Support inconnu : {support}.")
    return chemin


def definir_etat_support(
    racine: Path,
    id_projet: str,
    support: str,
    *,
    epingle: Any = None,
    archive: Any = None,
    titre: Any = None,
    ordre: Any = None,
) -> dict:
    """Spec 70 : épingle, archive, titre affiché et ordre d'un support, dans `lignes.json`.
    Ni l'identifiant, ni le dossier, ni les versions publiées ne changent. Rend l'entrée."""
    champs = _champs_de_ligne(epingle, archive, ordre, titre, avec_titre=True)
    dossier = projet_existant(racine, id_projet)
    _dossier_support(dossier, support)
    return _ecrire_ligne(dossier, "supports", support, champs)


def definir_etat_source(
    racine: Path,
    id_projet: str,
    table: str,
    *,
    epingle: Any = None,
    archive: Any = None,
    ordre: Any = None,
) -> dict:
    """Spec 70 : épingle, archive et ordre d'une source, dans `lignes.json`. L'effet de
    l'archive sur les requêtes est la spec 71. Rend l'entrée."""
    champs = _champs_de_ligne(epingle, archive, ordre)
    dossier = projet_existant(racine, id_projet)
    if not isinstance(table, str) or table not in profils_des_sources(dossier):
        raise ErreurProjet("Source inconnue : aucune source de ce nom dans le projet.")
    return _ecrire_ligne(dossier, "sources", table, champs)


def supprimer_support(racine: Path, id_projet: str, support: str) -> None:
    """Spec 70 : déplace `supports/<id>/`, toutes versions comprises, dans
    `<racine>/corbeille/<projet>-support-<id>-<date>` (rien n'est effacé), comme un projet
    (spec 46). Un lien symbolique tient lieu de refus."""
    dossier = projet_existant(racine, id_projet)
    chemin = _dossier_support(dossier, support)
    if (dossier / "supports" / support).is_symlink():
        raise ErreurProjet(f"Identifiant de support invalide : {support!r}.")
    _mettre_a_la_corbeille(racine, chemin, f"{id_projet}-support-{support}")
    _retirer_ligne(dossier, "supports", support)


def _mettre_a_la_corbeille(racine: Path, chemin: Path, nom: str) -> None:
    """Déplace `chemin` dans `<racine>/corbeille/<nom>-<date>`, suivi d'un numéro si le nom est pris."""
    corbeille = racine / "corbeille"
    corbeille.mkdir(parents=True, exist_ok=True)
    if not corbeille.resolve().is_relative_to(racine.resolve()):
        raise ErreurProjet("Corbeille hors du dossier des données refusée.")
    base = f"{nom}-{datetime.now(UTC).strftime('%Y-%m-%d')}"
    cible = corbeille / base
    n = 1
    while cible.exists() or cible.is_symlink():
        n += 1
        cible = corbeille / f"{base}-{n}"
    chemin.rename(cible)


# --- Spec 48 : aperçu d'une source ---------------------------------------------------------------

MAX_LIGNES_APERCU_SOURCE = 50
MAX_COLONNES_APERCU_SOURCE = 30


def apercu_source(racine: Path, id_projet: str, table: str) -> dict:
    """Spec 48 : `{colonnes, lignes}` d'une source du projet : 50 lignes et 30 colonnes au plus,
    cellules coupées à `requetes.LONGUEUR_CELLULE_APERCU`. Les colonnes sensibles du contrat et
    les cellules égales à une valeur sensible du projet valent `requetes.MASQUE` ; masquage de la
    lecture impossible, tout est masqué. Le nom de la table est une clé du profil du projet,
    jamais un chemin ni du SQL ; le fichier est lu par `csv`, sans moteur SQL."""
    # Imports différés : ces modules importent celui-ci.
    from itertools import islice

    from constat import contrats, requetes

    dossier = projet_existant(racine, id_projet)
    profils = profils_des_sources(dossier)
    nom = next((t for t in profils if t == table), None) if isinstance(table, str) else None
    if nom is None:
        raise ErreurProjet("Source inconnue : aucune source de ce nom dans le projet.")
    try:
        with sous(dossier, "sources", f"{nom}.csv").open(encoding="utf-8-sig", newline="") as f:
            lecteur = csv.reader(f)
            entete = next(lecteur, [])[:MAX_COLONNES_APERCU_SOURCE]
            lues = [
                (ligne + [""] * len(entete))[: len(entete)]
                for ligne in islice(lecteur, MAX_LIGNES_APERCU_SOURCE)
            ]
    except (OSError, UnicodeDecodeError, csv.Error):
        raise ErreurProjet("Source illisible : le fichier ne se lit pas.") from None
    sensibles = set(contrats.colonnes_sensibles(dossier, nom))
    regles = requetes.masquage(dossier, {"apercu": None})
    toutes_masquees = regles.illisible or (
        bool(regles.verrouillees)
        and not regles.valeurs
        and any(contrats.colonnes_sensibles(dossier, t) for t in profils)
    )  # échec fermé : valeurs sensibles illisibles
    rangs = {i for i, c in enumerate(entete) if c in sensibles or toutes_masquees}
    valeurs = requetes.Masquage(regles.valeurs, frozenset(), {}).masquer("apercu", lues)
    lignes = [
        [
            requetes.MASQUE if i in rangs else cellule[: requetes.LONGUEUR_CELLULE_APERCU]
            for i, cellule in enumerate(ligne)
        ]
        for ligne in valeurs
    ]
    return {"colonnes": entete, "lignes": lignes}


# --- Glossaire ----------------------------------------------------------------------------------


def definir_glossaire(racine: Path, id_projet: str, texte: str) -> None:
    dossier = projet_existant(racine, id_projet)
    if not isinstance(texte, str):
        raise ErreurProjet("Le glossaire doit être un texte.")
    limite = config.MAX_GLOSSAIRE_CARACTERES
    if len(texte) > limite:
        raise ErreurProjet(f"Glossaire trop long : {len(texte)} caractères, {limite} au plus.")
    ecrire(sous(dossier, "glossaire.md"), texte.encode("utf-8"))


# Spec 08 : termes du glossaire (`glossaire.json`), à côté des notes libres (`glossaire.md`).
CHAMPS_TERME = {"terme": 80, "definition": 500, "formule": 200}
LONGUEUR_SYNONYME = 80


def _lire_termes(dossier: Path) -> list[dict]:
    chemin = sous(dossier, "glossaire.json")
    try:
        termes = lire_json(chemin) if chemin.is_file() else []
    except (OSError, ValueError):
        return []
    return [t for t in termes if isinstance(t, dict)] if isinstance(termes, list) else []


def _texte_terme(valeur: object, champ: str, limite: int) -> str:
    if valeur is None:
        return ""
    if not isinstance(valeur, str):
        raise ErreurProjet(f"Champ {champ} d'un terme : un texte est attendu.")
    if len(valeur) > limite:
        raise ErreurProjet(f"Champ {champ} d'un terme trop long : {limite} caractères au plus.")
    return valeur


def _liste_de_textes(valeur: object, champ: str) -> list[str]:
    if valeur is None:
        return []
    if not isinstance(valeur, list) or not all(isinstance(v, str) for v in valeur):
        raise ErreurProjet(f"Champ {champ} d'un terme : une liste de textes est attendue.")
    return list(valeur)


def definir_termes(racine: Path, id_projet: str, termes: list[dict]) -> list[dict]:
    """Remplace les termes du glossaire ; rend la liste enregistrée.

    Chaque colonne liée (`table.colonne`) doit exister dans une source ; sinon rien n'est écrit.
    """
    dossier = projet_existant(racine, id_projet)
    enregistres = valider_termes(dossier, termes)
    ecrire_json(sous(dossier, "glossaire.json"), enregistres)
    return enregistres


def _forme_terme(nom: object) -> str:
    """Ni la casse ni les espaces ne font deux termes."""
    return " ".join(str(nom).split()).casefold()


def valider_termes(dossier: Path, termes: list[dict]) -> list[dict]:
    """La liste telle que `definir_termes` l'écrirait, sans rien écrire."""
    if not isinstance(termes, list):
        raise ErreurProjet("Les termes doivent être une liste.")
    colonnes = {
        f"{table}.{c['nom']}"
        for table, profil in profils_des_sources(dossier).items()
        for c in profil.get("colonnes") or []
        if isinstance(c, dict) and isinstance(c.get("nom"), str)
    }
    enregistres = []
    # Un ancien glossaire peut porter des doublons : seul un doublon de plus est refusé, sinon aucun
    # geste ne pourrait le corriger.
    deja = Counter(_forme_terme(t.get("terme")) for t in _lire_termes(dossier))
    noms: Counter[str] = Counter()
    for terme in termes:
        if not isinstance(terme, dict):
            raise ErreurProjet("Chaque terme doit être un objet.")
        propre = {k: _texte_terme(terme.get(k), k, n) for k, n in CHAMPS_TERME.items()}
        if not propre["terme"].strip():
            raise ErreurProjet("Un terme du glossaire est vide.")
        forme = _forme_terme(propre["terme"])
        noms[forme] += 1
        if noms[forme] > max(1, deja[forme]):
            nom = " ".join(propre["terme"].split())
            raise ErreurProjet(
                f"Le terme « {nom} » est déjà au glossaire. Modifie-le, ou choisis un autre nom."
            )
        synonymes = _liste_de_textes(terme.get("synonymes"), "synonymes")
        for synonyme in synonymes:
            _texte_terme(synonyme, "synonymes", LONGUEUR_SYNONYME)
        liees = _liste_de_textes(terme.get("colonnes"), "colonnes")
        inconnues = [c for c in liees if c not in colonnes]
        if inconnues:
            raise ErreurProjet(
                f"Colonne liée inconnue : {inconnues[0]!r} (attendu : table.colonne d'une source)."
            )
        enregistre: dict[str, Any] = {
            "terme": propre["terme"],
            "definition": propre["definition"],
            "synonymes": synonymes,
            "formule": propre["formule"],
            "colonnes": liees,
        }
        # Spec 26 : `metrique`, facultatif, l'id d'une métrique du fichier ; la clé n'est écrite
        # que pour un terme lié.
        lien = terme.get("metrique")
        if lien not in (None, ""):
            from constat import metriques  # import différé : ce module importe celui-ci

            if not isinstance(lien, str) or lien not in metriques.ids(dossier):
                raise ErreurProjet(
                    f"Métrique liée inconnue : {str(lien)[:80]!r} (attendu : l'id d'une "
                    "métrique du projet)."
                )
            enregistre["metrique"] = lien
        enregistres.append(enregistre)
    return enregistres


# --- Mémoire (spec 04) --------------------------------------------------------------------------

RE_BLANCS = re.compile(r"\s+")


def _lire_memoire(dossier: Path) -> str:
    fichier = sous(dossier, "memoire.md")
    return fichier.read_text(encoding="utf-8") if fichier.is_file() else ""


def _controler_memoire(texte: str) -> None:
    limite = config.MAX_MEMOIRE_CARACTERES
    if len(texte) > limite:
        raise ErreurProjet(
            f"Mémoire pleine : {len(texte)} caractères pour {limite} au plus. "
            "Fais le tri dans la mémoire (supprime ou regroupe des notes) avant d'en ajouter."
        )


def _ecrire_memoire(dossier: Path, texte: str) -> None:
    _controler_memoire(texte)
    ecrire(sous(dossier, "memoire.md"), texte.encode("utf-8"))


def lire_memoire(racine: Path, id_projet: str) -> str:
    return _lire_memoire(projet_existant(racine, id_projet))


def ajouter_note(racine: Path, id_projet: str, note: str, jour: date | None = None) -> str:
    """Ajoute `- AAAA-MM-JJ : note` à la mémoire et renvoie la ligne écrite."""
    dossier = projet_existant(racine, id_projet)
    ligne, memoire = preparer_note(dossier, note, jour)
    _ecrire_memoire(dossier, memoire)
    return ligne


def preparer_note(dossier: Path, note: object, jour: date | None = None) -> tuple[str, str]:
    """La ligne que `ajouter_note` écrirait et la mémoire entière avec elle, sans rien écrire."""
    texte = RE_BLANCS.sub(" ", note).strip() if isinstance(note, str) else ""
    if not texte:
        raise ErreurProjet("La note est vide.")
    limite = config.MAX_NOTE_CARACTERES
    if len(texte) > limite:
        raise ErreurProjet(f"Note trop longue : {len(texte)} caractères, {limite} au plus.")
    ligne = f"- {(jour or datetime.now(UTC).date()).isoformat()} : {texte}\n"
    existante = _lire_memoire(dossier)
    if existante and not existante.endswith("\n"):
        existante += "\n"
    _controler_memoire(existante + ligne)
    return ligne, existante + ligne


def definir_memoire(racine: Path, id_projet: str, texte: str) -> None:
    """Remplace toute la mémoire (édition par l'utilisateur)."""
    dossier = projet_existant(racine, id_projet)
    if not isinstance(texte, str):
        raise ErreurProjet("La mémoire doit être un texte.")
    _ecrire_memoire(dossier, texte)


# --- Polarité des mesures (spec 05) -------------------------------------------------------------


def _modifier_profil(
    racine: Path, id_projet: str, table: str, modifier: Callable[[dict], None]
) -> dict:
    dossier = projet_existant(racine, id_projet)
    if not isinstance(table, str) or not RE_TABLE.fullmatch(table):
        raise ErreurProjet(f"Nom de table invalide : {table!r}.")
    chemin = sous(dossier, "sources", f"{table}.profil.json")
    if not chemin.is_file():
        raise ErreurProjet(f"Source inconnue : {table}.")
    profil = lire_json(chemin)
    modifier(profil)
    ecrire_json(chemin, profil)
    return profil


def definir_polarite(racine: Path, id_projet: str, table: str, colonne: str, polarite: str) -> None:
    """Corrige la polarité d'une colonne `nombre` : elle n'est plus « à confirmer »."""
    if polarite not in POLARITES:
        raise ErreurProjet(f"Polarité inconnue : {polarite!r}. Valeurs : {', '.join(POLARITES)}.")

    def modifier(profil: dict) -> None:
        cible = next(
            (
                c
                for c in profil.get("colonnes", [])
                if c.get("nom") == colonne and c.get("type") == "nombre"
            ),
            None,
        )
        if cible is None:
            raise ErreurProjet(f"Colonne numérique inconnue dans {table} : {colonne!r}.")
        cible["polarite"] = polarite
        cible["polarite_a_confirmer"] = False

    _modifier_profil(racine, id_projet, table, modifier)
    # Spec 32 : en dernier, le nom de la colonne corrigée (jamais la polarité, ni une valeur).
    with contextlib.suppress(ErreurProjet, OSError):
        details = {"table": table, "colonne": colonne}
        journal.noter(projet_existant(racine, id_projet), "polarite_corrigee", details)


def enregistrer_polarites(
    racine: Path, id_projet: str, table: str, polarites: dict[str, tuple[str, bool]]
) -> dict:
    """Écrit `{colonne: (polarité, à_confirmer)}` dans le profil de la source et le renvoie."""

    def modifier(profil: dict) -> None:
        for c in profil.get("colonnes", []):
            if c.get("nom") in polarites:
                c["polarite"], c["polarite_a_confirmer"] = polarites[c["nom"]]

    return _modifier_profil(racine, id_projet, table, modifier)


# --- Sources ------------------------------------------------------------------------------------


def supprimer_source(racine: Path, id_projet: str, table: str) -> None:
    dossier = projet_existant(racine, id_projet)
    if not isinstance(table, str) or not RE_TABLE.fullmatch(table):
        raise ErreurProjet(f"Nom de table invalide : {table!r}.")
    profil = sous(dossier, "sources", f"{table}.profil.json")
    if not profil.is_file():
        raise ErreurProjet(f"Source inconnue : {table}.")
    profil.unlink()
    sous(dossier, "sources", f"{table}.csv").unlink(missing_ok=True)
    # Spec 08 : une relation vers la table retirée ne doit plus entrer dans le contexte.
    # Imports différés : ces modules importent celui-ci.
    from constat import certifiees, metriques, relations, valeurs

    valeurs.chemin_index(dossier, table).unlink(missing_ok=True)  # spec 24
    _retirer_ligne(dossier, "sources", table)  # décision 0020 : pas d'état périmé
    for suffixe in ("qualite", "depots"):  # spec 27 : contrôle et journal de la source
        sous(dossier, "sources", f"{table}.{suffixe}.json").unlink(missing_ok=True)

    relations.actualiser(dossier)
    # Spec 26 : les métriques de la table sont rejugées (cassées : table absente), sans échec.
    with contextlib.suppress(OSError, ValueError, KeyError, ErreurProjet, duckdb.Error):
        metriques.revalider(dossier, table)
    # Spec 30 : les requêtes certifiées qui lisaient la table sont cassées (rien n'est exécuté).
    with contextlib.suppress(OSError, ValueError, KeyError, ErreurProjet):
        certifiees.marquer_cassees(racine, id_projet, table)


EXTENSIONS_TEXTE = frozenset({".csv", ".tsv"})
# Spec 21 : converties en CSV au dépôt (`constat.connecteurs`).
EXTENSIONS_CONVERTIES = frozenset({".xlsx", ".parquet"})
EXTENSIONS_A_REENREGISTRER = frozenset({".xls", ".xlsm", ".xlsb", ".ods"})


def verifier_taille(octets: int) -> None:
    limite = config.MAX_SOURCE_MO
    if octets > limite * 1024 * 1024:
        raise ErreurProjet(f"Fichier trop gros : {limite} Mo au plus.")


def ajouter_source(
    racine: Path, id_projet: str, nom_fichier: str, contenu: bytes, feuille: str | None = None
) -> dict:
    """Dépose une source. Spec 21 : un `.xlsx` à plusieurs feuilles sans `feuille` rend
    `{etat: "feuille_a_choisir", feuilles}` et n'écrit rien.

    Étapes, dans l'ordre. 1 : lire l'ancien profil,
    l'ancien index et l'ancien contrat. 2 à 5 (requises : un échec refuse le dépôt, rien n'est
    écrit) : empreinte, profil, index des valeurs, contrat. 6 (polarité) : dans le graphe
    `projet`. 7 : relations (spec 08), puis métriques de la table rejugées et leurs verdicts
    écrits (spec 26). 8 : dérive et journal. 9 : tests de qualité. 10 : requêtes certifiées
    relancées (spec 30). 11 : le profil rendu porte `compte_rendu`, que le profil écrit n'a pas.
    Les métriques et les étapes 8 à 10 ne font jamais échouer le dépôt et sont bornées ensemble
    par `config.DELAI_DEPOT_S`."""
    debut = chrono()
    dossier = projet_existant(racine, id_projet)
    # Seul le dernier élément du chemin compte, que le séparateur soit `/` ou `\`.
    nom = Path(str(nom_fichier).replace("\\", "/")).name
    extension = Path(nom).suffix.lower()
    if extension in EXTENSIONS_A_REENREGISTRER:
        raise ErreurProjet(
            f"Format non pris en charge ({extension}) : enregistre en .xlsx ou .csv."
        )
    if extension not in EXTENSIONS_TEXTE | EXTENSIONS_CONVERTIES:
        raise ErreurProjet(
            "Format non pris en charge : dépose un fichier .csv, .tsv, .xlsx ou .parquet."
        )
    if feuille is not None and not isinstance(feuille, str):
        raise ErreurProjet("Nom de feuille invalide : un texte est attendu.")
    if not contenu:
        raise ErreurProjet("Le fichier est vide.")
    verifier_taille(len(contenu))

    converti: dict | None = None
    if extension in EXTENSIONS_CONVERTIES:
        from constat import connecteurs  # import différé : ce module importe celui-ci

        converti = connecteurs.vers_csv(nom, contenu, feuille if extension == ".xlsx" else None)
        if converti.get("etat") == "feuille_a_choisir":
            return converti
        contenu = converti["csv"]
    table = nom_de_table(nom, feuille if extension == ".xlsx" else None)
    sources = sous(dossier, "sources")
    existantes = list(sources.glob("*.profil.json")) if sources.is_dir() else []
    remplacement = any(p.name == f"{table}.profil.json" for p in existantes)
    if not remplacement and len(existantes) >= config.MAX_SOURCES_PAR_PROJET:
        raise ErreurProjet(f"Trop de sources : {config.MAX_SOURCES_PAR_PROJET} au plus par projet.")

    # Spec 25 (étape 1 du dépôt) : l'ancien contrat, dont la clé et les origines sont gardées.
    # Imports différés : ces modules importent celui-ci.
    from constat import contrats, qualite, relations, valeurs

    ancien_contrat = contrats.contrat_enregistre(dossier, table)
    ancien_profil, ancien_index = qualite.lire_ancien(dossier, table)  # spec 27, étape 1
    if converti is None:
        csv_normalise, profil, index, contrat = _normaliser_et_profiler(
            contenu, table, nom, ancien=ancien_contrat
        )
    else:
        csv_normalise, profil, index, contrat = _normaliser_et_profiler(
            contenu, table, f"{table}.csv", converti=True, ancien=ancien_contrat
        )
        profil["origine"] = converti["origine"]
        # Clé absente quand la liste est vide : le test du Parquet compare au profil d'un CSV
        # hors `origine` et `fichier` (le type `avertissements?` de l'interface l'admet).
        if converti["avertissements"]:
            profil["avertissements"] = converti["avertissements"]
    # Spec 22 (étape 2 du dépôt) : empreinte du CSV normalisé tel qu'il sera écrit, et date du dépôt.
    profil["empreinte"] = hashlib.sha256(csv_normalise).hexdigest()
    profil["depose_le"] = datetime.now(UTC).isoformat(timespec="seconds")
    if remplacement:
        _reprendre_polarites(sous(dossier, "sources", f"{table}.profil.json"), profil)
    # Le CSV d'abord, le profil ensuite : un profil présent désigne toujours une source complète.
    ecrire(sous(dossier, "sources", f"{table}.csv"), csv_normalise)
    ecrire_json(sous(dossier, "sources", f"{table}.profil.json"), profil)
    valeurs.ecrire_index(dossier, table, index)  # spec 24, étape 4 : calculé avant toute écriture
    # Spec 08 : contrat fusionné (jamais écrasé), puis relations proposées entre les sources.
    contrats.ecrire_au_depot(dossier, table, contrat)
    relations.actualiser(dossier)
    # Étapes 8 à 10 : jamais un refus du dépôt, chacune rend son état.
    retires = qualite.tests_retires(ancien_contrat, contrat, profil)
    compte_rendu = _etapes_apres_depot(
        racine, id_projet, dossier, table, debut, (ancien_profil, ancien_index, profil, index)
    )
    compte_rendu["qualite"]["retires"] = retires
    return {**profil, "compte_rendu": compte_rendu}


def chrono() -> float:
    """Horloge de durée du dépôt, en secondes (les tests la remplacent)."""
    return time.monotonic()


def _etape(etat: str, **contenu: Any) -> dict:
    return {"etat": etat, **contenu}


def _etapes_apres_depot(
    racine: Path,
    id_projet: str,
    dossier: Path,
    table: str,
    debut: float,
    faits: tuple[dict | None, dict, dict, dict],
) -> dict:
    """Étapes 8 (dérive, journal) et 9 (tests de qualité) : `{derive, qualite}`, chacune
    `faite`, `non_faite` (le délai `DELAI_DEPOT_S` est dépassé : elle se relance par son action
    propre) ou `erreur` (écriture ou lecture refusée). L'horloge est lue avant chaque étape.
    Étape 10 (requêtes certifiées, spec 30) : `requetes`, `{etat, relancees}`, sous la même
    borne."""
    from constat import certifiees, metriques, qualite  # différés : ils importent celui-ci

    ancien_profil, ancien_index, profil, index = faits
    erreurs = (OSError, ValueError, KeyError, ErreurProjet, duckdb.Error)
    # Étape 7 (spec 26) : métriques de la table rejugées, verdicts écrits, sous la même borne
    # (lue avant chaque exécution) ; au-delà, elles restent sans verdict à jour. Jamais un refus.
    with contextlib.suppress(*erreurs):
        metriques.revalider(dossier, table, lambda: chrono() - debut <= config.DELAI_DEPOT_S)
    derive = _etape("non_faite", constats=[])
    if chrono() - debut <= config.DELAI_DEPOT_S:
        try:
            constats = qualite.etape_derive(
                dossier, table, ancien_profil, ancien_index, profil, index
            )
            derive = _etape("faite", constats=constats)
        except erreurs:
            derive = _etape("erreur", constats=[])
    controle = _etape("non_faite", resultats=[])
    if chrono() - debut <= config.DELAI_DEPOT_S:
        try:
            controle = _etape(
                "faite", resultats=qualite.controler(racine, id_projet, table)["resultats"]
            )
        except erreurs:
            controle = _etape("erreur", resultats=[])
    # Étape 10 (spec 30) : les requêtes certifiées qui lisent la table, par `requetes.interroger`
    # (verrou et délai). L'horloge est lue avant chaque relance ; au-delà du délai, les suivantes
    # sont `a_relancer`. Un dépôt n'échoue jamais ici.
    requetes_certifiees = _etape("non_faite", relancees=[])
    if chrono() - debut <= config.DELAI_DEPOT_S:
        coupe = False

        def dans_le_delai() -> bool:
            nonlocal coupe
            coupe = coupe or chrono() - debut > config.DELAI_DEPOT_S
            return not coupe

        def delai_relance() -> float:
            # Relecture lot 3 : une relance n'a que ce qu'il reste du délai du dépôt.
            return min(config.DELAI_REQUETE_S, config.DELAI_DEPOT_S - (chrono() - debut))

        try:
            relancees = certifiees.relancer(
                racine,
                id_projet,
                [table],
                maximum=config.MAX_RELANCES_AU_DEPOT,
                continuer=dans_le_delai,
                delai=delai_relance,
            )
            requetes_certifiees = _etape("non_faite" if coupe else "faite", relancees=relancees)
        except erreurs:
            requetes_certifiees = _etape("erreur", relancees=[])
    else:
        # Relecture lot 3 : étape sautée, les requêtes qui lisent la table sont `a_relancer`
        # (rien n'est exécuté) : leur analyse est périmée, elles ne servent plus d'exemple.
        with contextlib.suppress(*erreurs):
            relancees = certifiees.relancer(racine, id_projet, [table], maximum=0)
            requetes_certifiees = _etape("non_faite", relancees=relancees)
    return {"derive": derive, "qualite": controle, "requetes": requetes_certifiees}


def _reprendre_polarites(ancien: Path, profil: dict) -> None:
    """Spec 08 : une polarité déjà décidée (non nulle, pas « à confirmer ») d'une colonne
    `nombre` de même nom passe de l'ancien profil au nouveau. Jev ne classera que le reste."""
    try:
        anciennes = lire_json(ancien).get("colonnes") or []
    except (OSError, ValueError, AttributeError):
        return
    decidees = {
        c.get("nom"): c["polarite"]
        for c in anciennes
        if isinstance(c, dict)
        and c.get("type") == "nombre"
        and c.get("polarite") in POLARITES
        and not c.get("polarite_a_confirmer")
    }
    for colonne in profil.get("colonnes", []):
        if colonne.get("type") == "nombre" and colonne.get("nom") in decidees:
            colonne["polarite"] = decidees[colonne["nom"]]
            colonne["polarite_a_confirmer"] = False


def _decoder(contenu: bytes) -> str:
    try:
        return contenu.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return contenu.decode("cp1252")
        except UnicodeDecodeError:
            return contenu.decode("latin-1")


def _normaliser_et_profiler(
    contenu: bytes, table: str, nom: str, converti: bool = False, ancien: dict | None = None
) -> tuple[bytes, dict, dict, dict]:
    """Décode, lit avec DuckDB, normalise le CSV et calcule le profil sur le CSV normalisé.

    `converti` (spec 21) : CSV écrit par `connecteurs`, déjà à la virgule et au point décimal.
    Spec 25 : `ancien` est le contrat déjà enregistré de la source. Le contrat du dépôt (clé
    proposée ou gardée) se calcule ici, tant que la table est ouverte, et `cle_unique` est posé
    dans le profil. Spec 24 : l'index des valeurs aussi, entre le profil et le contrat. Rend le
    CSV, le profil, l'index et ce contrat (rien n'est encore écrit)."""
    from constat import contrats, valeurs  # imports différés : ces modules importent celui-ci

    if b"\x00" in contenu:
        raise ErreurProjet("Fichier illisible comme tableau CSV.")
    with tempfile.TemporaryDirectory() as tmp:
        brut = Path(tmp) / "brut.csv"
        brut.write_bytes(_decoder(contenu).encode("utf-8"))
        propre = Path(tmp) / "propre.csv"
        con = duckdb.connect()
        try:
            en_tetes, lignes, delimiteur = _lire_texte(con, brut, converti)
            if len(en_tetes) > config.MAX_COLONNES:
                raise ErreurProjet(
                    f"Trop de colonnes : {len(en_tetes)}, {config.MAX_COLONNES} au plus."
                )
            if not lignes:
                raise ErreurProjet("Le fichier ne contient aucune ligne de données.")
            if delimiteur != ",":
                _normaliser_nombres_francais(lignes, len(en_tetes))
            propre.write_bytes(_ecrire_csv(en_tetes, lignes))
            profil = _profiler(con, propre, table, nom)
            _inferer(con, profil, ancien)  # spec 39 : avant l'index, qui en exclut les courriels
            textes = [c["nom"] for c in profil["colonnes"] if c["type"] == "texte"]
            index = valeurs.indexer(con, "t", textes)
            contrat = contrats.contrat_du_depot(con, profil, ancien)
        except duckdb.Error as erreur:
            raise ErreurProjet(f"Fichier illisible comme tableau CSV ({_court(erreur)}).") from None
        finally:
            con.close()
        return propre.read_bytes(), profil, index, contrat


def _court(erreur: Exception) -> str:
    """Première ligne du message, sans le dossier temporaire du système (avant la coupe)."""
    texte = sans_chemins(str(erreur))
    return texte.splitlines()[0][:200] if texte.strip() else type(erreur).__name__


def _lire_texte(
    con: duckdb.DuckDBPyConnection, chemin: Path, converti: bool = False
) -> tuple[list[str], list[list], str]:
    """En-têtes, lignes (toutes en texte) et séparateur détecté. Aucune conversion de type."""
    if converti:
        curseur = con.execute(
            "SELECT * FROM read_csv(?, header=true, all_varchar=true, delim=',', quote='\"', "
            "escape='\"')",
            [str(chemin)],
        )
        return (
            [c[0] for c in curseur.description],
            [list(ligne) for ligne in curseur.fetchall()],
            ",",
        )
    delimiteur = con.execute("SELECT Delimiter FROM sniff_csv(?)", [str(chemin)]).fetchone()
    curseur = con.execute("SELECT * FROM read_csv(?, header=true, all_varchar=true)", [str(chemin)])
    en_tetes = [c[0] for c in curseur.description]
    lignes = [list(ligne) for ligne in curseur.fetchall()]
    return en_tetes, lignes, delimiteur[0] if delimiteur else ","


def _normaliser_nombres_francais(lignes: list[list], nb_colonnes: int) -> None:
    """Une colonne dont toutes les valeurs sont des nombres français devient `1234.5`."""
    for i in range(nb_colonnes):
        valeurs = [ligne[i] for ligne in lignes if ligne[i] not in (None, "")]
        if not valeurs or not all(RE_NOMBRE_FR.fullmatch(v) for v in valeurs):
            continue
        if not any(RE_MARQUE_FR.search(v) for v in valeurs):
            continue  # entiers simples : rien à convertir
        for ligne in lignes:
            if ligne[i] not in (None, ""):
                ligne[i] = re.sub(r"\s", "", ligne[i]).replace(",", ".")


def _ecrire_csv(en_tetes: list[str], lignes: list[list]) -> bytes:
    sortie = io.StringIO(newline="")
    ecrivain = csv.writer(sortie, lineterminator="\n")
    ecrivain.writerow(en_tetes)
    ecrivain.writerows(["" if v is None else v for v in ligne] for ligne in lignes)
    return sortie.getvalue().encode("utf-8")


# --- Profil -------------------------------------------------------------------------------------


def _nombre(valeur: Any) -> int | float | None:
    if valeur is None:
        return None
    if isinstance(valeur, Decimal):
        valeur = float(valeur)
    if isinstance(valeur, float) and valeur.is_integer():
        return int(valeur)
    return valeur


def _type(type_duckdb: str) -> str:
    if type_duckdb in TYPES_NOMBRE or type_duckdb.startswith("DECIMAL"):
        return "nombre"
    if type_duckdb == "DATE" or type_duckdb.startswith("TIMESTAMP"):
        return "date"
    if type_duckdb == "BOOLEAN":
        return "booleen"
    return "texte"


def _iso(valeur: Any) -> str | None:
    return valeur.isoformat() if isinstance(valeur, date | datetime) else None


def _guillemets(nom: str) -> str:
    return '"' + nom.replace('"', '""') + '"'


def _profiler(con: duckdb.DuckDBPyConnection, chemin: Path, table: str, nom: str) -> dict:
    # Spec 22 : types décidés sur tout le fichier, comme à la requête (`requetes`).
    con.execute(
        "CREATE TABLE t AS SELECT * FROM read_csv(?, header=true, sample_size=-1)", [str(chemin)]
    )
    lignes = con.execute("SELECT count(*) FROM t").fetchone()
    colonnes = [
        _profil_colonne(con, c[0], _type(c[1])) for c in con.execute("DESCRIBE t").fetchall()
    ]
    return {
        "table": table,
        "fichier": nom,
        "lignes": lignes[0] if lignes else 0,
        "colonnes": colonnes,
        # Spec 39 : toujours présents, vides tant que `_inferer` n'a rien calculé.
        "lignes_en_double": 0,
        "dependances": [],
        "derivees": [],
    }


def _inferer(con: duckdb.DuckDBPyConnection, profil: dict, ancien: dict | None) -> None:
    """Spec 39 (étape 3 du dépôt) : types sémantiques, alertes, lignes en double, dépendances et
    colonnes dérivées, ajoutés au profil en place. Borné par `DELAI_INFERENCE_S` : au-delà, les
    calculs restants sont sautés (leurs champs gardent leur valeur vide) et le profil porte
    `inference_partielle`. Les colonnes sensibles (nom ou valeurs, ou marquées dans l'ancien
    contrat) n'entrent ni dans les dépendances ni dans les dérivées."""
    from constat import contrats, inference  # imports différés : ces modules importent celui-ci

    delai = inference.Delai(config.DELAI_INFERENCE_S)
    colonnes, lignes = profil["colonnes"], profil["lignes"]
    types = inference.types_semantiques(con, colonnes, lignes, delai)
    for c in colonnes:
        c["type_semantique"] = types.get(c["nom"])
    alertes = inference.alertes(colonnes, lignes, delai)
    for c in colonnes:
        c["alertes"] = alertes.get(c["nom"], [])
    profil["lignes_en_double"] = inference.lignes_en_double(con, colonnes, delai)
    sensibles = contrats.sensibles_du_depot(profil, ancien)
    admises = [c for c in colonnes if c["nom"] not in sensibles]
    roles = {c["nom"]: contrats.role_propose(c, lignes) for c in admises}
    profil["dependances"] = inference.dependances(con, admises, roles, lignes, delai)
    profil["derivees"] = inference.derivees(con, admises, delai)
    if delai.partielle:
        profil["inference_partielle"] = True


def _profil_colonne(con: duckdb.DuckDBPyConnection, nom: str, type_: str) -> dict:
    c = _guillemets(nom)
    moyenne_sql = f"avg(CAST({c} AS DOUBLE))" if type_ == "nombre" else "NULL"
    ligne = con.execute(
        f"SELECT count(*) - count({c}), count(DISTINCT {c}), min({c}), max({c}), {moyenne_sql} "
        "FROM t"
    ).fetchone()
    manquants, distincts, minimum, maximum, moyenne = ligne or (0, 0, None, None, None)
    colonne: dict[str, Any] = {
        "nom": nom,
        "type": type_,
        "manquants": manquants,
        "distincts": distincts,
        "type_semantique": None,  # spec 39 : posés par `_inferer`
        "alertes": [],
    }
    if type_ == "nombre":
        colonne["min"] = _nombre(minimum)
        colonne["max"] = _nombre(maximum)
        colonne["moyenne"] = None if moyenne is None else _nombre(float(f"{moyenne:.4g}"))
        # Spec 05 : rempli au dépôt par le graphe `projet` quand un classifieur est branché.
        colonne["polarite"] = None
        colonne["polarite_a_confirmer"] = False
    elif type_ == "date":
        colonne["min"] = _iso(minimum)
        colonne["max"] = _iso(maximum)
        colonne["grain_temps"] = _grain_temps(con, c)
    elif type_ == "texte":
        colonne["exemples"] = _exemples(con, c)
    return colonne


def _grain_temps(con: duckdb.DuckDBPyConnection, c: str) -> str | None:
    """Spec 25 : le plus gros grain dont chaque valeur distincte ouvre sa période ; `None` pour une
    colonne sans date, ou dont une valeur porte une heure (aucune période ne l'ouvre). `c` est le
    nom déjà guillemeté."""
    ligne = con.execute(
        "WITH v AS (SELECT DISTINCT CAST(" + c + " AS TIMESTAMP) AS ts FROM t "
        "WHERE " + c + " IS NOT NULL) "
        "SELECT count(*), bool_and(ts = date_trunc('day', ts)), "
        "bool_and(ts = date_trunc('year', ts)), "
        "bool_and(ts = date_trunc('quarter', ts)), bool_and(ts = date_trunc('month', ts)), "
        "bool_and(ts = date_trunc('week', ts)) FROM v"
    ).fetchone()
    if not ligne or not ligne[0] or not ligne[1]:
        return None
    for grain, ouvre in zip(("annee", "trimestre", "mois", "semaine"), ligne[2:], strict=True):
        if ouvre:
            return grain
    return "jour"


def _exemples(con: duckdb.DuckDBPyConnection, c: str) -> list[str]:
    """Les valeurs les plus fréquentes, chacune coupée."""
    lignes = con.execute(
        f"SELECT CAST({c} AS VARCHAR) AS v, count(*) AS n FROM t WHERE {c} IS NOT NULL "
        f"GROUP BY v ORDER BY n DESC, v LIMIT {NB_EXEMPLES}"
    ).fetchall()
    return [v[:LONGUEUR_EXEMPLE] for v, _ in lignes]
