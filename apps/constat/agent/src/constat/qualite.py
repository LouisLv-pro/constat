"""Spec 27 : qualité déclarée et dérive au dépôt. Aucun modèle, aucune dépendance : chaque test
est une requête DuckDB du code.

- `tests` du contrat : `valider_tests` (appelé par `definir_contrat`). `proposer` rend des tests à
  cocher, sans rien écrire.
- `controler` : tous les tests d'une source, sur une connexion verrouillée, dans
  `sources/<table>.qualite.json`. Un test qui ne peut pas tourner a l'état `erreur`.
- `deriver` : ce qui a changé entre deux dépôts ; `journaliser` : `sources/<table>.depots.json`.
- Aucune valeur d'une colonne sensible dans une phrase, un constat ou un fichier : le compte
  seulement. Tout SQL est écrit ici avec des noms pris dans le profil (entre guillemets) et des
  valeurs en paramètres ; une erreur DuckDB n'est jamais recopiée (elle pourrait citer une cellule).
"""

from collections.abc import Collection, Sequence
from datetime import UTC, date, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any

import duckdb

from constat import config, contrats, relations, requetes, valeurs
from constat.projets import (
    RE_TABLE,
    ErreurProjet,
    _guillemets,
    ecrire_json,
    lire_json,
    profils_des_sources,
    projet_existant,
    sous,
)

TYPES = ("non_nul", "unique", "plage", "valeurs_admises", "lignes_min", "fraicheur", "reference")
SEVERITES = ("bloquant", "avertissement")
MAX_COLONNES_UNICITE = 3
MAX_VALEURS_ADMISES = 50
NB_CITEES = 5
LONGUEUR_CITEE = 40
SEUIL_MANQUANTS_POINTS = Fraction(5, 100)


def aujourd_hui() -> date:
    """L'horloge de `fraicheur` (les tests la remplacent)."""
    return date.today()


def _nombre(valeur: object) -> bool:
    return isinstance(valeur, int | float) and not isinstance(valeur, bool)


def _pluriel(n: int, singulier: str, pluriel: str) -> str:
    return f"{n} {singulier if n == 1 else pluriel}"


# --- Tests du contrat -----------------------------------------------------------------------------


def colonnes_du_test(test: dict) -> list[str]:
    """Les colonnes de la source que le test lit."""
    if isinstance(test.get("colonnes"), list):
        return [c for c in test["colonnes"] if isinstance(c, str)]
    if isinstance(test.get("colonne"), str):
        return [test["colonne"]]
    relation = test.get("relation")
    de = relation.get("de") if isinstance(relation, dict) else None
    if isinstance(de, str) and "." in de:
        return [de.split(".", 1)[1]]
    return []


def _colonne(test: dict, types: dict[str, str], attendus: Collection[str] | None = None) -> str:
    nom = test.get("colonne")
    if not isinstance(nom, str) or nom not in types:
        raise ErreurProjet(f"Test {test['type']} : colonne inconnue {nom!r}.")
    if attendus is not None and types[nom] not in attendus:
        raise ErreurProjet(
            f"Test {test['type']} sur {nom} : colonne de type {types[nom]}, "
            f"{' ou '.join(attendus)} attendu."
        )
    return nom


def _entier_positif(test: dict, champ: str) -> int:
    valeur = test.get(champ)
    if not isinstance(valeur, int) or isinstance(valeur, bool) or valeur < 0:
        raise ErreurProjet(f"Test {test['type']} : {champ} doit être un entier positif ou nul.")
    return valeur


