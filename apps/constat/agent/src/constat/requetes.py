"""Outil `interroger` (spec 02, décision 0001) : une requête `SELECT` sur les sources d'un projet.

Déroulé d'un appel :

1. Ids validés (projet existant, analyse en kebab-case) ; aucun accès disque avant.
2. Connexion DuckDB en mémoire, ouverte pour cet appel seulement. Le code charge chaque source
   que la requête cite dans sa table (toutes si la liste ne se calcule pas, spec 22), puis
   verrouille la connexion : plus d'accès aux fichiers ni au réseau, plus
   d'extension, mémoire et threads limités, configuration figée.
3. Le SQL du modèle est découpé par `extract_statements` sur la connexion verrouillée : il faut
   exactement une instruction de type `SELECT`, exécutée telle quelle (jamais concaténée).
4. Un minuteur interrompt la requête au-delà du délai. Le résultat est plafonné en lignes.
5. Réussite : `analyses/<id>.csv` (UTF-8, virgule, point décimal) et `analyses/<id>.json`.
"""

import contextlib
import csv
import hashlib
import io
import json
import math
import re
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence, Set
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal
from functools import cached_property, lru_cache
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING, Any

import duckdb

from constat import avertissements as registre
from constat import config, contrats, controles, journal, valeurs

if TYPE_CHECKING:  # spec 50 : `compilation` importe ce module
    from constat.compilation import Compilee
from constat.evenements import sous_apercu
from constat.projets import (
    LIGNES_ILLISIBLES,
    RE_PROJET,
    RE_TABLE,
    ErreurProjet,
    ecrire,
    ecrire_json,
    empreinte_source,
    lignes_illisibles,
    lire_json,
    profils_des_sources,
    projet_existant,
    sources_archivees,
    sous,
)
from constat.resultat import Resultat, nettoye, sans_chemins

LONGUEUR_CELLULE_APERCU = 60
LONGUEUR_ERREUR = 500
# Spec 08 : valeur d'une colonne sensible dans l'aperçu ou un message d'erreur.
MASQUE = "•••"
LIGNE_MASQUE = "Valeurs masquées (colonne sensible). Agrège plutôt : count, sum, avg."


def _guillemets(nom: str) -> str:
    return '"' + nom.replace('"', '""') + '"'


def _noms_base_table(valeur: Any) -> set[str]:
    """Noms (sans casse) de toutes les `BASE_TABLE` sous `valeur`."""
    noms: set[str] = set()
    pile: list[Any] = [valeur]
    while pile:
        v = pile.pop()
        if isinstance(v, list):
            pile.extend(v)
        elif isinstance(v, dict):
            nom = v.get("table_name")
            if v.get("type") == "BASE_TABLE" and isinstance(nom, str):
                noms.add(nom.lower())
            pile.extend(v.values())
    return noms


def _tables_citees(arbre: dict | None) -> set[str] | None:
    """Spec 22 : les tables que l'arbre cite (`BASE_TABLE`, sous-requêtes et `WITH` compris),
    sans casse ; `None` sans arbre. Tirées de l'arbre, jamais d'une fonction de DuckDB qui lie
    la requête : elle ouvrirait le fichier ou l'adresse d'un `read_csv` du modèle avant le
    verrou. Un nom de `WITH` n'est retiré que si son propre corps ne le cite pas : dans le corps
    d'une CTE non récursive, son nom désigne la table de base. En cas de doute (`WITH
    RECURSIVE`, que l'arbre ne distingue pas), la table reste citée : une source de trop est
    sans danger, une source oubliée casse la requête."""
    if arbre is None:
        return None
    retires: set[str] = set()
    pile: list[Any] = [arbre]
    while pile:
        valeur = pile.pop()
        if isinstance(valeur, list):
            pile.extend(valeur)
        elif isinstance(valeur, dict):
            carte = valeur.get("cte_map")
            entrees = carte.get("map") if isinstance(carte, dict) else None
            for entree in entrees if isinstance(entrees, list) else []:
                nom = entree.get("key") if isinstance(entree, dict) else None
                if isinstance(nom, str) and nom.lower() not in _noms_base_table(
                    entree.get("value")
                ):
                    retires.add(nom.lower())
            pile.extend(valeur.values())
    return _noms_base_table(arbre) - retires


def raison_archivee(table: str) -> str:
    """Spec 71 : la raison du refus d'une source archivée, sans le préfixe « Refusé : » (la
    compilation d'une mesure l'ajoute elle-même)."""
    return (
        f"la source {table} est archivée, elle n'est plus interrogeable. "
        "Dis à l'utilisateur qu'elle n'est pas disponible ; il peut la désarchiver."
    )


def refus_archivee(table: str) -> str:
    """Spec 71 : le refus d'une requête qui lit une source archivée. Texte fixe : le nom de la
    table (celui de son profil) et rien d'autre, ni SQL, ni valeur, ni erreur de DuckDB."""
    return f"Refusé : {raison_archivee(table)}"


def archivees_lues(dossier: Path, citees: set[str] | None) -> list[str]:
    """Spec 71 : les sources archivées parmi les tables `citees` (sans casse), triées, sous le
    nom de leur profil ; aucune si `citees` est `None` (arbre illisible : la table archivée,
    jamais chargée, manque alors à la connexion)."""
    if not citees:
        return []
    return sorted(t for t in sources_archivees(dossier) if t.lower() in citees)


def _charger_sources(
    con: duckdb.DuckDBPyConnection,
    dossier: Path,
    citees: set[str] | None,
    *,
    sans_archivees: bool = False,
) -> list[str]:
    """Une table par source normalisée (`sources/<table>.csv`), désignée par son profil.
    Spec 22 : seules les tables `citees`, toutes si `None` (arbre illisible) ; types décidés
    sur tout le fichier (`sample_size = -1`), comme au dépôt. Rend les tables chargées.
    Spec 71 : `sans_archivees` (le SQL de `interroger`) ne charge jamais une source archivée,
    même citée ou avec un arbre illisible. Les contrôles du code (qualité, métriques) la
    chargent : ils n'écrivent pas un état que l'archive aurait faussé."""
    sources = sous(dossier, "sources")
    if not sources.is_dir():
        return []
    archivees = sources_archivees(dossier) if sans_archivees else frozenset()
    chargees = []
    for fichier in sorted(sources.glob("*.profil.json")):
        table = lire_json(fichier).get("table")
        if not isinstance(table, str) or not RE_TABLE.fullmatch(table):
            continue
        if (citees is not None and table not in citees) or table in archivees:
            continue
        donnees = sous(dossier, "sources", f"{table}.csv")
        if donnees.is_file():
            con.execute(
                f"CREATE TABLE {_guillemets(table)} AS "
                "SELECT * FROM read_csv(?, header=true, sample_size=-1)",
                [str(donnees)],
            )
            chargees.append(table)
    return chargees


def _empreintes(dossier: Path, tables: list[str]) -> dict[str, str]:
    """Spec 22 : `{table: empreinte}` des sources lues (règle de `projets.empreinte_source`)."""
    profils = profils_des_sources(dossier)
    empreintes = {t: empreinte_source(dossier, t, profils[t]) for t in tables if t in profils}
    return {t: e for t, e in empreintes.items() if e is not None}


# Spec 26 : lignes de métrique sous l'aperçu, au plus (une ligne d'écart cite 600 caractères de
# définition ; la méta garde tous les ids).
MAX_LIGNES_METRIQUES = 5


def _metriques_reconnues(
    racine: Path, projet: str, sql: str, arbre: dict | None, colonnes: list[str]
) -> tuple[list[str], list[str]]:
    """Spec 26 : `(ids reconnus, lignes sous l'aperçu)` des métriques valides dont la table est
    citée par l'arbre. Un contrôle qui ne sait pas se tait : sans arbre (toutes les tables
    chargées), ou si les métriques ne se lisent pas, rien."""
    if arbre is None:
        return [], []
    from constat import metriques  # import différé : ce module importe celui-ci

    try:
        lues = _tables_citees(arbre) or set()
        candidates = [m for m in metriques.lire(racine, projet) if m["table"] in lues]
        ids, ecarts = metriques.reconnues(sql, colonnes, candidates)
    except (ErreurProjet, OSError, ValueError, KeyError, TypeError, duckdb.Error):
        return [], []
    lignes = [f"Métrique reconnue : {id_}" for id_ in ids] + ecarts
    return ids, lignes[:MAX_LIGNES_METRIQUES]


def perimees(dossier: Path) -> dict[str, list[str]]:
    """Spec 22 : `{id d'analyse: tables en cause}` des analyses périmées, celles dont une
    source a disparu ou porte une autre empreinte que celle notée au calcul. Une analyse sans
    `sources` (calculée avant la spec 22) n'est pas contrôlée."""
    analyses = sous(dossier, "analyses")
    if not analyses.is_dir():
        return {}
    profils = profils_des_sources(dossier)
    actuelles: dict[str, str | None] = {}
    resultat: dict[str, list[str]] = {}
    for chemin in sorted(analyses.glob("*.json")):
        if not RE_PROJET.fullmatch(chemin.stem):
            continue
        try:
            sources = lire_json(chemin).get("sources")
        except (OSError, ValueError, AttributeError):
            continue
        if not isinstance(sources, dict):
            continue
        en_cause = []
        for table, empreinte in sorted(sources.items()):
            if table not in actuelles:
                profil = profils.get(table)
                actuelles[table] = (
                    None if profil is None else empreinte_source(dossier, table, profil)
                )
            if actuelles[table] is None or actuelles[table] != empreinte:
                en_cause.append(table)
        if en_cause:
            resultat[chemin.stem] = en_cause
    return resultat


def _valeurs_sensibles(
    con: duckdb.DuckDBPyConnection, dossier: Path, tables: list[str]
) -> tuple[set[str], bool]:
    """Spec 08 : les valeurs distinctes des colonnes sensibles du contrat, écrites comme une
    cellule d'analyse, et si une source qui en porte ne se lit pas. Lues avant le verrou (seul
    SQL du code, jamais celui du modèle). Spec 22 : une source non chargée (non citée) est lue
    dans son fichier, pour que le masquage par la valeur couvre une copie de ses valeurs dans
    une autre table. Échec fermé : fichier absent ou illisible, l'appelant verrouille tout."""
    valeurs: set[str] = set()
    illisible = False
    for table in profils_des_sources(dossier):
        if table in tables:
            lecture, parametres = _guillemets(table), []
        else:
            lecture = "read_csv(?, header=true, sample_size=-1)"
            parametres = [str(sous(dossier, "sources", f"{table}.csv"))]
        for colonne in contrats.colonnes_sensibles(dossier, table):
            c = _guillemets(colonne)
            try:
                lignes = con.execute(
                    f"SELECT DISTINCT {c} FROM {lecture} WHERE {c} IS NOT NULL", parametres
                ).fetchall()
            except duckdb.BinderException:
                continue  # colonne du contrat absente de la source : rien à masquer
            except duckdb.Error:
                illisible = True  # fichier absent ou illisible : ses valeurs restent inconnues
                break
            for (valeur,) in lignes:
                texte = _texte_cellule(valeur)
                valeurs.add(texte)
                # Spec 109 : une analyse d'avant écrit encore minuit en entier.
                if isinstance(valeur, date) and "T" not in texte:
                    valeurs.add(f"{texte}T00:00:00")
    valeurs.discard("")
    return valeurs, illisible


# Spec 109 : dix affichages à l'ouverture d'une conversation, c'est dix fois les mêmes valeurs. Celles
# du dernier projet lu sont gardées tant qu'aucun fichier de `sources/` ne change.
_VERROU_SENSIBLES = threading.Lock()
_DERNIERES_SENSIBLES: dict[Path, tuple[object, frozenset[str]]] = {}


def _etat_des_sources(dossier: Path) -> tuple[tuple[str, int, int, int], ...] | None:
    """Nom, date, taille et numéro de chaque fichier de `sources/` (données, profils, contrats) :
    `ecrire` remplace un fichier d'un bloc, donc tout changement s'y voit. `None` si le dossier
    manque ou change pendant la lecture ; les fichiers temporaires d'`ecrire` ne comptent pas."""
    try:
        etats = [
            (f.name, f.stat())
            for f in sous(dossier, "sources").iterdir()
            if not f.name.startswith(".")
        ]
    except OSError:
        return None
    return tuple(sorted((nom, e.st_mtime_ns, e.st_size, e.st_ino) for nom, e in etats))


def _sensibles_du_projet(
    con: duckdb.DuckDBPyConnection, dossier: Path
) -> tuple[frozenset[str], bool]:
    """`_valeurs_sensibles` de toutes les sources, lues une fois. Une lecture incomplète, ou pendant
    laquelle un fichier a changé, n'est pas gardée."""
    with _VERROU_SENSIBLES:
        etat = _etat_des_sources(dossier)
        gardees = _DERNIERES_SENSIBLES.get(dossier)
        if etat is not None and gardees is not None and gardees[0] == etat:
            return gardees[1], False
        valeurs, illisible = _valeurs_sensibles(con, dossier, [])
        gelees = frozenset(valeurs)
        if gardees is not None and gardees[1] == gelees:
            # Le même objet : les fonctions `_…_partagees` compareraient sinon les deux en entier à
            # chaque texte masqué (2 ms pour 80 000 valeurs).
            gelees = gardees[1]
        _DERNIERES_SENSIBLES.clear()
        if not illisible and etat is not None and _etat_des_sources(dossier) == etat:
            _DERNIERES_SENSIBLES[dossier] = (etat, gelees)
        return gelees, illisible


