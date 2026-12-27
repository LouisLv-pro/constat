"""Spec 28 : contrôles de justesse d'une requête réussie.

Les contrôles lisent l'arbre déjà lu par `requetes.interroger` (`requetes.lire_arbre`, une seule
lecture par requête), le résultat, les profils, les contrats et les relations. Ils n'appellent ni
modèle ni Jev, ne refusent ni ne réécrivent rien : chacun rend zéro ou une ligne, rangée sous
l'aperçu et gardée avec l'analyse. Ce qu'un contrôle ne sait pas trancher (alias ambigu, `SELECT
*`, colonne absente du profil, source qui n'est pas une table), il le laisse passer.

Une fonction par contrôle, dans l'ordre du tableau de la spec (`CONTROLES`).
"""

import calendar
import re
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from constat import avertissements, config, contrats, relations, requetes
from constat.projets import ErreurProjet, profils_des_sources, projet_existant

ENTETE = "À vérifier :"
LIGNE_NON_LUE = "Contrôles non faits : requête non lue."
MAX_CARACTERES_APERCU = 600
MAX_LIBELLES = 3
LONGUEUR_LIBELLE = 40
LONGUEUR_CONSTANTE = 60
LONGUEUR_NOM = 80
# Les contrôles dont la ligne cite des cellules (libellés de groupe, modalités d'un segment) :
# retirés d'un aperçu verrouillé par le masquage.
CODES_QUI_CITENT = frozenset({"PETIT_EFFECTIF", "SENS_INVERSE_PAR_SEGMENT", "EFFECTIF_ABSENT"})

# Caractères de contrôle, sauts de ligne Unicode (U+0085, U+2028, U+2029) et caractères
# invisibles de mise en forme (U+200B à U+200F).
RE_CONTROLE = re.compile(
    r"[\x00-\x1f\x7f\x85\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}"
    r"\N{ZERO WIDTH SPACE}-\N{RIGHT-TO-LEFT MARK}]+"
)
CHEVRONS = str.maketrans({"<": chr(0x2039), ">": chr(0x203A)})
# Mois d'un résultat : `2026-03`, ou le premier du mois (`date_trunc`), heure nulle comprise.
RE_MOIS = re.compile(r"(\d{4})-(\d{2})(-01(?:[T ]00:00(?::00(?:\.0+)?)?)?)?")
# Premiers mois de trimestre : une série de premiers du mois qui ne tombe que sur eux peut être
# trimestrielle ou annuelle (`date_trunc('quarter')`) ; le contrôle ne la juge pas.
MOIS_DE_TRIMESTRE = frozenset({1, 4, 7, 10})
OPERATEURS = {
    "COMPARE_EQUAL": "=",
    "COMPARE_NOTEQUAL": "<>",
    "COMPARE_LESSTHAN": "<",
    "COMPARE_GREATERTHAN": ">",
    "COMPARE_LESSTHANOREQUALTO": "<=",
    "COMPARE_GREATERTHANOREQUALTO": ">=",
}
AGREGATS = frozenset(
    {"sum", "avg", "mean", "count", "count_star", "min", "max", "median", "mode", "any_value"}
    | {"first", "last", "string_agg", "list", "array_agg", "stddev", "stddev_samp"}
    | {"stddev_pop", "variance", "var_samp", "var_pop", "quantile", "quantile_cont"}
    | {"product", "bool_and", "bool_or", "approx_count_distinct"}
)
# Expressions dont les enfants se lisent pour savoir si une colonne lit des données.
CALCULS = frozenset(
    {"FUNCTION", "CAST", "OPERATOR", "COMPARISON", "CONJUNCTION", "CASE", "BETWEEN", "COLLATE"}
)
# Une colonne dont le grain est le mois ou plus gros porte des clichés : son dernier mois n'est
# pas « incomplet » (des stocks au 1er de chaque mois).
GRAINS_MENSUELS = frozenset({"mois", "trimestre", "annee"})

Ref = tuple[str, str]  # (table, colonne) : table en minuscules, colonne écrite comme au profil


def _propre(texte: object, limite: int = LONGUEUR_NOM) -> str:
    """Nom ou cellule en une ligne, sans chevron, coupé à `limite`."""
    ligne = RE_CONTROLE.sub(" ", str(texte).translate(CHEVRONS)).strip()
    return ligne if len(ligne) <= limite else ligne[: limite - 1] + "…"


def _nom(ref: Ref) -> str:
    return _propre(f"{ref[0]}.{ref[1]}")


# --- Ce que les contrôles lisent du projet ------------------------------------------------------


@dataclass
class Projet:
    """Profils, contrats et relations des sources lues par la requête, et les mesures prises sur
    la connexion verrouillée de la requête (specs 28, 38 et 75)."""

    profils: dict[str, dict] = field(default_factory=dict)
    contrats: dict[str, dict] = field(default_factory=dict)
    relations: list[dict] = field(default_factory=list)
    sensibles: set[str] = field(default_factory=set)  # noms de colonnes, en minuscules
    valeurs_sensibles: set[str] = field(default_factory=set)  # cellules, telles qu'écrites
    # Spec 75 : clés de jointure mesurées (chaque côté d'une même jointure, en entier).
    jointures: list[dict[str, Any]] = field(default_factory=list)
    # Spec 75 : (manquants, lignes) des colonnes sommées ou moyennées, sous le WHERE.
    manquants: dict[tuple[str, str], tuple[int, int]] = field(default_factory=dict)
    # Spec 75 : (dernière date, jours de semaine observés) par colonne de date, sous le WHERE.
    periodes: dict[tuple[str, str], tuple[date, frozenset[int]]] = field(default_factory=dict)

    def colonne(self, table: str, nom: str) -> dict | None:
        for c in (self.profils.get(table) or {}).get("colonnes") or []:
            if isinstance(c, dict) and str(c.get("nom", "")).lower() == nom.lower():
                return c
        return None

    def contrat(self, ref: Ref) -> dict:
        for c in (self.contrats.get(ref[0]) or {}).get("colonnes") or []:
            if isinstance(c, dict) and str(c.get("nom", "")).lower() == ref[1].lower():
                return c
        return {}

    def relation(self, a: Ref, b: Ref) -> Ref | None:
        """L'arrivée de la relation confirmée qui joint `a` et `b`, dans un sens ou l'autre."""
        cles = {f"{a[0]}.{a[1]}".lower(), f"{b[0]}.{b[1]}".lower()}
        for r in self.relations:
            if r.get("statut") != "confirmee":
                continue
            de, vers = str(r.get("de", "")).lower(), str(r.get("vers", "")).lower()
            if {de, vers} == cles:
                table, _, colonne = vers.partition(".")
                return table, colonne
        return None


def _mode(code: str) -> str:
    """Spec 75 : le mode en vigueur du code, lu à l'exécution (réglage ou registre)."""
    return getattr(config, f"AVERT_{code}", avertissements.mode_defaut(code))


class _Mesures:
    """Spec 75 : les requêtes de mesure de `lire_projet` sur la connexion verrouillée de la
    requête, sous `DELAI_REQUETE_S` ; elles ne comptent pas dans `MAX_REQUETES_DE_CONTROLE`
    ni dans `CONTROLES_STATISTIQUES`."""

    def __init__(self, con: duckdb.DuckDBPyConnection) -> None:
        self.con = con
        self.debut = time.monotonic()

    def lancer(self, sql: str, params: list[Any]) -> list[tuple[Any, ...]] | None:
        restant = config.DELAI_REQUETE_S - (time.monotonic() - self.debut)
        if restant <= 0:
            return None
        minuteur = threading.Timer(restant, self.con.interrupt)
        minuteur.start()
        try:
            return self.con.execute(sql, params).fetchall()
        except duckdb.Error:
            return None
        finally:
            minuteur.cancel()


def _unique_mesure(
    mesures: _Mesures,
    table: str,
    colonnes: list[str],
    filtres: list[tuple[str, str, Any]] | None = None,
) -> bool | None:
    """Spec 75 : la clé (liste de colonnes) est-elle sans doublon ni manquant, sous les
    filtres constants du `ON` (`colonne = constante`, fragment SQL et valeur) ? Mesurée
    entière, par un SQL du code, noms entre guillemets. `None` si la mesure n'aboutit pas."""
    if not colonnes:
        return None
    t = _q(table)
    cols = [_q(c) for c in colonnes]
    distinct = cols[0] if len(cols) == 1 else "(" + ", ".join(cols) + ")"
    conditions = [f"{_q(nom)} = {fragment}" for nom, fragment, _ in filtres or []]
    params = [valeur for _, _, valeur in filtres or []]
    clause = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    renseignees = " AND ".join([*(f"{c} IS NOT NULL" for c in cols), *conditions])
    sql = (
        f"SELECT (SELECT count(*) FROM {t}{clause}) = count(DISTINCT {distinct}) "
        f"FROM {t} WHERE {renseignees}"
    )
    lignes = mesures.lancer(sql, [*params, *params])
    return bool(lignes[0][0]) if lignes and lignes[0] else None


def _where_sensible(src: "_Source") -> bool:
    """Spec 75 : le `WHERE` de la requête lit-il une colonne sensible ? Aucune mesure alors."""
    projet = src.projet
    for membre in _conjonction(src.noeud.get("where_clause")):
        for e in [membre, *_sous_expressions(membre)]:
            if not isinstance(e, dict) or e.get("class") != "COLUMN_REF":
                continue
            ref = src.portee.resoudre(e)
            if ref is not None and ref[0] == src.table:
                if src.sensible(ref[1]):
                    return True
                continue
            noms = _noms_colonne(e)
            nom = noms[-1].lower() if noms else ""
            if nom and (nom in projet.sensibles or src.sensible(nom)):
                return True
    return False


def _en_date(valeur: Any) -> date | None:
    if isinstance(valeur, datetime):
        return valeur.date()
    if isinstance(valeur, date):
        return valeur
    try:
        return date.fromisoformat(str(valeur)[:10])
    except ValueError:
        return None


def _paires_de_jointure(
    portee: "_Portee", jointure: dict
) -> tuple[list[tuple[Ref, Ref]], dict[str, list[tuple[str, str, Any]]], bool]:
    """Les égalités de colonnes d'une jointure (`ON a = b`, `USING`), les filtres constants
    du `ON` par table (`colonne = constante`, fragment SQL et valeur), et si une égalité n'a
    pas pu être résolue en colonnes de tables de base (clé incomplète)."""
    paires: list[tuple[Ref, Ref]] = []
    filtres: dict[str, list[tuple[str, str, Any]]] = {}
    incomplete = False
    for c in _conjonction(jointure.get("condition")):
        if c.get("class") == "COMPARISON" and c.get("type") == "COMPARE_EQUAL":
            gauche, droite = c.get("left"), c.get("right")
            a, b = portee.resoudre(gauche), portee.resoudre(droite)
            if a and b and a[0] != b[0]:
                paires.append((a, b))
            elif a or b:
                lu = _parametre(droite) if a else _parametre(gauche)
                if lu is None:
                    incomplete = True
                else:
                    colonne = a if a else b
                    assert colonne is not None
                    filtres.setdefault(colonne[0], []).append((colonne[1], lu[0], lu[1]))
            elif not (
                isinstance(droite, dict)
                and _parametre(gauche) is not None
                and _parametre(droite) is not None
            ):
                incomplete = True
    for nom in jointure.get("using_columns") or []:
        cotes = []
        for cote in (jointure.get("left"), jointure.get("right")):
            tables = portee.bases_du_cote(cote) or []
            trouvees = [
                (t, str(c["nom"])) for t in tables if (c := portee.projet.colonne(t, str(nom)))
            ]
            cotes.append(trouvees[0] if len(trouvees) == 1 else None)
        if cotes[0] and cotes[1] and cotes[0][0] != cotes[1][0]:
            paires.append((cotes[0], cotes[1]))
        else:
            incomplete = True
    return paires, filtres, incomplete


