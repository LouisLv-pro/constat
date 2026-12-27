"""Requêtes certifiées (spec 30) : l'utilisateur certifie une analyse, le code la relance.

`requetes/<id>.json` : `{id, question, sql, description, tables, certifiee_le}`, puis après une
relance `etat` (`a_jour`, `cassee` ou `a_relancer`), `relancee_le` et, pour `cassee`, `raison`.
Sans `etat`, une requête fraîchement certifiée compte comme à jour. `id` est celui de l'analyse.

Règles tenues ici :

- le SQL d'un fichier est une donnée : jamais lié ni exécuté hors de `requetes.interroger` (verrou,
  délai, masquage). Ses tables se lisent dans l'arbre (`requetes.tables_lues`), jamais sur la
  parole du champ `tables` ;
- aucune valeur de cellule n'est écrite : la raison d'une requête cassée nomme la colonne ou la
  table en cause, jamais un message de DuckDB qui citerait une cellule ou une constante du SQL ;
- une requête qui compare une colonne sensible (contrat du moment) à une constante n'est jamais
  donnée en exemple au modèle : sa constante est une donnée de l'utilisateur ;
- le modèle ne certifie rien : ce module n'est branché sur aucun outil.
"""

import contextlib
import json
import math
import re
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from constat import config, contrats, metriques, requetes, valeurs
from constat.projets import (
    RE_PROJET,
    ErreurProjet,
    ecrire_json,
    lire_json,
    profils_des_sources,
    projet_existant,
    sources_archivees,
    sous,
)

LONGUEUR_QUESTION = 300
LONGUEUR_RAISON = 200
ETATS = ("a_jour", "cassee", "a_relancer")
# Erreurs de DuckDB dont la première ligne ne cite pas de cellule (elle nomme une colonne, une
# table ou un morceau du SQL) ; toute autre erreur d'exécution est résumée sans son détail.
_ERREURS_NOMMEES = ("Binder Error", "Catalog Error", "Parser Error")
RAISON_EXECUTION = "Erreur SQL : la requête échoue sur les données actuelles (détail non gardé)."
RAISON_CITEE = "Erreur SQL : le message cite un morceau de la requête (détail non gardé)."
REFUS_INTERROMPU = "Requête interrompue"
# Constantes de texte d'un SQL, lues sans arbre (une raison peut venir d'un SQL illisible).
_RE_CONSTANTE = re.compile(r"'(?:[^']|'')*'")
# Une colonne sensible et une constante sous un même nœud de ces classes : une comparaison.
_COMPARAISONS = frozenset({"COMPARISON", "BETWEEN", "OPERATOR", "SUBQUERY"})


def _fichier(dossier: Path, id_: str) -> Path:
    return sous(dossier, "requetes", f"{id_}.json")


def _maintenant() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _valide(contenu: Any, id_: str) -> bool:
    return (
        isinstance(contenu, dict)
        and contenu.get("id") == id_
        and isinstance(contenu.get("question"), str)
        and isinstance(contenu.get("sql"), str)
        and bool(contenu["sql"].strip())
    )


def _lire_requete(dossier: Path, id_: str) -> dict[str, Any] | None:
    if not isinstance(id_, str) or not RE_PROJET.fullmatch(id_):
        return None
    try:
        contenu = lire_json(_fichier(dossier, id_))
    except (OSError, ValueError, ErreurProjet):
        return None
    return contenu if _valide(contenu, id_) else None


def _lire_dossier(dossier: Path) -> list[dict[str, Any]]:
    """Les requêtes lisibles du projet, par `id` croissant. Un fichier illisible ou d'une autre
    forme est ignoré, comme au-delà de `MAX_REQUETES_CERTIFIEES` fichiers."""
    repertoire = dossier / "requetes"
    if not repertoire.is_dir():
        return []
    lues: list[dict[str, Any]] = []
    for chemin in sorted(repertoire.glob("*.json"))[: max(config.MAX_REQUETES_CERTIFIEES, 0)]:
        contenu = _lire_requete(dossier, chemin.stem)
        if contenu is not None:
            lues.append(contenu)
    return lues