def _nombres(sensibles: Iterable[str]) -> frozenset[str]:
    return frozenset(n for v in sensibles if (n := _nombre(v)) is not None)


def _masquer_lignes(
    lignes: list[list[str]], sensibles: Set[str], nombres: Set[str] | None = None
) -> tuple[list[list[str]], bool]:
    """Cellules égales à une valeur sensible remplacées par `MASQUE` ; dit si l'une l'a été.
    `nombres` : `_nombres(sensibles)`, si l'appelant l'a déjà."""
    if not sensibles:
        return lignes, False
    nombres = _nombres(sensibles) if nombres is None else nombres
    masquees = [
        [MASQUE if c in sensibles or _nombre(c) in nombres else c for c in ligne]
        for ligne in lignes
    ]
    return masquees, masquees != lignes


def _nombre(texte: str) -> str | None:
    """Écriture normalisée d'un nombre fini (`48213.400` et `48213.4` s'égalent), sinon None."""
    try:
        valeur = Decimal(texte)
    except ArithmeticError:
        return None
    return format(valeur.normalize(), "f") if valeur.is_finite() else None


def _longues(sensibles: Iterable[str]) -> list[str]:
    """Les valeurs qu'un texte libre masque, dans l'ordre où elles se remplacent."""
    return sorted((v for v in sensibles if len(v) >= 3), key=len, reverse=True)


def _masquer_texte(texte: str, sensibles: Set[str]) -> str:
    """Valeurs sensibles de 3 caractères ou plus retirées d'un message (les plus longues d'abord)."""
    return _remplacer(texte, _longues(sensibles))


def _remplacer(texte: str, longues: Sequence[str]) -> str:
    for valeur in longues:
        texte = texte.replace(valeur, MASQUE)
    return texte


def _taire(texte: str, constante: str) -> str:
    """La constante d'une requête, retirée sans casse ; un nombre, seulement s'il n'en coupe pas un plus
    long (« 100 » n'est pas dans « 1000 », mais il est dans « lot_100 »)."""
    motif = re.escape(constante)
    if _nombre(constante) is not None:
        motif = rf"(?<!\d)(?<!\d\.){motif}(?!\d|\.\d)"
    return re.sub(motif, MASQUE, texte, flags=re.IGNORECASE)


def _masquer_tout(lignes: list[list[str]]) -> list[list[str]]:
    """Aperçu verrouillé : chaque cellule vaut `MASQUE`, vides comprises."""
    return [[MASQUE] * len(ligne) for ligne in lignes]


# --- Spec 08, règle « par la requête » ----------------------------------------------------------
# Liste blanche : ce que le parcours ne reconnaît pas verrouille l'aperçu.

ERREUR_VERROUILLEE = (
    f"Erreur SQL : message masqué ({MASQUE}), la requête touche une colonne sensible."
)
# Erreurs de syntaxe et de liaison : elles ne citent que la requête, jamais une donnée.
_ERREURS_LISIBLES = (duckdb.ParserException, duckdb.BinderException, duckdb.CatalogException)
_AGREGATS_PERMIS = frozenset({"count", "count_star", "sum", "avg"})
# Agrégats qui rendent une valeur : suivis d'un calcul (autre que `round`), ils la décalent.
_AGREGATS_DE_VALEUR = frozenset({"sum", "avg"})
# Expressions qui calculent et dont les enfants se parcourent ; toute autre classe verrouille.
_CALCULS = frozenset(
    {"FUNCTION", "CAST", "CASE", "COMPARISON", "CONJUNCTION", "OPERATOR", "BETWEEN"}
    | {"WINDOW", "SUBQUERY", "COLLATE"}
)
_FILTRES = frozenset({"where_clause", "having", "qualify"})
_TABLES_PERMISES = frozenset({"BASE_TABLE", "SUBQUERY", "JOIN", "EMPTY"})


class _VerrouError(Exception):
    """Forme que l'analyse ne sait pas juger, ou qui verrouille à elle seule."""


def _noms_de_tables(valeur: Any, noms: set[str]) -> set[str]:
    """Tables, alias de table et noms de `WITH` de l'arbre, sans casse."""
    if isinstance(valeur, list):
        for element in valeur:
            _noms_de_tables(element, noms)
    elif isinstance(valeur, dict):
        if "sample" in valeur and "class" not in valeur:
            noms.update(
                v.lower() for k in ("alias", "table_name") if isinstance(v := valeur.get(k), str)
            )
        if "key" in valeur and "value" in valeur and isinstance(valeur["key"], str):
            noms.add(valeur["key"].lower())
        for enfant in valeur.values():
            _noms_de_tables(enfant, noms)
    noms.discard("")
    return noms


def _touche(valeur: Any, sensibles: set[str], tables: set[str]) -> bool:
    """Spec 08, erreurs : la requête touche-t-elle une donnée sensible, filtres et agrégats
    compris ? Nom d'une colonne sensible, table prise comme valeur, `*`, `COLUMNS`, position,
    table renommée colonne par colonne."""
    if isinstance(valeur, list):
        return any(_touche(v, sensibles, tables) for v in valeur)
    if not isinstance(valeur, dict):
        return False
    classe = valeur.get("class")
    if classe in ("STAR", "POSITIONAL_REFERENCE"):
        return True
    noms = valeur.get("column_names") if classe == "COLUMN_REF" else None
    if isinstance(noms, list) and noms and str(noms[-1]).lower() in sensibles | tables:
        return True
    if valeur.get("type") == "BASE_TABLE" and valeur.get("column_name_alias"):
        return True
    return any(_touche(v, sensibles, tables) for v in valeur.values())


class _Lecture:
    """Parcours de l'arbre de `json_serialize_sql`, hors filtres : la requête cite-t-elle une
    donnée sensible, calcule-t-elle ? Rien n'est suivi colonne par colonne."""

    def __init__(self, sensibles: set[str], tables: set[str]) -> None:
        self.sensibles = sensibles
        self.tables = tables
        self.cite = False
        self.calcule = False
        self.calcule_hors_arrondi = False
        self.agrege = False  # colonne sensible en argument direct de `sum` ou `avg`
        self.somme = False  # un `sum`, quel que soit son argument
        self.jointure = False  # une jointure peut répéter les lignes : n fois la valeur
        self.niveau = 0  # profondeur de la requête en cours de lecture
        self.imbriquee = False  # sous-requête ou CTE : `GROUPING SETS` y répète les lignes

    @property
    def verrou(self) -> bool:
        return (
            (self.cite and self.calcule)
            or (self.agrege and self.calcule_hors_arrondi)
            # `sum` sur des lignes qu'une jointure ou une requête imbriquée a pu répéter : la
            # donnée sensible peut lui arriver sous un autre nom, citée ou agrégée ligne à ligne.
            or (self.somme and (self.agrege or self.cite) and (self.jointure or self.imbriquee))
        )

    def calcul(self, e: dict) -> None:
        self.calcule = True
        if str(e.get("function_name", "")).lower() != "round":
            self.calcule_hors_arrondi = True

    def parcourir(self, valeur: Any) -> None:
        """Aiguille chaque objet reconnu ; descend dans le reste."""
        if isinstance(valeur, list):
            for element in valeur:
                self.parcourir(element)
        elif isinstance(valeur, dict):
            if "class" in valeur:
                self.expression(valeur)
            elif str(valeur.get("type", "")).endswith("_NODE"):
                self.requete(valeur)
            elif "sample" in valeur and "type" in valeur:
                self.table(valeur)
            else:
                for enfant in valeur.values():
                    self.parcourir(enfant)

    def requete(self, noeud: dict) -> None:
        if noeud.get("type") == "SET_OPERATION_NODE":
            self.calcul(noeud)
        elif noeud.get("type") != "SELECT_NODE":
            raise _VerrouError
        self.niveau += 1
        self.imbriquee = self.imbriquee or self.niveau > 1
        for cle, valeur in noeud.items():
            if cle == "from_table":
                self.table(valeur)
            elif cle not in _FILTRES:
                self.parcourir(valeur)
        self.niveau -= 1

    def table(self, table: Any) -> None:
        if not isinstance(table, dict) or table.get("type") not in _TABLES_PERMISES:
            raise _VerrouError  # SUMMARIZE, DESCRIBE, fonction de table, VALUES, PIVOT…
        if table.get("column_name_alias") and table["type"] == "BASE_TABLE":
            raise _VerrouError  # `clients AS t(x)` : le nom sensible n'est plus cité
        self.jointure = self.jointure or table["type"] == "JOIN"
        for cle, valeur in table.items():
            if cle != "condition":  # condition de jointure : un filtre
                self.parcourir(valeur)

    def expression(self, e: dict) -> None:
        classe = e.get("class")
        if classe == "COLUMN_REF":
            self.colonne(e, citer=True)
        elif classe in ("STAR", "POSITIONAL_REFERENCE"):
            self.cite = True
            self.parcourir(e.get("replace_list"))
            self.parcourir(e.get("expr"))
        elif classe == "FUNCTION" and _agregat_permis(e):
            self.agregat(e)
        elif classe in _CALCULS:
            self.calcul(e)
            self.parcourir([v for k, v in e.items() if k != "filter"])  # FILTER : un filtre
        elif classe == "TYPE":  # type d'un CAST : ses paramètres seulement
            self.parcourir(e.get("children"))
        elif classe != "CONSTANT":
            raise _VerrouError

    def colonne(self, e: dict, citer: bool) -> None:
        noms = e.get("column_names")
        if not isinstance(noms, list) or not noms or not isinstance(noms[-1], str):
            raise _VerrouError
        nom = noms[-1].lower()
        if nom in self.tables:
            raise _VerrouError  # une table ou un alias de table pris comme valeur
        if citer and nom in self.sensibles:
            self.cite = True

    def agregat(self, e: dict) -> None:
        """`count`, `sum`, `avg` : une colonne en argument direct n'est pas citée, mais
        `sum` ou `avg` d'une colonne sensible est noté (agrégat puis calcul)."""
        fonction = str(e.get("function_name")).lower()
        self.somme = self.somme or fonction == "sum"
        de_valeur = fonction in _AGREGATS_DE_VALEUR
        for argument in e.get("arguments") or []:
            expression = argument.get("expression", argument)
            if isinstance(expression, dict) and expression.get("class") == "COLUMN_REF":
                self.colonne(expression, citer=False)
                nom = str(expression["column_names"][-1]).lower()
                self.agrege = self.agrege or (de_valeur and nom in self.sensibles)
            else:
                self.parcourir(expression)
        self.parcourir(e.get("order_bys"))


def _agregat_permis(e: dict) -> bool:
    nom = e.get("function_name")
    return (
        isinstance(nom, str)
        and nom.lower() in _AGREGATS_PERMIS
        and not e.get("schema")
        and not e.get("catalog")
        and not e.get("is_operator")
        and not e.get("export_state")
    )


def _colonnes_sensibles(dossier: Path, tables: list[str]) -> set[str]:
    """Noms des colonnes sensibles du contrat de chaque source, sans casse."""
    return {c.lower() for table in tables for c in contrats.colonnes_sensibles(dossier, table)}


def lire_arbre(con: duckdb.DuckDBPyConnection, sql: str) -> dict | None:
    """Spec 22 : l'arbre de l'unique instruction `SELECT` (`json_serialize_sql`), ou `None`
    s'il ne se lit pas (requête illisible, vide, plusieurs instructions, autre chose qu'un
    `SELECT`). Seule fonction qui lit l'arbre : masquage (spec 08), tables lues (22)…"""
    try:
        ligne = con.execute("SELECT json_serialize_sql(?)", [sql]).fetchone()
        arbre = json.loads(ligne[0]) if ligne else None
    except Exception:
        return None  # erreur DuckDB, JSON inattendu, arbre trop profond…
    if not isinstance(arbre, dict) or arbre.get("error") is not False:
        return None
    instructions = arbre.get("statements")
    if not isinstance(instructions, list) or len(instructions) != 1:
        return None
    instruction = instructions[0]
    return instruction if isinstance(instruction, dict) else None


def arbre_de(sql: str) -> dict | None:
    """`lire_arbre` sur une connexion vide : le SQL est une valeur, jamais lié ni exécuté."""
    con = duckdb.connect(":memory:")
    try:
        return lire_arbre(con, sql)
    finally:
        con.close()


def tables_lues(sql: str) -> list[str] | None:
    """Spec 30 : les tables que cite `sql` (sans casse, triées), lues dans l'arbre (`arbre_de`).
    `None` si l'arbre ne se lit pas."""
    citees = _tables_citees(arbre_de(sql)) if isinstance(sql, str) else None
    return None if citees is None else sorted(citees)


