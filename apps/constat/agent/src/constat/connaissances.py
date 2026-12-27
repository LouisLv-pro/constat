"""Base de connaissances du projet (spec 17) : documents déposés, en-tête OKF (décision 0005).

Un document déposé (`.md`, `.txt`, `.pdf`, `.pptx`, `.docx`) est gardé tel quel dans
`connaissances/originaux/<id>.<ext>` ; son texte extrait est écrit dans `connaissances/<id>.md`,
précédé d'un en-tête OKF (YAML entre deux lignes `---`). Le code extrait le texte : aucun modèle.

Le texte d'un document est une donnée : il n'entre dans le contexte que par le middleware
`ChoixDocuments` (mention `@id` ou Jev), jamais dans le prompt système.
"""

import contextlib
import functools
import io
import json
import math
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pypdf
import yaml

from constat import config, valeurs
from constat.projets import (
    ErreurProjet,
    ecrire,
    id_depuis_nom,
    profils_des_sources,
    projet_existant,
    sous,
)

DOSSIER = "connaissances"
ORIGINAUX = "originaux"
FORMATS = ("md", "txt", "pdf", "pptx", "docx")
RE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,59}")
STATUTS = ("draft", "stable", "deprecated")
TYPE_ANCIEN_SUPPORT = "Ancien support"
TYPE_DOCUMENT = "Document"
LONGUEUR_TITRE = 120
LONGUEUR_DESCRIPTION = 300
MAX_ETIQUETTES = 10
# Trois documents au plus chargés par mention dans un même message.
MAX_MENTIONS = 3
# Une archive décompressée ne dépasse pas `MAX_DOCUMENT_KO` fois ce facteur.
FACTEUR_DECOMPRESSION = 20
# Taille lue au plus pour l'en-tête d'un document (`lister`) : le plan (`MAX_DIAPOSITIVES`
# titres de `LONGUEUR_TITRE` caractères) y tient largement.
MAX_ENTETE_OCTETS = 1024 * 1024
LONGUEUR_ETIQUETTE = 40
# Nom du fichier déposé, gardé dans l'en-tête (`fichier`) pour reconnaître « le même nom ».
LONGUEUR_NOM_FICHIER = 255
RE_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
# Spec 22 (OKF v0.2, §5) : auteur humain d'un document déposé.
AUTEUR = "human:utilisateur"
RE_ENTETE = re.compile(r"\A---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", re.DOTALL | re.MULTILINE)
RE_DIAPOSITIVE = re.compile(r"^## Diapositive \d+ : (.*)$", re.MULTILINE)
RE_MENTION = re.compile(r"(?<![\w@])@([A-Za-z0-9][A-Za-z0-9-]*)")
RE_BLANCS = re.compile(r"\s+")
# Spec 35 : passages. `<id>.passages.json` à côté de `<id>.md`.
SUFFIXE_PASSAGES = ".passages.json"
LONGUEUR_SECTION = 120
# Des passages voisins d'une même section, dont l'un fait moins que cela, sont réunis.
MIN_PASSAGE = 300
RE_TITRE = re.compile(r"^#{1,6}[ \t]+(\S.*?)[ \t]*$", re.MULTILINE)
RE_TITRE_DIAPOSITIVE = re.compile(r"^Diapositive \d+ : ")
RE_PARAGRAPHE = re.compile(r"(?:^[ \t]*\S[^\n]*(?:\n|\Z))+", re.MULTILINE)
RE_PHRASE = re.compile(r"\S.*?(?:[.!?…](?=\s|\Z)|\Z)", re.DOTALL)
# BM25 (Robertson et Zaragoza) : valeurs usuelles.
BM25_K1 = 1.2
BM25_B = 0.75

NS_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
NS_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
NS_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
NS_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
NS_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"


# --- Extraction du texte ------------------------------------------------------------------------


def _limite_octets() -> int:
    return config.MAX_DOCUMENT_KO * 1024


def _texte_brut(contenu: bytes) -> str:
    try:
        return contenu.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ErreurProjet("Fichier refusé : le texte n'est pas en UTF-8.") from None


def _texte_pdf(contenu: bytes) -> str:
    plafond = config.MAX_TEXTE_DOCUMENT
    try:
        lecteur = pypdf.PdfReader(io.BytesIO(contenu))
        if lecteur.is_encrypted:
            raise ErreurProjet("PDF refusé : il est protégé par un mot de passe.")
        pages: list[str] = []
        taille = 0
        for rang, page in enumerate(lecteur.pages):
            if rang >= config.MAX_PAGES_DOCUMENT or taille >= plafond:
                break
            texte = page.extract_text() or ""
            pages.append(texte)
            taille += len(texte)
    except ErreurProjet:
        raise
    except Exception:
        # PDF corrompu ou hors norme : pypdf lève des erreurs de types variés.
        raise ErreurProjet("PDF illisible : le fichier est corrompu ou hors norme.") from None
    texte = "\n\n".join(p.strip() for p in pages if p.strip())
    if not texte.strip():
        raise ErreurProjet("PDF sans texte : numérisation ? Seul le texte d'un PDF est lu.")
    return texte