def _mesurer_jointures(projet: Projet, lecture: "_Lecture", mesures: _Mesures) -> None:
    """Spec 75 : les égalités d'une même jointure entre deux tables forment une clé, mesurée
    entière de chaque côté."""
    if not any(
        _gonflables(noeud, {"sum", "avg", "count", "count_star"}) for noeud, _ in lecture.noeuds
    ):
        return
    for noeud, portee in lecture.noeuds:
        for jointure in _jointures(noeud.get("from_table")):
            paires, filtres_on, incomplete = _paires_de_jointure(portee, jointure)
            if not paires:
                continue
            groupes: dict[tuple[str, str], list[tuple[Ref, Ref]]] = {}
            for a, b in paires:
                paire_tables = (a[0], b[0]) if a[0] <= b[0] else (b[0], a[0])
                groupes.setdefault(paire_tables, []).append((a, b))
            for groupe in groupes.values():
                cotes: dict[str, list[str]] = {}
                for a, b in groupe:
                    cotes.setdefault(a[0], []).append(a[1])
                    cotes.setdefault(b[0], []).append(b[1])
                uniques = (
                    None
                    if incomplete
                    else {
                        t: _unique_mesure(mesures, t, cols, filtres_on.get(t))
                        for t, cols in cotes.items()
                    }
                )
                projet.jointures.append(
                    {"noeud": noeud, "portee": portee, "paires": groupe, "uniques": uniques}
                )


def _mesurer_manquants(projet: Projet, lecture: "_Lecture", mesures: _Mesures) -> None:
    """Spec 75 : part des manquants des colonnes sommées ou moyennées, sous le WHERE."""
    src = _source(lecture)
    if src is None or _where_sensible(src):
        return
    filtres = _filtres(src)
    if filtres is None:
        return
    vues: set[str] = set()
    for noeud, portee in lecture.noeuds:
        for e in _fonctions(noeud, {"sum", "avg", "mean"}):
            ref = _argument(e, portee)
            if ref is None or ref[0] != src.table or ref[1] in vues:
                continue
            vues.add(ref[1])
            if src.sensible(ref[1]):
                continue  # jamais de mesure sur une colonne sensible
            colonne = projet.colonne(*ref) or {}
            manquants = colonne.get("manquants")
            if not isinstance(manquants, int) or manquants <= 0:
                continue
            lignes = mesures.lancer(
                f"SELECT count(*) FILTER (WHERE {_q(ref[1])} IS NULL), count(*) "
                f"FROM {_q(src.table)}{_ou(filtres[0])}",
                filtres[1],
            )
            if lignes and lignes[0]:
                projet.manquants[(ref[0], ref[1])] = (int(lignes[0][0] or 0), int(lignes[0][1]))


def _refs_select(lecture: "_Lecture") -> set[Ref]:
    """Les colonnes de table de base lues par le `SELECT` de la requête (celles qui peuvent
    produire une colonne rendue), jamais celles citées seulement dans le `WHERE`."""
    haut = lecture.haut
    if haut is None:
        return set()
    noeud, portee = haut
    refs: set[Ref] = set()
    for e in noeud.get("select_list") or []:
        if not isinstance(e, dict):
            continue
        for x in [e, *_sous_expressions(e)]:
            ref = portee.resoudre(x)
            if ref is not None and ref[0] in lecture.projet.profils:
                refs.add(ref)
    return refs


_INVERSES = {"=": "=", "<>": "<>", "<": ">", ">": "<", "<=": ">=", ">=": "<="}


def _borne_haute_date(src: "_Source", nom: str) -> tuple[bool, date | None]:
    """La borne haute des filtres du `WHERE` sur cette colonne de date, et si tous les membres
    qui la lisent sont des formes simples (comparaison, `BETWEEN`, `IN`, `IS NULL`)."""
    borne: date | None = None

    def noter(valeur: date) -> None:
        nonlocal borne
        borne = valeur if borne is None or valeur < borne else borne

    def constante_date(e: Any) -> date | None:
        lu = _parametre(e)
        return None if lu is None else _en_date(lu[1])

    for membre in _conjonction(src.noeud.get("where_clause")):
        if not any(src.colonne(x) == nom for x in [membre, *_sous_expressions(membre)]):
            continue
        classe, genre = membre.get("class"), membre.get("type")
        if classe == "COMPARISON" and genre in OPERATEURS:
            symbole = OPERATEURS[genre]
            gauche, droite = membre.get("left"), membre.get("right")
            if src.colonne(gauche) == nom and (valeur := constante_date(droite)) is not None:
                operateur = symbole
            elif src.colonne(droite) == nom and (valeur := constante_date(gauche)) is not None:
                operateur = _INVERSES[symbole]
            else:
                return False, None
            if operateur == "<":
                noter(valeur - timedelta(days=1))
            elif operateur in ("<=", "="):
                noter(valeur)
            continue
        if classe == "BETWEEN" and src.colonne(membre.get("input")) == nom:
            valeur = constante_date(membre.get("upper"))
            if valeur is None:
                return False, None
            noter(valeur)
            continue
        if classe == "OPERATOR" and genre in ("COMPARE_IN", "COMPARE_NOT_IN"):
            enfants = membre.get("children")
            liste = enfants if isinstance(enfants, list) else []
            if not liste or src.colonne(liste[0]) != nom:
                return False, None
            valeurs = [constante_date(e) for e in liste[1:]]
            if any(v is None for v in valeurs):
                return False, None
            if genre == "COMPARE_IN" and valeurs:
                noter(max(v for v in valeurs if v is not None))
            continue
        if classe == "OPERATOR" and genre in ("OPERATOR_IS_NULL", "OPERATOR_IS_NOT_NULL"):
            enfants = membre.get("children")
            liste = enfants if isinstance(enfants, list) else []
            if len(liste) == 1 and src.colonne(liste[0]) == nom:
                continue
            return False, None
        return False, None
    return True, borne


def _mesurer_periodes(
    projet: Projet,
    lecture: "_Lecture",
    mesures: _Mesures,
    colonnes: list[str] | None,
    lignes: list[list[str]] | None,
) -> None:
    """Spec 75 (relecture) : dernière date sous le WHERE sans son filtre de date, plafonnée à
    la borne haute de ce filtre (`date <= '2026-03-15'` : mars incomplet ; `date < '2026-03-01'` :
    février complet), et jours de semaine observés sous le WHERE hors filtre de date. Ne mesure
    que les colonnes de date qui produisent le résultat. Rien si le résultat ne rend pas de mois."""
    if colonnes is None or lignes is None:
        return
    if _dernier_mois(colonnes, lignes) is None:
        return
    src = _source(lecture)
    if src is None or _where_sensible(src):
        return
    refs = {(table, nom.lower()) for table, nom in _refs_select(lecture)}
    for colonne in src.profil():
        if colonne.get("type") != "date" or colonne.get("grain_temps") in GRAINS_MENSUELS:
            continue
        nom = str(colonne["nom"])
        if src.sensible(nom) or (src.table, nom.lower()) not in refs:
            continue
        filtres = _filtres(src, sans=nom)
        if filtres is None:
            continue
        valide, borne = _borne_haute_date(src, nom)
        if not valide:
            continue
        t, c = _q(src.table), _q(nom)
        lues = mesures.lancer(f"SELECT max({c}) FROM {t}{_ou(filtres[0])}", filtres[1])
        fin = _en_date(lues[0][0]) if lues and lues[0] else None
        if fin is None:
            continue
        if borne is not None and borne < fin:
            fin = borne
        lignes_dow = mesures.lancer(
            f"SELECT DISTINCT isodow({c}) FROM {t}{_ou(filtres[0])}", filtres[1]
        )
        if lignes_dow is None:
            continue
        jours = frozenset(int(x[0]) - 1 for x in lignes_dow if x and x[0] is not None)
        projet.periodes[(src.table, nom)] = (fin, jours)


def _jointures(table: Any) -> Iterator[dict]:
    if isinstance(table, dict) and table.get("type") == "JOIN":
        yield table
        yield from _jointures(table.get("left"))
        yield from _jointures(table.get("right"))


def lire_projet(
    con: duckdb.DuckDBPyConnection,
    racine: Path,
    id_projet: str,
    tables: list[str],
    sensibles: set[str],
    valeurs_sensibles: set[str],
    arbre: dict | None = None,
    *,
    colonnes_resultat: list[str] | None = None,
    lignes_resultat: list[list[str]] | None = None,
) -> Projet | None:
    """Ce que les contrôles lisent, après l'exécution et avant la fermeture de `con`. Spec 75 :
    les mesures (clés de jointure, manquants et périodes sous le `WHERE`) se font ici, sur la
    connexion verrouillée, sous `DELAI_REQUETE_S`. Le verrou du masquage ne les coupe pas :
    seul un `WHERE` qui lit une colonne sensible coupe une mesure (la clé de jointure, booléenne
    et sans `WHERE`, tourne toujours). `None` si le projet ne se lit pas : les contrôles se
    taisent."""
    try:
        dossier = projet_existant(racine, id_projet)
        profils = {t: p for t, p in profils_des_sources(dossier).items() if t in tables}
        lus: dict[str, dict] = {}
        for table in profils:
            try:
                lus[table] = contrats.contrat_de(dossier, table)
            except (OSError, ValueError, ErreurProjet):
                continue
        liste = relations.lire_relations(racine, id_projet)
        projet = Projet(profils, lus, liste, sensibles, valeurs_sensibles)
        if arbre is not None:
            lecture = _lire(arbre, [], [], projet)
            mesures = _Mesures(con)
            if _mode("JOINTURE_DEMULTIPLIE") != "coupe":
                _mesurer_jointures(projet, lecture, mesures)
            if _mode("MANQUANTS") != "coupe":
                _mesurer_manquants(projet, lecture, mesures)
            if _mode("PERIODE_INCOMPLETE") != "coupe":
                _mesurer_periodes(projet, lecture, mesures, colonnes_resultat, lignes_resultat)
    except Exception:  # un contrat ou une relation mal formés : les contrôles se taisent
        return None
    return projet


# --- Lecture de l'arbre --------------------------------------------------------------------------


def _est_noeud(valeur: dict) -> bool:
    return str(valeur.get("type", "")).endswith("_NODE")


def _fonction(e: Any) -> str:
    if isinstance(e, dict) and e.get("class") == "FUNCTION":
        return str(e.get("function_name", "")).lower()
    return ""


def _arguments(e: dict) -> list[dict]:
    sortie = []
    for argument in e.get("arguments") or []:
        expression = argument.get("expression", argument) if isinstance(argument, dict) else None
        if isinstance(expression, dict):
            sortie.append(expression)
    return sortie


def _sous_expressions(valeur: Any) -> Iterator[dict]:
    """Les expressions sous `valeur`, dans l'ordre de la requête, sans entrer dans une requête
    imbriquée (sous-requête, CTE)."""
    if isinstance(valeur, list):
        for element in valeur:
            yield from _sous_expressions(element)
    elif isinstance(valeur, dict) and not _est_noeud(valeur):
        if "class" in valeur:
            yield valeur
        for cle, enfant in valeur.items():
            if cle not in ("subquery", "cte_map"):
                yield from _sous_expressions(enfant)