def _lire_requete(arbre: dict | None, colonnes: set[str], tables: list[str]) -> tuple[bool, bool]:
    """Spec 08 : (aperçu verrouillé, erreur d'exécution fixe). Sans colonne sensible, rien à
    juger. Sans arbre, ou tout échec de l'analyse, donne les deux."""
    if not colonnes:
        return False, False
    if arbre is None:
        return True, True
    try:
        noms = _noms_de_tables(arbre, {t.lower() for t in tables})
        lecture = _Lecture(colonnes, noms)
        lecture.parcourir(arbre)
        verrou = lecture.verrou
        return verrou, verrou or _touche(arbre, colonnes, noms)
    except Exception:
        return True, True  # _VerrouError, JSON inattendu, arbre trop profond…


def _verrouiller(con: duckdb.DuckDBPyConnection) -> None:
    """Ordre vérifié sur DuckDB 2.0 : le verrou de la configuration vient en dernier."""
    con.execute("SET enable_external_access = false")
    con.execute("SET autoload_known_extensions = false")
    con.execute("SET autoinstall_known_extensions = false")
    con.execute("SET allow_community_extensions = false")  # spec 22
    con.execute(f"SET memory_limit = '{int(config.MEMOIRE_REQUETE_MO)}MB'")
    con.execute(f"SET threads = {int(config.THREADS_REQUETE)}")
    con.execute("SET lock_configuration = true")


def _texte_cellule(valeur: Any) -> str:
    """Cellule écrite dans le CSV : point décimal, dates ISO, vide pour NULL. Minuit pile s'écrit
    comme une date : `date_trunc` rend un horodatage, et le moteur n'y verrait pas une période."""
    if valeur is None:
        return ""
    if isinstance(valeur, bool):
        return "true" if valeur else "false"
    if isinstance(valeur, float):
        if not math.isfinite(valeur):
            return ""
        return f"{valeur:.15g}"
    if isinstance(valeur, Decimal):
        return format(valeur, "f")
    if isinstance(valeur, datetime) and valeur.tzinfo is None and valeur.time() == time.min:
        return valeur.date().isoformat()
    if isinstance(valeur, date | datetime | time):
        return valeur.isoformat()
    return str(valeur)


def _csv(colonnes: list[str], lignes: list[list[str]]) -> str:
    tampon = io.StringIO()
    ecrivain = csv.writer(tampon, lineterminator="\n")
    ecrivain.writerow(colonnes)
    ecrivain.writerows(lignes)
    return tampon.getvalue()


def _court(texte: str, limite: int) -> str:
    return texte if len(texte) <= limite else texte[: limite - 1] + "…"


def _erreur(erreur: Exception, racine: Path, sensibles: set[str] | None = None) -> str:
    """Message DuckDB sans chemin du poste ni valeur sensible (retirés avant la coupe), coupé."""
    texte = _masquer_texte(sans_chemins(str(erreur), racine), sensibles or set())
    return _court(texte or type(erreur).__name__, LONGUEUR_ERREUR)


# Début du refus d'une requête interrompue par son délai (spec 32 : elle ne prend pas le motif
# `sql` dans le journal).
DEBUT_INTERROMPUE = "Requête interrompue"


def _executer(
    con: duckdb.DuckDBPyConnection,
    sql: str,
    delai_s: float,
    racine: Path,
    sensibles: set[str] | None = None,
    erreur_fixe: bool = False,
) -> tuple[list[str], list[tuple[Any, ...]]] | str:
    """Colonnes et lignes (au plus `MAX_LIGNES_ANALYSE + 1`), ou un message de refus.
    `erreur_fixe` (spec 08) : une erreur d'exécution donne un message fixe."""
    try:
        instructions = duckdb.extract_statements(sql)
    except duckdb.Error as erreur:
        return f"Requête illisible : {_erreur(erreur, racine, sensibles)}"
    if len(instructions) != 1:
        return (
            f"Refusé : {len(instructions)} instruction(s) reçue(s). "
            "Envoie une seule instruction SELECT (un WITH ... SELECT compte)."
        )
    instruction = instructions[0]
    if instruction.type != duckdb.StatementType.SELECT:
        return (
            f"Refusé : instruction de type {instruction.type.name}. "
            "Seule une instruction SELECT est permise (lecture seule)."
        )
    minuteur = threading.Timer(delai_s, con.interrupt)
    minuteur.start()
    try:
        curseur = con.execute(instruction)
        colonnes = [str(d[0]) for d in curseur.description or []]
        lignes = curseur.fetchmany(config.MAX_LIGNES_ANALYSE + 1)
    except duckdb.InterruptException:
        return (
            f"{DEBUT_INTERROMPUE} : délai de {delai_s:g} s dépassé. "
            "Simplifie-la (agrégats, filtres) avant de la relancer."
        )
    except duckdb.Error as erreur:
        if erreur_fixe and not isinstance(erreur, _ERREURS_LISIBLES):
            return ERREUR_VERROUILLEE  # elle pourrait citer une valeur transformée
        return f"Erreur SQL : {_erreur(erreur, racine, sensibles)}"
    finally:
        minuteur.cancel()
    return colonnes, lignes


def _compiler(dossier: Path, sql: str | None, mesure: Mapping[str, Any]) -> "Compilee | str":
    """Spec 50 : la mesure compilée, ou le texte du refus. `sql` et `mesure` s'excluent ; une
    mesure n'est lue que si `config.MESURE_COMPILEE` est actif (décision 0011, proposée)."""
    if isinstance(sql, str) and sql.strip():
        return "Refusé : sql et mesure s'excluent. Envoie l'un ou l'autre."
    if not config.MESURE_COMPILEE:
        return "Refusé : la forme mesure n'est pas active. Envoie un SELECT dans sql."
    from constat import compilation  # import différé : ce module importe celui-ci

    compilee = compilation.preparer(dossier, mesure)
    if isinstance(compilee, compilation.Refus):
        return f"Refusé : {compilee.raison}"
    return compilee


def interroger(
    racine: Path,
    projet: str,
    sql: str | None,
    id: str,
    description: str,
    delai_s: float | None = None,
    *,
    journaliser: bool = True,
    mesure: Mapping[str, Any] | None = None,
) -> Resultat:
    """Exécute `sql` sur les sources de `projet` et enregistre le résultat comme analyse `id`.

    Aucun chemin du poste ne sort dans le texte renvoyé (spec 07).
    Spec 32 : en dernier, une ligne du journal du projet (`requete` ou `refus_requete`), sans
    SQL ni valeur ; un projet inconnu n'a pas de journal. `journaliser=False` : rien n'est noté
    (requête de contrôle du code, effacée aussitôt, spec 37).
    Spec 50 : `mesure`, à la place de `sql` (les deux ensemble sont refusés), est compilée par
    `compilation.preparer`, puis le SQL compilé suit le même chemin ; refusée si
    `config.MESURE_COMPILEE` est coupé.
    """
    suivi: dict[str, Any] = {}
    resultat = nettoye(
        _interroger(racine, projet, sql, id, description, delai_s, suivi, mesure), racine
    )
    dossier = suivi.get("dossier")
    if journaliser and isinstance(dossier, Path):
        if resultat.ok:
            codes = suivi.get("avertissements") or []
            details = {
                "analyse": id,
                "avertissements": codes,
                "classes": registre.classes(codes),  # spec 74, même ordre
            }
            # Spec 75 : codes en mode `ombre`, seulement si non vide (spec 32).
            if suivi.get("ombre"):
                details["ombre"] = suivi["ombre"]
            journal.noter(dossier, "requete", details)
        else:
            journal.noter(dossier, "refus_requete", {"motif": suivi.get("motif") or "autre"})
    return resultat


def _interroger(
    racine: Path,
    projet: str,
    sql: str | None,
    id: str,
    description: str,
    delai_s: float | None,
    suivi: dict[str, Any],
    mesure: Mapping[str, Any] | None = None,
) -> Resultat:
    """`suivi` (spec 32) reçoit le dossier du projet, le motif d'un refus (code fixe) ou les
    codes des avertissements d'une réussite : ce que le journal note, jamais le texte."""
    try:
        dossier = projet_existant(racine, projet)
    except ErreurProjet as erreur:
        return Resultat(False, f"Refusé : {erreur} Ouvre un projet existant.")
    suivi["dossier"] = dossier
    # Spec 71, échec fermé : sans état lisible, on ne sait pas quelles sources sont archivées.
    if lignes_illisibles(dossier):
        suivi["motif"] = "archivee"
        return Resultat(False, f"Refusé : {LIGNES_ILLISIBLES}")
    if not isinstance(id, str) or not RE_PROJET.fullmatch(id):
        suivi["motif"] = "id"
        return Resultat(
            False,
            f"Refusé : id d'analyse invalide {id!r}. Utilise du kebab-case : minuscules, "
            "chiffres et tirets, 60 caractères au plus (ex. ventes-par-ville).",
        )
    compilee = None
    if mesure is not None:
        compilee = _compiler(dossier, sql, mesure)
        if isinstance(compilee, str):
            suivi["motif"] = "mesure"
            return Resultat(False, compilee)
        sql = compilee.sql
    if not isinstance(sql, str) or not sql.strip().strip(";").strip():
        suivi["motif"] = "sql"
        return Resultat(False, "Refusé : requête vide. Envoie une instruction SELECT.")
    delai = config.DELAI_REQUETE_S if delai_s is None else delai_s

    con = duckdb.connect(":memory:")
    try:
        # Aucun débordement sur disque (`.tmp` du dossier courant par défaut), dès le
        # chargement : une base en mémoire refuse alors l'excès au lieu d'écrire un fichier.
        con.execute("SET temp_directory = ''")
        # Spec 22 : seule lecture de l'arbre, avant le chargement pour savoir quoi charger.
        # Sans risque hors verrou : le SQL du modèle est une valeur passée à `json_serialize_sql`,
        # qui l'analyse sans le lier ni l'exécuter (aucun fichier, aucune adresse ouverts).
        arbre = lire_arbre(con, sql)
        citees = _tables_citees(arbre)
        # Spec 71 : une source archivée est refusée avant tout chargement et toute exécution.
        # Les tables lues viennent de l'arbre de DuckDB (jointure, sous-requête, CTE, casse) ;
        # la garantie, elle, est l'absence de la table sur la connexion (`_charger_sources`).
        if archivees := archivees_lues(dossier, citees):
            suivi["motif"] = "archivee"
            return Resultat(False, refus_archivee(archivees[0]))
        try:
            tables = _charger_sources(con, dossier, citees, sans_archivees=True)
            sensibles, source_illisible = _valeurs_sensibles(con, dossier, tables)
            # Toutes les sources, chargées ou non (spec 22) : un nom sensible copié dans une
            # autre table reste reconnu, comme avant.
            colonnes_sensibles = _colonnes_sensibles(dossier, list(profils_des_sources(dossier)))
        except duckdb.Error as erreur:
            suivi["motif"] = "sources"
            return Resultat(False, f"Sources illisibles : {_erreur(erreur, racine)}")
        except (OSError, ValueError, ErreurProjet):
            suivi["motif"] = "sources"
            return Resultat(False, "Sources illisibles : un fichier du projet ne se lit pas.")
        _verrouiller(con)
        verrou, erreur_fixe = _lire_requete(arbre, colonnes_sensibles, tables)
        if source_illisible:  # spec 22, échec fermé : des valeurs sensibles restent inconnues
            verrou, erreur_fixe = True, True
        sortie = _executer(con, sql, delai, racine, sensibles, erreur_fixe)
        # Spec 75 : les mesures de `lire_projet` ont besoin des colonnes et lignes rendues pour
        # savoir si le résultat porte un mois ; converties une fois, réutilisées par les stats.
        texte_colonnes: list[str] | None = None
        texte_lignes: list[list[str]] | None = None
        if not isinstance(sortie, str) and 0 < len(sortie[1]) <= config.MAX_LIGNES_ANALYSE:
            texte_colonnes = sortie[0]
            texte_lignes = [[_texte_cellule(v) for v in ligne] for ligne in sortie[1]]
        # Spec 28 : ce que lisent les contrôles, dont l'unicité de l'arrivée d'une relation
        # confirmée, recalculée sur cette connexion verrouillée (SQL du code seulement).
        lu = None
        if arbre is not None and not isinstance(sortie, str):
            lu = controles.lire_projet(
                con,
                racine,
                projet,
                tables,
                colonnes_sensibles,
                sensibles,
                arbre,
                colonnes_resultat=texte_colonnes,
                lignes_resultat=texte_lignes,
            )
        # Spec 38 : garde-fous statistiques, des requêtes de plus sur cette même connexion
        # verrouillée. Jamais sur un aperçu verrouillé par le masquage (spec 08) ; un échec les
        # tait, le résultat de la requête ne change pas.
        stats: list[dict] = []
        if (
            lu is not None
            and arbre is not None
            and not verrou
            and texte_colonnes is not None
            and texte_lignes is not None
            and config.CONTROLES_STATISTIQUES
        ):
            try:
                stats = controles.statistiques(
                    con, arbre, texte_colonnes, texte_lignes, lu, appliquer_modes=False
                )
            except Exception:
                stats = []
    finally:
        con.close()
    if isinstance(sortie, str):
        # Une requête interrompue (délai dépassé) vaut `delai`, toute autre erreur `sql`.
        suivi["motif"] = "delai" if sortie.startswith(DEBUT_INTERROMPUE) else "sql"
        if sortie.startswith(DEBUT_TABLE_INCONNUE):
            sortie = _refus_table_inconnue(dossier, sortie, citees)
        return Resultat(False, sortie)

    colonnes, brutes = sortie
    maximum = config.MAX_LIGNES_ANALYSE
    if len(brutes) > maximum:
        suivi["motif"] = "trop_de_lignes"
        return Resultat(
            False,
            f"Refusé : plus de {maximum} lignes. Agrège ou filtre (GROUP BY, WHERE, LIMIT) "
            "pour obtenir un tableau lisible.",
        )
    if not brutes:
        suivi["motif"] = "vide"
        if not tables and _lit_le_catalogue(arbre):  # spec 115
            liste = (
                f"Refusé : la liste des tables ne se lit pas en SQL. {_tables_du_projet(dossier)}"
            )
            return Resultat(False, liste)
        return Resultat(False, _refus_vide(racine, projet, arbre, tables, verrou, sensibles))

    lignes = [[_texte_cellule(v) for v in ligne] for ligne in brutes]
    # Le fichier garde les valeurs (il ne quitte pas le poste) ; l'aperçu, lui, part au modèle.
    visibles, masque = _masquer_lignes(lignes, sensibles)
    if verrou:
        visibles, masque = _masquer_tout(lignes), True
    # Spec 28 : contrôles de justesse sur l'arbre déjà lu ; ils ajoutent des lignes, rien d'autre.
    # Les libellés qu'ils citent viennent de l'aperçu masqué, jamais du fichier.
    controle = controles.controler_requete(arbre, colonnes, lignes, lu, visibles, stats)
    # Spec 75 : les codes en `ombre` vont au journal, jamais dans la méta ni dans l'artefact.
    ombre = controle.pop("ombre", [])
    if compilee is None:
        ids_metriques, lignes_metriques = _metriques_reconnues(racine, projet, sql, arbre, colonnes)
    else:  # spec 50 : la métrique compilée, par construction
        ids_metriques = [compilee.metrique]
        lignes_metriques = [f"Métrique reconnue : {compilee.metrique}"]
    try:
        ecrire(sous(dossier, "analyses", f"{id}.csv"), _csv(colonnes, lignes).encode("utf-8"))
        meta = {
            "sql": sql,
            "description": description,
            # Spec 22 : empreinte de chaque source lue, pour reconnaître une analyse périmée.
            # Les tables chargées sont celles que l'arbre cite (toutes s'il ne se lit pas).
            "sources": _empreintes(dossier, tables),
            "calculee_le": datetime.now(UTC).isoformat(timespec="seconds"),
            **controle,  # spec 28 : avertissements, colonnes_hors_donnees, choix
            "metriques": ids_metriques,  # spec 26 : ids des métriques reconnues
        }
        if compilee is not None:  # spec 50 : la demande et l'empreinte de la métrique
            meta |= {"mesure": dict(mesure or {}), "empreinte_metrique": compilee.empreinte}
        ecrire_json(sous(dossier, "analyses", f"{id}.json"), meta)
    except OSError:
        suivi["motif"] = "disque"
        return Resultat(False, "Analyse non enregistrée : le disque a refusé l'écriture.")
    # Spec 32 : les codes des avertissements (spec 28), jamais leur texte.
    suivi["avertissements"] = [
        a["code"] for a in controle["avertissements"] if isinstance(a.get("code"), str)
    ]
    suivi["ombre"] = ombre
    # Spec 16 : les événements de la période, lus sur ce que le modèle voit (un aperçu
    # verrouillé n'a plus de date, donc plus d'événement).
    # Spec 28 : sous la ligne de masquage, avant les événements ; sans arbre, une ligne le dit.
    verifier = (
        controles.LIGNE_NON_LUE
        if arbre is None
        else controles.sous_apercu(controle["avertissements"], verrou)
    )
    pieds = (
        LIGNE_MASQUE if masque else "",
        verifier,
        sous_apercu(racine, projet, colonnes, visibles),
        *lignes_metriques,  # spec 26 : métrique reconnue, ou nommée sans être reprise
    )
    return Resultat(
        True,
        _apercu(id, colonnes, visibles, "\n".join(p for p in pieds if p)),
        avertissements=None if arbre is None else _classes(controle["avertissements"], verrou),
    )


