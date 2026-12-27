"""Sources Excel (`.xlsx`) et Parquet (`.parquet`), converties en CSV au dépôt (spec 21).

`vers_csv` rend le CSV normalisé (UTF-8, virgule, point décimal, dates ISO) que `projets`
range ensuite comme un CSV déposé. Le fichier déposé est une donnée hostile possible :
garde-fous avant toute lecture, messages fixes (jamais le texte d'une exception, qui citerait
un chemin du disque), fichiers temporaires dans un dossier supprimé même après une erreur.

Excel : `openpyxl` en lecture seule, valeurs calculées, liens externes ignorés, macros non
gardées. Sans `lxml` ni `defusedxml` installés, openpyxl lit le XML par la bibliothèque
standard (expat), qui ne résout pas les entités externes ; un membre XML qui déclare un
`DOCTYPE` ou une entité est de plus refusé avant la lecture.

Parquet : DuckDB (`read_parquet`, extension liée au paquet) dans une connexion à part,
limitée au dossier temporaire, sans chargement ni installation d'extension, fermée ensuite.
"""

import csv
import io
import re
import tempfile
import warnings
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import openpyxl

from constat import config
from constat.projets import ErreurProjet

MO = 1024 * 1024
FACTEUR_DECOMPRESSION = 20  # archive `.xlsx` : taille décompressée au plus, en `MAX_SOURCE_MO`
FACTEUR_CSV = 10  # CSV obtenu d'une conversion : taille au plus, en `MAX_SOURCE_MO`
ENTETE_OLE = bytes.fromhex("D0CF11E0A1B11AE1")
MARQUES_CHIFFREMENT = tuple(
    nom.encode("utf-16-le") for nom in ("EncryptionInfo", "EncryptedPackage")
)
BORD_BLOC = 32  # octets relus d'un bloc à l'autre, plus longs que toute marque cherchée
MARQUES_DTD = tuple(
    marque.encode(codage)
    for marque in ("<!DOCTYPE", "<!ENTITY")
    for codage in ("utf-8", "utf-16-le", "utf-16-be")
)
RE_FUSION = re.compile(rb"<(?:\w+:)?mergeCell[\s/>]")
RE_FORMULE = re.compile(rb"<(?:\w+:)?f[\s/>]")
TYPES_IMBRIQUES = re.compile(r"^(?:STRUCT|MAP|UNION)\b|\]$")

ILLISIBLE_XLSX = (
    "Fichier illisible comme classeur Excel (.xlsx) : ouvre-le dans Excel et réenregistre-le, "
    "ou dépose la feuille en .csv."
)
DTD_XLSX = (
    "Classeur refusé : un de ses fichiers internes déclare un DOCTYPE (souvent une image SVG "
    "insérée). Enregistre la feuille en .csv."
)
ILLISIBLE_PARQUET = "Fichier illisible comme fichier Parquet."
CORRECTIF_VOLUME = "filtre ou agrège avant de déposer"


def vers_csv(nom_fichier: str, contenu: bytes, feuille: str | None = None) -> dict:
    """`{csv, origine, avertissements}`, ou `{etat: "feuille_a_choisir", feuilles}` pour un
    classeur à plusieurs feuilles sans `feuille`. Lève `ErreurProjet` sur un refus."""
    extension = Path(nom_fichier).suffix.lower()
    if extension == ".xlsx":
        return _excel(contenu, feuille)
    if extension == ".parquet":
        return _parquet(contenu)
    raise ErreurProjet("Format non pris en charge : dépose un fichier .xlsx ou .parquet.")


# --- Excel --------------------------------------------------------------------------------------