def _enfants(e: dict) -> list[dict]:
    """Les expressions immédiatement sous `e` (arguments, opérandes), sans sous-requête."""
    sortie: list[dict] = []

    def chercher(valeur: Any) -> None:
        if isinstance(valeur, list):
            for element in valeur:
                chercher(element)
        elif isinstance(valeur, dict) and not _est_noeud(valeur):
            if "class" in valeur:
                sortie.append(valeur)
                return
            for cle, enfant in valeur.items():
                if cle != "subquery":
                    chercher(enfant)

    for cle, valeur in e.items():
        if cle != "subquery":
            chercher(valeur)
    return sortie


def _expressions(noeud: dict, cles: tuple[str, ...] | None = None) -> Iterator[dict]:
    """Les expressions propres d'un nœud `SELECT` (ou de ses clauses `cles`)."""
    for cle, valeur in noeud.items():
        if cle != "cte_map" and (cles is None or cle in cles):
            yield from _sous_expressions(valeur)


def _fonctions(noeud: dict, noms: frozenset[str] | set[str], cles=None) -> list[dict]:
    return [e for e in _expressions(noeud, cles) if _fonction(e) in noms]


def _direct(e: Any) -> dict | None:
    """La colonne en argument direct : seule, ou dans un `CAST` ou un `round`."""
    while isinstance(e, dict):
        if e.get("class") == "COLUMN_REF":
            return e
        if e.get("class") == "CAST":
            e = e.get("child")
        elif _fonction(e) == "round" and _arguments(e):
            e = _arguments(e)[0]
        else:
            return None
    return None


def _conjonction(e: Any) -> list[dict]:
    """Les membres d'un `AND` (aplati), ou l'expression seule."""
    if not isinstance(e, dict):
        return []
    if e.get("class") == "CONJUNCTION" and e.get("type") == "CONJUNCTION_AND":
        return [m for enfant in e.get("children") or [] for m in _conjonction(enfant)]
    return [e]


def _noms_colonne(e: dict) -> list[str]:
    noms = e.get("column_names")
    return [str(n) for n in noms] if isinstance(noms, list) else []


def _sortie(noeud: Any, nom: str) -> dict | None:
    """L'expression du `SELECT` d'une sous-requête ou d'une CTE qui rend la colonne `nom`."""
    if not isinstance(noeud, dict) or noeud.get("type") != "SELECT_NODE":
        return None
    for e in noeud.get("select_list") or []:
        if not isinstance(e, dict):
            continue
        alias = e.get("alias") or (_noms_colonne(e)[-1:] or [""])[0]
        if str(alias).lower() == nom:
            return e
    return None


def _peut_rendre(noeud: Any, nom: str) -> bool:
    """Une sous-requête ou une CTE peut-elle rendre une colonne `nom` (sans casse) ?"""
    if not isinstance(noeud, dict) or noeud.get("type") != "SELECT_NODE":
        return True  # opération d'ensemble, forme inconnue : on ne sait pas
    liste = noeud.get("select_list") or []
    if any(isinstance(e, dict) and e.get("class") == "STAR" for e in liste):
        return True
    return _sortie(noeud, nom) is not None


@dataclass
class _Portee:
    """Les sources d'un nœud `SELECT` : tables de base et requêtes (CTE, sous-requêtes), par
    alias ou par nom, en minuscules."""

    projet: Projet
    bases: dict[str, str] = field(default_factory=dict)
    requetes: dict[str, Any] = field(default_factory=dict)
    inconnue: bool = False  # une source qui n'est ni une table ni une requête

    def ajouter(self, table: Any, ctes: dict[str, Any]) -> None:
        if not isinstance(table, dict):
            return
        genre = table.get("type")
        alias = str(table.get("alias") or "").lower()
        if genre == "JOIN":
            self.ajouter(table.get("left"), ctes)
            self.ajouter(table.get("right"), ctes)
        elif genre == "BASE_TABLE" and isinstance(table.get("table_name"), str):
            nom = table["table_name"].lower()
            if table.get("column_name_alias"):
                self.inconnue = True  # `ventes AS v(a, b)` : colonnes renommées
            elif nom in ctes:
                self.requetes[alias or nom] = ctes[nom]
            else:
                self.bases[alias or nom] = nom
        elif genre == "SUBQUERY":
            self.requetes[alias] = (table.get("subquery") or {}).get("node")
        elif genre != "EMPTY":
            self.inconnue = True

    def resoudre(self, e: Any) -> Ref | None:
        """La colonne de table de base que lit `e` (`COLUMN_REF`), ou `None` si on ne sait pas."""
        if not isinstance(e, dict) or e.get("class") != "COLUMN_REF":
            return None
        noms = [n.lower() for n in _noms_colonne(e)]
        if len(noms) == 2:
            table = self.bases.get(noms[0])
            colonne = self.projet.colonne(table, noms[1]) if table else None
            return (table, str(colonne["nom"])) if table and colonne else None
        if len(noms) != 1 or self.inconnue:
            return None
        if any(_peut_rendre(n, noms[0]) for n in self.requetes.values()):
            return None
        trouvees = {
            (t, str(c["nom"]))
            for t in set(self.bases.values())
            if (c := self.projet.colonne(t, noms[0])) is not None
        }
        return next(iter(trouvees)) if len(trouvees) == 1 else None

    def bases_du_cote(self, table: Any) -> list[str] | None:
        """Tables de base d'un côté de jointure ; `None` s'il lit autre chose."""
        if not isinstance(table, dict):
            return None
        if table.get("type") == "JOIN":
            gauche = self.bases_du_cote(table.get("left"))
            droite = self.bases_du_cote(table.get("right"))
            return None if gauche is None or droite is None else gauche + droite
        alias = str(table.get("alias") or table.get("table_name") or "").lower()
        if table.get("type") == "BASE_TABLE" and alias in self.bases:
            return [self.bases[alias]]
        return None


def _ctes(noeud: dict) -> dict[str, Any]:
    carte = noeud.get("cte_map")
    entrees = carte.get("map") if isinstance(carte, dict) else None
    sortie: dict[str, Any] = {}
    for entree in entrees if isinstance(entrees, list) else []:
        if isinstance(entree, dict) and isinstance(entree.get("key"), str):
            valeur = entree.get("value")
            sortie[entree["key"].lower()] = (
                valeur.get("query_node") if isinstance(valeur, dict) else None
            )
    return sortie


def _noeuds(valeur: Any, ctes: dict[str, Any], projet: Projet, sortie: list) -> None:
    """Chaque nœud `SELECT` de l'arbre (requête, CTE, sous-requête) avec sa portée."""
    if isinstance(valeur, list):
        for element in valeur:
            _noeuds(element, ctes, projet, sortie)
    elif isinstance(valeur, dict):
        if valeur.get("type") == "SELECT_NODE":
            ctes = {**ctes, **_ctes(valeur)}
            portee = _Portee(projet)
            portee.ajouter(valeur.get("from_table"), ctes)
            sortie.append((valeur, portee))
        for enfant in valeur.values():
            _noeuds(enfant, ctes, projet, sortie)


@dataclass
class _Lecture:
    arbre: dict
    noeuds: list[tuple[dict, _Portee]]
    colonnes: list[str]
    lignes: list[list[str]]
    projet: Projet
    # Ce que l'aperçu montre (masquage appliqué) : seule source des libellés cités.
    visibles: list[list[str]] = field(default_factory=list)

    @property
    def haut(self) -> tuple[dict, _Portee] | None:
        """Le `SELECT` de la requête ; `None` pour une opération d'ensemble."""
        noeud = self.arbre.get("node")
        if self.noeuds and self.noeuds[0][0] is noeud:
            return self.noeuds[0]
        return None

    def portee_de(self, noeud: Any) -> _Portee | None:
        return next((p for n, p in self.noeuds if n is noeud), None)


def _lire(
    arbre: dict,
    colonnes: list[str],
    lignes: list[list[str]],
    projet: Projet,
    visibles: list[list[str]] | None = None,
) -> _Lecture:
    noeuds: list[tuple[dict, _Portee]] = []
    _noeuds(arbre.get("node"), {}, projet, noeuds)
    return _Lecture(
        arbre, noeuds, colonnes, lignes, projet, lignes if visibles is None else visibles
    )


def _argument(e: dict, portee: _Portee) -> Ref | None:
    """La colonne de table en argument direct de l'agrégat `e`."""
    arguments = _arguments(e)
    return portee.resoudre(_direct(arguments[0])) if arguments else None


# --- Les contrôles, dans l'ordre du tableau de la spec ------------------------------------------


def _egalites(lecture: _Lecture) -> list[tuple[dict, _Portee, Ref, Ref]]:
    """Les égalités de colonnes des jointures (`ON a = b`, `USING`), dans l'ordre écrit. Une
    jointure implicite (`FROM a, b WHERE a.k = b.k`) n'est pas lue."""
    sortie: list[tuple[dict, _Portee, Ref, Ref]] = []
    for noeud, portee in lecture.noeuds:
        for jointure in _jointures(noeud.get("from_table")):
            paires, _filtres_on, _incomplete = _paires_de_jointure(portee, jointure)
            sortie.extend((noeud, portee, a, b) for a, b in paires)
    return sortie


def _jointure_hors_relation(lecture: _Lecture) -> str:
    hors = [(a, b) for _, _, a, b in _egalites(lecture) if lecture.projet.relation(a, b) is None]
    if not hors:
        return ""
    a, b = hors[0]
    autres = len(hors) - 1
    suite = f" (et {autres} autre{'s' if autres > 1 else ''})" if autres else ""
    return f"la jointure {_nom(a)} = {_nom(b)} n'est pas une relation confirmée{suite}"


GONFLES = {
    "sum": "une somme de {} peut être gonflée",
    "avg": "une moyenne de {} peut être faussée",
    "count": "un comptage de {} peut être gonflé",
}


def _gonflables(noeud: dict, noms: set[str]) -> list[dict]:
    """Les agrégats de `noms` qu'une ligne répétée fausse : `count(DISTINCT …)` n'en est pas."""
    return [
        e for e in _fonctions(noeud, noms) if not (_fonction(e) == "count" and e.get("distinct"))
    ]


def _jointure_demultiplie(lecture: _Lecture) -> str:
    """Spec 75 : les égalités d'une même jointure entre deux tables forment une clé, mesurée
    entière de chaque côté (`projet.jointures`, posée par `lire_projet`). Aucun côté unique :
    avertit dès qu'il y a un `sum`, `avg` ou `count`. Un seul : avertit quand un de ces agrégats
    porte sur une colonne du côté répété (le côté unique). `count(DISTINCT …)` ne compte pas."""
    if not any(_gonflables(n, {"sum", "avg", "count", "count_star"}) for n, _ in lecture.noeuds):
        return ""
    for mesure in lecture.projet.jointures:
        uniques = mesure.get("uniques")
        if not isinstance(uniques, dict) or any(v is None for v in uniques.values()):
            continue
        if all(uniques.values()):
            continue
        paires: list[tuple[Ref, Ref]] = mesure["paires"]
        noeud, portee = mesure["noeud"], mesure["portee"]
        if not any(uniques.values()):
            a, b = paires[0]
            premier, second, repetees = a, b, [a[0], b[0]]
        else:
            table_unique = next(t for t, u in uniques.items() if u)
            pair = next((p for p in paires if table_unique in (p[0][0], p[1][0])), paires[0])
            a, b = pair
            premier, second = (a, b) if a[0] == table_unique else (b, a)
            repetees = [table_unique]
        agregat = next(
            (
                (_fonction(e), ref)
                for e in _gonflables(noeud, {"sum", "avg", "count"})
                if (ref := _argument(e, portee)) is not None and ref[0] in repetees
            ),
            None,
        )
        if agregat is None and len(repetees) == 1:
            continue
        lignes = " et de ".join(repetees)
        texte = f"la jointure {_nom(premier)} = {_nom(second)} répète des lignes de {lignes}"
        if agregat is None:
            return f"{texte} ; ses agrégats peuvent être gonflés"
        return f"{texte} ; {GONFLES[agregat[0]].format(_nom(agregat[1]))}"
    return ""