def _valide(
    test: dict, types: dict[str, str], table: str, confirmees: Sequence[tuple[str, str]]
) -> dict:
    """Le test réduit à ses champs, ou `ErreurProjet`."""
    type_ = test["type"]
    champs: dict[str, Any]
    if type_ == "non_nul":
        champs = {"colonne": _colonne(test, types)}
    elif type_ == "unique":
        colonnes = test.get("colonnes")
        if (
            not isinstance(colonnes, list)
            or not 1 <= len(colonnes) <= MAX_COLONNES_UNICITE
            or len(set(map(str, colonnes))) != len(colonnes)
            or not all(isinstance(c, str) and c in types for c in colonnes)
        ):
            raise ErreurProjet(
                f"Test unique : de 1 à {MAX_COLONNES_UNICITE} colonnes distinctes de la source."
            )
        champs = {"colonnes": list(colonnes)}
    elif type_ == "plage":
        nom = _colonne(test, types, ("nombre", "date"))
        bornes = {b: test[b] for b in ("min", "max") if test.get(b) is not None}
        if not bornes:
            raise ErreurProjet(f"Test plage sur {nom} : une borne au moins (min ou max).")
        for borne, valeur in bornes.items():
            if types[nom] == "nombre":
                bon = _nombre(valeur)
            else:
                try:
                    bon = isinstance(valeur, str) and bool(date.fromisoformat(valeur))
                except ValueError:
                    bon = False
            if not bon:
                attendu = "un nombre" if types[nom] == "nombre" else "une date AAAA-MM-JJ"
                raise ErreurProjet(f"Test plage sur {nom} : {borne} doit être {attendu}.")
        if len(bornes) == 2 and bornes["min"] > bornes["max"]:
            raise ErreurProjet(f"Test plage sur {nom} : min dépasse max.")
        champs = {"colonne": nom, **bornes}
    elif type_ == "valeurs_admises":
        nom = _colonne(test, types)
        admises = test.get("valeurs")
        if (
            not isinstance(admises, list)
            or not 1 <= len(admises) <= MAX_VALEURS_ADMISES
            or not all(isinstance(v, str) or _nombre(v) for v in admises)
        ):
            raise ErreurProjet(
                f"Test valeurs_admises sur {nom} : de 1 à {MAX_VALEURS_ADMISES} valeurs "
                "(texte ou nombre)."
            )
        champs = {"colonne": nom, "valeurs": list(admises)}
    elif type_ == "lignes_min":
        champs = {"minimum": _entier_positif(test, "minimum")}
    elif type_ == "fraicheur":
        nom = _colonne(test, types, ("date",))
        champs = {"colonne": nom, "jours": _entier_positif(test, "jours")}
    else:  # reference
        relation = test.get("relation")
        de = relation.get("de") if isinstance(relation, dict) else None
        vers = relation.get("vers") if isinstance(relation, dict) else None
        if (
            not isinstance(de, str)
            or not isinstance(vers, str)
            or not de.startswith(f"{table}.")
            or (de, vers) not in confirmees
        ):
            raise ErreurProjet(
                f"Test reference : {de!r} → {vers!r} n'est pas une relation confirmée "
                f"qui part de {table}."
            )
        champs = {"relation": {"de": de, "vers": vers}}
    return champs


def valider_tests(
    recus: object,
    actuels: Sequence[dict],
    types: dict[str, str],
    table: str,
    relations_du_projet: Sequence[dict],
) -> list[dict]:
    """Les tests du contrat reçus, validés, avec leurs ids. `types` : `{colonne: type}` du
    profil. Un test qui garde un id déjà au contrat le garde ; un autre reçoit un entier
    inédit. Refus sans rien écrire : type, colonne ou valeur invalide, plafond dépassé."""
    if recus is None:
        recus = []
    if not isinstance(recus, list) or not all(isinstance(t, dict) for t in recus):
        raise ErreurProjet("Les tests du contrat doivent être une liste d'objets.")
    plafond = config.MAX_TESTS_PAR_SOURCE
    if len(recus) > plafond:
        raise ErreurProjet(f"Trop de tests : {plafond} au plus par source ({len(recus)} reçus).")
    confirmees = [
        (r["de"], r["vers"]) for r in relations_du_projet if r.get("statut") == "confirmee"
    ]
    connus: set[int] = {t["id"] for t in actuels if isinstance(t.get("id"), int)}
    recus_ids: list[int] = [t["id"] for t in recus if isinstance(t.get("id"), int)]
    suivant = max([0, *connus, *recus_ids]) + 1
    vus: set[int] = set()
    sortie = []
    for test in recus:
        if test.get("type") not in TYPES:
            raise ErreurProjet(
                f"Type de test inconnu : {test.get('type')!r}. Types : {', '.join(TYPES)}."
            )
        if test.get("severite") not in SEVERITES:
            raise ErreurProjet(
                f"Sévérité inconnue : {test.get('severite')!r}. Valeurs : {', '.join(SEVERITES)}."
            )
        champs = _valide(test, types, table, confirmees)
        id_ = test.get("id")
        if not (isinstance(id_, int) and not isinstance(id_, bool) and id_ in connus) or id_ in vus:
            id_, suivant = suivant, suivant + 1
        vus.add(id_)
        sortie.append({"id": id_, "type": test["type"], "severite": test["severite"], **champs})
    return sortie