def _classes(brutes: list[dict[str, str]], verrou: bool) -> list[dict[str, str]]:
    """Spec 74 : les avertissements de la méta, classés pour l'interface (`artifact` du message
    d'outil), dans l'ordre de la méta et sans la coupe de l'aperçu. Un aperçu verrouillé garde un
    code qui cite un groupe, sans son détail."""
    sortie: list[dict[str, str]] = []
    for a in brutes:
        code = a.get("code")
        if not isinstance(code, str):
            continue
        entree = {"code": code, "classe": registre.classe(code), "phrase": registre.phrase(code)}
        if not (verrou and code in controles.CODES_QUI_CITENT):
            entree["detail"] = str(a.get("texte", ""))
        sortie.append(entree)
    return sortie


REFUS_VIDE = "Refusé : la requête ne renvoie aucune ligne. Vérifie les filtres et valeurs."


def _constantes_texte(arbre: dict) -> list[str]:
    """Spec 24 : les constantes de texte de l'arbre, dans l'ordre de la requête (celles sans
    position, comme `DATE '…'`, en dernier)."""
    trouvees: list[tuple[int, str]] = []
    pile: list[Any] = [arbre]
    while pile:
        valeur = pile.pop()
        if isinstance(valeur, list):
            pile.extend(valeur)
        elif isinstance(valeur, dict):
            litteral = valeur.get("literal")
            if (
                valeur.get("class") == "CONSTANT"
                and isinstance(litteral, dict)
                and litteral.get("kind") == "STRING"
                and isinstance(litteral.get("text"), str)
            ):
                position = valeur.get("query_location")
                trouvees.append((position if isinstance(position, int) else -1, litteral["text"]))
            pile.extend(valeur.values())
    return [texte for _, texte in sorted(trouvees, key=lambda t: t[0])]


def _refus_vide(
    racine: Path,
    projet: str,
    arbre: dict | None,
    tables: list[str],
    verrou: bool,
    sensibles: set[str],
) -> str:
    """Spec 24 : le refus d'un résultat vide, suivi des constantes de texte absentes de l'index
    des tables lues et de leurs valeurs proches. Arbre illisible, requête verrouillée par le
    masquage (spec 08) ou rien de proche : la phrase seule. Une valeur sensible (spec 08), même
    recopiée dans une colonne qui ne l'est pas, n'est jamais proposée."""
    if arbre is None or verrou:
        return REFUS_VIDE
    constantes = _constantes_texte(arbre)
    lignes = valeurs.lignes_proches(racine, projet, tables, constantes, sensibles)
    return "\n".join([REFUS_VIDE, *lignes])


DEBUT_TABLE_INCONNUE = "Erreur SQL : Catalog Error: Table with name "


_RE_CATALOGUE = re.compile(
    r"(?:information_schema|pg_catalog)\.|[^.]*\.(?:pg_|duckdb_|sqlite_)", re.I
)


def _tables_du_projet(dossier: Path) -> str:
    archivees = sources_archivees(dossier)
    tables = sorted(t for t in profils_des_sources(dossier) if t not in archivees)
    return f"Tables du projet : {', '.join(tables) or 'aucune'}."


def _refus_table_inconnue(dossier: Path, erreur: str, citees: Set[str] | None) -> str:
    """Spec 115 : l'erreur de DuckDB pour une table qui n'existe pas, sans la table de son catalogue
    qu'il propose. Une analyse prise pour une table est nommée ; sinon, les tables du projet. `erreur`
    est déjà masquée ; un nom défini par un `WITH` (absent de `citees`) la garde telle quelle."""
    nom = erreur.removeprefix(DEBUT_TABLE_INCONNUE).split(" does not exist", 1)[0]
    if nom.lower() not in (citees or ()):
        return erreur
    analyse = nom.lower().replace("_", "-")
    if RE_PROJET.fullmatch(analyse) and sous(dossier, "analyses", f"{analyse}.csv").is_file():
        return (
            f"Refusé : {analyse} est une analyse, pas une table. Lis son résultat avec relire. "
            "Pour la filtrer ou la croiser, reprends son calcul depuis les sources, dans un WITH."
        )
    return (
        f"Refusé : la requête lit « {_court(nom, LONGUEUR_CELLULE_APERCU)} », qui n'est pas une "
        f"source du projet. {_tables_du_projet(dossier)}"
    )


def _lit_le_catalogue(arbre: dict | None) -> bool:
    """La requête cherche la liste des tables (`information_schema`, `duckdb_tables()`…), toujours
    vide pour le modèle : seules les sources qu'il nomme sont chargées."""
    for o in _objets(arbre):
        if o.get("type") == "BASE_TABLE":
            nom = f"{o.get('schema_name')}.{o.get('table_name')}"
        elif o.get("type") == "TABLE_FUNCTION":
            nom = f".{(o.get('function') or {}).get('function_name')}"
        else:
            continue
        if _RE_CATALOGUE.match(nom):
            return True
    return False


def _apercu(
    id: str, colonnes: list[str], lignes: list[list[str]], pied: str = "", tete: str = ""
) -> str:
    """Texte pour le modèle : les colonnes une seule fois (en-tête du CSV), plafonné à
    `MAX_CARACTERES_APERCU` caractères mention comprise. Le fichier de l'analyse reste complet.
    `pied` : une ligne finale, gardée même quand l'aperçu est coupé ; `tete` (spec 115) : de même,
    des premières lignes.
    """
    debut = f"{tete}\n" if tete else ""
    fin = f"\n{pied}" if pied else ""
    limite = config.MAX_CARACTERES_APERCU - len(debut) - len(fin)
    return debut + _apercu_sans_pied(id, colonnes, lignes, limite) + fin


def _apercu_sans_pied(id: str, colonnes: list[str], lignes: list[list[str]], limite: int) -> str:
    apercu_max = config.MAX_LIGNES_APERCU
    entetes = [c[:LONGUEUR_CELLULE_APERCU] for c in colonnes]
    apercu = _csv(
        entetes, [[c[:LONGUEUR_CELLULE_APERCU] for c in ligne] for ligne in lignes[:apercu_max]]
    )
    suite = f" ({apercu_max} premières)" if len(lignes) > apercu_max else ""
    texte = (
        f"Analyse « {id} » enregistrée : {len(lignes)} ligne(s), {len(colonnes)} colonne(s).\n"
        f"Aperçu{suite}, en CSV :\n{apercu}"
    )
    if len(texte) <= limite:
        return texte
    mention = "\n[… aperçu coupé : le fichier de l'analyse est complet]"
    coupe = texte[: max(limite - len(mention), 0)]
    # Couper à la fin d'une ligne quand l'en-tête du CSV tient en entier.
    debut_csv = texte.find("\n", texte.find("en CSV :")) + 1
    fin_entete = texte.find("\n", debut_csv)
    fin_ligne = coupe.rfind("\n")
    if fin_entete != -1 and fin_ligne >= fin_entete:
        coupe = coupe[:fin_ligne]
    return coupe + mention


# --- Spec 29 : tableau d'une analyse, masqué comme l'aperçu -------------------------------------

MAX_LIGNES_TABLEAU = 200


@lru_cache(maxsize=1)
def _nombres_partages(valeurs: frozenset[str]) -> frozenset[str]:
    return _nombres(valeurs)


@lru_cache(maxsize=1)
def _rangs_partages(valeurs: frozenset[str]) -> dict[str, int]:
    """Le rang de chaque valeur dans l'ordre où un texte les remplace (`_longues`)."""
    return {v: rang for rang, v in enumerate(_longues(valeurs))}


@lru_cache(maxsize=1)
def _longueurs_partagees(valeurs: frozenset[str]) -> frozenset[int]:
    return frozenset(len(v) for v in _rangs_partages(valeurs))


@lru_cache(maxsize=1)
def _a_puce_partagees(valeurs: frozenset[str]) -> frozenset[str]:
    """Les valeurs qui portent un `•` : un remplacement peut en former une."""
    return frozenset(v for v in _rangs_partages(valeurs) if MASQUE[0] in v)


def _choix_vide() -> dict[str, list[str]]:
    return {"tables": [], "filtres": [], "groupes": [], "agregats": []}