def _non_additive(colonne: dict) -> str:
    """La raison pour laquelle une colonne ne se somme pas, ou `""`."""
    if colonne.get("additivite") == "non_additive":
        return "non additive au contrat"
    agregation = colonne.get("agregation")
    if agregation in ("moyenne", "aucune"):
        return f"agrégation « {agregation} » au contrat"
    return ""


def _sommes(lecture: _Lecture) -> Iterator[tuple[dict, _Portee, Ref]]:
    """Chaque `sum` dont l'argument direct est une colonne de table."""
    for noeud, portee in lecture.noeuds:
        for e in _fonctions(noeud, {"sum"}):
            if (ref := _argument(e, portee)) is not None:
                yield noeud, portee, ref


def _somme_non_additive(lecture: _Lecture) -> str:
    for _, _, ref in _sommes(lecture):
        raison = _non_additive(lecture.projet.contrat(ref))
        if raison:
            return f"sum({_nom(ref)}) additionne une colonne qui ne se somme pas ({raison})"
    return ""


def _groupes(noeud: dict) -> list[Any] | None:
    """Les expressions de regroupement, positions (`GROUP BY 1`) et `GROUP BY ALL` remplacées
    par les expressions du `SELECT` ; `None` si on ne sait pas les lire."""
    liste = [e for e in noeud.get("select_list") or [] if isinstance(e, dict)]
    if noeud.get("aggregate_handling") == "FORCE_AGGREGATES":  # GROUP BY ALL
        return [e for e in liste if not any(_fonction(x) in AGREGATS for x in _sous_expressions(e))]
    groupes: list[Any] = []
    for g in noeud.get("group_expressions") or []:
        litteral = g.get("literal") if isinstance(g, dict) else None
        if isinstance(g, dict) and g.get("class") == "CONSTANT":
            texte = str(litteral.get("text", "")) if isinstance(litteral, dict) else ""
            if not texte.isdigit() or not 1 <= int(texte) <= len(liste):
                return None
            groupes.append(liste[int(texte) - 1])
        elif isinstance(g, dict) and g.get("class") == "POSITIONAL_REFERENCE":
            return None
        else:
            groupes.append(g)
    return groupes


def _fixee(noeud: dict, portee: _Portee, ref: Ref, nom: str) -> bool | None:
    """La colonne `nom` de la table de `ref` est-elle dans le `GROUP BY`, ou fixée par une
    égalité du `WHERE` (à une constante, une sous-requête ou toute autre expression) ? `None`
    si le regroupement ne se lit pas."""

    def est(e: Any) -> bool:
        if not isinstance(e, dict) or e.get("class") != "COLUMN_REF":
            return False
        noms = _noms_colonne(e)
        resolue = portee.resoudre(e)
        return bool(noms) and noms[-1].lower() == nom.lower() and resolue in (None, (ref[0], nom))

    groupes = _groupes(noeud)
    if groupes is None:
        return None
    if any(est(g) for g in groupes):
        return True
    for c in _conjonction(noeud.get("where_clause")):
        if c.get("type") == "COMPARE_EQUAL" and (est(c.get("left")) or est(c.get("right"))):
            return True
    return False


def _somme_semi_additive(lecture: _Lecture) -> str:
    for noeud, portee, ref in _sommes(lecture):
        colonne = lecture.projet.contrat(ref)
        sur = colonne.get("non_additive_sur")
        if colonne.get("additivite") != "semi_additive" or not isinstance(sur, str) or not sur:
            continue
        if _non_additive(colonne) or _fixee(noeud, portee, ref, sur) is not False:
            continue  # fixée, ou regroupement illisible : on se tait
        cible = _nom((ref[0], sur))
        return (
            f"sum({_nom(ref)}) additionne plusieurs {cible} ; la colonne ne se somme pas sur "
            f"{cible}, ni groupée ni fixée par la requête"
        )
    return ""


def _moyenne_de_moyennes(lecture: _Lecture) -> str:
    for noeud, portee in lecture.noeuds:
        for e in _fonctions(noeud, {"avg", "mean"}):
            colonne = _direct((_arguments(e) or [None])[0])
            noms = [n.lower() for n in _noms_colonne(colonne)] if colonne else []
            if not noms or len(noms) > 2:
                continue
            if len(noms) == 2:
                candidates = [portee.requetes[noms[0]]] if noms[0] in portee.requetes else []
            elif portee.resoudre(colonne) is None:
                candidates = [n for n in portee.requetes.values() if _sortie(n, noms[0])]
            else:
                candidates = []
            if len(candidates) != 1:
                continue
            calcul = _sortie(candidates[0], noms[-1])
            interne = _moyenne_enveloppee(calcul)
            if interne is None:
                continue
            portee_interne = lecture.portee_de(candidates[0])
            ref = _argument(interne, portee_interne) if portee_interne else None
            de = f" de {_nom(ref)}" if ref else ""
            return (
                f"avg({_propre(noms[-1])}) fait la moyenne de moyennes{de} : chaque groupe y "
                "pèse autant, quel que soit son nombre de lignes"
            )
    return ""


def _moyenne_enveloppee(e: Any) -> dict | None:
    """`avg(...)` seul, ou dans un `CAST` ou un `round`."""
    while isinstance(e, dict):
        if _fonction(e) in ("avg", "mean"):
            return e
        if e.get("class") == "CAST":
            e = e.get("child")
        elif _fonction(e) == "round" and _arguments(e):
            e = _arguments(e)[0]
        else:
            return None
    return None


def _sujet_sans_effectif(lecture: _Lecture) -> str:
    """Ce que la requête rend par groupe sans `count` : une moyenne ou une division d'agrégats ;
    `""` si elle ne groupe pas, rend un `count`, ou ne rend ni l'une ni l'autre."""
    haut = lecture.haut
    if haut is None or not haut[0].get("group_expressions"):
        return ""
    noeud, portee = haut
    rendues = list(_expressions(noeud, ("select_list",)))
    if any(_fonction(e) in ("count", "count_star") for e in rendues):
        return ""
    for e in rendues:
        if _fonction(e) in ("avg", "mean"):
            ref = _argument(e, portee)
            return f"avg({_nom(ref)})" if ref else "une moyenne"
        arguments = _arguments(e)
        if (
            _fonction(e) in ("/", "//")
            and len(arguments) == 2
            and all(any(_fonction(x) in AGREGATS for x in _sous_expressions(a)) for a in arguments)
        ):
            return "une division d'agrégats"
    return ""


def _effectifs_silencieux(projet: Projet) -> bool:
    """Spec 75 : une requête qui ne lit que des sources agrégées (clé unique de dates et de
    dimensions) n'a aucun contrôle d'effectif."""
    if not projet.profils:
        return False
    return all(
        contrats.est_agregee(projet.contrats.get(table) or {}, profil)
        for table, profil in projet.profils.items()
    )


def _rend_moyenne_ou_ratio(noeud: dict) -> bool:
    """Spec 75 : le résultat rend-il une moyenne ou une division d'agrégats, même arrondie,
    castée ou multipliée (ratio dans une expression) ?"""

    def est_ratio(e: Any) -> bool:
        for x in [e, *_sous_expressions(e)]:
            deballer = _deballer(x)
            arguments = _arguments(deballer) if isinstance(deballer, dict) else []
            if (
                _fonction(deballer) in ("/", "//")
                and len(arguments) == 2
                and all(
                    any(_fonction(y) in AGREGATS for y in _sous_expressions(a)) for a in arguments
                )
            ):
                return True
        return False

    for e in noeud.get("select_list") or []:
        if not isinstance(e, dict):
            continue
        if any(_fonction(x) in ("avg", "mean") for x in _sous_expressions(e)):
            return True
        if est_ratio(e):
            return True
    return False


def _moyenne_sans_effectif(lecture: _Lecture) -> str:
    if _effectifs_silencieux(lecture.projet):
        return ""
    sujet = _sujet_sans_effectif(lecture)
    if not sujet:
        return ""
    return f"{sujet} par groupe, sans effectif : aucun count ne dit sur combien de lignes"


def _entier(cellule: str) -> int | None:
    try:
        return int(cellule)
    except ValueError:
        return None


def _petit_effectif(lecture: _Lecture) -> str:
    haut = lecture.haut
    if (
        haut is None
        or not haut[0].get("group_expressions")
        or _effectifs_silencieux(lecture.projet)
        or not _rend_moyenne_ou_ratio(haut[0])
    ):
        return ""
    noeud = haut[0]
    liste = [e for e in noeud.get("select_list") or [] if isinstance(e, dict)]
    if len(liste) != len(lecture.colonnes) or any(e.get("class") == "STAR" for e in liste):
        return ""
    # Spec 75 : un `count(DISTINCT …)` n'est pas un effectif.
    comptes = [
        i
        for i, e in enumerate(liste)
        if _fonction(e) in ("count", "count_star") and not e.get("distinct")
    ]
    if not comptes:
        return ""
    seuil = config.SEUIL_PETIT_EFFECTIF
    rang = comptes[0]
    # Comptes lus sur le résultat ; libellés pris dans ce que l'aperçu montre (masqué).
    petits = [
        lecture.visibles[k] if k < len(lecture.visibles) else []
        for k, ligne in enumerate(lecture.lignes)
        if rang < len(ligne) and (n := _entier(ligne[rang])) is not None and n < seuil
    ]
    if not petits:
        return ""
    projet = lecture.projet

    def libelle_permis(i: int) -> bool:
        e = liste[i]
        if e.get("class") != "COLUMN_REF" or lecture.colonnes[i].lower() in projet.sensibles:
            return False
        noms = _noms_colonne(e)
        return bool(noms) and noms[-1].lower() not in projet.sensibles

    rangs = [i for i in range(len(liste)) if i not in comptes and libelle_permis(i)]
    libelles: list[str] = []
    for ligne in petits:
        cellules = [ligne[i] for i in rangs if i < len(ligne)]
        if not cellules or any(
            c in projet.valeurs_sensibles or c == requetes.MASQUE for c in cellules
        ):
            continue
        libelles.append(_propre(" / ".join(cellules), LONGUEUR_LIBELLE))
        if len(libelles) == MAX_LIBELLES:
            break
    nombre = len(petits)
    texte = (
        f"petit effectif : {nombre} groupe{'s' if nombre > 1 else ''} sous {seuil} lignes "
        f"({_propre(lecture.colonnes[rang])})"
    )
    return f"{texte} : {', '.join(libelles)}" if libelles else texte