def _etat(requete: dict[str, Any]) -> str:
    etat = requete.get("etat")
    return etat if etat in ETATS else "a_jour"


def lister(racine: Path, id_projet: str) -> list[dict[str, Any]]:
    """Les requêtes certifiées du projet : le contenu des fichiers, avec `etat` toujours présent
    (`a_jour` pour une requête fraîchement certifiée, dont le fichier n'en porte pas encore).
    Le SQL y est entier : l'interface le montre à l'utilisateur qui l'a certifié ; les traces le
    masquent (`traces.masquer`)."""
    return [{**r, "etat": _etat(r)} for r in _lire_dossier(projet_existant(racine, id_projet))]


def est_certifiee(dossier: Path, id_: str) -> bool:
    """Vrai si l'analyse `id_` est certifiée, quel que soit l'état de sa requête.
    `dossier` : le dossier du projet."""
    return _lire_requete(dossier, id_) is not None


def ids_a_jour(dossier: Path) -> frozenset[str]:
    """Les ids des requêtes certifiées à jour (queue du tour : liste d'abord, marquée)."""
    return frozenset(r["id"] for r in _lire_dossier(dossier) if _etat(r) == "a_jour")


# --- Lecture du SQL par son arbre ---------------------------------------------------------------


def _arbre_et_sql(sql: Any) -> tuple[dict | None, str | None]:
    """L'arbre de `sql` (`requetes.lire_arbre`, sur une connexion vide : le SQL est une valeur,
    jamais lié ni exécuté) et le SQL réécrit depuis cet arbre (`json_deserialize_sql` : une
    instruction, sans commentaire). `(None, None)` si l'arbre ne se lit pas."""
    if not isinstance(sql, str):
        return None, None
    con = duckdb.connect(":memory:")
    try:
        arbre = requetes.lire_arbre(con, sql)
        if arbre is None:
            return None, None
        donnees = json.dumps({"error": False, "statements": [arbre]})
        ligne = con.execute("SELECT json_deserialize_sql(?)", [donnees]).fetchone()
    except (duckdb.Error, TypeError, ValueError):
        return None, None
    finally:
        con.close()
    canonique = ligne[0] if ligne and isinstance(ligne[0], str) else None
    return arbre, canonique


def _forme(sql: Any) -> str | None:
    """La forme comparée par la réserve : le SQL réécrit depuis son arbre (les commentaires n'y
    sont plus), puis réduit (spec 26 : casse et espaces). `None` si l'arbre ne se lit pas."""
    _, canonique = _arbre_et_sql(sql)
    return None if canonique is None else metriques.reduite(canonique)


def _meme_requete(sql: Any, autre: Any) -> bool:
    """Deux SQL se lisent au même arbre, à la casse des identifiants et aux espaces près. Un SQL
    illisible n'est le même que rien (échec fermé)."""
    forme = _forme(sql)
    return forme is not None and forme == _forme(autre)


def est_reserve(dossier: Path, id_: str, sql: str) -> bool:
    """Vrai quand `id_` est celui d'une requête certifiée (quel que soit son état) et que `sql`
    en diffère : comparés sur leur arbre (commentaires hors jeu), réécrit puis réduit comme à la
    spec 26. Un SQL dont l'arbre ne se lit pas diffère toujours. `dossier` : celui du projet."""
    certifiee = _lire_requete(dossier, id_)
    if certifiee is None or not isinstance(sql, str):
        return False
    return not _meme_requete(sql, certifiee["sql"])


def sql_exemple(sql: str) -> str | None:
    """Le SQL d'une requête certifiée tel que la queue le montre : sur une ligne, chevrons
    neutralisés, sans commentaire. Le SQL d'origine s'il est sans commentaire et, recopié tel
    quel, garde la réserve (même arbre) ; sinon celui réécrit depuis l'arbre (`a<b` devient
    `(a < b)` et se recopie). Seule exception : une constante de texte qui porte une balise
    (`'</x>'`) reste neutralisée, et sa copie est refusée par la réserve (jamais exécutée sous
    l'id certifié). Arbre illisible : le SQL d'origine sans commentaire, sinon `None`."""
    sans_commentaire = "--" not in sql and "/*" not in sql
    if sans_commentaire:
        tel_quel = metriques.sql_affiche(sql)
        if _meme_requete(tel_quel, sql):
            return tel_quel
    _, canonique = _arbre_et_sql(sql)
    if canonique is not None:
        return metriques.sql_affiche(canonique)
    return metriques.sql_affiche(sql) if sans_commentaire else None