def _verifier_archive(contenu: bytes) -> None:
    """Garde-fous avant openpyxl : conteneur OLE (chiffré ou `.xls`), index ZIP, DTD."""
    if contenu.startswith(ENTETE_OLE):
        if any(marque in contenu for marque in MARQUES_CHIFFREMENT):
            raise ErreurProjet(
                "Classeur protégé par mot de passe : retire le mot de passe dans Excel, "
                "puis dépose-le de nouveau."
            )
        raise ErreurProjet("Classeur au format Excel 97-2003 : enregistre en .xlsx ou .csv.")
    try:
        with zipfile.ZipFile(io.BytesIO(contenu)) as archive:
            membres = archive.infolist()
            # Taille lue dans l'index, sans rien décompresser. zipfile n'en rend jamais plus
            # que la taille déclarée, et vérifie le CRC.
            plafond = config.MAX_SOURCE_MO * FACTEUR_DECOMPRESSION
            if sum(m.file_size for m in membres) > plafond * MO:
                raise ErreurProjet(
                    f"Classeur trop gros une fois décompressé : {plafond} Mo au plus "
                    f"({CORRECTIF_VOLUME})."
                )
            for membre in membres:
                if membre.flag_bits & 0x1:
                    raise ErreurProjet(ILLISIBLE_XLSX)
                # Tous les membres, quelle que soit leur extension : ce sont les relations du
                # classeur, pas les noms, qui disent à openpyxl quoi lire comme du XML.
                with archive.open(membre) as flux:
                    if _declare_dtd(flux):
                        raise ErreurProjet(DTD_XLSX)
    except ErreurProjet:
        raise
    except Exception:
        raise ErreurProjet(ILLISIBLE_XLSX) from None


def _declare_dtd(flux: Any) -> bool:
    """Vrai si le membre déclare un `DOCTYPE` ou une entité. Lu en entier, par blocs : un long
    commentaire avant le `DOCTYPE` ne le cache pas."""
    reste = b""
    while bloc := flux.read(MO):
        haut = (reste + bloc).upper()  # ASCII seulement : vaut aussi pour l'UTF-16
        if any(marque in haut for marque in MARQUES_DTD):
            return True
        reste = haut[-BORD_BLOC:]  # une marque coupée par le bord du bloc n'est pas perdue
    return False


def _excel(contenu: bytes, feuille: str | None) -> dict:
    _verifier_archive(contenu)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return _lire_classeur(contenu, feuille)
    except ErreurProjet:
        raise
    except Exception:
        # Lecture paresseuse : une archive incomplète échoue aussi pendant le parcours.
        raise ErreurProjet(ILLISIBLE_XLSX) from None


def _ouvrir(contenu: bytes, data_only: bool) -> Any:
    return openpyxl.load_workbook(
        io.BytesIO(contenu), read_only=True, data_only=data_only, keep_links=False, keep_vba=False
    )


def _lire_classeur(contenu: bytes, feuille: str | None) -> dict:
    classeur = _ouvrir(contenu, data_only=True)
    try:
        visibles = [ws for ws in classeur.worksheets if ws.sheet_state == "visible"]
        if len(visibles) > config.MAX_FEUILLES_CLASSEUR:
            # Chaque feuille est lue en entier pour la liste, et plusieurs peuvent citer le même
            # fichier interne : leur nombre borne le temps de lecture.
            raise ErreurProjet(
                f"Trop de feuilles : {len(visibles)}, {config.MAX_FEUILLES_CLASSEUR} au plus "
                "(enregistre les feuilles utiles dans un autre classeur)."
            )
        if feuille is None:
            # Mesurées sans garder les lignes : la mémoire ne grandit pas avec le nombre de
            # feuilles.
            mesures = [(ws, _lire(ws, garder=False)) for ws in visibles]
            remplies = [(ws, mesure) for ws, mesure in mesures if mesure.nombre]
            if not remplies:
                raise ErreurProjet("Le classeur ne contient aucune feuille remplie.")
            if len(remplies) > 1:
                return {
                    "etat": "feuille_a_choisir",
                    "feuilles": [
                        {"nom": ws.title, "lignes": mesure.nombre - 1, "colonnes": mesure.largeur}
                        for ws, mesure in remplies
                    ],
                }
            choisie = remplies[0][0]
        else:
            choisie = next((ws for ws in visibles if ws.title == feuille), None)
            if choisie is None:
                raise ErreurProjet(f"Feuille inconnue, masquée ou vide : {feuille!r}.")
        return _convertir_feuille(contenu, choisie)
    finally:
        classeur.close()