def _dernier_mois(colonnes: list[str], lignes: list[list[str]]) -> tuple[int, int] | None:
    """Le dernier mois d'un résultat par mois (spec 16) : une colonne dont chaque cellule est un
    mois, ou les colonnes `annee` et `mois`. `None` sinon. Une colonne de premiers du mois qui ne
    tombe que sur des débuts de trimestre (`date_trunc('quarter')`, ou l'année) n'est pas lue :
    son grain n'est pas sûr."""
    if not lignes:
        return None
    for rang in range(len(colonnes)):
        mois = [
            RE_MOIS.fullmatch(ligne[rang].strip()) if rang < len(ligne) else None
            for ligne in lignes
        ]
        if not all(mois):
            continue
        trouves = [m for m in mois if m]
        valeurs = [(int(m.group(1)), int(m.group(2))) for m in trouves]
        if not all(1 <= v[1] <= 12 for v in valeurs):
            continue
        if all(m.group(3) for m in trouves) and all(v[1] in MOIS_DE_TRIMESTRE for v in valeurs):
            continue
        return max(valeurs)
    noms = [c.strip().lower() for c in colonnes]
    annee = next((i for i, n in enumerate(noms) if n in ("annee", "année")), None)
    rang_mois = noms.index("mois") if "mois" in noms else None
    if annee is None or rang_mois is None:
        return None
    try:
        valeurs = [(int(ligne[annee]), int(ligne[rang_mois])) for ligne in lignes]
    except (ValueError, IndexError):
        return None
    return max(valeurs) if all(1 <= v[1] <= 12 for v in valeurs) else None


def _reste_un_jour_du_mois(dernier: tuple[int, int], fin: date, jours: frozenset[int]) -> bool:
    """Spec 75 : reste-t-il, après `fin`, un jour du mois `dernier` dont le jour de semaine
    figure dans `jours` (0 lundi à 6 dimanche) ?"""
    if not jours:
        return False
    annee, mois = dernier
    fin_mois = date(annee, mois, calendar.monthrange(annee, mois)[1])
    debut = max(date(annee, mois, 1), fin + timedelta(days=1))
    return any(
        jour.weekday() in jours
        for jour in (debut + timedelta(days=k) for k in range((fin_mois - debut).days + 1))
        if jour <= fin_mois
    )


def _periode_incomplete(lecture: _Lecture) -> str:
    """Spec 75 : le dernier mois rendu est incomplet s'il reste, après la dernière date vue
    sous le WHERE, un jour de ce mois dont le jour de la semaine figure dans la source sous le
    même WHERE. Sans mesure, le contrôle se tait (aucun repli sur le profil)."""
    dernier = _dernier_mois(lecture.colonnes, lecture.lignes)
    if dernier is None:
        return ""
    projet = lecture.projet
    for ref in _refs_select(lecture):
        if ref[1].lower() in projet.sensibles:
            continue
        colonne = projet.colonne(*ref) or {}
        if colonne.get("type") != "date" or colonne.get("grain_temps") in GRAINS_MENSUELS:
            continue
        mesure = projet.periodes.get((ref[0], ref[1]))
        if mesure is None:
            continue
        fin, jours = mesure
        if not _reste_un_jour_du_mois(dernier, fin, jours):
            continue
        return f"dernier mois incomplet : {_nom(ref)} va jusqu'au {fin.isoformat()}"
    return ""


def _manquants(lecture: _Lecture) -> str:
    """Spec 75 : part des manquants comptée sous le WHERE de la requête (`lire_projet`). Sans
    mesure, le contrôle se tait (aucun repli sur le profil)."""
    projet = lecture.projet
    for noeud, portee in lecture.noeuds:
        for e in _fonctions(noeud, {"sum", "avg", "mean"}):
            ref = _argument(e, portee)
            if ref is None:
                continue
            mesure = projet.manquants.get((ref[0], ref[1]))
            if mesure is None:
                continue
            manquants, lignes = mesure
            if not lignes or not manquants:
                continue
            part = manquants / lignes
            if part >= config.SEUIL_MANQUANTS_ALERTE:
                fonction = "sum" if _fonction(e) == "sum" else "avg"
                return (
                    f"{_nom(ref)} a {max(round(part * 100), 1)} % de valeurs manquantes, que "
                    f"{fonction} ignore"
                )
    return ""


def hors_donnees(arbre: dict, colonnes: list[str], projet: Projet) -> list[str]:
    """Les colonnes du résultat hors données. Règle : une colonne est une donnée si son
    expression lit au moins une colonne d'une source du projet, ou compte ses lignes (`count`) ;
    sinon elle est hors données (constante, `max(999)`, `(SELECT 999)`, colonne d'une CTE ou
    d'une sous-requête qui ne lit aucune source, `VALUES`). Sont suivis : les alias du même
    `SELECT`, la colonne d'une CTE ou d'une sous-requête jusqu'à son expression, les
    sous-requêtes scalaires. Ce qui ne se suit pas (colonne ambiguë, fenêtre, forme inconnue)
    compte pour une donnée dès que la requête lit une table du projet."""
    lecture = _lire(arbre, colonnes, [], projet)
    haut = lecture.haut
    if haut is None:
        return []
    noeud, portee = haut
    tables = set(projet.profils)
    ctes: dict[str, Any] = {}
    for n, _ in lecture.noeuds:
        ctes.update(_ctes(n))

    def contient(valeur: Any, vus: frozenset[str] = frozenset()) -> bool:
        """`valeur` lit-elle une table du projet, à travers les CTE ?"""
        if isinstance(valeur, list):
            return any(contient(v, vus) for v in valeur)
        if not isinstance(valeur, dict):
            return False
        nom = valeur.get("table_name")
        if valeur.get("type") == "BASE_TABLE" and isinstance(nom, str):
            nom = nom.lower()
            if nom in ctes and nom not in vus:
                return contient(ctes[nom], vus | {nom})
            return nom in tables
        return any(contient(v, vus) for v in valeur.values())

    def noeud_lit(sous: Any, profondeur: int) -> bool:
        p = lecture.portee_de(sous)
        if not isinstance(sous, dict) or p is None:
            return contient(sous)
        return any(
            lit(x, sous, p, None, profondeur)
            for x in sous.get("select_list") or []
            if isinstance(x, dict)
        )

    def colonne_lit(
        e: dict, n: dict, p: _Portee, alias: dict[str, bool] | None, profondeur: int
    ) -> bool:
        if p.resoudre(e) is not None:
            return True
        noms = [x.lower() for x in _noms_colonne(e)]
        source: Any = None
        if len(noms) == 2 and noms[0] in p.requetes:
            source = p.requetes[noms[0]]
        elif len(noms) == 1:
            candidates = [r for r in p.requetes.values() if _peut_rendre(r, noms[0])]
            de_base = any(projet.colonne(t, noms[0]) for t in p.bases.values())
            if len(candidates) == 1 and not de_base and not p.inconnue:
                source = candidates[0]
            elif not candidates and not de_base and alias is not None and noms[0] in alias:
                return alias[noms[0]]  # alias du même SELECT (une colonne de table l'emporte)
        if source is not None:
            sortie = _sortie(source, noms[-1])
            p_source = lecture.portee_de(source)
            if sortie is not None and p_source is not None:
                return lit(sortie, source, p_source, None, profondeur + 1)
            return contient(source)  # `SELECT *`, opération d'ensemble : lit-elle une table ?
        return contient(n.get("from_table"))  # on ne sait pas : donnée si le FROM lit une table

    def lit(e: dict, n: dict, p: _Portee, alias: dict[str, bool] | None, profondeur: int) -> bool:
        if profondeur > 40:
            return True
        classe = e.get("class")
        if classe in ("CONSTANT", "TYPE"):
            return False
        if classe == "COLUMN_REF":
            return colonne_lit(e, n, p, alias, profondeur)
        if _fonction(e) in ("count", "count_star"):
            return contient(n.get("from_table"))  # compte les lignes d'une source
        if classe == "SUBQUERY":
            sous = (e.get("subquery") or {}).get("node")
            enfants = _enfants(e)
            return noeud_lit(sous, profondeur + 1) or any(
                lit(x, n, p, alias, profondeur + 1) for x in enfants
            )
        if classe == "STAR":
            return contient(n.get("from_table"))
        if classe in CALCULS:
            return any(lit(x, n, p, alias, profondeur + 1) for x in _enfants(e))
        return True  # fenêtre, forme inconnue : tenue pour lire des données

    liste = [e for e in noeud.get("select_list") or [] if isinstance(e, dict)]
    if any(e.get("class") == "STAR" for e in liste):
        # `SELECT *` : hors données seulement si la source ne lit aucune table (`VALUES`).
        if len(liste) == 1 and not contient(noeud.get("from_table")):
            return list(colonnes)
        return []
    if len(liste) != len(colonnes):
        return []
    alias: dict[str, bool] = {}
    hors: list[str] = []
    for rang, e in enumerate(liste):
        donnees = lit(e, noeud, portee, alias, 0)
        nom = str(e.get("alias") or (_noms_colonne(e)[-1:] or [colonnes[rang]])[0]).lower()
        alias[nom] = donnees
        if not donnees:
            hors.append(colonnes[rang])
    return hors


def _constante_texte(e: Any) -> bool:
    """L'expression est-elle une constante de texte (éventuellement castée) ?"""
    while isinstance(e, dict):
        if e.get("class") == "CAST":
            e = e.get("child")
        elif _fonction(e) == "round" and _arguments(e):
            e = _arguments(e)[0]
        else:
            break
    litteral = e.get("literal") if isinstance(e, dict) and e.get("class") == "CONSTANT" else None
    return isinstance(litteral, dict) and litteral.get("kind") == "STRING"


def _colonne_hors_donnees(lecture: _Lecture) -> str:
    noms = hors_donnees(lecture.arbre, lecture.colonnes, lecture.projet)
    if not noms:
        return ""
    # Spec 75 : une constante de texte (`'Total' AS region`) reste hors données mais n'avertit
    # plus ; une constante numérique avertit comme avant.
    texte: set[str] = set()
    haut = lecture.haut
    if haut is not None:
        liste = [e for e in haut[0].get("select_list") or [] if isinstance(e, dict)]
        if len(liste) == len(lecture.colonnes):
            for rang, e in enumerate(liste):
                if _constante_texte(e):
                    texte.add(lecture.colonnes[rang])
    noms = [n for n in noms if n not in texte]
    if not noms:
        return ""
    sujet = ", ".join(_propre(n) for n in noms)
    verbe = "ne lit" if len(noms) == 1 else "ne lisent"
    return f"{sujet} {verbe} aucune colonne des sources (constante ou calcul sur des constantes)"


CONTROLES: tuple[tuple[str, Callable[[_Lecture], str]], ...] = (
    ("JOINTURE_HORS_RELATION", _jointure_hors_relation),
    ("JOINTURE_DEMULTIPLIE", _jointure_demultiplie),
    ("SOMME_NON_ADDITIVE", _somme_non_additive),
    ("SOMME_SEMI_ADDITIVE", _somme_semi_additive),
    ("MOYENNE_DE_MOYENNES", _moyenne_de_moyennes),
    ("MOYENNE_SANS_EFFECTIF", _moyenne_sans_effectif),
    ("PETIT_EFFECTIF", _petit_effectif),
    ("PERIODE_INCOMPLETE", _periode_incomplete),
    ("MANQUANTS", _manquants),
    ("COLONNE_HORS_DONNEES", _colonne_hors_donnees),
)