def _archive(contenu: bytes, extension: str) -> zipfile.ZipFile:
    """L'archive d'un `.pptx` ou d'un `.docx`, refusée si elle dépasse son plafond décompressée
    (taille déclarée ; la lecture de chaque partie est aussi plafonnée)."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(contenu))
        total = sum(info.file_size for info in archive.infolist())
    except (zipfile.BadZipFile, OSError, ValueError):
        raise ErreurProjet(f"Fichier illisible : archive .{extension} attendue.") from None
    if total > _limite_octets() * FACTEUR_DECOMPRESSION:
        raise ErreurProjet(
            f"Fichier refusé : archive trop grosse une fois décompressée ({total // 1024} Ko)."
        )
    return archive


def _xml(archive: zipfile.ZipFile, nom: str, extension: str) -> ET.Element:
    """Une partie XML de l'archive. Une déclaration `<!DOCTYPE` ou `<!ENTITY` est refusée :
    aucune entité n'est développée."""
    plafond = _limite_octets() * FACTEUR_DECOMPRESSION
    try:
        with archive.open(nom) as partie:
            donnees = partie.read(plafond + 1)
    except KeyError:
        raise ErreurProjet(f"Fichier illisible : partie {nom} absente du .{extension}.") from None
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, EOFError, zlib.error):
        raise ErreurProjet(f"Fichier illisible : archive .{extension} corrompue.") from None
    if len(donnees) > plafond:
        raise ErreurProjet("Fichier refusé : archive trop grosse une fois décompressée.")
    # Octets nuls retirés : la déclaration est aussi repérée dans un XML en UTF-16.
    majuscules = donnees.replace(b"\x00", b"").upper()
    if b"<!DOCTYPE" in majuscules or b"<!ENTITY" in majuscules:
        raise ErreurProjet("Fichier refusé : XML avec une déclaration DOCTYPE ou ENTITY.")
    try:
        return ET.fromstring(donnees)
    except ET.ParseError:
        raise ErreurProjet(f"Fichier illisible : XML invalide dans le .{extension}.") from None


def _une_ligne(texte: str) -> str:
    return RE_BLANCS.sub(" ", texte).strip()


def _texte_docx(contenu: bytes) -> str:
    racine = _xml(_archive(contenu, "docx"), "word/document.xml", "docx")
    paragraphes = []
    for paragraphe in racine.iter(f"{NS_W}p"):
        morceaux = []
        for element in paragraphe.iter():
            if element.tag == f"{NS_W}t" and element.text:
                morceaux.append(element.text)
            elif element.tag in (f"{NS_W}tab", f"{NS_W}br"):
                morceaux.append(" ")
        ligne = _une_ligne("".join(morceaux))
        if ligne:
            paragraphes.append(ligne)
    return "\n\n".join(paragraphes)


def _diapositives(archive: zipfile.ZipFile) -> list[str]:
    """Chemins des diapositives dans l'ordre de la présentation (liste `sldIdLst`), ou, à
    défaut, dans l'ordre de leur numéro. Chaque chemin une seule fois, `MAX_DIAPOSITIVES` au
    plus."""
    return list(dict.fromkeys(_chemins_diapositives(archive)))[: config.MAX_DIAPOSITIVES]


