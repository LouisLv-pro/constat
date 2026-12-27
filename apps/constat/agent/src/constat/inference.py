"""Spec 39 : ce que le code comprend seul d'une source au dépôt.

Types sémantiques des colonnes, alertes (colonne constante, vide, quasi unique), lignes en double,
dépendances entre colonnes et colonnes dérivées. Aucun modèle, aucun appel réseau : tout est
calculé par le code dans la connexion DuckDB du profil (table `t`), sur la source entière.

Tout SQL de ce module est du SQL du code. Les noms de colonnes viennent du profil, comparés
strictement à lui et mis entre guillemets doublés ; aucune valeur d'une cellule n'entre dans une
requête ni dans un résultat (les résultats ne portent que des noms de colonnes, des types de la liste
fermée et des formules).

Chaque calcul consulte `depasse()` avant chaque unité de travail (une colonne, une paire) : au-delà du
délai `DELAI_INFERENCE_S`, il saute le reste et rend ce qu'il a, sans lever d'erreur.
"""

import itertools
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import duckdb

from constat import config, contrats
from constat.projets import _guillemets

TABLE = "t"

TYPES = (
    "code_postal",
    "code_insee",
    "departement",
    "pays_iso",
    "siren",
    "siret",
    "iban",
    "courriel",
    "telephone",
    "url",
    "pourcentage",
    "montant",
    "annee",
    "mois",
    "identifiant",
    "booleen_texte",
    "latitude",
    "longitude",
)
TYPES_SEMANTIQUES = frozenset(TYPES)

# Part de valeurs qui passent le motif quand le nom de la colonne correspond (constante, pas un
# réglage : la spec ne fixe que `SEUIL_TYPE_SEMANTIQUE`).
SEUIL_AVEC_NOM = 0.8
# Dépendances : colonnes retenues, bornes de valeurs distinctes.
MAX_COLONNES_DEPENDANCES = 15
MIN_DISTINCTS_DEPENDANCE = 2
MAX_DISTINCTS_DEPENDANCE = 1000
ROLES_DEPENDANCES = ("dimension", "identifiant")
# Dérivées : colonnes `nombre` examinées (les premières du fichier), tolérance relative, lignes
# du premier tri des candidates (la vérification se fait ensuite sur la source entière).
MAX_COLONNES_DERIVEES = 12
TOLERANCE_DERIVEE = 0.01
LIGNES_TRI_DERIVEES = 1000
SEUIL_QUASI_UNIQUE = 0.95

# Mots du nom (spec 24 : forme normalisée, voir `contrats.mots`) qui correspondent à chaque type.
MOTS = {
    "code_postal": {"cp", "postal", "postale", "zip", "codepostal"},
    "code_insee": {"insee", "codeinsee"},
    "departement": {"departement", "dept", "dep"},
    "pays_iso": {"pays", "country", "iso"},
    "siren": {"siren"},
    "siret": {"siret"},
    "iban": {"iban"},
    "courriel": {"courriel", "email", "mail", "emails"},
    "telephone": {"telephone", "tel", "phone", "mobile", "portable"},
    "url": {"url", "site", "lien", "web", "www"},
    "pourcentage": {"taux", "pct", "pourcentage", "part", "ratio"},
    "montant": {"montant", "prix", "ca", "cout", "total", "marge", "salaire", "budget"},
    "annee": {"annee", "an", "year", "exercice"},
    "mois": {"mois", "month"},
    "identifiant": {"id", "code", "num", "ref", "matricule"},
    "booleen_texte": {"actif", "active", "booleen", "bool", "flag"},
    "latitude": {"latitude", "lat"},
    "longitude": {"longitude", "lon", "lng", "long"},
}
# Les cinq types sans format propre : le nom est obligatoire, les valeurs seules ne suffisent jamais.
TYPES_PAR_LE_NOM = ("annee", "mois", "pourcentage", "montant", "identifiant")
# Codes de deux à cinq chiffres : dans une colonne `nombre`, le nom est obligatoire aussi. Sans lui,
# un âge serait un département, et une consommation en MW un code INSEE.
CODES_A_CHIFFRES = ("code_postal", "code_insee", "departement")