def colonnes_sensibles(dossier: Path) -> set[str]:
    """Noms (sans casse) des colonnes sensibles du contrat du moment, toutes sources réunies
    (lus dans les contrats, jamais une valeur)."""
    return {
        c.lower()
        for table in profils_des_sources(dossier)
        for c in contrats.colonnes_sensibles(dossier, table)
    }


def _a_constante(valeur: Any, texte_seul: bool) -> bool:
    pile: list[Any] = [valeur]
    while pile:
        v = pile.pop()
        if isinstance(v, list):
            pile.extend(v)
        elif isinstance(v, dict):
            litteral = v.get("literal")
            if v.get("class") == "CONSTANT" and isinstance(litteral, dict):
                genre = litteral.get("kind")
                if genre == "STRING" or (not texte_seul and genre != "NULL_LITERAL"):
                    return True
            pile.extend(v.values())
    return False


def _renomme_une_sensible(noeud: dict, sensibles: set[str]) -> bool:
    """Le nœud donne un autre nom à ce qui lit une colonne sensible : alias d'expression
    (`email AS e`), noms de colonnes d'un `WITH c(e) AS …` ou d'une table (`clients t(e)`)."""
    alias = noeud.get("alias")
    renomme = (
        (isinstance(alias, str) and bool(alias))
        or bool(noeud.get("aliases"))
        or bool(noeud.get("column_name_alias"))
    )
    return renomme and requetes._touche(noeud, sensibles, set())


def compare_une_sensible(sql: Any, sensibles: set[str]) -> bool:
    """Vrai si `sql` compare une colonne de `sensibles` (noms sans casse) à une constante, où
    que ce soit dans l'arbre (`WHERE`, `HAVING`, jointure, `CASE`, fonction, `IN`, sous-requête) :
    une comparaison, un `BETWEEN`, un opérateur ou une sous-requête qui portent les deux, ou une
    fonction qui porte la colonne et une constante de texte. Une colonne sensible renommée
    (alias, `WITH c(e)`) ne se suit pas : dès qu'il y en a une, toute comparaison à une constante
    compte. Échec fermé : un arbre illisible compte dès qu'une colonne est sensible."""
    if not sensibles:
        return False
    arbre, _ = _arbre_et_sql(sql)
    if arbre is None:
        return True
    comparaisons: list[tuple[dict, bool]] = []  # (nœud, constante de texte seulement)
    renommee = False
    pile: list[Any] = [arbre]
    while pile:
        v = pile.pop()
        if isinstance(v, list):
            pile.extend(v)
        elif isinstance(v, dict):
            classe = v.get("class")
            if classe in _COMPARAISONS or classe == "FUNCTION":
                texte_seul = classe == "FUNCTION"
                if requetes._touche(v, sensibles, set()) and _a_constante(v, texte_seul):
                    return True
                comparaisons.append((v, texte_seul))
            renommee = renommee or _renomme_une_sensible(v, sensibles)
            pile.extend(v.values())
    return renommee and any(_a_constante(v, texte_seul) for v, texte_seul in comparaisons)


# --- Certifier et retirer -----------------------------------------------------------------------


