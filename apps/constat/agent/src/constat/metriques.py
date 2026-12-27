"""Métriques nommées (spec 26) : `metriques.json` du projet, validation par le code, additivité,
lignes du contexte et reconnaissance d'une métrique après une requête.

Expression et filtre sont du SQL saisi par l'utilisateur. Règles (spec 22) :

- la table est comparée aux sources du projet avant d'entrer dans un SQL ;
- la définition est jugée sur l'arbre (`requetes.lire_arbre`, qui analyse sans lier ni
  exécuter), jamais sur le texte : une seule instruction `SELECT` de forme fixe, liste blanche
  de classes d'expression, colonnes de la table seulement, aucune colonne sensible du contrat ;
- elle n'est exécutée (type du résultat, délai) que sur une connexion verrouillée par
  `requetes._verrouiller`, sous `DELAI_REQUETE_S`, jamais sur la connexion par défaut ;
- un refus ne recopie aucune cellule : seules les erreurs d'analyse et de liaison de DuckDB, qui
  ne citent que la requête, sont rendues (première ligne, coupée).

L'expression n'est exécutée que par `definir`, `tester` et `revalider` (dépôt et suppression
d'une source). Le verdict d'exécution est écrit dans `metriques.verdicts.json`, par id et par
empreinte de la source. `lire` rejoue les contrôles statiques et relit ce verdict : elle
n'exécute rien et n'écrit rien, donc la tête ne dépend que des fichiers (décision 0008).
"""

import contextlib
import functools
import hashlib
import math
import re
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from constat import config, contrats, requetes, valeurs
from constat.projets import (
    POLARITES,
    TYPES_NOMBRE,
    ErreurProjet,
    ecrire_json,
    empreinte_source,
    lire_json,
    profils_des_sources,
    projet_existant,
    sous,
)

FICHIER = "metriques.json"
# Verdicts d'exécution : `{id: {empreinte, sql, raison}}`, `empreinte` celle de la source au
# moment de l'exécution, `sql` le SHA-256 du SQL bâti. Jamais de valeur de cellule.
FICHIER_VERDICTS = "metriques.verdicts.json"
CHAMPS = (
    "id",
    "libelle",
    "description",
    "table",
    "expression",
    "filtre",
    "unite",
    "polarite",
    "synonymes",
)
RE_ID = re.compile(r"[a-z0-9_]{2,40}")
TEXTES = {"libelle": 80, "description": 300, "unite": 80}
LONGUEUR_SQL = 300
MAX_SYNONYMES = 10
LONGUEUR_SYNONYME = 80
LONGUEUR_RAISON = 200
LONGUEUR_NOM = 60

VALIDE, CASSEE = "valide", "cassee"
LIBELLES_POLARITE = {
    "HIGHER_IS_BETTER": "hausse bonne",
    "LOWER_IS_BETTER": "baisse bonne",
    "TARGET_BASED": "cible",
    "NEUTRAL_CATEGORICAL": "neutre",
}

# Classes d'expression permises dans une métrique (liste blanche) ; toute autre est refusée.
CLASSES_PERMISES = frozenset(
    {"FUNCTION", "CONSTANT", "COLUMN_REF", "CAST", "TYPE", "CASE", "COMPARISON"}
    | {"CONJUNCTION", "OPERATOR", "BETWEEN", "COLLATE"}
)
# Agrégats qui se somment (sans DISTINCT) ; tout autre agrégat rend la métrique non additive.
AGREGATS_ADDITIFS = frozenset({"sum", "count", "count_star"})
DIVISIONS = frozenset({"/", "//", "divide", "fdiv"})
LECTURE = "la définition sort de son expression ou de son filtre"
SOURCE_ILLISIBLE = "source illisible"
# Expression et filtre cités dans une ligne d'écart, au plus (la ligne part sous l'aperçu).
LONGUEUR_ECART = 120

# Affichage : chevrons neutralisés dans les textes ; dans le SQL, seul un `<` qui ouvrirait une
# balise (suivi de `/`, `!`, `?` ou d'une lettre) l'est, pour garder `<`, `<=` et `<>`.
_CHEVRONS = str.maketrans({"<": chr(0x2039), ">": chr(0x203A)})
_RE_BALISE = re.compile(r"<(?=[/!?A-Za-z])")
# Caractères de contrôle, séparateurs de ligne Unicode et caractères invisibles (U+200B à U+200F).
_INVISIBLES = "".join(map(chr, (0x85, 0x2028, 0x2029))) + chr(0x200B) + "-" + chr(0x200F)
_RE_CONTROLE = re.compile(r"[\x00-\x1f\x7f" + _INVISIBLES + "]+")
# Forme réduite : espaces retirées autour de ces caractères.
_SEPARATEURS = frozenset("(),=<>!+-*/%|:;^&~")
# Forme réduite : préfixe d'alias ou de table d'une colonne (`v.`, `ventes.`, `"v".`).
_RE_PREFIXE = re.compile(r'(?<![\w$."])(?:[a-z_][\w$]*|"[^"]*")\.(?=[a-z_"])')


class _RefusError(Exception):
    """Raison d'un refus, sans le nom de la métrique."""