PAYS_ISO = [
    "AD",
    "AE",
    "AF",
    "AG",
    "AI",
    "AL",
    "AM",
    "AO",
    "AQ",
    "AR",
    "AS",
    "AT",
    "AU",
    "AW",
    "AX",
    "AZ",
    "BA",
    "BB",
    "BD",
    "BE",
    "BF",
    "BG",
    "BH",
    "BI",
    "BJ",
    "BL",
    "BM",
    "BN",
    "BO",
    "BQ",
    "BR",
    "BS",
    "BT",
    "BV",
    "BW",
    "BY",
    "BZ",
    "CA",
    "CC",
    "CD",
    "CF",
    "CG",
    "CH",
    "CI",
    "CK",
    "CL",
    "CM",
    "CN",
    "CO",
    "CR",
    "CU",
    "CV",
    "CW",
    "CX",
    "CY",
    "CZ",
    "DE",
    "DJ",
    "DK",
    "DM",
    "DO",
    "DZ",
    "EC",
    "EE",
    "EG",
    "EH",
    "ER",
    "ES",
    "ET",
    "FI",
    "FJ",
    "FK",
    "FM",
    "FO",
    "FR",
    "GA",
    "GB",
    "GD",
    "GE",
    "GF",
    "GG",
    "GH",
    "GI",
    "GL",
    "GM",
    "GN",
    "GP",
    "GQ",
    "GR",
    "GS",
    "GT",
    "GU",
    "GW",
    "GY",
    "HK",
    "HM",
    "HN",
    "HR",
    "HT",
    "HU",
    "ID",
    "IE",
    "IL",
    "IM",
    "IN",
    "IO",
    "IQ",
    "IR",
    "IS",
    "IT",
    "JE",
    "JM",
    "JO",
    "JP",
    "KE",
    "KG",
    "KH",
    "KI",
    "KM",
    "KN",
    "KP",
    "KR",
    "KW",
    "KY",
    "KZ",
    "LA",
    "LB",
    "LC",
    "LI",
    "LK",
    "LR",
    "LS",
    "LT",
    "LU",
    "LV",
    "LY",
    "MA",
    "MC",
    "MD",
    "ME",
    "MF",
    "MG",
    "MH",
    "MK",
    "ML",
    "MM",
    "MN",
    "MO",
    "MP",
    "MQ",
    "MR",
    "MS",
    "MT",
    "MU",
    "MV",
    "MW",
    "MX",
    "MY",
    "MZ",
    "NA",
    "NC",
    "NE",
    "NF",
    "NG",
    "NI",
    "NL",
    "NO",
    "NP",
    "NR",
    "NU",
    "NZ",
    "OM",
    "PA",
    "PE",
    "PF",
    "PG",
    "PH",
    "PK",
    "PL",
    "PM",
    "PN",
    "PR",
    "PS",
    "PT",
    "PW",
    "PY",
    "QA",
    "RE",
    "RO",
    "RS",
    "RU",
    "RW",
    "SA",
    "SB",
    "SC",
    "SD",
    "SE",
    "SG",
    "SH",
    "SI",
    "SJ",
    "SK",
    "SL",
    "SM",
    "SN",
    "SO",
    "SR",
    "SS",
    "ST",
    "SV",
    "SX",
    "SY",
    "SZ",
    "TC",
    "TD",
    "TF",
    "TG",
    "TH",
    "TJ",
    "TK",
    "TL",
    "TM",
    "TN",
    "TO",
    "TR",
    "TT",
    "TV",
    "TW",
    "TZ",
    "UA",
    "UG",
    "UM",
    "US",
    "UY",
    "UZ",
    "VA",
    "VC",
    "VE",
    "VG",
    "VI",
    "VN",
    "VU",
    "WF",
    "WS",
    "YE",
    "YT",
    "ZA",
    "ZM",
    "ZW",
]

