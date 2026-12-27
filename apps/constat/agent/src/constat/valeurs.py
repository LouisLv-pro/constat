"""Spec 24 : liaison aux valeurs. L'index des valeurs d'une source, la forme normalisée, et ce
que le code reconnaît d'une demande ou d'une requête dans cet index.

- `sources/<table>.valeurs.json` : `{"colonnes": {"<colonne>": {"complet": bool, "valeurs":
  [[valeur, lignes], ...]}}}`, une entrée par colonne de type `texte`, de la valeur la plus
  fréquente à la moins fréquente. Écrit au dépôt (étape 4), retiré avec la source. Il ne quitte
  pas le poste et n'est jamais envoyé en entier au modèle.
- Une colonne sensible y est gardée (ses valeurs sont déjà dans le CSV du projet) : c'est chaque
  lecture (`lire_index`) qui l'ignore, d'après le contrat du moment.
- `forme` est la seule forme normalisée du lot 3 : valeurs, termes, demandes, libellés.
"""

import contextlib
import itertools
import json
import re
import unicodedata
from collections.abc import Iterator, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from constat import config, contrats
from constat.projets import (
    RE_TABLE,
    ErreurProjet,
    ecrire,
    lire_json,
    profils_des_sources,
    projet_existant,
    sources_archivees,
    sous,
)

# Une valeur plus longue n'est pas indexée, et l'index de sa colonne est alors incomplet.
LONGUEUR_MAX_VALEUR = 80
# Coupe d'une valeur rendue au modèle (queue du tour, refus, liste complète de la tête).
LONGUEUR_VALEUR = 40
LONGUEUR_NOM = 60  # nom de colonne rendu, comme dans la tête (`middleware.LONGUEUR_NOM`)
MOTS_PAR_GROUPE = 3
MIN_CONTIENT = 4  # caractères de la forme du groupe
MIN_MOT_VIDE = 3  # caractères d'une valeur fermée qu'un mot vide seul peut désigner
TERME_COURT = 3  # caractères : un terme aussi court se compare accents compris
PROCHES_PAR_CONSTANTE = 3
LIGNES_REFUS = 5
NATURES = ("exacte", "contient", "proche")

# Apostrophes, tirets et soulignés (un nom de colonne `montant_remise` donne « montant remise »).
# Par leur code : apostrophes typographiques (U+00B4, U+02BC, U+2018, U+2019), tirets U+2010 à
# U+2015 et signe moins (U+2212).
_TYPOGRAPHIQUES = "".join(map(chr, (0xB4, 0x2BC, 0x2018, 0x2019, *range(0x2010, 0x2016), 0x2212)))
RE_SEPARATEURS = re.compile(f"['`_{_TYPOGRAPHIQUES}-]")
RE_ESPACES = re.compile(r"\s+")
RE_MOTS = re.compile(r"[^\W_]+")
# Contrôles, plus les sauts et invisibles Unicode : U+0085, U+200B à U+200F, U+2028, U+2029.
_INVISIBLES = "".join(map(chr, (0x85, *range(0x200B, 0x2010), 0x2028, 0x2029)))
RE_CONTROLE = re.compile(f"[\\x00-\\x1f\\x7f{_INVISIBLES}]+")

# Mots vides (forme normalisée) : un groupe fait seulement de ces mots n'est pas cherché.
# « ca » (ça) n'y est pas : c'est aussi la forme du terme « CA ».
MOTS_VIDES = frozenset(
    [
        "a",
        "au",
        "aux",
        "avec",
        "ce",
        "ces",
        "cet",
        "cette",
        "chez",
        "d",
        "dans",
        "de",
        "des",
        "du",
        "elle",
        "elles",
        "en",
        "entre",
        "est",
        "et",
        "il",
        "ils",
        "je",
        "l",
        "la",
        "le",
        "les",
        "leur",
        "leurs",
        "lui",
        "ma",
        "mais",
        "me",
        "mes",
        "moi",
        "mon",
        "ne",
        "nos",
        "notre",
        "nous",
        "on",
        "ou",
        "par",
        "pas",
        "plus",
        "pour",
        "qu",
        "que",
        "quel",
        "quelle",
        "quelles",
        "quels",
        "qui",
        "quoi",
        "sa",
        "sans",
        "se",
        "ses",
        "si",
        "son",
        "sont",
        "sous",
        "sur",
        "ta",
        "te",
        "tes",
        "toi",
        "ton",
        "tu",
        "un",
        "une",
        "vers",
        "vos",
        "votre",
        "vous",
        "y",
    ]
)