@dataclass(frozen=True)
class Copie:
    """Spec 110 : une analyse relue bien après son calcul (version d'un support, ancien résultat).
    `empreintes` : celles des sources lues, une table absente compte comme changée. `colonnes` :
    `{table: {colonne: type}}` des sources à ce moment, sans la table si on ne le sait pas."""

    contenu: bytes
    empreintes: Mapping[str, str]
    colonnes: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class Perdues:
    """Spec 110 : ce qu'une `Copie` garde de sensible que sa source ne contient plus. `cellules` :
    les anciennes valeurs, masquées partout comme celles du moment ; `textes` : à retirer des seuls
    textes (cellules d'une analyse verrouillée) ; `constantes` : celles d'un filtre, retirées des
    textes sans casse (`lower(nom) = 'petit carla'`) ; `dates` : les tables dont la dernière date ne
    sort plus ; `colonnes` : les noms en cause, sans casse."""

    cellules: frozenset[str] = frozenset()
    textes: frozenset[str] = frozenset()
    constantes: frozenset[str] = frozenset()
    dates: frozenset[str] = frozenset()
    colonnes: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Masquage:
    """Spec 29 : les règles de l'aperçu (spec 08), recalculées à chaque lecture depuis le SQL de
    chaque analyse et le contrat du moment. `choix` (spec 28) : relus dans le même arbre.

    `illisible` : une source qui porte une colonne sensible ne s'est pas lue. `valeurs` est alors
    incomplet et `texte` ne masque pas tout : un appelant qui fait sortir un texte libre doit le
    refuser ou le vider (échec fermé).

    `perdues` (spec 110) : par analyse, les valeurs sensibles que seule sa copie connaît encore.
    `jugees` (spec 111) : par analyse, l'arbre de sa requête et les colonnes sensibles, pour `sql`."""

    valeurs: frozenset[str]
    verrouillees: frozenset[str]
    choix: Mapping[str, dict[str, Any]]
    illisible: bool = False
    perdues: Mapping[str, Perdues] = field(default_factory=dict)
    jugees: Mapping[str, tuple[dict | None, frozenset[str]]] = field(default_factory=dict)

    def masquer(self, analyse: str, lignes: list[list[str]]) -> list[list[str]]:
        """Les cellules de `analyse`, masquées par les fonctions de l'aperçu."""
        if analyse in self.verrouillees:
            return _masquer_tout(lignes)
        lignes = _masquer_lignes(lignes, self.valeurs, self._nombres)[0]
        return _masquer_lignes(lignes, self._anciennes, self._anciens_nombres)[0]

    def sql(self, analyse: str, sql: str) -> str:
        """Spec 111 : le SQL de `analyse` tel qu'on l'affiche."""
        arbre, colonnes = self.jugees.get(analyse, (None, frozenset()))
        if self.illisible:
            return SQL_NON_AFFICHE if sql else sql
        lisible = _sql_lisible(sql, arbre, colonnes) if colonnes and sql else sql
        # Les constantes d'un filtre sont déjà masquées, à leur place : ici, les seules valeurs.
        return SQL_NON_AFFICHE if lisible is None else self._sans(lisible, constantes=False)

    def agrege_puis_calcule(self, analyse: str) -> bool:
        """Spec 112 : la requête arrondit, ou calcule sur, la somme ou la moyenne d'une colonne sensible.
        Quand un filtre ne laisse qu'une ligne, c'est sa valeur, que `masquer` ne reconnaît plus. Dans
        le doute, vrai."""
        arbre, colonnes = self.jugees.get(analyse, (None, frozenset()))
        if not colonnes:
            return False
        try:
            lecture = _lue(arbre, set(colonnes), _noms_de_tables(arbre, set()))
        except Exception:  # `_VerrouError`, arbre trop profond…
            return True
        return arbre is None or (lecture.agrege and lecture.calcule)

    def texte(self, texte: str) -> str:
        if self.illisible:  # échec fermé : les valeurs à retirer sont inconnues
            return MASQUE if texte else texte
        return self._sans(texte)

    def _sans(self, texte: str, constantes: bool = True) -> str:
        # Une seule passe, les plus longues d'abord : `Morin`, encore là, est dans `Morin Bertil`.
        citees = self._citees(texte)
        if citees or self._anciens_textes:
            citees |= _a_puce_partagees(self.valeurs)
        a_retirer = [
            *((v, False) for v in sorted(citees, key=_rangs_partages(self.valeurs).__getitem__)),
            *((v, False) for v in self._anciens_textes),
            *((v, True) for v in (self._constantes if constantes else ())),
        ]
        for valeur, sans_casse in sorted(a_retirer, key=lambda v: len(v[0]), reverse=True):
            texte = _taire(texte, valeur) if sans_casse else texte.replace(valeur, MASQUE)
        return texte

    def jour_sensible(self, jour: date) -> bool:
        """Spec 112 : une valeur sensible tombe ce jour-là, quelle que soit son heure. L'égalité ne
        reconnaît pas le jour d'une date sensible qui porte une heure."""
        ecrit = jour.isoformat()
        return any(v.startswith(ecrit) for v in (*self.valeurs, *self._anciennes))

    def date_perdue(self, table: object) -> bool:
        """La dernière date de `table`, notée à la publication, vient peut-être d'une colonne
        devenue sensible."""
        return any(table in p.dates for p in self.perdues.values())

    def colonnes_perdues(self) -> set[str]:
        """Les colonnes sensibles que le contrat du moment ne nomme peut-être plus."""
        return {c for p in self.perdues.values() for c in p.colonnes}

    # Peu nombreuses (celles d'un résultat) : à part, elles laissent en mémoire les valeurs du projet.
    @cached_property
    def _anciennes(self) -> frozenset[str]:
        return frozenset().union(*(p.cellules for p in self.perdues.values()))

    @cached_property
    def _anciens_nombres(self) -> frozenset[str]:
        return _nombres(self._anciennes)

    @cached_property
    def _anciens_textes(self) -> list[str]:
        return _longues(self._anciennes.union(*(p.textes for p in self.perdues.values())))

    @cached_property
    def _constantes(self) -> list[str]:
        return _longues({c for p in self.perdues.values() for c in p.constantes})

    def _citees(self, texte: str) -> set[str]:
        # Spec 98 : un support masque des dizaines de textes contre des dizaines de milliers de
        # valeurs. Seuls les morceaux du texte qui en sont une se remplacent.
        return {
            morceau
            for n in self._longueurs
            for i in range(len(texte) - n + 1)
            if (morceau := texte[i : i + n]) in self.valeurs
        }

    # Calculés une fois par lecture, à la première demande (spec 98), et une fois pour les lectures
    # qui partagent les mêmes valeurs (spec 109).
    @cached_property
    def _nombres(self) -> frozenset[str]:
        return _nombres_partages(self.valeurs)

    @cached_property
    def _longueurs(self) -> frozenset[int]:
        return _longueurs_partagees(self.valeurs)


def _choix(arbre: dict | None, colonnes: set[str], masquer: Callable[[str], str]) -> dict[str, Any]:
    if arbre is None:
        return _choix_vide()
    try:
        lus = controles.choix(arbre, colonnes)
        lus["filtres"] = [masquer(f) for f in lus["filtres"]]
    except Exception:
        return _choix_vide()  # un contrôle qui ne sait pas se tait (lot 3)
    return lus


# --- Spec 110 : les valeurs sensibles que seule une copie connaît encore --------------------------


def _objets(valeur: Any) -> Iterator[dict[str, Any]]:
    """Tous les objets de l'arbre."""
    pile: list[Any] = [valeur]
    while pile:
        v = pile.pop()
        if isinstance(v, dict):
            yield v
            pile.extend(v.values())
        elif isinstance(v, list):
            pile.extend(v)


def _toutes_les_colonnes(valeur: Any) -> set[str]:
    """Le nom de chaque colonne citée, alias compris, sans casse."""
    return {
        str(o["column_names"][-1]).lower()
        for o in _objets(valeur)
        if o.get("class") == "COLUMN_REF" and o.get("column_names")
    }


def _noms_cites(arbre: dict | None) -> set[str]:
    """Les colonnes que la requête lit dans ses sources, sans casse : celles des `SELECT` qui en
    lisent une, sans les alias qu'ils posent (sauf un nom que leur liste cite aussi : la colonne
    l'emporte sur l'alias)."""
    sources = _tables_citees(arbre) or set()

    def lit_une_source(table: Any) -> bool:
        if not isinstance(table, dict):
            return False
        if table.get("type") == "JOIN":
            return lit_une_source(table.get("left")) or lit_une_source(table.get("right"))
        return str(table.get("table_name") or "").lower() in sources

    cites: set[str] = set()
    for noeud in _objets(arbre):
        if noeud.get("type") == "SELECT_NODE" and lit_une_source(noeud.get("from_table")):
            choisies = noeud.get("select_list") or []
            poses = {str(e.get("alias") or "").lower() for e in choisies if isinstance(e, dict)}
            cites |= _toutes_les_colonnes(noeud) - (poses - _toutes_les_colonnes(choisies))
    return cites


def _noms_du_profil(profil: Mapping[str, Any]) -> set[str]:
    return {str(c.get("nom")).lower() for c in profil.get("colonnes") or [] if isinstance(c, dict)}


def _contrats_sensibles(
    dossier: Path, profils: Mapping[str, dict]
) -> dict[str, dict[str, list[str]] | None]:
    """`colonnes_du_contrat` de chaque source qui a, ou a eu, une colonne sensible ; `None` pour un
    contrat abîmé. Celui d'une source supprimée est encore sur le disque ; une source d'avant les
    contrats (spec 08) n'en a pas d'écrit, le contrat prérempli vaut pour elle."""
    lus: dict[str, dict[str, list[str]] | None] = {}
    ecrits = {
        f.name.removesuffix(".contrat.json")
        for f in sous(dossier, "sources").glob("*.contrat.json")
    }
    for table in sorted(ecrits | set(profils)):
        try:
            if table in ecrits:
                abime = contrats.contrat_enregistre(dossier, table) is None
                contrat = None if abime else colonnes_du_contrat(dossier, table)
            else:
                contrat = {
                    "colonnes": sorted(_noms_du_profil(profils[table])),
                    "sensibles": sorted(_colonnes_sensibles(dossier, [table])),
                    "retirees": [],
                }
        except (TypeError, AttributeError, ValueError, ErreurProjet):  # écrit à la main
            contrat = None
        if contrat is None or contrat["sensibles"] or contrat["retirees"]:
            lus[table] = contrat
    return lus


def _colonnes_perdues(
    dossier: Path,
    arbre: dict | None,
    copie: Copie,
    profils: Mapping[str, dict],
    contrats_lus: Mapping[str, dict[str, list[str]] | None],
) -> tuple[set[str], set[str]]:
    """`(colonnes, dates)` : les colonnes sensibles des sources que la requête lit et qui ont changé
    depuis la copie, et celles de ces tables dont une date est en cause. Sensibles : au contrat du
    moment, retirées du fichier un jour, ou disparues depuis quand l'une d'elles a pu être renommée.
    Lève `_VerrouError` si un contrat est abîmé."""
    citees = _tables_citees(arbre)
    lus = _noms_cites(arbre)
    if any(o.get("class") == "STAR" for o in _objets(arbre)):  # `*` : les noms sont à l'en-tête
        with contextlib.suppress(ErreurProjet):
            lus |= {n.lower() for n in tableau(copie.contenu, "")[0]}
    ailleurs = {
        nom: t
        for t, profil in profils.items()
        if citees is None or t.lower() in citees
        for nom in _noms_du_profil(profil)
    }
    noms: set[str] = set()
    dates: set[str] = set()
    for table, contrat in contrats_lus.items():
        if citees is not None and table.lower() not in citees:
            continue
        profil = profils.get(table)
        actuelle = None if profil is None else empreinte_source(dossier, table, profil)
        if actuelle is not None and actuelle == copie.empreintes.get(table):
            continue  # ses valeurs sont toutes dans la source : le masquage du moment suffit
        if contrat is None:
            raise _VerrouError
        sensibles = {*contrat["sensibles"], *contrat["retirees"]}
        types = {str(n).lower(): t for n, t in (copie.colonnes.get(table) or {}).items()}
        # Une colonne disparue n'a pu devenir sensible sous un autre nom que si ce nom est nouveau :
        # `montant` renommée quand `client` était déjà là, sensible, n'est pas en cause.
        if not types or sensibles - set(types):
            avant = set(types) | {n for n in lus if ailleurs.get(n, table) == table}
            sensibles |= avant - set(contrat["colonnes"])
        noms |= sensibles
        if not types or any(types.get(n) == "date" for n in sensibles):
            dates.add(table)
    return noms, dates


def _egalites(arbre: dict) -> list[tuple[set[str], set[str]]]:
    """Les colonnes de part et d'autre d'une égalité (`v.client = c.nom`, `client IN (SELECT nom …)`) :
    la valeur de l'une est celle de l'autre."""
    paires: list[tuple[set[str], set[str]]] = []
    for o in _objets(arbre):
        cotes: tuple[Any, Any] = (None, None)
        if o.get("type") in ("COMPARE_EQUAL", "COMPARE_NOT_DISTINCT_FROM"):
            cotes = (o.get("left"), o.get("right"))
        elif o.get("class") == "SUBQUERY" and o.get("child"):
            noeud = (o.get("subquery") or {}).get("node") or {}
            cotes = (o["child"], noeud.get("select_list"))
        gauche, droite = (_toutes_les_colonnes(cote) for cote in cotes)
        if gauche and droite:
            paires.append((gauche, droite))
    return paires


def _avec_les_egales(noms: set[str], paires: Sequence[tuple[set[str], set[str]]]) -> set[str]:
    ajoutes = {n for a, b in paires for x, y in ((a, b), (b, a)) if x & noms for n in y}
    return noms if ajoutes <= noms else _avec_les_egales(noms | ajoutes, paires)