def tests_retires(ancien: dict | None, contrat: dict, profil: dict) -> list[dict]:
    """Les tests de l'ancien contrat que le nouveau n'a plus (leur colonne a disparu), avec la
    raison."""
    gardes = {t.get("id") for t in contrat.get("tests") or [] if isinstance(t, dict)}
    noms = {c.get("nom") for c in profil.get("colonnes") or [] if isinstance(c, dict)}
    retires = []
    for test in (ancien or {}).get("tests") or []:
        if not isinstance(test, dict) or test.get("id") in gardes:
            continue
        absentes = [c for c in colonnes_du_test(test) if c not in noms]
        raison = f"colonne {', '.join(absentes)} absente du dépôt" if absentes else "test invalide"
        retires.append({"id": test.get("id"), "type": test.get("type"), "raison": raison})
    return retires


# --- Lecture du projet ------------------------------------------------------------------------------


def _profil(dossier: Path, table: str) -> dict:
    return contrats._profil(dossier, table)  # refuse une source inconnue


def _types(profil: dict) -> dict[str, str]:
    return {
        c["nom"]: str(c.get("type"))
        for c in profil.get("colonnes") or []
        if isinstance(c, dict) and isinstance(c.get("nom"), str)
    }


def _index_brut(dossier: Path, table: str) -> dict:
    """L'index des valeurs tel qu'écrit (colonnes sensibles comprises) : la dérive en compte les
    modalités, et le masquage est fait ensuite. Vide s'il manque."""
    chemin = valeurs.chemin_index(dossier, table)
    try:
        index = lire_json(chemin) if chemin.is_file() else None
    except (OSError, ValueError):
        return {"colonnes": {}}
    return index if isinstance(index, dict) else {"colonnes": {}}


def lire_ancien(dossier: Path, table: str) -> tuple[dict | None, dict]:
    """Étape 1 du dépôt : l'ancien profil (`None` au premier dépôt ou s'il ne se lit pas) et
    l'ancien index brut, à lire avant d'être réécrits."""
    chemin = sous(dossier, "sources", f"{table}.profil.json")
    profil = None
    try:
        lu = lire_json(chemin) if chemin.is_file() else None
        profil = lu if isinstance(lu, dict) else None
    except (OSError, ValueError):
        profil = None
    return profil, _index_brut(dossier, table)


def lire_controle(dossier: Path, table: str) -> dict | None:
    """Le dernier contrôle écrit, ou `None` (source d'avant la spec, fichier illisible)."""
    if not isinstance(table, str) or not RE_TABLE.fullmatch(table):
        return None
    chemin = sous(dossier, "sources", f"{table}.qualite.json")
    try:
        controle = lire_json(chemin) if chemin.is_file() else None
    except (OSError, ValueError):
        return None
    if not isinstance(controle, dict) or not isinstance(controle.get("resultats"), list):
        return None
    return controle


def controles_du_projet(dossier: Path, tables: Sequence[str]) -> dict[str, dict]:
    """`{table: dernier contrôle}` des sources qui en ont un."""
    lus = {t: lire_controle(dossier, t) for t in tables}
    return {t: c for t, c in lus.items() if c is not None}


# --- Proposition ---------------------------------------------------------------------------------


def _cle_du_test(test: dict) -> tuple:
    relation = test.get("relation")
    if isinstance(relation, dict):
        return (test.get("type"), relation.get("de"), relation.get("vers"))
    return (test.get("type"), tuple(colonnes_du_test(test)))


def proposer(racine: Path, id_projet: str, table: str) -> list[dict]:
    """Tests à cocher pour une source, sans `id`, sans rien écrire : unicité de la clé,
    non-nul de la clé et des dates sans manquant, liste fermée d'une dimension de 12 valeurs
    au plus (index de la spec 24, jamais une colonne sensible), référence d'une relation
    confirmée au départ de la table. Un test déjà déclaré n'est pas reproposé."""
    dossier = projet_existant(racine, id_projet)
    profil = _profil(dossier, table)
    contrat = contrats.contrat_de(dossier, table)
    sens = {c["nom"]: c for c in contrat.get("colonnes") or [] if isinstance(c, dict)}
    faits = {c["nom"]: c for c in profil.get("colonnes") or [] if isinstance(c, dict)}
    cle = [n for n in contrat.get("cle") or [] if n in faits]
    propositions: list[dict] = []
    if cle:
        propositions.append({"type": "unique", "severite": "bloquant", "colonnes": cle})
    dates = [
        n
        for n, s in sens.items()
        if s.get("role") == "date" and n in faits and not faits[n].get("manquants")
    ]
    for nom in [*cle, *(n for n in dates if n not in cle)]:
        propositions.append({"type": "non_nul", "severite": "bloquant", "colonne": nom})
    index = valeurs.lire_index(dossier, table)  # sans les colonnes sensibles du moment
    for nom, s in sens.items():
        if s.get("role") != "dimension" or s.get("sensible") is True or nom not in faits:
            continue
        liste = valeurs.liste_fermee(index, nom)
        if liste:
            propositions.append(
                {
                    "type": "valeurs_admises",
                    "severite": "avertissement",
                    "colonne": nom,
                    "valeurs": liste,
                }
            )
    for relation in relations.lire_relations(racine, id_projet):
        if relation["statut"] == "confirmee" and relation["de"].startswith(f"{table}."):
            propositions.append(
                {
                    "type": "reference",
                    "severite": "avertissement",
                    "relation": {"de": relation["de"], "vers": relation["vers"]},
                }
            )
    declares = {_cle_du_test(t) for t in contrat.get("tests") or [] if isinstance(t, dict)}
    return [p for p in propositions if _cle_du_test(p) not in declares]