# Prédicats SQL (sur `v`, la valeur nettoyée, et `x`, `try_cast(v AS DOUBLE)`), un par type à format.
# Les motifs sont du code : aucune valeur n'y entre. `[.]` et `[+]` évitent les échappements.
_RE_TELEPHONE = (
    "(?:(?:[+]33|0033|0)[ .-]?[1-9](?:[ .-]?[0-9]{2}){4})"
    "|(?:[+][0-9]{1,3}[ .-]?[0-9](?:[ .-]?[0-9]){6,13})"
)
PREDICATS = {
    "code_postal": "regexp_full_match(v, '(0[1-9]|[1-8][0-9]|9[0-8])[0-9]{3}')",
    "code_insee": "regexp_full_match(v, '[0-9]{5}|2[AaBb][0-9]{3}')",
    "departement": "regexp_full_match(v, '0[1-9]|1[0-9]|2[1-9ABab]|[3-8][0-9]|9[0-5]|97[1-6]')",
    "pays_iso": "upper(v) IN (" + ", ".join(f"'{p}'" for p in PAYS_ISO) + ")",
    "courriel": "regexp_full_match(v, '[^@ ]+@[^@ ]+[.][^@ ]+')",
    "telephone": f"regexp_full_match(v, '{_RE_TELEPHONE}')",
    "url": "regexp_full_match(v, '(?i)https?://[^ /][^ ]*')",
    "booleen_texte": "lower(v) IN ('oui', 'non', 'vrai', 'faux', 'o', 'n')",
    "latitude": "regexp_full_match(v, '-?[0-9]+[.][0-9]{3,}') AND x BETWEEN -90 AND 90",
    "longitude": "regexp_full_match(v, '-?[0-9]+[.][0-9]{3,}') AND x BETWEEN -180 AND 180",
    "annee": "x = floor(x) AND x BETWEEN 1900 AND 2100",
    "mois": "x = floor(x) AND x BETWEEN 1 AND 12",
    "pourcentage": "x BETWEEN 0 AND 100",
    "montant": "x IS NOT NULL AND isfinite(x)",
}
# Types dont la clé de contrôle se vérifie en Python sur les valeurs qui ont la bonne forme.
FORMES_A_CLE = {
    "siren": "regexp_full_match(replace(v, ' ', ''), '[0-9]{9}')",
    "siret": "regexp_full_match(replace(v, ' ', ''), '[0-9]{14}')",
    "iban": "regexp_full_match(replace(upper(v), ' ', ''), '[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}')",
}
# Types possibles d'une colonne `nombre` (les autres demandent du texte).
TYPES_D_UN_NOMBRE = frozenset(
    {
        "code_postal",
        "code_insee",
        "departement",
        "siren",
        "siret",
        "telephone",
        "latitude",
        "longitude",
        "annee",
        "mois",
        "pourcentage",
        "montant",
        "identifiant",
    }
)


def _jamais() -> bool:
    return False


class Delai:
    """Borne de temps de l'inférence. Appelé, rend vrai une fois le délai dépassé et retient qu'un
    calcul a été sauté (`partielle`). Lit l'horloge du système : ni les tests de la tête ni le
    contexte du modèle n'en dépendent."""

    def __init__(self, secondes: float) -> None:
        self.fin = time.monotonic() + secondes
        self.partielle = False

    def __call__(self) -> bool:
        if time.monotonic() > self.fin:
            self.partielle = True
            return True
        return False


# --- Types sémantiques ---------------------------------------------------------------------------