def _suivre(arbre: dict, noms: set[str], tables: set[str]) -> set[str]:
    """`noms`, les colonnes que la requête leur dit égales, et tous les alias qui recopient l'une
    d'elles, d'une sous-requête à l'autre."""
    egales = _egalites(arbre)
    # `SELECT zone_1 FROM (SELECT zone, zone …)` : DuckDB numérote les colonnes en double.
    doubles = [({RE_DOUBLE.sub("", n)}, {n}) for n in _toutes_les_colonnes(arbre)]
    egales += [(a, b) for a, b in doubles if a != b]
    suivis = _avec_les_egales(noms, egales)
    expressions = [
        e
        for o in _objets(arbre)
        if o.get("type") == "SELECT_NODE"
        for e in o.get("select_list") or []
        if isinstance(e, dict) and e.get("alias") and e.get("class") != "STAR"
    ]
    while True:
        lus = {
            str(e["alias"]).lower()
            for e in expressions
            if str(e["alias"]).lower() not in suivis and _lue(e, suivis, tables).cite
        }
        if not lus:
            return suivis
        suivis = _avec_les_egales(suivis | lus, egales)


def _lue(valeur: Any, noms: set[str], tables: set[str]) -> _Lecture:
    lecture = _Lecture(noms, tables)
    lecture.parcourir(valeur)
    return lecture


def _rangs_en_cause(
    arbre: dict, suivis: set[str], tables: set[str], entete: Sequence[str]
) -> tuple[set[int], set[int]]:
    """Les colonnes du résultat qui recopient une colonne de `suivis`, et celles qui en font la somme
    ou la moyenne. Lève `_VerrouError` quand l'arbre ne permet pas de le dire."""
    lecture = _lue(arbre, suivis, tables)
    if lecture.verrou:
        raise _VerrouError
    if not lecture.cite and not lecture.agrege:
        return set(), set()
    if any(o.get("aliases") or o.get("column_name_alias") for o in _objets(arbre)):
        raise _VerrouError  # `WITH t(z) AS …` : la colonne change de nom sans alias d'expression
    noeud = arbre.get("node")
    if not isinstance(noeud, dict) or noeud.get("type") != "SELECT_NODE":
        raise _VerrouError
    choisies = noeud.get("select_list") or []
    etoiles = [o for o in _objets(arbre) if o.get("class") == "STAR"]
    if etoiles and (
        lecture.jointure  # deux colonnes du même nom : la seconde est renommée
        or any(o.get("replace_list") or o.get("rename_list") or o.get("expr") for o in etoiles)
    ):
        raise _VerrouError
    if any(e.get("class") == "STAR" for e in choisies):
        if lecture.agrege:
            raise _VerrouError
        # `SELECT *, zone` : DuckDB nomme la seconde `zone_1`.
        noms = [nom.lower() for nom in entete]
        rangs = {k for k, n in enumerate(noms) if {n, RE_DOUBLE.sub("", n)} & suivis}
        return rangs, set()
    if len(choisies) != len(entete):
        raise _VerrouError
    lues = [_lue(e, suivis, tables) for e in choisies]
    agregees = {k for k, lue in enumerate(lues) if lue.agrege}
    if any(
        _lue(e, suivis, tables).agrege
        for o in _objets(arbre)
        if o.get("type") == "SELECT_NODE" and o is not noeud
        for e in o.get("select_list") or []
    ):
        raise _VerrouError  # agrégée dans une sous-requête : le résultat ne dit plus où
    return {k for k, lue in enumerate(lues) if lue.cite}, agregees


def _rangs_surs(arbre: dict | None, colonnes: set[str], entete: Sequence[str]) -> set[int]:
    """D'une analyse verrouillée, les colonnes du résultat que rien ne relie à `colonnes` : citées
    seules, dans une requête sans sous-requête ni `WITH`. Leurs cellules restent dans les textes."""
    noeud = (arbre or {}).get("node")
    if not isinstance(noeud, dict) or noeud.get("type") != "SELECT_NODE" or arbre is None:
        return set()
    choisies = noeud.get("select_list") or []
    imbriquee = sum(o.get("type") == "SELECT_NODE" for o in _objets(arbre)) > 1
    renommee = any(o.get("aliases") or o.get("column_name_alias") for o in _objets(arbre))
    if imbriquee or renommee or len(choisies) != len(entete):
        return set()
    relies = _avec_les_egales(colonnes, _egalites(arbre))
    tables = _noms_de_tables(arbre, set())  # une table prise comme valeur porte ses colonnes
    return {
        k
        for k, e in enumerate(choisies)
        if e.get("class") == "COLUMN_REF" and not _touche(e, relies, tables)
    }


RE_DOUBLE = re.compile(r"[_:]\d+$")
_COMPARENT = frozenset({"COMPARISON", "BETWEEN", "OPERATOR", "SUBQUERY", "FUNCTION"})


def _constantes(valeur: Any) -> list[dict[str, Any]]:
    """Les nœuds des constantes de texte et des nombres."""
    return [
        o
        for o in _objets(valeur)
        if o.get("class") == "CONSTANT"
        and isinstance(o.get("literal"), dict)
        and o["literal"].get("kind") in ("STRING", "INTEGER", "NUMERIC")
        and o["literal"].get("text") is not None
    ]


def _comparees(arbre: dict, suivis: set[str]) -> list[dict[str, Any]]:
    """Les constantes comparées à une colonne de `suivis` ou passées avec elle à une fonction. Quand
    elle est comparée à autre chose (une colonne, une sous-requête, l'autre côté d'un `INTERSECT`),
    la valeur peut venir de toute la requête : toutes les constantes y passent, sauf les `_sures`."""
    en_cause: list[dict[str, Any]] = []
    compares = set(suivis)
    ailleurs = sans_nom = False
    for o in _objets(arbre):
        if o.get("class") in _COMPARENT:
            # Les comparaisons d'un `FILTER` se lisent à part.
            sans_filtre = {k: v for k, v in o.items() if k != "filter"}
            if _touche(sans_filtre, suivis, set()):
                en_cause += _constantes(sans_filtre)
                compares |= _toutes_les_colonnes(sans_filtre)
                dedans = list(_objets(sans_filtre))
                sans_nom |= any(n.get("class") == "STAR" for n in dedans)
                ailleurs |= sum(n.get("class") in ("COLUMN_REF", "SUBQUERY") for n in dedans) > 1
        elif o.get("type") == "JOIN":
            communes = {str(n).lower() for n in o.get("using_columns") or []}
            ailleurs |= bool(communes & suivis)
            sans_nom |= o.get("ref_type") == "NATURAL" and _affiche(arbre, suivis)
        elif o.get("type") == "SET_OPERATION_NODE":
            sans_nom |= _affiche(o, suivis)
        if _alias(o) & suivis:
            en_cause += _constantes(o)
    if ailleurs or sans_nom:
        sures = _sures(arbre, _noms_lies(arbre, compares, sans_nom))
        en_cause += [c for c in _constantes(arbre) if id(c) not in sures]
    return en_cause


def _alias(o: dict) -> set[str]:
    """Les noms que l'objet donne à ce qu'il porte, sans casse."""
    noms = [o.get("alias"), *(o.get("aliases") or []), *(o.get("column_name_alias") or [])]
    return {n.lower() for n in noms if isinstance(n, str) and n}


def _affiche(arbre: dict, suivis: set[str]) -> bool:
    """Un `SELECT` de l'arbre choisit une colonne de `suivis`, la nomme, ou prend tout (`*`)."""
    return any(
        _touche(e, suivis, set()) or bool(_alias(e) & suivis)
        for o in _objets(arbre)
        if o.get("type") == "SELECT_NODE"
        for e in o.get("select_list") or []
    )


def _noms_lies(arbre: dict, compares: set[str], sans_nom: bool) -> set[str]:
    """`compares` et tous les noms qui en reçoivent ou leur donnent une valeur : par un alias ou une
    comparaison. `sans_nom` : la valeur passe par sa position, chaque colonne choisie compte."""
    lies = set(compares)
    liens = [
        _alias(o) | _toutes_les_colonnes(o)
        for o in _objets(arbre)
        if ("class" in o and o.get("alias"))
        or o.get("aliases")
        or o.get("column_name_alias")
        or o.get("class") == "SUBQUERY"  # `ville IN (SELECT …)`
        or str(o.get("type")).startswith("COMPARE_")
    ]
    for o in _objets(arbre):
        if o.get("type") == "SET_OPERATION_NODE":  # les colonnes s'y répondent par leur place
            choisies = [
                e
                for n in _objets(o)
                if n.get("type") == "SELECT_NODE"
                for e in n.get("select_list") or []
            ]
            liens.append(_toutes_les_colonnes(choisies).union(*map(_alias, choisies)))
    if sans_nom:
        for o in _objets(arbre):
            if o.get("type") == "SELECT_NODE" and o is not arbre.get("node"):
                lies |= _toutes_les_colonnes(o.get("select_list"))
    while any(lien & lies and not lien <= lies for lien in liens):
        for lien in liens:
            lies |= lien if lien & lies else set()
    return lies


def _sures(arbre: dict, lies: set[str]) -> set[int]:
    """Les constantes (`id`) qui ne peuvent pas être celle d'une colonne de `lies` : une comparaison à
    d'autres colonnes, une limite, une position, et ce que le `SELECT` principal affiche."""
    sures: set[int] = set()
    racine = arbre.get("node") or {}
    for o in _objets(arbre):
        compare = str(o.get("type")).startswith("COMPARE_") and bool(_toutes_les_colonnes(o))
        if o.get("type") == "LIMIT_MODIFIER" or (compare and not _lie(o, lies)):
            sures |= {id(c) for c in _constantes(o)}
        # `GROUP BY 1`, `ORDER BY 2` : des positions.
        rangs = [*(o.get("group_expressions") or []), *(x["expression"] for x in _tris(o))]
        sures |= {id(c) for c in rangs if (c.get("literal") or {}).get("kind") == "INTEGER"}
    for e in (racine.get("select_list") or []) if racine.get("type") == "SELECT_NODE" else []:
        if not _lie(e, lies) and not _alias(e) & lies:
            sures |= {id(c) for c in _constantes(e)}
    return sures


def _tris(o: dict) -> list[dict[str, Any]]:
    tris = o.get("orders") if o.get("type") == "ORDER_MODIFIER" else None
    return [t for t in tris or [] if isinstance(t, dict) and isinstance(t.get("expression"), dict)]


def _lie(o: dict, lies: set[str]) -> bool:
    imbrique = any(n.get("type") == "SELECT_NODE" for n in _objets(o))
    return imbrique or _touche(o, lies, set())


SQL_NON_AFFICHE = (
    f"-- Requête non affichée : elle compare une colonne sensible à une valeur ({MASQUE})."
)


def _sql_lisible(sql: str, arbre: dict | None, colonnes: Set[str]) -> str | None:
    """Spec 111 : `sql` où chaque constante comparée à une colonne sensible devient `'•••'`, à la place
    que donne l'arbre ; ailleurs (commentaire, nom de colonne), son texte est retiré. `None` si l'une
    d'elles n'a pas de place sûre."""
    try:
        if arbre is None:
            return None
        suivis = _suivre(arbre, set(colonnes), _noms_de_tables(arbre, set()))
        comparees = _comparees(arbre, suivis)
    except Exception:  # `_VerrouError`, arbre trop profond…
        return None
    octets = sql.encode("utf-8")  # DuckDB compte en octets
    places: set[tuple[int, int]] = set()
    for constante in comparees:
        debut, longueur = constante.get("query_location"), constante.get("query_location_length")
        if not isinstance(debut, int) or not isinstance(longueur, int):
            return None
        ecrite = octets[debut : debut + longueur].decode("utf-8", errors="replace")
        texte = str(constante["literal"]["text"])
        entiere = ecrite[-1:] in ("'", "$") if constante["literal"]["kind"] == "STRING" else False
        if not (entiere or ecrite == texte):
            return None  # `DATE '2026-01-01'` : l'arbre ne dit pas où
        places.add((debut, debut + longueur))
    for debut, fin in sorted(places, reverse=True):
        octets = octets[:debut] + f"'{MASQUE}'".encode() + octets[fin:]
    lisible = octets.decode("utf-8")
    for valeur in _longues({str(c["literal"]["text"]).strip("%") for c in comparees}):
        lisible = _taire(lisible, valeur)
    return lisible


def _perdues(
    arbre: dict | None, copie: Copie, colonnes: set[str], dates: set[str], abime: bool
) -> tuple[Perdues, bool]:
    """Les anciennes valeurs de `colonnes` dans la copie, et si l'analyse se masque en entier : la
    requête ne dit pas où elles sont, ou une somme d'une seule ligne pourrait en être une. `abime` :
    le contrat ne dit pas ce qui est sensible, tout ce que la requête cite est en doute."""
    try:
        entete, lignes = tableau(copie.contenu, "")
    except ErreurProjet:
        entete, lignes = [], []
    constantes = [str(c["literal"]["text"]) for c in _constantes(arbre)]
    try:
        if arbre is None or abime:
            raise _VerrouError
        tables = _noms_de_tables(arbre, set())
        suivis = _suivre(arbre, colonnes, tables)
        recopiees, agregees = _rangs_en_cause(arbre, suivis, tables, entete)
        constantes = [str(c["literal"]["text"]) for c in _comparees(arbre, suivis)]
        cellules = {ligne[k] for ligne in lignes for k in recopiees if k < len(ligne)}
        a_taire = {ligne[k] for ligne in lignes for k in agregees if k < len(ligne)}
        doute = bool(agregees)
    except Exception:  # `_VerrouError`, JSON inattendu, arbre trop profond…
        cellules = set()
        surs = set() if abime else _rangs_surs(arbre, colonnes, entete)
        a_taire = {c for ligne in lignes for k, c in enumerate(ligne) if k not in surs}
        doute = True
    # Minuit s'écrivait en entier avant la spec 109 : les deux écritures, comme dans la source.
    cellules |= {c.removesuffix("T00:00:00") for c in cellules}
    perdues = Perdues(
        cellules=frozenset(cellules - {""}),
        textes=frozenset(a_taire),
        constantes=frozenset(c.strip("%") for c in constantes),  # `LIKE '%Nord%'`
        dates=frozenset(dates),
        colonnes=frozenset(colonnes),
    )
    return perdues, doute