# --- Exécution -------------------------------------------------------------------------------------


class _ImpossibleError(Exception):
    """Le test ne peut pas tourner ; le message est écrit par le code (jamais celui de DuckDB)."""


def _raison(erreur: Exception) -> str:
    if isinstance(erreur, duckdb.ConversionException):
        return "des valeurs de la colonne ne se convertissent pas"
    if isinstance(erreur, duckdb.CatalogException | duckdb.BinderException):
        return "table ou colonne introuvable"
    if isinstance(erreur, OverflowError):
        return "valeur hors des bornes du type"
    return f"erreur d'exécution ({type(erreur).__name__})"


def _manquante(colonne: str, type_: str) -> str:
    c = _guillemets(colonne)
    return f"{c} IS NULL" + (f" OR trim({c}) = ''" if type_ == "texte" else "")


def _un(con: duckdb.DuckDBPyConnection, sql: str, parametres: Sequence[Any] = ()) -> Any:
    ligne = con.execute(sql, list(parametres)).fetchone()
    return ligne[0] if ligne else None


def _cite(valeur: object) -> str:
    return str(valeur)[:LONGUEUR_CITEE]


def _tester(
    con: duckdb.DuckDBPyConnection,
    test: dict,
    table: str,
    types: dict[str, str],
    sensibles: Collection[str],
    profils: dict[str, dict],
    confirmees: Sequence[tuple[str, str]],
) -> tuple[str, str]:
    """`(etat, constate)` d'un test : `ok` ou `echec`, ou `_ImpossibleError`."""
    t = _guillemets(table)
    type_ = test.get("type")
    colonnes = colonnes_du_test(test)
    for nom in colonnes:
        if nom not in types:
            raise _ImpossibleError(f"colonne {nom} introuvable")
    sensible = any(nom in sensibles for nom in colonnes)
    if type_ == "non_nul":
        nom = test["colonne"]
        n = _un(con, f"SELECT count(*) FROM {t} WHERE {_manquante(nom, types[nom])}")
        if not n:
            return "ok", "aucune valeur manquante"
        return "echec", _pluriel(n, "valeur manquante", "valeurs manquantes")
    if type_ == "unique":
        cols = [_guillemets(c) for c in test["colonnes"]]
        renseignees = " AND ".join(f"{c} IS NOT NULL" for c in cols)
        n = _un(
            con,
            f"SELECT count(*) FROM (SELECT 1 FROM {t} WHERE {renseignees} "
            f"GROUP BY {', '.join(cols)} HAVING count(*) > 1)",
        )
        if not n:
            return "ok", "aucune combinaison en double"
        return "echec", _pluriel(n, "combinaison en double", "combinaisons en double")
    if type_ == "plage":
        nom = test["colonne"]
        if types[nom] not in ("nombre", "date"):
            raise _ImpossibleError(f"plage impossible, la colonne {nom} est de type {types[nom]}")
        c = _guillemets(nom)
        cast = "CAST(? AS DATE)" if types[nom] == "date" else "?"
        hors, parametres = [], []
        if test.get("min") is not None:
            hors.append(f"{c} < {cast}")
            parametres.append(test["min"])
        if test.get("max") is not None:
            hors.append(f"{c} > {cast}")
            parametres.append(test["max"])
        n = _un(
            con,
            f"SELECT count(*) FROM {t} WHERE {c} IS NOT NULL AND ({' OR '.join(hors)})",
            parametres,
        )
        if not n:
            return "ok", "toutes les valeurs dans la plage"
        return "echec", _pluriel(n, "valeur hors plage", "valeurs hors plage")
    if type_ == "valeurs_admises":
        nom = test["colonne"]
        admises = ", ".join("?" for _ in test["valeurs"])
        lignes = con.execute(
            "SELECT v, count(*) OVER () FROM (SELECT v, count(*) AS n FROM "
            f"(SELECT CAST({_guillemets(nom)} AS VARCHAR) AS v FROM {t}) "
            f"WHERE v IS NOT NULL AND trim(v) <> '' AND v NOT IN ({admises}) GROUP BY v) "
            f"ORDER BY n DESC, v LIMIT {NB_CITEES}",
            [str(v) for v in test["valeurs"]],
        ).fetchall()
        if not lignes:
            return "ok", "toutes les valeurs dans la liste"
        n = int(lignes[0][1])
        phrase = _pluriel(n, "valeur hors liste", "valeurs hors liste")
        if sensible:
            return "echec", phrase
        return "echec", f"{phrase} : {', '.join(_cite(v) for v, _ in lignes)}"
    if type_ == "lignes_min":
        n = _un(con, f"SELECT count(*) FROM {t}")
        minimum = test["minimum"]
        if n >= minimum:
            return "ok", _pluriel(n, "ligne", "lignes")
        return "echec", f"{_pluriel(n, 'ligne', 'lignes')}, {minimum} attendues au moins"
    if type_ == "fraicheur":
        nom = test["colonne"]
        if types[nom] != "date":
            raise _ImpossibleError(
                f"fraîcheur impossible, la colonne {nom} est de type {types[nom]}"
            )
        maximum = _un(con, f"SELECT max(CAST({_guillemets(nom)} AS DATE)) FROM {t}")
        if maximum is None:
            return "echec", "aucune date renseignée"
        age = (aujourd_hui() - maximum).days
        ok = age <= test["jours"]
        if sensible:
            limite = f"dans la limite de {test['jours']} jours" if ok else "au-delà de la limite"
            return ("ok" if ok else "echec"), f"dernière date {limite}"
        phrase = f"dernière date : {maximum.isoformat()}, il y a {_pluriel(age, 'jour', 'jours')}"
        return ("ok" if ok else "echec"), phrase
    if type_ == "reference":
        de, vers = test["relation"]["de"], test["relation"]["vers"]
        if (de, vers) not in confirmees:
            raise _ImpossibleError(f"{de} → {vers} n'est plus une relation confirmée")
        (_, col_de), (table_vers, col_vers) = de.split(".", 1), vers.split(".", 1)
        if col_vers not in _types(profils.get(table_vers) or {}):
            raise _ImpossibleError(f"{vers} introuvable")
        n = _un(
            con,
            f"SELECT count(DISTINCT {_guillemets(col_de)}) FROM {t} "
            f"WHERE {_guillemets(col_de)} IS NOT NULL AND {_guillemets(col_de)} NOT IN "
            f"(SELECT {_guillemets(col_vers)} FROM {_guillemets(table_vers)} "
            f"WHERE {_guillemets(col_vers)} IS NOT NULL)",
        )
        if not n:
            return "ok", f"toutes les valeurs existent dans {vers}"
        return "echec", f"{_pluriel(n, 'valeur absente', 'valeurs absentes')} de {vers}"
    raise _ImpossibleError("type de test inconnu")


