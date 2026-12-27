"""Contexte métier daté (spec 16) : un journal d'événements du métier, `evenements.json`.

Le code choisit ce que l'agent voit : une section du contexte du projet (`lignes_contexte`) et,
sous l'aperçu d'une requête datée, les événements de la période (`sous_apercu`). Les textes du
journal sont des données : chevrons neutralisés, jamais dans le prompt système.
"""

import csv
import io
import re
from calendar import monthrange
from datetime import date
from pathlib import Path
from typing import Any

from constat import config
from constat.projets import ErreurProjet, ecrire_json, lire_json, projet_existant, sous

FICHIER = "evenements.json"
LONGUEUR_TITRE = 120
LONGUEUR_DESCRIPTION = 500
LONGUEUR_DESCRIPTION_CONTEXTE = 120
MAX_EVENEMENTS_APERCU = 5
MAX_CARACTERES_APERCU = 600
ENTETE_APERCU = "Événements sur la période :"
ENTETE_CONTEXTE = "Contexte métier (événements datés, du plus récent au plus ancien) :"
RE_DATE = re.compile(r"(\d{4})-(\d{2})(?:-(\d{2}))?")
# Une cellule de date d'un résultat : `AAAA-MM-JJ`, `AAAA-MM`, ou un horodatage ISO.
RE_CELLULE = re.compile(r"(\d{4})-(\d{2})(?:-(\d{2})(?:[T ][\d:.]+)?)?")
RE_CONTROLE = re.compile(r"[\x00-\x1f\x7f]+")
# Mêmes guillemets que `middleware.CHEVRONS` : aucun chevron ne sort d'un texte du journal.
CHEVRONS = str.maketrans({"<": chr(0x2039), ">": chr(0x203A)})
COLONNES_CSV = ("debut", "titre")


def _bornes(texte: str) -> tuple[date, date]:
    """Premier et dernier jour couverts par `AAAA-MM-JJ` ou `AAAA-MM` (le mois entier)."""
    trouve = RE_DATE.fullmatch(texte.strip()) if isinstance(texte, str) else None
    if trouve is None:
        raise ValueError(texte)
    annee, mois, jour = int(trouve[1]), int(trouve[2]), trouve[3]
    if not 1 <= mois <= 12 or annee < 1:
        raise ValueError(texte)
    if jour is not None:
        d = date(annee, mois, int(jour))
        return d, d
    return date(annee, mois, 1), date(annee, mois, monthrange(annee, mois)[1])


def _couverture(evenement: dict[str, Any]) -> tuple[date, date]:
    debut = _bornes(evenement["debut"])[0]
    fin = _bornes(evenement["fin"] or evenement["debut"])[1]
    return debut, fin


def valider(brut: Any) -> dict[str, Any]:
    """Un événement sans `id`, normalisé, ou `ErreurProjet` qui dit pourquoi."""
    if not isinstance(brut, dict):
        raise ErreurProjet("un événement est un objet.")
    debut = brut.get("debut")
    if not isinstance(debut, str) or not debut.strip():
        raise ErreurProjet("date de début manquante.")
    fin = brut.get("fin")
    fin = fin.strip() if isinstance(fin, str) else fin
    if fin in ("", None):
        fin = None
    elif not isinstance(fin, str):
        raise ErreurProjet("date de fin illisible : AAAA-MM-JJ ou AAAA-MM attendu.")
    try:
        debut = debut.strip()
        premier = _bornes(debut)[0]
    except ValueError:
        raise ErreurProjet(
            f"date de début illisible : {debut!r} (AAAA-MM-JJ ou AAAA-MM)."
        ) from None
    if fin is not None:
        try:
            dernier = _bornes(fin)[1]
        except ValueError:
            raise ErreurProjet(
                f"date de fin illisible : {fin!r} (AAAA-MM-JJ ou AAAA-MM)."
            ) from None
        if dernier < premier:
            raise ErreurProjet("la date de fin est avant la date de début.")
    titre = brut.get("titre")
    titre = titre.strip() if isinstance(titre, str) else ""
    if not titre:
        raise ErreurProjet("titre manquant.")
    if len(titre) > LONGUEUR_TITRE:
        raise ErreurProjet(f"titre trop long : {len(titre)} caractères, {LONGUEUR_TITRE} au plus.")
    description = brut.get("description") or ""
    if not isinstance(description, str):
        raise ErreurProjet("la description doit être un texte.")
    if len(description) > LONGUEUR_DESCRIPTION:
        raise ErreurProjet(
            f"description trop longue : {len(description)} caractères, "
            f"{LONGUEUR_DESCRIPTION} au plus."
        )
    mesures = brut.get("mesures") or []
    if not isinstance(mesures, list) or not all(isinstance(m, str) for m in mesures):
        raise ErreurProjet("`mesures` doit être une liste de noms.")
    return {
        "debut": debut,
        "fin": fin,
        "titre": titre,
        "description": description,
        "mesures": [m.strip() for m in mesures if m.strip()],
    }