def masquage(
    dossier: Path,
    sqls: Mapping[str, str | None],
    copies: Mapping[str, Copie] | None = None,
) -> Masquage:
    """Les règles de masquage des analyses `sqls` (`{id: SQL}`, `None` : SQL inconnu). Échec
    fermé : un SQL illisible verrouille son tableau dès qu'une colonne est sensible, une source
    illisible les verrouille tous et rend `illisible` vrai.

    Spec 110 : les valeurs sensibles se cherchent dans les sources d'aujourd'hui. `copies`, les
    analyses relues longtemps après, donne aussi celles que leurs sources ont perdues."""
    tous_les_profils = profils_des_sources(dossier)
    profils = list(tous_les_profils)
    con = duckdb.connect(":memory:")
    try:
        con.execute("SET temp_directory = ''")
        arbres = {i: lire_arbre(con, s) if isinstance(s, str) else None for i, s in sqls.items()}
        try:
            # SQL du code seulement : les valeurs sensibles sont lues dans les fichiers.
            sensibles, illisible = _sensibles_du_projet(con, dossier)
            colonnes = _colonnes_sensibles(dossier, profils)
        except (duckdb.Error, OSError, ValueError, ErreurProjet):
            vides = {i: _choix_vide() for i in sqls}
            return Masquage(frozenset(), frozenset(sqls), vides, illisible=True)
    finally:
        con.close()
    verrouillees: set[str] = set()
    for id_analyse, arbre in arbres.items():
        citees = _tables_citees(arbre)
        tables = [t for t in profils if citees is None or t.lower() in citees]
        verrou, _ = _lire_requete(arbre, colonnes, tables)
        if verrou or illisible:
            verrouillees.add(id_analyse)
    perdues: dict[str, Perdues] = {}
    anciennes: dict[str, set[str]] = {}
    contrats_lus = _contrats_sensibles(dossier, tous_les_profils) if copies else {}
    for i, copie in (copies or {}).items() if contrats_lus else ():
        if i not in arbres:
            continue
        arbre, abime = arbres[i], False
        try:
            anciennes[i], dates = _colonnes_perdues(
                dossier, arbre, copie, tous_les_profils, contrats_lus
            )
        except Exception:
            # Contrat abîmé, arbre trop profond : tout ce que la requête lit est en doute.
            anciennes[i], dates, abime = _toutes_les_colonnes(arbre), set(tous_les_profils), True
        if anciennes[i] or abime:
            perdues[i], doute = _perdues(arbre, copie, anciennes[i], dates, abime)
            if doute:
                verrouillees.add(i)
    choix: dict[str, dict[str, Any]] = {}
    jugees: dict[str, tuple[dict | None, frozenset[str]]] = {}
    regles = Masquage(
        frozenset(sensibles),
        frozenset(verrouillees),
        choix,
        illisible=illisible,
        perdues=perdues,
        jugees=jugees,
    )
    for i, arbre in arbres.items():
        # Source illisible : les filtres ne seraient masqués que par les valeurs connues.
        noms = colonnes | anciennes.get(i, set())
        jugees[i] = (arbre, frozenset(noms))
        choix[i] = _choix_vide() if illisible else _choix(arbre, noms, regles.texte)
    return regles


def colonnes_du_contrat(dossier: Path, table: str) -> dict[str, list[str]]:
    """Spec 109 : `{colonnes, sensibles, retirees}` du contrat écrit, sans casse. `retirees` : les
    colonnes sensibles que le fichier a perdues un jour (l'une d'elles a pu revenir sans sa marque).
    Le contrat d'une source supprimée reste sur le disque."""
    contrat = contrats.contrat_enregistre(dossier, table) or {}
    colonnes = [c for c in contrat.get("colonnes") or [] if isinstance(c, dict)]
    return {
        "colonnes": sorted({str(c.get("nom")).lower() for c in colonnes}),
        "sensibles": sorted(
            {str(c.get("nom")).lower() for c in colonnes if c.get("sensible") is True}
        ),
        "retirees": sorted({str(n).lower() for n in contrat.get("sensibles_retirees") or []}),
    }


def valeurs_sensibles_perdues(
    dossier: Path,
    sql: str | None,
    sources: Mapping[str, str],
    avant: Mapping[str, Mapping[str, Iterable[str]]],
) -> bool:
    """Spec 109 : le masquage cherche les valeurs sensibles dans la source d'aujourd'hui. Vrai quand
    ce n'est plus celle qu'a lue `sql` (`sources` : les empreintes notées au calcul), et que `sql`
    touche une colonne devenue sensible depuis `avant` (`colonnes_du_contrat` de chaque table au
    calcul) : ses valeurs ne se retrouvent plus, il faut tout masquer. Une colonne qui a disparu
    a pu être renommée, donc être celle-là. Dans le doute, vrai."""
    profils = profils_des_sources(dossier)
    sensibles: set[str] = set()
    changees: set[str] = set()
    for table, empreinte in sources.items():
        profil = profils.get(table)
        actuelle = None if profil is None else empreinte_source(dossier, table, profil)
        if actuelle is not None and actuelle == empreinte:
            continue
        ecrit = sous(dossier, "sources", f"{table}.contrat.json").is_file()
        if ecrit and contrats.contrat_enregistre(dossier, table) is None:
            return True  # contrat abîmé : on ne sait pas ce qui est sensible
        vue, contrat = avant.get(table) or {}, colonnes_du_contrat(dossier, table)
        # Seules les colonnes sensibles à la copie y sont déjà masquées, pas les retirées d'alors.
        devenues = {*contrat["sensibles"], *contrat["retirees"]} - set(vue.get("sensibles") or ())
        if devenues:
            # Toute colonne disparue peut être l'une d'elles sous un autre nom : on ne cherche pas à
            # suivre les renommages, quitte à masquer trop.
            sensibles |= devenues | (set(vue.get("colonnes") or ()) - set(contrat["colonnes"]))
            changees.add(table.lower())
    if not sensibles:
        return False
    con = duckdb.connect(":memory:")
    try:
        arbre = lire_arbre(con, sql) if isinstance(sql, str) else None
        return arbre is None or _touche(arbre, sensibles, _noms_de_tables(arbre, changees))
    except Exception:
        return True  # `_VerrouError`, arbre trop profond…
    finally:
        con.close()


def tableau(contenu: bytes, analyse: str) -> tuple[list[str], list[list[str]]]:
    """En-tête et lignes d'un CSV d'analyse, ou un refus qui nomme l'analyse (sans chemin)."""
    try:
        # Lignes vides sautées, comme `csv.DictReader` : les rangs restent ceux des preuves.
        lignes = [ligne for ligne in csv.reader(io.StringIO(contenu.decode("utf-8"))) if ligne]
    except (UnicodeDecodeError, csv.Error):
        raise ErreurProjet(f"Analyse illisible : {analyse}.") from None
    return (lignes[0], lignes[1:]) if lignes else ([], [])


def analyse_rendue(
    analyse: str,
    meta: Mapping[str, Any],
    colonnes: list[str],
    lignes: list[list[str]],
    regles: Masquage,
    avertissements: Any = None,
) -> dict[str, Any]:
    """`{id, sql, description, choix, avertissements, colonnes, lignes}` : `lignes` masquées par
    `regles`, `MAX_LIGNES_TABLEAU` au plus ; `avertissements` (ceux de `meta` par défaut) passés
    au masquage des valeurs sensibles."""
    sql = meta.get("sql")
    description = meta.get("description")
    brutes = meta.get("avertissements") if avertissements is None else avertissements
    liste = brutes if isinstance(brutes, list) else []
    return {
        "id": analyse,
        "sql": regles.sql(analyse, sql) if isinstance(sql, str) else "",
        "description": regles.texte(description) if isinstance(description, str) else "",
        "choix": regles.choix.get(analyse) or _choix_vide(),
        "avertissements": [
            {
                "code": a["code"],
                "texte": regles.texte(a["texte"]),
                **({"classe": a["classe"]} if isinstance(a.get("classe"), str) else {}),  # spec 74
            }
            for a in liste
            if isinstance(a, dict)
            and isinstance(a.get("code"), str)
            and isinstance(a.get("texte"), str)
        ],
        "colonnes": colonnes,
        "lignes": regles.masquer(analyse, lignes[:MAX_LIGNES_TABLEAU]),
    }


def copie_d_analyse(contenu: bytes, meta: Mapping[str, Any]) -> Copie:
    """Spec 110 : une analyse de `analyses/`, peut-être calculée sur un ancien dépôt."""
    sources = meta.get("sources")
    return Copie(contenu, sources if isinstance(sources, dict) else {})


def regles_des_analyses(dossier: Path, ids: Iterable[str]) -> Masquage:
    """Spec 111 : les règles pour citer des analyses du projet (`ids` valides) hors de leur tableau :
    description, filtres. Un projet sans colonne sensible ne relit rien."""
    if not _contrats_sensibles(dossier, profils_des_sources(dossier)):
        return Masquage(frozenset(), frozenset(), {})
    sqls: dict[str, str | None] = {}
    copies: dict[str, Copie] = {}
    for i in ids:
        with contextlib.suppress(OSError, ValueError, ErreurProjet):
            meta = lire_json(sous(dossier, "analyses", f"{i}.json"))
            meta = meta if isinstance(meta, dict) else {}
            sqls[i] = sql if isinstance(sql := meta.get("sql"), str) else None
            contenu = sous(dossier, "analyses", f"{i}.csv").read_bytes()
            copies[i] = copie_d_analyse(contenu, meta)
    return masquage(dossier, sqls, copies)


def lire_analyse(racine: Path, projet: str, analyse: str) -> dict[str, Any]:
    """Spec 29 : une analyse du projet (`analyses/`), pour l'étape de la conversation : SQL,
    description, choix, avertissements et tableau masqué (`analyse_rendue`)."""
    dossier = projet_existant(racine, projet)
    if not isinstance(analyse, str) or not RE_PROJET.fullmatch(analyse):
        raise ErreurProjet(f"Identifiant d'analyse invalide : {analyse!r}.")
    fichier = sous(dossier, "analyses", f"{analyse}.csv")
    if not fichier.is_file():
        raise ErreurProjet(f"Analyse inconnue : {analyse}.")
    try:
        meta = lire_json(sous(dossier, "analyses", f"{analyse}.json"))
    except (OSError, ValueError, ErreurProjet):
        meta = {}
    meta = meta if isinstance(meta, dict) else {}
    contenu = fichier.read_bytes()
    colonnes, lignes = tableau(contenu, analyse)
    sql = meta.get("sql")
    sqls = {analyse: sql if isinstance(sql, str) else None}
    regles = masquage(dossier, sqls, {analyse: copie_d_analyse(contenu, meta)})
    rendue = analyse_rendue(analyse, meta, colonnes, lignes, regles)
    # Choix de la méta (spec 28 ; vides pour une analyse d'avant), filtres passés au masquage du
    # moment. Une version, elle, les relit dans l'arbre de son SQL figé (`supports`).
    choix = meta.get("choix")
    if isinstance(choix, dict):
        filtres = choix.get("filtres")
        filtres = (
            [regles.texte(f) for f in filtres if isinstance(f, str)]
            if isinstance(filtres, list)
            else []
        )
        rendue["choix"] = {**choix, "filtres": filtres}
    else:
        rendue["choix"] = _choix_vide()
    return rendue


# --- Spec 115 : une analyse déjà calculée, relue par le modèle ------------------------------------

# Les outils qui mettent une analyse sous les yeux du modèle, et l'argument qui la nomme.
ID_D_ANALYSE = {"interroger": "id", "relire": "analyse"}
LONGUEUR_DESCRIPTION_RELUE = 300
LONGUEUR_FILTRES_RELUS = 300
PREFIXE_DECOMPOSITION = "pourquoi-"


def requete_de(racine: Path, projet: str, analyse: str) -> str | None:
    """Le SQL enregistré de cette analyse ; `None` s'il ne se lit pas. Il reste dans le code : une
    constante peut y citer une valeur sensible."""
    try:
        meta = lire_json(sous(projet_existant(racine, projet), "analyses", f"{analyse}.json"))
    except (OSError, ValueError, ErreurProjet):
        return None
    sql = meta.get("sql") if isinstance(meta, dict) else None
    return sql if isinstance(sql, str) and sql.strip() else None


def empreinte_requete(sql: str | None) -> str:
    """Ce qu'un fil garde d'une requête relue, pour voir qu'une autre conversation l'a changée."""
    return hashlib.sha256((sql or "").encode("utf-8")).hexdigest()