def _convertir_feuille(contenu: bytes, ws: Any) -> dict:
    fusions, avec_formules = _scruter_feuille(contenu, getattr(ws, "_worksheet_path", ""))
    formules_ws = None
    classeur_formules = None
    if avec_formules:
        # Une formule sans valeur gardée et une cellule vide se lisent toutes deux `None` :
        # seule une seconde lecture (formules) les distingue.
        classeur_formules = _ouvrir(contenu, data_only=False)
        formules_ws = classeur_formules[ws.title]
    try:
        lecture = _lire(ws, formules_ws)
    finally:
        if classeur_formules is not None:
            classeur_formules.close()
    lignes, largeur = lecture.lignes, lecture.largeur
    vides, formules = lecture.vides, lecture.formules
    if not lignes:
        raise ErreurProjet(f"Feuille inconnue, masquée ou vide : {ws.title!r}.")
    for ligne in lignes:
        ligne.extend([None] * (largeur - len(ligne)))
    en_tetes = _en_tetes(lignes[0])
    donnees = lignes[1:]
    dates_seules = [
        all(
            not isinstance(v, datetime) or v.time() == time(0)
            for v in (ligne[i] for ligne in donnees)
        )
        for i in range(largeur)
    ]
    sortie = io.StringIO(newline="")
    ecrivain = csv.writer(sortie, lineterminator="\n")
    ecrivain.writerow(en_tetes)
    # Un texte partagé, écrit une fois dans l'archive et cité par des millions de cellules, ne
    # pèse rien dans le classeur : le plafond porte sur le CSV, pendant qu'il s'écrit.
    plafond = config.MAX_SOURCE_MO * FACTEUR_CSV
    for ligne in donnees:
        ecrivain.writerow(_cellule(v, dates_seules[i]) for i, v in enumerate(ligne))
        if sortie.tell() > plafond * MO:
            raise ErreurProjet(
                f"Feuille trop grosse une fois convertie : {plafond} Mo au plus "
                f"({CORRECTIF_VOLUME})."
            )
    avertissements = []
    if formules:
        avertissements.append(
            f"{formules} formule(s) sans valeur gardée : cellules laissées vides "
            "(ouvre et enregistre le classeur dans Excel pour les calculer)."
        )
    if fusions:
        avertissements.append(
            f"{fusions} plage(s) de cellules fusionnées : seule la première cellule porte la valeur."
        )
    if vides:
        avertissements.append(f"{vides} ligne(s) vide(s) sautée(s).")
    return {
        "csv": sortie.getvalue().encode("utf-8"),
        "origine": {"format": "xlsx", "feuille": ws.title},
        "avertissements": avertissements,
    }


def _scruter_feuille(contenu: bytes, chemin: str) -> tuple[int, bool]:
    """Plages fusionnées (compte) et présence de formules, lues dans le XML de la feuille
    (une feuille en lecture seule d'openpyxl n'expose pas ses fusions)."""
    fusions = 0
    formules = False
    with zipfile.ZipFile(io.BytesIO(contenu)) as archive, archive.open(chemin) as flux:
        reste = b""
        while bloc := flux.read(MO):
            texte = reste + bloc
            # Le bord du bloc est relu au tour suivant : une balise coupée n'est pas perdue.
            coupe = max(len(texte) - 32, 0)
            fusions += sum(1 for m in RE_FUSION.finditer(texte) if m.start() < coupe)
            formules = formules or RE_FORMULE.search(texte) is not None
            reste = texte[coupe:]
        fusions += len(RE_FUSION.findall(reste))
    return fusions, formules


@dataclass
class _Lecture:
    """Ce qu'une feuille contient. `lignes` reste vide si la lecture ne garde rien."""

    lignes: list[list[Any]] = field(default_factory=list)
    nombre: int = 0  # lignes non vides, en-tête comprise
    largeur: int = 0
    vides: int = 0  # lignes vides sautées entre deux lignes non vides
    formules: int = 0  # formules sans valeur gardée