def _chemins_diapositives(archive: zipfile.ZipFile) -> list[str]:
    noms = set(archive.namelist())
    with contextlib.suppress(ErreurProjet):
        presentation = _xml(archive, "ppt/presentation.xml", "pptx")
        liens = _xml(archive, "ppt/_rels/presentation.xml.rels", "pptx")
        cibles = {
            lien.get("Id"): lien.get("Target", "") for lien in liens.iter(f"{NS_REL}Relationship")
        }
        ordre = []
        for diapositive in presentation.iter(f"{NS_P}sldId"):
            cible = cibles.get(diapositive.get(f"{NS_R}id"), "")
            # Cible relative à `ppt/`, ou absolue depuis la racine de l'archive.
            chemin = cible.lstrip("/") if cible.startswith("/") else "ppt/" + cible
            chemin = chemin.replace("/./", "/")
            if chemin in noms:
                ordre.append(chemin)
        if ordre:
            return ordre

    def numero(nom: str) -> int:
        trouve = re.search(r"(\d+)\.xml$", nom)
        return int(trouve[1]) if trouve else 0

    return sorted((n for n in noms if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=numero)


def _paragraphes(element: ET.Element) -> list[str]:
    lignes = []
    for paragraphe in element.iter(f"{NS_A}p"):
        ligne = _une_ligne("".join(t.text or "" for t in paragraphe.iter(f"{NS_A}t")))
        if ligne:
            lignes.append(ligne)
    return lignes


def _est_titre(forme: ET.Element) -> bool:
    return any(ph.get("type") in ("title", "ctrTitle") for ph in forme.iter(f"{NS_P}ph"))


def _texte_pptx(contenu: bytes) -> str:
    """Le texte rangé par diapositive : `## Diapositive N : <titre>`, puis ses textes en liste."""
    archive = _archive(contenu, "pptx")
    chemins = _diapositives(archive)
    if not chemins:
        raise ErreurProjet("Fichier illisible : aucune diapositive dans le .pptx.")
    blocs = []
    taille = 0
    for rang, chemin in enumerate(chemins, start=1):
        if taille >= config.MAX_TEXTE_DOCUMENT:
            break
        diapositive = _xml(archive, chemin, "pptx")
        titres: list[str] = []
        textes: list[str] = []
        for forme in diapositive.iter(f"{NS_P}sp"):
            (titres if _est_titre(forme) else textes).extend(_paragraphes(forme))
        # Tableaux et groupes hors `p:sp` : leurs paragraphes comptent comme textes.
        for cadre in diapositive.iter(f"{NS_P}graphicFrame"):
            textes.extend(_paragraphes(cadre))
        titre = " ".join(titres) or "sans titre"
        bloc = "\n".join([f"## Diapositive {rang} : {titre}", *(f"- {t}" for t in textes)])
        blocs.append(bloc)
        taille += len(bloc) + 2
    return "\n\n".join(blocs)


def extraire_texte(nom_fichier: str, contenu: bytes) -> str:
    """Le texte d'un fichier déposé, coupé à `MAX_TEXTE_DOCUMENT`. Refus : `ErreurProjet`."""
    extension = Path(str(nom_fichier)).suffix.lower().lstrip(".")
    if extension in ("md", "txt"):
        texte = _texte_brut(contenu)
    elif extension == "pdf":
        texte = _texte_pdf(contenu)
    elif extension == "docx":
        texte = _texte_docx(contenu)
    elif extension == "pptx":
        texte = _texte_pptx(contenu)
    else:
        raise ErreurProjet("Format refusé : .md, .txt, .pdf, .pptx ou .docx attendu.")
    return texte[: config.MAX_TEXTE_DOCUMENT]


# --- En-tête OKF --------------------------------------------------------------------------------


def _yaml_entete(texte: str) -> dict[str, Any] | None:
    try:
        entete = yaml.safe_load(texte)
    except (yaml.YAMLError, ValueError, RecursionError):
        # `ValueError` : une date de forme valide mais impossible (`2026-02-30`) ;
        # `RecursionError` : un en-tête trop imbriqué (`[[[[…`).
        return None
    if not isinstance(entete, dict):
        return None
    return {str(cle): valeur for cle, valeur in entete.items()}


def lire_entete(texte: str) -> tuple[dict[str, Any], str] | None:
    """`(en-tête, corps)` ; sans en-tête, `({}, texte)`. `None` si un en-tête est présent mais
    ne se lit pas (YAML faux, date impossible, imbrication trop profonde, pas un dictionnaire)."""
    trouve = RE_ENTETE.match(texte)
    if trouve is None:
        return {}, texte
    entete = _yaml_entete(trouve[1])
    if entete is None:
        return None
    return entete, texte[trouve.end() :]


def separer_entete(texte: str) -> tuple[dict[str, Any], str]:
    """`(en-tête, corps)`. Un en-tête absent ou illisible vaut `{}`, le texte entier est le corps."""
    return lire_entete(texte) or ({}, texte)


def _est_separateur(ligne: bytes) -> bool:
    return ligne.rstrip(b"\r\n").rstrip(b" \t") == b"---"


def _lire_entete(chemin: Path) -> dict[str, Any]:
    """L'en-tête seul, lu ligne à ligne depuis le début du fichier, jamais le corps : au plus
    `MAX_ENTETE_OCTETS`. Au-delà, ou absent ou illisible : `{}`."""
    lignes: list[bytes] = []
    lu = 0
    with chemin.open("rb") as fichier:
        if not _est_separateur(fichier.readline(MAX_ENTETE_OCTETS)):
            return {}
        while lu <= MAX_ENTETE_OCTETS:
            ligne = fichier.readline(MAX_ENTETE_OCTETS - lu + 1)
            if not ligne:
                return {}
            if _est_separateur(ligne):
                break
            lignes.append(ligne)
            lu += len(ligne)
        else:
            return {}
    try:
        texte = b"".join(lignes).decode("utf-8")
    except UnicodeDecodeError:
        return {}
    return _yaml_entete(texte) or {}


def _forme_okf(entete: dict[str, Any]) -> dict[str, Any]:
    """Spec 22 (OKF v0.2, §5 et §7) : l'en-tête dans la forme écrite. `generated.by` ancien
    (`utilisateur`) devient `human:utilisateur` ; `generated.at` et `stale_after` lisibles sont
    écrits en date-heure à décalage. Appliqué à chaque écriture, jamais à la lecture : un
    document déjà déposé garde son en-tête jusqu'à sa prochaine modification."""
    entete = dict(entete)
    genere = entete.get("generated")
    if isinstance(genere, dict):
        genere = dict(genere)
        if genere.get("by") == "utilisateur":
            genere["by"] = AUTEUR
        if (moment := _date_heure(genere.get("at"))) is not None:
            genere["at"] = moment.isoformat()
        entete["generated"] = genere
    if (peremption := _date_heure(entete.get("stale_after"))) is not None:
        entete["stale_after"] = peremption.isoformat()
    return entete


def _ecrire_md(chemin: Path, entete: dict[str, Any], corps: str) -> None:
    yaml_texte = yaml.safe_dump(
        _forme_okf(entete),
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=10**6,
    )
    ecrire(chemin, f"---\n{yaml_texte}---\n{corps.strip()}\n".encode())


def _date_heure(valeur: Any) -> datetime | None:
    """Spec 22 : une date-heure en UTC, sinon `None`. Une date seule (`AAAA-MM-JJ`) vaut le
    début du jour en UTC ; une date-heure sans décalage est lue en UTC."""
    if isinstance(valeur, datetime):
        moment = valeur
    elif isinstance(valeur, date):
        moment = datetime(valeur.year, valeur.month, valeur.day)
    elif (
        isinstance(valeur, str)
        and RE_DATE.match(texte := valeur.strip())
        and (len(texte) == 10 or texte[10] == "T")
    ):
        try:
            moment = datetime.fromisoformat(texte)
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    try:
        return moment.astimezone(UTC)
    except OverflowError:  # `9999-12-31T23:00:00-05:00` : hors des dates représentables
        return None


def _date(valeur: Any) -> str | None:
    """Le jour (`AAAA-MM-JJ`, en UTC) d'une date ou d'une date-heure valide, sinon `None` : la
    forme que l'interface saisit et que la fiche rend."""
    moment = _date_heure(valeur)
    return None if moment is None else moment.date().isoformat()


def _textes(valeur: Any) -> list[str]:
    if not isinstance(valeur, list):
        return []
    return [v.strip() for v in valeur if isinstance(v, str) and v.strip()]


# --- Chemins ------------------------------------------------------------------------------------


def _dossier(racine: Path, id_projet: str) -> Path:
    return sous(projet_existant(racine, id_projet), DOSSIER)


def _chemin_md(dossier: Path, id_doc: Any) -> Path:
    if not isinstance(id_doc, str) or not RE_ID.fullmatch(id_doc):
        raise ErreurProjet(f"Identifiant de document invalide : {id_doc!r}.")
    return sous(dossier, f"{id_doc}.md")


def _originaux(dossier: Path, id_doc: str) -> list[Path]:
    parent = dossier / ORIGINAUX
    return [parent / f"{id_doc}.{ext}" for ext in FORMATS if (parent / f"{id_doc}.{ext}").is_file()]


def _document_existant(racine: Path, id_projet: str, id_doc: Any) -> tuple[Path, Path]:
    dossier = _dossier(racine, id_projet)
    chemin = _chemin_md(dossier, id_doc)
    if not chemin.is_file():
        raise ErreurProjet(f"Document inconnu : {id_doc}.")
    return dossier, chemin


# --- Fiches -------------------------------------------------------------------------------------


def _fiche(entete: dict[str, Any], id_doc: str) -> dict[str, Any]:
    """Ce que voient l'interface, l'index du contexte et Jev, tiré de l'en-tête seul : jamais
    le corps du document. `plan` et `taille_texte` sont écrits dans l'en-tête au dépôt ; un
    document déposé avant (sans ces clés) a un plan vide et une taille de 0."""
    taille = entete.get("taille_texte")
    omis = entete.get("passages_omis")
    titre = entete.get("title")
    titre = titre.strip() if isinstance(titre, str) and titre.strip() else id_doc
    description = entete.get("description")
    statut = entete.get("status")
    type_ = entete.get("type")
    # Spec 22 : périmé dès l'instant `stale_after` passé (une date seule : début du jour en UTC).
    peremption = _date_heure(entete.get("stale_after"))
    stale_after = None if peremption is None else peremption.date().isoformat()
    return {
        "id": id_doc,
        "type": type_ if isinstance(type_, str) and type_.strip() else TYPE_DOCUMENT,
        "titre": titre,
        "description": description if isinstance(description, str) else "",
        "etiquettes": _textes(entete.get("tags")),
        "tables": _textes(entete.get("tables")),
        "statut": statut if statut in STATUTS else "stable",
        "perime": peremption is not None and peremption < datetime.now(UTC),
        "plan": _textes(entete.get("plan")),
        "taille_texte": taille if isinstance(taille, int) and not isinstance(taille, bool) else 0,
        "passages_omis": omis if isinstance(omis, int) and not isinstance(omis, bool) else 0,
        "stale_after": stale_after,
    }


def _lire(chemin: Path) -> tuple[dict[str, Any], str]:
    return separer_entete(chemin.read_text(encoding="utf-8"))


def _depose_le(dossier: Path, id_doc: str, chemin: Path) -> int:
    """Date de dépôt : celle de l'original (seul un dépôt l'écrit), à défaut celle du texte."""
    originaux = _originaux(dossier, id_doc)
    return (originaux[0] if originaux else chemin).stat().st_mtime_ns


def lister(racine: Path, id_projet: str) -> list[dict[str, Any]]:
    """Les fiches des documents du projet, du plus récemment déposé au plus ancien, tirées de
    leur en-tête seul. Un fichier illisible est ignoré."""
    dossier = _dossier(racine, id_projet)
    if not dossier.is_dir():
        return []
    rangees: list[tuple[int, str, dict[str, Any]]] = []
    for chemin in dossier.glob("*.md"):
        if not RE_ID.fullmatch(chemin.stem):
            continue
        with contextlib.suppress(OSError, ValueError):
            fiche = _fiche(_lire_entete(chemin), chemin.stem)
            rangees.append((_depose_le(dossier, chemin.stem, chemin), chemin.stem, fiche))
    rangees.sort(key=lambda r: (-r[0], r[1]))
    return [fiche for _, _, fiche in rangees]


def lire_document(racine: Path, id_projet: str, id_doc: str) -> dict[str, Any]:
    """La fiche du document, son texte extrait (`texte`) et ses passages (`passages` : numéro et
    section de chacun, jamais leur texte), à plat."""
    dossier, chemin = _document_existant(racine, id_projet, id_doc)
    entete, corps = _lire(chemin)
    liste = _passages_du_document(dossier, id_doc, chemin)
    return {
        **_fiche(entete, id_doc),
        "texte": corps.strip(),
        "passages": [{"n": p["n"], "section": p["section"]} for p in liste],
    }


def date_depot(racine: Path, id_projet: str, id_doc: str) -> str:
    """Spec 51 : la date de dépôt du document, en ISO (UTC, à la seconde)."""
    dossier, chemin = _document_existant(racine, id_projet, id_doc)
    nanosecondes = _depose_le(dossier, id_doc, chemin)
    return datetime.fromtimestamp(nanosecondes / 1e9, UTC).isoformat(timespec="seconds")


# --- Dépôt, en-tête, suppression ----------------------------------------------------------------


def ajouter_document(
    racine: Path, id_projet: str, nom_fichier: str, contenu: bytes
) -> dict[str, Any]:
    """Dépose un document ; rend sa fiche. Refus (format, taille, fichier illisible ou sans
    texte) : `ErreurProjet`, rien n'est écrit. Redéposer le même nom remplace le texte et
    l'original, et garde l'en-tête complété par l'utilisateur."""
    dossier = _dossier(racine, id_projet)
    if not isinstance(nom_fichier, str):
        raise ErreurProjet("Nom de fichier invalide.")
    nom = Path(nom_fichier.replace("\\", "/")).name
    extension = Path(nom).suffix.lower().lstrip(".")
    if extension not in FORMATS:
        raise ErreurProjet("Format refusé : .md, .txt, .pdf, .pptx ou .docx attendu.")
    titre = Path(nom).stem.strip()[:LONGUEUR_TITRE].strip()
    id_doc = id_depuis_nom(titre)
    if not id_doc or not RE_ID.fullmatch(id_doc):
        raise ErreurProjet("Le nom du fichier ne permet pas de dériver un identifiant.")
    if not isinstance(contenu, bytes | bytearray) or not contenu:
        raise ErreurProjet("Fichier refusé : il est vide.")
    if len(contenu) > _limite_octets():
        raise _trop_gros(len(contenu))
    chemin = _chemin_md(dossier, id_doc)
    existant: dict[str, Any] = {}
    if chemin.is_file():
        with contextlib.suppress(OSError):
            existant = _lire_entete(chemin)
        _verifier_meme_nom(dossier, id_doc, nom, existant)
    contenu = bytes(contenu)
    texte = extraire_texte(nom, contenu)
    entete_fichier, corps = separer_entete(texte) if extension == "md" else ({}, texte)
    if not corps.strip():
        raise ErreurProjet("Fichier refusé : aucun texte à lire.")
    corps = corps.strip()
    entete_fichier = _borner_entete(entete_fichier, set(profils_des_sources(dossier.parent)))

    entete: dict[str, Any] = {
        "type": TYPE_ANCIEN_SUPPORT if extension == "pptx" else TYPE_DOCUMENT,
        "title": titre or id_doc,
        "description": "",
        "tags": [],
        "tables": [],
        "status": "stable",
        "generated": {"by": AUTEUR, "at": datetime.now(UTC).isoformat()},
    }
    entete.update(entete_fichier)
    # Ce que l'utilisateur a complété reste ; le type suit le fichier déposé.
    entete.update({cle: valeur for cle, valeur in existant.items() if cle != "type"})
    # Clés tenues par le code, posées en dernier : ni l'en-tête déposé ni l'ancien ne les fixent.
    plan = RE_DIAPOSITIVE.findall(corps) if extension == "pptx" else []
    entete["fichier"] = nom[:LONGUEUR_NOM_FICHIER]
    entete["plan"] = [t.strip()[:LONGUEUR_TITRE] for t in plan]
    entete["taille_texte"] = len(corps)
    complets = _decouper_tout(corps, extension)
    gardes = complets[: config.MAX_PASSAGES_PAR_DOCUMENT]
    entete["passages_omis"] = len(complets) - len(gardes)

    original = sous(dossier, ORIGINAUX, f"{id_doc}.{extension}")
    ecrire(original, contenu)
    _ecrire_md(chemin, entete, corps)
    _ecrire_passages(dossier, id_doc, gardes)
    for ancien in _originaux(dossier, id_doc):
        if ancien != original:
            ancien.unlink(missing_ok=True)
    return _fiche(entete, id_doc)


def _trop_gros(octets: int) -> ErreurProjet:
    return ErreurProjet(
        f"Fichier refusé : {octets // 1024} Ko, {config.MAX_DOCUMENT_KO} Ko au plus."
    )


def verifier_taille_b64(longueur: int) -> None:
    """Refuse, avant tout décodage, un base64 plus long que ce que `MAX_DOCUMENT_KO` permet
    (4 caractères pour 3 octets)."""
    if longueur > 4 * -(-_limite_octets() // 3):
        raise _trop_gros(longueur * 3 // 4)


def _verifier_meme_nom(dossier: Path, id_doc: str, nom: str, existant: dict[str, Any]) -> None:
    """Un autre nom de fichier (extension comprise, sans casse) qui donne le même `id` est
    refusé. Document déposé avant que le nom soit gardé (`fichier` absent de l'en-tête) : seule
    l'extension de l'original est comparée."""
    en_place = existant.get("fichier")
    if not isinstance(en_place, str):
        en_place = next((o.name for o in _originaux(dossier, id_doc)), None)
        meme = en_place is None or Path(en_place).suffix.lower() == Path(nom).suffix.lower()
    else:
        meme = en_place.lower() == nom[:LONGUEUR_NOM_FICHIER].lower()
    if not meme:
        raise ErreurProjet(
            f"Un document porte déjà cet identifiant ({en_place}) : "
            "renomme le fichier ou supprime l'autre."
        )


def _borner_entete(entete: dict[str, Any], tables_du_projet: set[str]) -> dict[str, Any]:
    """L'en-tête d'un `.md` déposé, ramené aux bornes de `definir_entete` sans refus : titre et
    description coupés, 10 étiquettes de 40 caractères au plus, tables inconnues retirées,
    statut inconnu remplacé par `stable`, date illisible retirée. Les autres clés restent."""
    borne = dict(entete)
    for cle, longueur in (("title", LONGUEUR_TITRE), ("description", LONGUEUR_DESCRIPTION)):
        valeur = borne.pop(cle, None)
        if isinstance(valeur, str) and valeur.strip():
            borne[cle] = valeur.strip()[:longueur].strip()
    if "tags" in borne:
        etiquettes = [t[:LONGUEUR_ETIQUETTE].strip() for t in _textes(borne["tags"])]
        borne["tags"] = list(dict.fromkeys(etiquettes))[:MAX_ETIQUETTES]
    if "tables" in borne:
        borne["tables"] = [
            t for t in dict.fromkeys(_textes(borne["tables"])) if t in tables_du_projet
        ]
    if "status" in borne and borne["status"] not in STATUTS:
        borne["status"] = "stable"
    if "stale_after" in borne:
        date_lue = _date_heure(borne.pop("stale_after"))
        if date_lue is not None:
            borne["stale_after"] = date_lue.isoformat()
    return borne


def _valider_entete(entete: Any, tables_du_projet: set[str]) -> dict[str, Any]:
    if not isinstance(entete, dict):
        raise ErreurProjet("En-tête invalide : un objet est attendu.")
    titre = entete.get("title")
    titre = titre.strip() if isinstance(titre, str) else ""
    if not 1 <= len(titre) <= LONGUEUR_TITRE:
        raise ErreurProjet(f"Titre invalide : 1 à {LONGUEUR_TITRE} caractères.")
    description = entete.get("description") or ""
    if not isinstance(description, str):
        raise ErreurProjet("La description doit être un texte.")
    description = description.strip()
    if len(description) > LONGUEUR_DESCRIPTION:
        raise ErreurProjet(f"Description trop longue : {LONGUEUR_DESCRIPTION} caractères au plus.")
    resultat: dict[str, Any] = {"title": titre, "description": description}
    for cle in ("tags", "tables"):
        valeur = entete.get(cle) or []
        if not isinstance(valeur, list) or not all(isinstance(v, str) for v in valeur):
            raise ErreurProjet(f"`{cle}` doit être une liste de textes.")
        resultat[cle] = list(dict.fromkeys(v.strip() for v in valeur if v.strip()))
    if len(resultat["tags"]) > MAX_ETIQUETTES:
        raise ErreurProjet(f"Trop d'étiquettes : {MAX_ETIQUETTES} au plus.")
    inconnues = [t for t in resultat["tables"] if t not in tables_du_projet]
    if inconnues:
        raise ErreurProjet(f"Table inconnue dans ce projet : {', '.join(inconnues)}.")
    statut = entete.get("status", "stable")
    if statut not in STATUTS:
        raise ErreurProjet(f"Statut inconnu : {statut!r} ({', '.join(STATUTS)}).")
    resultat["status"] = statut
    stale_after = entete.get("stale_after")
    if stale_after not in (None, ""):
        valide = _date(stale_after) if isinstance(stale_after, str) else None
        if valide is None:
            raise ErreurProjet(f"Date illisible : {stale_after!r} (AAAA-MM-JJ attendu).")
        resultat["stale_after"] = valide
    return resultat


def definir_entete(racine: Path, id_projet: str, id_doc: str, entete: dict[str, Any]) -> None:
    """Remplace les clés modifiables de l'en-tête (`title`, `description`, `tags`, `tables`,
    `status`, `stale_after`) ; les autres clés restent. Refus : rien n'est écrit."""
    dossier, chemin = _document_existant(racine, id_projet, id_doc)
    valide = _valider_entete(entete, set(profils_des_sources(dossier.parent)))
    actuel, corps = _lire(chemin)
    actuel.pop("stale_after", None)
    _ecrire_md(chemin, actuel | valide, corps)


def supprimer_document(racine: Path, id_projet: str, id_doc: str) -> None:
    """Retire le texte, l'original et les passages du document."""
    dossier, chemin = _document_existant(racine, id_projet, id_doc)
    for original in _originaux(dossier, id_doc):
        original.unlink(missing_ok=True)
    _chemin_passages(dossier, id_doc).unlink(missing_ok=True)
    chemin.unlink(missing_ok=True)


# --- Passages (spec 35) -------------------------------------------------------------------------

Etendue = tuple[int, int]


def _chemin_passages(dossier: Path, id_doc: str) -> Path:
    return sous(dossier, f"{id_doc}{SUFFIXE_PASSAGES}")


def _ecrire_passages(dossier: Path, id_doc: str, liste: list[dict[str, Any]]) -> None:
    donnees = json.dumps({"passages": liste}, ensure_ascii=False)
    ecrire(_chemin_passages(dossier, id_doc), donnees.encode("utf-8"))


def _sans_blancs(texte: str, debut: int, fin: int) -> Etendue:
    """L'étendue `[debut, fin)` de `texte` rognée de ses blancs."""
    morceau = texte[debut:fin]
    gauche = len(morceau) - len(morceau.lstrip())
    return debut + gauche, debut + gauche + len(morceau.strip())


def _coupes_dures(texte: str, debut: int, fin: int, maxi: int) -> Iterator[Etendue]:
    """Une étendue plus longue que `maxi` coupée à la dernière espace qui tient, sinon à `maxi`."""
    while fin - debut > maxi:
        coupe = max(texte.rfind(" ", debut, debut + maxi), texte.rfind("\n", debut, debut + maxi))
        if coupe <= debut:
            coupe = debut + maxi
        yield debut, coupe
        debut = coupe
        while debut < fin and texte[debut].isspace():
            debut += 1
    yield debut, fin


def _morceaux_de_paragraphe(texte: str, debut: int, fin: int, maxi: int) -> list[Etendue]:
    """Le paragraphe `[debut, fin)` en morceaux de `maxi` caractères au plus : le paragraphe
    entier s'il tient, sinon des phrases réunies (une phrase trop longue est coupée aux espaces)."""
    if fin - debut <= maxi:
        return [(debut, fin)]
    morceaux: list[Etendue] = []
    courant: list[int] | None = None
    for phrase in RE_PHRASE.finditer(texte, debut, fin):
        for s, e in _coupes_dures(texte, phrase.start(), phrase.end(), maxi):
            if courant is not None and e - courant[0] <= maxi:
                courant[1] = e
                continue
            if courant is not None:
                morceaux.append((courant[0], courant[1]))
            courant = [s, e]
    if courant is not None:
        morceaux.append((courant[0], courant[1]))
    return morceaux


def _reunir(morceaux: list[Etendue], maxi: int) -> list[Etendue]:
    """Réunit deux morceaux voisins quand l'un fait moins de `MIN_PASSAGE` et que l'ensemble
    tient sous `maxi`."""
    reunis: list[Etendue] = []
    for debut, fin in morceaux:
        if reunis:
            d0, f0 = reunis[-1]
            if (f0 - d0 < MIN_PASSAGE or fin - debut < MIN_PASSAGE) and fin - d0 <= maxi:
                reunis[-1] = (d0, fin)
                continue
        reunis.append((debut, fin))
    return reunis


def _sections(texte: str, extension: str) -> list[tuple[str, int, int]]:
    """`(titre, debut, fin)` : le texte entre deux titres (Markdown, ou « ## Diapositive n : »
    d'un `.pptx`) ; le texte avant le premier titre a un titre vide."""
    titres = list(RE_TITRE.finditer(texte))
    bornes = [("", 0, titres[0].start() if titres else len(texte))]
    for rang, titre in enumerate(titres):
        suivant = titres[rang + 1].start() if rang + 1 < len(titres) else len(texte)
        nom = titre[1]
        if extension == "pptx":
            nom = RE_TITRE_DIAPOSITIVE.sub("", nom)
        bornes.append((nom[:LONGUEUR_SECTION].strip(), titre.end(), suivant))
    return bornes


def _decouper_tout(texte: str, extension: str) -> list[dict[str, Any]]:
    """Tous les passages du texte, numérotés à partir de 1, sans plafond de nombre."""
    maxi = config.MAX_PASSAGE_CARACTERES
    liste: list[dict[str, Any]] = []
    for section, debut, fin in _sections(texte, extension):
        morceaux: list[Etendue] = []
        for paragraphe in RE_PARAGRAPHE.finditer(texte, debut, fin):
            d, f = _sans_blancs(texte, paragraphe.start(), paragraphe.end())
            morceaux += _morceaux_de_paragraphe(texte, d, f, maxi)
        for d, f in _reunir(morceaux, maxi):
            d, f = _sans_blancs(texte, d, f)
            if f > d:
                liste.append(
                    {"n": len(liste) + 1, "section": section, "debut": d, "texte": texte[d:f]}
                )
    return liste


def decouper(texte: str, extension: str) -> list[dict[str, Any]]:
    """Le texte extrait découpé en passages `{n, section, debut, texte}` (`n` à partir de 1) :
    aux titres, sinon aux paragraphes ; un passage tient sous `MAX_PASSAGE_CARACTERES`.
    `MAX_PASSAGES_PAR_DOCUMENT` au plus : la fin du texte n'est pas découpée."""
    return _decouper_tout(texte, extension.lower().lstrip("."))[: config.MAX_PASSAGES_PAR_DOCUMENT]


def _passage_valide(passage: Any) -> bool:
    """Un passage lisible : `n` entier, `section` et `texte` chaînes (un fichier modifié à la
    main ne doit faire lever personne plus loin)."""
    return (
        isinstance(passage, dict)
        and isinstance(passage.get("n"), int)
        and not isinstance(passage.get("n"), bool)
        and isinstance(passage.get("section"), str)
        and isinstance(passage.get("texte"), str)
    )


def _passages_du_document(dossier: Path, id_doc: str, chemin: Path) -> list[dict[str, Any]]:
    """Les passages écrits ; un document déposé avant la spec 35, un fichier illisible ou dont
    un passage n'a pas la forme attendue (`_passage_valide`) est découpé à cette lecture, et le
    résultat écrit."""
    with contextlib.suppress(OSError, ValueError):
        donnees = json.loads(_chemin_passages(dossier, id_doc).read_text(encoding="utf-8"))
        lus = donnees.get("passages") if isinstance(donnees, dict) else None
        if isinstance(lus, list) and all(_passage_valide(p) for p in lus):
            return lus
    originaux = _originaux(dossier, id_doc)
    extension = originaux[0].suffix.lstrip(".") if originaux else "md"
    liste = decouper(_lire(chemin)[1], extension)
    _ecrire_passages(dossier, id_doc, liste)
    return liste


def passages(racine: Path, id_projet: str, id_doc: str) -> list[dict[str, Any]]:
    """Les passages du document, lus dans `connaissances/<id>.passages.json`."""
    dossier, chemin = _document_existant(racine, id_projet, id_doc)
    return _passages_du_document(dossier, id_doc, chemin)


@functools.lru_cache(maxsize=1 << 16)
def _forme_du_mot(mot: str) -> str:
    return valeurs.forme(mot)


def _mots(texte: object) -> list[str]:
    """Les mots de `texte` en forme normalisée (celle de `constat.valeurs`), mots vides retirés."""
    brut = unicodedata.normalize("NFC", str(texte or ""))
    formes = (_forme_du_mot(m) for m in valeurs.RE_MOTS.findall(brut))
    return [f for f in formes if f and f not in valeurs.MOTS_VIDES]


def _mots_demande(demande: object) -> list[str]:
    """Les mots distincts de la demande (`valeurs.mots_lus`), mots vides retirés."""
    formes = (f for _, f in valeurs.mots_lus(demande) if f not in valeurs.MOTS_VIDES)
    return list(dict.fromkeys(formes))


def _bm25(documents: list[list[str]], requete: list[str]) -> list[float]:
    """La note BM25 (k1 = 1,2, b = 0,75) de chaque document contre les mots de `requete`."""
    if not documents:
        return []
    moyenne = sum(len(d) for d in documents) / len(documents) or 1.0
    frequences = {mot: sum(1 for d in documents if mot in d) for mot in requete}
    notes: list[float] = []
    for mots in documents:
        compte = {mot: mots.count(mot) for mot in requete if frequences[mot]}
        longueur = 1 - BM25_B + BM25_B * len(mots) / moyenne
        note = 0.0
        for mot, tf in compte.items():
            if tf:
                # Un mot présent dans tous les documents ne pèse rien (idf nul).
                rare = math.log(1 + (len(documents) - frequences[mot]) / (frequences[mot] + 0.5))
                note += rare * tf * (BM25_K1 + 1) / (tf + BM25_K1 * longueur)
        notes.append(note)
    return notes


def choisir_passages(
    passages: list[dict[str, Any]],
    demande: str,
    limite: int,
    *,
    cout: Callable[[dict[str, Any]], int] | None = None,
) -> list[dict[str, Any]]:
    """Les passages qui répondent à `demande`, rendus dans l'ordre du document : notés par BM25
    (section et texte, mots vides retirés), pris par note décroissante tant que leur coût
    (`cout`, par défaut la longueur du texte) tient dans `limite`. Seuls les passages de note
    positive comptent : sans mot commun, la liste est vide (l'appelant se replie sur le début)."""
    requete = _mots_demande(demande)
    if not passages or not requete:
        return []
    notes = _bm25([_mots(p.get("section")) + _mots(p.get("texte")) for p in passages], requete)
    rangs = sorted((i for i, n in enumerate(notes) if n > 0), key=lambda i: (-notes[i], i))
    pris: list[int] = []
    reste = limite
    for i in rangs:
        prix = cout(passages[i]) if cout else len(str(passages[i].get("texte", "")))
        if prix <= reste:
            pris.append(i)
            reste -= prix
    return [passages[i] for i in sorted(pris)]


def noter_fiches(fiches: list[dict[str, Any]], demande: str) -> list[dict[str, Any]]:
    """Les fiches classées par note BM25 contre `demande` (titre, description, étiquettes,
    plan), les mieux notées d'abord ; à note égale, l'ordre reçu (les plus récentes)."""
    if not fiches:
        return []
    documents = [
        _mots(
            " ".join(
                [
                    str(f.get("titre") or ""),
                    str(f.get("description") or ""),
                    *map(str, f.get("etiquettes") or []),
                    *map(str, f.get("plan") or []),
                ]
            )
        )
        for f in fiches
    ]
    notes = _bm25(documents, _mots_demande(demande))
    ordre = sorted(range(len(fiches)), key=lambda i: -notes[i])
    return [fiches[i] for i in ordre]


# --- Mentions -----------------------------------------------------------------------------------


def mentions(texte: str, ids: Any) -> list[str]:
    """Les ids connus cités par `@id` dans `texte`, dans l'ordre du texte, sans doublon. Un
    `@inconnu` est ignoré."""
    connus = set(ids)
    trouves: list[str] = []
    for brut in RE_MENTION.findall(texte or ""):
        candidat = brut.lower().rstrip("-")
        if candidat in connus and candidat not in trouves:
            trouves.append(candidat)
    return trouves
