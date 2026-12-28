"""Tableaux de bord (spec 112, décision 0037) : une définition sans aucun résultat, recalculée et
filtrée à chaque lecture.

`tableaux-de-bord/<id>/v<N>.json` porte les onglets, les vignettes (requête, forme demandée, rôle) et les
filtres. Un fichier par version, écrit d'un bloc, jamais réécrit ; l'état de la ligne (titre choisi par
l'utilisateur, épingle, archive, ordre) est dans `lignes.json`, comme celui d'un support.

La forme se choisit à la lecture, sur les données du moment ; la place vient du rôle, fixé à la création :
une page ne se réorganise pas quand un filtre change une forme. Un problème ne touche que sa vignette ou
son filtre. La définition garde des textes et du SQL en clair : tout ce qui sort d'ici passe par le
masquage du contrat du moment.
"""

import hashlib
import json
import re
import threading
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import duckdb
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from constat import (
    config,
    contrats,
    decisions,
    journal,
    periodes,
    portee,
    projets,
    qualite,
    relations,
    rendu,
    requetes,
    supports,
    trames,
)
from constat.projets import RE_PROJET, ErreurProjet, lire_json, projet_existant, sous
from constat.requetes import Condition
from constat.resultat import Resultat, sans_chemins

DOSSIER = "tableaux-de-bord"
SECTION = "tableaux_de_bord"  # dans `lignes.json`
RE_VERSION = re.compile(r"v([1-9]\d*)\.json")
MAX_TITRE = projets.MAX_TITRE_SUPPORT
MAX_PISTES = 6  # colonnes nommées dans une demande de correction
MOIS_DES_PERIODES = {"dernier_mois": 1, "3_mois": 3, "12_mois": 12}
PERIODES = ("tout", *MOIS_DES_PERIODES, "annee")
ILLISIBLE = (
    "Ce tableau de bord est illisible. Rétablis une version précédente, ou redemande-le dans la "
    "conversation."
)
SENSIBLE_ILLISIBLE = "une source qui porte une colonne sensible ne se lit pas"
RELANCE = "Relance la requête avec interroger, puis rappelle composer_tableau_de_bord."
RELIS = "Appelle relire, puis rappelle composer_tableau_de_bord."  # spec 115
_VERROU = threading.Lock()  # le numéro d'une version et son écriture, d'un seul tenant


# --- Définition écrite ----------------------------------------------------------------------------


class _Modele(BaseModel):
    model_config = ConfigDict(frozen=True)


class Source(_Modele):
    """Une source telle que la requête d'une vignette l'a connue : pour nommer la colonne qui a changé,
    et pour masquer une valeur sensible que la source n'a plus (spec 110)."""

    empreinte: str
    colonnes: dict[str, str]  # {nom: type}


class Vignette(_Modele):
    id: str
    titre: str
    sql: str
    description: str
    entete: list[str]
    sources: dict[str, Source]
    role: str
    forme: str | None = None  # celle demandée, jamais celle dessinée
    mesures: list[str] = []
    hors_filtres: list[str] = []  # ids de filtres
    decomposition: bool = False  # tirée d'une analyse `pourquoi-…`, que le moteur dessine à part
    jev: bool = False  # `forme` vient de Jev, personne ne l'a demandée : la remplacer ne se dit pas


class Onglet(_Modele):
    id: str
    titre: str
    grille: str
    vignettes: list[Vignette] = Field(min_length=1)


class Filtre(_Modele):
    id: str
    libelle: str
    genre: Literal["valeurs", "periode"]
    colonnes: list[str] = Field(min_length=1)  # `table.colonne`
    depart: Literal["tout", "dernier_mois", "3_mois", "12_mois", "annee"] = "tout"


class Definition(_Modele):
    titre: str
    origine: Literal["agent", "retablie", "grille"]
    cree_le: str
    cle: str  # empreinte de l'appel qui l'a écrite, vide pour un geste
    compteurs: dict[str, int]  # dernier numéro donné par préfixe d'id (`v`, `o`, `f`)
    onglets: list[Onglet] = Field(min_length=1)
    filtres: list[Filtre]

    @property
    def vignettes(self) -> list[Vignette]:
        return [v for o in self.onglets for v in o.vignettes]


# --- Demande de l'outil ---------------------------------------------------------------------------