def controler(racine: Path, id_projet: str, table: str) -> dict:
    """Exécute tous les tests de la source (aucun ne s'arrête sur l'échec d'un autre), écrit
    `sources/<table>.qualite.json` et rend son contenu. Une source inconnue est refusée."""
    dossier = projet_existant(racine, id_projet)
    profil = _profil(dossier, table)
    tests = [
        t for t in contrats.contrat_de(dossier, table).get("tests") or [] if isinstance(t, dict)
    ]
    sensibles = set(contrats.colonnes_sensibles(dossier, table))
    profils = profils_des_sources(dossier)
    confirmees = [
        (r["de"], r["vers"])
        for r in relations.lire_relations(racine, id_projet)
        if r["statut"] == "confirmee"
    ]
    cibles = {table}
    for test in tests:
        relation = test.get("relation")
        vers = relation.get("vers") if isinstance(relation, dict) else None
        if isinstance(vers, str) and "." in vers:
            cibles.add(vers.split(".", 1)[0])
    types = _types(profil)
    resultats = []
    if tests:
        con = duckdb.connect(":memory:")
        try:
            con.execute("SET temp_directory = ''")
            requetes._charger_sources(con, dossier, cibles)
            requetes._verrouiller(con)
            for test in tests:
                try:
                    etat, constate = _tester(
                        con, test, table, types, sensibles, profils, confirmees
                    )
                except _ImpossibleError as impossible:
                    etat, constate = "erreur", f"le test n'a pas pu tourner : {impossible}"
                except (duckdb.Error, OverflowError, ValueError) as erreur:
                    etat = "erreur"
                    constate = f"le test n'a pas pu tourner : {_raison(erreur)}"
                resultats.append({"id": test.get("id"), "etat": etat, "constate": constate})
        finally:
            con.close()
    controle = {
        "controle_le": datetime.now(UTC).isoformat(timespec="seconds"),
        "empreinte": profil.get("empreinte"),
        "resultats": resultats,
    }
    ecrire_json(sous(dossier, "sources", f"{table}.qualite.json"), controle)
    return controle