def relire(racine: Path, projet: str, analyse: str) -> Resultat:
    """Spec 115 : le résultat enregistré d'une analyse du projet, sous la forme d'un aperçu
    d'`interroger`, masqué par le contrat du moment (`lire_analyse`). Rien n'est écrit. Une analyse
    périmée (spec 22) est recalculée par `interroger`, avec sa requête : le modèle ne la voit pas."""
    try:
        return nettoye(_relire(racine, projet, analyse), racine)
    except (OSError, ValueError, ErreurProjet):
        return Resultat(
            False, f"Refusé : {analyse} ne se lit pas. Refais la requête avec interroger."
        )


def _relire(racine: Path, projet: str, analyse: str) -> Resultat:
    try:
        dossier = projet_existant(racine, projet)
    except ErreurProjet as erreur:
        return Resultat(False, f"Refusé : {erreur} Ouvre un projet existant.")
    if not isinstance(analyse, str) or not RE_PROJET.fullmatch(analyse):
        return Resultat(
            False,
            "Refusé : id d'analyse invalide. Donne à relire un id des analyses déjà calculées.",
        )
    if not sous(dossier, "analyses", f"{analyse}.csv").is_file():
        return Resultat(
            False, f"Refusé : aucune analyse {analyse} dans ce projet. Calcule-la avec interroger."
        )
    meta = lire_json(sous(dossier, "analyses", f"{analyse}.json"))
    if not isinstance(meta, dict):
        raise ErreurProjet(f"Analyse illisible : {analyse}.")
    # Spec 71, comme `interroger` : ni une source archivée, ni un état des archives illisible.
    if lignes_illisibles(dossier):
        return Resultat(False, f"Refusé : {LIGNES_ILLISIBLES}")
    sources = meta.get("sources")
    lues = sources if isinstance(sources, dict) else tables_lues(str(meta.get("sql") or "")) or ()
    if archivees := sorted(sources_archivees(dossier).intersection(lues)):
        return Resultat(False, refus_archivee(archivees[0]))
    fait = f"Relue, calculée le {str(meta.get('calculee_le') or '')[:10] or 'jour inconnu'}"
    # Lues avant un recalcul : ensuite, les valeurs que la source a perdues ne se reconnaissent plus.
    regles = regles_des_analyses(dossier, [analyse])
    if analyse in perimees(dossier):
        if analyse.startswith(PREFIXE_DECOMPOSITION):
            return Resultat(
                False,
                f"Refusé : une source de {analyse} a changé depuis le calcul. Dis à l'utilisateur de "
                "relancer /pourquoi.",
            )
        refaite = interroger(
            racine,
            projet,
            requete_de(racine, projet, analyse),
            analyse,
            regles.texte(str(meta.get("description") or "")),
        )
        if not refaite.ok:
            # Texte fixe : l'erreur citerait un SQL que ce fil n'a pas écrit, et ses constantes.
            return Resultat(
                False,
                f"Refusé : une source de {analyse} a changé, et sa requête ne passe plus. Refais le "
                "calcul avec interroger, depuis les sources du moment.",
            )
        fait = "Une source a changé depuis : calcul refait"
    lue = lire_analyse(racine, projet, analyse)
    # `lire_analyse` masque les textes et les cellules, pas les noms de colonnes : un alias peut être
    # une valeur (`AS "Dupont"`), devenue sensible depuis. Puis tout repasse par les règles d'avant.
    actuelles = regles_des_analyses(dossier, [analyse])
    colonnes = [actuelles.texte(regles.texte(c)) for c in lue["colonnes"]]
    lignes = [
        # `masquer` ignore une constante du SQL recopiée dans une cellule, que la source a perdue.
        [MASQUE if regles.texte(c) == MASQUE else c for c in ligne]
        for ligne in regles.masquer(analyse, lue["lignes"])
    ]
    cellules = [c for ligne in lignes for c in ligne]
    verrou = bool(cellules) and all(c == MASQUE for c in cellules)
    brutes = [{"code": a["code"], "texte": regles.texte(a["texte"])} for a in lue["avertissements"]]
    description = regles.texte(" ".join(lue["description"].split()))
    description = _court(description, LONGUEUR_DESCRIPTION_RELUE)
    filtres = _court(regles.texte(", ".join(lue["choix"]["filtres"])), LONGUEUR_FILTRES_RELUS)
    tete = f"{fait}. {description}"
    if filtres:
        tete += f"\nFiltres : {filtres}"
    pieds = (
        LIGNE_MASQUE if any(c == MASQUE for c in cellules) else "",
        controles.sous_apercu(brutes, verrou),
        sous_apercu(racine, projet, colonnes, lignes),
    )
    return Resultat(
        True,
        _apercu(analyse, colonnes, lignes, "\n".join(p for p in pieds if p), tete),
        avertissements=_classes(brutes, verrou),
    )


# --- Spec 112 : plusieurs requêtes en lecture, sur une seule connexion ----------------------------


def _texte_sql(texte: str) -> str:
    return "'" + texte.replace("'", "''") + "'"


@lru_cache(maxsize=64)
def _lecture_du_csv(fichier: Path, _etat: tuple[int, int, int]) -> str:
    """La fonction de lecture d'une source, ses types décidés une fois sur tout le fichier : les
    redécider à chaque filtre prend neuf dixièmes du chargement (0,75 s pour 38 Mo). `_etat` (date,
    taille, numéro) : un fichier remplacé se relit."""
    con = duckdb.connect(":memory:")
    try:
        lu = con.execute(
            "SELECT Delimiter, Quote, Escape, Comment, SkipRows, Columns, DateFormat, TimestampFormat "
            "FROM sniff_csv(?, header=true, sample_size=-1)",
            [str(fichier)],
        ).fetchall()[0]
    except duckdb.Error:  # `sniff_csv` refuse quelques fichiers que `read_csv` lit
        return "read_csv(?, header=true, sample_size=-1)"
    finally:
        con.close()
    *signes, sautees, colonnes, jour, moment = lu
    noms = ("delim", "quote", "escape", "comment")
    options = [
        f"{nom}={_texte_sql('' if signe == '(empty)' else signe)}"
        for nom, signe in zip(noms, signes, strict=True)
    ]
    types = ", ".join(f"{_texte_sql(c['name'])}: {_texte_sql(c['type'])}" for c in colonnes)
    options += [f"skip={int(sautees)}", f"columns={{{types}}}"]
    options += [f"dateformat={_texte_sql(jour)}"] if jour else []
    options += [f"timestampformat={_texte_sql(moment)}"] if moment else []
    return f"read_csv(?, auto_detect=false, header=true, {', '.join(options)})"


@dataclass(frozen=True)
class Condition:
    """Les lignes gardées d'une source : celles dont `colonne` vaut une des `valeurs` (rendues par
    `SourcesChargees.modalites`, donc du type de la colonne), ou dont le jour va de `debut` à `fin`."""

    table: str
    colonne: str
    valeurs: tuple[Any, ...] = ()
    debut: date | None = None
    fin: date | None = None

    def sql(self) -> tuple[str, list[Any]]:
        colonne = _guillemets(self.colonne)
        if self.debut is not None and self.fin is not None:
            return f"CAST({colonne} AS DATE) BETWEEN ? AND ?", [self.debut, self.fin]
        if not self.valeurs:  # la valeur choisie n'est que dans une autre table du filtre
            return "false", []
        return f"{colonne} IN ({', '.join('?' * len(self.valeurs))})", list(self.valeurs)


Lignes = tuple[list[str], list[list[str]]]


class SourcesChargees:
    """Spec 112, décision 0037 : les sources d'un onglet de tableau de bord, chargées une fois dans une
    connexion en mémoire que ses requêtes partagent. Rien n'est écrit dans le projet. `tables` : celles
    qui se sont chargées, jamais une source archivée (spec 71).

    Avant `executer` ne tourne que du SQL du code ; celui d'une vignette attend le verrou."""

    def __init__(self, dossier: Path, tables: Iterable[str]) -> None:
        def lecture(table: str) -> tuple[str, Path, str] | None:
            # Un fichier absent ou illisible ne prive que les vignettes qui le lisent.
            with contextlib.suppress(duckdb.Error, OSError):
                fichier = sous(dossier, "sources", f"{table}.csv")
                etat = (e := fichier.stat()).st_mtime_ns, e.st_size, e.st_ino
                return table, fichier, _lecture_du_csv(fichier, etat)
            return None

        presentes = set(tables) & set(profils_des_sources(dossier)) - sources_archivees(dossier)
        with ThreadPoolExecutor() as fils:  # détecter les types d'un fichier n'occupe qu'un cœur
            lectures = list(fils.map(lecture, sorted(presentes)))
        self._con = duckdb.connect(":memory:")
        self._con.execute("SET temp_directory = ''")
        self.tables: set[str] = set()
        for table, fichier, fonction in filter(None, lectures):
            with contextlib.suppress(duckdb.Error):
                self._con.execute(
                    f"CREATE TABLE {_guillemets(table)} AS SELECT * FROM {fonction}", [str(fichier)]
                )
                self.tables.add(table)

    def __enter__(self) -> "SourcesChargees":
        return self

    def __exit__(self, *_: object) -> None:
        self._con.close()

    def modalites(self, table: str, colonne: str, maximum: int) -> list[tuple[Any, int]]:
        """Les valeurs de la source entière et leur nombre de lignes, `maximum` au plus, sans les
        cellules vides."""
        c = _guillemets(colonne)
        return self._con.execute(
            f"SELECT {c}, count(*) FROM {_guillemets(table)} WHERE {c} IS NOT NULL "
            f"GROUP BY 1 LIMIT {int(maximum)}"
        ).fetchall()

    def bornes(self, table: str, colonne: str) -> tuple[datetime, datetime] | None:
        """La première et la dernière date de la source entière, `None` si elle n'en a aucune. Les dates
        qui n'en sont pas ne comptent pas : 9999-12-31 ou 2999-12-31 pour « pas de fin », 0001-01-01
        pour « vide ». Le calendrier de Python s'arrête d'ailleurs à l'an 9999."""
        c = _guillemets(colonne)
        jour = f"CAST({c} AS DATE)"
        ligne = self._con.execute(
            f"SELECT min(CAST({c} AS TIMESTAMP)), max(CAST({c} AS TIMESTAMP)) "
            f"FROM {_guillemets(table)} "
            f"WHERE year({jour}) BETWEEN 2 AND 9998 AND {jour} <> DATE '2999-12-31'"
        ).fetchone()
        return None if ligne is None or ligne[0] is None else (ligne[0], ligne[1])

    def executer(
        self, racine: Path, demandes: Mapping[str, tuple[str, tuple[Condition, ...]]]
    ) -> dict[str, Lignes | str]:
        """L'en-tête et les lignes de chaque requête, calculées comme si les sources ne contenaient que
        les lignes de ses conditions ; ou le code de son échec, `delai`, `trop_de_lignes` ou `requete`,
        qui ne touche qu'elle. Ne s'appelle qu'une fois : la connexion est ensuite verrouillée. Les
        cellules ne sont pas masquées."""
        curseurs: dict[tuple[Condition, ...], duckdb.DuckDBPyConnection] = {}
        for _, conditions in demandes.values():
            if conditions not in curseurs:
                curseurs[conditions] = self._filtrer(conditions, f"filtre_{len(curseurs)}")
        _verrouiller(self._con)
        fin = monotonic() + config.DELAI_ONGLET_S
        rendus: dict[str, Lignes | str] = {}
        for cle, (sql, conditions) in demandes.items():
            delai = min(config.DELAI_REQUETE_S, fin - monotonic())
            if delai <= 0:
                rendus[cle] = "delai"
                continue
            # Le texte d'une erreur peut citer une donnée ou une constante : il n'est pas rendu.
            sortie = _executer(curseurs[conditions], sql, delai, racine, erreur_fixe=True)
            if isinstance(sortie, str):
                rendus[cle] = "delai" if sortie.startswith(DEBUT_INTERROMPUE) else "requete"
            elif len(sortie[1]) > config.MAX_LIGNES_ANALYSE:
                rendus[cle] = "trop_de_lignes"
            else:
                rendus[cle] = (sortie[0], [[_texte_cellule(v) for v in li] for li in sortie[1]])
        return rendus

    def _filtrer(self, conditions: tuple[Condition, ...], base: str) -> duckdb.DuckDBPyConnection:
        """Un curseur où chaque table de `conditions` est réduite à ses lignes gardées : une copie, dans
        une base à part que le curseur lit en premier. Le SQL de la vignette n'est pas touché."""
        curseur = self._con.cursor()
        if not conditions:
            return curseur
        self._con.execute(f"ATTACH ':memory:' AS {base}")
        for table in sorted({c.table for c in conditions}):
            clauses, parametres = [], []
            for clause, valeurs_liees in (c.sql() for c in conditions if c.table == table):
                clauses.append(clause)
                parametres += valeurs_liees
            nom = _guillemets(table)
            self._con.execute(
                f"CREATE TABLE {base}.main.{nom} AS SELECT * FROM memory.main.{nom} "
                f"WHERE {' AND '.join(clauses)}",
                parametres,
            )
        curseur.execute(f"SET search_path = '{base}.main,memory.main'")
        return curseur