def forme(texte: object) -> str:
    """Minuscules, accents retirés, apostrophes, tirets et soulignés remplacés par une espace,
    espaces réduites : « Saint-Étienne » et « saint etienne » donnent « saint etienne »."""
    return RE_ESPACES.sub(" ", RE_SEPARATEURS.sub(" ", contrats.normaliser(texte))).strip()


def _mots(texte: str) -> list[str]:
    return RE_MOTS.findall(texte)


def _cle(texte: object) -> str:
    """Les mots de la forme, joints par une espace : la ponctuation restante ne compte pas pour
    comparer une valeur à un groupe de mots (« St. Malo » et « st malo »)."""
    return " ".join(_mots(forme(texte)))


# --- Index ---------------------------------------------------------------------------------------


def _guillemets(nom: str) -> str:
    return '"' + nom.replace('"', '""') + '"'


def _lignes(curseur: duckdb.DuckDBPyConnection) -> Iterator[tuple[Any, ...]]:
    while lot := curseur.fetchmany(1000):
        yield from lot


def indexer(con: duckdb.DuckDBPyConnection, table: str, colonnes: Sequence[str]) -> dict:
    """L'index des `colonnes` (de type `texte`) de `table`, déjà chargée dans `con` (étape 4 du
    dépôt). Valeurs non vides, de la plus fréquente à la moins fréquente (puis par ordre
    alphabétique), `MAX_VALEURS_INDEXEES` au plus. `complet` est faux si des valeurs ont été
    laissées de côté : au-delà du plafond, ou plus longues que `LONGUEUR_MAX_VALEUR`."""
    index: dict[str, dict] = {}
    for nom in colonnes:
        curseur = con.execute(
            f"SELECT v, count(*) AS n FROM (SELECT CAST({_guillemets(nom)} AS VARCHAR) AS v "
            f"FROM {_guillemets(table)}) WHERE v IS NOT NULL AND trim(v) <> '' "
            "GROUP BY v ORDER BY n DESC, v"
        )
        valeurs: list[list[Any]] = []
        complet = True
        for valeur, n in _lignes(curseur):
            if len(valeur) > LONGUEUR_MAX_VALEUR:
                complet = False
            elif len(valeurs) >= config.MAX_VALEURS_INDEXEES:
                complet = False
                break
            else:
                valeurs.append([valeur, int(n)])
        index[nom] = {"complet": complet, "valeurs": valeurs}
    return {"colonnes": index}


def chemin_index(dossier: Path, table: str) -> Path:
    return sous(dossier, "sources", f"{table}.valeurs.json")


def ecrire_index(dossier: Path, table: str, index: dict) -> None:
    """JSON compact : une paire `[valeur, lignes]` par ligne indentée triplerait la taille."""
    contenu = json.dumps(index, ensure_ascii=False, separators=(",", ":"))
    ecrire(chemin_index(dossier, table), contenu.encode("utf-8"))