class _Demandee(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VignetteDemandee(_Demandee):
    vignette: str | None = None
    analyse: str | None = None
    titre: str | None = None
    forme: str | None = None
    mesures: list[str] | None = None
    hors_filtres: list[str] | None = None


class OngletDemande(_Demandee):
    titre: str
    grille: str | None = None
    vignettes: list[VignetteDemandee] = Field(min_length=1, max_length=config.MAX_VIGNETTES)


class FiltreDemande(_Demandee):
    libelle: str
    colonnes: list[str] = Field(min_length=1)
    defaut: str | None = None


class Demande(_Demandee):
    """Les arguments de `composer_tableau_de_bord`. À la modification, la structure entière : une vignette
    ou un onglet qui n'y est pas est retiré. Sans `filtres`, ceux en place restent."""

    titre: str
    onglets: list[OngletDemande] = Field(min_length=1, max_length=config.MAX_ONGLETS)
    filtres: list[FiltreDemande] | None = Field(default=None, max_length=config.MAX_FILTRES)
    tableau: str | None = None


# --- Fichiers -------------------------------------------------------------------------------------


def _versions(chemin: Path) -> dict[int, Path]:
    if not chemin.is_dir():
        return {}
    return {
        int(trouve[1]): fichier
        for fichier in chemin.iterdir()
        if (trouve := RE_VERSION.fullmatch(fichier.name))
    }


def _lue(fichier: Path) -> Definition:
    try:
        return Definition.model_validate_json(fichier.read_bytes())
    except (OSError, ValueError):  # `ValidationError` compris
        raise ErreurProjet(ILLISIBLE) from None


def _lisibles(versions: Mapping[int, Path]) -> dict[int, Definition]:
    """Les versions qui se lisent, de la première à la dernière."""
    lues: dict[int, Definition] = {}
    for numero in sorted(versions):
        try:
            lues[numero] = _lue(versions[numero])
        except ErreurProjet:
            continue
    return lues


def _chemin(dossier: Path, tableau: object) -> tuple[Path, dict[int, Path]]:
    if not isinstance(tableau, str) or not RE_PROJET.fullmatch(tableau):
        raise ErreurProjet("Identifiant de tableau de bord invalide.")
    chemin = sous(dossier, DOSSIER, tableau)
    versions = _versions(chemin)
    if not versions:
        raise ErreurProjet(f"Tableau de bord inconnu : {tableau}.")
    return chemin, versions


def _ouvrir(dossier: Path, tableau: object, version: object = None) -> tuple[int, Definition]:
    """Le numéro et la définition de `version`, la dernière par défaut."""
    _, versions = _chemin(dossier, tableau)
    numero = max(versions) if version is None else version
    if not isinstance(numero, int) or isinstance(numero, bool) or numero not in versions:
        raise ErreurProjet("Version introuvable : ce tableau de bord n'en a pas de ce numéro.")
    return numero, _lue(versions[numero])


def _ecrire(chemin: Path, definition: Definition) -> int:
    """Écrit `definition` sous le numéro suivant et le rend. Aucune version n'est jamais réécrite."""
    with _VERROU:
        numero = max(_versions(chemin), default=0) + 1
        projets.ecrire_json(chemin / f"v{numero}.json", definition.model_dump(mode="json"))
    return numero


def _maintenant() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _titre_choisi(dossier: Path, tableau: str) -> str | None:
    """Le titre que l'utilisateur a donné dans la barre : il l'emporte sur celui de la définition."""
    return projets.lire_lignes(dossier)[SECTION].get(tableau, {}).get("titre")


class _Numeros:
    """Les ids neufs d'une version. Un numéro qui a servi dans ce tableau ne revient jamais : sinon
    l'interface, qui garde les choix par id, donnerait à un nouveau filtre celui de l'ancien."""

    def __init__(self, versions: Collection[Definition]) -> None:
        self.compteurs = {
            prefixe: max((d.compteurs.get(prefixe, 0) for d in versions), default=0)
            for prefixe in "vof"
        }

    def neuf(self, prefixe: str) -> str:
        self.compteurs[prefixe] += 1
        return f"{prefixe}{self.compteurs[prefixe]}"


# --- Masquage et sources du moment ----------------------------------------------------------------


def _cle(v: Vignette) -> str:
    """L'id sous lequel le masquage et le moteur de rendu connaissent la vignette : le moteur reconnaît
    une décomposition au préfixe de son analyse."""
    return f"{rendu.PREFIXE_DECOMPOSITION}{v.id}" if v.decomposition else v.id


def _masquages(
    dossier: Path, definitions: Mapping[str, Definition | None]
) -> dict[str, requetes.Masquage]:
    """Pour chaque définition, les règles du contrat du moment, sous la `_cle` de ses vignettes. Les
    valeurs sensibles se lisent dans les sources entières : un filtre n'en écarte aucune. Celles que la
    source n'a plus se retrouvent dans les constantes des requêtes (spec 110) ; elles se retirent des
    textes de leur tableau, sans verrouiller des lignes qui viennent d'être calculées."""
    if not requetes._contrats_sensibles(dossier, projets.profils_des_sources(dossier)):
        return dict.fromkeys(definitions, requetes.Masquage(frozenset(), frozenset(), {}))
    vignettes = {
        cle: {_cle(v): v for v in definition.vignettes} if definition else {}
        for cle, definition in definitions.items()
    }
    sqls: dict[str, str | None] = {}
    copies: dict[str, requetes.Copie] = {}
    for cle, siennes in vignettes.items():
        for i, v in siennes.items():
            sqls[f"{cle}/{i}"] = v.sql
            copies[f"{cle}/{i}"] = requetes.Copie(
                requetes._csv(v.entete, []).encode("utf-8"),
                {t: s.empreinte for t, s in v.sources.items()},
                {t: s.colonnes for t, s in v.sources.items()},
            )
    moment = requetes.masquage(dossier, sqls)
    passe = requetes.masquage(dossier, sqls, copies)
    return {
        cle: replace(
            moment,
            verrouillees=frozenset(i for i in siennes if f"{cle}/{i}" in moment.verrouillees),
            choix={},
            perdues={i: p for i in siennes if (p := passe.perdues.get(f"{cle}/{i}"))},
            jugees={i: j for i in siennes if (j := passe.jugees.get(f"{cle}/{i}"))},
        )
        for cle, siennes in vignettes.items()
    }


@dataclass(frozen=True)
class _Donnees:
    """Les sources du moment, d'après leurs profils et leurs contrats."""

    profils: Mapping[str, dict]
    archivees: frozenset[str]
    colonnes: Mapping[str, Mapping[str, tuple[str, str]]]  # {table: {nom sans casse: (nom, type)}}
    sensibles: Mapping[str, frozenset[str]]  # {table: noms sans casse}

    def colonne(self, reference: str) -> tuple[str, str, str]:
        """`(table, nom, type)` de `table.colonne`, ou `ErreurProjet` si elle ne peut pas filtrer."""
        table, _, nom = reference.partition(".")
        if table not in self.profils:
            raise ErreurProjet(f"la source {table} est introuvable")
        if table in self.archivees:
            raise ErreurProjet(f"la source {table} est archivée")
        if nom.lower() not in self.colonnes[table]:
            raise ErreurProjet(f"la colonne {reference} est introuvable")
        if nom.lower() in self.sensibles[table]:
            raise ErreurProjet(f"la colonne {reference} est sensible")
        return table, *self.colonnes[table][nom.lower()]


def _donnees(dossier: Path) -> _Donnees:
    profils = projets.profils_des_sources(dossier)
    return _Donnees(
        profils,
        projets.sources_archivees(dossier),
        {
            table: {
                str(c.get("nom")).lower(): (str(c.get("nom")), str(c.get("type")))
                for c in profil.get("colonnes") or []
                if isinstance(c, dict)
            }
            for table, profil in profils.items()
        },
        {t: frozenset(c.lower() for c in contrats.colonnes_sensibles(dossier, t)) for t in profils},
    )


def _phrase(texte: str) -> str:
    return f"{texte[:1].upper()}{texte[1:]}."


def _dite(texte: str, regles: requetes.Masquage) -> str:
    """Une phrase d'ici qui cite des colonnes, masquée. Échec fermé quand les valeurs à taire sont
    inconnues : une phrase fixe, plus utile que « ••• »."""
    return _phrase(SENSIBLE_ILLISIBLE) if regles.illisible else regles.texte(texte)


# --- Lecture : filtres ----------------------------------------------------------------------------

Periode = str | tuple[date, date]


@dataclass(frozen=True)
class _FiltreLu:
    """Ce que l'interface reçoit d'un filtre, et les lignes qu'il garde : aucune condition quand il vaut
    « tout » ou qu'il est désactivé."""

    rendu: dict[str, Any]
    conditions: tuple[Condition, ...] = ()


def _choix(filtre: Filtre, brut: Any) -> Any:
    """Le choix demandé, vérifié : une liste de valeurs, une période ou deux dates. Mal formé, il est
    refusé : l'ignorer montrerait tout le réseau comme si c'était la sélection."""
    if filtre.genre == "valeurs":
        valeurs = brut.get("valeurs") if isinstance(brut, Mapping) and len(brut) == 1 else None
        if isinstance(valeurs, list) and all(isinstance(v, str) for v in valeurs):
            return list(dict.fromkeys(valeurs))
        raise ErreurProjet(f"Choix invalide pour le filtre {filtre.id} : une liste de valeurs.")
    if isinstance(brut, Mapping):
        if set(brut) == {"periode"} and brut["periode"] in PERIODES:
            return brut["periode"]
        if set(brut) == {"debut", "fin"}:
            try:
                debut, fin = (date.fromisoformat(brut[borne]) for borne in ("debut", "fin"))
            except (TypeError, ValueError):
                debut, fin = date.max, date.min
            if debut <= fin:
                return debut, fin
    raise ErreurProjet(
        f"Choix invalide pour le filtre {filtre.id} : une période ({', '.join(PERIODES)}), ou deux "
        "dates AAAA-MM-JJ dans l'ordre."
    )


def _compter(
    sources: requetes.SourcesChargees, donnees: _Donnees, filtre: Filtre
) -> tuple[Counter[str], dict[str, dict[str, list[Any]]]]:
    """Les lignes de chaque valeur, toutes tables confondues, et par colonne ce que la source écrit pour
    elle (`10` et `10.0` sont la même option). Une cellule vide n'est pas une option."""
    lignes: Counter[str] = Counter()
    brutes: dict[str, dict[str, list[Any]]] = {}
    for reference in filtre.colonnes:
        table, nom, _ = donnees.colonne(reference)
        siennes = brutes[reference] = {}
        for valeur, nombre in sources.modalites(table, nom, config.MAX_VALEURS_FILTRE + 1):
            if texte := requetes._texte_cellule(valeur):
                lignes[texte] += nombre
                siennes.setdefault(texte, []).append(valeur)
    return lignes, brutes


def _lire_valeurs(
    sources: requetes.SourcesChargees,
    donnees: _Donnees,
    filtre: Filtre,
    choisies: list[str],
    regles: requetes.Masquage,
) -> tuple[dict[str, Any], tuple[Condition, ...]]:
    if regles.illisible:  # échec fermé : on ne sait pas quelles valeurs taire
        raise ErreurProjet(SENSIBLE_ILLISIBLE)
    lignes, brutes = _compter(sources, donnees, filtre)
    if len(lignes) > config.MAX_VALEURS_FILTRE:
        colonnes = ", ".join(filtre.colonnes)
        raise ErreurProjet(f"plus de {config.MAX_VALEURS_FILTRE} valeurs dans {colonnes}")
    # Une valeur sensible ailleurs n'est pas proposée : « ••• » ne se choisit pas.
    lues = regles.masquer("", [[valeur] for valeur in lignes])
    options = [valeur for valeur, (lue,) in zip(lignes, lues, strict=True) if lue == valeur]
    nombre = donnees.colonne(filtre.colonnes[0])[2] == "nombre"
    options.sort(key=Decimal if nombre else lambda v: (contrats.normaliser(v), v))
    connues = set(options)
    valeurs = [v for v in choisies if v in connues]
    conditions: list[Condition] = []
    if valeurs:
        for reference in filtre.colonnes:
            table, nom, _ = donnees.colonne(reference)
            gardees = tuple(b for v in valeurs for b in brutes[reference].get(v, ()))
            conditions.append(Condition(table, nom, valeurs=gardees))
    return {
        "options": [{"valeur": v, "lignes": lignes[v]} for v in options],
        "valeurs": valeurs,
        "retirees": len(choisies) - len(valeurs),
    }, tuple(conditions)


def _lire_periode(
    sources: requetes.SourcesChargees,
    donnees: _Donnees,
    filtre: Filtre,
    choix: Periode,
    regles: requetes.Masquage,
) -> tuple[dict[str, Any], tuple[Condition, ...]]:
    """Les périodes se comptent depuis la dernière date des sources entières, pas de la sélection ni
    d'aujourd'hui : un fichier de novembre lu en janvier reste rempli. Avec plusieurs sources, depuis
    celle qui s'arrête la première : des objectifs écrits jusqu'en décembre feraient sinon de décembre
    un « dernier mois » sans aucune vente."""
    if regles.illisible:  # échec fermé, comme `_lire_valeurs`
        raise ErreurProjet(SENSIBLE_ILLISIBLE)
    colonnes = [donnees.colonne(reference) for reference in filtre.colonnes]
    lues = [b for table, nom, _ in colonnes if (b := sources.bornes(table, nom)) is not None]
    if not lues:
        raise ErreurProjet(f"aucune date dans {', '.join(filtre.colonnes)}")
    montrees = min(b[0] for b in lues), max(b[1] for b in lues), min(b[1] for b in lues)
    # Quel que soit le choix : un filtre désactivé par deux dates choisies dirait qu'elles sont
    # sensibles.
    if any(regles.jour_sensible(b.date()) for b in montrees):
        raise ErreurProjet(
            f"la première ou la dernière date de {', '.join(filtre.colonnes)} est une valeur sensible"
        )
    premier, dernier, commune = (b.date() for b in montrees)
    if choix == "tout":
        debut, fin, conditions = premier, dernier, ()
    else:
        if isinstance(choix, tuple):
            debut, fin = choix
            limite = fin
        else:
            debut, fin = date(commune.year, 1, 1), commune
            if choix != "annee":
                debut = periodes._ajouter_mois(commune, 1 - MOIS_DES_PERIODES[choix])
            # Le mois entier : l'objectif de novembre peut être daté du 30, la dernière vente du 17.
            limite = periodes._mois_entiers(commune, 1)[1]
        conditions = tuple(Condition(t, nom, debut=debut, fin=limite) for t, nom, _ in colonnes)
    return {
        "periode": choix if isinstance(choix, str) else None,
        "debut": debut.isoformat(),
        "fin": fin.isoformat(),
        "bornes": {"debut": premier.isoformat(), "fin": dernier.isoformat()},
    }, conditions


def _genre(type_: str) -> str:
    return "periode" if type_ == "date" else "valeurs"


def _lire_filtre(
    sources: requetes.SourcesChargees,
    donnees: _Donnees,
    filtre: Filtre,
    choix: Any,
    regles: requetes.Masquage,
) -> _FiltreLu:
    """Désactivé en entier dès qu'une de ses colonnes ne sert plus : sinon le réalisé serait filtré, et
    pas l'objectif."""
    commun = {"id": filtre.id, "libelle": regles.texte(filtre.libelle), "genre": filtre.genre}
    try:
        types = set()
        for reference in filtre.colonnes:
            table, _, type_ = donnees.colonne(reference)
            types.add(type_)
            if table not in sources.tables:
                raise ErreurProjet(f"la source {table} ne se lit pas")
            if len(types) > 1 or _genre(type_) != filtre.genre:
                raise ErreurProjet(f"la colonne {reference} a changé de type")
        if filtre.genre == "periode":
            champs, conditions = _lire_periode(sources, donnees, filtre, choix, regles)
        else:
            champs, conditions = _lire_valeurs(sources, donnees, filtre, choix, regles)
    except ErreurProjet as raison:
        champs = (
            {"periode": None, "debut": None, "fin": None, "bornes": None}
            if filtre.genre == "periode"
            else {"options": [], "valeurs": [], "retirees": 0}
        )
        dite = _dite(_phrase(str(raison)), regles)
        return _FiltreLu({**commun, "actif": False, "raison": dite, **champs})
    return _FiltreLu({**commun, "actif": True, "raison": None, **champs}, conditions)


# --- Lecture : vignettes --------------------------------------------------------------------------


def _portee(dossier: Path, donnees: _Donnees) -> tuple[list[portee.Lien], dict[str, set[str]]]:
    """Ce que `portee.suivent` doit savoir du projet : les relations confirmées, et les colonnes de
    nombres de chaque table, ses clés exceptées."""
    liens = [
        lien
        for r in relations._lire(dossier)
        if r["statut"] == "confirmee"
        for lien in ((r["de"], r["vers"]), (r["vers"], r["de"]))
        if lien[0] == r["de"] or r["cardinalite"] == "1-1"
    ]
    cles = {reference.lower() for lien in liens for reference in lien}
    mesures = {
        table: {
            nom
            for nom, (_, type_) in colonnes.items()
            if type_ == "nombre" and f"{table}.{nom}".lower() not in cles
        }
        for table, colonnes in donnees.colonnes.items()
    }
    return liens, mesures


def _mentions(
    v: Vignette,
    filtres: Iterable[_FiltreLu],
    liens: Sequence[portee.Lien],
    mesures: Mapping[str, set[str]],
) -> list[dict[str, str]]:
    """Ce qui, dans la vignette, ne suit pas un filtre actif : aucun filtre n'est muet. Les lignes d'une
    commande suivent celui des commandes : une alerte fausse partout cacherait les vraies."""
    mentions = []
    for filtre in filtres:
        if not filtre.conditions:
            continue
        libelle = filtre.rendu["libelle"]
        filtrees = {c.table for c in filtre.conditions}
        entieres = set(v.sources) - filtrees
        if entieres and filtrees & set(v.sources):
            entieres -= portee.suivent(v.sql, filtrees, liens, mesures)
        if filtre.rendu["id"] in v.hors_filtres:
            code, texte = "exclue", f"Volontairement hors du filtre {libelle}"
        elif entieres == set(v.sources):
            code, texte = "hors_filtre", f"Ne suit pas le filtre {libelle}"
        elif entieres:
            tables = ", ".join(sorted(entieres))
            code, texte = "filtre_partiel", f"Suit en partie le filtre {libelle} : pas {tables}"
        else:
            continue
        mentions.append({"code": code, "texte": texte})
    return mentions


def _conditions(v: Vignette, filtres: Iterable[_FiltreLu]) -> tuple[Condition, ...]:
    return tuple(c for f in filtres if f.rendu["id"] not in v.hors_filtres for c in f.conditions)


def _a_masquer(v: Vignette, filtres: Iterable[_FiltreLu], regles: requetes.Masquage) -> bool:
    """Un filtre réduit les lignes d'une moyenne ou d'une somme sensible que la requête arrondit : sur
    une seule ligne, ce serait la valeur de quelqu'un, et le masquage par égalité la laisserait passer.
    Une vignette déjà verrouillée l'est sans le filtre."""
    touchee = any(c.table in v.sources for c in _conditions(v, filtres))
    cle = _cle(v)
    return touchee and cle not in regles.verrouillees and regles.agrege_puis_calcule(cle)


def _source_absente(v: Vignette, donnees: _Donnees, chargees: set[str]) -> tuple[str, str] | None:
    """`(code, texte)` de l'erreur d'une vignette dont une source manque."""
    for table in sorted(v.sources):
        if table in donnees.archivees:
            return "archivee", f"La source {table} est archivée."
        if table not in donnees.profils:
            return "source", f"La source {table} n'est plus dans le projet."
        if table not in chargees:
            return "source", f"La source {table} ne se lit pas."
    return None


def _colonnes_changees(v: Vignette, donnees: _Donnees) -> list[str]:
    """Les colonnes que la requête cite et qui ne sont plus celles de la création. DuckDB, lui, ne nomme
    pas la colonne dont le type a changé."""
    citees = requetes._toutes_les_colonnes(requetes.arbre_de(v.sql))
    changees = []
    for table, source in sorted(v.sources.items()):
        for nom, type_ in source.colonnes.items():
            if nom.lower() not in citees:
                continue
            _, actuel = donnees.colonnes[table].get(nom.lower(), ("", ""))
            if not actuel:
                changees.append(f"{table}.{nom} a disparu")
            elif actuel != type_:
                changees.append(f"{table}.{nom} est passée du type {type_} au type {actuel}")
    return changees


def _echec(v: Vignette, code: str, donnees: _Donnees) -> tuple[str, str]:
    """`(code, texte)` d'une requête qui n'a pas rendu ses lignes. Jamais le message de DuckDB : il
    recopie la requête, constantes comprises."""
    if code == "delai":
        return code, "Le calcul est trop long, il a été arrêté."
    if code == "trop_de_lignes":
        return code, f"Le résultat dépasse {config.MAX_LIGNES_ANALYSE} lignes."
    if changees := _colonnes_changees(v, donnees):
        return "colonne", f"La requête ne se calcule plus : {', '.join(changees)}."
    return "requete", "La requête ne se calcule plus avec les données du moment."


def _pistes(v: Vignette, definition: Definition, donnees: _Donnees) -> str:
    """Ce que l'agent ne peut pas deviner d'une colonne disparue : celles qui sont apparues depuis (elle a
    pu être renommée), et les autres vignettes qu'elle casse, dans tous les onglets."""
    changees = set(_colonnes_changees(v, donnees))
    apparues = [
        f"{table}.{ecrit}"
        for table, source in sorted(v.sources.items())
        if any(c.startswith(f"{table}.") and c.endswith(" a disparu") for c in changees)
        for nom, (ecrit, _) in donnees.colonnes[table].items()
        if nom not in {c.lower() for c in source.colonnes} | donnees.sensibles[table]
    ][:MAX_PISTES]
    autres = [
        f"« {w.titre} »"
        for w in definition.vignettes
        if w.id != v.id
        and set(w.sources) <= set(donnees.colonnes)
        and changees & set(_colonnes_changees(w, donnees))
    ]
    texte = ""
    if apparues:
        texte += f" Apparu depuis : {', '.join(apparues)}, peut-être la même sous un autre nom."
    if autres:
        texte += f" Même cause pour {', '.join(autres)} : corrige aussi."
    return texte


def _erreur(
    v: Vignette, titre: str, code: str, texte: str, pistes: str, regles: requetes.Masquage
) -> dict[str, str | None]:
    """`demande` : le message prêt pour l'agent. Il nomme le tableau (`titre`, déjà masqué) et la vignette,
    car il peut partir sans que le tableau soit ouvert. `None` quand l'agent n'y peut rien."""
    if code in ("source", "archivee"):  # la phrase ne nomme qu'une table, comme `raison_archivee`
        return {"code": code, "texte": texte, "demande": None}
    texte = _dite(texte, regles)
    vignette = regles.texte(v.titre)
    demande = f"Corrige la vignette « {vignette} » du tableau de bord « {titre} ». {texte}"
    if pistes and not regles.illisible:
        demande += regles.texte(pistes)
    return {"code": code, "texte": texte, "demande": demande}


def _vignette_nue(v: Vignette, place: dict[str, int], regles: requetes.Masquage) -> dict[str, Any]:
    """Toutes les clés du contrat, sans résultat : ce que rend une vignette en erreur."""
    sql = regles.sql(_cle(v), v.sql)
    return {
        "id": v.id,
        "titre": regles.texte(v.titre),
        "place": place,
        "etat": "erreur",
        "graphique": None,
        "polarite": supports.NEUTRE,
        "colonnes": [],
        "lignes": [],
        "description": regles.texte(v.description),
        "sql": None if sql == requetes.SQL_NON_AFFICHE else sql,
        "mentions": [],
        "erreur": None,
    }


def _noms_lisibles(entete: Sequence[str], regles: requetes.Masquage) -> list[str]:
    """Les noms de colonnes sans valeur sensible (un alias peut en citer une), toujours distincts : le
    moteur lit une colonne par son nom."""
    noms: list[str] = []
    for rang, nom in enumerate(entete, start=1):
        lisible = regles.texte(nom)
        noms.append(f"{lisible} ({rang})" if lisible in noms else lisible)
    return noms


_RE_PREMIER_DU_MOIS = re.compile(r"(\d{4})-(\d{2})-01")


def _en_mois(table: requetes.Lignes, regles: requetes.Masquage) -> requetes.Lignes:
    """La table à dessiner, ses colonnes de premiers du mois écrites `AAAA-MM` : `date_trunc('month', …)`
    rend un jour, et l'axe dirait « 1 déc. 2025 ». Seulement si deux mois se suivent : des trimestres
    ou des années lus comme des mois se rempliraient de mois sans donnée. Une date sensible reste
    entière, sinon le masquage ne la reconnaîtrait plus."""
    entete, lignes = table
    colonnes = []
    for k in range(len(entete)):
        lues = [_RE_PREMIER_DU_MOIS.fullmatch(li[k]) for li in lignes if li[k]]
        rangs = {int(m[1]) * 12 + int(m[2]) for m in lues if m}
        if (
            len(rangs) > 1
            and None not in lues
            and any(r + 1 in rangs for r in rangs)
            and not regles.illisible
            and not any(regles.jour_sensible(date.fromisoformat(m[0])) for m in lues if m)
        ):
            colonnes.append(k)
    if not colonnes:
        return table
    return entete, [[c[:7] if k in colonnes else c for k, c in enumerate(li)] for li in lignes]


@dataclass(frozen=True)
class _Rendu:
    """Ce qu'il faut au moteur pour dessiner, lu une fois par onglet."""

    contrats: Mapping[str, Any]
    metriques: Sequence[Mapping[str, Any]]
    polarites: Mapping[str, str]
    regles: requetes.Masquage
    masquees: Collection[str]  # `_cle` des vignettes que seul un filtre verrouille

    def dessiner(self, v: Vignette, entete: list[str], lignes: list[list[str]]) -> dict[str, Any]:
        """Les champs d'une vignette calculée. La forme se choisit ici, sur ces lignes : celle qui a été
        demandée revient d'elle-même dès qu'elle est possible."""
        regles, cle = self.regles, _cle(v)
        noms = _noms_lisibles(entete, regles)
        if not lignes:
            return {"etat": "vide", "colonnes": noms}
        table, contexte = _en_mois((noms, lignes), regles), (self.contrats, self.metriques, regles)
        graphique, permise = rendu.dessiner(
            rendu.analyse(cle, table, *contexte),
            table,
            *contexte,
            v.forme,
            [regles.texte(m) for m in v.mesures],
        )
        dessinees = graphique["encodage"]["valeurs"]
        neutre = supports.NEUTRE
        mentions = []
        if cle in self.masquees:  # et la forme, un tableau de « ••• », n'a pas à s'expliquer
            texte = (
                "Valeurs masquées sous ce filtre : une moyenne sur peu de lignes montrerait une "
                "valeur sensible"
            )
            mentions = [{"code": "masquee", "texte": texte}]
        elif not permise and not v.jev:
            texte = (
                "La forme demandée n'est pas possible avec ces données : la plus proche la remplace"
            )
            mentions = [{"code": "forme_remplacee", "texte": texte}]
        return {
            "etat": "pret",
            "graphique": rendu.dessin_lisible(graphique, table, *contexte, v.description),
            "polarite": self.polarites.get(dessinees[0], neutre) if dessinees else neutre,
            "colonnes": noms,
            "lignes": regles.masquer(cle, lignes),
            "mentions": mentions,
        }


def lire(
    racine: Path,
    projet: str,
    tableau: str,
    *,
    onglet: str | None = None,
    filtres: Mapping[str, Any] | None = None,
    version: int | None = None,
) -> dict[str, Any]:
    """`{tableau_de_bord: …}` : un onglet calculé sur les sources du moment, filtré et masqué par le
    contrat du moment (forme du contrat, spec 112). Rien n'est écrit. Un onglet ou un filtre inconnu a pu
    être retiré par une version : le premier onglet est lu, le choix est ignoré."""
    dossier = projet_existant(racine, projet)
    numero, definition = _ouvrir(dossier, tableau, version)
    if projets.lignes_illisibles(
        dossier
    ):  # échec fermé : quelles sources sont archivées ? (spec 71)
        raise ErreurProjet(projets.LIGNES_ILLISIBLES)
    if filtres is not None and not isinstance(filtres, Mapping):
        raise ErreurProjet("Filtres invalides : un objet, un choix par id de filtre.")
    choix = {
        f.id: _choix(f, filtres[f.id])
        if filtres and f.id in filtres
        else f.depart
        if f.genre == "periode"
        else []
        for f in definition.filtres
    }
    ouvert = next((o for o in definition.onglets if o.id == onglet), definition.onglets[0])
    donnees = _donnees(dossier)
    regles = _masquages(dossier, {"": definition})[""]
    a_charger = {t for v in ouvert.vignettes for t in v.sources}
    a_charger |= {c.partition(".")[0] for f in definition.filtres for c in f.colonnes}
    try:
        with requetes.SourcesChargees(dossier, a_charger) as sources:
            lus = [
                _lire_filtre(sources, donnees, f, choix[f.id], regles) for f in definition.filtres
            ]
            absentes = {
                v.id: erreur
                for v in ouvert.vignettes
                if (erreur := _source_absente(v, donnees, sources.tables))
            }
            calculees = sources.executer(
                racine,
                {
                    v.id: (v.sql, _conditions(v, lus))
                    for v in ouvert.vignettes
                    if v.id not in absentes
                },
            )
    except duckdb.Error:
        raise ErreurProjet("Les sources de ce tableau de bord n'ont pas pu être lues.") from None
    masquees = frozenset(_cle(v) for v in ouvert.vignettes if _a_masquer(v, lus, regles))
    if masquees:
        regles = replace(regles, verrouillees=regles.verrouillees | masquees)
    contrats_, metriques_ = supports._contexte_rendu(racine, dossier)
    polarites = supports._polarites_du_projet(dossier)
    moteur = _Rendu(contrats_, metriques_, polarites, regles, masquees)
    relies = _portee(dossier, donnees)
    titre = regles.texte(_titre_choisi(dossier, tableau) or definition.titre)
    places = trames.placer(ouvert.grille, [v.role for v in ouvert.vignettes])
    vignettes = []
    for v, place in zip(ouvert.vignettes, places, strict=True):
        calculee = calculees.get(v.id, "requete")
        # `SELECT *` sur deux sources qui ont maintenant une colonne en commun.
        if not isinstance(calculee, str) and len(set(calculee[0])) != len(calculee[0]):
            calculee = "requete"
        if isinstance(calculee, str):
            erreur = absentes.get(v.id) or _echec(v, calculee, donnees)
            pistes = _pistes(v, definition, donnees) if erreur[0] == "colonne" else ""
            champs = {"erreur": _erreur(v, titre, *erreur, pistes, regles)}
        else:
            champs = moteur.dessiner(v, *calculee)
            champs["mentions"] = [*_mentions(v, lus, *relies), *champs.get("mentions", [])]
        vignettes.append({**_vignette_nue(v, place, regles), **champs})
    tables = {t for v in definition.vignettes for t in v.sources} & set(donnees.profils)
    return {
        "tableau_de_bord": {
            "id": tableau,
            "titre": titre,
            "version": numero,
            "donnees_du": _donnees_du(donnees, tables - donnees.archivees),
            "alertes": _alertes(dossier, contrats_, tables - donnees.archivees),
            "onglets": [
                {"id": o.id, "titre": regles.texte(o.titre), "grille": o.grille}
                for o in definition.onglets
            ],
            "onglet": ouvert.id,
            "filtres": [f.rendu for f in lus],
            "vignettes": vignettes,
        }
    }


def _donnees_du(donnees: _Donnees, tables: Iterable[str]) -> str | None:
    """Le dépôt le plus ancien des sources que lit le tableau : c'est lui qui date l'ensemble."""
    depots = [donnees.profils[t].get("depose_le") for t in tables]
    dates = {str(d): quand for d in depots if (quand := projets._date(d)) is not None}
    return min(dates, key=dates.__getitem__) if dates else None


def _alertes(
    dossier: Path, contrats_: Mapping[str, Any], tables: Iterable[str]
) -> list[dict[str, str]]:
    """Spec 27 : les sources dont un contrôle bloquant a échoué au dernier dépôt. Les vignettes
    restent."""
    return [
        {
            "code": "qualite",
            "texte": f"Un contrôle bloquant a échoué au dernier dépôt de {table} : vérifie cette "
            "source avant de te fier à ces chiffres.",
        }
        for table in sorted(tables)
        if qualite.bloquants_en_echec(
            qualite.lire_controle(dossier, table), (contrats_.get(table) or {}).get("tests")
        )
    ]


# --- Création et modification ---------------------------------------------------------------------


def _signature(appel: str, demande: object) -> str:
    """L'empreinte d'un appel d'outil. Rejoué, le même appel retrouve sa version. L'id d'un tableau en
    vient aussi, jamais de son titre : une valeur devenue sensible y resterait."""
    contenu = json.dumps([appel, demande], ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(contenu.encode("utf-8")).hexdigest()


def composer(
    racine: Path,
    projet: str,
    demande: dict[str, Any],
    *,
    analyses_du_fil: object,
    recalculees: Collection[str] = (),
    sql_du_fil: Mapping[str, str | None] | None = None,
    appel: str = "",
    classifieur: Any = None,
    demande_utilisateur: str = "",
) -> tuple[Resultat, dict[str, Any] | None]:
    """Crée un tableau de bord, ou une version de `demande["tableau"]`, et rend `(résultat, référence)`.
    La référence, `{tableau, version, titre}`, va dans l'état du fil : ni elle ni le texte ne portent de
    donnée. Un refus rend `None` et n'écrit rien. `appel` (fil et appel d'outil) : voir `_signature`.
    `classifieur` : Jev choisit la forme des vignettes nouvelles (`_formes_de_jev`) ; `None`, ou une forme
    nommée dans `demande_utilisateur`, laisse la règle du moteur."""
    try:
        dossier = projet_existant(racine, projet)
        voulue = Demande.model_validate(demande)
        fil = _Fil(analyses_du_fil, recalculees, sql_du_fil or {})
        if decisions.forme_dans_message(demande_utilisateur) is not None:
            classifieur = None
        return _composer(racine, dossier, voulue, _signature(appel, demande), fil, classifieur)
    except ValidationError as erreur:
        lignes = [
            f"- {supports._chemin(e['loc'])} : {supports._message(e)}" for e in erreur.errors()
        ]
        return Resultat(False, "Refusé, forme invalide :\n" + "\n".join(lignes)), None
    except ErreurProjet as erreur:
        return Resultat(False, f"Refusé : {sans_chemins(str(erreur), racine)}"), None
    except (OSError, ValueError, duckdb.Error):
        return Resultat(False, "Refusé : un fichier du projet n'a pas pu être lu ou écrit."), None


@dataclass(frozen=True)
class _Fil:
    """Ce que la conversation a calculé elle-même : elle seule sait ce que l'agent a sous les yeux."""

    analyses: object
    recalculees: Collection[str]
    sqls: Mapping[str, str | None]


@dataclass(frozen=True)
class _Atelier:
    """Le projet et le tableau tels qu'ils sont avant d'écrire une version."""

    racine: Path
    dossier: Path
    fil: _Fil
    donnees: _Donnees
    contrats: Mapping[str, Any]
    metriques: Sequence[Mapping[str, Any]]
    regles: requetes.Masquage
    perimees: Collection[str]
    anciennes: Mapping[str, Vignette]
    numeros: _Numeros

    def texte(self, voulu: str, quoi: str, ancien: str | None = None) -> str:
        """Le texte à garder, masqué par le contrat du moment. Le modèle n'a vu `ancien` que masqué, et
        parfois coupé (« CA par mo… ») : le renvoyer tel quel garde l'original."""
        propre = " ".join(voulu.split())
        if not 1 <= len(propre) <= MAX_TITRE:
            raise ErreurProjet(f"{quoi} : de 1 à {MAX_TITRE} caractères attendus.")
        if ancien is not None:
            vu = self.regles.texte(ancien)
            if propre == vu or (propre.endswith("…") and vu.startswith(propre[:-1])):
                return ancien
        return self.regles.texte(propre)


def _composer(
    racine: Path, dossier: Path, voulue: Demande, cle: str, fil: _Fil, classifieur: Any
) -> tuple[Resultat, dict[str, Any]]:
    tableau = voulue.tableau or f"tb-{cle[:12]}"
    if voulue.tableau:
        chemin, versions = _chemin_cite(dossier, tableau)
    else:
        chemin = sous(dossier, DOSSIER, tableau)
        versions = _versions(chemin)
    lues = _lisibles(versions)
    for numero, definition in lues.items():
        if definition.cle == cle:
            return _reussite(dossier, tableau, numero, definition, [])
    ancienne = _lue(versions[max(versions)]) if voulue.tableau else None
    regles = _masquages(dossier, {"": ancienne})[""]
    if regles.illisible:  # chaque texte s'écrirait « ••• », pour toujours
        raise ErreurProjet(f"{SENSIBLE_ILLISIBLE}.")
    contrats_, metriques_ = supports._contexte_rendu(racine, dossier)
    atelier = _Atelier(
        racine,
        dossier,
        fil,
        _donnees(dossier),
        contrats_,
        metriques_,
        regles,
        requetes.perimees(dossier),
        {v.id: v for v in ancienne.vignettes} if ancienne else {},
        _Numeros(list(lues.values())),
    )
    affiche = _titre_choisi(dossier, tableau) if ancienne else None
    titre = atelier.texte(
        voulue.titre, "titre du tableau", affiche or (ancienne.titre if ancienne else None)
    )
    refus: list[str] = []
    if voulue.filtres is None and ancienne:  # un oubli les effaçait tous ; `[]` les retire
        filtres = ancienne.filtres
    else:
        anciens = ancienne.filtres if ancienne else []
        filtres = _filtres(atelier, voulue.filtres or [], anciens, refus)
    onglets, avis = _onglets(atelier, voulue.onglets, ancienne, filtres, refus)
    # Le titre choisi par l'utilisateur est à lui : l'agent le renvoie tel qu'il le lit.
    if titre != affiche:
        refus += _nombres_hors_requete(titre, [v for o in onglets for v in o.vignettes])
    refus += [r for f in filtres for r in _oubliees(atelier, f, onglets)]
    if refus:
        # Un refus cite des titres et des libellés d'avant, que le modèle n'a vus que masqués.
        uniques = list(dict.fromkeys(regles.texte(r) for r in refus))
        raise ErreurProjet(
            uniques[0] if len(uniques) == 1 else "".join(f"\n- {r}" for r in uniques)
        )
    # Après les refus et la recherche d'un rejeu : Jev n'est consulté que pour une version qui s'écrit.
    if formes := _formes_de_jev(atelier, voulue.onglets, onglets, classifieur):
        onglets = _avec_formes(voulue.onglets, onglets, ancienne, formes)
    definition = Definition(
        titre=titre,
        origine="agent",
        cree_le=_maintenant(),
        cle=cle,
        compteurs=atelier.numeros.compteurs,
        onglets=onglets,
        filtres=filtres,
    )
    numero = _ecrire(chemin, definition)
    if affiche is not None and titre != affiche:
        # « Renomme-le » : sans cela, le titre choisi dans la barre cacherait le nouveau.
        projets._ecrire_ligne(dossier, SECTION, tableau, {"titre": titre})
    avis += [a for v in definition.vignettes for a in _fixes_en_dur(v, filtres)]
    return _reussite(dossier, tableau, numero, definition, avis)


def _chemin_cite(dossier: Path, tableau: str) -> tuple[Path, dict[int, Path]]:
    """`_chemin`, avec un refus qui cite l'id du modèle : il l'a peut-être inventé."""
    try:
        return _chemin(dossier, tableau)
    except ErreurProjet:
        raise ErreurProjet(
            f"tableau de bord inconnu : {tableau[:60]!r}. Donne l'id d'un tableau du projet, ou "
            "aucun pour en créer un."
        ) from None


def _reussite(
    dossier: Path, tableau: str, numero: int, definition: Definition, avis: list[str]
) -> tuple[Resultat, dict[str, Any]]:
    regles = _masquages(dossier, {"": definition})[""]
    titre = regles.texte(definition.titre)
    texte = "\n".join(
        [
            "Tableau de bord écrit. L'utilisateur l'ouvre depuis cette étape : dis-lui ce qu'il y "
            "trouve, sans inventer de chiffre. Les ids servent à tes prochains appels, ne les montre pas à "
            "l'utilisateur : nomme une vignette par son titre.",
            *_lignes_de_structure(tableau, numero, titre, definition, regles),
            *(regles.texte(a) for a in avis),
        ]
    )
    return Resultat(True, texte), {"tableau": tableau, "version": numero, "titre": titre}


def _apparier(
    voulus: Sequence[Any], anciens: Sequence[Any], criteres: Sequence[Callable[[Any, Any], bool]]
) -> list[Any]:
    """Pour chaque élément voulu, l'ancien dont il garde l'id, ou `None`. Le premier critère passe
    d'abord sur tous."""
    trouves: list[Any] = [None] * len(voulus)
    libres = list(anciens)
    for critere in criteres:
        for rang, voulu in enumerate(voulus):
            if trouves[rang] is None:
                trouve = next((a for a in libres if critere(voulu, a)), None)
                if trouve is not None:
                    trouves[rang] = trouve
                    libres.remove(trouve)
    return trouves


# --- Filtres demandés -----------------------------------------------------------------------------


def _filtres(
    atelier: _Atelier,
    voulus: list[FiltreDemande],
    anciens: list[Filtre],
    refus: list[str],
) -> list[Filtre]:
    neufs: list[Filtre] = []
    for voulu in voulus:
        try:
            neufs.append(_filtre(atelier, voulu))
        except ErreurProjet as erreur:
            refus.append(f"filtre « {voulu.libelle} » : {erreur}")
    memes = _apparier(
        neufs,
        anciens,
        [
            lambda n, a: n.genre == a.genre and set(n.colonnes) == set(a.colonnes),
            lambda n, a: n.genre == a.genre and bool(set(n.colonnes) & set(a.colonnes)),
        ],
    )
    filtres = [
        n.model_copy(
            update={
                "id": a.id if a else atelier.numeros.neuf("f"),
                "libelle": atelier.texte(
                    n.libelle, "libellé d'un filtre", a.libelle if a else None
                ),
            }
        )
        for n, a in zip(neufs, memes, strict=True)
    ]
    for libelle, nombre in Counter(f.libelle.casefold() for f in filtres).items():
        if nombre > 1:
            refus.append(
                f"deux filtres portent le libellé « {libelle} » : donne-leur un nom à chacun."
            )
    refus += _trop_de_valeurs(atelier, filtres)
    return filtres


def _filtre(atelier: _Atelier, voulu: FiltreDemande) -> Filtre:
    libelle = atelier.texte(voulu.libelle, "libellé")
    colonnes: dict[str, str] = {}  # {table: table.colonne}
    premier = ""
    for reference in voulu.colonnes:
        try:
            table, nom, type_ = atelier.donnees.colonne(reference)
        except ErreurProjet as raison:
            raise ErreurProjet(f"{raison} ; elle ne peut pas filtrer.") from None
        if table in colonnes:
            raise ErreurProjet(f"deux colonnes de {table} ; donne une seule colonne par table.")
        if premier and type_ != premier:
            raise ErreurProjet(
                f"{reference} est de type {type_}, les autres de type {premier} ; un filtre prend des "
                "colonnes du même type."
            )
        premier = type_
        colonnes[table] = f"{table}.{nom}"
    depart = voulu.defaut or "tout"
    if voulu.defaut and (_genre(premier) != "periode" or depart not in PERIODES):
        raise ErreurProjet(
            f"defaut {depart!r} impossible. Un filtre sur une date accepte {', '.join(PERIODES)} ; un "
            "filtre de valeurs n'a pas de defaut."
        )
    return Filtre.model_validate(
        {
            "id": "",
            "libelle": libelle,
            "genre": _genre(premier),
            "colonnes": list(colonnes.values()),
            "depart": depart,
        }
    )


def _trop_de_valeurs(atelier: _Atelier, filtres: list[Filtre]) -> list[str]:
    a_compter = [f for f in filtres if f.genre == "valeurs"]
    if not a_compter:
        return []
    tables = {c.partition(".")[0] for f in a_compter for c in f.colonnes}
    with requetes.SourcesChargees(atelier.dossier, tables) as sources:
        if absentes := sorted(tables - sources.tables):
            return [f"la source {table} ne se lit pas." for table in absentes]
        return [
            f"filtre « {f.libelle} » : {', '.join(f.colonnes)} a plus de {config.MAX_VALEURS_FILTRE} "
            "valeurs. Filtre sur une colonne qui les regroupe."
            for f in a_compter
            if len(_compter(sources, atelier.donnees, f)[0]) > config.MAX_VALEURS_FILTRE
        ]


def _oubliees(atelier: _Atelier, filtre: Filtre, onglets: list[Onglet]) -> list[str]:
    """Les colonnes qu'un filtre aurait dû porter : une table lue par le tableau a une colonne du même
    nom, ou reliée par une relation confirmée. Sans elle, le réalisé de Lyon serait comparé à l'objectif
    de toute la France. Une vignette exclue exprès du filtre ne compte pas ; ni une colonne qui ne peut
    pas filtrer : la vignette dira qu'elle ne suit pas."""
    couvertes = {c.partition(".")[0] for c in filtre.colonnes}
    lues = {
        t
        for o in onglets
        for v in o.vignettes
        if filtre.id not in v.hors_filtres
        for t in v.sources
    }
    noms = {c.partition(".")[2].lower() for c in filtre.colonnes}
    reliees = {
        autre
        for r in relations._lire(atelier.dossier)
        if r["statut"] == "confirmee"
        for une, autre in ((r["de"], r["vers"]), (r["vers"], r["de"]))
        if une in filtre.colonnes
    }
    try:
        type_ = atelier.donnees.colonne(filtre.colonnes[0])[2]
    except (
        ErreurProjet
    ):  # gardé tel quel d'une version où sa colonne existait : l'écran le désactive
        return []
    refus = []
    for table in sorted(lues - couvertes):
        for nom, (ecrit, sien) in atelier.donnees.colonnes.get(table, {}).items():
            reference = f"{table}.{ecrit}"
            if (nom not in noms and reference not in reliees) or sien != type_:
                continue
            try:
                atelier.donnees.colonne(reference)
            except ErreurProjet:
                continue
            refus.append(
                f"le filtre « {filtre.libelle} » oublie {reference} : ajoute cette colonne au filtre, ou "
                f"mets « {filtre.libelle} » dans hors_filtres des vignettes qui lisent {table}."
            )
    return refus


# --- Onglets et vignettes demandés ----------------------------------------------------------------


def _onglets(
    atelier: _Atelier,
    voulus: list[OngletDemande],
    ancienne: Definition | None,
    filtres: list[Filtre],
    refus: list[str],
) -> tuple[list[Onglet], list[str]]:
    """Les onglets de la version, et ce que l'agent doit savoir des formes demandées. Un onglet garde son
    id par son titre, sinon par une vignette qu'il portait déjà : l'interface reste sur le même."""

    def meme_titre(voulu: OngletDemande, ancien: Onglet) -> bool:
        return " ".join(voulu.titre.split()) in (ancien.titre, atelier.regles.texte(ancien.titre))

    def meme_vignette(voulu: OngletDemande, ancien: Onglet) -> bool:
        return bool({v.vignette for v in voulu.vignettes} & {v.id for v in ancien.vignettes})

    anciens = ancienne.onglets if ancienne else []
    memes: list[Onglet | None] = _apparier(voulus, anciens, [meme_titre, meme_vignette])
    onglets: list[Onglet] = []
    avis: list[str] = []
    prises: set[str] = set()
    for voulu, ancien in zip(voulus, memes, strict=True):
        vignettes: list[Vignette] = []
        for demandee in voulu.vignettes:
            try:
                vignette, note = _vignette(atelier, demandee, filtres, prises)
            except ErreurProjet as erreur:
                refus.append(str(erreur))
                continue
            vignettes.append(vignette)
            avis += [note] if note else []
            refus += _nombres_hors_requete(vignette.titre, [vignette])
        if voulu.grille and voulu.grille not in trames.GRILLES:
            refus.append(
                f"grille inconnue : {voulu.grille!r}. Choix : {', '.join(trames.GRILLES)}."
            )
        if not vignettes:
            continue
        titre = atelier.texte(voulu.titre, "titre d'un onglet", ancien.titre if ancien else None)
        refus += _nombres_hors_requete(titre, vignettes)
        onglets.append(
            Onglet(
                id=ancien.id if ancien else atelier.numeros.neuf("o"),
                titre=titre,
                grille=voulu.grille or _grille(ancien, vignettes),
                vignettes=vignettes,
            )
        )
    return onglets, avis


def _grille(ancien: Onglet | None, vignettes: list[Vignette]) -> str:
    """La grille conseillée, sauf si l'onglet en avait une autre : quelqu'un l'a choisie."""
    if ancien and ancien.grille != trames.grille_conseillee([v.role for v in ancien.vignettes]):
        return ancien.grille
    return trames.grille_conseillee([v.role for v in vignettes])


def _formes_de_jev(
    atelier: _Atelier, voulus: list[OngletDemande], onglets: list[Onglet], classifieur: Any
) -> dict[str, str]:
    """`{id de vignette: forme}` que Jev choisit pour les vignettes nouvelles dont personne n'a demandé
    la forme, quand au moins deux graphiques conviennent : la question de la spec 56, son réglage, son
    seuil et ses gardes. Elles partent ensemble. Chaque réponse va au journal, sans titre ni valeur. Une
    panne, un doute ou le mode `ombre` laissent la règle du moteur."""
    mode = decisions.mode("composition")
    if classifieur is None or mode == "coupe":
        return {}
    nouvelles = [
        (f"onglets[{i}].vignettes[{j}]", str(voulue.analyse), str(voulue.titre), v)
        for i, (voulu, o) in enumerate(zip(voulus, onglets, strict=True))
        for j, (voulue, v) in enumerate(zip(voulu.vignettes, o.vignettes, strict=True))
        if not voulue.vignette and _forme_demandee(voulue.forme) is None
    ]
    posees: list[tuple[str, str, dict[str, Any]]] = []  # (vignette, forme de la règle, entrée)
    try:
        regles = requetes.masquage(atelier.dossier, {a: v.sql for _, a, _, v in nouvelles})
        if regles.illisible:
            return {}
        contexte = (atelier.contrats, atelier.metriques, regles)
        modalites = supports._modalites_sources(atelier.dossier)
        for chemin, analyse, titre, v in nouvelles:
            csv = sous(atelier.dossier, "analyses", f"{analyse}.csv").read_bytes()
            table = _en_mois(requetes.tableau(csv, analyse), regles)
            a = rendu.analyse(analyse, table, *contexte)
            graphique, _ = rendu.dessiner(a, table, *contexte, None, v.mesures)
            options = [c for c in graphique["candidates"] if c != rendu.TABLEAU]
            if len(options) < 2:
                continue
            entree = supports.entree_de_forme(
                chemin, titre, None, options, [a], [graphique], regles, modalites
            )
            if entree is not None:
                posees.append((v.id, str(graphique["composition"]), entree))
        reponses = decisions.choisir_compositions(classifieur, [e for _, _, e in posees])
    except Exception:  # comme pour un support : Jev ne fait jamais échouer une publication
        return {}
    formes: dict[str, str] = {}
    for rang, (choix, confiance) in sorted(reponses.items()):
        id_vignette, regle, entree = posees[rang]
        details = {
            "decision": "composition",
            "cible": entree["chemin"],
            "reponse": choix,
            "probabilite": confiance,
            "code": regle,
        }
        journal.noter(atelier.dossier, "jev", details)
        if mode == "actif" and confiance >= config.SEUIL_JEV_COMPOSITION:
            formes[id_vignette] = choix
    return formes


def _avec_formes(
    voulus: list[OngletDemande],
    onglets: list[Onglet],
    ancienne: Definition | None,
    formes: Mapping[str, str],
) -> list[Onglet]:
    """Les onglets avec les formes de Jev. Le rôle suit la forme, et la grille les rôles, sauf si l'appel
    en a demandé une."""
    anciens = {o.id: o for o in ancienne.onglets} if ancienne else {}
    neufs = []
    for voulu, o in zip(voulus, onglets, strict=True):
        vignettes = [
            v.model_copy(update={"forme": f, "jev": True, "role": trames.role_de(f)})
            if (f := formes.get(v.id))
            else v
            for v in o.vignettes
        ]
        grille = voulu.grille or _grille(anciens.get(o.id), vignettes)
        neufs.append(o.model_copy(update={"vignettes": vignettes, "grille": grille}))
    return neufs


def _forme_demandee(brute: str | None) -> str | None:
    """La composition que nomme l'appel, `None` si le moteur choisit, ou le mot tel quel s'il est
    inconnu. Une trame dit « chiffre : panier moyen » : ce mot est un rôle, le modèle le renvoie souvent
    comme une forme."""
    if not brute:
        return None
    if canonique := rendu.composition_canonique(brute):
        return canonique
    role = contrats.normaliser(brute)
    if role == trames.DETAIL:
        return rendu.TABLEAU
    return None if role in (trames.CHIFFRE, trames.EVOLUTION, trames.COMPARAISON) else brute


def _vignette(
    atelier: _Atelier, voulue: VignetteDemandee, filtres: list[Filtre], prises: set[str]
) -> tuple[Vignette, str]:
    """La vignette demandée, et une note si sa forme est impossible. Gardée par son id, elle ne change
    que des champs donnés, et de requête que si l'appel lui donne une `analyse`."""
    ancienne = None
    if voulue.vignette:
        ancienne = atelier.anciennes.get(voulue.vignette)
        if ancienne is None:
            connues = ", ".join(atelier.anciennes) or "aucune"
            raise ErreurProjet(f"vignette inconnue : {voulue.vignette}. Connues : {connues}.")
        if ancienne.id in prises:
            raise ErreurProjet(f"la vignette {ancienne.id} est citée deux fois.")
        prises.add(ancienne.id)
    elif not voulue.analyse:
        raise ErreurProjet(
            "une vignette porte `analyse` (un id rendu par interroger), ou `vignette` (l'id d'une "
            "vignette du tableau à modifier)."
        )
    if not voulue.titre and ancienne is None:
        raise ErreurProjet(f"la vignette de {voulue.analyse} n'a pas de titre.")
    titre = ancienne.titre if ancienne else ""
    if voulue.titre:
        titre = atelier.texte(voulue.titre, "titre d'une vignette", titre or None)
    demandee = _forme_demandee(voulue.forme)
    champs: dict[str, Any] = {
        **(ancienne.model_dump() if ancienne else {}),
        "titre": titre,
        "forme": demandee,
        "jev": False,
        "hors_filtres": _hors_filtres(atelier, voulue, ancienne, filtres),
    }
    # Le choix de Jev valait pour la requête d'avant ; une forme demandée reste.
    if ancienne and demandee is None and not (ancienne.jev and voulue.analyse):
        champs |= {"forme": ancienne.forme, "jev": ancienne.jev}
    if voulue.mesures is not None:
        champs["mesures"] = voulue.mesures
    note = ""
    if voulue.analyse:
        calculee, note = _de_l_analyse(
            atelier, voulue.analyse, champs["forme"], champs.get("mesures") or []
        )
        champs |= calculee
    elif ancienne:
        role, note = _redessinee(atelier, ancienne, champs["forme"], champs["mesures"])
        champs["role"] = role
    if demandee is not None and demandee not in rendu.COMPOSITIONS:
        # Une forme qui n'existe pas : la note le dit à l'agent. Gardée, l'écran répéterait à chaque
        # lecture qu'elle n'est pas possible avec ces données.
        garde = ancienne if ancienne and not voulue.analyse else None
        champs |= {"forme": garde and garde.forme, "jev": bool(garde and garde.jev)}
    champs["id"] = ancienne.id if ancienne else atelier.numeros.neuf("v")
    vignette = Vignette.model_validate(champs)
    return vignette, f"{vignette.id} : {note}" if note else ""


def _hors_filtres(
    atelier: _Atelier, voulue: VignetteDemandee, ancienne: Vignette | None, filtres: list[Filtre]
) -> list[str]:
    if voulue.hors_filtres is None:
        gardes = {f.id for f in filtres}
        return [i for i in (ancienne.hors_filtres if ancienne else []) if i in gardes]
    ids = {
        n.casefold(): f.id for f in filtres for n in (f.libelle, atelier.regles.texte(f.libelle))
    }
    inconnus = [n for n in voulue.hors_filtres if n.strip().casefold() not in ids]
    if inconnus:
        libelles = ", ".join(f.libelle for f in filtres) or "aucun"
        raise ErreurProjet(
            f"hors_filtres nomme un filtre inconnu : {', '.join(inconnus)}. Filtres : {libelles}."
        )
    return list(dict.fromkeys(ids[n.strip().casefold()] for n in voulue.hors_filtres))


def _refus_d_analyse(atelier: _Atelier, analyse: str) -> str:
    """La raison de ne pas prendre la requête de cette analyse, ou une chaîne vide. Mêmes règles que
    `affichages` : l'agent doit avoir vu ce résultat, sur les données du moment."""
    if not RE_PROJET.fullmatch(analyse):
        return f"id d'analyse invalide : {analyse[:60]!r}. Donne un id déjà rendu par interroger."
    if analyse in atelier.fil.recalculees:
        return (
            f"{analyse} est recalculée dans ce même message. Attends son résultat, puis rappelle "
            "composer_tableau_de_bord."
        )
    if not sous(atelier.dossier, "analyses", f"{analyse}.csv").is_file():
        return f"{analyse} est introuvable. {RELANCE}"
    if not isinstance(atelier.fil.analyses, list) or analyse not in atelier.fil.analyses:
        return f"{analyse} n'a été ni calculée ni relue dans cette conversation. {RELIS}"
    if analyse in atelier.perimees:
        return f"une source de {analyse} a changé depuis le calcul. {RELIS}"
    return ""


def _de_l_analyse(
    atelier: _Atelier, analyse: str, forme: str | None, mesures: list[str]
) -> tuple[dict[str, Any], str]:
    """Les champs qu'une vignette copie de l'analyse, son rôle, et une note si `forme` est impossible.
    Ensuite, elle ne dépend plus de `analyses/`, que tout le projet partage."""
    if refus := _refus_d_analyse(atelier, analyse):
        raise ErreurProjet(refus)
    try:
        contenu = sous(atelier.dossier, "analyses", f"{analyse}.csv").read_bytes()
        meta = lire_json(sous(atelier.dossier, "analyses", f"{analyse}.json"))
        sql, empreintes = meta.get("sql"), meta.get("sources")
        description = " ".join(str(meta.get("description") or "").split())
    except (OSError, ValueError, AttributeError):
        raise ErreurProjet(f"{analyse} ne se lit pas. {RELANCE}") from None
    if not isinstance(empreintes, dict) or not isinstance(sql, str):
        raise ErreurProjet(f"{analyse} ne dit pas sa requête ou ses sources. {RELANCE}")
    lancee = atelier.fil.sqls.get(analyse)
    if lancee is not None and lancee != sql:
        # Les ids sont partagés par tout le projet : ce serait la requête de quelqu'un d'autre.
        raise ErreurProjet(
            f"{analyse} a été recalculée autrement dans une autre conversation. {RELANCE} "
            "Pour ce nouveau résultat, appelle relire."
        )
    arbre = requetes.arbre_de(sql)
    if arbre is None or any(o.get("catalog_name") for o in requetes._objets(arbre)):
        # Un filtre serait muet : tables inconnues, ou `memory.main.ventes`, qui désigne la source
        # entière.
        raise ErreurProjet(
            f"la requête de {analyse} ne s'analyse pas. Écris-la plus simplement, le nom de chaque "
            f"table seul. {RELANCE}"
        )
    table = requetes.tableau(contenu, analyse)
    if len(set(table[0])) != len(table[0]):
        raise ErreurProjet(
            f"deux colonnes de {analyse} portent le même nom. Donne un alias à chacune. {RELANCE}"
        )
    regles = requetes.masquage(atelier.dossier, {analyse: sql})
    table = _en_mois(table, regles)
    a = rendu.analyse(analyse, table, atelier.contrats, atelier.metriques, regles)
    _verifier_mesures(analyse, a, mesures)
    dessinee, note = _dessinee(atelier, a, table, regles, forme, mesures)
    return {
        "sql": sql,
        "description": regles.texte(description),
        "entete": list(table[0]),
        "sources": {
            t: {"empreinte": e, "colonnes": dict(atelier.donnees.colonnes[t].values())}
            for t, e in empreintes.items()
        },
        "role": trames.role_de(dessinee),
        "decomposition": analyse.startswith(rendu.PREFIXE_DECOMPOSITION),
    }, note


def _verifier_mesures(nom: str, a: rendu.Analyse, mesures: list[str]) -> None:
    """Refuse des mesures que rien ne montrerait. `nom` : ce que l'appel cite, une analyse ou une
    vignette."""
    if mesures and a.id.startswith(rendu.PREFIXE_DECOMPOSITION):
        raise ErreurProjet(f"{nom} est une décomposition, elle se montre entière, sans mesures.")
    if not a.verrouillee and not all(rendu.mesures_voulues(a, [m]) for m in mesures):
        raise ErreurProjet(
            f"une des mesures demandées n'est pas une colonne lisible de {nom}. Donne les noms de "
            "ses colonnes de nombres."
        )


def _dessinee(
    atelier: _Atelier,
    a: rendu.Analyse,
    table: requetes.Lignes,
    regles: requetes.Masquage,
    forme: str | None,
    mesures: list[str],
) -> tuple[str, str]:
    """La composition que donnent les lignes de `a`, et une note si `forme` est impossible."""
    contexte = (atelier.contrats, atelier.metriques, regles)
    graphique, permise = rendu.dessiner(a, table, *contexte, forme, mesures)
    dessinee = str(graphique["composition"])
    note = "" if permise else f"la forme {forme} n'est pas possible, {dessinee} la remplace."
    return dessinee, note


def _redessinee(
    atelier: _Atelier, v: Vignette, forme: str | None, mesures: list[str]
) -> tuple[str, str]:
    """Le rôle d'une vignette gardée dont l'appel change la forme ou les mesures, et la même note que
    pour une nouvelle. Une forme impossible laisse le rôle : la place d'un chiffre écraserait le graphique
    qui la remplace. Jugé sur les lignes du moment, car la définition n'en garde aucune ; sans elles, le
    changement s'écrit et la note dit qu'il n'est pas vérifié."""
    if forme == v.forme and mesures == v.mesures:
        return v.role, ""
    with requetes.SourcesChargees(atelier.dossier, v.sources) as sources:
        absente = _source_absente(v, atelier.donnees, sources.tables)
        lue = "" if absente else sources.executer(atelier.racine, {v.id: (v.sql, ())})[v.id]
    if isinstance(lue, str) or not lue[1]:
        raison = "Elle ne rend aucune ligne avec les données du moment."
        if isinstance(lue, str):
            raison = (absente or _echec(v, lue, atelier.donnees))[1]
        return v.role, f"sa forme et ses mesures n'ont pas pu être vérifiées. {raison}"
    regles = atelier.regles
    table = _en_mois((_noms_lisibles(lue[0], regles), lue[1]), regles)
    lisibles = [regles.texte(m) for m in mesures]
    a = rendu.analyse(_cle(v), table, atelier.contrats, atelier.metriques, regles)
    if mesures != v.mesures:
        _verifier_mesures(v.id, a, lisibles)
    dessinee, note = _dessinee(atelier, a, table, regles, forme, lisibles)
    if forme == v.forme:  # une forme choisie par Jev, personne ne l'a demandée
        return v.role, "" if v.jev else note
    return (v.role if note else trames.role_de(dessinee)), note


# --- Textes ---------------------------------------------------------------------------------------

_BLANC = "[ \u00a0\u202f]"
# « B2B », « m2 » : un chiffre collé à une lettre n'est pas un nombre.
_RE_NOMBRE = re.compile(
    rf"(?<![^\W\d_])(?<!\d)(?:\d{{1,3}}(?:{_BLANC}\d{{3}})+(?!\d)|\d+)(?:[.,]\d+)?"
)
_RE_NOMBRE_SQL = re.compile(r"\d+(?:\.\d+)?")
# `GROUP BY 1, 2`, `ORDER BY 2 DESC` : des positions, que rien n'affiche.
_RE_POSITIONS = re.compile(
    r"\bby\s+\d+(?:\s+(?:asc|desc))?(?:\s*,\s*\d+(?:\s+(?:asc|desc))?)*", re.IGNORECASE
)


def _nombres_hors_requete(titre: str, vignettes: Iterable[Vignette]) -> list[str]:
    """Le refus d'un titre qui porte un nombre absent de ses requêtes : « Lyon gagne 12 % » serait faux au
    prochain fichier. « Les 10 premiers » suit un `LIMIT 10`."""
    ecrits = {
        requetes._nombre(n)
        for v in vignettes
        for n in _RE_NOMBRE_SQL.findall(_RE_POSITIONS.sub(" ", v.sql))
    }
    absents = [
        n
        for n in _RE_NOMBRE.findall(titre)
        if requetes._nombre(re.sub(_BLANC, "", n).replace(",", ".")) not in ecrits
    ]
    if not absents:
        return []
    return [
        f"le titre « {titre} » porte {', '.join(absents)}, que sa requête n'écrit pas : il serait faux "
        "au prochain fichier. Nomme la mesure, sans constat."
    ]


_FONCTIONS_DE_COMPARAISON = frozenset({"~~", "~~*", "!~~", "!~~*"})  # LIKE et ILIKE


def _compare_a_une_constante(arbre: dict | None, noms: set[str]) -> bool:
    """La requête compare une colonne de `noms` à une valeur écrite (`ville = 'Lyon'`, `year(jour) =
    2025`), pas à une autre colonne ni à une sous-requête."""
    for o in requetes._objets(arbre):
        if not (
            str(o.get("type")).startswith("COMPARE_")
            or o.get("function_name") in _FONCTIONS_DE_COMPARAISON
        ):
            continue
        membres = [m for v in o.values() for m in (v if isinstance(v, list) else [v])]
        colonnes = [requetes._toutes_les_colonnes(m) for m in membres]
        fixes = [m for m, c in zip(membres, colonnes, strict=True) if not c]
        if any(c & noms for c in colonnes) and requetes._constantes(fixes):
            return True
    return False


def _fixes_en_dur(v: Vignette, filtres: list[Filtre]) -> list[str]:
    """Un avertissement, pas un refus, quand la requête fixe ce qu'un filtre doit choisir : prendre Nice
    viderait la vignette, sans que personne ne sache pourquoi."""
    arbre = requetes.arbre_de(v.sql)
    avis = []
    for filtre in filtres:
        siennes = [c for c in filtre.colonnes if c.partition(".")[0] in v.sources]
        noms = {c.partition(".")[2].lower() for c in siennes}
        if filtre.id not in v.hors_filtres and _compare_a_une_constante(arbre, noms):
            avis.append(
                f"Attention, {v.id} fixe {', '.join(siennes)} dans sa requête, ce que le filtre "
                f"« {filtre.libelle} » doit choisir. Recalcule-la sans cette condition, ou mets ce "
                "filtre dans ses hors_filtres."
            )
    return avis


def _lignes_de_structure(
    tableau: str, numero: int, titre: str, definition: Definition, regles: requetes.Masquage
) -> list[str]:
    """Ce que l'agent peut citer pour modifier le tableau : aucune requête, aucune donnée."""
    libelles = {f.id: regles.texte(f.libelle) for f in definition.filtres}
    lignes = [f"Tableau de bord « {titre} » (id {tableau}, version {numero})"]
    for f in definition.filtres:
        depart = f", defaut {f.depart}" if f.depart != "tout" else ""
        lignes.append(f"- Filtre « {libelles[f.id]} » : {', '.join(f.colonnes)}{depart}")
    for o in definition.onglets:
        lignes.append(f"- Onglet « {regles.texte(o.titre)} », grille {o.grille} :")
        for v in o.vignettes:
            details = [
                f"forme {regles.texte(v.forme)}" if v.forme else "",
                f"mesures {', '.join(regles.texte(m) for m in v.mesures)}" if v.mesures else "",
                f"hors filtres {', '.join(libelles[i] for i in v.hors_filtres if i in libelles)}"
                if v.hors_filtres
                else "",
            ]
            suite = "".join(f", {d}" for d in details if d)
            lignes.append(f"  - {v.id} « {regles.texte(v.titre)} »{suite}")
    return lignes


def structure(racine: Path, projet: str, tableau: str) -> str:
    """La structure du tableau pour la queue du tour, masquée, sous le titre que voit l'utilisateur."""
    dossier = projet_existant(racine, projet)
    numero, definition = _ouvrir(dossier, tableau)
    regles = _masquages(dossier, {"": definition})[""]
    titre = regles.texte(_titre_choisi(dossier, tableau) or definition.titre)
    return "\n".join(_lignes_de_structure(tableau, numero, titre, definition, regles))


# --- Liste, versions et gestes --------------------------------------------------------------------


def lister(racine: Path, projet: str) -> list[dict[str, Any]]:
    """La fiche de chaque tableau de bord, titres masqués. Un tableau dont la dernière version est
    abîmée garde sa ligne, sous le titre de la précédente : elle se rétablit."""
    dossier = projet_existant(racine, projet)
    parent = dossier / DOSSIER
    numeros: dict[str, int] = {}
    definitions: dict[str, Definition | None] = {}
    for chemin in sorted(parent.iterdir()) if parent.is_dir() else ():
        versions = _versions(chemin) if RE_PROJET.fullmatch(chemin.name) else {}
        if versions:
            numeros[chemin.name] = max(versions)
            definitions[chemin.name] = _derniere_lisible(versions)
    if not definitions:
        return []
    etats = projets.lire_lignes(dossier)[SECTION]
    regles = _masquages(dossier, definitions)
    fiches = []
    for tableau, definition in definitions.items():
        etat = etats.get(tableau, {})
        ecrit = definition.titre if definition else "Tableau de bord illisible"
        fiches.append(
            {
                "tableau": tableau,
                "titre": regles[tableau].texte(etat.get("titre") or ecrit),
                "version": numeros[tableau],
                "modifie_le": definition.cree_le if definition else None,
                "epingle": etat.get("epingle", False),
                "archive": etat.get("archive", False),
                "ordre": etat.get("ordre"),
            }
        )
    return fiches


def _derniere_lisible(versions: Mapping[int, Path]) -> Definition | None:
    for numero in sorted(versions, reverse=True):
        try:
            return _lue(versions[numero])
        except ErreurProjet:
            continue
    return None


def versions(racine: Path, projet: str, tableau: str) -> list[dict[str, Any]]:
    """Les versions qui se lisent, donc qui se rétablissent, de la première à la dernière."""
    dossier = projet_existant(racine, projet)
    lues = {str(n): d for n, d in _lisibles(_chemin(dossier, tableau)[1]).items()}
    regles = _masquages(dossier, lues)
    return [
        {
            "version": int(n),
            "titre": regles[n].texte(d.titre),
            "cree_le": d.cree_le,
            "origine": d.origine,
        }
        for n, d in lues.items()
    ]


def _reecrire(
    dossier: Path, tableau: str, definition: Definition, origine: str, **champs: Any
) -> dict[str, Any]:
    """Une version de plus, tirée de `definition` par un geste de l'utilisateur. Rend sa référence."""
    chemin, versions_ = _chemin(dossier, tableau)
    numeros = _Numeros(list(_lisibles(versions_).values()))
    neuve = definition.model_copy(
        update={
            "origine": origine,
            "cree_le": _maintenant(),
            "cle": "",
            "compteurs": numeros.compteurs,
            **champs,
        }
    )
    return _reussite(dossier, tableau, _ecrire(chemin, neuve), neuve, [])[1]


def retablir(racine: Path, projet: str, tableau: str, version: int) -> dict[str, Any]:
    """Copie `version` en une nouvelle version, même si la dernière est abîmée. Aucune ne se perd."""
    dossier = projet_existant(racine, projet)
    _, definition = _ouvrir(dossier, tableau, version if version is not None else 0)
    return _reecrire(dossier, tableau, definition, "retablie")


def changer_grille(
    racine: Path, projet: str, tableau: str, onglet: str, grille: str
) -> dict[str, Any]:
    """Pose les vignettes de `onglet` dans une autre grille : une version de plus."""
    dossier = projet_existant(racine, projet)
    _, definition = _ouvrir(dossier, tableau)
    if not isinstance(grille, str) or grille not in trames.GRILLES:
        raise ErreurProjet("Mise en page inconnue.")
    if onglet not in [o.id for o in definition.onglets]:
        raise ErreurProjet("Onglet inconnu : il a pu être retiré, rouvre le tableau de bord.")
    onglets = [
        o.model_copy(update={"grille": grille}) if o.id == onglet else o for o in definition.onglets
    ]
    return _reecrire(dossier, tableau, definition, "grille", onglets=onglets)


def definir_etat(
    racine: Path,
    projet: str,
    tableau: str,
    *,
    titre: Any = None,
    epingle: Any = None,
    archive: Any = None,
    ordre: Any = None,
) -> dict[str, Any]:
    """Titre affiché, épingle, archive et ordre, dans `lignes.json` (décision 0020). Aucune version n'est
    écrite. Rend l'entrée."""
    champs = projets._champs_de_ligne(epingle, archive, ordre, titre, avec_titre=True)
    dossier = projet_existant(racine, projet)
    _chemin(dossier, tableau)
    return projets._ecrire_ligne(dossier, SECTION, tableau, champs)


def supprimer(racine: Path, projet: str, tableau: str) -> None:
    """Déplace le dossier, toutes versions comprises, dans
    `<racine>/corbeille/<projet>-tableau-<id>-<date>`."""
    dossier = projet_existant(racine, projet)
    chemin, _ = _chemin(dossier, tableau)
    if (dossier / DOSSIER / tableau).is_symlink():
        raise ErreurProjet("Identifiant de tableau de bord invalide.")
    projets._mettre_a_la_corbeille(racine, chemin, f"{projet}-tableau-{tableau}")
    projets._retirer_ligne(dossier, SECTION, tableau)