def _cle(evenement: dict[str, Any]) -> tuple[str, str | None, str]:
    return evenement["debut"], evenement["fin"], evenement["titre"]


def lire(racine: Path, id_projet: str) -> list[dict[str, Any]]:
    """Le journal, dans l'ordre enregistré. Vide sans fichier ; un fichier illisible est ignoré."""
    fichier = sous(projet_existant(racine, id_projet), FICHIER)
    if not fichier.is_file():
        return []
    try:
        donnees = lire_json(fichier)
    except (OSError, ValueError):
        return []
    if not isinstance(donnees, list):
        return []
    return [e for e in donnees if isinstance(e, dict) and isinstance(e.get("id"), int)]


def definir(racine: Path, id_projet: str, evenements: Any) -> None:
    """Remplace le journal. Rien n'est écrit si un événement est refusé ; le refus nomme la
    ligne. Un événement qui porte un `id` connu du journal le garde ; un autre (sans `id`, ou
    avec un `id` absent du journal) est nouveau : les nouveaux prennent, dans l'ordre de
    l'envoi, les entiers qui suivent le plus grand `id` du journal avant l'envoi."""
    dossier = projet_existant(racine, id_projet)
    if not isinstance(evenements, list):
        raise ErreurProjet("Événements invalides : une liste est attendue.")
    if len(evenements) > config.MAX_EVENEMENTS:
        raise ErreurProjet(
            f"Trop d'événements : {len(evenements)}, {config.MAX_EVENEMENTS} au plus."
        )
    valides = []
    for rang, brut in enumerate(evenements, start=1):
        try:
            valides.append(valider(brut))
        except ErreurProjet as erreur:
            raise ErreurProjet(f"Événement {rang} : {erreur}") from None
    connus = {e["id"] for e in lire(racine, id_projet)}
    ids = [b.get("id") if isinstance(b, dict) else None for b in evenements]
    gardes = [i for i in ids if isinstance(i, int) and not isinstance(i, bool) and i in connus]
    if len(set(gardes)) != len(gardes):
        raise ErreurProjet("Événements invalides : un même id est donné deux fois.")
    suivant = max(connus, default=0) + 1
    resultat = []
    for evenement, id_donne in zip(valides, ids, strict=True):
        if isinstance(id_donne, int) and not isinstance(id_donne, bool) and id_donne in connus:
            identifiant = id_donne
        else:
            identifiant, suivant = suivant, suivant + 1
        resultat.append({"id": identifiant, **evenement})
    ecrire_json(sous(dossier, FICHIER), resultat)