class Avertissements(list):
    """Les avertissements actifs de `controler`, plus `ombre` (spec 75) : les codes des
    contrôles qui ont parlé en mode `ombre` (journalisés, absents de la méta et du texte)."""

    ombre: list[str]

    def __init__(self) -> None:
        super().__init__()
        self.ombre = []


def controler(
    arbre: dict,
    colonnes: list[str],
    lignes: list[list[str]],
    projet: Projet,
    visibles: list[list[str]] | None = None,
    *,
    appliquer_modes: bool = True,
) -> Avertissements:
    """Les avertissements `{code, texte}` d'une requête réussie, dans l'ordre du tableau.
    `visibles` : les lignes telles que l'aperçu les montre (masquées), d'où viennent les seuls
    libellés de cellule cités ; `lignes` par défaut. Spec 75 : un code en `coupe` ne tourne
    pas, un code en `ombre` tourne et son code va dans `ombre`, sans entrer dans la liste.
    `appliquer_modes=False` : rendus bruts des contrôles non coupés, pour que
    `controler_requete` fasse le remplacement de la spec 38 avant de classer les modes."""
    lecture = _lire(arbre, colonnes, lignes, projet, visibles)
    sortie = Avertissements()
    for code, controle in CONTROLES:
        mode = _mode(code)
        if mode == "coupe":
            continue
        texte = controle(lecture)
        if texte:
            if appliquer_modes and mode == "ombre":
                sortie.ombre.append(code)
            else:
                sortie.append({"code": code, "texte": texte})
    return sortie


# --- Garde-fous statistiques (spec 38) -----------------------------------------------------------
#
# Trois contrôles qui, à la différence de ceux de la spec 28, lancent des requêtes de plus. Règles :
# le SQL est bâti par le code à partir de l'arbre (jamais le SQL du modèle modifié en chaîne) ;
# les noms de tables et de colonnes viennent du profil et sont mis entre guillemets doublés ; les
# constantes passent en paramètres ; tout part sur la connexion déjà verrouillée de la requête,
# sous un délai total de `DELAI_REQUETE_S` compté depuis le premier contrôle (`_Budget` : le temps
# de la requête elle-même n'en est pas retiré) et sous `MAX_REQUETES_DE_CONTROLE`. Une forme que le
# code ne sait pas réécrire (`WHERE` hors comparaisons simples, jointure, CTE, `HAVING`…) laisse
# le contrôle muet.

MAX_DIMENSIONS_SEGMENTEES = 4
MIN_MODALITES, MAX_MODALITES = 2, 8
CODE_INTERROMPU = "CONTROLES_STATISTIQUES_INTERROMPUS"


class Statistiques(list):
    """Les avertissements de `statistiques`, plus `effectif_juge` : vrai quand le contrôle
    d'effectif a lancé sa requête et lu sa réponse (avertissement ou silence justifié), et
    `ombre` (spec 75) : codes des contrôles qui ont parlé en mode `ombre`."""

    effectif_juge: bool = False
    ombre: list[str]

    def __init__(self) -> None:
        super().__init__()
        self.ombre = []


MESURES_SIMPLES = frozenset({"sum", "avg", "mean", "min", "max", "count", "count_star"})


def chrono() -> float:
    """Horloge monotone des contrôles statistiques (secondes) ; les tests la remplacent."""
    return time.monotonic()


class _InterrompuError(Exception):
    """Délai ou plafond de requêtes atteint : les contrôles restants sont sautés."""

    def __init__(self, motif: str) -> None:
        super().__init__(motif)
        self.motif = motif


class _Budget:
    """Les requêtes de contrôle d'un `interroger` : au plus `MAX_REQUETES_DE_CONTROLE`, sous
    `DELAI_REQUETE_S` au total (le chrono court dès la création)."""

    def __init__(self, con: duckdb.DuckDBPyConnection) -> None:
        self.con = con
        self.debut = chrono()
        self.lancees = 0
        # Vrai quand le contrôle d'effectif a lancé sa requête et lu sa réponse (verdict rendu).
        self.effectif_juge = False

    def lancer(self, sql: str, params: list[Any]) -> list[tuple[Any, ...]]:
        if self.lancees >= config.MAX_REQUETES_DE_CONTROLE:
            raise _InterrompuError("plafond de requêtes")
        restant = config.DELAI_REQUETE_S - (chrono() - self.debut)
        if restant <= 0:
            raise _InterrompuError("délai")
        self.lancees += 1
        minuteur = threading.Timer(restant, self.con.interrupt)
        minuteur.start()
        try:
            return self.con.execute(sql, params).fetchall()
        except duckdb.InterruptException:
            raise _InterrompuError("délai") from None
        finally:
            minuteur.cancel()


def _q(nom: str) -> str:
    return '"' + nom.replace('"', '""') + '"'


def _nombre(valeur: Any) -> str:
    """Un nombre pour une ligne d'avertissement : entier tel quel, sinon virgule décimale et
    1 décimale (2 chiffres significatifs en plus sous 1, aucune à partir de 100)."""
    if isinstance(valeur, int) and not isinstance(valeur, bool):
        return str(valeur)
    x = float(valeur)
    texte = f"{x:.0f}" if abs(x) >= 100 else f"{x:.1f}" if abs(x) >= 1 else f"{x:.3g}"
    return texte.replace(".", ",")


@dataclass
class _Source:
    """La seule table de base d'un `SELECT` simple, de quoi bâtir une requête de contrôle."""

    table: str
    noeud: dict
    portee: _Portee
    projet: Projet

    def colonne(self, e: Any) -> str | None:
        """Le nom, comme au profil, de la colonne de la table que `e` lit directement."""
        ref = self.portee.resoudre(e)
        return ref[1] if ref is not None and ref[0] == self.table else None

    def sensible(self, nom: str) -> bool:
        contrat = self.projet.contrat((self.table, nom))
        return nom.lower() in self.projet.sensibles or bool(contrat.get("sensible"))

    def profil(self) -> list[dict]:
        colonnes = (self.projet.profils.get(self.table) or {}).get("colonnes") or []
        return [c for c in colonnes if isinstance(c, dict) and isinstance(c.get("nom"), str)]


def _source(lecture: _Lecture) -> _Source | None:
    """Le `SELECT` de la requête s'il lit une seule table de base, sans CTE, sous-requête,
    jointure, `HAVING`, `QUALIFY`, `LIMIT`, `DISTINCT` ni ensembles de regroupement multiples."""
    haut = lecture.haut
    if haut is None:
        return None
    noeud, portee = haut
    depart = noeud.get("from_table")
    if (
        not isinstance(depart, dict)
        or depart.get("type") != "BASE_TABLE"
        or len(portee.bases) != 1
        or portee.requetes
        or portee.inconnue
        or _ctes(noeud)
        or noeud.get("having")
        or noeud.get("qualify")
        or noeud.get("sample")
        or len(noeud.get("group_sets") or []) > 1
        or any(
            not isinstance(m, dict) or m.get("type") != "ORDER_MODIFIER"
            for m in noeud.get("modifiers") or []
        )
    ):
        return None
    table = next(iter(portee.bases.values()))
    if table not in lecture.projet.profils:
        return None
    return _Source(table, noeud, portee, lecture.projet)


def _parametre(e: Any) -> tuple[str, Any] | None:
    """Une constante (texte, entier, décimal, ou `DATE '…'`) : son fragment SQL et sa valeur."""
    fragment = "?"
    if isinstance(e, dict) and e.get("class") == "CAST":
        type_ = e.get("type_expr")
        nom = str(type_.get("type_name", "")).upper() if isinstance(type_, dict) else ""
        if nom != "DATE" or e.get("try_cast"):
            return None
        e, fragment = e.get("child"), "CAST(? AS DATE)"
    litteral = e.get("literal") if isinstance(e, dict) and e.get("class") == "CONSTANT" else None
    if not isinstance(litteral, dict):
        return None
    texte, genre = str(litteral.get("text", "")), litteral.get("kind")
    try:
        if genre == "STRING":
            return fragment, texte
        if genre == "INTEGER":
            return fragment, int(texte)
        if genre == "NUMERIC":
            return fragment, Decimal(texte)
    except (ValueError, ArithmeticError):
        return None
    return None


def _terme(src: _Source, e: Any, params: list[Any]) -> str | None:
    nom = src.colonne(e)
    if nom is not None:
        return _q(nom)
    lu = _parametre(e)
    if lu is None:
        return None
    params.append(lu[1])
    return lu[0]


def _condition(src: _Source, e: dict, params: list[Any]) -> str | None:
    """Un membre du `WHERE` réécrit avec des paramètres : comparaison, `IN`, `BETWEEN`, `IS NULL`.
    `None` pour toute autre forme."""
    classe, genre = e.get("class"), e.get("type")
    lus = e.get("children")
    enfants: list[Any] = lus if isinstance(lus, list) else []
    if classe == "COMPARISON" and genre in OPERATEURS:
        gauche, droite = _terme(src, e.get("left"), params), _terme(src, e.get("right"), params)
        return (
            None if gauche is None or droite is None else f"{gauche} {OPERATEURS[genre]} {droite}"
        )
    if classe == "OPERATOR" and genre in ("COMPARE_IN", "COMPARE_NOT_IN") and len(enfants) >= 2:
        termes = [_terme(src, x, params) for x in enfants]
        if any(t is None for t in termes):
            return None
        mot = "IN" if genre == "COMPARE_IN" else "NOT IN"
        return f"{termes[0]} {mot} ({', '.join(str(t) for t in termes[1:])})"
    if classe == "OPERATOR" and genre in ("OPERATOR_IS_NULL", "OPERATOR_IS_NOT_NULL"):
        terme = _terme(src, enfants[0], params) if len(enfants) == 1 else None
        mot = "IS NULL" if genre == "OPERATOR_IS_NULL" else "IS NOT NULL"
        return None if terme is None else f"{terme} {mot}"
    if classe == "BETWEEN":
        termes = [_terme(src, e.get(c), params) for c in ("input", "lower", "upper")]
        if any(t is None for t in termes):
            return None
        return f"{termes[0]} BETWEEN {termes[1]} AND {termes[2]}"
    return None


def _filtres(src: _Source, sans: str | None = None) -> tuple[list[str], list[Any]] | None:
    """Les membres du `WHERE` en SQL à paramètres, ou `None` si l'un d'eux ne se réécrit pas.
    `sans` : les membres qui lisent cette colonne sont retirés (la fenêtre de dates)."""
    morceaux: list[str] = []
    params: list[Any] = []
    for membre in _conjonction(src.noeud.get("where_clause")):
        if sans is not None and any(src.colonne(x) == sans for x in _sous_expressions(membre)):
            continue
        sql = _condition(src, membre, params)
        if sql is None:
            return None
        morceaux.append(sql)
    return morceaux, params


def _ou(morceaux: list[str]) -> str:
    return " WHERE " + " AND ".join(morceaux) if morceaux else ""


def _deballer(e: Any) -> Any:
    """L'expression sous un `CAST` ou un `round`."""
    while isinstance(e, dict):
        if e.get("class") == "CAST":
            e = e.get("child")
        elif _fonction(e) == "round" and _arguments(e):
            e = _arguments(e)[0]
        else:
            break
    return e