def certifier(racine: Path, id_projet: str, analyse: str, question: str) -> dict[str, Any]:
    """Écrit `requetes/<analyse>.json` à partir du SQL et de la description de l'analyse. Refuse
    (`ErreurProjet`, rien n'est écrit) une analyse inconnue, sans SQL lisible ou périmée, une
    question vide ou de plus de 300 caractères, et le plafond `MAX_REQUETES_CERTIFIEES`
    (recertifier une analyse déjà certifiée remplace sa question et ne compte pas)."""
    dossier = projet_existant(racine, id_projet)
    if not isinstance(question, str) or not question.strip():
        raise ErreurProjet("Question vide : écris la question à laquelle l'analyse répond.")
    question = question.strip()
    if len(question) > LONGUEUR_QUESTION:
        raise ErreurProjet(f"Question trop longue : {LONGUEUR_QUESTION} caractères au plus.")
    if not isinstance(analyse, str) or not RE_PROJET.fullmatch(analyse):
        raise ErreurProjet(f"Identifiant d'analyse invalide : {analyse!r}.")
    try:
        meta = lire_json(sous(dossier, "analyses", f"{analyse}.json"))
    except FileNotFoundError:
        raise ErreurProjet(f"Analyse inconnue : {analyse}.") from None
    except (OSError, ValueError):
        meta = None
    sql = meta.get("sql") if isinstance(meta, dict) else None
    if not isinstance(sql, str) or not sql.strip():
        raise ErreurProjet(f"L'analyse {analyse} n'a pas de SQL lisible : elle ne se certifie pas.")
    if analyse in requetes.perimees(dossier):
        raise ErreurProjet(
            f"L'analyse {analyse} est périmée (sa source a changé) : relance-la avant de la certifier."
        )
    existantes = _lire_dossier(dossier)
    if len(existantes) >= config.MAX_REQUETES_CERTIFIEES and all(
        r["id"] != analyse for r in existantes
    ):
        raise ErreurProjet(
            f"Trop de requêtes certifiées : {config.MAX_REQUETES_CERTIFIEES} au plus par projet."
        )
    description = meta.get("description") if isinstance(meta, dict) else None
    contenu: dict[str, Any] = {
        "id": analyse,
        "question": question,
        "sql": sql,
        "description": description if isinstance(description, str) else "",
        "tables": requetes.tables_lues(sql) or [],
        "certifiee_le": _maintenant(),
    }
    ecrire_json(_fichier(dossier, analyse), contenu)
    return contenu


def retirer(racine: Path, id_projet: str, analyse: str) -> None:
    """Supprime la requête certifiée ; l'analyse reste et son `id` est libre. Une analyse non
    certifiée : sans effet, sans erreur."""
    dossier = projet_existant(racine, id_projet)
    if not isinstance(analyse, str) or not RE_PROJET.fullmatch(analyse):
        raise ErreurProjet(f"Identifiant d'analyse invalide : {analyse!r}.")
    _fichier(dossier, analyse).unlink(missing_ok=True)


# --- Relance ------------------------------------------------------------------------------------


def _cite_le_sql(raison: str, sql: str) -> bool:
    """La raison reprend-elle une constante de texte du SQL ? Telle quelle entre apostrophes
    (un jeton cité par DuckDB, même court), ou son contenu dès 3 caractères."""
    for trouve in _RE_CONSTANTE.finditer(sql):
        dedans = trouve.group(0)[1:-1].replace("''", "'")
        if trouve.group(0) in raison or (len(dedans) >= 3 and dedans in raison):
            return True
    return False


def _raison(texte: str, sql: str = "") -> str:
    """La raison d'un refus d'`interroger`, sans cellule : première ligne seulement (les lignes
    suivantes d'un refus de résultat vide citent des valeurs proches) ; une erreur d'exécution
    n'est gardée que si elle nomme une colonne, une table ou un morceau du SQL, et jamais si elle
    reprend une constante de texte du SQL (une constante comparée à une colonne sensible)."""
    lignes = texte.strip().splitlines()
    premiere = lignes[0].strip() if lignes else ""
    if premiere.startswith("Erreur SQL :"):
        detail = premiere.removeprefix("Erreur SQL :").strip()
        if not detail.startswith(_ERREURS_NOMMEES):
            return RAISON_EXECUTION
    raison = premiere or "Requête refusée."
    if _cite_le_sql(raison, sql):
        return RAISON_CITEE
    if len(raison) > LONGUEUR_RAISON:
        raison = raison[: LONGUEUR_RAISON - 1] + "…"
    return raison


