"""Affichages (spec 109, décision 0036) : une analyse montrée dans la conversation, en graphique ou
en tableau, hors de tout support.

Un affichage est une copie figée : `affichages/<analyse>-<empreinte>/` porte `donnees.csv` et
`affichage.json` (SQL, description, mesure demandée, graphique résolu sans aucune valeur). Refaire
la requête sous le même id ne le change donc pas, et il se lit pendant un tour (`LECTURES`), ce que
`lire_analyse` ne peut pas : ses deux fichiers ne sont jamais réécrits séparément.

Les cellules sont masquées deux fois : à la copie, puis à chaque lecture par le contrat du moment.
La première garde une colonne sensible masquée même si sa source est supprimée ensuite.
"""

import contextlib
import hashlib
import json
import re
import shutil
import tempfile
from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from constat import rendu, requetes, supports
from constat.projets import (
    RE_PROJET,
    ErreurProjet,
    creer_dossier,
    ecrire,
    ecrire_json,
    lire_json,
    projet_existant,
    sous,
)
from constat.resultat import Resultat, sans_chemins

DOSSIER = "affichages"
FICHE = "affichage.json"
DONNEES = "donnees.csv"
RE_AFFICHAGE = re.compile(r"[a-z0-9][a-z0-9-]{0,59}-[0-9a-f]{12}")
ILLISIBLE = "Affichage illisible : redemande-le dans la conversation."
RELANCE = "Relance la requête avec interroger, puis rappelle afficher."
RELIS = "Appelle relire, puis rappelle afficher."  # spec 115 : relire refait un calcul périmé


def _polarite(dossier: Path, graphique: dict[str, Any]) -> str:
    """La polarité connue de la première mesure dessinée, sinon neutre (comme la spec 85)."""
    connues = supports._polarites_du_projet(dossier)
    valeurs = graphique["encodage"]["valeurs"]
    return connues.get(valeurs[0], supports.NEUTRE) if valeurs else supports.NEUTRE


def _refus(dossier: Path, analyse: object, du_fil: object, recalculees: Collection[str]) -> str:
    """La raison de ne pas afficher cette analyse, ou une chaîne vide."""
    if not isinstance(analyse, str) or not RE_PROJET.fullmatch(analyse):
        return "id d'analyse invalide. Donne un id déjà rendu par interroger."
    if analyse in recalculees:
        return (
            f"{analyse} est recalculée dans ce même message. Attends son résultat, puis rappelle "
            "afficher."
        )
    if not sous(dossier, "analyses", f"{analyse}.csv").is_file():
        return f"{analyse} est introuvable. {RELANCE}"
    if not isinstance(du_fil, list) or analyse not in du_fil:
        return f"{analyse} n'a été ni calculée ni relue dans cette conversation. {RELIS}"
    if analyse in requetes.perimees(dossier):
        return f"une source de {analyse} a changé depuis le calcul. {RELIS}"
    return ""


def creer(
    racine: Path,
    projet: str,
    analyse: str,
    forme: str | None = None,
    mesures: Sequence[str] = (),
    *,
    analyses_du_fil: object = None,
    recalculees: Collection[str] = (),
    sql_du_fil: str | None = None,
    appel: str = "",
) -> tuple[Resultat, dict[str, Any] | None]:
    """Copie l'analyse dans `affichages/` et rend `(résultat, référence)`. La référence,
    `{affichage, analyse, forme, lignes}`, va dans l'état du fil : elle ne porte aucune valeur.
    Un refus rend `None` et n'écrit rien. `sql_du_fil` : la requête que cette conversation a lancée
    sous cet id, si elle est connue. `appel` (fil et appel d'outil) entre dans l'empreinte :
    rejoué, le même appel retrouve sa copie ; un autre appel a la sienne."""
    try:
        dossier = projet_existant(racine, projet)
        refus = _refus(dossier, analyse, analyses_du_fil, recalculees)
        if refus:
            return Resultat(False, f"Refusé : {refus}"), None
        return _creer(racine, dossier, analyse, forme, list(mesures), sql_du_fil, appel)
    except ErreurProjet as erreur:
        return Resultat(False, f"Refusé : {sans_chemins(str(erreur), racine)}"), None
    except (OSError, ValueError):
        return Resultat(False, "Refusé : l'analyse n'a pas pu être lue ou copiée."), None