def _agregat_sql(src: _Source, e: Any, permis: frozenset[str]) -> str | None:
    """`sum("a")`, `avg("a")`, `count(*)`… pour un agrégat de `permis` sur une colonne directe
    non sensible, sans `DISTINCT`, filtre ni tri."""
    if not isinstance(e, dict) or e.get("distinct") or e.get("filter"):
        return None
    if (e.get("order_bys") or {}).get("orders"):
        return None
    nom = _fonction(e)
    if nom not in permis:
        return None
    if nom == "count_star":
        return "count(*)"
    arguments = _arguments(e)
    colonne = src.colonne(_direct(arguments[0])) if len(arguments) == 1 else None
    if colonne is None or src.sensible(colonne):
        return None
    return f"{'avg' if nom == 'mean' else nom}({_q(colonne)})"


def _mesure_sql(
    src: _Source, e: Any, simples: frozenset[str], composantes: frozenset[str]
) -> str | None:
    """La mesure d'une colonne du `SELECT` réécrite : un agrégat de `simples` ou le ratio de deux
    agrégats de `composantes`."""
    e = _deballer(e)
    arguments = _arguments(e) if isinstance(e, dict) else []
    if _fonction(e) == "/" and len(arguments) == 2:
        haut, bas = (_agregat_sql(src, _deballer(a), composantes) for a in arguments)
        return f"{haut} / {bas}" if haut and bas else None
    return _agregat_sql(src, e, simples)


def _liste(src: _Source, lecture: _Lecture) -> list[dict] | None:
    """Les expressions du `SELECT`, une par colonne rendue ; `None` si `*` ou écart."""
    liste = [e for e in src.noeud.get("select_list") or [] if isinstance(e, dict)]
    if len(liste) != len(lecture.colonnes) or any(e.get("class") == "STAR" for e in liste):
        return None
    return liste


def _sens_inverse_par_segment(lecture: _Lecture, budget: _Budget) -> str:
    """Deux lignes comparées par un `GROUP BY` sur une colonne de la table, une moyenne ou un
    ratio de sommes : la forme `SELECT cle, mesure … GROUP BY cle`. Le `WHERE` seul (deux
    modalités fixées sans `GROUP BY`) n'est pas lu."""
    src = _source(lecture)
    liste = _liste(src, lecture) if src else None
    if src is None or liste is None or len(liste) != 2 or len(lecture.lignes) != 2:
        return ""
    groupes = _groupes(src.noeud)
    cle = src.colonne(groupes[0]) if groupes and len(groupes) == 1 else None
    if cle is None or src.sensible(cle):
        return ""
    rangs = [i for i, e in enumerate(liste) if src.colonne(e) == cle]
    if len(rangs) != 1:
        return ""
    rang_cle, rang_mesure = rangs[0], 1 - rangs[0]
    mesure = _mesure_sql(src, liste[rang_mesure], frozenset({"avg", "mean"}), frozenset({"sum"}))
    filtres = _filtres(src)
    if mesure is None or filtres is None:
        return ""
    try:
        premier, second = (float(ligne[rang_mesure]) for ligne in lecture.lignes)
    except (ValueError, IndexError):
        return ""
    ecart = second - premier
    cles = [ligne[rang_cle] for ligne in lecture.lignes]
    if not ecart or ecart != ecart or cles[0] == cles[1]:
        return ""
    seuil = config.SEUIL_PETIT_EFFECTIF
    candidates = sorted(
        (
            (c["distincts"], str(c["nom"]))
            for c in src.profil()
            if str(c["nom"]) != cle
            and src.projet.contrat((src.table, str(c["nom"]))).get("role") == "dimension"
            and not src.sensible(str(c["nom"]))
            and isinstance(c.get("distincts"), int)
            and MIN_MODALITES <= c["distincts"] <= MAX_MODALITES
        ),
        key=lambda c: c[0],
    )[:MAX_DIMENSIONS_SEGMENTEES]
    for _, dimension in candidates:
        morceaux = [*filtres[0], f"{_q(cle)} IN (?, ?)"]
        sql = (
            f"SELECT {_q(cle)}, {_q(dimension)}, {mesure}, count(*) FROM {_q(src.table)}"
            f"{_ou(morceaux)} GROUP BY {_q(cle)}, {_q(dimension)}"
        )
        modalites: dict[str, dict[int, tuple[float, int]]] = {}
        valides = True
        for lu_cle, modalite, valeur, n in budget.lancer(sql, [*filtres[1], *cles]):
            rang = cles.index(requetes._texte_cellule(lu_cle)) if modalite is not None else -1
            if modalite is None or valeur is None or rang < 0:
                valides = False
                break
            etiquette = requetes._texte_cellule(modalite)
            modalites.setdefault(etiquette, {})[rang] = (float(valeur), int(n))
        if not valides or len(modalites) < MIN_MODALITES:
            continue
        if not all(
            len(m) == 2
            and all(effectif >= seuil for _, effectif in m.values())
            and (m[1][0] - m[0][0]) * ecart < 0
            for m in modalites.values()
        ):
            continue
        noms = sorted(modalites)
        # Même contrôle exact que `_effectif_absent`, sur la modalité brute (avant `_propre`) :
        # une valeur sensible d'un ou deux caractères échappe au masquage des textes.
        citables = [nom for nom in noms if nom not in src.projet.valeurs_sensibles]
        cites = [
            f"{_propre(nom, LONGUEUR_LIBELLE)} : {_nombre(modalites[nom][0][0])} → "
            f"{_nombre(modalites[nom][1][0])}"
            for nom in citables[:MAX_LIBELLES]
        ]
        if not cites:
            return f"le sens s'inverse dans chaque segment de {_propre(dimension)}"
        reste = len(noms) - len(cites)
        suite = f" ; et {reste} autre{'s' if reste > 1 else ''}" if reste > 0 else ""
        return (
            f"le sens s'inverse dans chaque segment de {_propre(dimension)} "
            f"({' ; '.join(cites)}{suite})"
        )
    return ""


def _mois_du_profil(valeur: Any) -> tuple[int, int] | None:
    try:
        jour = date.fromisoformat(str(valeur)[:10])
    except ValueError:
        return None
    return jour.year, jour.month


def _saisonnalite(lecture: _Lecture, budget: _Budget) -> str:
    """Série par mois d'une mesure, de moins de 13 mois, sur une source qui en couvre 13 au
    moins : la même mesure, mêmes filtres hors dates, sur le même mois de l'an passé."""
    src = _source(lecture)
    liste = _liste(src, lecture) if src else None
    noms = [c.strip().lower() for c in lecture.colonnes]
    if src is None or liste is None or not 0 < len(lecture.lignes) < 13:
        return ""
    if len(noms) not in (2, 3) or (len(noms) == 3 and not {"mois"} < set(noms) & {"mois", "annee"}):
        return ""
    dernier = _dernier_mois(lecture.colonnes, lecture.lignes)
    mesures = [e for e in liste if any(_fonction(x) in AGREGATS for x in _sous_expressions(e))]
    groupes = _groupes(src.noeud)
    if dernier is None or len(mesures) != 1 or groupes is None or len(groupes) != len(noms) - 1:
        return ""
    mesure = _mesure_sql(src, mesures[0], MESURES_SIMPLES, MESURES_SIMPLES)
    dates = [c for c in src.profil() if c.get("type") == "date" and not src.sensible(str(c["nom"]))]
    if mesure is None or len(dates) != 1:
        return ""
    colonne = str(dates[0]["nom"])
    temps = [e for e in liste if e is not mesures[0]]
    if not any(src.colonne(x) == colonne for e in temps for x in _sous_expressions(e)):
        return ""
    debut, fin = _mois_du_profil(dates[0].get("min")), _mois_du_profil(dates[0].get("max"))
    if debut is None or fin is None or (fin[0] - debut[0]) * 12 + fin[1] - debut[1] + 1 < 13:
        return ""
    annee, mois = dernier
    if (annee - 1, mois) < debut:
        return ""
    suivant = (annee - 1, mois + 1) if mois < 12 else (annee, 1)
    filtres = _filtres(src, sans=colonne)
    if filtres is None:
        return ""
    morceaux = [
        *filtres[0],
        f"{_q(colonne)} >= CAST(? AS DATE)",
        f"{_q(colonne)} < CAST(? AS DATE)",
    ]
    bornes = [f"{annee - 1:04d}-{mois:02d}-01", f"{suivant[0]:04d}-{suivant[1]:02d}-01"]
    sql = f"SELECT {mesure}, count(*) FROM {_q(src.table)}{_ou(morceaux)}"
    lignes = budget.lancer(sql, [*filtres[1], *bornes])
    if not lignes or lignes[0][0] is None or not lignes[0][1]:
        return ""
    return f"même mois de l'an passé ({annee - 1:04d}-{mois:02d}) : {_nombre(lignes[0][0])}"


def _expression_rendue(noeud: dict, nom: str) -> dict | None:
    for e in noeud.get("select_list") or []:
        if not isinstance(e, dict):
            continue
        noms = _noms_colonne(e)
        alias = str(e.get("alias") or (noms[-1:] or [""])[0]).lower()
        if alias == nom.lower():
            return e
    return None


def _cle_effectif(src: _Source, g: Any) -> tuple[str, list[Any], str] | None:
    """Spec 75 : la clé d'un groupe pour la requête d'effectif, ou `None`. Une colonne directe,
    ou `strftime(colonne_date, constante)` / `date_trunc(constante, colonne_date)` (formes de
    DuckDB), reprise telle quelle avec la constante en paramètre."""
    nom = src.colonne(g)
    if nom is not None:
        return _q(nom), [], nom
    e = g
    if isinstance(g, dict) and g.get("class") == "COLUMN_REF":
        noms = _noms_colonne(g)
        if len(noms) == 1:
            rendue = _expression_rendue(src.noeud, noms[0])
            if rendue is None:
                return None
            e = rendue
    fonction = _fonction(e)
    args = _arguments(e) if isinstance(e, dict) else []
    if fonction == "strftime" and len(args) == 2:
        colonne = src.colonne(args[0])
        constant = _parametre(args[1])
        if colonne is None or constant is None:
            return None
        profil = next((c for c in src.profil() if str(c.get("nom")) == colonne), {})
        if profil.get("type") != "date":
            return None
        return f"strftime({_q(colonne)}, ?)", [constant[1]], colonne
    if fonction == "date_trunc" and len(args) == 2:
        constant = _parametre(args[0])
        colonne = src.colonne(args[1])
        if colonne is None or constant is None:
            return None
        profil = next((c for c in src.profil() if str(c.get("nom")) == colonne), {})
        if profil.get("type") != "date":
            return None
        return f"date_trunc(?, {_q(colonne)})", [constant[1]], colonne
    return None