def _libelle(test: dict) -> str:
    relation = test.get("relation")
    if isinstance(relation, dict):
        return f"reference {relation.get('de')} → {relation.get('vers')}"
    colonnes = ", ".join(colonnes_du_test(test))
    return f"{test.get('type')} sur {colonnes}" if colonnes else str(test.get("type"))


def bloquants_en_echec(controle: object, tests: object) -> list[dict]:
    """`{id, type, constate}` des tests bloquants du contrat dont le dernier contrôle est un
    échec (une erreur n'en est pas un : le test n'a rien constaté)."""
    if not isinstance(controle, dict) or not isinstance(tests, list):
        return []
    par_id = {t.get("id"): t for t in tests if isinstance(t, dict)}
    echecs = []
    for resultat in controle.get("resultats") or []:
        test = par_id.get(resultat.get("id")) if isinstance(resultat, dict) else None
        if test and test.get("severite") == "bloquant" and resultat.get("etat") == "echec":
            echecs.append(
                {
                    "id": test["id"],
                    "type": test.get("type"),
                    "libelle": _libelle(test),
                    "constate": str(resultat.get("constate") or ""),
                }
            )
    return echecs


def ligne_de_tete(controle: object, tests: object) -> str:
    """La ligne de la tête sous une table : vide quand aucun test bloquant n'échoue."""
    echecs = bloquants_en_echec(controle, tests)
    if not echecs:
        return ""
    n = len(echecs)
    titre = f"{n} test bloquant en échec" if n == 1 else f"{n} tests bloquants en échec"
    return f"qualité : {titre} ({' ; '.join(f'{e["libelle"]} : {e["constate"]}' for e in echecs)})"


def tests_bloquants_du_projet(
    dossier: Path, tables: Sequence[str]
) -> tuple[str, list[dict]] | None:
    """Rejeu : la première source attendue dont un test bloquant échoue, avec ces tests."""
    for table in sorted(tables):
        controle = lire_controle(dossier, table)
        try:
            tests = contrats.contrat_de(dossier, table).get("tests")
        except (ErreurProjet, OSError, ValueError):
            continue
        echecs = bloquants_en_echec(controle, tests)
        if echecs:
            return table, [{k: e[k] for k in ("id", "type", "constate")} for e in echecs]
    return None


# --- Dérive ----------------------------------------------------------------------------------------


def _constat(type_: str, colonne: str | None, avant: Any, apres: Any, detail: str) -> dict:
    return {"type": type_, "colonne": colonne, "avant": avant, "apres": apres, "detail": detail}


def _colonnes(profil: dict) -> dict[str, dict]:
    return {
        c["nom"]: c
        for c in profil.get("colonnes") or []
        if isinstance(c, dict) and isinstance(c.get("nom"), str)
    }


def _modalites(index: dict, nom: str) -> list[str] | None:
    """Les valeurs d'un index complet, `None` s'il manque ou s'il est tronqué."""
    colonnes = index.get("colonnes") if isinstance(index, dict) else None
    entree = colonnes.get(nom) if isinstance(colonnes, dict) else None
    if not isinstance(entree, dict) or entree.get("complet") is not True:
        return None
    paires = entree.get("valeurs")
    if not isinstance(paires, list):
        return None
    return [p[0] for p in paires if isinstance(p, list) and p and isinstance(p[0], str)]


def _phrase_modalites(type_: str, n: int) -> str:
    if type_ == "modalites_nouvelles":
        return _pluriel(n, "valeur nouvelle", "valeurs nouvelles")
    return _pluriel(n, "valeur disparue", "valeurs disparues")


def _part_manquante(colonne: dict, lignes: object) -> Fraction | None:
    manquants = colonne.get("manquants")
    if not isinstance(lignes, int) or lignes <= 0 or not isinstance(manquants, int):
        return None
    return Fraction(manquants, lignes)