def _creer(
    racine: Path,
    dossier: Path,
    analyse: str,
    forme: str | None,
    mesures: list[str],
    sql_du_fil: str | None,
    appel: str,
) -> tuple[Resultat, dict[str, Any] | None]:
    contenu = sous(dossier, "analyses", f"{analyse}.csv").read_bytes()
    meta = lire_json(sous(dossier, "analyses", f"{analyse}.json"))
    sql, description, sources = meta.get("sql"), meta.get("description"), meta.get("sources")
    if not isinstance(sources, dict):  # sans empreinte, un changement de source passerait inaperçu
        return Resultat(False, f"Refusé : {analyse} ne dit pas ses sources. {RELANCE}"), None
    if sql_du_fil is not None and sql_du_fil != sql:
        # Les ids sont partagés par tout le projet : le modèle commenterait d'autres données.
        return Resultat(
            False,
            f"Refusé : {analyse} a été recalculée autrement dans une autre conversation. {RELANCE} "
            "Pour ce nouveau résultat, appelle relire.",
        ), None
    table = requetes.tableau(contenu, analyse)
    if len(set(table[0])) != len(table[0]):  # le moteur lit une colonne par son nom
        return Resultat(
            False,
            f"Refusé : deux colonnes de {analyse} portent le même nom. Relance la requête avec un "
            "alias différent pour chacune, puis rappelle afficher.",
        ), None
    regles = requetes.masquage(dossier, {analyse: sql if isinstance(sql, str) else None})
    contrats, metriques = supports._contexte_rendu(racine, dossier)
    a = rendu.analyse(analyse, table, contrats, metriques, regles)
    decomposition = analyse.startswith(rendu.PREFIXE_DECOMPOSITION)
    if mesures and decomposition:
        return Resultat(
            False,
            "Refusé : une décomposition se montre entière. Rappelle afficher sans mesures.",
        ), None
    if not a.verrouillee and not all(rendu.mesures_voulues(a, [m]) for m in mesures):
        return Resultat(
            False,
            f"Refusé : une des mesures demandées n'est pas une colonne lisible de {analyse}. "
            "Donne les noms de ses colonnes de nombres.",
        ), None
    graphique, permise = rendu.dessiner(a, table, contrats, metriques, regles, forme, mesures)
    if not permise and graphique["composition"] == rendu.TABLEAU:
        # Rien ne se dessine : un tableau à la place de la courbe demandée resterait dans la
        # conversation après la requête corrigée.
        return Resultat(
            False,
            f"Refusé : aucun graphique n'est possible pour {analyse}{_attendue(forme)}. Change la "
            "requête, ou rappelle afficher avec la forme tableau.",
        ), None
    cle = json.dumps([appel, analyse, forme, mesures, sql], ensure_ascii=False).encode() + contenu
    identifiant = f"{analyse}-{hashlib.sha256(cle).hexdigest()[:12]}"
    if not sous(dossier, DOSSIER, identifiant).is_dir():
        fiche = {
            "analyse": analyse,
            "sql": sql if isinstance(sql, str) else None,
            "description": regles.texte(description if isinstance(description, str) else ""),
            "sources": sources,
            "contrats": {t: requetes.colonnes_du_contrat(dossier, t) for t in sources},
            "mesures": mesures,
            "polarite": _polarite(dossier, graphique),
            "graphique": graphique,
            "cree_le": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        lignes = regles.masquer(analyse, [[str(c) for c in ligne] for ligne in table[1]])
        copie = requetes._csv(list(table[0]), lignes).encode("utf-8")
        _ecrire_d_un_bloc(sous(dossier, DOSSIER, identifiant), copie, fiche)
    retenue = str(graphique["composition"])
    donnees = rendu.dessin_lisible(graphique, table, contrats, metriques, regles)["donnees"]
    reference = {
        "affichage": identifiant,
        "analyse": analyse,
        "forme": retenue,
        "lignes": _lignes_dessinees(donnees, a.lignes),
    }
    attendues = rendu.mesures_voulues(a, mesures) or [c.nom for c in rendu.mesures_de(a)]
    partielle = (
        retenue != rendu.TABLEAU
        and not decomposition
        and not rendu.mesures_dessinees(graphique["encodage"]) >= set(attendues)
    )
    en_bande = retenue != rendu.INTERVALLES and bool(graphique["encodage"].get("bornes"))
    texte = _texte(analyse, forme, retenue, permise, graphique["candidates"], partielle, en_bande)
    return Resultat(True, texte), reference


def _lignes_dessinees(donnees: Any, defaut: int) -> int:
    """Le nombre de lignes, de barres ou de rangées du dessin (périodes sans donnée comprises) :
    l'interface réserve la place avant la lecture. Un compte, jamais une valeur."""
    if isinstance(donnees, dict):
        for cle in ("lignes", "categories"):
            if isinstance(donnees.get(cle), list):
                return len(donnees[cle])
    return defaut


def _ecrire_d_un_bloc(cible: Path, donnees: bytes, fiche: dict[str, Any]) -> None:
    """Le dossier est écrit à côté puis renommé : une lecture n'en voit jamais la moitié."""
    creer_dossier(cible.parent)
    travail = Path(tempfile.mkdtemp(prefix=".", suffix=".tmp", dir=cible.parent))
    try:
        ecrire(travail / DONNEES, donnees)
        ecrire_json(travail / FICHE, fiche)
        travail.rename(cible)
    finally:
        with contextlib.suppress(OSError):
            shutil.rmtree(travail)


def _attendue(forme: str | None) -> str:
    """« (courbe demande une période…) », ou rien pour une forme inconnue."""
    demandee = rendu.composition_canonique(forme)
    attendue = supports.forme_attendue(demandee) if demandee else None
    return f" ({demandee} demande {attendue})" if attendue else ""


def _texte(
    analyse: str,
    forme: str | None,
    retenue: str,
    permise: bool,
    formes: list[str],
    partielle: bool,
    en_bande: bool,
) -> str:
    """Ce que lit le modèle : des noms de formes, jamais un nom de colonne ni une valeur."""
    bande = ", l'intervalle en bande autour de l'estimation" if en_bande else ""
    texte = (
        f"Affiché dans la conversation : {analyse}, forme {retenue}{bande}. L'utilisateur le voit : "
        "commente-le sans recopier ses valeurs."
    )
    if partielle:
        # Une invitation à rappeler l'outil laisserait un second graphique pour la même demande.
        texte += (
            "\nCe graphique ne montre pas toutes les mesures : cite les autres dans ta réponse si "
            "elles comptent."
        )
    if permise:
        return texte
    return (
        f"{texte}\nLa forme demandée n'est pas possible pour ces données{_attendue(forme)} : {retenue} la "
        f"remplace, dis-le à l'utilisateur. Formes possibles : {', '.join(formes)}."
    )


# --- Lecture et choix de la forme -----------------------------------------------------------------


def _ouvrir(dossier: Path, affichage: object) -> tuple[Path, dict[str, Any], rendu.Table]:
    if not isinstance(affichage, str) or not RE_AFFICHAGE.fullmatch(affichage):
        raise ErreurProjet("Identifiant d'affichage invalide.")
    chemin = sous(dossier, DOSSIER, affichage)
    if not chemin.is_dir():
        raise ErreurProjet(f"Affichage introuvable : {affichage}.")
    try:
        fiche = lire_json(chemin / FICHE)
        table = requetes.tableau((chemin / DONNEES).read_bytes(), str(fiche["analyse"]))
    except (OSError, ValueError, KeyError, TypeError, ErreurProjet):
        raise ErreurProjet(ILLISIBLE) from None
    if not isinstance(fiche.get("graphique"), dict):
        raise ErreurProjet(ILLISIBLE)
    return chemin, fiche, table


def _masquage(dossier: Path, fiche: dict[str, Any]) -> requetes.Masquage:
    """Les règles du contrat du moment. Une colonne marquée sensible après la copie, dont la source a
    changé depuis : ses anciennes valeurs sont introuvables, tout est masqué (échec fermé)."""
    analyse, sql = str(fiche["analyse"]), fiche.get("sql")
    sql = sql if isinstance(sql, str) else None
    regles = requetes.masquage(dossier, {analyse: sql})
    sources, avant = fiche.get("sources"), fiche.get("contrats")
    if (
        isinstance(sources, dict)
        and isinstance(avant, dict)
        and not requetes.valeurs_sensibles_perdues(dossier, sql, sources, avant)
    ):
        return regles
    return replace(regles, verrouillees=frozenset({analyse}), illisible=True)


def lire(racine: Path, projet: str, affichage: str) -> dict[str, Any]:
    """`{affichage: {id, analyse, libelle, graphique, polarite, colonnes, lignes}}`, masqué par le
    contrat du moment. `graphique` porte ses `donnees`, comme dans `lire_support` ; `colonnes` et
    `lignes` sont les données telles que l'analyse les a rendues (« Copier en CSV »)."""
    dossier = projet_existant(racine, projet)
    _, fiche, table = _ouvrir(dossier, affichage)
    return _lue(racine, dossier, affichage, fiche, table)


def _lue(
    racine: Path, dossier: Path, affichage: str, fiche: dict[str, Any], table: rendu.Table
) -> dict[str, Any]:
    analyse, description = str(fiche["analyse"]), fiche.get("description")
    regles = _masquage(dossier, fiche)
    contrats, metriques = supports._contexte_rendu(racine, dossier)
    description = description if isinstance(description, str) else ""
    graphique = rendu.dessin_lisible(
        fiche["graphique"], table, contrats, metriques, regles, description
    )
    libelle = regles.texte(" ".join(description.split()))
    return {
        "affichage": {
            "id": affichage,
            "analyse": analyse,
            "libelle": libelle or None,
            "graphique": graphique,
            "polarite": fiche.get("polarite"),
            "colonnes": [regles.texte(nom) for nom in table[0]],  # un alias peut citer une valeur
            "lignes": regles.masquer(analyse, [[str(c) for c in ligne] for ligne in table[1]]),
        }
    }


def changer_forme(racine: Path, projet: str, affichage: str, forme: str) -> dict[str, Any]:
    """Enregistre la forme choisie par l'utilisateur et rend l'affichage relu. Une forme que les
    données ne permettent pas (contrat du moment) est refusée, rien n'est écrit."""
    dossier = projet_existant(racine, projet)
    chemin, fiche, table = _ouvrir(dossier, affichage)
    analyse = str(fiche["analyse"])
    # `mesure`, une seule : un affichage du 25 décembre 2026, avant `mesures`.
    mesures = fiche.get("mesures") or [m for m in [fiche.get("mesure")] if m]
    regles = _masquage(dossier, fiche)
    contrats, metriques = supports._contexte_rendu(racine, dossier)
    a = rendu.analyse(analyse, table, contrats, metriques, regles)
    if rendu.composition_canonique(forme) is None:
        raise ErreurProjet("Forme inconnue.")
    graphique, permise = rendu.dessiner(a, table, contrats, metriques, regles, forme, mesures)
    if not permise:
        raise ErreurProjet("Cette forme n'est pas possible pour ces données.")
    fiche = {**fiche, "graphique": graphique}
    ecrire_json(chemin / FICHE, fiche)
    return _lue(racine, dossier, affichage, fiche, table)