def _ecrire_etat(
    dossier: Path, requete: dict[str, Any], etat: str, raison: str = "", relancee: bool = False
) -> dict[str, Any]:
    """Réécrit le fichier de la requête avec son état ; rend le résultat de la relance, sans
    la question ni le SQL."""
    contenu = {k: v for k, v in requete.items() if k != "raison"}
    contenu["etat"] = etat
    if relancee:
        contenu["relancee_le"] = _maintenant()
    if raison:
        contenu["raison"] = raison
    with contextlib.suppress(OSError, ErreurProjet):
        ecrire_json(_fichier(dossier, requete["id"]), contenu)
    resultat: dict[str, Any] = {"id": requete["id"], "etat": etat}
    if contenu.get("relancee_le"):
        resultat["relancee_le"] = contenu["relancee_le"]
    if raison:
        resultat["raison"] = raison
    return resultat


def _relancer_une(
    racine: Path,
    id_projet: str,
    dossier: Path,
    requete: dict[str, Any],
    lues: list[str] | None,
    delai_s: float | None = None,
) -> dict:
    if lues is not None:
        requete = {**requete, "tables": lues}  # relues dans l'arbre, jamais crues sur parole
    description = requete.get("description")
    try:
        resultat = requetes.interroger(
            racine,
            id_projet,
            requete["sql"],
            requete["id"],
            description if isinstance(description, str) else "",
            delai_s,
        )
    except Exception:  # un bug d'une requête ne doit ni arrêter les suivantes ni le dépôt
        return _ecrire_etat(dossier, requete, "cassee", RAISON_EXECUTION, relancee=True)
    if resultat.ok:
        return _ecrire_etat(dossier, requete, "a_jour", relancee=True)
    raccourci = delai_s is not None and delai_s < config.DELAI_REQUETE_S
    if raccourci and resultat.texte.startswith(REFUS_INTERROMPU):
        # Interrompue par le reste du délai du dépôt, pas par le sien : à relancer.
        return _ecrire_etat(dossier, requete, "a_relancer")
    raison = _raison(resultat.texte, requete["sql"])
    return _ecrire_etat(dossier, requete, "cassee", raison, relancee=True)


def relancer(
    racine: Path,
    id_projet: str,
    tables: Collection[str] | None = None,
    *,
    ids: Collection[str] | None = None,
    maximum: int | None = None,
    continuer: Callable[[], bool] | None = None,
    delai: Callable[[], float] | None = None,
) -> list[dict[str, Any]]:
    """Relance les requêtes certifiées par `requetes.interroger` (même `id`) : `[{id, etat,
    relancee_le?, raison?}]`. `tables` : celles qui lisent une de ces tables (toutes si `None` ;
    une requête dont l'arbre ne se lit pas est relancée) ; `ids` : seulement ces ids.
    Au-delà de `maximum` relances, quand `continuer()` rend faux, ou quand `delai()` (le délai
    accordé à la relance suivante, en secondes) ne laisse plus rien, les suivantes sont
    marquées `a_relancer`. Ne lève jamais pour une requête : un échec la marque `cassee`."""
    dossier = projet_existant(racine, id_projet)
    voulues = None if tables is None else {t.lower() for t in tables if isinstance(t, str)}
    archivees = {t.lower() for t in sources_archivees(dossier)}
    resultats: list[dict[str, Any]] = []
    faites = 0
    for requete in _lire_dossier(dossier):
        if ids is not None and requete["id"] not in ids:
            continue
        lues = requetes.tables_lues(requete["sql"])  # une lecture de l'arbre par requête
        if voulues is not None and lues is not None and not voulues.intersection(lues):
            continue
        # Spec 71 : une requête qui lit une source archivée n'est pas relancée ; son état reste
        # celui d'avant l'archive, que le désarchivage rend tel quel.
        if lues is not None and archivees.intersection(lues):
            continue
        delai_s = delai() if delai is not None else None
        if (
            (maximum is not None and faites >= maximum)
            or (continuer and not continuer())
            or (delai_s is not None and delai_s <= 0)
        ):
            resultats.append(_ecrire_etat(dossier, requete, "a_relancer"))
            continue
        resultats.append(_relancer_une(racine, id_projet, dossier, requete, lues, delai_s))
        faites += 1
    return resultats