def _lire(ws: Any, formules_ws: Any = None, garder: bool = True) -> _Lecture:
    """Lit les lignes non vides (fin de ligne vide retirée, erreurs vidées). Les plafonds de
    lignes, de colonnes et de cellules arrêtent la lecture dès qu'ils sont passés."""
    lecture = _Lecture()
    en_attente = cellules = 0
    limite = config.MAX_LIGNES_CLASSEUR + 1  # l'en-tête en plus
    # La plage `<dimension>` est déclarée par le fichier : périmée, elle tronque la feuille sans
    # le dire ; gonflée, elle fait lire des millions de cellules vides. Elle est ignorée, la
    # largeur d'une ligne est celle de sa dernière cellule.
    for feuille in (ws, formules_ws):
        if feuille is not None:
            feuille.reset_dimensions()
    rangees = ws.iter_rows()
    paires = (
        zip(rangees, formules_ws.iter_rows(), strict=False)
        if formules_ws is not None
        else ((r, None) for r in rangees)
    )
    for rangee, rangee_formules in paires:
        # Cellules lues, vides comprises : c'est le travail fait, pas seulement ce qui est gardé.
        # Une ligne vide compte pour une : un numéro de ligne énorme (`<row r="4000000000">`)
        # fait rendre à openpyxl autant de lignes vides qu'il en manque avant elle.
        cellules += max(len(rangee), 1)
        if cellules > config.MAX_CELLULES_CLASSEUR:
            raise ErreurProjet(
                f"Feuille trop grosse : {config.MAX_CELLULES_CLASSEUR} cellules au plus "
                f"({CORRECTIF_VOLUME})."
            )
        if rangee_formules is not None:
            # Sur la cellule brute : une formule dont la valeur gardée est une erreur a une valeur.
            lecture.formules += sum(
                1
                for c, f in zip(rangee, rangee_formules, strict=False)
                if c.value is None and f.data_type == "f"
            )
        valeurs = [None if c.data_type == "e" or c.value == "" else c.value for c in rangee]
        while valeurs and valeurs[-1] is None:
            valeurs.pop()
        if not valeurs:
            if lecture.nombre:
                en_attente += 1
            continue
        lecture.vides += en_attente
        en_attente = 0
        lecture.nombre += 1
        lecture.largeur = max(lecture.largeur, len(valeurs))
        if lecture.largeur > config.MAX_COLONNES:
            raise ErreurProjet(
                f"Trop de colonnes : {lecture.largeur}, {config.MAX_COLONNES} au plus."
            )
        if lecture.nombre > limite:
            raise ErreurProjet(
                f"Feuille trop longue : {config.MAX_LIGNES_CLASSEUR} lignes au plus "
                f"({CORRECTIF_VOLUME})."
            )
        if garder:
            lecture.lignes.append(valeurs)
    return lecture


def _en_tetes(ligne: list[Any]) -> list[str]:
    """Cellule vide : `colonne_<n>`. Doublon (sans tenir compte de la casse, comme DuckDB) :
    suffixe `_2`, `_3`."""
    noms: list[str] = []
    pris: set[str] = set()
    for n, valeur in enumerate(ligne, start=1):
        base = _cellule(valeur, True).strip() or f"colonne_{n}"
        nom, suffixe = base, 2
        while nom.lower() in pris:
            nom, suffixe = f"{base}_{suffixe}", suffixe + 1
        pris.add(nom.lower())
        noms.append(nom)
    return noms


def _cellule(valeur: Any, date_seule: bool) -> str:
    if valeur is None:
        return ""
    if isinstance(valeur, bool):
        return "true" if valeur else "false"
    if isinstance(valeur, int):
        return str(valeur)
    if isinstance(valeur, float):
        if valeur != valeur or valeur in (float("inf"), float("-inf")):
            return ""
        if valeur.is_integer() and abs(valeur) < 1e15:
            return str(int(valeur))
        return format(Decimal(repr(valeur)), "f")  # écriture complète, sans exposant
    if isinstance(valeur, datetime):
        return valeur.date().isoformat() if date_seule else valeur.isoformat(sep=" ")
    if isinstance(valeur, date | time):
        return valeur.isoformat()
    if isinstance(valeur, timedelta):
        return str(valeur)
    return str(valeur)