# --- Fichier et champs --------------------------------------------------------------------------


def _court(texte: str, limite: int) -> str:
    return texte if len(texte) <= limite else texte[: limite - 1] + "…"


def _nom(m: object) -> str:
    """L'id d'une métrique pour un message : tel quel s'il est valide, sinon sa forme `repr`."""
    id_ = m.get("id") if isinstance(m, dict) else None
    if isinstance(id_, str) and RE_ID.fullmatch(id_):
        return id_
    return _court(repr(id_), 80)


def _texte_champ(m: dict, champ: str, limite: int) -> str:
    valeur = m.get(champ)
    if valeur is None:
        return ""
    if not isinstance(valeur, str):
        raise _RefusError(f"{champ} : un texte est attendu")
    if len(valeur) > limite:
        raise _RefusError(f"{champ} trop long ({limite} caractères au plus)")
    return valeur


def _champs(m: object) -> dict[str, Any]:
    """Les champs de la spec, contrôlés ; les champs calculés reçus sont ignorés."""
    if not isinstance(m, dict):
        raise _RefusError("un objet est attendu")
    id_ = m.get("id")
    if not isinstance(id_, str) or not RE_ID.fullmatch(id_):
        raise _RefusError("id invalide (minuscules, chiffres et _, de 2 à 40 caractères)")
    propre: dict[str, Any] = {"id": id_}
    for champ, limite in TEXTES.items():
        propre[champ] = _texte_champ(m, champ, limite)
    if not propre["libelle"].strip():
        raise _RefusError("libellé vide")
    table = m.get("table")
    if not isinstance(table, str) or not table:
        raise _RefusError("table manquante")
    propre["table"] = table
    propre["expression"] = _texte_champ(m, "expression", LONGUEUR_SQL)
    if not propre["expression"].strip():
        raise _RefusError("expression vide")
    filtre = _texte_champ(m, "filtre", LONGUEUR_SQL)
    propre["filtre"] = filtre if filtre.strip() else ""  # un filtre fait d'espaces : aucun filtre
    if m.get("polarite") not in POLARITES:
        raise _RefusError(f"polarité inconnue {_court(repr(m.get('polarite')), 40)}")
    propre["polarite"] = m["polarite"]
    synonymes = m.get("synonymes")
    synonymes = [] if synonymes is None else synonymes
    if not isinstance(synonymes, list) or not all(isinstance(s, str) for s in synonymes):
        raise _RefusError("synonymes : une liste de textes est attendue")
    if len(synonymes) > MAX_SYNONYMES:
        raise _RefusError(f"trop de synonymes ({MAX_SYNONYMES} au plus)")
    if any(len(s) > LONGUEUR_SYNONYME for s in synonymes):
        raise _RefusError(f"synonyme trop long ({LONGUEUR_SYNONYME} caractères au plus)")
    propre["synonymes"] = list(synonymes)
    return {champ: propre[champ] for champ in CHAMPS}


def _lire_fichier(dossier: Path) -> list[Any]:
    """Le contenu de `metriques.json` (liste nue) ; `[]` s'il est absent ou illisible."""
    chemin = sous(dossier, FICHIER)
    if not chemin.is_file():
        return []
    try:
        brut = lire_json(chemin)
    except (OSError, ValueError):
        return []
    return brut if isinstance(brut, list) else []


def ids(dossier: Path) -> set[str]:
    """Les ids écrits dans le fichier, valides ou cassées (lien d'un terme du glossaire)."""
    return {
        m["id"]
        for m in _lire_fichier(dossier)
        if isinstance(m, dict) and isinstance(m.get("id"), str)
    }


# --- Validation sur l'arbre ---------------------------------------------------------------------


@dataclass(frozen=True)
class _Table:
    nom: str
    colonnes: frozenset[str]  # minuscules
    sensibles: frozenset[str]  # minuscules, contrat du moment
    semi: dict[str, str]  # colonne semi-additive (minuscules) : `non_additive_sur`
    empreinte: str | None


def _table(dossier: Path, profils: dict[str, dict], nom: str) -> _Table | None:
    """La source `nom` du projet, comparée exactement aux tables des profils ; `None` sinon."""
    profil = profils.get(nom)
    if profil is None:
        return None
    colonnes = frozenset(
        c["nom"].lower()
        for c in profil.get("colonnes") or []
        if isinstance(c, dict) and isinstance(c.get("nom"), str)
    )
    sensibles = frozenset(c.lower() for c in contrats.colonnes_sensibles(dossier, nom))
    contrat = contrats.contrat_de(dossier, nom)
    semi = {
        c["nom"].lower(): str(c.get("non_additive_sur") or "")
        for c in contrat.get("colonnes") or []
        if isinstance(c, dict)
        and isinstance(c.get("nom"), str)
        and c.get("additivite") == "semi_additive"
    }
    return _Table(nom, colonnes, sensibles, semi, empreinte_source(dossier, nom, profil))


def sql_de(m: dict[str, Any]) -> str:
    """Le SQL bâti d'une métrique. Retours à la ligne autour de chaque fragment : un `--` de
    l'utilisateur ne peut pas avaler la suite (la parenthèse, le `FROM`, le filtre)."""
    sql = f"SELECT (\n{m['expression']}\n) FROM {requetes._guillemets(m['table'])}"
    return sql + (f" WHERE (\n{m['filtre']}\n)" if m["filtre"] else "")