def importer_csv(
    racine: Path, id_projet: str, contenu: bytes, nom_fichier: str | None = None
) -> dict[str, Any]:
    """Ajoute au journal les lignes valides d'un CSV `debut,fin,titre,description,mesures`
    (`,` ou `;`, mesures séparées par `|`). Rend `{ajoutees, refusees: [{ligne, raison}]}` ; le
    numéro est celui du fichier, en-tête comptée."""
    dossier = projet_existant(racine, id_projet)
    if nom_fichier is not None and not str(nom_fichier).lower().endswith(".csv"):
        raise ErreurProjet("Import refusé : seul un fichier .csv est accepté.")
    try:
        texte = contenu.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ErreurProjet("Import refusé : le fichier n'est pas en UTF-8.") from None
    premiere = texte.split("\n", 1)[0]
    separateur = ";" if premiere.count(";") > premiere.count(",") else ","
    lecteur = csv.reader(io.StringIO(texte, newline=""), delimiter=separateur)
    entete = next(lecteur, None)
    if entete is None:
        raise ErreurProjet("Import refusé : fichier vide.")
    noms = [c.strip().lower() for c in entete]
    manquantes = [c for c in COLONNES_CSV if c not in noms]
    if manquantes:
        raise ErreurProjet(
            f"Import refusé : colonne absente de l'en-tête : {', '.join(manquantes)}."
        )

    journal = lire(racine, id_projet)
    connus = {_cle(e) for e in journal}
    suivant = max([e["id"] for e in journal], default=0) + 1
    refusees: list[dict[str, Any]] = []
    ajoutees = 0
    for ligne in lecteur:
        numero = lecteur.line_num
        if not any(c.strip() for c in ligne):
            continue
        brut: dict[str, Any] = {n: (ligne[i] if i < len(ligne) else "") for i, n in enumerate(noms)}
        brut["mesures"] = str(brut.get("mesures") or "").split("|")
        try:
            evenement = valider(brut)
            if _cle(evenement) in connus:
                raise ErreurProjet("doublon.")
            if len(journal) >= config.MAX_EVENEMENTS:
                raise ErreurProjet("journal plein.")
        except ErreurProjet as erreur:
            refusees.append({"ligne": numero, "raison": str(erreur).rstrip(".")})
            continue
        journal.append({"id": suivant, **evenement})
        connus.add(_cle(evenement))
        suivant += 1
        ajoutees += 1
    if ajoutees:
        ecrire_json(sous(dossier, FICHIER), journal)
    return {"ajoutees": ajoutees, "refusees": refusees}


def sur_periode(evenements: list[dict[str, Any]], debut: str, fin: str) -> list[dict[str, Any]]:
    """Les événements qui recoupent `[debut, fin]` (dates ISO), dans l'ordre reçu."""
    premier, dernier = _bornes(debut)[0], _bornes(fin)[1]
    rendus = []
    for evenement in evenements:
        try:
            d, f = _couverture(evenement)
        except (ValueError, KeyError):
            continue
        if d <= dernier and f >= premier:
            rendus.append(evenement)
    return rendus


def _cellule_date(valeur: str) -> tuple[date, date] | None:
    trouve = RE_CELLULE.fullmatch(valeur.strip())
    if trouve is None:
        return None
    try:
        return _bornes("-".join(g for g in trouve.groups() if g))
    except ValueError:
        return None


def periode_du_resultat(colonnes: list[str], lignes: list[list[str]]) -> tuple[str, str] | None:
    """Période couverte par une colonne dont toutes les valeurs sont des dates, ou par les
    colonnes `annee` et `mois`. `None` sans colonne de date ou sans ligne."""
    if not lignes:
        return None
    for rang in range(len(colonnes)):
        bornes = [_cellule_date(ligne[rang]) if rang < len(ligne) else None for ligne in lignes]
        if all(b is not None for b in bornes):
            valides = [b for b in bornes if b is not None]
            return (
                min(b[0] for b in valides).isoformat(),
                max(b[1] for b in valides).isoformat(),
            )
    noms = [c.strip().lower() for c in colonnes]
    annee = next((i for i, n in enumerate(noms) if n in ("annee", "année")), None)
    mois = noms.index("mois") if "mois" in noms else None
    if annee is None or mois is None:
        return None
    try:
        bornes = [_bornes(f"{int(ligne[annee]):04d}-{int(ligne[mois]):02d}") for ligne in lignes]
    except (ValueError, IndexError):
        return None
    return min(b[0] for b in bornes).isoformat(), max(b[1] for b in bornes).isoformat()