def deriver(
    ancien_profil: dict, nouveau_profil: dict, ancien_index: dict, nouvel_index: dict
) -> list[dict]:
    """Ce qui a changé d'un dépôt au suivant : liste de `{type, colonne, avant, apres, detail}`.
    Un profil ou un index qui manque d'un champ se tait sur ce constat. Les valeurs citées sont
    celles de l'index, colonnes sensibles comprises : l'appelant les masque (`masquer`)."""
    empreinte = ancien_profil.get("empreinte")
    if isinstance(empreinte, str) and empreinte and empreinte == nouveau_profil.get("empreinte"):
        return [_constat("identique", None, None, None, "même fichier qu'au dépôt précédent")]
    constats: list[dict] = []
    avant_l, apres_l = ancien_profil.get("lignes"), nouveau_profil.get("lignes")
    if isinstance(avant_l, int) and isinstance(apres_l, int):
        seuil = Fraction(str(config.SEUIL_DERIVE_LIGNES))
        if abs(apres_l - avant_l) > seuil * avant_l:
            constats.append(
                _constat(
                    "lignes",
                    None,
                    avant_l,
                    apres_l,
                    f"{avant_l} lignes avant, {apres_l} maintenant ({apres_l - avant_l:+d})",
                )
            )
    avant, apres = _colonnes(ancien_profil), _colonnes(nouveau_profil)
    constats += [
        _constat("colonne_ajoutee", n, None, None, f"colonne nouvelle : {n}")
        for n in apres
        if n not in avant
    ]
    constats += [
        _constat("colonne_retiree", n, None, None, f"colonne disparue : {n}")
        for n in avant
        if n not in apres
    ]
    communes = [n for n in apres if n in avant]
    for n in communes:
        a, b = avant[n].get("type"), apres[n].get("type")
        if a != b:
            constats.append(_constat("type_change", n, a, b, f"{n} : de {a} à {b}"))
    for n in communes:
        part_a = _part_manquante(avant[n], avant_l)
        part_b = _part_manquante(apres[n], apres_l)
        if part_a is not None and part_b is not None and part_b - part_a > SEUIL_MANQUANTS_POINTS:
            points = (float(part_a * 100), float(part_b * 100))
            constats.append(
                _constat(
                    "manquants",
                    n,
                    round(points[0], 1),
                    round(points[1], 1),
                    f"{n} : {points[0]:.1f} % de valeurs manquantes avant, {points[1]:.1f} % après",
                )
            )
    for n in communes:
        if avant[n].get("type") != "texte" or apres[n].get("type") != "texte":
            continue
        anciennes, nouvelles = _modalites(ancien_index, n), _modalites(nouvel_index, n)
        if anciennes is None or nouvelles is None:
            continue
        for type_, valeurs_ in (
            ("modalites_nouvelles", [v for v in nouvelles if v not in set(anciennes)]),
            ("modalites_disparues", [v for v in anciennes if v not in set(nouvelles)]),
        ):
            if valeurs_:
                citees = ", ".join(_cite(v) for v in valeurs_[:NB_CITEES])
                reste = len(valeurs_) - NB_CITEES
                suite = f" (et {reste} autres)" if reste > 0 else ""
                phrase = _phrase_modalites(type_, len(valeurs_))
                constats.append(
                    _constat(type_, n, None, len(valeurs_), f"{n} : {phrase} : {citees}{suite}")
                )
    for n in communes:
        if avant[n].get("type") != "nombre" or apres[n].get("type") != "nombre":
            continue
        a_min, a_max = avant[n].get("min"), avant[n].get("max")
        b_min, b_max = apres[n].get("min"), apres[n].get("max")
        if a_min is None or a_max is None or b_min is None or b_max is None:
            continue
        if not all(_nombre(v) for v in (a_min, a_max, b_min, b_max)):
            continue
        morceaux = []
        if b_max > a_max:
            morceaux.append(f"le maximum monte de {a_max} à {b_max}")
        if b_min < a_min:
            morceaux.append(f"le minimum baisse de {a_min} à {b_min}")
        if morceaux:
            constats.append(
                _constat(
                    "etendue",
                    n,
                    {"min": a_min, "max": a_max},
                    {"min": b_min, "max": b_max},
                    f"{n} : {' ; '.join(morceaux)}",
                )
            )
    for n in communes:
        if avant[n].get("type") != "date" or apres[n].get("type") != "date":
            continue
        maximum = apres[n].get("max")
        if maximum is not None and maximum == avant[n].get("max"):
            constats.append(
                _constat(
                    "date_max_inchangee",
                    n,
                    maximum,
                    maximum,
                    f"{n} : la date maximale reste {maximum} alors que le contenu a changé",
                )
            )
    if ancien_profil.get("cle_unique") is True and nouveau_profil.get("cle_unique") is False:
        constats.append(
            _constat("cle_non_unique", None, True, False, "la clé était unique et ne l'est plus")
        )
    return constats