def _premiere_ligne(erreur: Exception) -> str:
    lignes = str(erreur).strip().splitlines()
    return _court(lignes[0] if lignes else type(erreur).__name__, LONGUEUR_RAISON)


def _illisible(con: duckdb.DuckDBPyConnection, sql: str) -> str:
    """Raison d'un SQL dont l'arbre ne se lit pas : erreur d'analyse de DuckDB, ou nombre
    d'instructions (le découpage n'analyse que le texte, sans lier ni exécuter)."""
    try:
        instructions = con.extract_statements(sql)
    except duckdb.Error as erreur:
        return f"la définition ne se lit pas comme une requête SELECT ({_premiere_ligne(erreur)})"
    if len(instructions) != 1:
        return f"{len(instructions)} instructions au lieu d'une seule (seconde instruction refusée)"
    return "la définition ne se lit pas comme une seule requête SELECT"


def _noeud(arbre: dict, table: str | None, filtre: bool) -> dict:
    """Le `SELECT_NODE` d'une forme fixe : une expression, `FROM` la table seule (aucune table
    si `table` vaut `None`), `WHERE` si et seulement s'il y a un filtre, aucune autre clause."""
    noeud = arbre.get("node")
    if not isinstance(noeud, dict):
        raise _RefusError(LECTURE)
    if noeud.get("type") == "SET_OPERATION_NODE":
        raise _RefusError("UNION, INTERSECT ou EXCEPT refusés : une seule requête SELECT")
    if noeud.get("type") != "SELECT_NODE":
        raise _RefusError("seule une requête SELECT est permise")
    if arbre.get("named_param_map"):
        raise _RefusError("paramètre refusé")
    cte = noeud.get("cte_map")
    if (
        noeud.get("modifiers")
        or (cte.get("map") if isinstance(cte, dict) else cte)
        or noeud.get("group_expressions")
        or noeud.get("group_sets")
        or noeud.get("having") is not None
        or noeud.get("qualify") is not None
        or noeud.get("sample") is not None
        or noeud.get("aggregate_handling") != "STANDARD_HANDLING"
    ):
        raise _RefusError("clause refusée (WITH, GROUP BY, HAVING, ORDER BY, LIMIT, DISTINCT…)")
    liste = noeud.get("select_list")
    if not isinstance(liste, list) or len(liste) != 1:
        raise _RefusError("une seule expression est attendue")
    _source(noeud.get("from_table"), table)
    if (noeud.get("where_clause") is not None) != filtre:
        raise _RefusError(LECTURE)
    return noeud


def _contient_type(valeur: Any, type_: str) -> bool:
    if isinstance(valeur, list):
        return any(_contient_type(v, type_) for v in valeur)
    if isinstance(valeur, dict):
        return valeur.get("type") == type_ or any(_contient_type(v, type_) for v in valeur.values())
    return False


def _source(source: Any, table: str | None) -> None:
    if not isinstance(source, dict):
        raise _RefusError(LECTURE)
    if _contient_type(source, "TABLE_FUNCTION"):
        raise _RefusError("fonction de table refusée")
    if table is None:
        if source.get("type") != "EMPTY":
            raise _RefusError("l'expression ne doit citer aucune table")
        return
    if source.get("type") != "BASE_TABLE":
        autres = sorted(requetes._noms_base_table(source) - {table})
        raise _RefusError(f"autre table citée : {', '.join(autres)}" if autres else LECTURE)
    if (
        source.get("table_name") != table
        or source.get("schema_name")
        or source.get("catalog_name")
        or source.get("alias")
        or source.get("column_name_alias")
        or source.get("sample") is not None
        or source.get("at_clause") is not None
    ):
        raise _RefusError(LECTURE)


@functools.cache
def _agregats() -> frozenset[str]:
    """Noms des fonctions d'agrégat de DuckDB (catalogue intégré, aucune donnée lue)."""
    con = duckdb.connect(":memory:")
    try:
        lignes = con.execute(
            "SELECT DISTINCT function_name FROM duckdb_functions() "
            "WHERE function_type = 'aggregate'"
        ).fetchall()
    finally:
        con.close()
    return frozenset(str(nom).lower() for (nom,) in lignes)


def _est_agregat(fonction: dict) -> bool:
    nom = fonction.get("function_name")
    return (
        isinstance(nom, str)
        and nom.lower() in _agregats()
        and not fonction.get("is_operator")
        and not fonction.get("schema")
        and not fonction.get("catalog")
    )