# --- Ce que l'agent voit ------------------------------------------------------------------------


def _propre(texte: object, limite: int) -> str:
    """Donnée non fiable en une ligne, sans chevron, coupée à `limite`."""
    ligne = RE_CONTROLE.sub(" ", str(texte).translate(CHEVRONS)).strip()
    return ligne if len(ligne) <= limite else ligne[: limite - 1] + "…"


def _intitule(evenement: dict[str, Any]) -> str:
    """`début → fin` puis le titre et les mesures (la fin vaut le début d'un événement ponctuel)."""
    debut = _propre(evenement.get("debut", ""), 10)
    fin = _propre(evenement.get("fin") or evenement.get("debut", ""), 10)
    return f"{debut} → {fin}"


def _mesures(evenement: dict[str, Any]) -> str:
    mesures = [m for m in evenement.get("mesures") or [] if isinstance(m, str)]
    return f" ({_propre(', '.join(mesures), 120)})" if mesures else ""


def _du_plus_recent(evenements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    valides = []
    for e in evenements:
        try:
            valides.append((_couverture(e), e))
        except (ValueError, KeyError):
            continue
    return [e for _, e in sorted(valides, key=lambda v: v[0], reverse=True)]


def _omis(n: int) -> str:
    return f"- … {n} événement{'s plus anciens non affichés' if n > 1 else ' plus ancien non affiché'}."


def lignes_contexte(evenements: list[dict[str, Any]]) -> list[str]:
    """La section « Contexte métier » du contexte du projet : du plus récent au plus ancien,
    sous `MAX_EVENEMENTS_CARACTERES` (les plus anciens sont comptés, pas listés). Vide sans
    événement."""
    ordonnes = _du_plus_recent(evenements)
    if not ordonnes:
        return []
    # Place gardée pour la ligne des omis.
    reste = config.MAX_EVENEMENTS_CARACTERES - len(ENTETE_CONTEXTE) - 60
    lignes = [ENTETE_CONTEXTE]
    for rang, e in enumerate(ordonnes):
        ligne = f"- {_intitule(e)} : {_propre(e.get('titre', ''), LONGUEUR_TITRE)}{_mesures(e)}"
        description = _propre(e.get("description") or "", LONGUEUR_DESCRIPTION_CONTEXTE)
        if description:
            ligne += f" : {description}"
        if len(ligne) + 1 > reste:
            lignes.append(_omis(len(ordonnes) - rang))
            return lignes
        lignes.append(ligne)
        reste -= len(ligne) + 1
    return lignes


def sous_apercu(racine: Path, id_projet: str, colonnes: list[str], lignes: list[list[str]]) -> str:
    """Le bloc ajouté sous l'aperçu d'une requête datée, ou `""` (sans date, sans événement sur la
    période, journal illisible) : 5 événements au plus, les plus longs d'abord, 600 caractères."""
    periode = periode_du_resultat(colonnes, lignes)
    if periode is None:
        return ""
    try:
        recoupant = sur_periode(lire(racine, id_projet), *periode)
    except ErreurProjet:
        return ""

    def duree(e: dict[str, Any]) -> int:
        d, f = _couverture(e)
        return (f - d).days

    retenus = sorted(recoupant, key=duree, reverse=True)[:MAX_EVENEMENTS_APERCU]
    gardees: list[str] = []
    taille = 0
    for e in retenus:
        ligne = f"{_intitule(e)} {_propre(e.get('titre', ''), LONGUEUR_TITRE)}{_mesures(e)}"
        if taille + len(ligne) + 1 > MAX_CARACTERES_APERCU:
            break
        gardees.append(ligne)
        taille += len(ligne) + 1
    return "\n".join([ENTETE_APERCU, *gardees]) if gardees else ""