def lire_index(dossier: Path, table: str) -> dict:
    """L'index de `table`, sans les colonnes sensibles du contrat du moment. Absent ou
    illisible (source déposée avant la spec 24) : un index vide."""
    vide: dict = {"colonnes": {}}
    if not isinstance(table, str) or not RE_TABLE.fullmatch(table):
        return vide
    chemin = chemin_index(dossier, table)
    try:
        index = lire_json(chemin) if chemin.is_file() else None
        colonnes = index.get("colonnes") if isinstance(index, dict) else None
        if not isinstance(colonnes, dict):
            return vide
        sensibles = set(contrats.colonnes_sensibles(dossier, table))
    except (OSError, ValueError, ErreurProjet):
        return vide
    lues: dict[str, dict] = {}
    for nom, entree in colonnes.items():
        if nom in sensibles or not isinstance(entree, dict):
            continue
        paires = entree.get("valeurs")
        lues[nom] = {
            "complet": entree.get("complet") is True,
            "valeurs": [
                [p[0], p[1]]
                for p in (paires if isinstance(paires, list) else [])
                if isinstance(p, list)
                and len(p) == 2
                and isinstance(p[0], str)
                and isinstance(p[1], int)
            ],
        }
    return {"colonnes": lues}


def liste_fermee(index: dict, colonne: str) -> list[str] | None:
    """Toutes les valeurs de `colonne` si son index est complet et en compte de 1 à
    `MAX_VALEURS_FERMEES` ; sinon `None`. (Le rôle et la sensibilité se jugent ailleurs.)"""
    entree = (index.get("colonnes") or {}).get(colonne)
    if not isinstance(entree, dict) or entree.get("complet") is not True:
        return None
    valeurs = [v for v, _ in entree.get("valeurs") or []]
    return valeurs if 0 < len(valeurs) <= config.MAX_VALEURS_FERMEES else None


@dataclass(frozen=True)
class _Valeur:
    table: str
    colonne: str
    valeur: str
    lignes: int
    forme: str  # les mots de la forme, joints par une espace (« Lyon (69) » : « lyon 69 »)
    mots: str  # la même, encadrée d'espaces, pour « contient »
    lettres: frozenset[str]  # caractères de la forme, filtre rapide de « proche »
    fermee: bool  # colonne à liste complète (index complet, `MAX_VALEURS_FERMEES` au plus)


class _Recherche:
    """Les valeurs indexées, rangées pour ne pas tout parcourir à chaque groupe : par forme
    (« exacte »), par mot (« contient ») et par longueur de forme (« proche »)."""

    def __init__(self, toutes: Sequence[_Valeur]) -> None:
        self.toutes = toutes
        self.par_forme: dict[str, list[_Valeur]] = {}
        self.par_mot: dict[str, list[_Valeur]] = {}
        self.par_longueur: dict[int, list[_Valeur]] = {}
        for v in toutes:
            self.par_forme.setdefault(v.forme, []).append(v)
            self.par_longueur.setdefault(len(v.forme), []).append(v)
            for mot in set(v.mots.split()):
                self.par_mot.setdefault(mot, []).append(v)

    def exactes(self, f: str) -> list[_Valeur]:
        return self.par_forme.get(f, [])

    def contenant(self, f: str) -> list[_Valeur]:
        """Les valeurs dont `f` est un mot entier ou une suite de mots entiers."""
        premier = f.split(" ", 1)[0]
        return [v for v in self.par_mot.get(premier, []) if f" {f} " in v.mots]

    def proches(self, f: str) -> list[_Valeur]:
        """Les valeurs à distance d'édition permise de `f` (sa forme exceptée)."""
        borne = _distance_permise(len(f))
        if borne == 0:
            return []
        lettres = frozenset(f)
        # Filtre avant la distance : chaque caractère présent d'un seul côté coûte une édition.
        return [
            v
            for n in range(len(f) - borne, len(f) + borne + 1)
            for v in self.par_longueur.get(n, [])
            if len(lettres - v.lettres) <= borne
            and len(v.lettres - lettres) <= borne
            and v.forme != f
            and _distance(f, v.forme, borne) <= borne
        ]