class _Analyse:
    """Parcours d'une expression de l'arbre : liste blanche de classes, colonnes, agrégats."""

    def __init__(self, table: _Table) -> None:
        self.table = table
        self.agregats: list[dict] = []

    def visiter(self, valeur: Any) -> None:
        if isinstance(valeur, list):
            for element in valeur:
                self.visiter(element)
            return
        if not isinstance(valeur, dict):
            return
        classe = valeur.get("class")
        if classe is None:
            if str(valeur.get("type", "")).endswith("_NODE") or "table_name" in valeur:
                raise _RefusError("sous-requête refusée")
        elif classe == "SUBQUERY":
            raise _RefusError("sous-requête refusée")
        elif classe == "WINDOW":
            raise _RefusError("fonction de fenêtre (OVER) refusée")
        elif classe not in CLASSES_PERMISES:
            raise _RefusError(f"forme refusée dans une métrique ({_court(str(classe), 40)})")
        elif classe == "COLUMN_REF":
            self.colonne(valeur)
        elif classe == "FUNCTION" and _est_agregat(valeur):
            self.agregats.append(valeur)
        for enfant in valeur.values():
            self.visiter(enfant)

    def colonne(self, e: dict) -> None:
        noms = e.get("column_names")
        if not isinstance(noms, list) or not noms or not all(isinstance(n, str) for n in noms):
            raise _RefusError(LECTURE)
        cite = _court(".".join(noms), LONGUEUR_NOM * 2)
        if len(noms) > 2 or (len(noms) == 2 and noms[0].lower() != self.table.nom):
            raise _RefusError(
                f"colonne d'une autre table : {cite} (seule {self.table.nom} est lue)"
            )
        nom = noms[-1].lower()
        if nom not in self.table.colonnes:
            raise _RefusError(f"colonne inconnue dans {self.table.nom} : {cite}")
        if nom in self.table.sensibles:
            raise _RefusError(f"colonne sensible refusée : {cite}")


def _colonnes_sous(valeur: Any) -> list[str]:
    """Noms (minuscules) des colonnes citées sous `valeur`."""
    if isinstance(valeur, list):
        return [c for v in valeur for c in _colonnes_sous(v)]
    if not isinstance(valeur, dict):
        return []
    if valeur.get("class") == "COLUMN_REF":
        noms = valeur.get("column_names")
        return [str(noms[-1]).lower()] if isinstance(noms, list) and noms else []
    return [c for v in valeur.values() for c in _colonnes_sous(v)]


def _fonctions(valeur: Any) -> list[dict]:
    if isinstance(valeur, list):
        return [f for v in valeur for f in _fonctions(v)]
    if not isinstance(valeur, dict):
        return []
    propres = [valeur] if valeur.get("class") == "FUNCTION" else []
    return propres + [f for v in valeur.values() for f in _fonctions(v)]


def _additivite(expression: dict, table: _Table) -> tuple[str, str]:
    """`(additivite, non_additive_sur)` : `non_additive` pour une division ou un agrégat autre
    que `sum`, `count` (sans DISTINCT) ; `semi_additive` si un `sum` porte sur une colonne
    semi-additive du contrat (spec 25) ; `additive` sinon."""
    sommees: list[str] = []
    for fonction in _fonctions(expression):
        nom = str(fonction.get("function_name", "")).lower()
        if nom in DIVISIONS:
            return "non_additive", ""
        if _est_agregat(fonction):
            if fonction.get("distinct") or nom not in AGREGATS_ADDITIFS:
                return "non_additive", ""
            if nom == "sum":
                sommees += _colonnes_sous(fonction.get("arguments"))
    for colonne in sommees:
        if colonne in table.semi:
            return "semi_additive", table.semi[colonne]
    return "additive", ""


def _statique(con: duckdb.DuckDBPyConnection, m: dict[str, Any], table: _Table) -> tuple[str, str]:
    """Contrôles d'arbre et de contrat d'une métrique aux champs valides ; rend son additivité.
    Lève `_RefusError`. Aucune exécution : `lire_arbre` analyse sans lier."""
    seule = f"SELECT (\n{m['expression']}\n)"
    arbre_seul = requetes.lire_arbre(con, seule)
    if arbre_seul is None:
        raise _RefusError(_illisible(con, seule))
    _noeud(arbre_seul, None, False)
    sql = sql_de(m)
    arbre = requetes.lire_arbre(con, sql)
    if arbre is None:
        raise _RefusError(_illisible(con, sql))
    noeud = _noeud(arbre, table.nom, bool(m["filtre"]))
    expression = noeud["select_list"][0]
    lecture = _Analyse(table)
    lecture.visiter(expression)
    if not lecture.agregats:
        raise _RefusError("l'expression ne contient aucune fonction d'agrégat (sum, count, avg…)")
    if m["filtre"]:
        filtre = _Analyse(table)
        filtre.visiter(noeud["where_clause"])
        if filtre.agregats:
            raise _RefusError("le filtre contient une fonction d'agrégat")
    return _additivite(expression, table)


# --- Exécution sous verrou ----------------------------------------------------------------------