def _effectif_absent(lecture: _Lecture, budget: _Budget) -> str:
    """Une moyenne ou un ratio par groupe, sans `count` : l'effectif de chaque groupe est calculé
    (même table, mêmes filtres, même `GROUP BY`) et les groupes sous le seuil sont cités. Spec
    75 : une source qui n'est pas agrégée seulement, et les groupes `strftime` ou `date_trunc`
    d'une colonne de date sont repris dans la requête de contrôle."""
    src = _source(lecture)
    if src is None or _effectifs_silencieux(lecture.projet) or not _sujet_sans_effectif(lecture):
        return ""
    groupes = _groupes(src.noeud)
    if not groupes:
        return ""
    cles_lues = [_cle_effectif(src, g) for g in groupes]
    filtres = _filtres(src)
    if any(c is None for c in cles_lues) or filtres is None:
        return ""
    cles = [(c[0], c[1], c[2]) for c in cles_lues if c is not None]
    noms = [nom for _, _, nom in cles]
    exprs = ", ".join(sql for sql, _, _ in cles)
    params = [p for _, ps, _ in cles for p in ps]
    positions = ", ".join(str(i + 1) for i in range(len(cles)))
    sql = f"SELECT {exprs}, count(*) FROM {_q(src.table)}{_ou(filtres[0])} GROUP BY {positions}"
    seuil = config.SEUIL_PETIT_EFFECTIF
    lignes = budget.lancer(sql, [*params, *filtres[1]])
    if lignes is None:
        return ""
    petits = sorted(
        (
            (int(ligne[-1]), [requetes._texte_cellule(v) for v in ligne[:-1]])
            for ligne in lignes
            if int(ligne[-1]) < seuil
        ),
        key=lambda p: (p[0], p[1]),
    )
    budget.effectif_juge = True  # avertissement ou silence justifié : le verdict est rendu
    if not petits:
        return ""
    permises = [i for i, nom in enumerate(noms) if not src.sensible(nom)]
    cites: list[str] = []
    for effectif, cellules in petits:
        vues = [cellules[i] or "(vide)" for i in permises]
        if not vues or any(c in src.projet.valeurs_sensibles for c in vues):
            continue
        libelle = _propre(" / ".join(vues), LONGUEUR_LIBELLE)
        cites.append(f"{libelle}, {effectif} ligne{'s' if effectif > 1 else ''}")
        if len(cites) == MAX_LIBELLES:
            break
    if not cites:
        nombre = len(petits)
        return f"petit effectif : {nombre} groupe{'s' if nombre > 1 else ''} sous {seuil} lignes"
    reste = len(petits) - len(cites)
    suite = f" ; et {reste} autre{'s' if reste > 1 else ''}" if reste > 0 else ""
    return f"petit effectif : {' ; '.join(cites)}{suite}"


STATISTIQUES: tuple[tuple[str, Callable[[_Lecture, _Budget], str]], ...] = (
    ("SENS_INVERSE_PAR_SEGMENT", _sens_inverse_par_segment),
    ("SAISONNALITE", _saisonnalite),
    ("EFFECTIF_ABSENT", _effectif_absent),
)


def statistiques(
    con: duckdb.DuckDBPyConnection,
    arbre: dict,
    colonnes: list[str],
    lignes: list[list[str]],
    projet: Projet,
    *,
    appliquer_modes: bool = True,
) -> list[dict]:
    """Les avertissements `{code, texte}` des trois contrôles qui lancent des requêtes de plus,
    sur la connexion verrouillée de la requête. Un contrôle qui lève ou ne sait pas se tait ; au
    plafond de requêtes ou au délai, les contrôles restants sont sautés et une ligne le dit.
    La liste rendue (`Statistiques`) dit aussi, par `effectif_juge`, si le contrôle d'effectif a
    rendu son verdict (lu par `controler_requete`). Spec 75 : un code en `coupe` ne tourne pas ;
    `controler_requete` classe ensuite les rendus en `actif` ou `ombre`."""
    if not config.CONTROLES_STATISTIQUES:
        return []
    lecture = _lire(arbre, colonnes, lignes, projet)
    budget = _Budget(con)
    sortie = Statistiques()
    try:
        for code, controle in STATISTIQUES:
            mode = _mode(code)
            if mode == "coupe":
                continue
            try:
                texte = controle(lecture, budget)
            except _InterrompuError:
                raise
            except Exception:
                texte = ""
            if texte:
                if appliquer_modes and mode == "ombre":
                    sortie.ombre.append(code)
                else:
                    sortie.append({"code": code, "texte": texte})
    except _InterrompuError as arret:
        texte = f"contrôles statistiques interrompus : {arret.motif}"
        sortie.append({"code": CODE_INTERROMPU, "texte": texte})
    # Seule preuve que l'effectif a été calculé : le silence d'`EFFECTIF_ABSENT` ne dit pas s'il
    # a pu le calculer (jointure, CTE, `OR`…) ou s'il a trouvé des effectifs suffisants.
    sortie.effectif_juge = budget.effectif_juge
    return sortie


# --- Choix de la requête -------------------------------------------------------------------------


def _constante(e: dict) -> str | None:
    litteral = e.get("literal")
    if e.get("class") != "CONSTANT" or not isinstance(litteral, dict):
        return None
    texte = _propre(litteral.get("text", ""), LONGUEUR_CONSTANTE)
    if litteral.get("kind") == "STRING":
        return "'" + texte.replace("'", "''") + "'"
    return texte


def _filtre(e: dict, sensibles: set[str]) -> str | None:
    """`colonne op constante` pour une comparaison simple, sinon `None`."""
    operateur = OPERATEURS.get(str(e.get("type")))
    if e.get("class") != "COMPARISON" or operateur is None:
        return None
    gauche, droite = e.get("left"), e.get("right")
    if not isinstance(gauche, dict) or not isinstance(droite, dict):
        return None
    colonne_a_gauche = gauche.get("class") == "COLUMN_REF"
    colonne, autre = (gauche, droite) if colonne_a_gauche else (droite, gauche)
    noms = _noms_colonne(colonne) if colonne.get("class") == "COLUMN_REF" else []
    valeur = _constante(autre)
    if not noms or valeur is None:
        return None
    nom = _propre(noms[-1])
    if noms[-1].lower() in sensibles:
        valeur = requetes.MASQUE
    return f"{nom} {operateur} {valeur}" if colonne_a_gauche else f"{valeur} {operateur} {nom}"


def choix(arbre: dict, sensibles: set[str]) -> dict:
    """Ce que la requête a décidé, lu dans l'arbre : sources lues, filtres simples du `WHERE`
    (les autres comptés), groupes et agrégats. Une constante comparée à une colonne sensible
    (`sensibles` : noms en minuscules) devient `•••`."""
    tables = sorted(requetes._tables_citees(arbre) or set())
    noeud = arbre.get("node")
    if not isinstance(noeud, dict) or noeud.get("type") != "SELECT_NODE":
        return {"tables": tables, "filtres": [], "groupes": [], "agregats": []}
    filtres: list[str] = []
    autres = 0
    for membre in _conjonction(noeud.get("where_clause")):
        filtre = _filtre(membre, sensibles)
        if filtre is None:
            autres += 1
        else:
            filtres.append(filtre)
    if autres:
        filtres.append(
            f"{autres} autre{'s' if autres > 1 else ''} filtre{'s' if autres > 1 else ''}"
        )
    groupes = [
        _propre(_noms_colonne(g)[-1])
        if isinstance(g, dict) and g.get("class") == "COLUMN_REF" and _noms_colonne(g)
        else "expression"
        for g in noeud.get("group_expressions") or []
    ]
    agregats = []
    for e in _fonctions(noeud, AGREGATS, ("select_list", "having")):
        fonction = _fonction(e)
        if fonction == "count_star":
            agregats.append("count(*)")
            continue
        colonne = _direct((_arguments(e) or [None])[0])
        noms = _noms_colonne(colonne) if colonne else []
        argument = _propre(noms[-1]) if noms else "expression"
        agregats.append(f"{_propre(fonction)}({argument})")
    return {"tables": tables, "filtres": filtres, "groupes": groupes, "agregats": agregats}


# --- Ce que voient le modèle et l'analyse --------------------------------------------------------


def sous_apercu(avertissements: list[dict], verrouille: bool) -> str:
    """Le bloc « À vérifier : » sous l'aperçu, ou `""` : `MAX_AVERTISSEMENTS_APERCU` lignes et
    600 caractères au plus, dans l'ordre reçu. Un aperçu verrouillé par le masquage ne reçoit
    aucune ligne qui cite un groupe."""
    retenus = [a for a in avertissements if not (verrouille and a.get("code") in CODES_QUI_CITENT)][
        : max(config.MAX_AVERTISSEMENTS_APERCU, 0)
    ]
    lignes = [ENTETE]
    taille = len(ENTETE)
    for avertissement in retenus:
        ligne = f"- {avertissement.get('texte', '')}"
        if len(lignes) == 1 and taille + 1 + len(ligne) > MAX_CARACTERES_APERCU:
            ligne = ligne[: MAX_CARACTERES_APERCU - taille - 2] + "…"
        if taille + 1 + len(ligne) > MAX_CARACTERES_APERCU:
            break
        lignes.append(ligne)
        taille += 1 + len(ligne)
    return "\n".join(lignes) if len(lignes) > 1 else ""


def controler_requete(
    arbre: dict | None,
    colonnes: list[str],
    lignes: list[list[str]],
    projet: Projet | None,
    visibles: list[list[str]] | None = None,
    stats: list[dict] | None = None,
) -> dict:
    """Les champs que la méta d'une analyse gagne : `avertissements`, `colonnes_hors_donnees`
    et `choix`, toujours écrits. Arbre illisible ou projet non lu : vides. Un contrôle qui lève
    se tait, la requête n'en dépend jamais. Les libellés cités viennent de `visibles` (l'aperçu
    masqué ou verrouillé) ; les textes passent aussi par le masquage des valeurs sensibles.
    Spec 38 : `stats` (`statistiques`, calculées par l'appelant sur la connexion ouverte) se
    rangent à la fin du tableau ; `EFFECTIF_ABSENT` remplace `MOYENNE_SANS_EFFECTIF` quand le
    contrôle d'effectif a réellement calculé les effectifs (`Statistiques.effectif_juge`) :
    jointure, CTE, requête verrouillée ou contrôles interrompus gardent la ligne de la
    spec 28."""
    sortie: dict[str, Any] = {
        "avertissements": [],
        "colonnes_hors_donnees": [],
        "choix": {"tables": [], "filtres": [], "groupes": [], "agregats": []},
        "ombre": [],
    }
    if arbre is None or projet is None:
        return sortie
    valeurs = projet.valeurs_sensibles
    try:
        brutes = list(controler(arbre, colonnes, lignes, projet, visibles, appliquer_modes=False))
        if config.CONTROLES_STATISTIQUES:
            stats = [] if stats is None else stats  # vide, elle porte encore `effectif_juge`
            juge = getattr(stats, "effectif_juge", False)
            # Spec 75 (relecture) : le remplacement de `MOYENNE_SANS_EFFECTIF` par
            # `EFFECTIF_ABSENT` se fait avant l'application du mode : un code remplacé
            # n'apparaît pas en `ombre` à côté de celui qui l'a remplacé.
            if juge or any(a.get("code") == "EFFECTIF_ABSENT" for a in stats):
                brutes = [a for a in brutes if a["code"] != "MOYENNE_SANS_EFFECTIF"]
            brutes += list(stats)
        ombre: list[str] = []
        actives: list[dict[str, Any]] = []
        for entree in brutes:
            code = str(entree.get("code"))
            mode = _mode(code)
            if mode == "ombre":
                if code not in ombre:
                    ombre.append(code)
            elif mode != "coupe":
                actives.append(entree)
        sortie["avertissements"] = [
            {"code": a["code"], "texte": requetes._masquer_texte(a["texte"], valeurs)}
            for a in actives
        ]
        sortie["ombre"] = ombre
        sortie["colonnes_hors_donnees"] = hors_donnees(arbre, colonnes, projet)
    except Exception:
        sortie["avertissements"], sortie["colonnes_hors_donnees"] = [], []
    try:
        lus = choix(arbre, projet.sensibles)
        lus["filtres"] = [requetes._masquer_texte(f, valeurs) for f in lus["filtres"]]
        sortie["choix"] = lus
    except Exception:
        pass
    return sortie