def _valeurs(dossier: Path, tables: Sequence[str] | None) -> _Recherche:
    """Les valeurs indexées des colonnes non sensibles de `tables` (toutes si `None`)."""
    noms = sorted(profils_des_sources(dossier)) if tables is None else sorted(set(tables))
    trouvees: list[_Valeur] = []
    for table in noms:
        for colonne, entree in lire_index(dossier, table)["colonnes"].items():
            fermee = liste_fermee({"colonnes": {colonne: entree}}, colonne) is not None
            for valeur, lignes in entree["valeurs"]:
                f = _cle(valeur)
                trouvees.append(
                    _Valeur(table, colonne, valeur, lignes, f, f" {f} ", frozenset(f), fermee)
                )
    return _Recherche(trouvees)


# --- Proximité ----------------------------------------------------------------------------------


def _distance_permise(longueur: int) -> int:
    """Distance d'édition permise pour « proche » : 1 de 5 à 8 caractères, 2 au-delà."""
    if longueur < 5:
        return 0
    return 1 if longueur <= 8 else 2


def _distance(a: str, b: str, borne: int) -> int:
    """Distance de Levenshtein entre `a` et `b`, ou `borne + 1` dès qu'elle la dépasse."""
    if abs(len(a) - len(b)) > borne:
        return borne + 1
    precedente = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        courante = [i]
        for j, cb in enumerate(b, 1):
            courante.append(
                min(precedente[j] + 1, courante[j - 1] + 1, precedente[j - 1] + (ca != cb))
            )
        if min(courante) > borne:
            return borne + 1
        precedente = courante
    return precedente[-1]


# --- Reconnu dans la demande --------------------------------------------------------------------


def mots_lus(demande: object) -> list[tuple[str, str]]:
    """`(mot tel qu'écrit, forme)` des `MAX_MOTS_DEMANDE` premiers mots de la demande : le coût
    de la reconnaissance ne dépend pas de la longueur d'une demande collée."""
    texte = unicodedata.normalize("NFC", str(demande or ""))
    lus = itertools.islice(RE_MOTS.finditer(texte), config.MAX_MOTS_DEMANDE)
    mots = [(m[0], forme(m[0])) for m in lus]
    return [(m, f) for m, f in mots if f]


def groupes(demande: object) -> list[tuple[int, int, str, str]]:
    """Groupes de 1 à 3 mots consécutifs parmi les mots lus (`mots_lus`), les plus longs
    d'abord : `(début, fin, texte, forme)`, `texte` étant les mots tels qu'écrits, joints par
    une espace. Écartés : les groupes faits seulement de chiffres ou seulement de mots vides."""
    mots = mots_lus(demande)
    trouves: list[tuple[int, int, str, str]] = []
    for taille in range(MOTS_PAR_GROUPE, 0, -1):
        for debut in range(len(mots) - taille + 1):
            partie = mots[debut : debut + taille]
            if all(f.isdigit() for _, f in partie) or all(f in MOTS_VIDES for _, f in partie):
                continue
            texte = " ".join(m for m, _ in partie)
            trouves.append((debut, debut + taille, texte, " ".join(f for _, f in partie)))
    return trouves