def _executer_une(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[str, Any]:
    """`(raison, valeur)` ; raison vide si la requête rend une cellule numérique à temps."""
    try:
        instructions = con.extract_statements(sql)
    except duckdb.Error as erreur:
        return _premiere_ligne(erreur), None
    if len(instructions) != 1:
        return "une seule instruction est permise", None
    delai = config.DELAI_REQUETE_S
    minuteur = threading.Timer(delai, con.interrupt)
    minuteur.start()
    try:
        curseur = con.execute(instructions[0])
        description = curseur.description or []
        lignes = curseur.fetchmany(2)
    except duckdb.InterruptException:
        return f"exécution interrompue : délai de {delai:g} s dépassé", None
    except (duckdb.ParserException, duckdb.BinderException, duckdb.CatalogException) as erreur:
        return f"erreur de DuckDB : {_premiere_ligne(erreur)}", None
    except duckdb.Error:
        # Une erreur de conversion cite la cellule en cause : message fixe.
        return "le calcul échoue à l'exécution (message masqué : il citerait une valeur)", None
    finally:
        minuteur.cancel()
    if len(description) != 1 or len(lignes) != 1:
        return "le résultat n'est pas une ligne d'une cellule", None
    type_ = str(description[0][1])
    if type_ not in TYPES_NOMBRE and not type_.startswith("DECIMAL"):
        return f"le résultat n'est pas un nombre (type {_court(type_, 40)})", None
    return "", lignes[0][0]


def _executer(
    dossier: Path,
    demandes: Sequence[tuple[str, str]],
    au_premier_echec: bool,
    continuer: Callable[[], bool] | None = None,
) -> list[tuple[str, Any]]:
    """Exécute chaque `(table, sql)` sur une connexion en mémoire où le code charge les tables,
    puis la verrouille (comme `interroger`) ; le SQL de l'utilisateur ne passe qu'après.
    `continuer` est lu avant chaque exécution : faux, on s'arrête (liste rendue plus courte)."""
    if not demandes or (continuer is not None and not continuer()):
        return []
    con = duckdb.connect(":memory:")
    try:
        con.execute("SET temp_directory = ''")
        try:
            requetes._charger_sources(con, dossier, {table for table, _ in demandes})
        except (duckdb.Error, OSError, ValueError, ErreurProjet):
            return [(SOURCE_ILLISIBLE, None)] * len(demandes)
        requetes._verrouiller(con)
        sorties: list[tuple[str, Any]] = []
        for _, sql in demandes:
            if continuer is not None and sorties and not continuer():
                break
            sorties.append(_executer_une(con, sql))
            if au_premier_echec and sorties[-1][0]:
                break
        return sorties
    finally:
        con.close()


def _signature(sql: str) -> str:
    return hashlib.sha256(sql.encode()).hexdigest()


def _lire_verdicts(dossier: Path) -> dict[str, dict]:
    """`metriques.verdicts.json` : `{id: {empreinte, sql, raison}}` ; `{}` s'il est absent ou
    illisible."""
    chemin = sous(dossier, FICHIER_VERDICTS)
    if not chemin.is_file():
        return {}
    try:
        brut = lire_json(chemin)
    except (OSError, ValueError):
        return {}
    if not isinstance(brut, dict):
        return {}
    return {k: v for k, v in brut.items() if isinstance(k, str) and isinstance(v, dict)}


# --- Jugement d'une liste -----------------------------------------------------------------------


@dataclass
class _Jugement:
    champs: dict[str, Any]
    raison: str = ""
    additivite: str = "additive"
    sur: str = ""
    table: _Table | None = None
    sql: str = ""

    def rendu(self) -> dict[str, Any]:
        return {
            **self.champs,
            "etat": CASSEE if self.raison else VALIDE,
            "raison": self.raison,
            "additivite": self.additivite,
            "non_additive_sur": self.sur if self.additivite == "semi_additive" else "",
        }


def _repli(m: object) -> dict[str, Any]:
    """Les champs d'une entrée abîmée du fichier, pour la montrer cassée."""
    brut = m if isinstance(m, dict) else {}
    champs: dict[str, Any] = {}
    for champ in CHAMPS:
        valeur = brut.get(champ)
        if champ == "synonymes":
            champs[champ] = (
                [s for s in valeur if isinstance(s, str)] if isinstance(valeur, list) else []
            )
        else:
            champs[champ] = valeur if isinstance(valeur, str) else ""
    return champs


def _juger_statique(
    con: duckdb.DuckDBPyConnection,
    dossier: Path,
    profils: dict[str, dict],
    tables: dict[str, _Table | None],
    m: object,
) -> _Jugement:
    """Champs, table du projet, arbre et contrat d'une entrée (sans exécution)."""
    try:
        jugement = _Jugement(_champs(m))
    except _RefusError as refus:
        return _Jugement(_repli(m), raison=str(refus))
    nom = jugement.champs["table"]
    if nom not in tables:
        try:
            tables[nom] = _table(dossier, profils, nom)
        except (OSError, ValueError, KeyError, TypeError, ErreurProjet):
            tables[nom] = None
    table = tables[nom]
    if table is None:
        jugement.raison = f"table {_court(repr(nom), 80)} absente des sources du projet"
        return jugement
    try:
        jugement.additivite, jugement.sur = _statique(con, jugement.champs, table)
    except _RefusError as refus:
        jugement.raison = str(refus)
        return jugement
    except RecursionError:
        jugement.raison = "expression trop imbriquée"
        return jugement
    jugement.table, jugement.sql = table, sql_de(jugement.champs)
    return jugement


def _statiques(dossier: Path, liste: Sequence[Any], arret: bool) -> list[_Jugement]:
    """Contrôles statiques de chaque entrée (champs, table, arbre, contrat), sans exécution ;
    avec `arret`, on s'arrête au premier refus."""
    profils = profils_des_sources(dossier)
    tables: dict[str, _Table | None] = {}
    jugements: list[_Jugement] = []
    con = duckdb.connect(":memory:")
    try:
        for m in liste:
            jugement = _juger_statique(con, dossier, profils, tables, m)
            jugements.append(jugement)
            if arret and jugement.raison:
                break
    finally:
        con.close()
    return jugements


def _verdict(jugement: _Jugement, raison: str) -> dict[str, str] | None:
    """Verdict d'exécution à écrire : jamais de valeur, seulement la raison d'un échec."""
    if jugement.table is None or not jugement.table.empreinte:
        return None
    return {
        "empreinte": jugement.table.empreinte,
        "sql": _signature(jugement.sql),
        "raison": raison,
    }


def _raison_ecrite(verdicts: dict[str, dict], jugement: _Jugement) -> str:
    """Raison du verdict écrit pour l'empreinte courante de la source et cette définition ;
    `""` sans verdict à jour (seuls les contrôles statiques jugent alors)."""
    verdict = verdicts.get(jugement.champs["id"])
    if verdict is None or _verdict(jugement, "") is None:
        return ""
    attendu = _verdict(jugement, "") or {}
    if verdict.get("empreinte") != attendu["empreinte"] or verdict.get("sql") != attendu["sql"]:
        return ""
    raison = verdict.get("raison")
    return raison if isinstance(raison, str) else ""


def _juger_lecture(dossier: Path, liste: Sequence[Any]) -> list[_Jugement]:
    """Contrôles statiques, puis verdict écrit pour l'empreinte courante. N'exécute rien."""
    verdicts = _lire_verdicts(dossier)
    jugements = _statiques(dossier, liste, arret=False)
    for jugement in jugements:
        if not jugement.raison:
            jugement.raison = _raison_ecrite(verdicts, jugement)
    return jugements


def lire(racine: Path, id_projet: str) -> list[dict[str, Any]]:
    """Les métriques du projet, dans l'ordre du fichier, chacune avec `etat` (`valide` ou
    `cassee`), `raison`, `additivite` et `non_additive_sur`. Les contrôles statiques sont
    rejoués contre les sources et le contrat du moment, puis le verdict d'exécution écrit pour
    l'empreinte courante est relu. Rien n'est exécuté ni écrit."""
    dossier = projet_existant(racine, id_projet)
    liste = _lire_fichier(dossier)
    if not liste:
        return []
    return [jugement.rendu() for jugement in _juger_lecture(dossier, liste)]


def revalider(dossier: Path, table: str, continuer: Callable[[], bool] | None = None) -> None:
    """Étape 7 du dépôt, et suppression d'une source : rejuge les métriques de `table` et écrit
    leurs verdicts. `continuer` (borne du dépôt) est lu avant chaque exécution ; au-delà, les
    métriques restantes gardent un verdict d'un ancien dépôt, qui ne sert plus. Ne lève que
    pour une erreur de disque."""
    liste = [m for m in _lire_fichier(dossier) if isinstance(m, dict) and m.get("table") == table]
    if not liste:
        return
    verdicts = _lire_verdicts(dossier)
    jugements = _statiques(dossier, liste, arret=False)
    executables = [j for j in jugements if not j.raison and _verdict(j, "") is not None]
    sorties = _executer(dossier, [(table, j.sql) for j in executables], False, continuer)
    for jugement, (raison, _) in zip(executables, sorties, strict=False):
        if raison != SOURCE_ILLISIBLE:  # passagère : pas de verdict
            verdicts[jugement.champs["id"]] = _verdict(jugement, raison) or {}
    ecrire_json(sous(dossier, FICHIER_VERDICTS), verdicts)


def definir(racine: Path, id_projet: str, metriques: list[dict]) -> list[dict[str, Any]]:
    """Remplace la liste des métriques et la rend comme `lire`. Une entrée identique à celle du
    fichier (mêmes champs saisis) et cassée à la lecture est gardée telle quelle, sans être
    rejugée. Toute autre est jugée et exécutée sous verrou ; si l'une échoue, la liste entière
    est refusée (`ErreurProjet` qui la nomme, avec la raison) et rien n'est écrit."""
    dossier = projet_existant(racine, id_projet)
    propres, rendus, verdicts = _juger_la_liste(dossier, metriques)
    ecrire_json(sous(dossier, FICHIER), propres)
    ecrire_json(sous(dossier, FICHIER_VERDICTS), verdicts)
    return [jugement.rendu() for jugement in rendus]


def verifier(racine: Path, id_projet: str, metriques: list[dict]) -> list[dict[str, Any]]:
    """La liste telle que `definir` l'écrirait (mêmes contrôles et mêmes refus), sans écrire."""
    return _juger_la_liste(projet_existant(racine, id_projet), metriques)[0]


def _juger_la_liste(
    dossier: Path, metriques: list[dict]
) -> tuple[list[dict[str, Any]], list["_Jugement"], dict[str, dict]]:
    if not isinstance(metriques, list):
        raise ErreurProjet("Les métriques doivent être une liste.")
    maximum = config.MAX_METRIQUES
    if len(metriques) > maximum:
        raise ErreurProjet(
            f"Trop de métriques : {len(metriques)} pour {maximum} au plus par projet."
        )
    propres: list[dict[str, Any]] = []
    for m in metriques:
        try:
            propre = _champs(m)
        except _RefusError as refus:
            raise ErreurProjet(f"Métrique {_nom(m)} : {refus}.") from None
        if any(p["id"] == propre["id"] for p in propres):
            raise ErreurProjet(f"Métrique {propre['id']} : id en double dans la liste.")
        propres.append(propre)

    # Règle A : une cassée renvoyée sans changement ne bloque pas les autres.
    anciennes = {j.champs["id"]: j for j in _juger_lecture(dossier, _lire_fichier(dossier))}
    gardees = {
        p["id"]
        for p in propres
        if (ancienne := anciennes.get(p["id"])) is not None
        and ancienne.raison
        and ancienne.champs == p
    }
    a_juger = [p for p in propres if p["id"] not in gardees]
    jugees = _statiques(dossier, a_juger, arret=True)
    # Celles qui précèdent un refus s'exécutent aussi : le refus rendu est le premier de la liste.
    executables = [j for j in jugees if not j.raison]
    sorties = _executer(dossier, [(j.champs["table"], j.sql) for j in executables], True)
    for jugement, (raison, _) in zip(executables, sorties, strict=False):
        jugement.raison = raison
    for jugement in jugees:
        if jugement.raison:
            raise ErreurProjet(f"Métrique {jugement.champs['id']} : {jugement.raison}.")

    anciens_verdicts = _lire_verdicts(dossier)
    par_id = {j.champs["id"]: j for j in jugees}
    rendus: list[_Jugement] = []
    verdicts: dict[str, dict] = {}
    for propre in propres:
        id_ = propre["id"]
        if id_ in gardees:
            rendus.append(anciennes[id_])
            if id_ in anciens_verdicts:
                verdicts[id_] = anciens_verdicts[id_]
        else:
            rendus.append(par_id[id_])
            if (verdict := _verdict(par_id[id_], "")) is not None:
                verdicts[id_] = verdict
    return propres, rendus, verdicts


def _valeur_json(valeur: Any) -> int | float | None:
    if isinstance(valeur, bool) or valeur is None:
        return None
    if isinstance(valeur, int):
        return valeur
    with contextlib.suppress(TypeError, ValueError, ArithmeticError):
        nombre = float(valeur) if isinstance(valeur, Decimal | float) else float(str(valeur))
        return nombre if math.isfinite(nombre) else None
    return None


def tester(racine: Path, id_projet: str, id_metrique: str) -> dict[str, Any]:
    """« Tester » (interface) : la valeur d'une métrique valide sur la source entière, filtre
    compris, calculée sous verrou et sous `DELAI_REQUETE_S`. Rend `{id, valeur}` (`valeur`
    à `None` si l'agrégat est NULL). Refus pour une métrique inconnue ou cassée."""
    metrique = next((m for m in lire(racine, id_projet) if m["id"] == id_metrique), None)
    if metrique is None:
        raise ErreurProjet(f"Métrique inconnue : {_court(repr(id_metrique), 80)}.")
    if metrique["etat"] != VALIDE:
        raise ErreurProjet(f"Métrique {metrique['id']} cassée : {metrique['raison']}.")
    dossier = projet_existant(racine, id_projet)
    ((raison, valeur),) = _executer(dossier, [(metrique["table"], sql_de(metrique))], True)
    if raison:
        raise ErreurProjet(f"Métrique {metrique['id']} : {raison}.")
    return {"id": metrique["id"], "valeur": _valeur_json(valeur)}


# --- Contexte du modèle -------------------------------------------------------------------------


def _texte(valeur: object) -> str:
    """Texte de l'utilisateur sur une ligne, chevrons neutralisés."""
    return _RE_CONTROLE.sub(" ", str(valeur).translate(_CHEVRONS)).strip()


def sql_affiche(sql: str) -> str:
    """Expression ou filtre sur une ligne ; un `<` qui ouvrirait une balise est neutralisé."""
    return _RE_CONTROLE.sub(" ", _RE_BALISE.sub(chr(0x2039), sql)).strip()


def valides(metriques: Sequence[Any]) -> list[dict[str, Any]]:
    return [m for m in metriques if isinstance(m, dict) and m.get("etat") == VALIDE]


def lues_sans_duckdb(dossier: Path) -> list[dict[str, Any]]:
    """Spec 44 : les métriques du fichier, dans l'ordre, dont les champs sont admis, la table
    présente et le verdict d'exécution écrit (pour cette définition) sans échec. Aucune
    connexion DuckDB : l'arbre de l'expression n'est pas rejugé, contrairement à `lire`."""
    profils = profils_des_sources(dossier)
    verdicts = _lire_verdicts(dossier)
    lues: list[dict[str, Any]] = []
    for m in _lire_fichier(dossier):
        try:
            champs = _champs(m)
        except _RefusError:
            continue
        verdict = verdicts.get(champs["id"]) or {}
        echec = verdict.get("raison") and verdict.get("sql") == _signature(sql_de(champs))
        if champs["table"] in profils and not echec:
            lues.append(champs)
    return lues


def ligne(m: dict[str, Any]) -> str:
    """La ligne d'une métrique dans la tête (et dans la queue quand la demande la cite)."""
    details = [_texte(m["libelle"])]
    if m.get("unite"):
        details.append(_texte(m["unite"]))
    if m.get("polarite") in LIBELLES_POLARITE:
        details.append(LIBELLES_POLARITE[m["polarite"]])
    if m.get("additivite") == "non_additive":
        details.append("ne se somme pas")
    elif m.get("additivite") == "semi_additive":
        sur = _texte(m.get("non_additive_sur") or "")
        details.append(f"ne se somme pas sur {sur}" if sur else "ne se somme pas")
    texte = f"- {m['id']} ({', '.join(details)}) sur {m['table']} : {sql_affiche(m['expression'])}"
    if m.get("filtre"):
        texte += f" ; filtre : {sql_affiche(m['filtre'])}"
    synonymes = [_texte(s) for s in m.get("synonymes") or []]
    if synonymes:
        texte += f" ; synonymes : {', '.join(synonymes)}"
    return texte


def lignes_contexte(metriques: Sequence[Any]) -> list[str]:
    """Les lignes des métriques valides, dans l'ordre du fichier (la description n'y entre pas)."""
    return [ligne(m) for m in valides(metriques)]


# --- Après une requête --------------------------------------------------------------------------


def _fin_constante(texte: str, debut: int) -> int:
    """Indice qui suit la constante de texte ouverte en `debut` (`''` échappe une apostrophe)."""
    i = debut + 1
    while i < len(texte):
        if texte[i] == "'":
            if i + 1 < len(texte) and texte[i + 1] == "'":
                i += 2
                continue
            return i + 1
        i += 1
    return len(texte)


def reduite(texte: str) -> str:
    """Forme réduite (spec 26) : minuscules hors des constantes de texte, espaces réduites, et
    retirées autour des parenthèses, virgules et opérateurs ; préfixe d'alias ou de table d'une
    colonne retiré (`v.montant_ht` et `ventes.montant_ht` deviennent `montant_ht`)."""
    parties: list[str] = []  # code et constantes de texte en alternance
    code: list[str] = []
    precedent = ""  # dernier caractère écrit
    espace = False
    i = 0
    while i < len(texte):
        c = texte[i]
        if c.isspace():
            espace, i = True, i + 1
            continue
        if espace and precedent and c not in _SEPARATEURS and precedent not in _SEPARATEURS:
            code.append(" ")
        espace = False
        if c == "'":
            fin = _fin_constante(texte, i)
            parties += [_sans_prefixe("".join(code)), texte[i:fin]]
            code, i, precedent = [], fin, "'"
        else:
            code.append(c.lower())
            i, precedent = i + 1, c
    parties.append(_sans_prefixe("".join(code)))
    return "".join(parties)


def _sans_prefixe(code: str) -> str:
    """Retire les préfixes `alias.` d'un morceau de code (hors constantes de texte)."""
    while (suivant := _RE_PREFIXE.sub("", code)) != code:
        code = suivant
    return code


def ligne_ecart(m: dict[str, Any]) -> str:
    texte = (
        f"colonne nommée {m['id']}, mais l'expression diffère de la métrique : "
        f"attendu {_court(sql_affiche(m['expression']), LONGUEUR_ECART)}"
    )
    filtre = _court(sql_affiche(m["filtre"]), LONGUEUR_ECART) if m.get("filtre") else ""
    return texte + (f", filtre {filtre}" if filtre else "")


def reconnues(
    sql: str, colonnes: Sequence[str], metriques: Sequence[Any]
) -> tuple[list[str], list[str]]:
    """`(ids reconnus, lignes d'écart)` parmi les métriques valides reçues. Reconnue : la forme
    réduite de la requête contient celle de l'expression, et celle du filtre s'il existe.
    Nommée sans être reprise : une colonne du résultat a la forme normalisée (spec 24) de l'id
    ou du libellé. La comparaison est textuelle : une écriture équivalente n'est pas reconnue."""
    requete = reduite(sql)
    candidates = valides(metriques)
    # Une colonne désigne une seule métrique : celle dont elle porte l'id, à défaut la première
    # dont elle porte le libellé (deux métriques peuvent partager un libellé).
    nommees: set[str] = set()
    for colonne in map(valeurs.forme, colonnes):
        for champ in ("id", "libelle"):
            cible = next((m for m in candidates if valeurs.forme(m[champ]) == colonne), None)
            if colonne and cible is not None:
                nommees.add(cible["id"])
                break
    ids_reconnus: list[str] = []
    ecarts: list[str] = []
    for m in candidates:
        filtre = m.get("filtre") or ""
        if reduite(m["expression"]) in requete and (not filtre or reduite(filtre) in requete):
            ids_reconnus.append(m["id"])
        elif m["id"] in nommees:
            ecarts.append(ligne_ecart(m))
    return ids_reconnus, ecarts