# --- Parquet ------------------------------------------------------------------------------------


def _parquet(contenu: bytes) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "source.parquet"
        sortie = Path(tmp) / "sortie.csv"
        source.write_bytes(contenu)
        plafond = config.MAX_SOURCE_MO * FACTEUR_CSV
        trop_gros = (
            f"Fichier Parquet trop gros une fois converti : {plafond} Mo au plus "
            f"({CORRECTIF_VOLUME})."
        )
        con = duckdb.connect(":memory:")
        try:
            _verrouiller(con, tmp)
            lecture = f"read_parquet({_litteral(str(source))})"
            colonnes = con.execute(f"DESCRIBE SELECT * FROM {lecture}").fetchall()
            plates = [str(c[0]) for c in colonnes if not TYPES_IMBRIQUES.search(str(c[1]))]
            retirees = [str(c[0]) for c in colonnes if TYPES_IMBRIQUES.search(str(c[1]))]
            if not plates:
                raise ErreurProjet(
                    "Aucune colonne simple dans ce fichier Parquet : les colonnes imbriquées "
                    "(STRUCT, LIST, MAP) ne sont pas importées."
                )
            if len(plates) > config.MAX_COLONNES:
                raise ErreurProjet(
                    f"Trop de colonnes : {len(plates)}, {config.MAX_COLONNES} au plus."
                )
            compte = con.execute(f"SELECT count(*) FROM {lecture}").fetchone()
            if compte and compte[0] > config.MAX_LIGNES_PARQUET:
                raise ErreurProjet(
                    f"Fichier Parquet trop long : {config.MAX_LIGNES_PARQUET} lignes au plus "
                    f"({CORRECTIF_VOLUME})."
                )
            selection = ", ".join(_guillemets(c) for c in plates)
            # Taille du texte mesurée avant d'écrire : un petit fichier très compressé ne
            # remplit pas le disque avant d'être refusé.
            mesure = " + ".join(
                f"coalesce(sum(strlen(CAST({_guillemets(c)} AS VARCHAR))), 0)" for c in plates
            )
            taille = con.execute(f"SELECT {mesure} FROM {lecture}").fetchone()
            if taille and taille[0] > plafond * MO:
                raise ErreurProjet(trop_gros)
            con.execute(
                f"COPY (SELECT {selection} FROM {lecture}) TO {_litteral(str(sortie))} "
                "(FORMAT csv, HEADER true, DELIMITER ',')"
            )
        except duckdb.Error:
            raise ErreurProjet(ILLISIBLE_PARQUET) from None
        finally:
            con.close()
        if sortie.stat().st_size > plafond * MO:  # guillemets et séparateurs en plus
            raise ErreurProjet(trop_gros)
        avertissements = (
            [f"Colonnes imbriquées retirées : {', '.join(retirees)}."] if retirees else []
        )
        return {
            "csv": sortie.read_bytes(),
            "origine": {"format": "parquet", "feuille": None},
            "avertissements": avertissements,
        }


def _verrouiller(con: duckdb.DuckDBPyConnection, dossier: str) -> None:
    """Comme `requetes._verrouiller`, mais les fichiers du seul dossier temporaire restent
    lisibles (et inscriptibles, pour le CSV). Le verrou de la configuration vient en dernier."""
    con.execute("SET autoload_known_extensions = false")
    con.execute("SET autoinstall_known_extensions = false")
    con.execute("SET allow_community_extensions = false")  # spec 22
    con.execute(f"SET memory_limit = '{int(config.MEMOIRE_REQUETE_MO)}MB'")
    con.execute(f"SET threads = {int(config.THREADS_REQUETE)}")
    con.execute("SET temp_directory = ''")
    con.execute(f"SET allowed_directories = [{_litteral(str(dossier) + '/')}]")
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")


def _litteral(texte: str) -> str:
    return "'" + texte.replace("'", "''") + "'"


def _guillemets(nom: str) -> str:
    return '"' + nom.replace('"', '""') + '"'