def reconnaitre(racine: Path, projet: str, demande: object) -> list[dict]:
    """Les valeurs de l'index que la demande cite (spec 24) : `{groupe, nature, valeur, table,
    colonne}`, au plus `MAX_VALEURS_RECONNUES`, les exactes, puis « contient », puis « proche » ;
    à rang égal la plus fréquente, puis table et colonne par ordre alphabétique. Une valeur ne
    donne qu'une ligne par colonne (celle du meilleur groupe)."""
    try:
        dossier = projet_existant(racine, projet)
    except (ErreurProjet, OSError):
        return []
    # Spec 71 : jamais une valeur d'une source archivée (elle n'est plus proposée au modèle).
    archivees = sources_archivees(dossier)
    valeurs = _valeurs(dossier, [t for t in profils_des_sources(dossier) if t not in archivees])
    if not valeurs.toutes:
        return []
    exactes_vues: list[tuple[int, int]] = []
    meilleures: dict[tuple[str, str, str], tuple[tuple[int, int], str, _Valeur]] = {}

    def garder(rang: int, taille: int, texte: str, v: _Valeur) -> None:
        cle = (v.table, v.colonne, v.valeur)
        if cle not in meilleures or (rang, -taille) < meilleures[cle][0]:
            meilleures[cle] = ((rang, -taille), texte, v)

    # Un mot vide seul n'est cherché que comme valeur entière, d'au moins 3 caractères, d'une
    # colonne à liste complète (« région est » : la région « Est » ; jamais « de » ni « a »).
    vides = [(i, i + 1, m, f) for i, (m, f) in enumerate(mots_lus(demande)) if f in MOTS_VIDES]
    for debut, fin, texte, f in [*groupes(demande), *vides]:
        if any(d <= debut and fin <= e for d, e in exactes_vues):
            continue  # couvert par un groupe plus long qui a trouvé une valeur exacte
        if f in MOTS_VIDES:
            for v in valeurs.exactes(f):
                if v.fermee and len(v.forme) >= MIN_MOT_VIDE:
                    garder(0, 1, texte, v)
            continue
        exactes = valeurs.exactes(f)
        for v in exactes:
            garder(0, fin - debut, texte, v)
        if exactes:
            exactes_vues.append((debut, fin))
            continue
        for v in valeurs.contenant(f) if len(f) >= MIN_CONTIENT else []:
            garder(1, fin - debut, texte, v)
        for v in valeurs.proches(f):
            garder(2, fin - debut, texte, v)
    rangees = sorted(
        meilleures.values(),
        key=lambda e: (e[0][0], -e[2].lignes, e[2].table, e[2].colonne, e[2].valeur),
    )
    return [
        {
            "groupe": texte,
            "nature": NATURES[rang],
            "valeur": v.valeur,
            "table": v.table,
            "colonne": v.colonne,
        }
        for (rang, _), texte, v in rangees[: config.MAX_VALEURS_RECONNUES]
    ]


def terme_cite(nom: object, mots: Sequence[tuple[str, str]]) -> str | None:
    """Le texte des mots lus (`mots_lus`) qui citent `nom`, terme ou synonyme du glossaire, ou
    `None`. Sans borne de trois mots : un terme long est cherché en entier. Un nom de
    `TERME_COURT` caractères au plus se compare accents compris, casse ignorée : « ça » ne cite
    pas « CA », « ca » le cite."""
    if not isinstance(nom, str):
        return None
    cherches = _mots(forme(nom))
    court = len(nom.strip()) <= TERME_COURT
    exacts = _mots(unicodedata.normalize("NFC", nom).lower())
    for i in range(len(mots) - len(cherches) + 1 if cherches else 0):
        partie = mots[i : i + len(cherches)]
        if [f for _, f in partie] != cherches:
            continue
        if court and [m.lower() for m, _ in partie] != exacts:
            continue
        return " ".join(m for m, _ in partie)
    return None


def _court(texte: object, limite: int = LONGUEUR_VALEUR) -> str:
    """Une donnée rendue au modèle : sur une ligne, coupée à `limite` caractères."""
    return RE_CONTROLE.sub(" ", str(texte))[:limite]


def _ou(table: str, colonne: str) -> str:
    """`table.colonne`, le nom de colonne (en-tête d'un fichier déposé) borné comme dans la tête."""
    return f"{table}.{_court(colonne, LONGUEUR_NOM)}"


def lignes_reconnues(entrees: Sequence[dict]) -> list[str]:
    """Le rendu de la spec 24 (les chevrons sont neutralisés par le contexte, `middleware`)."""
    lignes = []
    for e in entrees:
        groupe, valeur = _court(e["groupe"]), _court(e["valeur"])
        ou = _ou(e["table"], e["colonne"])
        if e["nature"] == "exacte":
            lignes.append(f'- "{groupe}" : valeur "{valeur}" de {ou}')
        elif e["nature"] == "contient":
            lignes.append(f'- "{groupe}" : dans "{valeur}" ({ou})')
        else:
            lignes.append(f'- "{groupe}" : proche de "{valeur}" ({ou})')
    return lignes