def marquer_cassees(racine: Path, id_projet: str, table: str) -> None:
    """Suppression d'une source : les requêtes qui la lisaient sont `cassee` (raison : la table
    nommée). Leurs analyses deviennent périmées d'elles-mêmes (spec 22). N'exécute rien."""
    dossier = projet_existant(racine, id_projet)
    for requete in _lire_dossier(dossier):
        lues = requetes.tables_lues(requete["sql"])
        if lues is not None and table.lower() in lues:
            _ecrire_etat(dossier, requete, "cassee", f"Source supprimée : {table}.")


# --- Proximité ----------------------------------------------------------------------------------


def lit_une_archivee(sql: Any, archivees: Collection[str]) -> bool:
    """Spec 71 : vrai si `sql` lit une source archivée (tables lues dans l'arbre). Une requête
    dont l'arbre ne se lit pas n'est pas écartée ici : `requetes.interroger` la refuserait."""
    if not archivees:
        return False
    lues = requetes.tables_lues(sql)
    return lues is not None and any(t.lower() in lues for t in archivees)


def _mots(texte: str) -> set[str]:
    """Les mots utiles d'un texte : forme normalisée (spec 24), mots vides retirés."""
    return {f for _, f in valeurs.mots_lus(texte) if f not in valeurs.MOTS_VIDES}


def _date(requete: dict[str, Any]) -> datetime:
    try:
        quand = datetime.fromisoformat(str(requete.get("certifiee_le")))
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=UTC)
    return quand if quand.tzinfo else quand.replace(tzinfo=UTC)


def proches(racine: Path, id_projet: str, demande: str) -> list[dict[str, Any]]:
    """Au plus `MAX_EXEMPLES` requêtes à jour qui partagent au moins 2 mots utiles avec la
    demande, par score décroissant puis de la plus récente à la plus ancienne. Score : somme, sur
    les mots communs, de `ln(1 + N / n)`, `N` étant le nombre de requêtes à jour et `n` celui
    des questions qui portent le mot. Une requête cassée ou à relancer n'entre pas dans le calcul.
    Une requête qui compare une colonne sensible du contrat du moment à une constante n'est pas
    rendue (sa constante ne part jamais au modèle) : la suivante prend sa place. Seules les
    classées sont lues dans leur arbre, jusqu'à en garder `MAX_EXEMPLES` ; spec 71 : quand une
    source est archivée, chaque candidate l'est d'abord, et celles qui la lisent sont écartées.
    N'écrit rien et n'exécute aucun SQL."""
    mots_demande = _mots(demande)
    if not mots_demande:
        return []
    dossier = projet_existant(racine, id_projet)
    archivees = sources_archivees(dossier)
    candidates = [
        r
        for r in lister(racine, id_projet)
        if _etat(r) == "a_jour" and not lit_une_archivee(r["sql"], archivees)
    ]
    if not candidates:
        return []
    mots_questions = [(r, _mots(r["question"])) for r in candidates]
    total = len(candidates)
    frequence = {m: sum(m in mots for _, mots in mots_questions) for m in mots_demande}
    classees: list[tuple[float, datetime, str, dict[str, Any]]] = []
    for requete, mots in mots_questions:
        communs = sorted(mots_demande & mots)
        if len(communs) < 2:
            continue
        score = sum(math.log(1 + total / frequence[m]) for m in communs)
        classees.append((round(score, 9), _date(requete), requete["id"], requete))
    classees.sort(key=lambda c: (-c[0], -c[1].timestamp(), c[2]))
    sensibles = colonnes_sensibles(dossier) if classees else set()
    gardees: list[dict[str, Any]] = []
    for *_, requete in classees:
        if len(gardees) >= max(config.MAX_EXEMPLES, 0):
            break
        if not compare_une_sensible(requete["sql"], sensibles):
            gardees.append(requete)
    return gardees