def masquer(constats: list[dict], sensibles: Collection[str]) -> list[dict]:
    """Les constats d'une colonne sensible sans aucune valeur : le compte, ou le sens du
    changement (spec 27 et règle commune du lot)."""
    sortie = []
    for c in constats:
        nom = c.get("colonne")
        if nom not in sensibles:
            sortie.append(c)
        elif c["type"] in ("etendue", "date_max_inchangee") and c.get("apres") is None:
            sortie.append(c)  # déjà masqué
        elif c["type"].startswith("modalites"):
            phrase = _phrase_modalites(c["type"], c["apres"])
            sortie.append({**c, "detail": f"{nom} : {phrase} (colonne sensible, valeurs masquées)"})
        elif c["type"] == "etendue":
            sens = []
            if c["apres"]["max"] > c["avant"]["max"]:
                sens.append("le maximum monte")
            if c["apres"]["min"] < c["avant"]["min"]:
                sens.append("le minimum baisse")
            detail = f"{nom} : {' ; '.join(sens)} (colonne sensible, valeurs masquées)"
            sortie.append({**c, "avant": None, "apres": None, "detail": detail})
        elif c["type"] == "date_max_inchangee":
            detail = f"{nom} : la date maximale n'a pas avancé (colonne sensible, valeur masquée)"
            sortie.append({**c, "avant": None, "apres": None, "detail": detail})
        else:
            sortie.append(c)
    return sortie


# --- Journal des dépôts ---------------------------------------------------------------------------


def _chemin_journal(dossier: Path, table: str) -> Path:
    return sous(dossier, "sources", f"{table}.depots.json")


def _lire_journal(dossier: Path, table: str) -> list[dict]:
    chemin = _chemin_journal(dossier, table)
    try:
        journal = lire_json(chemin) if chemin.is_file() else None
    except (OSError, ValueError):
        return []
    if not isinstance(journal, list):
        return []
    champs = {"depose_le", "empreinte", "lignes", "derive"}
    return [e for e in journal if isinstance(e, dict) and set(e) == champs]


def lire_depots(racine: Path, id_projet: str, table: str) -> list[dict]:
    """Le journal de la source, du dépôt le plus récent au plus ancien. Source inconnue refusée."""
    dossier = projet_existant(racine, id_projet)
    _profil(dossier, table)
    return _journal_masque(dossier, table)


def _journal_masque(dossier: Path, table: str) -> list[dict]:
    """Le journal lu, masqué d'après les colonnes sensibles du contrat du moment (une colonne
    devenue sensible depuis le dépôt ne montre plus ses valeurs)."""
    sensibles = set(contrats.colonnes_sensibles(dossier, table))
    return [{**e, "derive": masquer(e["derive"], sensibles)} for e in _lire_journal(dossier, table)]


def journaliser(dossier: Path, table: str, profil: dict, constats: list[dict]) -> None:
    """Ajoute le dépôt en tête du journal, borné à `MAX_DEPOTS_JOURNALISES`. Les entrées
    plus anciennes sont réécrites masquées."""
    entree = {
        "depose_le": profil.get("depose_le"),
        "empreinte": profil.get("empreinte"),
        "lignes": profil.get("lignes"),
        "derive": constats,
    }
    journal = [entree, *_journal_masque(dossier, table)][: max(config.MAX_DEPOTS_JOURNALISES, 1)]
    ecrire_json(_chemin_journal(dossier, table), journal)


def apres_changement_de_sensibilite(racine: Path, id_projet: str, table: str) -> None:
    """Une colonne est devenue sensible : le dernier contrôle est relancé (ses phrases citaient
    peut-être des valeurs) et le journal réécrit masqué."""
    dossier = projet_existant(racine, id_projet)
    controler(racine, id_projet, table)
    if _chemin_journal(dossier, table).is_file():
        ecrire_json(_chemin_journal(dossier, table), _journal_masque(dossier, table))


def etape_derive(
    dossier: Path,
    table: str,
    ancien_profil: dict | None,
    ancien_index: dict,
    profil: dict,
    index: dict,
) -> list[dict]:
    """Étape 8 du dépôt : la dérive contre l'ancien profil (aucune au premier dépôt), masquée,
    inscrite au journal. Lève sur une erreur d'écriture : l'appelant la range dans le compte
    rendu."""
    constats: list[dict] = []
    if ancien_profil is not None:
        brut = deriver(ancien_profil, profil, ancien_index, index)
        constats = masquer(brut, set(contrats.colonnes_sensibles(dossier, table)))
    journaliser(dossier, table, profil, constats)
    return constats