Colonne = tuple[str, str]  # (table, colonne)


def colonnes_a_detailler(
    par_nom: Sequence[Colonne],
    par_valeur: Sequence[Colonne],
    par_terme: Sequence[Colonne],
    relations: Sequence[tuple[Colonne, Colonne]],
    completes: AbstractSet[Colonne],
    maximum: int,
) -> list[Colonne]:
    """Spec 36 : les colonnes dont la queue redonne la ligne complète, tête réduite. Dans
    l'ordre : reconnues par le nom (ou le libellé), par une valeur, par un terme ou une
    métrique, puis les deux colonnes de chaque relation confirmée (`relations`) dont les deux
    tables sont touchées par les trois premières listes. Sans doublon, sans les colonnes déjà
    complètes dans la tête (`completes`), `maximum` au plus. Rien n'est lu : une règle fixe."""
    touchees = {table for table, _ in [*par_nom, *par_valeur, *par_terme]}
    jointes = [
        colonne
        for de, vers in relations
        if de[0] in touchees and vers[0] in touchees
        for colonne in (de, vers)
    ]
    choisies: list[Colonne] = []
    for colonne in [*par_nom, *par_valeur, *par_terme, *jointes]:
        if len(choisies) >= maximum:
            break
        if colonne not in completes and colonne not in choisies:
            choisies.append(colonne)
    return choisies


# --- Refus d'un résultat vide -------------------------------------------------------------------


def _proches(
    valeurs: _Recherche, constante: str, exclues: AbstractSet[str] = frozenset()
) -> list[dict]:
    f = _cle(constante)
    if not f or any(v.valeur == constante for v in valeurs.exactes(f)):
        return []  # égale (strictement) à une valeur indexée : pas en cause
    trouvees = [v for v in (*valeurs.exactes(f), *valeurs.proches(f)) if v.valeur not in exclues]
    trouvees.sort(key=lambda v: (v.forme != f, -v.lignes, v.table, v.colonne, v.valeur))
    return [
        {"constante": constante, "valeur": v.valeur, "table": v.table, "colonne": v.colonne}
        for v in trouvees[:PROCHES_PAR_CONSTANTE]
    ]


def proches(racine: Path, projet: str, tables: Sequence[str], constante: str) -> list[dict]:
    """Les valeurs des `tables` proches de `constante` (même forme, ou « proche »), 3 au plus,
    même forme d'abord puis la plus fréquente ; aucune si `constante` est une valeur indexée."""
    try:
        dossier = projet_existant(racine, projet)
    except (ErreurProjet, OSError):
        return []
    return _proches(_valeurs(dossier, tables), constante)


def lignes_proches(
    racine: Path,
    projet: str,
    tables: Sequence[str],
    constantes: Sequence[str],
    exclues: AbstractSet[str] = frozenset(),
) -> list[str]:
    """Les lignes du refus d'un résultat vide : « "c" absent de t.c ; proche : "v" », une par
    constante et colonne, `LIGNES_REFUS` au plus. `exclues` : valeurs jamais proposées (celles
    des colonnes sensibles, recopiées dans une colonne qui ne l'est pas, spec 08)."""
    with contextlib.suppress(ErreurProjet, OSError):
        valeurs = _valeurs(projet_existant(racine, projet), tables)
        lignes: list[str] = []
        for constante in dict.fromkeys(constantes):
            par_colonne: dict[str, list[str]] = {}
            for p in _proches(valeurs, constante, exclues):
                par_colonne.setdefault(_ou(p["table"], p["colonne"]), []).append(p["valeur"])
            for ou, trouvees in par_colonne.items():
                cites = ", ".join(f'"{_court(v)}"' for v in trouvees)
                lignes.append(f'"{_court(constante)}" absent de {ou} ; proche : {cites}')
        return lignes[:LIGNES_REFUS]
    return []