def _luhn(chiffres: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(chiffres)):
        n = int(c) * (2 if i % 2 == 1 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _iban(texte: str) -> bool:
    """Clé modulo 97 : les quatre premiers caractères passent à la fin, A vaut 10."""
    permute = texte[4:] + texte[:4]
    return int("".join(str(int(c, 36)) for c in permute)) % 97 == 1


def _cle_valide(type_: str, valeur: str) -> bool:
    if type_ == "iban":
        return _iban(valeur.replace(" ", "").upper())
    return _luhn(valeur.replace(" ", ""))


def _scores(
    con: duckdb.DuckDBPyConnection, colonne: Mapping[str, Any], mots_du_nom: set[str]
) -> dict[str, float]:
    """Part des valeurs non vides qui passent le motif de chaque type évalué pour cette colonne.
    Les types sans format propre ne sont évalués que si le nom correspond."""
    est_nombre = colonne.get("type") == "nombre"
    evalues: list[str] = []
    for type_ in PREDICATS:
        if type_ in TYPES_PAR_LE_NOM and not mots_du_nom & MOTS[type_]:
            continue
        if est_nombre and type_ not in TYPES_D_UN_NOMBRE:
            continue
        if est_nombre and type_ in CODES_A_CHIFFRES and not mots_du_nom & MOTS[type_]:
            continue
        evalues.append(type_)
    formes = [t for t in FORMES_A_CLE if not est_nombre or t in TYPES_D_UN_NOMBRE]
    c = _guillemets(str(colonne["nom"]))
    agregats = [f"coalesce(sum(n) FILTER (WHERE {PREDICATS[t]}), 0)" for t in evalues] + [
        f"coalesce(sum(n) FILTER (WHERE {FORMES_A_CLE[t]}), 0)" for t in formes
    ]
    ligne = con.execute(
        f"WITH d AS (SELECT trim(CAST({c} AS VARCHAR)) AS v, count(*) AS n FROM {TABLE} "
        f"WHERE {c} IS NOT NULL GROUP BY 1), "
        "e AS (SELECT v, n, try_cast(v AS DOUBLE) AS x FROM d WHERE v <> '') "
        f"SELECT coalesce(sum(n), 0){''.join(', ' + a for a in agregats)} FROM e"
    ).fetchone()
    if not ligne or not ligne[0]:
        return {}
    total = int(ligne[0])
    scores = {t: int(ligne[1 + i]) / total for i, t in enumerate(evalues)}
    plancher = min(config.SEUIL_TYPE_SEMANTIQUE, SEUIL_AVEC_NOM)
    for i, type_ in enumerate(formes):
        forme = int(ligne[1 + len(evalues) + i])
        if forme / total < plancher:
            scores[type_] = (
                forme / total
            )  # trop peu de valeurs de la bonne forme : inutile de contrôler
            continue
        valeurs = con.execute(
            f"WITH d AS (SELECT trim(CAST({c} AS VARCHAR)) AS v, count(*) AS n FROM {TABLE} "
            f"WHERE {c} IS NOT NULL GROUP BY 1) SELECT v, n FROM d WHERE v <> '' "
            f"AND {FORMES_A_CLE[type_]}"
        ).fetchall()
        valides = sum(int(n) for v, n in valeurs if _cle_valide(type_, str(v)))
        scores[type_] = valides / total
    return scores


def _choisir(
    scores: Mapping[str, float], mots_du_nom: set[str], identifiant_possible: bool
) -> str | None:
    """Un type est retenu au seuil `SEUIL_TYPE_SEMANTIQUE`, ou à 80 % avec un nom qui correspond.
    À égalité de score entre deux types, celui dont le nom correspond, sinon aucun. Un identifiant
    (nom, valeurs toutes distinctes, sans manquant) ne vient qu'à défaut de tout autre type."""
    seuil = config.SEUIL_TYPE_SEMANTIQUE
    retenus = {}
    for type_, score in scores.items():
        avec_nom = bool(mots_du_nom & MOTS[type_])
        if score > 0 and score >= (min(seuil, SEUIL_AVEC_NOM) if avec_nom else seuil):
            retenus[type_] = score
    if not retenus:
        return "identifiant" if identifiant_possible else None
    meilleur = max(retenus.values())
    egaux = [t for t, s in retenus.items() if abs(s - meilleur) < 1e-9]
    if len(egaux) == 1:
        return egaux[0]
    nommes = [t for t in egaux if mots_du_nom & MOTS[t]]
    return nommes[0] if len(nommes) == 1 else None


def types_semantiques(
    con: duckdb.DuckDBPyConnection,
    colonnes: Sequence[Mapping[str, Any]],
    lignes: int | None = None,
    depasse: Callable[[], bool] = _jamais,
) -> dict[str, str | None]:
    """`{colonne: type sémantique ou None}` pour les colonnes `texte` et `nombre` du profil
    (`colonnes`, déjà profilées : `manquants` et `distincts` y servent ; `lignes` est le nombre de
    lignes de la source, compté si absent). Spec 39 : détection par le nom et par les valeurs, sur
    la source entière. Une colonne que le délai a laissée de côté vaut `None`."""
    if lignes is None:
        ligne = con.execute(f"SELECT count(*) FROM {TABLE}").fetchone()
        lignes = int(ligne[0]) if ligne else 0
    types: dict[str, str | None] = {}
    for colonne in colonnes:
        nom = str(colonne["nom"])
        types[nom] = None
        if colonne.get("type") not in ("texte", "nombre") or not colonne.get("distincts"):
            continue
        if depasse():
            break
        mots_du_nom = contrats.mots(nom)
        scores = _scores(con, colonne, mots_du_nom)
        identifiant = (
            bool(mots_du_nom & MOTS["identifiant"])
            and not colonne.get("manquants")
            and colonne.get("distincts") == lignes
        )
        types[nom] = _choisir(scores, mots_du_nom, identifiant) if scores else None
    return types


# --- Alertes, lignes en double -------------------------------------------------------------------


def alertes(
    colonnes: Sequence[Mapping[str, Any]], lignes: int, depasse: Callable[[], bool] = _jamais
) -> dict[str, list[str]]:
    """`{colonne: alertes}` d'après le profil (aucune requête) : `constante` (une seule valeur
    distincte), `vide` (aucune valeur), `quasi_unique` (colonne de texte dont plus de 95 % des
    valeurs renseignées sont distinctes, hors identifiant). Lit `type_semantique` dans chaque
    colonne. Aucune valeur n'y entre."""
    resultat: dict[str, list[str]] = {str(c["nom"]): [] for c in colonnes}
    if depasse():
        return resultat
    for c in colonnes:
        distincts = c.get("distincts") or 0
        renseignees = lignes - (c.get("manquants") or 0)
        liste = resultat[str(c["nom"])]
        if renseignees <= 0 or distincts == 0:
            liste.append("vide")
        elif distincts == 1:
            liste.append("constante")
        elif (
            c.get("type") == "texte"
            and c.get("type_semantique") != "identifiant"
            and distincts / renseignees > SEUIL_QUASI_UNIQUE
        ):
            liste.append("quasi_unique")
    return resultat


def lignes_en_double(
    con: duckdb.DuckDBPyConnection,
    colonnes: Sequence[Mapping[str, Any]],
    depasse: Callable[[], bool] = _jamais,
) -> int:
    """Nombre de lignes identiques à une autre (une paire compte pour 2), sur toutes les colonnes."""
    if depasse() or not colonnes:
        return 0
    noms = ", ".join(_guillemets(str(c["nom"])) for c in colonnes)
    ligne = con.execute(
        f"SELECT coalesce(sum(n), 0) FROM (SELECT count(*) AS n FROM {TABLE} GROUP BY {noms} "
        "HAVING count(*) > 1)"
    ).fetchone()
    return int(ligne[0]) if ligne else 0


# --- Dépendances entre colonnes ------------------------------------------------------------------


def dependances(
    con: duckdb.DuckDBPyConnection,
    colonnes: Sequence[Mapping[str, Any]],
    roles: Mapping[str, str],
    lignes: int,
    depasse: Callable[[], bool] = _jamais,
) -> list[dict[str, str]]:
    """`[{de, vers}]` : `a` détermine `b` quand aucune valeur de `a` n'a plus d'une valeur de `b`,
    que `b` a moins de valeurs distinctes que `a` et que `a` n'est pas une clé à elle seule.
    Paires parmi les colonnes dont le rôle (`roles`, des noms qui ne sont pas sensibles) est
    dimension ou identifiant, de 2 à 1000 valeurs distinctes, 15 au plus (les moins riches).
    Une chaîne est rendue par ses maillons directs."""
    candidates = [
        c
        for c in colonnes
        if roles.get(str(c["nom"])) in ROLES_DEPENDANCES
        and MIN_DISTINCTS_DEPENDANCE <= (c.get("distincts") or 0) <= MAX_DISTINCTS_DEPENDANCE
    ]
    candidates = sorted(candidates, key=lambda c: c["distincts"])[:MAX_COLONNES_DEPENDANCES]
    liens: list[tuple[str, str]] = []
    for a in candidates:
        if a["distincts"] == lignes:  # une clé détermine tout : aucun constat utile
            continue
        cibles = [b for b in candidates if b["distincts"] < a["distincts"]]
        if not cibles:
            continue
        if depasse():
            break
        agregats = ", ".join(f"max(n{i})" for i in range(len(cibles)))
        comptes = ", ".join(
            f"count(DISTINCT {_guillemets(str(b['nom']))}) AS n{i}" for i, b in enumerate(cibles)
        )
        ligne = con.execute(
            f"SELECT {agregats} FROM (SELECT {comptes} FROM {TABLE} "
            f"WHERE {_guillemets(str(a['nom']))} IS NOT NULL GROUP BY {_guillemets(str(a['nom']))})"
        ).fetchone()
        for i, b in enumerate(cibles):
            if ligne and ligne[i] is not None and ligne[i] <= 1:
                liens.append((str(a["nom"]), str(b["nom"])))
    existants = set(liens)
    directs = [
        (de, vers)
        for de, vers in liens
        if not any((de, m) in existants and (m, vers) in existants for m in {v for _, v in liens})
    ]
    return [{"de": de, "vers": vers} for de, vers in directs]


# --- Colonnes dérivées ---------------------------------------------------------------------------


def _verifier(
    con: duckdb.DuckDBPyConnection,
    noms: Sequence[str],
    c: int,
    candidats: Sequence[tuple[str, int, int]],
    limite: int | None,
) -> list[bool | None]:
    """Pour chaque candidate `(opération, a, b)`, vrai si `c = a op b` à la tolérance relative sur
    toutes les lignes sans manquant parmi les `limite` premières (toutes si `None`), `None` s'il
    n'y a aucune ligne sans manquant."""
    casts = ", ".join(f"CAST({_guillemets(nom)} AS DOUBLE) AS x{i}" for i, nom in enumerate(noms))
    source = f"SELECT {casts} FROM {TABLE}" + (f" LIMIT {limite}" if limite else "")
    agregats = []
    for operation, a, b in candidats:
        valeur = f"(x{a} {operation} x{b})"
        ecart = f"abs(x{c} - {valeur}) <= {TOLERANCE_DERIVEE} * greatest(abs(x{c}), abs{valeur})"
        presentes = f"x{c} IS NOT NULL AND x{a} IS NOT NULL AND x{b} IS NOT NULL"
        agregats.append(f"bool_and({ecart}) FILTER (WHERE {presentes})")
    ligne = con.execute(f"WITH s AS ({source}) SELECT {', '.join(agregats)} FROM s").fetchone()
    return list(ligne or [None] * len(candidats))


def derivees(
    con: duckdb.DuckDBPyConnection,
    colonnes: Sequence[Mapping[str, Any]],
    depasse: Callable[[], bool] = _jamais,
) -> list[dict[str, str]]:
    """`[{colonne, formule}]` : `c = a * b`, `a + b` ou `a - b` à 0,01 près en valeur relative sur
    toutes les lignes sans manquant, pour deux autres colonnes `nombre` (les 12 premières du
    fichier, hors constantes ; l'appelant écarte les colonnes sensibles). Une colonne qui sert
    d'opérande à une formule qui dépend d'elle n'est pas dérivée : `ttc = ht + tva` ne fait pas
    de `ht` une dérivée de `ttc`. Les candidates se trient sur les 1000 premières lignes, puis
    se vérifient sur la source entière."""
    nombres = [c for c in colonnes if c.get("type") == "nombre" and (c.get("distincts") or 0) >= 2]
    noms = [str(c["nom"]) for c in nombres[:MAX_COLONNES_DERIVEES]]
    if len(noms) < 3:
        return []
    formules: dict[int, tuple[str, int, int]] = {}

    def depend_de(i: int) -> set[int]:
        """Colonnes dont la valeur de `i` découle, directement ou non."""
        if i not in formules:
            return set()
        _, a, b = formules[i]
        return {a, b} | depend_de(a) | depend_de(b)

    for c in reversed(range(len(noms))):
        if depasse():
            break
        autres = [i for i in range(len(noms)) if i != c]
        candidats = (
            [("*", a, b) for a, b in itertools.combinations(autres, 2)]
            + [("+", a, b) for a, b in itertools.combinations(autres, 2)]
            + [("-", a, b) for a, b in itertools.permutations(autres, 2)]
        )
        tri = _verifier(con, noms, c, candidats, LIGNES_TRI_DERIVEES)
        restantes = [cand for cand, ok in zip(candidats, tri, strict=True) if ok is not False]
        if not restantes:
            continue
        verifiees = _verifier(con, noms, c, restantes, None)
        for cand, ok in zip(restantes, verifiees, strict=True):
            _, a, b = cand
            if ok is True and c not in depend_de(a) | depend_de(b):
                formules[c] = cand
                break
    return [
        {"colonne": noms[c], "formule": f"{noms[c]} = {noms[a]} {operation} {noms[b]}"}
        for c, (operation, a, b) in sorted(formules.items())
    ]
