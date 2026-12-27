"""Outil `composer_support` (spec 02, décisions 0003 et 0016) : un diaporama vérifié et versionné.

Le modèle remplit des champs en français (`DemandeSupport`) ; le code contrôle la forme, les
analyses citées et les chiffres, résout la structure (`rendu.resoudre`) dans un dossier de
travail sous `supports/`, puis publie ce dossier par renommage en `supports/<support>/v<n>/` :
`support.json`, `donnees/<id>.csv` (les données exactes que la version montre), `fiche.json`,
`rejeu.json` et la copie du logo. Aucun chemin ne vient du modèle : tous sont construits à
partir d'ids validés. Aucune commande externe (spec 55).
"""

import base64
import calendar
import contextlib
import csv
import io
import json
import re
import shutil
import tempfile
from collections.abc import Callable, Container, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

import duckdb
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from constat import avertissements as registre
from constat import (
    certifiees,
    chiffres,
    citations,
    compte_rendu,
    config,
    contrats,
    decisions,
    evenements,
    journal,
    metriques,
    reglages,
    rendu,
    requetes,
    sens,
    transformations,
    valeurs,
)
from constat.chiffres import RE_NOMBRE, nombres_non_verifies
from constat.marque import FOND_CLAIR, FOND_SOMBRE, LOGOS, contraste_logo
from constat.projets import (
    POLARITES,
    RE_PROJET,
    ErreurProjet,
    Polarite,
    creer_dossier,
    ecrire,
    ecrire_json,
    empreinte_source,
    est_sensible,
    id_depuis_nom,
    lire_json,
    lire_marque,
    profils_des_sources,
    projet_existant,
    sous,
    versions_support,
)
from constat.requetes import Copie, perimees, tables_lues
from constat.resultat import Resultat, nettoye


def _mode_avert(code: str) -> str:
    return getattr(config, f"AVERT_{code}", registre.mode_defaut(code))


def _actif_avert(code: str, ombre: list[str] | None = None) -> bool:
    """Spec 75 : le code est-il actif ? En `ombre`, il tourne mais son code va dans `ombre`
    et rien n'entre dans la fiche ou les avertissements ; en `coupe`, il ne parle pas."""
    mode = _mode_avert(code)
    if mode == "coupe":
        return False
    if mode == "ombre":
        if ombre is not None and code not in ombre:
            ombre.append(code)
        return False
    return True


DOSSIER_DONNEES = "donnees"
# Spec 85 : champs de `Diapositive` que le moteur choisit ; absents du schéma montré au modèle,
# ignorés s'il les envoie quand même, lus dans les demandes publiées avant (rejeu).
CHAMPS_INTERNES = ("gabarit", "composition", "polarite")
CHAMPS_IGNORES = ("gabarit", "composition")
# Spec 102 : l'ancien champ de la spec 76, le seul inconnu qui reste refusé hors des encadrés.
CHAMPS_REFUSES = frozenset({"intention"})
LIGNE_MOTEUR = (
    "Gabarit et composition ignorés : gabarits et graphiques sont choisis par le moteur, "
    "d'après le contenu et la demande de l'utilisateur."
)
NEUTRE: Polarite = "NEUTRAL_CATEGORICAL"
# Spec 77 : séparateur de l'identité d'une table transformée (jamais dans un id d'analyse).
SEPARATEUR_TABLE = "~"


def cle_table(id_analyse: str, transformation: str | None) -> str:
    """`<id>~<transformation>` : l'identité d'une table transformée dans les périmètres de preuve ;
    l'id seul sans transformation."""
    return id_analyse if not transformation else f"{id_analyse}{SEPARATEUR_TABLE}{transformation}"


# Préfixe du dossier de travail : refusé par `RE_PROJET`, donc ignoré par la liste des supports.
PREFIXE_TRAVAIL = ".travail-"


def _sans_champs_libres(schema: dict[str, Any]) -> None:
    schema.pop("additionalProperties", None)


class Encadre(BaseModel):
    """Spec 78 : une cellule désignée, jamais une valeur écrite."""

    model_config = ConfigDict(extra="forbid")

    colonne: str = Field(min_length=1)
    ligne: int = 1
    analyse: str = ""

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: Any, handler: Any) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "colonne": {"type": "string"},
                "ligne": {"type": "integer", "minimum": 1},
                "analyse": {"type": "string"},
            },
            "required": ["colonne"],
        }

    def rang(self) -> int:
        return self.ligne


class Diapositive(BaseModel):
    # Une diapositive : un graphique ou un gabarit narratif. Pas de docstring : elle entrerait dans
    # le schéma montré au modèle (spec 80, contexte fixe). Les règles d'écriture (titre-constat,
    # sous-titre, commentaire) sont dans le prompt système, dites une seule fois (spec 07) : les
    # descriptions ne disent que quand se servir d'un champ.
    model_config = ConfigDict(extra="forbid")

    analyse: str | None = None
    analyses: list[str] | None = Field(
        default=None,
        min_length=2,
        max_length=2,
        description="Deux ids à comparer, à la place d'analyse.",
    )
    titre: str = Field(min_length=1)
    sous_titre: str | None = None
    # Spec 85 : `polarite`, `gabarit` et `composition` ne sont plus montrés au modèle (le moteur
    # les choisit) ; ils restent lus dans les demandes des versions publiées avant (rejeu).
    polarite: Polarite | None = None
    commentaire: str | None = None
    cle: bool | None = Field(default=None, description="Titre du fil rouge (3 au plus).")
    annexe: bool | None = None
    gabarit: str | None = None
    encadres: list[Encadre] | None = Field(default=None, description="Chiffres clés (ligne dès 1).")
    points: list[str] | None = None
    composition: str | None = None
    mesure: str | None = Field(default=None, description="Nom court de la mesure (« CA »).")
    transformation: str | None = Field(
        default=None,
        description="Parts, N premiers et le reste, cumul : part_du_total, top_n, cumul, base_100, pivot.",
    )
    n: int | None = Field(default=None, description="top_n : N (5 par défaut).")
    repeter_par: str | None = Field(default=None, description="Une diapositive par valeur.")

    @field_validator("transformation")
    @classmethod
    def _transformation_connue(cls, valeur: str | None) -> str | None:
        if valeur is not None and valeur not in transformations.TRANSFORMATIONS:
            attendu = ", ".join(transformations.TRANSFORMATIONS)
            raise ValueError(f"valeur inconnue {valeur!r}, attendu : {attendu}")
        return valeur

    @field_validator("composition", mode="before")
    @classmethod
    def _composition_connue(cls, valeur: Any) -> str | None:
        # Spec 85 : un nom inconnu n'est jamais un refus. Gardé tel quel pour que le retour dise
        # qu'il est ignoré ; le rendu ne lit que les noms connus (`composition_canonique`).
        if not isinstance(valeur, str) or not valeur.strip():
            return None
        return rendu.composition_canonique(valeur) or valeur

    @field_validator("polarite", mode="before")
    @classmethod
    def _polarite_connue(cls, valeur: Any) -> Any:
        # Spec 85 : une polarité inconnue est ignorée ; le moteur pose celle du projet.
        return valeur if valeur in POLARITES else None

    @field_validator("gabarit", mode="before")
    @classmethod
    def _gabarit_texte(cls, valeur: Any) -> Any:
        return valeur if isinstance(valeur, str) else None

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: Any, handler: Any) -> dict[str, Any]:
        schema = handler(core_schema)
        schema.pop("additionalProperties", None)
        proprietes = schema.get("properties") or {}
        for interne in CHAMPS_INTERNES:
            proprietes.pop(interne, None)
        for prop in proprietes.values():
            if not isinstance(prop, dict):
                continue
            prop.pop("default", None)
            any_of = prop.get("anyOf")
            if isinstance(any_of, list):
                non_null = [x for x in any_of if isinstance(x, dict) and x.get("type") != "null"]
                if len(non_null) == 1:
                    prop.pop("anyOf")
                    prop.update({k: v for k, v in non_null[0].items() if k not in prop})
        return schema

    @model_validator(mode="before")
    @classmethod
    def _synthese_sans_analyse(cls, valeur: Any) -> Any:
        # Spec 85 : une synthèse écrite en diapositive avec une analyse (habitude) ne refuse pas :
        # l'analyse passe à ses encadrés.
        if not isinstance(valeur, dict) or valeur.get("gabarit") != "synthese":
            return valeur
        copie = dict(valeur)
        seule = copie.pop("analyse", None)
        copie.pop("analyses", None)
        encadres = liste_json_d_objets(copie.get("encadres"))
        if isinstance(seule, str) and isinstance(encadres, list):
            copie["encadres"] = [
                {**e, "analyse": e.get("analyse") or seule} if isinstance(e, dict) else e
                for e in encadres
            ]
        return copie

    @model_validator(mode="after")
    def _une_seule_source(self) -> "Diapositive":
        if self.gabarit == "synthese":
            if self.analyse is not None or self.analyses is not None:
                msg = "synthese se passe d'analyse : chaque encadre nomme la sienne"
                raise ValueError(msg)
            return self
        if (self.analyse is None) == (self.analyses is None):
            msg = (
                "donner soit `analyse` (un id), soit `analyses` (deux ids), pas les deux ; "
                "des chiffres clés sans analyse vont dans `synthese`, au niveau du support"
            )
            raise ValueError(msg)
        return self

    def ids(self) -> list[str]:
        if self.analyse is not None:
            return [self.analyse]
        if self.analyses is not None:
            return list(self.analyses)
        return list(dict.fromkeys(e.analyse for e in self.encadres or [] if e.analyse))

    def cle_transformee(self) -> str | None:
        """Spec 77 : l'identité de la table transformée (l'id de l'analyse et la transformation),
        `None` sans transformation, avec deux analyses ou sur une diapositive répétée."""
        if self.transformation is None or self.analyse is None or self.repeter_par is not None:
            return None
        return cle_table(self.analyse, self.transformation)

    def perimetre(self) -> list[str]:
        """Les tables qui prouvent les nombres de ses textes : ses analyses et sa table
        transformée. Une diapositive répétée n'en a aucune : ses textes ne portent aucun nombre."""
        if self.repeter_par is not None:
            return []
        cle = self.cle_transformee()
        return [*self.ids(), *([cle] if cle else [])]


def _json_liste(valeur: Any) -> list[Any] | None:
    """La liste qu'une chaîne JSON porte, sinon `None` (`json.loads` seul, jamais `eval`)."""
    if not isinstance(valeur, str):
        return None
    try:
        lue = json.loads(valeur)
    except (ValueError, RecursionError):
        return None
    return lue if isinstance(lue, list) else None


def liste_json(valeur: Any) -> Any:
    """Spec 80 (eval du 2026-12-16) : une liste que le modèle rend en chaîne JSON (`"[...]"`)
    redevient une liste. Toute autre valeur est rendue telle quelle : la validation la refuse
    comme avant. À utiliser en `BeforeValidator` ou `field_validator(mode="before")` : le schéma
    montré au modèle ne change pas."""
    lue = _json_liste(valeur)
    return valeur if lue is None else lue


def objet_json(valeur: Any) -> Any:
    """Spec 85 : un objet rendu en chaîne JSON (`"{...}"`) redevient un objet ; le reste est rendu
    tel quel (la validation le refuse comme avant)."""
    if not isinstance(valeur, str):
        return valeur
    try:
        lu = json.loads(valeur)
    except (ValueError, RecursionError):
        return valeur
    return lu if isinstance(lu, dict) else valeur


def liste_json_d_objets(valeur: Any) -> Any:
    """`liste_json`, plus chaque élément qui est un objet en chaîne JSON (`"{...}"`) décodé."""
    valeur = liste_json(valeur)
    if not isinstance(valeur, list):
        return valeur

    def objet(element: Any) -> Any:
        if not isinstance(element, str):
            return element
        try:
            lu = json.loads(element)
        except (ValueError, RecursionError):
            return element
        return lu if isinstance(lu, dict) else element

    return [objet(e) for e in valeur]


def _sans_titres(schema: dict[str, Any]) -> None:
    """Schéma sans `additionalProperties` ni les titres que pydantic ajoute (contexte fixe)."""
    _sans_champs_libres(schema)
    schema.pop("title", None)
    for propriete in (schema.get("properties") or {}).values():
        if isinstance(propriete, dict):
            propriete.pop("title", None)


class Synthese(BaseModel):
    # Spec 85 : la synthèse du support (chiffres clés et messages), placée par le moteur après la
    # couverture et le sommaire. Chaque encadré nomme son analyse, montrée ailleurs ou non.
    model_config = ConfigDict(extra="forbid", json_schema_extra=_sans_titres)

    encadres: list[Encadre] = Field(min_length=3, max_length=4)
    points: list[str] = Field(min_length=2, max_length=3)

    @field_validator("encadres", "points", mode="before")
    @classmethod
    def _liste_en_chaine(cls, valeur: Any) -> Any:
        return liste_json_d_objets(valeur)

    @model_validator(mode="after")
    def _encadres_nommes(self) -> "Synthese":
        if any(not e.analyse for e in self.encadres):
            raise ValueError("chaque encadré de la synthèse nomme son analyse")
        return self


class Section(BaseModel):
    # Un chapitre du support. Ni docstring ni `additionalProperties` dans le schéma montré au
    # modèle (spec 80, contexte fixe) ; les champs inconnus restent refusés.
    model_config = ConfigDict(extra="forbid", json_schema_extra=_sans_champs_libres)

    titre: str = Field(min_length=1)
    diapositives: list[Diapositive] = Field(min_length=1)


class DemandeSupport(BaseModel):
    """Arguments de `composer_support`."""

    model_config = ConfigDict(extra="forbid")

    titre: str = Field(min_length=1, description="Titre du support (couverture).")
    sous_titre: str | None = Field(default=None, description="Périmètre et période du support.")
    sections: list[Section] = Field(min_length=1, description="Les sections, dans l'ordre.")
    conclusion: list[str] = Field(
        min_length=1,
        max_length=3,
        description="1 à 3 actions concrètes, chacune une phrase courte.",
    )

    @field_validator("sections", mode="before")
    @classmethod
    def _sections_en_chaine(cls, valeur: Any) -> Any:
        return liste_json_d_objets(valeur)


# --- Étape 1 : forme ----------------------------------------------------------------------------


def _chemin(loc: tuple[int | str, ...]) -> str:
    parties: list[str] = []
    for element in loc:
        if isinstance(element, int):
            parties.append(f"[{element + 1}]")
        else:
            parties.append(("." if parties else "") + element)
    return "".join(parties) or "demande"


def _message(erreur: Any) -> str:
    type_ = erreur.get("type")
    contexte = erreur.get("ctx") or {}
    if type_ == "missing":
        return "champ obligatoire absent"
    if type_ == "extra_forbidden":
        return "champ inconnu"
    if type_ == "literal_error":
        return f"valeur inconnue {erreur.get('input')!r}, attendu : {contexte.get('expected')}"
    if type_ == "too_short":
        return f"au moins {contexte.get('min_length')} élément(s) attendu(s)"
    if type_ == "too_long":
        return f"au plus {contexte.get('max_length')} élément(s) attendu(s)"
    if type_ == "string_too_short":
        return "texte vide"
    if type_ == "value_error":
        return str(contexte.get("error") or erreur.get("msg"))
    return str(erreur.get("msg"))


def _retirable(champ: Any, valeur: Any) -> bool:
    """Spec 102 : un champ inconnu se retire s'il porte du texte (ou rien). Un nombre, un booléen
    ou un objet peut être un réglage voulu (`top: 5`) : le perdre publierait un autre support."""
    if champ in CHAMPS_REFUSES:
        return False
    textes = valeur if isinstance(valeur, list) else [valeur]
    return all(t is None or isinstance(t, str) for t in textes)


def tolerer_inconnus(valeur: Any, valider: Callable[[Any], Any]) -> Any:
    """Spec 102, en `WrapValidator` de l'outil : un appel dont la seule faute est un champ inconnu
    de texte passe tel quel ; `composer` retire le champ et le dit. Un encadré reste strict (spec
    78 : une valeur écrite ne disparaît pas en silence). Le schéma montré au modèle ne change
    pas."""
    try:
        return valider(valeur)
    except ValidationError as erreur:
        if all(
            e["type"] == "extra_forbidden"
            and "encadres" not in e["loc"]
            and _retirable(e["loc"][-1], e["input"])
            for e in erreur.errors()
        ):
            return valeur
        raise


def _refus_forme(erreur: ValidationError) -> str:
    lignes = [f"- {_chemin(e['loc'])} : {_message(e)}" for e in erreur.errors()]
    return "Support refusé, forme invalide :\n" + "\n".join(lignes)


# --- Étapes 2 et 3 : analyses et chiffres -------------------------------------------------------


def _lignes(contenu: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(contenu.decode("utf-8"))))


def _lire_analyses(dossier: Path, demande: DemandeSupport) -> dict[str, bytes] | str:
    """Contenu des CSV cités, ou un refus qui nomme les ids invalides ou manquants."""
    contenus: dict[str, bytes] = {}
    problemes: list[str] = []
    vus: set[str] = set()
    for section in demande.sections:
        for diapositive in section.diapositives:
            for id_analyse in diapositive.ids():
                if id_analyse in vus:
                    continue
                vus.add(id_analyse)
                if not RE_PROJET.fullmatch(id_analyse):
                    problemes.append(f"- id d'analyse invalide : {id_analyse!r}")
                    continue
                fichier = sous(dossier, "analyses", f"{id_analyse}.csv")
                if not fichier.is_file():
                    problemes.append(f"- analyse inconnue : {id_analyse}")
                    continue
                try:
                    contenus[id_analyse] = fichier.read_bytes()
                except OSError:
                    problemes.append(f"- analyse illisible : {id_analyse}")
    if problemes:
        return (
            "Support refusé, analyses introuvables :\n"
            + "\n".join(problemes)
            + "\nCalcule chaque analyse avec `interroger` avant de la citer."
        )
    return contenus


def _tables(contenus: dict[str, bytes]) -> dict[str, list[dict[str, str]]] | str:
    """Lignes de chaque analyse, ou un refus qui nomme les analyses illisibles (sans chemin)."""
    tables: dict[str, list[dict[str, str]]] = {}
    illisibles: list[str] = []
    for id_analyse, contenu in contenus.items():
        try:
            tables[id_analyse] = _lignes(contenu)
        except (UnicodeDecodeError, csv.Error, ValueError):
            illisibles.append(f"- analyse illisible : {id_analyse}")
    if illisibles:
        return (
            "Support refusé, analyses illisibles :\n"
            + "\n".join(illisibles)
            + "\nRecalcule chaque analyse avec `interroger` avant de la citer."
        )
    return tables


def _hors_donnees(dossier: Path, ids: list[str]) -> dict[str, set[str]]:
    """Spec 28 : `{id: colonnes_hors_donnees}` des analyses qui en ont. Méta ancienne ou
    illisible : aucune colonne."""
    sortie: dict[str, set[str]] = {}
    for id_analyse in ids:
        try:
            meta = lire_json(sous(dossier, "analyses", f"{id_analyse}.json"))
        except (OSError, ValueError, ErreurProjet):
            continue
        noms = meta.get("colonnes_hors_donnees") if isinstance(meta, dict) else None
        colonnes = {n for n in noms if isinstance(n, str)} if isinstance(noms, list) else set()
        if colonnes:
            sortie[id_analyse] = colonnes
    return sortie


def _sans_colonnes(
    tables: dict[str, list[dict[str, str]]], hors: dict[str, set[str]]
) -> dict[str, list[dict[str, str]]]:
    """Spec 28 : les lignes sans les colonnes hors données, qui ne prouvent aucun nombre."""
    return {
        i: [{k: v for k, v in ligne.items() if k not in hors.get(i, set())} for ligne in lignes]
        for i, lignes in tables.items()
    }


# --- Spec 101 : ce qui prouve les nombres d'un texte ---------------------------------------------

Lignes = list[dict[str, str]]


@dataclass(frozen=True)
class Perimetre:
    """Spec 101 : un seul périmètre de preuve pour la composition, le rejeu, l'édition et les
    Preuves. `tables` : les analyses du support et ses tables transformées, sans les colonnes hors
    données (spec 28). `seuils` : leurs colonnes lisibles. `candidates` : les cellules lisibles des
    analyses qui peuvent être rattachées, dans l'ordre de choix. `rattachees` : `{chemin: [ids]}`,
    textes et encadrés ; recalculé à chaque contrôle, une édition déplace les diapositives.
    `comptages` : ceux des sources de chaque analyse du support ; `comptes` : ceux qui servent.
    `periodes` (spec 102) : ce que couvrent les analyses du support, pour tous ses textes."""

    tables: dict[str, Lignes] = field(default_factory=dict)
    seuils: dict[str, list[chiffres.ColonneSeuil]] = field(default_factory=dict)
    candidates: dict[str, Lignes] = field(default_factory=dict)
    rattachees: dict[str, list[str]] = field(default_factory=dict)
    comptages: Mapping[str, Sequence[chiffres.Comptage]] = field(default_factory=dict)
    comptes: dict[str, list[chiffres.Comptage]] = field(default_factory=dict)
    periodes: list[chiffres.Periode] = field(default_factory=list)

    def de(self, chemin: str, ids: list[str] | None) -> tuple[dict[str, Lignes], chiffres.Contexte]:
        """Les tables d'un texte (`ids` de `_entrees`, `None` : tout le support) et son contexte.
        Une diapositive répétée (aucune table) garde sa règle : aucun nombre."""
        if ids is not None and not ids:
            return {}, chiffres.SANS_CONTEXTE
        propres = (
            self.tables if ids is None else {i: self.tables[i] for i in ids if i in self.tables}
        )
        contexte = chiffres.Contexte(
            sous_titre=chemin.rpartition(".")[2] == "sous_titre",
            # Un seuil se lit sur la diapositive : un texte du support entier n'en a pas.
            seuils=[c for i in ids or [] for c in self.seuils.get(i, [])],
            rattachees={i: self.candidates[i] for i in self.rattachees.get(chemin, [])},
            comptages=[
                c
                for i in (self.comptages if ids is None else ids)
                for c in self.comptages.get(i, [])
            ],
            periodes=self.periodes,
        )
        return propres, contexte

    def utilisees(self) -> set[str]:
        """Les analyses rattachées à au moins un texte ou un encadré."""
        return {i for ids in self.rattachees.values() for i in ids}


def _colonnes_lisibles(a: rendu.Analyse, hors: set[str]) -> list[rendu.Colonne]:
    """Les colonnes de `a` qui peuvent prouver sans rien révéler : ni sensibles, ni masquées, ni
    hors données, au nom unique. Aucune pour une analyse verrouillée."""
    if a.verrouillee:
        return []
    noms = [c.nom for c in a.colonnes]
    return [
        c
        for c in a.colonnes
        if not c.sensible and c.nom not in (a.masquees | hors) and noms.count(c.nom) == 1
    ]


def _seuils(a: rendu.Analyse, hors: set[str]) -> list[chiffres.ColonneSeuil]:
    """Les colonnes de `a` auxquelles un seuil se compare : nombres lisibles, hors calendrier."""
    return [
        chiffres.ColonneSeuil(
            c.unite or "",
            [n for v in c.cellules if (n := chiffres._cellule_numerique(v)) is not None],
            c.nom,
        )
        for c in _colonnes_lisibles(a, hors)
        if c.type == "nombre" and not chiffres._est_calendrier(c.nom)
    ]


def _sans_trou(rangs: set[int]) -> int | None:
    """Combien de périodes se suivent, ou `None` si l'une manque."""
    return len(rangs) if rangs and max(rangs) - min(rangs) + 1 == len(rangs) else None


# Mois d'une période, du plus fin au plus large ; une date au jour compte pour un mois.
GRAINS = {"jour": 1, "mois": 1, "trimestre": 3, "semestre": 6, "annee": 12}


def _periode(a: rendu.Analyse, hors: set[str]) -> chiffres.Periode | None:
    """Spec 102 : la période que couvrent sans trou les dates lisibles de `a`, lue sur la plus fine.
    Les autres doivent dire la même chose à leur grain (`annee` à côté de `mois`) ; sinon
    (commande et livraison, date de mise à jour) rien ne dit laquelle est la période."""
    dates = [c for c in _colonnes_lisibles(a, hors) if c.type == "date" and c.forme in GRAINS]
    if not dates:
        return None
    formes = list(GRAINS)
    dates.sort(key=lambda c: formes.index(str(c.forme)))
    fine, grain = dates[0], GRAINS[str(dates[0].forme)]
    mois = _mois_de(fine)
    for c in dates[1:]:
        if c.forme == fine.forme and set(c.cellules) != set(fine.cellules):
            return None
        pas = GRAINS[str(c.forme)]
        if {m // pas for m in _mois_de(c)} != {m // pas for m in mois}:
            return None
    couverts = _sans_trou(mois)
    if fine.forme != "jour":
        return None if couverts is None else chiffres.Periode(a.id, couverts, None, grain)
    try:
        lus = [date.fromisoformat(v.strip()) for v in fine.cellules if v.strip()]
    except ValueError:  # un 31 février
        return None
    jours = _sans_trou({d.toordinal() for d in lus})
    # Des jours qui se suivent ne font des mois que s'ils les remplissent : le 31 janvier et le 1er
    # février n'en font pas deux.
    fin = max(lus)
    if jours not in (None, 1) and (
        min(lus).day != 1 or fin.day != calendar.monthrange(fin.year, fin.month)[1]
    ):
        couverts = None
    if couverts is None and jours is None:
        return None
    return chiffres.Periode(a.id, couverts, jours, grain)


def _mois_de(c: rendu.Colonne) -> set[int]:
    """Les mois (`année * 12 + mois - 1`) que couvre une colonne de date."""
    bornes = [rendu._mois_couverts(c.forme, v.strip()) for v in c.cellules if v.strip()]
    return {m for b in bornes if b is not None for m in range(b[0], b[1] + 1)}


def _cellules_lisibles(a: rendu.Analyse, hors: set[str]) -> Lignes:
    """Les lignes de `a` pour une preuve rattachée : ses mesures lisibles, et ses textes pour le
    repère (un identifiant ou une année en chiffres ne prouve rien)."""
    colonnes = _colonnes_lisibles(a, hors)
    return [
        {
            c.nom: c.cellules[k]
            for c in colonnes
            if c.type == "nombre" or chiffres.texte_repere(c.cellules[k]) is not None
        }
        for k in range(a.lignes)
    ]


def _perimetre(
    racine: Path,
    dossier: Path,
    demande: "DemandeSupport",
    contenus: dict[str, bytes],
    vues: Mapping[str, rendu.Vue],
    regles: requetes.Masquage,
    documents: citations.Documents,
    candidates: Mapping[str, bytes],
    comptages: Mapping[str, Sequence[chiffres.Comptage]] | None = None,
) -> Perimetre:
    """Le périmètre de `demande` : `contenus`, les analyses du support ; `candidates`, celles où
    chercher un nombre absent, dans l'ordre de choix (les siennes comprises). `comptages` : ceux
    figés avec une version ; `None` les lit dans les sources du projet."""
    contrats_, metriques_ = _contexte_rendu(racine, dossier)
    hors = _hors_donnees(dossier, list({**contenus, **candidates}))
    tables = _tables(contenus)
    propres = _sans_colonnes(tables, hors) if isinstance(tables, dict) else {}
    tables_rendu = _tables_rendu({**contenus, **candidates})
    analyses = {
        i: rendu.analyse(i, table, contrats_, metriques_, regles)
        for i, table in tables_rendu.items()
    }
    seuils = {i: _seuils(a, hors.get(i, set())) for i, a in analyses.items() if i in contenus}
    tables_vues = _tables_des_vues(vues, hors)
    for cle, vue in vues.items():
        source = cle.split(SEPARATEUR_TABLE)[0]
        a = rendu.analyse(source, (vue.colonnes, vue.lignes), vue.contrats, metriques_, regles)
        gardees = {nom for ligne in tables_vues[cle] for nom in ligne}
        seuils[cle] = _seuils(a, set(vue.colonnes) - gardees)
    perimetre = Perimetre(
        tables={**propres, **tables_vues},
        seuils=seuils,
        candidates={
            i: _cellules_lisibles(analyses[i], hors.get(i, set()))
            for i in candidates
            if i in analyses
        },
        comptages=_comptages(dossier, list(contenus), contrats_)
        if comptages is None
        else comptages,
        # Celles que `demande` montre : `contenus` garde une diapositive supprimée à l'édition.
        periodes=[
            p
            for i in _ids_cites(demande)
            if i in contenus and i in analyses
            if (p := _periode(analyses[i], hors.get(i, set()))) is not None
        ],
    )
    _noter_comptes(demande, perimetre, documents)
    perimetre.rattachees.update(_rattachees(demande, perimetre, documents))
    montrees = set(_ids_cites(demande))
    for chemin, d in _diapositives(demande):
        for k, e in enumerate(d.encadres or []):
            if e.analyse in candidates and e.analyse not in montrees:
                perimetre.rattachees[f"{chemin}.encadres[{k}]"] = [e.analyse]
    return perimetre


def _comptages(
    dossier: Path, ids: Sequence[str], contrats_: Mapping[str, Any]
) -> dict[str, list[chiffres.Comptage]]:
    """Spec 101 : `{id: comptages}`, le nombre de valeurs distinctes (profil du dépôt) de chaque
    identifiant ou dimension des sources d'une analyse. Jamais une mesure ni une colonne sensible ;
    un nom sensible dans une source l'est dans toutes (`client_id`)."""
    sensibles = {
        c["nom"].casefold()
        for contrat in contrats_.values()
        if isinstance(contrat, dict)
        for c in contrat.get("colonnes") or []
        if isinstance(c, dict) and isinstance(c.get("nom"), str) and c.get("sensible") is True
    }
    profils = profils_des_sources(dossier)
    par_table: dict[str, list[chiffres.Comptage]] = {}
    for table, profil in profils.items():
        contrat = contrats_.get(table)
        if not isinstance(contrat, dict):
            continue
        roles = {
            c["nom"]: c.get("role")
            for c in contrat.get("colonnes") or []
            if isinstance(c, dict) and isinstance(c.get("nom"), str)
        }
        par_table[table] = [
            chiffres.Comptage(table, c["nom"], c["distincts"], roles[c["nom"]] == "identifiant")
            for c in profil.get("colonnes") or []
            if isinstance(c, dict)
            and isinstance(c.get("nom"), str)
            and c["nom"].casefold() not in sensibles
            and roles.get(c["nom"]) in ("identifiant", "dimension")
            and isinstance(c.get("distincts"), int)
        ]
    sortie: dict[str, list[chiffres.Comptage]] = {}
    for i in ids:
        sources = _meta(dossier, i).get("sources")
        tables = sources if isinstance(sources, dict) else {}
        sortie[i] = [c for table in tables for c in par_table.get(table, [])]
    return sortie


def _noter_comptes(
    demande: "DemandeSupport", perimetre: Perimetre, documents: citations.Documents
) -> None:
    """Pose `perimetre.comptes` : par analyse, les comptages qu'un sous-titre emploie. Le texte est
    lu sans ses repères de document, comme au contrôle."""
    for chemin, texte, ids in _entrees(demande, preuve=True):
        _, contexte = perimetre.de(chemin, ids)
        if not contexte.sous_titre:
            continue
        lu = citations.masquer(texte, documents) if citations.est_citable(chemin) else texte
        utiles = chiffres.comptages_utiles(lu, contexte)
        for i in perimetre.comptages if ids is None else ids:
            for c in perimetre.comptages.get(i, []):
                if c in utiles and c not in perimetre.comptes.get(i, []):
                    perimetre.comptes.setdefault(i, []).append(c)


def comptages_figes(rejeu: Mapping[str, Any]) -> dict[str, list[chiffres.Comptage]]:
    """Les comptages figés dans une recette (`comptages`), sans ce qui ne se lit pas : une version
    d'avant n'a pas la clé, un fichier abîmé ne doit rien bloquer."""
    brut = rejeu.get("comptages")
    return {
        str(i): [
            chiffres.Comptage(c["table"], c["colonne"], c["nombre"])
            for c in comptes
            if isinstance(c, dict)
            and isinstance(c.get("table"), str)
            and isinstance(c.get("colonne"), str)
            and isinstance(c.get("nombre"), int)
        ]
        for i, comptes in (brut.items() if isinstance(brut, dict) else ())
        if isinstance(comptes, list)
    }


def _rattachees(
    demande: "DemandeSupport", perimetre: Perimetre, documents: citations.Documents
) -> dict[str, list[str]]:
    """Spec 101 (décision 0031) : `{chemin: [ids]}`, les analyses qui prouvent les nombres absents
    du périmètre de leur texte. Jamais pour un titre de diapositive (son nombre est dessiné, spec
    86) ni pour une diapositive répétée. Un nombre qu'un document cité prouve n'est pas absent."""
    sortie: dict[str, list[str]] = {}
    for chemin, texte, ids in _entrees(demande, preuve=True):
        if RE_TITRE_DIAPOSITIVE.fullmatch(chemin) or ids == []:
            continue
        propres, contexte = perimetre.de(chemin, ids)
        citable = citations.est_citable(chemin)
        etats = [
            e["etat"]
            for e in citations.preuves(
                texte, propres, documents, citable=citable, contexte=contexte
            )
        ]
        absents = {k for k, etat in enumerate(etats) if etat == "absent"}
        if not absents:
            continue
        trouvees = chiffres.rattacher(
            citations.masquer(texte, documents) if citable else texte,
            absents,
            {k for k, etat in enumerate(etats) if etat != "exempte"},
            perimetre.candidates,
        )
        if trouvees:
            sortie[chemin] = trouvees
    return sortie


def _analyses_du_fil(
    dossier: Path, ids: Sequence[str] | None, montrees: Container[str], en_cause: Mapping[str, Any]
) -> dict[str, bytes]:
    """Spec 101 : les CSV des analyses de la conversation que le support ne montre pas, de la plus
    récente à la plus ancienne. Rien n'est refusé ici : une analyse périmée, sans empreinte, sans
    SQL ou illisible est ignorée."""
    contenus: dict[str, bytes] = {}
    for i in reversed(ids or []):
        if not isinstance(i, str) or not RE_PROJET.fullmatch(i) or i in montrees or i in contenus:
            continue
        sql = _meta(dossier, i).get("sql")
        if (
            not isinstance(sql, str)
            or not sql.strip()
            or not _empreinte_a_jour(dossier, i, en_cause)
        ):
            continue
        with contextlib.suppress(OSError, ErreurProjet):
            contenu = sous(dossier, "analyses", f"{i}.csv").read_bytes()
            requetes.tableau(contenu, i)
            contenus[i] = contenu
    return contenus


def _rattachees_lues(rejeu: Mapping[str, Any]) -> dict[str, list[str]]:
    """`preuves_rattachees` d'une recette, sans ce qui n'est pas une liste d'ids : une version
    d'avant la spec 101 n'a pas la clé, un fichier abîmé ne doit rien bloquer."""
    rattachees = rejeu.get("preuves_rattachees")
    return {
        str(chemin): [i for i in ids if isinstance(i, str)]
        for chemin, ids in (rattachees.items() if isinstance(rattachees, dict) else ())
        if isinstance(ids, list)
    }


def ids_rattaches(rejeu: Mapping[str, Any]) -> list[str]:
    """Les analyses de `preuves_rattachees` d'une recette, dans l'ordre de ses requêtes (celui du
    choix)."""
    ids = {i for liste in _rattachees_lues(rejeu).values() for i in liste}
    requetes_ = rejeu.get("requetes")
    connus = [r.get("id") for r in requetes_ or [] if isinstance(r, dict)]
    return [i for i in connus if isinstance(i, str) and RE_PROJET.fullmatch(i) and i in ids]


def contenus_rattaches(dossier_donnees: Path, rejeu: Mapping[str, Any]) -> dict[str, bytes]:
    """Les CSV des analyses rattachées d'une recette, lus dans `dossier_donnees` : `donnees/` d'une
    version (édition, restauration) ou `analyses/` (rejeu). Un CSV qui manque est ignoré : ses
    textes sont alors à revoir."""
    contenus: dict[str, bytes] = {}
    for i in ids_rattaches(rejeu):
        with contextlib.suppress(OSError, ErreurProjet):
            contenus[i] = sous(dossier_donnees, f"{i}.csv").read_bytes()
    return contenus


def _refus_repetition(a: rendu.Analyse, table: rendu.Table, colonne: str) -> str | None:
    """Spec 77 : ce qui interdit `repeter_par` sur cette analyse (sans nom de colonne ni valeur),
    ou `None`."""
    if a.id.startswith(rendu.PREFIXE_DECOMPOSITION):
        return "n'est pas possible sur une décomposition"
    if a.verrouillee or a.masquees:
        return "n'est pas possible sur une analyse verrouillée ou masquée"
    if not rendu.colonne_repetable(a, colonne):
        return "demande une colonne texte de l'analyse"
    if not 2 <= len(rendu.modalites(table, colonne)) <= config.MAX_REPETITIONS:
        return f"demande de 2 à {config.MAX_REPETITIONS} modalités"
    return None


def _refus_de_forme(chemin: str, d: Diapositive) -> list[str]:
    """Spec 77 : `n` hors de `top_n` ou hors de ses bornes, transformation ou répétition d'une
    diapositive à deux analyses. Aucun nom de colonne, aucune valeur."""
    lignes: list[str] = []
    if d.n is not None and d.transformation != "top_n":
        lignes.append(f"- {chemin} : n ne s'emploie qu'avec top_n.")
    elif d.n is not None and not 2 <= d.n <= config.MAX_CATEGORIES - 1:
        lignes.append(f"- {chemin} : top_n demande n de 2 à {config.MAX_CATEGORIES - 1}.")
    if d.analyses is not None and d.transformation is not None:
        lignes.append(
            f"- {chemin} : {d.transformation} ne s'applique pas à une diapositive à deux analyses."
        )
    return lignes


def _mesure_colonne(a: rendu.Analyse, mesure: str | None) -> rendu.Colonne | None:
    return rendu.mesure_colonne(a, mesure)


def _composition_resolue(d: Diapositive, a: rendu.Analyse) -> str:
    """La composition que `rendu` choisira pour cette analyse : demande du modèle encore
    candidate, sinon défaut de la règle."""
    r = rendu.regle(a, d.mesure)
    demandee = rendu.composition_canonique(d.composition)
    if demandee is not None and demandee in r.candidates:
        return demandee
    return r.candidates[0] if r.candidates else rendu.TABLEAU


def _comparaison_possible(
    d: Diapositive,
    tables_rendu: Mapping[str, rendu.Table],
    contrats_: Mapping[str, Any],
    metriques_: Sequence[Mapping[str, Any]],
    regles: requetes.Masquage,
) -> bool:
    ids = d.ids()
    if d.encadres or len(ids) != 2 or any(i not in tables_rendu for i in ids):
        return False
    a1 = rendu.analyse(ids[0], tables_rendu[ids[0]], contrats_, metriques_, regles)
    a2 = rendu.analyse(ids[1], tables_rendu[ids[1]], contrats_, metriques_, regles)
    if a1.verrouillee or a1.masquees or a2.verrouillee or a2.masquees:
        return False
    composition = _composition_resolue(d, a1)
    if composition == rendu.TABLEAU or composition != _composition_resolue(d, a2):
        return False
    m1, m2 = _mesure_colonne(a1, d.mesure), _mesure_colonne(a2, d.mesure)
    if m1 is None or m2 is None:
        return False
    if (m1.unite or "") != (m2.unite or ""):
        return False
    return bool(m1.unite) or m1.nom == m2.nom


# Gabarits dont `rendu` ne dessine aucun graphique : une `composition` n'y a pas de place.
GABARITS_SANS_GRAPHIQUE = ("synthese", "chiffre_heros", "recommandation")


def _gabarits_valides(
    d: Diapositive,
    tables_rendu: Mapping[str, rendu.Table],
    contrats_: Mapping[str, Any],
    metriques_: Sequence[Mapping[str, Any]],
    regles: requetes.Masquage,
    ids_support: set[str],
) -> list[str]:
    """Les gabarits possibles pour cette diapositive, d'après ses champs et la forme de ses
    analyses (même calcul pour le refus et pour les options de Jev). Une composition demandée
    exclut les gabarits qui ne dessinent aucun graphique : elle serait perdue sans un mot."""
    valides: list[str] = []
    encadres = d.encadres or []
    points = d.points or []
    ids = d.ids()
    if (d.analyse is not None or d.analyses is not None) and len(encadres) <= 2:
        preuve_ok = True
        if encadres:
            if d.analyses is not None or len(ids) != 1 or ids[0] not in tables_rendu:
                preuve_ok = False
            else:
                a = rendu.analyse(ids[0], tables_rendu[ids[0]], contrats_, metriques_, regles)
                if _composition_resolue(d, a) == "petits_multiples":
                    preuve_ok = False
        if preuve_ok:
            valides.append("preuve")
    if len(ids) == 1 and ids[0] in tables_rendu and d.analyse is not None and not encadres:
        a = rendu.analyse(ids[0], tables_rendu[ids[0]], contrats_, metriques_, regles)
        if rendu.heros_possible(a, d.mesure):
            valides.append("chiffre_heros")
    if (
        d.analyse is None
        and d.analyses is None
        and 3 <= len(encadres) <= 4
        and 2 <= len(points) <= 3
        and all(e.analyse and e.analyse in ids_support for e in encadres)
    ):
        valides.append("synthese")
    if _comparaison_possible(d, tables_rendu, contrats_, metriques_, regles):
        valides.append("comparaison")
    if (
        d.analyse is not None
        and 1 <= len(points) <= 3
        and len(encadres) == len(points)
        and all(e.colonne for e in encadres)
        and d.analyse in tables_rendu
        and rendu.analyse(
            d.analyse, tables_rendu[d.analyse], contrats_, metriques_, regles
        ).verrouillee
        is False
    ):
        valides.append("recommandation")
    if d.composition is not None:
        return [g for g in valides if g not in GABARITS_SANS_GRAPHIQUE]
    return valides


def _refus_encadres_disposition(
    d: Diapositive,
    tables_rendu: Mapping[str, rendu.Table],
    contrats_: Mapping[str, Any],
    metriques_: Sequence[Mapping[str, Any]],
    regles: requetes.Masquage,
) -> str | None:
    """Spec 78 : un encadré accepté doit être dessiné. Refus des dispositions et gabarits sans
    zone d'encadrés (deux graphiques, pleine largeur, héros, comparaison)."""
    if not d.encadres:
        return None
    if d.analyses is not None:
        return "les encadrés ne sont pas dessinés dans la disposition deux_graphiques."
    if d.analyse is not None and d.analyse in tables_rendu:
        a = rendu.analyse(d.analyse, tables_rendu[d.analyse], contrats_, metriques_, regles)
        if _composition_resolue(d, a) == "petits_multiples":
            return "les encadrés ne sont pas dessinés dans la disposition pleine_largeur."
    if d.gabarit in ("chiffre_heros", "comparaison"):
        return f"les encadrés ne sont pas dessinés avec le gabarit {d.gabarit}."
    return None


def _refus_encadres(
    chemin: str,
    d: Diapositive,
    tables_rendu: Mapping[str, rendu.Table],
    contrats_: Mapping[str, Any],
    metriques_: Sequence[Mapping[str, Any]],
    regles: requetes.Masquage,
    ids_support: set[str],
    hors_du_fil: Mapping[str, set[str]],
) -> list[str]:
    lignes: list[str] = []
    for k, e in enumerate(d.encadres or []):
        ou = f"{chemin}.encadres[{k}]"
        id_analyse = e.analyse or (d.analyse if len(d.ids()) <= 1 else None)
        if not id_analyse or id_analyse not in ids_support or id_analyse not in tables_rendu:
            lignes.append(
                f"- {ou} : analyse absente du support ; nomme une analyse de la diapositive, "
                "ou mets ce chiffre clé dans synthese."
            )
            continue
        noms, brutes = tables_rendu[id_analyse]
        a = rendu.analyse(id_analyse, (noms, brutes), contrats_, metriques_, regles)
        if a.verrouillee or regles.illisible:
            lignes.append(f"- {ou} : analyse verrouillée ou masquée.")
            continue
        if noms.count(e.colonne) != 1:
            lignes.append(f"- {ou} : colonne absente de l'analyse.")
            continue
        colonne = next(c for c in a.colonnes if c.nom == e.colonne)
        if colonne.sensible or e.colonne in a.masquees:
            lignes.append(f"- {ou} : colonne sensible ou masquée.")
            continue
        if e.colonne in hors_du_fil.get(id_analyse, set()):
            lignes.append(f"- {ou} : colonne qui ne vient d'aucune donnée (constante).")
            continue
        ligne = e.rang()
        if ligne == 0:
            lignes.append(f"- {ou} : ligne commence à 1 : ligne 0 n'existe pas.")
            continue
        if ligne < 1 or ligne > len(brutes):
            lignes.append(f"- {ou} : ligne hors de l'analyse ({len(brutes)} lignes).")
            continue
        indice = list(noms).index(e.colonne)
        cellule = str(brutes[ligne - 1][indice]) if indice < len(brutes[ligne - 1]) else ""
        if not RE_NOMBRE.fullmatch(cellule.strip()):
            lignes.append(f"- {ou} : cellule qui n'est pas un nombre.")
    return lignes


def _tables_rendu(contenus: dict[str, bytes]) -> dict[str, rendu.Table]:
    tables_rendu: dict[str, rendu.Table] = {}
    for id_analyse, contenu in contenus.items():
        with contextlib.suppress(ErreurProjet):
            tables_rendu[id_analyse] = requetes.tableau(contenu, id_analyse)
    return tables_rendu


def _diapositives(lue: DemandeSupport) -> list[tuple[str, Diapositive]]:
    return [
        (f"sections[{i}].diapositives[{j}]", d)
        for i, s in enumerate(lue.sections)
        for j, d in enumerate(s.diapositives)
    ]


def _controler_encadres(
    racine: Path,
    dossier: Path,
    lue: DemandeSupport,
    contenus: dict[str, bytes],
    rejeu: dict[str, Any] | None,
    regles: requetes.Masquage | None = None,
    hors_du_fil: Mapping[str, set[str]] | None = None,
) -> str:
    """Spec 85 (amende la 78) : le contenu mal formé des diapositives, jamais leur gabarit (le
    moteur le choisit). Points et encadrés (analyse, colonne, ligne, nombre, masquage) ; les
    encadrés en trop sont déjà retirés (`_retirer_encadres`). Aucun nom de colonne ni valeur dans
    les refus. `hors_du_fil` (spec 101) : les colonnes hors données des analyses du fil que le
    support ne montre pas."""
    if regles is None:
        regles = requetes.masquage(dossier, _sqls(rejeu, list(contenus)))
    contrats_, metriques_ = _contexte_rendu(racine, dossier)
    tables_rendu = _tables_rendu(contenus)
    presentes = set(tables_rendu)
    lignes: list[str] = []
    syntheses = [chemin for chemin, d in _diapositives(lue) if d.gabarit == "synthese"]
    lignes.extend(
        f"- {chemin} : une seule synthèse par support (déjà {syntheses[0]})."
        for chemin in syntheses[1:]
    )
    for chemin, d in _diapositives(lue):
        synthese = d.gabarit == "synthese"
        if not synthese and d.points is not None and not 1 <= len(d.points) <= 3:
            lignes.append(f"- {chemin}.points : 1 à 3 points attendus.")
        if not d.encadres:
            continue
        lignes.extend(
            _refus_encadres(
                chemin,
                d,
                tables_rendu,
                contrats_,
                metriques_,
                regles,
                presentes,
                hors_du_fil or {},
            )
        )
    if not lignes:
        return ""
    return "Support refusé, encadrés ou points mal formés :\n" + "\n".join(lignes)


def _encadres_ligne_zero(lue: DemandeSupport, tables_rendu: Mapping[str, rendu.Table]) -> None:
    """Spec 85 : sur une analyse d'une seule ligne, `ligne: 0` désigne cette ligne (le modèle
    compte à partir de 0). Sur plusieurs lignes, le refus le dira."""
    for _, d in _diapositives(lue):
        ids = d.ids()
        for e in d.encadres or []:
            id_analyse = e.analyse or (d.analyse if len(ids) <= 1 else None)
            table = tables_rendu.get(id_analyse or "")
            if e.ligne == 0 and table is not None and len(table[1]) == 1:
                e.ligne = 1


ENCADRES_RETIRES = "ENCADRES_RETIRES"
TRANSFORMATION_IGNOREE = "TRANSFORMATION_IGNOREE"
DIS_LE = "Dis-le à l'utilisateur."
LIGNE_DEJA_REPARE = "Déjà réparé par le moteur (il le refera au prochain appel) :"


def _encadres_dessines(d: Diapositive) -> tuple[int, str] | None:
    """Spec 85 (amendement) : `(encadrés que la diapositive dessine, pourquoi)`, `None` pour la
    synthèse (3 ou 4, tenus par le schéma)."""
    if d.gabarit == "synthese":
        return None
    if d.analyses is not None:
        return 0, "deux analyses"
    points = d.points or []
    # Comme `_recommandation_possible` : ni annexe ni répétition, sinon le gabarit reste preuve.
    if (
        len(d.encadres or []) > 2
        and 1 <= len(points) <= 3
        and d.annexe is not True
        and d.repeter_par is None
    ):
        return len(points), "autant que de points"
    return 2, "à côté d'un graphique"


def _retirer_encadres(lue: DemandeSupport, ombre: list[str] | None = None) -> list[str]:
    """Spec 85 (amendement) : garde les premiers encadrés que chaque diapositive dessine, dans
    l'ordre envoyé, et retire les autres (ni contrôlés, ni dessinés, ni gardés). Rend les lignes
    `ENCADRES_RETIRES` du retour de l'outil."""
    lignes: list[str] = []
    for chemin, d in _diapositives(lue):
        encadres = d.encadres or []
        dessin = _encadres_dessines(d)
        if dessin is None or len(encadres) <= dessin[0]:
            continue
        dessines, pourquoi = dessin
        retires = len(encadres) - dessines
        d.encadres = encadres[:dessines] or None
        if _actif_avert(ENCADRES_RETIRES, ombre):
            mot = "encadré retiré" if retires == 1 else "encadrés retirés"
            lignes.append(
                f"{ENCADRES_RETIRES} : {chemin}.encadres : {retires} {mot}, cette diapositive en "
                f"dessine {dessines} ({pourquoi}). Mets ces chiffres clés dans synthese. {DIS_LE}"
            )
    return lignes


def _transformation_interdite(a: rendu.Analyse) -> bool:
    """Les cas de sécurité de `rendu.transformer` : ils restent des refus."""
    return a.verrouillee or bool(a.masquees) or any(c.sensible for c in a.colonnes)


def _ignorer_transformations(
    lue: DemandeSupport,
    tables_rendu: Mapping[str, rendu.Table],
    contrats_: Mapping[str, Any],
    metriques_: Sequence[Mapping[str, Any]],
    regles: requetes.Masquage,
    ombre: list[str] | None = None,
) -> list[str]:
    """Spec 85 (amendement) : une transformation que l'analyse ne permet pas, ou demandée sur deux
    analyses, est retirée (`n` compris) et dite par une ligne `TRANSFORMATION_IGNOREE`. Une
    analyse verrouillée ou masquée, une répétition impossible ou un `n` mal formé restent aux
    contrôles, qui refusent."""
    lignes: list[str] = []
    for chemin, d in _diapositives(lue):
        demandee = d.transformation
        if demandee is None:
            continue
        if d.n is not None and (demandee != "top_n" or not 2 <= d.n <= config.MAX_CATEGORIES - 1):
            continue
        possibles: list[str] = []
        if d.analyses is not None:
            raison = "ne s'applique pas à une diapositive à deux analyses"
        else:
            if d.analyse is None or d.analyse not in tables_rendu:
                continue
            table = tables_rendu[d.analyse]
            a = rendu.analyse(d.analyse, table, contrats_, metriques_, regles)
            a_lire = [(a, table)]
            if d.repeter_par is not None:
                if _refus_repetition(a, table, d.repeter_par) is not None:
                    continue
                a_lire = [
                    (rendu.analyse(d.analyse, t, contrats_, metriques_, regles), t)
                    for t in (
                        rendu.sous_table(table, d.repeter_par, m)
                        for m in rendu.modalites(table, d.repeter_par)
                    )
                ]
            if any(_transformation_interdite(a_t) for a_t, _ in a_lire):
                continue
            raison = ""
            for a_t, t in a_lire:
                vue = rendu.transformer(a_t, t, contrats_, metriques_, demandee, d.n, d.mesure)
                if isinstance(vue, str):
                    raison = vue
                    possibles = rendu.transformations_possibles(
                        a_t, t, contrats_, metriques_, d.mesure
                    )
                    break
            if not raison:
                continue
        d.transformation = None
        d.n = None
        if _actif_avert(TRANSFORMATION_IGNOREE, ombre):
            liste = ", ".join(possibles) or "aucune"
            lignes.append(
                f"{TRANSFORMATION_IGNOREE} : {chemin} : {demandee} {raison} ; diapositive publiée "
                f"sans transformation (possibles : {liste}). {DIS_LE}"
            )
    return lignes


def _heros_ou_preuve(
    d: Diapositive,
    tables_rendu: Mapping[str, rendu.Table],
    contrats_: Mapping[str, Any],
    metriques_: Sequence[Mapping[str, Any]],
    regles: requetes.Masquage,
) -> bool:
    if (
        d.analyse is None
        or d.encadres
        or d.annexe is True
        or d.repeter_par is not None
        or d.transformation is not None
        or d.analyse not in tables_rendu
    ):
        return False
    a = rendu.analyse(d.analyse, tables_rendu[d.analyse], contrats_, metriques_, regles)
    return rendu.heros_possible(a, d.mesure)


def _recommandation_possible(
    d: Diapositive,
    tables_rendu: Mapping[str, rendu.Table],
    contrats_: Mapping[str, Any],
    metriques_: Sequence[Mapping[str, Any]],
    regles: requetes.Masquage,
) -> bool:
    points, encadres = d.points or [], d.encadres or []
    if d.analyse is None or d.annexe is True or d.repeter_par is not None:
        return False
    if not 1 <= len(points) <= 3 or len(encadres) != len(points):
        return False
    if d.analyse not in tables_rendu:
        return False
    a = rendu.analyse(d.analyse, tables_rendu[d.analyse], contrats_, metriques_, regles)
    return a.verrouillee is False


def _gabarits_du_moteur(
    lue: DemandeSupport,
    tables_rendu: Mapping[str, rendu.Table],
    contrats_: Mapping[str, Any],
    metriques_: Sequence[Mapping[str, Any]],
    regles: requetes.Masquage,
) -> tuple[dict[str, str], set[str]]:
    """Spec 85 : la table des gabarits, dans l'ordre, sur le contenu de chaque diapositive.
    `({chemin: gabarit}, chemins où héros et preuve sont tous deux possibles)` : là, Jev
    départage s'il est actif ; sinon `preuve`. Tous les gabarits restent candidats."""
    gabarits: dict[str, str] = {}
    heros: set[str] = set()
    for chemin, d in _diapositives(lue):
        if d.gabarit == "synthese":
            gabarits[chemin] = "synthese"
        elif d.analyses is not None:
            gabarits[chemin] = (
                "comparaison"
                if _comparaison_possible(d, tables_rendu, contrats_, metriques_, regles)
                else "preuve"
            )
        elif _recommandation_possible(d, tables_rendu, contrats_, metriques_, regles):
            gabarits[chemin] = "recommandation"
        else:
            gabarits[chemin] = "preuve"
            if _heros_ou_preuve(d, tables_rendu, contrats_, metriques_, regles):
                heros.add(chemin)
    return gabarits, heros


def _controler_transformations(
    racine: Path,
    dossier: Path,
    lue: DemandeSupport,
    contenus: dict[str, bytes],
    rejeu: dict[str, Any] | None,
    regles: requetes.Masquage | None = None,
) -> tuple[str, dict[str, rendu.Vue]]:
    """Spec 77 : le refus des transformations et des répétitions impossibles (chemin, exigence et
    transformations possibles, jamais un nom de colonne ni une valeur), sinon les tables
    transformées de chaque diapositive, par identité (`cle_table`)."""
    plies = [
        (f"sections[{i}].diapositives[{j}]", d)
        for i, s in enumerate(lue.sections)
        for j, d in enumerate(s.diapositives)
        if d.transformation is not None or d.n is not None or d.repeter_par is not None
    ]
    if not plies:
        return "", {}
    if regles is None:
        regles = requetes.masquage(dossier, _sqls(rejeu, list(contenus)))
    contrats_, metriques_ = _contexte_rendu(racine, dossier)
    tables = {i: requetes.tableau(c, i) for i, c in contenus.items()}
    vues: dict[str, rendu.Vue] = {}
    transformation: list[str] = []
    repetition: list[str] = []
    for chemin, d in plies:
        transformation += _refus_de_forme(chemin, d)
        if d.analyse is None:
            if d.repeter_par is not None:
                repetition.append(
                    f"- {chemin} : repeter_par ne s'applique pas à une diapositive à deux analyses."
                )
            continue
        table = tables[d.analyse]
        a = rendu.analyse(d.analyse, table, contrats_, metriques_, regles)
        a_lire = [(a, table)]
        if d.repeter_par is not None:
            motif = _refus_repetition(a, table, d.repeter_par)
            if motif is not None:
                repetition.append(f"- {chemin} : repeter_par {motif}.")
                continue
            sous_tables = [
                rendu.sous_table(table, d.repeter_par, m)
                for m in rendu.modalites(table, d.repeter_par)
            ]
            a_lire = [
                (rendu.analyse(d.analyse, t, contrats_, metriques_, regles), t) for t in sous_tables
            ]
        if d.transformation is None:
            continue
        for a_t, t in a_lire:
            vue = rendu.transformer(a_t, t, contrats_, metriques_, d.transformation, d.n, d.mesure)
            if isinstance(vue, str):
                possibles = rendu.transformations_possibles(a_t, t, contrats_, metriques_, d.mesure)
                liste = ", ".join(possibles) or "aucune"
                transformation.append(
                    f"- {chemin} : {d.transformation} {vue} (possibles : {liste})."
                )
                break
            cle = d.cle_transformee()
            if cle is not None:
                vues.setdefault(cle, vue)
    blocs = []
    if transformation:
        blocs.append("Support refusé, transformation impossible :\n" + "\n".join(transformation))
    if repetition:
        blocs.append("Support refusé, répétition impossible :\n" + "\n".join(repetition))
    return "\n".join(blocs), vues


def _tables_des_vues(
    vues: Mapping[str, rendu.Vue], hors: dict[str, set[str]]
) -> dict[str, list[dict[str, str]]]:
    """Les lignes de chaque table transformée, sans les colonnes hors données (spec 28) : une
    colonne produite l'est quand sa mesure d'origine l'est."""
    sortie: dict[str, list[dict[str, str]]] = {}
    for cle, vue in vues.items():
        exclues = set(hors.get(cle.split(SEPARATEUR_TABLE)[0], set()))
        if vue.source in exclues and vue.produite is not None:
            exclues.add(vue.produite)
        gardees = [
            (k, nom)
            for k, nom in enumerate(vue.colonnes)
            if nom not in exclues and vue.colonnes.count(nom) == 1
        ]
        sortie[cle] = [{nom: ligne[k] for k, nom in gardees} for ligne in vue.lignes]
    return sortie


def _nombres_repetes(diapositive: Diapositive, nom: str) -> list[str]:
    """Spec 77 : un texte d'une diapositive répétée ne porte aucun nombre à prouver, il ne vaudrait
    pas pour chaque modalité."""
    textes = (
        ("titre", diapositive.titre),
        ("sous_titre", diapositive.sous_titre),
        ("mesure", diapositive.mesure),
        ("commentaire", diapositive.commentaire),
    )
    return [
        f"- {nom}.{champ} : le nombre {n} ne vaut pas pour chaque modalité d'une diapositive "
        "répétée. Retire-le."
        for champ, texte in textes
        for n in nombres_non_verifies(texte or "", [])
    ]


def _nombre_lisible(valeur: Decimal) -> str:
    """Une cellule écrite pour le modèle : entier sans décimale, sinon virgule décimale."""
    if valeur == valeur.to_integral_value():
        return str(int(valeur))
    return format(valeur.normalize(), "f").replace(".", ",")


def _cellules_proches(
    nombre: str, colonnes: Mapping[str, Sequence[Decimal]]
) -> tuple[list[Decimal], tuple[Decimal, Decimal] | None]:
    """Spec 85 : les deux cellules les plus proches de `nombre` (toutes échelles de son suffixe),
    et la paire `(A, B)` d'une même colonne dont l'écart donne `nombre`, s'il y en a une."""
    try:
        trouve = RE_NOMBRE.fullmatch(nombre.strip())
    except (re.error, TypeError):
        trouve = None
    lu = chiffres._lu(trouve) if trouve is not None else None
    if lu is None:
        return [], None
    ecrit = lu.attendu.scaleb(-lu.precision)

    def distance(valeur: Decimal) -> Decimal:
        return min(abs(valeur.scaleb(-e) - ecrit) for e in lu.echelles)

    valeurs = list(dict.fromkeys(v for cellules in colonnes.values() for v in cellules))
    proches = sorted(valeurs, key=distance)[:2]
    ecart: tuple[Decimal, Decimal] | None = None
    for cellules in colonnes.values():
        uniques = list(dict.fromkeys(cellules))[: config.MAX_LIGNES_ECART_REFUS]
        for k, a in enumerate(uniques):
            for b in uniques[k + 1 :]:
                grand, petit = (a, b) if a >= b else (b, a)
                if grand != petit and chiffres._echelle(lu, grand - petit) is not None:
                    ecart = (grand, petit)
                    break
            if ecart is not None:
                break
        if ecart is not None:
            break
    return proches, ecart


def _controler_chiffres(
    demande: DemandeSupport,
    perimetre: Perimetre,
    documents: citations.Documents | None = None,
    annees: Mapping[str, set[str]] | None = None,
    citables: Mapping[str, Mapping[str, Sequence[Decimal]]] | None = None,
) -> str:
    """Les nombres non retrouvés des textes libres du support, ou une chaîne vide.

    Contre les analyses de la diapositive : commentaire, sous-titre, mesure. Contre toutes les
    analyses du support : titre et sous-titre du support, titres de section, conclusion. Les
    titres de diapositive sont contrôlés par `_controler_regles` (spec 55,
    `TITLE_NUMBER_UNVERIFIED`). Spec 101 : `perimetre` y ajoute les seuils, les nombres de méthode
    et les analyses rattachées ; un refus ne cite que les analyses du texte, jamais une autre.

    Spec 51 : un nombre d'un texte citable (commentaire, sous-titres, conclusion) que la phrase
    couvre d'un repère `@id` valide (`documents`) est une citation, pas un refus.

    Spec 85 : chaque ligne porte le chemin du texte. `annees` (`{id: années de son id, de sa
    description ou de son SQL}`) laisse passer ces années dans un point de la diapositive.
    `citables` (`{id: {colonne: cellules}}`, colonnes ni sensibles ni masquées) donne les deux
    valeurs les plus proches d'un nombre refusé, et la forme « A contre B » d'un écart.
    """
    conseil = (
        "Si une requête le calcule, cite cette analyse sur la diapositive ; sinon retire-le "
        "(`interroger` pour le calculer)."
    )
    if documents is not None and documents.charges:
        conseil += " Ou cite son document par @id s'il en vient."
    annees = annees or {}
    citables = citables or {}
    problemes: list[str] = []

    def aide(n: str, ids: Sequence[str]) -> str:
        colonnes = {
            f"{i}.{colonne}": cellules
            for i in ids
            for colonne, cellules in (citables.get(i) or {}).items()
        }
        proches, ecart = _cellules_proches(n, colonnes)
        sortie = ""
        if proches:
            sortie += (
                " Valeurs les plus proches : " + " et ".join(map(_nombre_lisible, proches)) + "."
            )
        if ecart is not None:
            a, b = (_nombre_lisible(v) for v in ecart)
            sortie += f" C'est l'écart de deux cellules : écris « {a} contre {b} »."
        return sortie

    def ligne(ou: str, n: str, dans: str, ids: Sequence[str], refus: str = "") -> str:
        return (
            f"- {ou} : le nombre {n} ne se retrouve pas dans {dans}.{aide(n, ids)} {refus}{conseil}"
        )

    def controler(
        texte: str | None, ou: str, ids: list[str] | None, dans: str, citable: bool = False
    ):
        propres, contexte = perimetre.de(ou, ids)
        if citable and documents is not None and texte and citations.RE_REPERE.search(texte):
            absents = [
                e
                for e in citations.preuves(
                    texte, propres, documents, citable=True, contexte=contexte
                )
                if e["etat"] == "absent"
            ]
            vus: set[str] = set()
            for e in absents:
                if e["nombre"] not in vus:
                    vus.add(e["nombre"])
                    refus = f"{e['refus']} " if e.get("refus") else ""
                    problemes.append(ligne(ou, e["nombre"], dans, list(propres), refus))
            return
        problemes.extend(
            ligne(ou, n, dans, list(propres))
            for n in nombres_non_verifies(texte or "", list(propres.values()), contexte)
        )

    def nombres_de_point(
        texte: str,
        propres: dict[str, list[dict[str, str]]],
        contexte: chiffres.Contexte,
        permises: set[str],
    ) -> list[str]:
        """Un point ne laisse passer une année que si une cellule de sa diapositive la donne,
        ou (spec 85) si l'id, la description ou le SQL d'une analyse de la diapositive la porte."""
        absents = nombres_non_verifies(texte, list(propres.values()), contexte)
        valeurs: list[float] = []
        for lignes in propres.values():
            for ligne_ in lignes:
                for cellule in ligne_.values():
                    n = rendu._nombre(str(cellule))
                    if n is not None:
                        valeurs.append(n)
        for entree in chiffres.preuves(texte, propres):
            if entree.get("etat") == "exempte" and entree.get("raison") == chiffres.RAISON_ANNEE:
                nombre = rendu._nombre(entree["nombre"])
                if entree["nombre"] in permises:
                    continue
                if nombre is not None and nombre not in valeurs and entree["nombre"] not in absents:
                    absents.append(entree["nombre"])
        return absents

    support = "les analyses du support"
    controler(demande.titre, "titre", None, support)
    controler(demande.sous_titre, "sous_titre", None, support, citable=True)
    for i, section in enumerate(demande.sections):
        controler(section.titre, f"sections[{i}].titre", None, support)
        for j, diapositive in enumerate(section.diapositives):
            ids = diapositive.ids()
            prouvants = diapositive.perimetre()
            dans = ", ".join(ids)
            base = f"sections[{i}].diapositives[{j}]"
            if diapositive.repeter_par is not None:
                problemes.extend(_nombres_repetes(diapositive, base))
                continue
            controler(diapositive.sous_titre, f"{base}.sous_titre", prouvants, dans, citable=True)
            controler(diapositive.mesure, f"{base}.mesure", prouvants, dans)
            controler(diapositive.commentaire, f"{base}.commentaire", prouvants, dans, citable=True)
            portees = [*ids, *(e.analyse for e in diapositive.encadres or [] if e.analyse)]
            permises = {a for k in portees for a in annees.get(k, set())}
            for k, point in enumerate(diapositive.points or []):
                ou = f"{base}.points[{k}]"
                if citations.RE_REPERE.search(point):
                    controler(point, ou, prouvants, dans, citable=True)
                    continue
                propres, contexte = perimetre.de(ou, prouvants)
                problemes.extend(
                    ligne(ou, n, dans, list(propres))
                    for n in nombres_de_point(point, propres, contexte, permises)
                )
    for k, action in enumerate(demande.conclusion):
        controler(action, f"conclusion[{k}]", None, support, citable=True)
    if not problemes:
        return ""
    return "Support refusé, chiffres non vérifiés :\n" + "\n".join(problemes)


def _controler_peremption(
    dossier: Path, ids: list[str], en_cause: dict[str, list[str]] | None = None
) -> str:
    """Spec 22 : les analyses citées calculées sur un ancien dépôt de leur source, ou une
    chaîne vide. Le correctif revient au modèle : il doit voir le nouveau résultat."""
    en_cause = perimees(dossier) if en_cause is None else en_cause
    if not any(i in en_cause for i in ids):
        return ""
    profils = profils_des_sources(dossier)

    def cause(table: str) -> str:
        if table not in profils:
            return f"source {table} supprimée"
        if empreinte_source(dossier, table, profils[table]) is None:
            return f"source {table} illisible"  # présente, mais son CSV ne se lit pas
        return f"source {table} redéposée"

    lignes = [f"- {i} ({', '.join(map(cause, en_cause[i]))})" for i in ids if i in en_cause]
    return (
        "Support refusé, analyses périmées :\n"
        + "\n".join(lignes)
        + "\nRelance la requête avec `interroger` (même id), puis recompose."
    )


# Spec 22 : une adresse (`http://`, `https://`, `www.`) ou la cible d'un lien Markdown.
RE_ADRESSE = re.compile(
    r"\[[^\]\n]*\]\(([^)\n]*)\)|(?:https?://|www\.)[^\s<>\"'()\[\]]+", re.IGNORECASE
)
# Ponctuation de la phrase collée à la fin d'une adresse nue (« Voir https://x.test. »).
PONCTUATION_FINALE = ".,;:!?»"


def _adresses(texte: str) -> list[str]:
    return [
        (m[1] if m[1] is not None else m[0].rstrip(PONCTUATION_FINALE)).strip()
        for m in RE_ADRESSE.finditer(texte)
    ]


def _controler_adresses(demande: DemandeSupport, tables: dict[str, list[dict[str, str]]]) -> str:
    """Spec 22 : les textes du modèle qui portent une adresse qui n'est pas, à elle seule, une
    cellule d'une analyse citée (espaces de bord retirés), ou une chaîne vide.
    L'édition (`modifier_textes`, décision 0006) ne passe pas par ici."""
    # Cellule entière seulement : une adresse au milieu d'une phrase d'une cellule est la forme
    # d'une consigne injectée, elle ne rend pas l'adresse permise.
    permises = {
        cellule.strip()
        for lignes in tables.values()
        for ligne in lignes
        for cellule in ligne.values()
        if isinstance(cellule, str) and cellule.strip()
    }
    fautifs = [
        f"- {chemin} : « {texte} »"
        for chemin, texte, _ in _entrees(demande, mesures=True)
        if any(not a or a not in permises for a in _adresses(texte))
    ]
    if not fautifs:
        return ""
    return "Support refusé, adresse non tirée des données :\n" + "\n".join(fautifs) + "\nRetire-la."


# --- Spec 55 : contrôles repris de kit-charts ---------------------------------------------------

TITRE_NON_VERIFIE = "TITLE_NUMBER_UNVERIFIED"
UNITES_LISIBLES = {"caracteres": "caractères", "mots": "mots"}


def nombre_de_mots(texte: str) -> int:
    """Les mots d'un texte, séparés par des blancs : même compte à la composition, à l'édition et
    dans l'interface."""
    return len(texte.split())


def _genre(chemin: str) -> str | None:
    """`titre` (support, section, diapositive), `commentaire`, `action` (dont un point),
    ou `None` (sous-titre, mesure) : les champs qui ont une limite de la spec 55."""
    trouve = RE_CHEMIN.fullmatch(chemin)
    if trouve is None:
        return None
    if trouve["action"] is not None or trouve["point"] is not None:
        return "action"
    champ = trouve["support"] or trouve["champ"] or "titre"
    return champ if champ in ("titre", "commentaire") else None


def _limites(genre: str) -> tuple[str, int, str, int, str, str]:
    """`(code bloquant, maximum, code d'avertissement, seuil, unité, nom)` d'un genre de champ,
    lus dans `config` à l'appel."""
    if genre == "titre":
        return (
            "TITRE_TROP_LONG",
            config.MAX_TITRE_CARACTERES,
            "TITRE_LONG",
            config.AVERT_TITRE_CARACTERES,
            "caracteres",
            "Titre",
        )
    if genre == "commentaire":
        return (
            "COMMENTAIRE_TROP_LONG",
            config.MAX_COMMENTAIRE_MOTS,
            "COMMENTAIRE_LONG",
            config.AVERT_COMMENTAIRE_MOTS,
            "mots",
            "Commentaire",
        )
    return (
        "ACTION_TROP_LONGUE",
        config.MAX_ACTION_MOTS,
        "ACTION_LONGUE",
        config.AVERT_ACTION_MOTS,
        "mots",
        "Action",
    )


def _taille(texte: str, unite: str) -> int:
    return len(texte) if unite == "caracteres" else nombre_de_mots(texte)


def _trop_long(chemin: str, texte: str) -> tuple[str, str, str] | None:
    """`(code, correction, constat sans texte)` d'un texte au-delà de sa limite bloquante, ou
    `None`."""
    genre = _genre(chemin)
    if genre is None:
        return None
    code, maximum, _, seuil, unite, nom = _limites(genre)
    taille = _taille(texte, unite)
    if taille <= maximum:
        return None
    lisible = UNITES_LISIBLES[unite]
    constat = f"{chemin} : {nom} de {taille} {lisible}, {maximum} au plus"
    return (
        code,
        f"{constat} ({code}). Correctif : le raccourcir, {seuil} {lisible} au plus de préférence.",
        constat,
    )


def _controler_regles(
    lue: DemandeSupport,
    perimetre: Perimetre,
    ombre: list[str] | None = None,
) -> list[tuple[str, str, str]]:
    """`(code, correction, constat)` des règles de la spec 55 enfreintes : nombre d'un titre de
    diapositive absent de ses analyses (un titre ne cite pas de document et aucune autre analyse ne
    le prouve ; un seuil tenu y passe, spec 101), texte trop long, trop de diapositives `cle`. La
    correction, rendue au modèle, cite le texte ; le constat, qui peut aller dans la fiche, ne cite aucun texte."""
    trouvees: list[tuple[str, str, str]] = []
    for i, section in enumerate(lue.sections):
        for j, diapositive in enumerate(section.diapositives):
            ids = diapositive.ids()
            chemin = f"sections[{i}].diapositives[{j}].titre"
            repere = " Un repère @id n'y vaut pas citation." if "@" in diapositive.titre else ""
            propres, contexte = perimetre.de(chemin, diapositive.perimetre())
            trouvees.extend(
                (
                    TITRE_NON_VERIFIE,
                    f"{chemin} : le nombre {n} du titre « {diapositive.titre} » ne se retrouve "
                    f"pas dans {', '.join(ids)} ({TITRE_NON_VERIFIE}). Calcule-le par une "
                    f"requête (`interroger`) ou retire-le.{repere}",
                    f"{chemin} : un nombre du titre ne se retrouve pas dans ses analyses",
                )
                for n in nombres_non_verifies(diapositive.titre, list(propres.values()), contexte)
            )
    for chemin, texte, _ in _entrees(lue):
        depasse = _trop_long(chemin, texte)
        if depasse is not None:
            trouvees.append(depasse)
    cles = sum(d.cle is True for s in lue.sections for d in s.diapositives)
    if cles > config.MAX_CLES:
        constat = f"support : {cles} diapositives `cle`, {config.MAX_CLES} au plus"
        trouvees.append(
            (
                "TROP_DE_CLES",
                f"{constat} (TROP_DE_CLES). Correctif : garder `cle` pour le fil rouge seulement.",
                constat,
            )
        )
    return [t for t in trouvees if _actif_avert(t[0], ombre)]


def _avertissements_textes(
    lue: DemandeSupport,
    perimetre: Perimetre,
    ombre: list[str] | None = None,
    construite: str | None = None,
) -> list[str]:
    """Avertissements de la spec 55 (le support est publié) : règles retirées de
    `REGLES_BLOQUANTES`, textes longs, section chargée, analyse en double, titre-sujet. Aucun
    ne cite un texte du support : la fiche ne porte pas de valeur (spec 29)."""
    vus: set[str] = set()
    sortie: list[str] = []
    for code, _, constat in _controler_regles(lue, perimetre, ombre):
        if code not in config.REGLES_BLOQUANTES and constat not in vus:
            vus.add(constat)  # un titre à deux nombres absents n'avertit qu'une fois
            sortie.append(f"{code} : {constat}.")
    for chemin, texte, _ in _entrees(lue):
        genre = _genre(chemin)
        # Spec 85 : la synthèse construite reprend des titres déjà avertis.
        if genre is None or (construite is not None and chemin.startswith(f"{construite}.")):
            continue
        _, maximum, code, seuil, unite, nom = _limites(genre)
        taille = _taille(texte, unite)
        if seuil < taille <= maximum and _actif_avert(code, ombre):
            lisible = UNITES_LISIBLES[unite]
            sortie.append(f"{code} : {chemin} : {nom} de {taille} {lisible}, {seuil} au plus.")
    vues: dict[str, str] = {}
    for i, section in enumerate(lue.sections):
        preuves = sum(  # annexes et synthèse à part
            d.annexe is not True and d.gabarit != "synthese" for d in section.diapositives
        )
        if preuves > config.AVERT_PREUVES_SECTION and _actif_avert("SECTION_LONGUE", ombre):
            sortie.append(
                f"SECTION_LONGUE : sections[{i}] : {preuves} diapositives de "
                f"preuve, {config.AVERT_PREUVES_SECTION} au plus. Scinde la section ou passe des "
                "diapositives en annexe."
            )
        for j, diapositive in enumerate(section.diapositives):
            chemin = f"sections[{i}].diapositives[{j}]"
            # Une synthèse cite par construction les analyses du support : jamais en double.
            if diapositive.gabarit != "synthese":
                for id_analyse in dict.fromkeys(diapositive.ids()):
                    if id_analyse in vues:
                        if _actif_avert("ANALYSE_EN_DOUBLE", ombre):
                            sortie.append(
                                f"ANALYSE_EN_DOUBLE : {chemin} : l'analyse {id_analyse} est déjà "
                                f"montrée par {vues[id_analyse]}."
                            )
                    else:
                        vues[id_analyse] = chemin
            if (
                diapositive.gabarit != "synthese"  # spec 85 : titre fixe, écrit par le moteur
                and not RE_NOMBRE.search(diapositive.titre)
                and not sens.porte_un_constat(diapositive.titre)
                and _actif_avert("TITRE_SUJET", ombre)
            ):
                sortie.append(
                    f"TITRE_SUJET : {chemin}.titre : ni nombre ni verbe de constat. Écris ce que "
                    "montre l'analyse."
                )
    return sortie


def _contexte_rendu(racine: Path, dossier: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Contrats des sources et métriques du projet pour `rendu.resoudre` ; ce qui ne se lit pas
    est laissé vide (une édition ou une restauration ne se refuse pas pour autant)."""
    sortie: dict[str, Any] = {}
    with contextlib.suppress(Exception):
        for table in profils_des_sources(dossier):
            with contextlib.suppress(Exception):
                sortie[table] = contrats.contrat_de(dossier, table)
    try:
        lues = metriques.lire(racine, dossier.name)
    except Exception:
        lues = []
    return sortie, lues


def _sans_intention_de(diapositive: dict[str, Any]) -> dict[str, Any]:
    sortie = {k: v for k, v in diapositive.items() if k != "intention"}
    if diapositive.get("intention") == "correlation" and "composition" not in sortie:
        sortie["composition"] = "nuage"
    return sortie


def sans_intention(demande: Any) -> Any:
    """Spec 76 : une demande de `rejeu.json` écrite avant la spec porte `intention` sur chaque
    diapositive ; le champ est retiré avant validation (il n'est plus dans le schéma). Spec 77 :
    `intention: correlation` désigne la composition `nuage`."""
    if not isinstance(demande, dict):
        return demande
    copie = dict(demande)
    sections = copie.get("sections")
    if not isinstance(sections, list):
        return copie
    copie["sections"] = [
        {
            **section,
            "diapositives": [
                _sans_intention_de(diapositive) if isinstance(diapositive, dict) else diapositive
                for diapositive in (section.get("diapositives") or [])
            ],
        }
        if isinstance(section, dict)
        else section
        for section in sections
    ]
    return copie


def _analyse_ecrite(racine: Path, projet: str, id_analyse: str) -> rendu.Analyse:
    """L'analyse écrite telle que la règle la lit, après masquage."""
    dossier = projet_existant(racine, projet)
    contenu = sous(dossier, "analyses", f"{id_analyse}.csv").read_bytes()
    table = requetes.tableau(contenu, id_analyse)
    sql = _meta(dossier, id_analyse).get("sql")
    regles = requetes.masquage(dossier, {id_analyse: sql if isinstance(sql, str) else None})
    contrats_, metriques_ = _contexte_rendu(racine, dossier)
    return rendu.analyse(id_analyse, table, contrats_, metriques_, regles)


def graphiques_possibles(racine: Path, projet: str, id_analyse: str) -> str:
    """Spec 76 : les compositions possibles d'une analyse écrite, dans l'ordre de la règle, ou
    « tableau seul ». Calculée après masquage, sans mesure (la première)."""
    try:
        r = rendu.regle(_analyse_ecrite(racine, projet, id_analyse))
    except Exception:
        return "tableau seul."
    if not r.candidates or r.candidates == [rendu.TABLEAU]:
        return "tableau seul."
    return ", ".join(r.candidates) + "."


def graphiques_une_mesure(racine: Path, projet: str, id_analyse: str) -> list[str]:
    """Spec 80 : les compositions qu'une analyse à une seule de ses mesures ouvrirait en plus
    (noms seulement), vide si l'analyse n'a qu'une mesure ou ne se lit pas."""
    try:
        return rendu.compositions_une_mesure(_analyse_ecrite(racine, projet, id_analyse))
    except Exception:
        return []


def _resoudre(
    racine: Path,
    dossier: Path,
    demande: dict[str, Any],
    contenus: dict[str, bytes],
    regles: requetes.Masquage,
    marque: dict[str, Any] | None,
    compositions: dict[str, str] | None = None,
    origines: dict[str, str] | None = None,
    mesures: dict[str, list[str]] | None = None,
    gabarits: dict[str, str] | None = None,
    mises_en_avant: dict[str, str | None] | None = None,
    mesures_forcees: set[str] | None = None,
) -> dict[str, Any] | None:
    """Spec 55 : le contenu de `support.json` pour `demande` (déjà réécrite pour l'affichage),
    ou `None` si le moteur ne sait pas la résoudre."""
    try:
        tables = {i: requetes.tableau(c, i) for i, c in contenus.items()}
        contrats_, metriques_ = _contexte_rendu(racine, dossier)
        return rendu.resoudre(
            demande,
            tables,
            contrats_,
            metriques_,
            regles,
            marque,
            compositions,
            origines,
            mesures,
            gabarits,
            mises_en_avant,
            mesures_forcees,
        )
    except Exception:
        return None


def _sans_modalites(phrase: str, valeurs: Sequence[str]) -> str:
    """Remplace chaque modalité d'une catégorie par « X » dans une phrase envoyée à Jev (même
    traitement que les nombres par `sens.sans_nombres`)."""
    for valeur in sorted({v.strip() for v in valeurs if v.strip()}, key=len, reverse=True):
        phrase = re.sub(rf"(?<!\w){re.escape(valeur)}(?!\w)", "X", phrase, flags=re.IGNORECASE)
    return phrase


def _modalites_sources(dossier: Path) -> list[str]:
    """Les valeurs connues du profil pour les colonnes texte des sources : une modalité
    écartée par un filtre de l'analyse ne doit pas partir quand même chez Jev."""
    sortie: list[str] = []
    for profil in profils_des_sources(dossier).values():
        for colonne in profil.get("colonnes") or []:
            if not isinstance(colonne, Mapping) or colonne.get("type") != "texte":
                continue
            exemples = colonne.get("exemples")
            if isinstance(exemples, list):
                sortie.extend(str(v) for v in exemples if isinstance(v, str))
    return sortie


def _forme_de_l_utilisateur(
    forme: str | None,
    resolu: dict[str, Any],
    essayer: Callable[[dict[str, str]], dict[str, Any] | None] | None = None,
) -> tuple[dict[str, str], str | None, str | None]:
    """Spec 85 : `(compositions imposées, ligne du retour, chemin de la diapositive)` pour la
    forme nommée par l'utilisateur. Retenue sur la première diapositive (hors annexes) dont un
    graphique l'admet, pour les graphiques qui l'admettent ; sinon la candidate la plus proche est dessinée sur la première
    diapositive à graphique, et la ligne dit la forme demandée, pourquoi elle est impossible
    (phrase de la spec 80) et la forme retenue, pour que le modèle l'annonce.

    `essayer` résout le support avec des compositions imposées par l'utilisateur : une forme à une
    mesure que l'analyse entière n'ouvre pas est retenue sur la première diapositive où elle tient
    réduite à la mesure de la diapositive (`rendu.regle_de_la_forme`), sans ligne « impossible »."""
    if forme is None:
        return {}, None, None
    diapositives = [
        (
            str(d.get("chemin")),
            [g for g in d.get("graphiques") or [] if isinstance(g, dict)],
            bool(d.get("encadres")),
        )
        for d in resolu.get("diapositives") or []
        if isinstance(d, dict) and d.get("annexe") is not True
    ]
    diapositives = [x for x in diapositives if x[1]]

    def possibles(g: Mapping[str, Any], encadres: bool) -> list[str]:
        # Des petits multiples prennent toute la largeur : un encadré n'y serait pas dessiné.
        return [c for c in g.get("candidates") or [] if not (encadres and c == "petits_multiples")]

    for chemin, graphiques, encadres in diapositives:
        admis = [g for g in graphiques if forme in possibles(g, encadres)]
        if admis:
            return {str(g["chemin"]): forme for g in admis}, None, chemin
    if not diapositives:
        return {}, f"Forme demandée par l'utilisateur : {forme}, sans graphique à dessiner.", None
    if essayer is not None:
        essai = essayer(
            {
                str(g["chemin"]): forme
                for _, graphiques, encadres in diapositives
                for g in graphiques
                if not (encadres and forme == "petits_multiples")
            }
        )
        obtenus = _graphiques(essai) if essai is not None else {}
        for chemin, graphiques, _ in diapositives:
            admis = [
                g
                for g in graphiques
                if obtenus.get(str(g["chemin"]), {}).get("composition") == forme
                and obtenus[str(g["chemin"])].get("choisie_par") == "utilisateur"
            ]
            if admis:
                return {str(g["chemin"]): forme for g in admis}, None, chemin
    chemin, graphiques, encadres = diapositives[0]
    communes = [
        c
        for c in possibles(graphiques[0], encadres)
        if all(c in possibles(g, encadres) for g in graphiques)
    ]
    retenue = rendu.composition_proche(forme, communes)
    raison = _formes_attendues().get(forme)
    pourquoi = f" ({forme} demande {raison})" if raison else ""
    ligne = (
        f"Forme demandée par l'utilisateur : {forme} n'est pas possible pour {chemin}{pourquoi} ; "
        f"{retenue} est dessinée à la place. Dis-le à l'utilisateur."
    )
    return {str(g["chemin"]): retenue for g in graphiques}, ligne, chemin


def entree_de_forme(
    chemin: str,
    titre: str,
    mesure: str | None,
    options: list[str],
    analyses: Sequence[rendu.Analyse],
    graphiques: Sequence[Mapping[str, Any]],
    regles: requetes.Masquage,
    modalites_sources: Sequence[str],
) -> dict[str, Any] | None:
    """Specs 56 et 112 : ce que Jev reçoit pour choisir une forme (`decisions.choisir_compositions`),
    sans nombre ni modalité. `None` si un texte nomme une valeur sensible : la question n'est pas
    posée. `graphiques` : ceux que la règle dessine de ces `analyses` ; sans `mesure`, la première
    dessinée."""
    encodages = [e for g in graphiques if isinstance(e := g.get("encodage"), Mapping)]
    valeurs = (encodages[0].get("valeurs") if encodages else None) or []
    mesure = mesure or (str(valeurs[0]) if valeurs else "")
    colonnes = [c for a in analyses for c in a.colonnes]
    # Jev reçoit aussi les noms de colonnes : un alias peut porter une valeur sensible.
    if any(
        sens.nomme_une_valeur(t, regles.valeurs)
        for t in (titre, mesure, *(c.nom for c in colonnes))
    ):
        return None
    categories = {e.get("categorie") for e in encodages if isinstance(e.get("categorie"), str)}
    modalites = [
        *modalites_sources,
        *(
            cellule
            for colonne in colonnes
            if colonne.type == "texte" or colonne.nom in categories
            for cellule in colonne.cellules
        ),
    ]
    return {
        "chemin": chemin,
        "options": options,
        "titre": sens.sans_nombres(_sans_modalites(titre, modalites)),
        "mesure": sens.sans_nombres(_sans_modalites(mesure, modalites)),
        "colonnes": [{"nom": c.nom, "type": c.type} for c in colonnes],
        "lignes": max((a.lignes for a in analyses), default=0),
    }


def _composer_par_jev(
    racine: Path,
    dossier: Path,
    lue: DemandeSupport,
    resolu: dict[str, Any],
    contenus: dict[str, bytes],
    regles: requetes.Masquage,
    classifieur: Any,
    heros: set[str] | None = None,
) -> tuple[dict[str, str], dict[str, str], dict[str, str], dict[str, str]]:
    """Specs 56 et 78 : `(compositions, origines, gabarits, origines_gabarits)` que Jev
    impose, en mode `actif` et à confiance suffisante. Les questions de composition et de
    gabarit partent dans les mêmes requêtes. Chaque réponse est journalisée (événement `jev`,
    sans titre ni valeur). Toute panne : rien.

    Spec 85 : Jev ne départage les gabarits que sur `heros`, les diapositives où la table des
    gabarits admet chiffre héros et preuve ; ailleurs, la table a tranché."""
    mode_composition = decisions.mode("composition")
    mode_gabarit = decisions.mode("gabarit")
    if (
        classifieur is None
        or (mode_composition == "coupe" and mode_gabarit == "coupe")
        or regles.illisible
    ):
        return {}, {}, {}, {}
    try:
        diapositives = {
            f"sections[{i}].diapositives[{j}]": d
            for i, s in enumerate(lue.sections)
            for j, d in enumerate(s.diapositives)
        }
        tables = {i: requetes.tableau(c, i) for i, c in contenus.items()}
        contrats_, metriques_ = _contexte_rendu(racine, dossier)
        modalites_sources = _modalites_sources(dossier)
        entrees: list[dict[str, Any]] = []
        defauts: list[tuple[list[str], str]] = []
        if mode_composition != "coupe":
            groupes: dict[str, list[tuple[str, Mapping[str, Any]]]] = {}
            for chemin, graphique in _graphiques(resolu).items():
                parent = chemin.rsplit(".graphiques[", 1)[0]
                groupes.setdefault(parent, []).append((chemin, graphique))
            for parent, items in groupes.items():
                diapositive = diapositives.get(parent)
                if (
                    diapositive is None
                    or diapositive.composition is not None
                    or diapositive.repeter_par
                    is not None  # spec 77 : Jev ne choisit pas pour une répétition
                ):
                    continue
                options_par = [
                    [
                        c
                        for c in g.get("candidates") or []
                        if c != rendu.TABLEAU
                        and not (diapositive.encadres and c == "petits_multiples")
                    ]
                    for _, g in items
                ]
                # Une comparaison ne reçoit qu'une composition commune à ses deux graphiques.
                options = [
                    o for o in options_par[0] if all(o in autres for autres in options_par[1:])
                ]
                ids_analyse = list(dict.fromkeys(str(g.get("analyse")) for _, g in items))
                if len(options) < 2 or not ids_analyse or any(i not in tables for i in ids_analyse):
                    continue
                analyses = [
                    rendu.analyse(i, tables[i], contrats_, metriques_, regles) for i in ids_analyse
                ]
                premier_chemin, premier_graphique = items[0]
                entree = entree_de_forme(
                    premier_chemin,
                    diapositive.titre,
                    diapositive.mesure,
                    options,
                    analyses,
                    [g for _, g in items],
                    regles,
                    modalites_sources,
                )
                if entree is None:
                    continue
                entrees.append(entree)
                defauts.append(
                    ([chemin for chemin, _ in items], str(premier_graphique.get("composition")))
                )
        entrees_gabarit: list[dict[str, Any]] = []
        defauts_gabarit: list[tuple[str, str]] = []
        if mode_gabarit != "coupe" and heros:
            contenu = [
                (chemin, d)
                for chemin, d in diapositives.items()
                if d.annexe is not True and d.repeter_par is None and d.gabarit != "synthese"
            ]
            total = len(contenu)
            for position, (chemin, diapositive) in enumerate(contenu, start=1):
                if chemin not in heros:
                    continue
                options = ["chiffre_heros", "preuve"]
                ids = diapositive.ids()
                if len(options) < 2 or not ids or any(i not in tables for i in ids):
                    continue
                analyses = [
                    rendu.analyse(id_analyse, tables[id_analyse], contrats_, metriques_, regles)
                    for id_analyse in ids
                ]
                textes = (
                    diapositive.titre,
                    diapositive.mesure or "",
                    *(c.nom for a in analyses for c in a.colonnes),
                )
                if any(sens.nomme_une_valeur(t, regles.valeurs) for t in textes):
                    continue
                modalites = [
                    *modalites_sources,
                    *(
                        cellule
                        for a in analyses
                        for colonne in a.colonnes
                        if colonne.type == "texte"
                        for cellule in colonne.cellules
                    ),
                ]
                entrees_gabarit.append(
                    {
                        "chemin": chemin,
                        "options": options,
                        "titre": sens.sans_nombres(_sans_modalites(diapositive.titre, modalites)),
                        "position": position,
                        "total": total,
                        "cle": diapositive.cle is True,
                        "colonnes": [{"type": c.type} for a in analyses for c in a.colonnes],
                        "lignes": max((a.lignes for a in analyses), default=0),
                    }
                )
                defauts_gabarit.append((chemin, "preuve"))
        reponses, reponses_gabarit = decisions.choisir_compositions_et_gabarits(
            classifieur, entrees, entrees_gabarit
        )
    except Exception:
        return {}, {}, {}, {}
    compositions: dict[str, str] = {}
    origines: dict[str, str] = {}
    for rang, (choix, confiance) in sorted(reponses.items()):
        chemins, defaut = defauts[rang]
        for chemin in chemins:
            details = {
                "decision": "composition",
                "cible": chemin,
                "reponse": choix,
                "probabilite": confiance,
                "code": defaut,
            }
            journal.noter(dossier, "jev", details)
            if mode_composition == "actif" and confiance >= config.SEUIL_JEV_COMPOSITION:
                compositions[chemin] = choix
                origines[chemin] = "jev"
    gabarits: dict[str, str] = {}
    origines_gabarits: dict[str, str] = {}
    for rang, (choix, confiance) in sorted(reponses_gabarit.items()):
        chemin, defaut = defauts_gabarit[rang]
        details = {
            "decision": "gabarit",
            "cible": chemin,
            "reponse": choix,
            "probabilite": confiance,
            "code": defaut,
        }
        journal.noter(dossier, "jev", details)
        if mode_gabarit == "actif" and confiance >= config.SEUIL_JEV_GABARIT:
            gabarits[chemin] = choix
            origines_gabarits[chemin] = "jev"
    return compositions, origines, gabarits, origines_gabarits


def _avertissements_gabarit_repete(resolu: dict[str, Any]) -> list[str]:
    """Spec 78 : trois diapositives de contenu de suite au même gabarit et à la même composition
    du premier graphique (annexes et répétitions exclues). Une fois par suite, pour le modèle
    seulement (jamais la fiche ni le support)."""
    sortie: list[str] = []
    precedent: tuple[str, str] | None = None
    suite = 0
    for slide in resolu.get("diapositives") or []:
        if not isinstance(slide, Mapping):
            continue
        gabarit = slide.get("gabarit")
        if gabarit in rendu.GABARITS_STRUCTURE or slide.get("annexe") is True:
            continue
        if "repetition" in slide:
            continue
        graphiques = [g for g in slide.get("graphiques") or [] if isinstance(g, Mapping)]
        composition = str(graphiques[0].get("composition")) if graphiques else "aucune"
        cle = (str(gabarit), composition)
        if cle == precedent:
            suite += 1
        else:
            precedent, suite = cle, 1
        if suite == 3:
            sortie.append(
                f"GABARIT_REPETE : {slide.get('chemin')} : trois diapositives de suite en "
                f"{cle[0]} et {cle[1]} ; varie le gabarit ou la composition."
            )
    return sortie


def _ligne_rendu(a: Mapping[str, Any]) -> str:
    """La ligne d'un avertissement du moteur, « CODE : chemin : … ». Spec 86 : des noms de
    colonnes et la marche à suivre, jamais une valeur."""
    code, chemin = str(a.get("code")), a.get("chemin")
    if code == rendu.TITRE_HORS_DESSIN:
        colonne, dessinee = a.get("colonne"), a.get("dessinee")
        dessin = (
            f"le graphique dessine {dessinee}" if dessinee else "le graphique ne la dessine pas"
        )
        return (
            f"{code} : {chemin} : le titre cite {colonne}, {dessin}. Donne `mesure` sur "
            f"{colonne}, ou une analyse qui ne garde que {colonne}."
        )
    if code == rendu.MESURE_OMISE:
        return f"{code} : {chemin} : mesures non dessinées : {', '.join(a.get('colonnes') or [])}."
    if code == rendu.ECARTS_INVISIBLES:
        seuil = f"{config.SEUIL_ECARTS_INVISIBLES * 100:g}".replace(".", ",")
        return (
            f"{code} : {chemin} : les barres de {a.get('colonne')} paraîtront égales (écart de "
            f"moins de {seuil} %) ; un tableau ou l'écart à la moyenne les distingue."
        )
    return f"{code} : {chemin}."


def _avertissements_rendu(resolu: dict[str, Any], ombre: list[str] | None = None) -> list[str]:
    """Les avertissements du moteur de rendu, en phrases pour la fiche et le modèle. Spec 76 :
    `COMPOSITION_IMPOSSIBLE` est une consigne du registre (spec 74), jamais dans la fiche."""
    sortie: list[str] = []
    for a in resolu.get("avertissements") or []:
        code = str(a.get("code"))
        if not _actif_avert(code, ombre):
            continue
        if code == rendu.COMPOSITION_IMPOSSIBLE:
            continue
        sortie.append(_ligne_rendu(a))
    return sortie


def _formes_attendues() -> dict[str, str]:
    """Spec 80 : la forme d'analyse que demande chaque composition, et la transformation utile quand
    il y en a une. Des types de colonnes et des bornes, jamais un nom de colonne ni une valeur."""
    return {
        "courbe": "une période, ou un nombre croissant en première colonne, et 1 à "
        f"{rendu.MAX_MESURES_COURBE} mesures de même unité",
        "escalier": "un nombre croissant en première colonne et 1 à "
        f"{rendu.MAX_MESURES_COURBE} mesures de même unité",
        "intervalles": "une catégorie, une estimation et ses deux bornes (x_bas, x_haut), sur 2 à "
        f"{config.MAX_CATEGORIES} lignes",
        "barres": "une catégorie, ou une période courte, et une mesure",
        "barres_groupees": "une catégorie et 2 à 4 mesures de même unité, ou deux catégories et "
        "une mesure",
        "barres_empilees": f"une catégorie ou une période, une série de 2 à {config.MAX_SERIES} "
        "valeurs et une mesure additive",
        "chiffre_cle": "une seule ligne et une mesure",
        "rangee_kpi": "une seule ligne et 2 à 4 mesures",
        "contributions": "une décomposition calculée par le code",
        "cascade": "une décomposition d'une mesure additive",
        "kpi_tendance": f"une période d'au moins {rendu.MIN_POINTS_TENDANCE} points et une mesure",
        "barres_courbe": "une catégorie ou une période, et deux mesures d'unités différentes",
        "realise_objectif": "un réalisé et son objectif, de même unité",
        "tableau": "une analyse quelconque",
        "anneau": "une catégorie, une mesure additive et positive, 2 à 6 parts (au-delà, la "
        "transformation top_n regroupe le reste)",
        "barres_classees": "une catégorie et une mesure (la transformation top_n garde les "
        "premières et regroupe le reste)",
        "aire": "une période sans trou et des mesures additives et positives",
        "pente": "deux périodes, une catégorie et une mesure",
        "carte_chaleur": "deux dimensions et une mesure",
        "petits_multiples": f"une période, une catégorie de 2 à {config.MAX_REPETITIONS} valeurs "
        "et une mesure",
        "nuage": f"une catégorie et deux mesures, {rendu.MIN_POINTS_NUAGE} lignes au moins",
    }


def forme_attendue(composition: str) -> str | None:
    """Spec 109 : la même phrase sans la parenthèse sur une transformation, que `afficher` n'a pas."""
    phrase = _formes_attendues().get(composition)
    return None if phrase is None else re.sub(r" \([^)]*transformation[^)]*\)", "", phrase)


def _marche_a_suivre(demandees: Sequence[str] = ()) -> str:
    """La marche à suivre, une fois, puis (spec 80) la forme que demande chaque composition
    refusée, une phrase par composition."""
    formes = _formes_attendues()
    phrases = [
        f" {nom} demande {formes[nom]}." for nom in dict.fromkeys(demandees) if nom in formes
    ]
    return (
        "Pour obtenir une autre forme de graphique : calcule avec interroger une analyse "
        "dédiée (une période ou une catégorie, et une seule mesure), puis recompose le "
        f"support avec elle. Des barres sur une période demandent au plus "
        f"{config.MAX_POINTS_BARRES} périodes." + "".join(phrases)
    )


def _compositions_impossibles(
    lue: DemandeSupport,
    resolu: dict[str, Any],
    compositions: Mapping[str, str] | None = None,
) -> list[tuple[str, str | None, str]]:
    """Spec 76 : `(chemin du graphique, composition demandée, candidates)` de chaque composition
    demandée absente des candidates."""
    graphiques = _graphiques(resolu)
    diapositives = {
        f"sections[{i}].diapositives[{j}]": d
        for i, s in enumerate(lue.sections)
        for j, d in enumerate(s.diapositives)
    }
    sortie: list[tuple[str, str | None, str]] = []
    for a in resolu.get("avertissements") or []:
        if a.get("code") != rendu.COMPOSITION_IMPOSSIBLE:
            continue
        chemin = str(a.get("chemin"))
        graphique = graphiques.get(chemin, {})
        parent = chemin.rsplit(".graphiques[", 1)[0]
        diapositive = diapositives.get(parent)
        demandee = rendu.composition_canonique(
            (compositions or {}).get(chemin)
            or (diapositive.composition if diapositive is not None else None)
        )
        possibles = ", ".join(graphique.get("candidates") or [rendu.TABLEAU])
        sortie.append((chemin, demandee, possibles))
    return sortie


def _lignes_compositions_impossibles(
    lue: DemandeSupport,
    resolu: dict[str, Any],
    compositions: Mapping[str, str] | None = None,
) -> list[str]:
    """Spec 76 : une ligne par composition demandée absente des candidates, avec le chemin du
    graphique, la composition et les candidates ; jamais de nom de colonne ni de valeur."""
    return [
        f"- {chemin} : {demandee} n'est pas possible pour cette analyse (possibles : {possibles})."
        for chemin, demandee, possibles in _compositions_impossibles(lue, resolu, compositions)
    ]


def _refus_compositions(lue: DemandeSupport, resolu: dict[str, Any]) -> str:
    """Spec 76 : le refus d'une composition demandée par le modèle mais absente des candidates.
    Une ligne par graphique, avec son chemin et ses candidates ; la marche à suivre une fois,
    suivie (spec 80) de la forme que demande chaque composition refusée."""
    impossibles = _compositions_impossibles(lue, resolu)
    if not impossibles:
        return ""
    lignes = _lignes_compositions_impossibles(lue, resolu)
    demandees = [d for _, d, _ in impossibles if d is not None]
    return (
        "Support refusé, composition impossible :\n"
        + "\n".join(lignes)
        + "\n"
        + _marche_a_suivre(demandees)
    )


# --- Spec 55 : support.json, publication --------------------------------------------------------

SUPPORT_JSON = "support.json"


def _demande_affichee(demande: DemandeSupport, titres: dict[str, str]) -> dict[str, Any]:
    """La demande telle que le support la montre. Spec 51 : `titres` (id de document, titre
    court) remplace le repère `@id` par le titre du document, dans les seuls textes qui peuvent
    citer. `rejeu.json`, lui, garde la demande d'origine."""
    brute: dict[str, Any] = demande.model_dump(mode="json")

    def reecrire(chemin: str, texte: Any) -> Any:
        if titres and isinstance(texte, str) and texte and citations.est_citable(chemin):
            return citations.reecrire(texte, titres)
        return texte

    brute["sous_titre"] = reecrire("sous_titre", brute.get("sous_titre"))
    for i, section in enumerate(brute["sections"]):
        for j, diapositive in enumerate(section["diapositives"]):
            for champ in ("sous_titre", "commentaire"):
                chemin = f"sections[{i}].diapositives[{j}].{champ}"
                diapositive[champ] = reecrire(chemin, diapositive.get(champ))
    brute["conclusion"] = [
        reecrire(f"conclusion[{k}]", action) for k, action in enumerate(brute["conclusion"])
    ]
    for i, section in enumerate(brute["sections"]):
        for j, diapositive in enumerate(section["diapositives"]):
            if isinstance(diapositive.get("points"), list):
                diapositive["points"] = [
                    reecrire(f"sections[{i}].diapositives[{j}].points[{k}]", point)
                    for k, point in enumerate(diapositive["points"])
                ]
    return brute


def _graphiques(resolu: Any) -> dict[str, dict[str, Any]]:
    """Les graphiques d'un `support.json`, par chemin."""
    diapositives = resolu.get("diapositives") if isinstance(resolu, dict) else None
    return {
        g["chemin"]: g
        for d in (diapositives if isinstance(diapositives, list) else [])
        if isinstance(d, dict)
        for g in d.get("graphiques") or []
        if isinstance(g, dict) and isinstance(g.get("chemin"), str)
    }


def _par_chemin(valeur: Any) -> dict[str, str]:
    """`compositions` ou `origines` d'une recette : `{chemin: texte}`, le reste ignoré."""
    if not isinstance(valeur, dict):
        return {}
    return {k: v for k, v in valeur.items() if isinstance(k, str) and isinstance(v, str)}


def _mesures_par_chemin(valeur: Any) -> dict[str, list[str]]:
    """Spec 63 : `mesures` d'une recette, `{chemin: colonnes dessinées}`, le reste ignoré."""
    if not isinstance(valeur, dict):
        return {}
    return {
        k: v
        for k, v in valeur.items()
        if isinstance(k, str) and isinstance(v, list) and all(isinstance(n, str) for n in v)
    }


def _pastille(contenu: bytes, nom: str, marque: dict[str, Any]) -> bool:
    """Spec 88 : le logo se pose sur une pastille s'il n'atteint pas 3:1 sur le fond de la marque.
    Un PNG (contraste inconnu) est la variante pour fond clair (spec 19) : pastille si la marque
    est sombre."""
    sombre = marque.get("sombre") is True
    couleurs = marque.get("couleurs")
    fond = couleurs.get("background") if isinstance(couleurs, dict) else None
    fond = fond if isinstance(fond, str) else (FOND_SOMBRE if sombre else FOND_CLAIR)
    mesure = contraste_logo(contenu, Path(nom).suffix, fond)
    if mesure is None:
        return sombre
    return mesure < config.MIN_CONTRASTE_GRAPHIQUE


def mises_en_avant_par_chemin(valeur: Any) -> dict[str, str | None]:
    """Spec 89 : `mises_en_avant` d'une recette, `{chemin: modalité}` où `None` (aucune mise en
    avant) est gardé ; le reste ignoré."""
    if not isinstance(valeur, dict):
        return {}
    return {
        k: v for k, v in valeur.items() if isinstance(k, str) and (v is None or isinstance(v, str))
    }


def mesures_choisies(origines_mesures: Any) -> set[str]:
    """Spec 89 : les graphiques dont la mesure dessinée est choisie par l'utilisateur."""
    return {c for c, o in _par_chemin(origines_mesures).items() if o == "utilisateur"}


def _copier_logo(dossier: Path, resolu: dict[str, Any], travail: Path) -> None:
    """Copie le logo de la marque dans la version (elle garde son aspect si la marque change) et
    écrit sur la couverture `pastille` (spec 88). Seuls les noms fixes de `marque.LOGOS` sont
    lus ; sans fichier, `marque.logo` vaut `None` et la couverture n'a pas de `pastille`."""
    marque = resolu.get("marque")
    if not isinstance(marque, dict):
        return
    nom = marque.get("logo")
    fichier = sous(dossier, "marque", nom) if nom in LOGOS else None
    if fichier is None or not fichier.is_file():
        marque["logo"] = None
        return
    contenu = fichier.read_bytes()
    ecrire(travail / str(nom), contenu)
    couverture = next(
        (d for d in resolu.get("diapositives") or [] if d.get("gabarit") == "couverture"), None
    )
    if couverture is not None:
        couverture["pastille"] = _pastille(contenu, str(nom), marque)


def _publier(travail: Path, dossier_support: Path, fiche: dict[str, Any]) -> dict[str, Any]:
    """Renomme le dossier de travail en `v<n>` ; `n` suit la dernière version publiée."""
    creer_dossier(dossier_support)  # spec 46 : jamais le dossier d'un projet supprimé
    existantes = versions_support(dossier_support)
    premiere = max(existantes, default=0) + 1
    for version in range(premiere, premiere + 10):
        cible = dossier_support / f"v{version}"
        if cible.exists():
            continue
        fiche = {**fiche, "version": version}
        ecrire_json(travail / "fiche.json", fiche)
        with contextlib.suppress(OSError):
            travail.rename(cible)
            return fiche
    msg = f"Impossible de publier une nouvelle version sous {dossier_support}."
    raise OSError(msg)


# --- Spec 31 : sens du texte --------------------------------------------------------------------

NATURES_BLOQUANTES = ("direction", "superlatif", "pic")
# Textes d'une diapositive contrôlés pour la direction, le superlatif et le pic.
RE_TEXTE_DIAPOSITIVE = re.compile(r"sections\[\d+\]\.diapositives\[\d+\]\.(?:titre|commentaire)")
CORRECTIF_SENS = "Réécris la phrase ou relance l'analyse."


def _tables_sens(
    dossier: Path,
    contenus: dict[str, bytes],
    rejeu: dict[str, Any] | None,
    regles: requetes.Masquage | None = None,
) -> tuple[dict[str, list[dict[str, str]]], requetes.Masquage]:
    """Les analyses citées comme l'aperçu les montre : colonnes hors données retirées (spec 28),
    cellules sensibles masquées (spec 08). Une colonne au nom en double est écartée."""
    ids = list(contenus)
    hors = _hors_donnees(dossier, ids)
    regles = regles or _masquage(dossier, rejeu, ids)
    _, masques = _masques(contenus, regles)
    tables: dict[str, list[dict[str, str]]] = {}
    for id_analyse, (colonnes, lignes) in masques.items():
        gardees = [
            (rang, nom)
            for rang, nom in enumerate(colonnes)
            if nom not in hors.get(id_analyse, set()) and colonnes.count(nom) == 1
        ]
        tables[id_analyse] = [
            {nom: (ligne[rang] if rang < len(ligne) else "") for rang, nom in gardees}
            for ligne in lignes
        ]
    return tables, regles


def _journal_sur(
    tables: dict[str, list[dict[str, str]]], ids: list[str], journal: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Les événements qui recoupent les périodes des analyses `ids` (tous, si aucune n'en a)."""
    bornes = [b for i in ids if i in tables and (b := sens.periode(tables[i])) is not None]
    if not bornes:
        return list(journal)
    return evenements.sur_periode(journal, min(b[0] for b in bornes), max(b[1] for b in bornes))


def _constats_par_modalite(
    chemin: str,
    texte: str,
    lignes: list[dict[str, str]],
    colonne: str,
    journal: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Spec 77 : le contrôle du sens passe sur la table de chaque modalité d'une diapositive
    répétée. Le constat porte le rang (à partir de 1) de la modalité, jamais sa valeur."""
    constats: list[dict[str, Any]] = []
    modalites = list(dict.fromkeys(ligne.get(colonne, "") for ligne in lignes))
    for rang, modalite in enumerate(modalites, start=1):
        table = [
            {k: v for k, v in ligne.items() if k != colonne}
            for ligne in lignes
            if ligne.get(colonne, "") == modalite
        ]
        constats.extend(
            {"chemin": chemin, "modalite": rang, **c} for c in sens.controler(texte, table, journal)
        )
    return constats


def _constats_du_code(
    lue: DemandeSupport,
    tables: dict[str, list[dict[str, str]]],
    journal: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Direction, superlatif, pic et cause des titres et commentaires de diapositive (une seule
    analyse) ; cause seulement pour une diapositive à deux analyses, le titre du support et la
    conclusion. Sous-titres, mesures et titres de section ne sont pas lus."""
    constats: list[dict[str, Any]] = []
    diapositives = {
        f"sections[{i}].diapositives[{j}]": d
        for i, s in enumerate(lue.sections)
        for j, d in enumerate(s.diapositives)
    }
    for chemin, texte, ids in _entrees(lue):
        table: list[dict[str, str]] | None = None
        if ids is None:
            if chemin != "titre" and not chemin.startswith("conclusion["):
                continue
            utiles = _journal_sur(tables, list(tables), journal)
        elif not RE_TEXTE_DIAPOSITIVE.fullmatch(chemin):
            continue
        elif len(ids) == 1:
            if ids[0] not in tables:
                continue
            repetee = diapositives[chemin.rsplit(".", 1)[0]].repeter_par
            if repetee is not None:
                constats.extend(
                    _constats_par_modalite(chemin, texte, tables[ids[0]], repetee, journal)
                )
                continue
            table, utiles = tables[ids[0]], journal
        else:
            utiles = _journal_sur(tables, ids, journal)
        constats.extend({"chemin": chemin, **c} for c in sens.controler(texte, table, utiles))
    return constats


def _constats_jev(
    lue: DemandeSupport,
    tables: dict[str, list[dict[str, str]]],
    regles: requetes.Masquage,
    classifieur: Any,
) -> list[dict[str, Any]]:
    """Partie 2 (décision 0009) : une requête à Jev pour toutes les phrases des titres et
    commentaires dont l'analyse est une série unique et que le lexique ne lit pas. Jev reçoit la
    phrase sans ses nombres et la mesure ; une phrase qui nomme une valeur sensible ne part pas.
    Sous le seuil, « stable » ou « aucun sens » : rien. Sinon le code compare au signe calculé."""
    envoyees: list[tuple[str, list[dict[str, str]]]] = []
    entrees: list[dict[str, str]] = []
    for i, section in enumerate(lue.sections):
        for j, diapositive in enumerate(section.diapositives):
            ids = diapositive.ids()
            if len(ids) != 1 or ids[0] not in tables or diapositive.repeter_par is not None:
                continue  # spec 77 : Jev ne lit pas une diapositive répétée (modalités mêlées)
            table = tables[ids[0]]
            serie = sens.serie(table)
            if serie is None:
                continue
            mesure = diapositive.mesure
            if not mesure or sens.nomme_une_valeur(mesure, regles.valeurs):
                mesure = serie["mesure"]
            base = f"sections[{i}].diapositives[{j}]"
            for champ, texte in (
                ("titre", diapositive.titre),
                ("commentaire", diapositive.commentaire),
            ):
                for phrase in sens.phrases_a_classer(texte or "", table):
                    if sens.nomme_une_valeur(phrase, regles.valeurs):
                        continue
                    envoyees.append((f"{base}.{champ}", table))
                    entrees.append({"mesure": mesure, "phrase": sens.sans_nombres(phrase)})
    constats: list[dict[str, Any]] = []
    reponses = decisions.sens_des_phrases(classifieur, entrees)
    for rang, (choix, confiance) in sorted(reponses.items()):
        if confiance < config.SEUIL_CONFIANCE_SENS or rang >= len(envoyees):
            continue
        chemin, table = envoyees[rang]
        constat = sens.contredit(choix, table)
        if constat is not None:
            constats.append(
                {"chemin": chemin, "nature": "direction", "constat": constat, "origine": "jev"}
            )
    return constats


def _controler_sens(
    racine: Path,
    dossier: Path,
    projet: str,
    lue: DemandeSupport,
    contenus: dict[str, bytes],
    rejeu: dict[str, Any] | None,
    ombre: list[str] | None = None,
    regles_figees: requetes.Masquage | None = None,
) -> tuple[list[dict[str, Any]], Callable[[Any], list[dict[str, Any]]]]:
    """Les constats du code, et une fonction qui rend ceux de Jev (partie 2) pour un classifieur.
    Un contrôle qui ne sait pas se tait : toute erreur donne aucun constat. Spec 75 : chaque
    constat suit le mode de son code (`SENS_CAUSE`, `SENS_JEV`…)."""
    try:
        tables, regles = _tables_sens(dossier, contenus, rejeu, regles_figees)
        constats = _constats_du_code(lue, tables, evenements.lire(racine, projet))
    except Exception:
        return [], lambda _classifieur: []
    constats = [c for c in constats if _actif_avert(registre.code_du_constat(c), ombre)]

    def jev(classifieur: Any) -> list[dict[str, Any]]:
        if _mode_avert("SENS_JEV") == "coupe":
            return []
        try:
            trouves = _constats_jev(lue, tables, regles, classifieur)
        except Exception:
            return []
        return [c for c in trouves if _actif_avert("SENS_JEV", ombre)]

    return constats, jev


def _rang_modalite(constat: dict[str, Any]) -> str:
    """Spec 77 : « (modalité 2) » pour le constat d'une diapositive répétée, vide sinon."""
    return f" (modalité {constat['modalite']})" if "modalite" in constat else ""


def _refus_sens(constats: list[dict[str, Any]]) -> str:
    """En mode `bloquant`, le refus d'un texte du modèle dont la direction, le superlatif ou le
    pic contredit l'analyse ; sinon une chaîne vide. Jamais pour la cause ni pour Jev."""
    if config.CONTROLE_SENS != "bloquant":
        return ""
    lignes = [
        f"- {c['chemin']}{_rang_modalite(c)} : {c['constat']}"
        for c in constats
        if c["nature"] in NATURES_BLOQUANTES and "origine" not in c
    ]
    if not lignes:
        return ""
    return "Support refusé, sens non vérifié :\n" + "\n".join(lignes) + f"\n{CORRECTIF_SENS}"


def _sens_deja_signale(dossier: Path, support: str) -> set[tuple[str, str, str]]:
    """Les `(chemin, nature, constat)` des constats de sens du code (pas ceux de Jev) de la
    dernière version publiée du support, texte sans ses nombres (`sens.sans_nombres`). Le texte
    compte : une contradiction qui a changé (« Lyon mène » quand Marseille passe premier) n'est
    plus celle qui avait été publiée ; de nouveaux chiffres seuls ne la font pas revenir."""
    try:
        versions = versions_support(sous(dossier, "supports", support))
        brutes = _fiche_de(versions[max(versions)]).get("sens") if versions else None
    except (OSError, ValueError):
        return set()
    return {
        (c["chemin"], c["nature"], sens.sans_nombres(c["constat"]))
        for c in (brutes if isinstance(brutes, list) else [])
        if isinstance(c, dict)
        and isinstance(c.get("chemin"), str)
        and isinstance(c.get("nature"), str)
        and isinstance(c.get("constat"), str)
        and "origine" not in c
    }


def _a_revoir_sens(
    a_revoir: list[dict[str, Any]],
    constats: list[dict[str, Any]],
    demande: DemandeSupport,
    saisis: set[str],
    deja: set[tuple[str, str, str]],
) -> None:
    """Au rejeu : un texte du modèle dont le sens ne tient plus entre dans `a_revoir` avec
    `raison: "sens"` et son constat (un texte déjà à revoir pour un nombre reçoit le constat).
    `deja` : les `(chemin, nature, constat)` que la dernière version avait déjà signalés
    (publiés en avertissement) : ils n'arrêtent pas le rejeu, le sens n'a pas « cessé de
    tenir ». Un constat dont le texte a changé revient en revue."""
    textes = {chemin: texte for chemin, texte, _ in _entrees(demande)}
    par_chemin: dict[str, list[str]] = {}
    for c in constats:
        if (
            c["nature"] in NATURES_BLOQUANTES
            and "origine" not in c
            and c["chemin"] not in saisis
            and (c["chemin"], c["nature"], sens.sans_nombres(c["constat"])) not in deja
        ):
            par_chemin.setdefault(c["chemin"], []).append(c["constat"])
    for chemin, liste in par_chemin.items():
        existant = next((t for t in a_revoir if t["chemin"] == chemin), None)
        if existant is not None:
            existant["constat"] = "\n".join(liste)
        else:
            a_revoir.append(
                {
                    "chemin": chemin,
                    "texte": textes[chemin],
                    "raison": "sens",
                    "constat": "\n".join(liste),
                }
            )


def composer(
    racine: Path,
    projet: str,
    demande: dict[str, Any],
    *,
    classifieur: Any = None,
    documents: Sequence[str] | None = None,
    forme_demandee: str | None = None,
    mise_en_page: Mapping[str, Any] | None = None,
    analyses_du_fil: Sequence[str] | None = None,
) -> Resultat:
    """Contrôle la demande, résout le support (spec 55) et publie une nouvelle version.

    Aucun chemin du poste ne sort dans le texte ni dans la fiche (spec 07).
    Spec 32 : en dernier, une ligne du journal du projet (`support` ou `refus_support`), sans
    texte du support ; un projet inconnu n'a pas de journal.
    Spec 51 : `documents`, les ids des documents chargés pour le tour (`None` : aucun), seuls
    citables par un repère `@id`.
    Spec 85 : `forme_demandee`, la composition nommée par la dernière demande de l'utilisateur
    (lexique de la spec 76), retenue si les données le permettent.
    Spec 93 : `mise_en_page` (`{forme, pages}`), nommée par la demande ; `None` garde celle de la
    version précédente du même support.
    Spec 101 : `analyses_du_fil`, les ids des analyses de la conversation, de la plus ancienne à la
    plus récente ; elles peuvent prouver un nombre, ou porter un encadré, sans être montrées.
    """
    suivi: dict[str, Any] = {}
    try:
        resultat = nettoye(
            _composer(
                racine,
                projet,
                demande,
                classifieur,
                suivi,
                documents,
                forme_demandee,
                compte_rendu.valide(mise_en_page),
                analyses_du_fil,
            ),
            racine,
        )
    except (OSError, ValueError):
        suivi["motif"] = "disque"
        resultat = Resultat(
            False, "Support non publié : un fichier du projet ne se lit ou ne s'écrit pas."
        )
    with contextlib.suppress(Exception):  # un journal en échec ne change pas le résultat
        _noter_composition(suivi, resultat)
    return resultat


CONFIANCES = ("verifie", "verifie_avec_citations", "a_verifier", "non_verifie")  # specs 29, 51


def _noter_composition(suivi: dict[str, Any], resultat: Resultat) -> None:
    """Spec 32 : `support` (version, confiance, analyses certifiées citées) ou `refus_support`
    (`motif`, `regles`). Des codes et des comptes, jamais un texte. Le motif `sens` est posé au
    refus de la spec 31 ; le motif `regle`, avec les codes de `regles`, au refus des règles de
    la spec 55 (`_controler_regles`)."""
    dossier = suivi.get("dossier")
    if not isinstance(dossier, Path):
        return
    fiche = resultat.fiche
    if resultat.ok and isinstance(fiche, dict):
        provenance = fiche.get("provenance")
        analyses = provenance.get("analyses") if isinstance(provenance, dict) else None
        certifiees_citees = {
            a.get("id")
            for a in analyses or []
            if isinstance(a, dict) and a.get("certifiee") is True
        }
        confiance = fiche.get("confiance")
        details = {
            "support": fiche.get("support"),
            "version": fiche.get("version"),
            "confiance": confiance if confiance in CONFIANCES else None,
            "certifiees": len(certifiees_citees),
        }
        if suivi.get("ombre"):
            details["ombre"] = suivi["ombre"]
        journal.noter(dossier, "support", details)
    elif not resultat.ok:
        details = {"motif": suivi.get("motif") or "autre", "regles": suivi.get("regles") or []}
        # Spec 85 : toutes les familles du refus groupé (la première est le motif).
        details["familles"] = suivi.get("familles") or [details["motif"]]
        if suivi.get("ombre"):
            details["ombre"] = suivi["ombre"]
        journal.noter(dossier, "refus_support", details)


def _demande_du_modele(demande: dict[str, Any]) -> tuple[dict[str, Any], Any, list[str]]:
    """Spec 85 : `(demande sans synthese, synthese brute, champs ignorés)`. `gabarit`,
    `composition` et `polarite` envoyés quand même sont retirés de chaque diapositive : le moteur
    les choisit. Jamais un refus."""
    copie = dict(demande)
    synthese = copie.pop("synthese", None)
    if isinstance(synthese, str):
        with contextlib.suppress(ValueError, RecursionError):
            synthese = json.loads(synthese)
    ignores: list[str] = []
    sections = liste_json_d_objets(copie.get("sections"))
    if isinstance(sections, list):
        nouvelles: list[Any] = []
        for section in sections:
            diapositives = (
                liste_json_d_objets(section.get("diapositives"))
                if isinstance(section, dict)
                else None
            )
            if isinstance(section, dict) and isinstance(diapositives, list):
                propres: list[Any] = []
                for d in diapositives:
                    if isinstance(d, dict):
                        d = dict(d)
                        synthese_ici = d.get("gabarit") == "synthese"
                        ignores.extend(
                            c
                            for c in CHAMPS_IGNORES
                            if d.pop(c, None) is not None and not (synthese_ici and c == "gabarit")
                        )
                        d.pop("polarite", None)
                        if synthese_ici:
                            # Une synthèse écrite en diapositive (habitude, compositeur) reste
                            # une synthèse : ses encadrés nomment leur analyse.
                            d["gabarit"] = "synthese"
                            seule = d.pop("analyse", None)
                            d.pop("analyses", None)
                            if isinstance(seule, str) and isinstance(d.get("encadres"), list):
                                d["encadres"] = [
                                    {**e, "analyse": e.get("analyse") or seule}
                                    if isinstance(e, dict)
                                    else e
                                    for e in d["encadres"]
                                ]
                    propres.append(d)
                section = {**section, "diapositives": propres}
            nouvelles.append(section)
        copie["sections"] = nouvelles
    return copie, synthese, list(dict.fromkeys(ignores))


CHAMPS_INCONNUS = "CHAMPS_INCONNUS"
MAX_CHAMPS_DITS = 10


def _retirer_inconnus(
    modele: dict[str, Any], synthese: Any, ombre: list[str] | None = None
) -> tuple[dict[str, Any], Any, list[str]]:
    """Spec 102 : la demande et la synthèse sans leurs champs de texte hors schéma (les autres, et
    ceux d'un encadré, sont refusés ensuite), et la ligne du retour qui le dit. Jamais la valeur
    d'un champ."""
    retires: list[str] = []

    def propre(brut: Any, type_: type[BaseModel], chemin: str) -> Any:
        if not isinstance(brut, dict):
            return brut
        gardes = {c: v for c, v in brut.items() if c in type_.model_fields or not _retirable(c, v)}
        retires.extend(
            f"{chemin}{re.sub(r'\W+', '_', str(c))[:40]}"
            for c, v in brut.items()
            if c not in gardes and v is not None
        )
        return gardes

    modele = propre(modele, DemandeSupport, "")
    sections = modele.get("sections")
    if isinstance(sections, list):
        nouvelles: list[Any] = []
        for i, brute in enumerate(sections):
            section = propre(brute, Section, f"sections[{i}].")
            if isinstance(section, dict) and isinstance(section.get("diapositives"), list):
                section["diapositives"] = [
                    propre(d, Diapositive, f"sections[{i}].diapositives[{j}].")
                    for j, d in enumerate(section["diapositives"])
                ]
            nouvelles.append(section)
        modele["sections"] = nouvelles
    synthese = propre(synthese, Synthese, "synthese.")
    if not retires or not _actif_avert(CHAMPS_INCONNUS, ombre):
        return modele, synthese, []
    dits = ", ".join(retires[:MAX_CHAMPS_DITS])
    if len(retires) > MAX_CHAMPS_DITS:
        dits += f" et {len(retires) - MAX_CHAMPS_DITS} autres"
    return (
        modele,
        synthese,
        [
            f"{CHAMPS_INCONNUS} : {dits} : hors schéma, retiré, son texte n'est pas publié. S'il "
            "compte, recompose en le mettant dans commentaire ou points."
        ],
    )


def _valider_demande(
    modele: dict[str, Any], synthese_brute: Any
) -> tuple[DemandeSupport | None, Synthese | None, list[str]]:
    """La demande et la synthèse validées, ou les lignes de leurs fautes de forme."""
    erreurs: list[str] = []
    lue: DemandeSupport | None = None
    synthese: Synthese | None = None
    try:
        lue = DemandeSupport.model_validate(modele)
    except ValidationError as erreur:
        erreurs += [f"- {_chemin(e['loc'])} : {_message(e)}" for e in erreur.errors()]
    if synthese_brute is not None:
        try:
            synthese = Synthese.model_validate(synthese_brute)
        except ValidationError as erreur:
            erreurs += [
                f"- {_chemin(('synthese', *e['loc']))} : {_message(e)}" for e in erreur.errors()
            ]
    return lue, synthese, erreurs


def _ajouter_synthese(lue: DemandeSupport, encadres: list[Encadre], points: list[str]) -> str:
    """Ajoute la synthèse à la fin de la dernière section (le rendu la place après la couverture
    et le sommaire) ; rend son chemin. Les chemins des diapositives du modèle ne bougent pas."""
    derniere = lue.sections[-1]
    derniere.diapositives.append(
        Diapositive(
            titre=rendu.TITRE_SYNTHESE, gabarit="synthese", encadres=encadres, points=points
        )
    )
    return f"sections[{len(lue.sections) - 1}].diapositives[{len(derniere.diapositives) - 1}]"


def _polarites_du_projet(dossier: Path) -> dict[str, str]:
    """`{colonne: polarité}` des profils des sources (spec 05)."""
    sortie: dict[str, str] = {}
    with contextlib.suppress(Exception):
        for profil in profils_des_sources(dossier).values():
            for colonne in profil.get("colonnes") or []:
                if not isinstance(colonne, Mapping):
                    continue
                nom, polarite = colonne.get("nom"), colonne.get("polarite")
                if isinstance(nom, str) and polarite in POLARITES:
                    sortie.setdefault(nom, str(polarite))
    return sortie


def _poser_polarites(
    dossier: Path,
    lue: DemandeSupport,
    tables_rendu: Mapping[str, rendu.Table],
    contrats_: Mapping[str, Any],
    metriques_: Sequence[Mapping[str, Any]],
    regles: requetes.Masquage,
) -> None:
    """Spec 85 : la polarité connue de la mesure de chaque diapositive, sinon neutre."""
    connues = _polarites_du_projet(dossier)
    for _, d in _diapositives(lue):
        polarite = NEUTRE
        ids = d.ids()
        if d.gabarit != "synthese" and ids and ids[0] in tables_rendu:
            with contextlib.suppress(Exception):
                a = rendu.analyse(ids[0], tables_rendu[ids[0]], contrats_, metriques_, regles)
                colonne = rendu.mesure_colonne(a, d.mesure)
                if colonne is not None:
                    polarite = connues.get(colonne.nom, NEUTRE)
        d.polarite = polarite  # pyright: ignore[reportAttributeAccessIssue]


def _empreinte_a_jour(dossier: Path, id_analyse: str, en_cause: Mapping[str, Any]) -> bool:
    """Spec 85 : l'analyse porte l'empreinte de ses sources (spec 22) et n'est pas périmée."""
    return id_analyse not in en_cause and isinstance(
        _meta(dossier, id_analyse).get("sources"), dict
    )


RE_ANNEE = re.compile(r"(?<![0-9])(?:19|20)[0-9]{2}(?![0-9])")


def _annees_des_analyses(dossier: Path, ids: Sequence[str]) -> dict[str, set[str]]:
    """Spec 85 : les années que porte chaque analyse, dans son id, sa description ou son SQL."""
    sortie: dict[str, set[str]] = {}
    for id_analyse in ids:
        meta = _meta(dossier, id_analyse)
        textes = [id_analyse, str(meta.get("description") or ""), str(meta.get("sql") or "")]
        sortie[id_analyse] = {a for t in textes for a in RE_ANNEE.findall(t)}
    return sortie


def _cellules_citables(
    tables_rendu: Mapping[str, rendu.Table],
    contrats_: Mapping[str, Any],
    metriques_: Sequence[Mapping[str, Any]],
    regles: requetes.Masquage,
    hors: Mapping[str, set[str]],
) -> dict[str, dict[str, list[Decimal]]]:
    """Spec 85 : `{id: {colonne: cellules}}` qu'un refus peut citer : colonnes `nombre` ni
    sensibles, ni masquées, ni hors données, d'analyses lisibles. Jamais une valeur sensible."""
    sortie: dict[str, dict[str, list[Decimal]]] = {}
    if regles.illisible:
        return sortie
    for id_analyse, table in tables_rendu.items():
        try:
            a = rendu.analyse(id_analyse, table, contrats_, metriques_, regles)
        except Exception:
            continue
        if a.verrouillee:
            continue
        for c in a.colonnes:
            if c.type != "nombre" or c.sensible or c.nom in a.masquees:
                continue
            if c.nom in hors.get(id_analyse, set()):
                continue
            cellules = [chiffres._cellule_numerique(v) for v in c.cellules]
            sortie.setdefault(id_analyse, {})[c.nom] = [v for v in cellules if v is not None]
    return sortie


def _synthese_construite(
    lue: DemandeSupport,
    tables_rendu: Mapping[str, rendu.Table],
    contrats_: Mapping[str, Any],
    metriques_: Sequence[Mapping[str, Any]],
    regles: requetes.Masquage,
) -> tuple[list[Encadre], list[str]] | None:
    """Spec 85 : sans synthèse envoyée, un support d'au moins `MIN_DIAPOSITIVES_SYNTHESE`
    diapositives de contenu reçoit la sienne. Points : titres des diapositives `cle` (au moins
    deux), à défaut des trois premières ; encadrés : la cellule mise en avant ou la plus grande
    valeur dessinée de chacune. Titres et cellules sont déjà vérifiés."""
    contenu = [
        d
        for _, d in _diapositives(lue)
        if d.gabarit != "synthese" and d.annexe is not True and d.repeter_par is None
    ]
    if len(contenu) < config.MIN_DIAPOSITIVES_SYNTHESE:
        return None
    cles = [d for d in contenu if d.cle is True]
    choisies = cles[:3] if len(cles) >= 2 else contenu[:3]
    encadres: list[Encadre] = []
    for d in choisies:
        ids = d.ids()
        # Spec 101 : l'encadré d'une autre analyse ne prouverait pas le titre de la diapositive.
        if d.encadres and (d.encadres[0].analyse or ids[0]) in ids:
            premier = d.encadres[0]
            analyse = premier.analyse or ids[0]
            encadres.append(Encadre(colonne=premier.colonne, ligne=premier.ligne, analyse=analyse))
            continue
        if not ids or ids[0] not in tables_rendu or regles.illisible:
            continue
        a = rendu.analyse(ids[0], tables_rendu[ids[0]], contrats_, metriques_, regles)
        cellule = rendu.cellule_de_synthese(a, d.titre, d.mesure)
        if cellule is not None:
            encadres.append(Encadre(colonne=cellule[0], ligne=cellule[1], analyse=ids[0]))
    if not encadres:
        return None
    return encadres, [d.titre for d in choisies]


def _avec_synthese_construite(
    racine: Path,
    dossier: Path,
    lue: DemandeSupport,
    contenus: dict[str, bytes],
    rejeu: dict[str, Any] | None,
    regles: requetes.Masquage | None = None,
) -> tuple[DemandeSupport, str | None]:
    """Spec 85 : une copie de `lue` qui finit par la synthèse construite, et son chemin ; `lue`
    et `None` si le support n'en reçoit pas. La synthèse construite n'entre pas dans la demande
    de `rejeu.json` : seul son gabarit y est écrit, et le rejeu la reconstruit sur les titres et
    les données du jour (un titre corrigé corrige son point)."""
    regles = regles or _masquage(dossier, rejeu, contenus)
    contrats_, metriques_ = _contexte_rendu(racine, dossier)
    construite = _synthese_construite(lue, _tables_rendu(contenus), contrats_, metriques_, regles)
    if construite is None:
        return lue, None
    rendue = lue.model_copy(deep=True)
    return rendue, _ajouter_synthese(rendue, *construite)


def _synthese_a_reconstruire(demande: DemandeSupport, gabarits: Mapping[str, str]) -> bool:
    """Spec 85 : la version d'origine portait une synthèse construite (un gabarit `synthese` sur
    un chemin que la demande n'a pas)."""
    chemins = {chemin for chemin, _ in _diapositives(demande)}
    return any(g == "synthese" and c not in chemins for c, g in gabarits.items())


def _refus_groupe(
    blocs: Sequence[tuple[str, str]], chemins: Mapping[str, str], ignores: Sequence[str]
) -> str:
    """Spec 85 : toutes les familles fautives en une fois, groupées, chaque ligne avec son
    chemin. Une seule famille garde son message d'origine. Au-delà de `MAX_REFUS_CARACTERES`,
    les dernières lignes de la famille la plus longue sont résumées."""
    corps: list[tuple[list[str], list[str], list[str], int]] = []  # (tête, fautes, fin, résumées)
    for _, texte in blocs:
        for interne, lisible in chemins.items():
            texte = texte.replace(interne, lisible)
        lignes = texte.split("\n")
        tete = lignes[:1]
        if len(blocs) > 1 and tete[0].startswith("Support refusé, "):
            tete = [tete[0].removeprefix("Support refusé, ").capitalize()]
        if len(blocs) > 1 and tete[0].startswith("Refusé : "):
            tete = [tete[0].removeprefix("Refusé : ")]
        fautes = [ligne for ligne in lignes[1:] if ligne.startswith("- ")]
        fin = [ligne for ligne in lignes[1:] if not ligne.startswith("- ")]
        corps.append((tete, fautes, fin, 0))

    def rendre() -> str:
        morceaux: list[str] = []
        if len(corps) > 1:
            morceaux.append(
                f"Support refusé, rien n'est publié : {len(corps)} familles de fautes, toutes "
                "listées ici. Corrige-les toutes avant de recomposer."
            )
        for tete, fautes, fin, resumees in corps:
            reste = [f"- et {resumees} autres fautes de la même famille."] if resumees else []
            morceaux.append("\n".join([*tete, *fautes, *reste, *fin]))
        if ignores:
            morceaux.append(LIGNE_MOTEUR)
        return "\n".join(morceaux)

    texte = rendre()
    while len(texte) > config.MAX_REFUS_CARACTERES:
        rang = max(range(len(corps)), key=lambda i: len(corps[i][1]))
        tete, fautes, fin, resumees = corps[rang]
        if len(fautes) <= 1:
            break
        corps[rang] = (tete, fautes[:-1], fin, resumees + 1)
        texte = rendre()
    return texte


def _composer(
    racine: Path,
    projet: str,
    demande: dict[str, Any],
    classifieur: Any = None,
    suivi: dict[str, Any] | None = None,
    charges: Sequence[str] | None = None,
    forme_demandee: str | None = None,
    mise_en_page: dict[str, Any] | None = None,
    analyses_du_fil: Sequence[str] | None = None,
) -> Resultat:
    """`suivi` (spec 32) reçoit le dossier du projet et le motif d'un refus (code fixe).
    `charges` (spec 51) : les documents chargés pour le tour.

    Spec 85 : le modèle dit le fond, le moteur choisit gabarits et compositions. Un refus porte
    sur la vérité, la sécurité ou un contenu mal formé, et liste toutes les familles fautives.
    `forme_demandee` : la composition nommée dans la dernière demande de l'utilisateur."""
    suivi = {} if suivi is None else suivi
    try:
        dossier = projet_existant(racine, projet)
    except ErreurProjet as erreur:
        return Resultat(False, f"Refusé : {erreur} Ouvre un projet existant.")
    suivi["dossier"] = dossier
    ombre: list[str] = []
    suivi["ombre"] = ombre
    modele, synthese_brute, ignores = _demande_du_modele(demande)
    modele, synthese_brute, retouches = _retirer_inconnus(modele, synthese_brute, ombre)

    def refuser(blocs: Sequence[tuple[str, str]], chemins: Mapping[str, str]) -> Resultat:
        familles = list(dict.fromkeys(f for f, _ in blocs))
        suivi["motif"] = familles[0]
        suivi["familles"] = familles
        texte = _refus_groupe(blocs, chemins, ignores)
        if retouches:
            # Spec 85 (amendement) : la réparation reste dite, sinon le modèle croit que la
            # transformation ou les encadrés sont passés.
            texte += f"\n{LIGNE_DEJA_REPARE}\n" + "\n".join(retouches)
        return Resultat(False, texte)

    lue, synthese, erreurs = _valider_demande(modele, synthese_brute)
    if lue is None or erreurs:
        return refuser([("forme", "Support refusé, forme invalide :\n" + "\n".join(erreurs))], {})
    chemins: dict[str, str] = {}
    if synthese is not None:
        chemins[_ajouter_synthese(lue, list(synthese.encadres), list(synthese.points))] = "synthese"
    contenus = _lire_analyses(dossier, lue)
    if isinstance(contenus, str):
        # Les règles d'écriture qui ne lisent aucune table sont dites avec l'analyse introuvable.
        sans_table = [
            r
            for r in _controler_regles(lue, Perimetre(), ombre)
            if r[0] in config.REGLES_BLOQUANTES and r[0] != TITRE_NON_VERIFIE
        ]
        blocs_analyse = [("analyse", contenus)]
        if sans_table:
            suivi["regles"] = list(dict.fromkeys(code for code, _, _ in sans_table))
            blocs_analyse.append(
                (
                    "regle",
                    "Support refusé, règles d'écriture non respectées, rien n'est publié :\n"
                    + "\n".join(f"- {correction}" for _, correction, _ in sans_table),
                )
            )
        return refuser(blocs_analyse, chemins)
    tables = _tables(contenus)
    if isinstance(tables, str):
        return refuser([("analyse", tables)], chemins)
    blocs: list[tuple[str, str]] = []
    # Spec 22 : péremption, puis adresses, avant les chiffres. Rien n'est relancé ici.
    en_cause = perimees(dossier)
    refus = _controler_peremption(dossier, list(contenus), en_cause)
    if refus:
        blocs.append(("perimee", refus))
    # Spec 28 : une colonne hors données (`SELECT 999 AS total`) ne prouve aucun nombre.
    hors = _hors_donnees(dossier, list(tables))
    # Spec 101 : les autres analyses de la conversation. Seules celles qui servent sont gardées.
    fil = (
        _analyses_du_fil(dossier, analyses_du_fil, contenus, en_cause)
        if config.PREUVE_RATTACHEE
        else {}
    )
    recette = _recette(dossier, lue)
    rejeu = (
        None
        if recette is None
        else {
            "demande": lue.model_dump(mode="json", exclude_none=True),
            **recette,
            "textes_saisis": [],
        }
    )
    regles = requetes.masquage(
        dossier,
        {**{i: _meta(dossier, i).get("sql") for i in fil}, **_sqls(rejeu, list(contenus))},
    )
    contrats_, metriques_ = _contexte_rendu(racine, dossier)
    tables_rendu = _tables_rendu(contenus)
    _encadres_ligne_zero(lue, {**_tables_rendu(fil), **tables_rendu})
    _poser_polarites(dossier, lue, tables_rendu, contrats_, metriques_, regles)
    # Spec 85 (amendement) : encadrés en trop et transformation impossible ne refusent plus ; le
    # moteur les retire avant les contrôles et le retour de l'outil le dit.
    retouches += [
        *_retirer_encadres(lue, ombre),
        *_ignorer_transformations(lue, tables_rendu, contrats_, metriques_, regles, ombre),
    ]
    # Spec 77 : la table transformée entre dans le contrôle des chiffres.
    refus, vues = _controler_transformations(racine, dossier, lue, contenus, rejeu)
    if refus:
        blocs.append(("transformation", refus))
    refus = _controler_encadres(
        racine,
        dossier,
        lue,
        {**contenus, **fil},
        rejeu,
        regles,
        _hors_donnees(dossier, list(fil)),
    )
    if refus:
        blocs.append(("encadre", refus))
    refus = _controler_adresses(lue, tables)
    if refus:
        blocs.append(("adresse", refus))
    documents = citations.Documents(racine, projet, list(charges or []))
    # Spec 101 : où chercher un nombre absent, dans l'ordre de choix : les analyses du support, puis
    # celles du fil, de la plus récente à la plus ancienne.
    recentes = [i for i in reversed(analyses_du_fil or []) if i in contenus]
    candidates = {
        i: contenus[i]
        for i in [*recentes, *contenus]
        if config.PREUVE_RATTACHEE and _empreinte_a_jour(dossier, i, en_cause)
    }
    perimetre = _perimetre(
        racine, dossier, lue, contenus, vues, regles, documents, {**candidates, **fil}
    )
    refus = _controler_chiffres(
        lue,
        perimetre,
        documents,
        _annees_des_analyses(dossier, list(contenus)),
        # Une analyse périmée ou sans empreinte de ses sources ne cite aucune valeur : son
        # masquage peut ne plus tenir (colonne devenue sensible, alias non reconnu).
        _cellules_citables(
            {i: t for i, t in tables_rendu.items() if _empreinte_a_jour(dossier, i, en_cause)},
            contrats_,
            metriques_,
            regles,
            hors,
        ),
    )
    if refus:
        blocs.append(("chiffres", refus))
    # Spec 55 : règles reprises de kit-charts (nombres des titres, limites).
    bloquantes = [
        r for r in _controler_regles(lue, perimetre, ombre) if r[0] in config.REGLES_BLOQUANTES
    ]
    if bloquantes:
        suivi["regles"] = list(dict.fromkeys(code for code, _, _ in bloquantes))
        blocs.append(
            (
                "regle",
                "Support refusé, règles d'écriture non respectées, rien n'est publié :\n"
                + "\n".join(f"- {correction}" for _, correction, _ in bloquantes),
            )
        )
    support = id_depuis_nom(lue.titre)
    if not RE_PROJET.fullmatch(support):
        blocs.append(
            ("forme", "Refusé : le titre doit contenir au moins une lettre ou un chiffre.")
        )
    if blocs:
        return refuser(blocs, chemins)
    # Spec 31 : le sens du texte, avant le rendu. `bloquant` refuse ; Jev (partie 2) n'ajoute
    # jamais qu'un avertissement, et ne part pas si le code refuse déjà.
    constats_sens: list[dict[str, Any]] = []
    if config.CONTROLE_SENS != "coupe":
        constats_sens, constats_jev = _controler_sens(
            racine, dossier, projet, lue, contenus, rejeu, ombre
        )
        refus = _refus_sens(constats_sens)
        if refus:
            suivi["motif"] = "sens"  # spec 32 : le refus est noté par `composer`, une fois
            suivi["familles"] = ["sens"]
            return Resultat(False, refus)
        if config.SENS_PAR_JEV and classifieur is not None:
            constats_sens += constats_jev(classifieur)
    # Spec 85 : la mise en scène, choisie par le moteur sur un contenu vérifié.
    gabarits, heros = _gabarits_du_moteur(lue, tables_rendu, contrats_, metriques_, regles)
    # Spec 101 : seules les analyses rattachées qui servent sont figées et rejouées.
    utilisees = perimetre.utilisees()
    rattaches = {i: contenu for i, contenu in fil.items() if i in utilisees}
    if rejeu is not None:
        recette = _recette(dossier, lue, list(rattaches)) if rattaches else {}
        demande_ecrite = lue.model_dump(mode="json", exclude_none=True)
        rejeu = {**rejeu, **(recette or {}), "demande": demande_ecrite}
    contenus = {**contenus, **rattaches}
    rendue, chemin_synthese = lue, None
    if not any(d.gabarit == "synthese" for _, d in _diapositives(lue)):
        rendue, chemin_synthese = _avec_synthese_construite(racine, dossier, lue, contenus, rejeu)
        if chemin_synthese is not None:
            gabarits[chemin_synthese] = "synthese"
    resultat = _rendre_et_publier(
        racine,
        dossier,
        support,
        rendue,
        contenus,
        rejeu,
        perimetre,
        constats_sens=constats_sens,
        suivi=suivi,
        documents=documents,
        # Spec 34 : un projet sensible ne consulte pas Jev pour la composition (spec 56).
        classifieur=None if est_sensible(racine, projet) else classifieur,
        vues=vues,
        gabarits=gabarits,
        origines_gabarits=dict.fromkeys(gabarits, "moteur"),
        heros=heros,
        forme_demandee=forme_demandee,
        construite=chemin_synthese,
        retouches=retouches,
        mise_en_page=mise_en_page or _mise_en_page_precedente(dossier, support),
    )
    assert isinstance(resultat, Resultat)  # sans `saisis`, aucun texte n'est renvoyé à revoir
    if resultat.ok and ignores:
        resultat = Resultat(resultat.ok, f"{resultat.texte}\n{LIGNE_MOTEUR}", resultat.fiche)
    return resultat


def _texte_compte_rendu(
    titre: str, support: str, fiche: dict[str, Any], hors_page: Sequence[Mapping[str, str]]
) -> str:
    """Spec 93 : le compte exact de pages et les constats laissés de côté, pour que l'agent ne
    dise ni « une page » quand il y en a deux, ni « tout y est » quand ce n'est pas le cas."""
    pages = fiche["pages"]
    texte = (
        f"Compte rendu « {titre} » publié ({support}, v{fiche['version']}) : "
        f"{pages} page{'s' if pages > 1 else ''} A4. L'utilisateur l'exporte en PDF par « Exporter »."
    )
    if hors_page:
        titres = ", ".join(f"« {h['titre']} »" for h in hors_page)
        texte += f" Hors page, faute de place (lisible dans le diaporama) : {titres}. {DIS_LE}"
    return texte


def mise_en_page_publiee(racine: Path, projet: str, artefact: Mapping[str, Any]) -> dict[str, Any]:
    """Spec 93 : la mise en page du dernier support du fil. Sa dernière version publiée fait foi (une
    restauration dans l'interface n'entre pas dans le fil), sinon sa fiche ; sans la clé, diaporama."""
    support = artefact.get("support")
    try:
        dossier = projet_existant(racine, projet)
        if isinstance(support, str) and RE_PROJET.fullmatch(support):
            dossier_support = sous(dossier, "supports", support)
            if dossier_support.is_dir() and (versions := versions_support(dossier_support)):
                return _mise_en_page_de(versions[max(versions)])
    except (OSError, ErreurProjet):
        pass
    return compte_rendu.valide(artefact.get("mise_en_page")) or {
        "forme": "diaporama",
        "pages": None,
    }


def _mise_en_page_precedente(dossier: Path, support: str) -> dict[str, Any] | None:
    """Spec 93 : celle de la dernière version publiée de ce support, ou `None`."""
    try:
        dossier_support = sous(dossier, "supports", support)
        versions = versions_support(dossier_support) if dossier_support.is_dir() else {}
        if not versions:
            return None
        resolu = lire_json(versions[max(versions)] / SUPPORT_JSON)
    except (OSError, ValueError, ErreurProjet):
        return None
    return compte_rendu.valide(resolu.get("mise_en_page")) if isinstance(resolu, dict) else None


def _rendre_et_publier(
    racine: Path,
    dossier: Path,
    support: str,
    lue: DemandeSupport,
    contenus: dict[str, bytes],
    rejeu: dict[str, Any] | None,
    perimetre: Perimetre,
    a_revoir: list[dict[str, Any]] | None = None,
    non_verifies: list[dict[str, Any]] | None = None,
    extra: dict[str, Any] | None = None,
    provenance: dict[str, Any] | None = None,
    constats_sens: list[dict[str, Any]] | None = None,
    suivi: dict[str, Any] | None = None,
    documents: citations.Documents | None = None,
    compositions: dict[str, str] | None = None,
    origines: dict[str, str] | None = None,
    exigees: dict[str, str] | None = None,
    classifieur: Any = None,
    mesures: dict[str, list[str]] | None = None,
    vues: dict[str, rendu.Vue] | None = None,
    gabarits: dict[str, str] | None = None,
    origines_gabarits: dict[str, str] | None = None,
    heros: set[str] | None = None,
    forme_demandee: str | None = None,
    construite: str | None = None,
    mises_en_avant: dict[str, str | None] | None = None,
    mesures_forcees: set[str] | None = None,
    apercu: dict[str, Any] | None = None,
    controle: Callable[[dict[str, Any]], str | None] | None = None,
    retouches: Sequence[str] = (),
    mise_en_page: dict[str, Any] | None = None,
    regles: requetes.Masquage | None = None,
) -> Resultat | list[dict[str, Any]]:
    """Résout `lue` (`rendu.resoudre`) et publie une nouvelle version de `support` (chemin
    commun à `composer` et `recomposer`). `rejeu` est écrit dans la version avec les
    `compositions` et `origines` résolues (`None` : aucun `rejeu.json`).

    Spec 51 : `documents` (hors de tout tour, si `None`) donne les titres qui remplacent les
    repères dans `support.json`, et les citations de la fiche.

    `a_revoir` (spec 14, décision 0006) : textes du modèle dont un nombre ou le sens ne tient
    plus, titres de diapositive compris (spec 55) ; s'il y en a, ils sont renvoyés sans rien
    publier. Les textes saisis non vérifiés arrivent par `non_verifies`.

    Spec 55 : `compositions` et `origines` (`{chemin de graphique: …}`) sont reprises tant
    qu'elles restent candidates ; `exigees` refuse la publication si un graphique n'a pas la
    composition demandée (`changer_composition`). Un support que le moteur ne sait pas résoudre
    est refusé.

    Spec 56 : `classifieur` (`composer` seulement, jamais au rejeu ni à l'édition) laisse Jev
    choisir la composition des graphiques qui en ont plusieurs ; `rejeu.json` la garde.

    Spec 29 : la fiche gagne `preuves`, `provenance` et `confiance`. `provenance` : celle des
    données figées d'une version éditée ; `None` la lit dans le projet.

    `suivi` (spec 32, `composer` seulement) reçoit le motif d'un refus et les codes des règles.

    Spec 85 (`composer` seulement) : `heros`, les diapositives où Jev départage chiffre héros
    et preuve ; `forme_demandee`, la forme nommée par l'utilisateur, dessinée si les données le
    permettent, sinon la candidate la plus proche, dite en une ligne du retour ; `retouches`, les
    lignes `ENCADRES_RETIRES` et `TRANSFORMATION_IGNOREE` (retour seul, jamais la fiche).

    Spec 89 : `mises_en_avant` et `mesures_forcees`, choix de l'utilisateur repris tels quels.
    `apercu` (un dict) reçoit le support résolu (`resolu`) et rien n'est écrit. `controle`
    refuse le support résolu (son message) avant toute écriture.

    Spec 93 : `mise_en_page` est écrite dans `support.json` et la fiche pour un compte rendu.

    Spec 101 : `perimetre`, celui du contrôle ; ses analyses rattachées sont dans `contenus`.

    Spec 110 : `regles`, celles des données figées d'une version ; `None` les calcule."""
    suivi = {} if suivi is None else suivi
    ombre: list[str] = suivi.setdefault("ombre", [])
    documents = documents or citations.Documents.du_dossier(dossier)
    titres_documents = documents.titres(t for c, t, _ in _entrees(lue) if citations.est_citable(c))
    marque = lire_marque(dossier)
    nom_marque = marque.get("name") if marque else None

    if a_revoir:
        return a_revoir
    ids = list(contenus)
    regles = regles or _masquage(dossier, rejeu, ids)
    affichee = _demande_affichee(lue, titres_documents)
    gabarits_imposes = dict(gabarits or {})
    resolu = _resoudre(
        racine,
        dossier,
        affichee,
        contenus,
        regles,
        marque,
        compositions,
        origines,
        mesures,
        gabarits_imposes,
        mises_en_avant,
        mesures_forcees,
    )
    if resolu is None:
        suivi["motif"] = "rendu"
        return Resultat(False, "Support non publié : le rendu ne sait pas résoudre ce support.")

    def essayer(imposees: dict[str, str]) -> dict[str, Any] | None:
        return _resoudre(
            racine,
            dossier,
            affichee,
            contenus,
            regles,
            marque,
            {**(compositions or {}), **imposees},
            {**(origines or {}), **dict.fromkeys(imposees, "utilisateur")},
            mesures,
            gabarits_imposes,
        )

    par_forme, ligne_forme, diapositive_forme = _forme_de_l_utilisateur(
        forme_demandee, resolu, essayer
    )
    par_jev, origines_jev, par_gabarits, origines_gabarit_jev = _composer_par_jev(
        racine,
        dossier,
        lue,
        resolu,
        contenus,
        regles,
        classifieur,
        {c for c in heros or set() if c != diapositive_forme},
    )
    if par_jev or par_gabarits or par_forme:
        # Une composition imposée (rejeu, édition) ou nommée par l'utilisateur l'emporte sur Jev.
        relu = _resoudre(
            racine,
            dossier,
            affichee,
            contenus,
            regles,
            marque,
            {**par_jev, **(compositions or {}), **par_forme},
            {**origines_jev, **(origines or {}), **dict.fromkeys(par_forme, "utilisateur")},
            mesures,
            {**gabarits_imposes, **par_gabarits},
            mises_en_avant,
            mesures_forcees,
        )
        resolu = relu if relu is not None else resolu
    graphiques = _graphiques(resolu)
    for chemin, composition in (exigees or {}).items():
        if graphiques.get(chemin, {}).get("composition") != composition:
            return Resultat(
                False, f"Composition refusée : {composition} n'est plus possible pour {chemin}."
            )
    refus_controle = controle(resolu) if controle is not None else None
    if refus_controle:
        return Resultat(False, refus_controle)
    avertissements = [
        *_avertissements_textes(lue, perimetre, ombre, construite),
        *_avertissements_rendu(resolu, ombre),
    ]
    pagination: dict[str, Any] | None = None
    if mise_en_page is not None and mise_en_page["forme"] == "compte_rendu":
        resolu["mise_en_page"] = mise_en_page
        # Paginé sur le support lu, donc masqué : un titre hors page sort dans le retour de l'outil.
        lu = rendu.lisible(
            resolu, _tables_rendu(contenus), *_contexte_rendu(racine, dossier), regles
        )
        pagination = compte_rendu.paginer(lu, mise_en_page["pages"])
    if apercu is not None:
        apercu["resolu"] = resolu
        return Resultat(True, "")

    supports = sous(dossier, "supports")
    try:
        creer_dossier(supports)
    except ErreurProjet as erreur:  # spec 46 : projet supprimé pendant le tour
        suivi["motif"] = "projet"
        return Resultat(False, f"Refusé : {erreur}")
    travail = Path(tempfile.mkdtemp(prefix=PREFIXE_TRAVAIL, dir=supports))
    try:
        for id_analyse, contenu in contenus.items():
            ecrire(travail / DOSSIER_DONNEES / f"{id_analyse}.csv", contenu)
        _copier_logo(dossier, resolu, travail)
        ecrire_json(travail / SUPPORT_JSON, resolu)
        fiche = {
            "support": support,
            "version": 0,
            "titre": lue.titre,
            "diapositives": len(resolu["diapositives"]),
            "avertissements": avertissements,
            "marque": nom_marque,
            # Spec 47 : d'où vient la version et quand elle est publiée (`extra` précise l'origine).
            "origine": "composition",
            "publie_le": datetime.now(UTC).isoformat(timespec="seconds"),
            **(extra or {}),
        }
        if pagination is not None:
            fiche["mise_en_page"] = mise_en_page
            fiche["pages"] = len(pagination["pages"])
        if non_verifies:
            fiche["textes_non_verifies"] = non_verifies
        fiche.update(
            _lignage(
                dossier,
                lue,
                contenus,
                regles,
                provenance,
                non_verifies,
                constats_sens,
                documents,
                vues or {},
                perimetre,
            )
        )
        # Spec 51 : un document périmé laisse passer la citation, la fiche le marque.
        perimes = [d["id"] for d in fiche["provenance"].get("documents") or [] if d["perime"]]
        if perimes and _actif_avert("DOCUMENT_PERIME", ombre):
            fiche["avertissements"] = [
                *fiche["avertissements"],
                *(f"{PREFIXE_DOCUMENT_PERIME} : @{i}." for i in perimes),
            ]
        if constats_sens:
            fiche["sens"] = constats_sens  # spec 31
        if rejeu is not None:
            # Spec 55 : la composition de chaque graphique et son origine, reprises au rejeu.
            gabarits_ecrits = {
                d["chemin"]: d["gabarit"]
                for d in resolu["diapositives"]
                if d.get("gabarit") not in rendu.GABARITS_STRUCTURE
            }
            origines_gabarits_ecrites: dict[str, str] = {}
            origines_g = origines_gabarits or {}
            for i, section in enumerate(lue.sections):
                for j, diapositive in enumerate(section.diapositives):
                    chemin = f"sections[{i}].diapositives[{j}]"
                    # Spec 85 : Jev, puis l'origine reprise ou posée par le moteur, puis la
                    # demande d'une version d'avant (`modele`), puis la règle.
                    if chemin in (origines_gabarit_jev or {}):
                        origines_gabarits_ecrites[chemin] = "jev"
                    elif chemin in origines_g:
                        origines_gabarits_ecrites[chemin] = origines_g[chemin]
                    elif diapositive.gabarit is not None:
                        origines_gabarits_ecrites[chemin] = "modele"
                    else:
                        origines_gabarits_ecrites[chemin] = "regle"
            rejeu = {
                **rejeu,
                "compositions": {c: g["composition"] for c, g in graphiques.items()},
                "origines": {c: g["choisie_par"] for c, g in graphiques.items()},
                # Spec 63 : les colonnes dessinées, pour qu'un libellé de mesure modifié ne
                # change pas le graphique.
                "mesures": {
                    c: list(g["encodage"]["valeurs"])
                    for c, g in graphiques.items()
                    if g["composition"] != rendu.TABLEAU
                },
                "gabarits": gabarits_ecrits,
                "origines_gabarits": origines_gabarits_ecrites,
            }
            # Spec 89 : la mesure et la mise en avant choisies par l'utilisateur.
            choisies = sorted(c for c in mesures_forcees or () if c in graphiques)
            if choisies:
                rejeu["origines_mesures"] = dict.fromkeys(choisies, "utilisateur")
            for c in choisies:
                # Un tableau dessine toutes les colonnes : la mesure choisie est gardée telle
                # quelle, pour qu'un retour à un graphique la dessine encore.
                if c not in rejeu["mesures"] and (mesures or {}).get(c):
                    rejeu["mesures"][c] = list((mesures or {})[c])
            # Une modalité choisie n'est gardée que si elle est dessinée et lisible (ni sensible
            # ni masquée) ; `None` (aucune mise en avant) est gardé tel quel.
            mises = {
                c: m
                for c, m in (mises_en_avant or {}).items()
                if c in graphiques
                and (
                    m is None or (graphiques[c].get("mise_en_avant") == m and regles.texte(m) == m)
                )
            }
            if mises:
                rejeu["mises_en_avant"] = mises
            if perimetre.rattachees:
                rejeu["preuves_rattachees"] = perimetre.rattachees  # spec 101
            if perimetre.comptes:
                rejeu["comptages"] = {
                    i: [
                        {"table": c.table, "colonne": c.colonne, "nombre": c.nombre}
                        for c in comptes
                    ]
                    for i, comptes in perimetre.comptes.items()
                }
            ecrire_json(travail / REJEU, rejeu)
        try:
            fiche = _publier(travail, sous(supports, support), fiche)
        except ErreurProjet as erreur:  # spec 46 : projet supprimé pendant le rendu
            suivi["motif"] = "projet"
            return Resultat(False, f"Refusé : {erreur}")
        except OSError:
            suivi["motif"] = "disque"
            return Resultat(
                False, "Publication impossible : le disque a refusé. Rien n'est publié."
            )
    finally:
        if travail.exists():
            with contextlib.suppress(OSError):
                shutil.rmtree(travail)

    if perimetre.rattachees:
        # Spec 101 : un compte, jamais le texte ni la valeur.
        nombre = sum(len(ids_) for ids_ in perimetre.rattachees.values())
        journal.noter(
            dossier,
            "preuve_rattachee",
            {"support": support, "version": fiche["version"], "nombre": nombre},
        )
    avertissements = fiche["avertissements"]
    if pagination is None:
        texte = (
            f"Support « {lue.titre} » publié ({support}, v{fiche['version']}) : "
            f"{fiche['diapositives']} diapositives."
        )
    else:
        texte = _texte_compte_rendu(lue.titre, support, fiche, pagination["hors_page"])
    if avertissements:
        texte += " Avertissements restants :\n" + "\n".join(f"- {a}" for a in avertissements)
    else:
        texte += " Aucun avertissement."
    lignes_impossibles = _lignes_compositions_impossibles(lue, resolu, compositions)
    if lignes_impossibles:
        texte += (
            f"\n{rendu.COMPOSITION_IMPOSSIBLE} : composition impossible, "
            "le défaut a été pris :\n" + "\n".join(lignes_impossibles)
        )
    if ligne_forme:
        texte += f"\n{ligne_forme}"
    if retouches:
        texte += "\n" + "\n".join(retouches)
    repete = _avertissements_gabarit_repete(resolu)
    if repete:
        texte += "\n" + "\n".join(repete)
    # Spec 31 : les constats de sens après les avertissements.
    if constats_sens:
        texte += "\nSens à vérifier (le texte dit autre chose que l'analyse) :\n" + "\n".join(
            f"- {c['chemin']} : {c['constat']}" for c in constats_sens
        )
    return Resultat(True, texte, fiche)


# --- Spec 14 : recette de rejeu et chemins des textes -------------------------------------------

REJEU = "rejeu.json"
CORRECTIF_SANS_REJEU = (
    "Cette version a été publiée sans recette de rejeu (`rejeu.json`) : recomposer le support "
    "une fois, puis utiliser la nouvelle version."
)
RE_CHEMIN = re.compile(
    r"(?P<support>titre|sous_titre)"
    r"|conclusion\[(?P<action>\d+)\]"
    r"|sections\[(?P<psection>\d+)\]\.diapositives\[(?P<pdiapositive>\d+)\]\."
    r"points\[(?P<point>\d+)\]"
    r"|sections\[(?P<section>\d+)\]\."
    r"(?:titre|diapositives\[(?P<diapositive>\d+)\]\."
    r"(?P<champ>titre|sous_titre|commentaire|mesure))"
)
LONGUEUR_TEXTE = 300
LONGUEUR_COMMENTAIRE = 600
FACULTATIFS = {"sous_titre", "commentaire", "mesure"}


def _plafond(genre: str | None) -> int:
    """Le plafond en caractères d'un texte saisi. Spec 101 : un point ou une action de 40 mots peut
    dépasser 300 caractères, il prend celui d'un commentaire."""
    return LONGUEUR_COMMENTAIRE if genre in ("commentaire", "action") else LONGUEUR_TEXTE


class TextesARevoir(ErreurProjet):
    """Textes du modèle dont un nombre ne se vérifie plus : `{chemin, texte, nombres}`."""

    def __init__(self, textes: list[dict[str, Any]]) -> None:
        self.textes = textes
        lignes = [
            f"- {t['chemin']} : "
            + (", ".join(map(str, t["nombres"])) if t.get("nombres") else t.get("constat", ""))
            for t in textes
        ]
        sens_seul = any(t.get("raison") == "sens" for t in textes)
        titre = "Textes à revoir :" if sens_seul else "Textes à revoir, nombres non retrouvés :"
        super().__init__(titre + "\n" + "\n".join(lignes))


def _recette(
    dossier: Path, demande: DemandeSupport, rattaches: Sequence[str] = ()
) -> dict[str, Any] | None:
    """`requetes` des analyses citées, puis des analyses `rattaches` (spec 101) (lues dans `analyses/<id>.json`) et `sources` : colonnes
    `{nom, type}` des tables qu'elles lisent, d'après le profil. Aucun chemin du disque.
    `None` si une analyse citée n'a pas de SQL lisible (méta absente, illisible, sans `sql` ou
    au `sql` vide)."""
    ids = list(dict.fromkeys([*_ids_cites(demande), *rattaches]))
    requetes: list[dict[str, str]] = []
    for id_analyse in ids:
        try:
            meta = lire_json(sous(dossier, "analyses", f"{id_analyse}.json"))
        except (OSError, ValueError, ErreurProjet):
            return None
        sql = meta.get("sql") if isinstance(meta, dict) else None
        if not isinstance(sql, str) or not sql.strip():
            return None
        description = meta.get("description") if isinstance(meta, dict) else None
        requetes.append(
            {
                "id": id_analyse,
                "sql": sql,
                "description": description if isinstance(description, str) else "",
            }
        )
    lues: set[str] = set()
    for requete in requetes:
        # Lues dans l'arbre, jamais par une liaison hors verrou (règle du lot 3).
        lues.update(tables_lues(requete["sql"]) or [])
    profils = profils_des_sources(dossier)
    sources = {
        table: [
            {"nom": c.get("nom"), "type": c.get("type")}
            for c in profils[table].get("colonnes") or []
            if isinstance(c, dict)
        ]
        for table in sorted(lues)
        if table in profils
    }
    return {"requetes": requetes, "sources": sources}


def _entrees(
    demande: DemandeSupport, mesures: bool = False, preuve: bool = False
) -> list[tuple[str, str, list[str] | None]]:
    """Les textes présents, dans l'ordre du support : `(chemin, texte, ids)`, `ids` étant les
    analyses de la diapositive (`None` : tout le support). `mesures` ajoute les mesures (absentes
    de la liste rendue par `lire_textes`). `preuve` (spec 77) : `ids` est le périmètre de preuve
    (`Diapositive.perimetre`) : table transformée en plus, aucune table pour une répétition."""
    entrees: list[tuple[str, str, list[str] | None]] = [("titre", demande.titre, None)]
    if demande.sous_titre:
        entrees.append(("sous_titre", demande.sous_titre, None))
    for i, section in enumerate(demande.sections):
        entrees.append((f"sections[{i}].titre", section.titre, None))
        for j, diapositive in enumerate(section.diapositives):
            base = f"sections[{i}].diapositives[{j}]"
            champs = [
                ("titre", diapositive.titre),
                ("sous_titre", diapositive.sous_titre),
                ("commentaire", diapositive.commentaire),
            ]
            if mesures:
                champs.append(("mesure", diapositive.mesure))
            ids = diapositive.perimetre() if preuve else diapositive.ids()
            entrees.extend((f"{base}.{champ}", texte, ids) for champ, texte in champs if texte)
            entrees.extend(
                (f"{base}.points[{k}]", point, ids)
                for k, point in enumerate(diapositive.points or [])
                if point
            )
    entrees.extend(
        (f"conclusion[{k}]", action, None) for k, action in enumerate(demande.conclusion)
    )
    return entrees


def _element(liste: Any, indice: str, chemin: str) -> Any:
    """`liste[indice]`, ou un refus si l'indice sort de la demande."""
    n = int(indice)
    if not isinstance(liste, list) or n >= len(liste):
        raise ErreurProjet(f"Chemin hors du support : {chemin}.")
    return liste[n]


def remplacer_textes(demande: DemandeSupport, textes: dict[str, str]) -> DemandeSupport:
    """La demande avec `textes` (`{chemin: texte}`) remplacés. Refus (`ErreurProjet`) : chemin
    hors liste ou hors de la demande, titre vide, texte trop long. Un sous-titre, un
    commentaire ou une mesure vidé est retiré."""
    brute: dict[str, Any] = demande.model_dump(mode="json", exclude_none=True)
    for chemin, texte in textes.items():
        trouve = RE_CHEMIN.fullmatch(chemin) if isinstance(chemin, str) else None
        if trouve is None:
            raise ErreurProjet(
                f"Chemin de texte refusé : {chemin!r}. Permis : titre, sous_titre, conclusion[i], "
                "sections[i].titre, sections[i].diapositives[j].titre, .sous_titre, .commentaire, "
                ".mesure, .points[k]."
            )
        if not isinstance(texte, str):
            raise ErreurProjet(f"{chemin} : texte attendu.")
        propre = texte.strip()
        champ = (
            trouve["support"]
            or trouve["champ"]
            or ("point" if trouve["point"] is not None else "titre")
        )
        limite = _plafond(_genre(chemin))
        if len(propre) > limite:
            raise ErreurProjet(f"{chemin} : {len(propre)} caractères, {limite} au plus.")
        # Spec 55 : les limites bloquantes de la composition valent aussi à l'édition.
        depasse = _trop_long(chemin, propre)
        if depasse is not None and depasse[0] in config.REGLES_BLOQUANTES:
            # La correction cite la taille, jamais le texte saisi.
            raise ErreurProjet(depasse[1])
        if not propre and champ not in FACULTATIFS:
            raise ErreurProjet(f"{chemin} : un titre ou une action ne peut pas être vide.")
        if trouve["action"] is not None:
            _element(brute.get("conclusion"), trouve["action"], chemin)
            brute["conclusion"][int(trouve["action"])] = propre
            continue
        cible: Any = brute
        if trouve["point"] is not None:
            section = _element(brute.get("sections"), trouve["psection"], chemin)
            diapositive = _element(section.get("diapositives"), trouve["pdiapositive"], chemin)
            points = diapositive.get("points")
            _element(points, trouve["point"], chemin)
            points[int(trouve["point"])] = propre
            continue
        if trouve["section"] is not None:
            cible = _element(brute.get("sections"), trouve["section"], chemin)
            if trouve["diapositive"] is not None:
                cible = _element(cible.get("diapositives"), trouve["diapositive"], chemin)
        if propre:
            cible[champ] = propre
        else:
            cible.pop(champ, None)
    try:
        return DemandeSupport.model_validate(brute)
    except ValidationError as erreur:
        raise ErreurProjet(_refus_forme(erreur)) from None


def textes_changes(demande: DemandeSupport, textes: dict[str, str]) -> dict[str, str]:
    """Les seuls `textes` qui changent un texte de `demande` (specs 14 et 15) : un texte égal au
    texte en place, espaces de bord retirées des deux côtés, est ignoré. Tous les chemins sont
    d'abord contrôlés (`remplacer_textes`), ignorés compris."""
    remplacer_textes(demande, textes)
    en_place = {chemin: texte for chemin, texte, _ in _entrees(demande, mesures=True)}
    return {
        chemin: texte
        for chemin, texte in textes.items()
        if texte.strip() != en_place.get(chemin, "").strip()
    }


def _controler_textes(
    lue: DemandeSupport,
    perimetre: Perimetre | dict[str, Lignes],
    saisis: set[str],
    documents: citations.Documents | None = None,
    ombre: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Textes libres contrôlés chemin par chemin (même périmètre que `_controler_chiffres`,
    titres de diapositive compris, spec 55) : `(a_revoir, non_verifies)`. Les titres viennent en dernier ; ils ne sont pas lus
    si `TITLE_NUMBER_UNVERIFIED` est retiré de `REGLES_BLOQUANTES` (ils avertissent alors).

    Spec 51 : un nombre couvert d'un repère valide (`documents`, hors de tout tour) est une
    citation. Un texte du modèle dont un repère ne tient plus est à revoir, `raison: "citation"`.

    Spec 101 : des tables seules valent un périmètre sans seuil ni analyse rattachée."""
    if isinstance(perimetre, dict):
        perimetre = Perimetre(perimetre)
    a_revoir: list[dict[str, Any]] = []
    non_verifies: list[dict[str, Any]] = []
    entrees = _entrees(lue, mesures=True, preuve=True)
    titres = [e for e in entrees if RE_TITRE_DIAPOSITIVE.fullmatch(e[0])]
    chemins_titres = {e[0] for e in titres}
    autres = [e for e in entrees if e[0] not in chemins_titres]
    if (
        TITRE_NON_VERIFIE not in config.REGLES_BLOQUANTES
        or _mode_avert(TITRE_NON_VERIFIE) == "coupe"
    ):
        titres = []
    for chemin, texte, ids in [*autres, *titres]:
        propres, contexte = perimetre.de(chemin, ids)
        repere = False
        if documents is not None and citations.est_citable(chemin):
            absents = [
                e
                for e in citations.preuves(
                    texte, propres, documents, citable=True, contexte=contexte
                )
                if e["etat"] == "absent"
            ]
            nombres = list(dict.fromkeys(e["nombre"] for e in absents))
            repere = any(e.get("refus") for e in absents)
        else:
            nombres = nombres_non_verifies(texte, list(propres.values()), contexte)
        if not nombres:
            continue
        if chemin in chemins_titres and not _actif_avert(TITRE_NON_VERIFIE, ombre):
            continue
        if chemin in saisis:
            non_verifies.append({"chemin": chemin, "nombres": nombres})
        else:
            a_revoir.append(
                {
                    "chemin": chemin,
                    "texte": texte,
                    "nombres": nombres,
                    **({"raison": "citation"} if repere else {}),
                }
            )
    return a_revoir, non_verifies


def recomposer(
    racine: Path,
    projet: str,
    support: str,
    demande: DemandeSupport,
    textes_saisis: list[str],
    origine: Literal["rejeu", "edition", "restauration"],
    *,
    requetes: list[dict[str, Any]],
    sources: Any,
    contenus: dict[str, bytes] | None = None,
    automatisation: str | None = None,
    provenance: dict[str, Any] | None = None,
    compositions: Any = None,
    origines: Any = None,
    exigees: dict[str, str] | None = None,
    mesures: Any = None,
    gabarits: Any = None,
    origines_gabarits: Any = None,
    suivi: dict[str, Any] | None = None,
    origines_mesures: Any = None,
    mises_en_avant: Any = None,
    apercu: bool = False,
    controle: Callable[[dict[str, Any]], str | None] | None = None,
    mise_en_page: Any = None,
    rattaches: Mapping[str, bytes] | None = None,
    comptages: Mapping[str, Sequence[chiffres.Comptage]] | None = None,
    copies: Mapping[str, Copie] | None = None,
) -> dict[str, Any]:
    """Chemin commun au rejeu (spec 14) et à l'édition (spec 15) : une nouvelle version de
    `support` (id gardé, jamais redérivé du titre), sa fiche en retour.

    `contenus` : CSV des analyses citées (ceux d'une version pour l'édition) ; `None` les lit
    dans `analyses/`. Un texte saisi non vérifié est signalé (décision 0006) ; un texte du
    modèle non vérifié lève `TextesARevoir` ; tout autre refus lève `ErreurProjet`. Rien n'est
    écrit en cas de refus. Spec 55 : `compositions` et `origines` de la version d'origine sont
    reprises quand elles sont encore candidates ; aucun appel au modèle ni à Jev.

    Spec 89 : `origines_mesures` et `mises_en_avant` portent les choix de l'utilisateur.
    `apercu` : rien n'est écrit ; rend `{resolu, textes_non_verifies}` au lieu d'une fiche.
    `controle` : refus du support résolu (`_rendre_et_publier`).

    Spec 93 : `mise_en_page`, celle d'une version restaurée ; `None` garde la dernière publiée.

    Spec 101 : `rattaches` (`contenus_rattaches`), les CSV des analyses rattachées de la version
    d'origine. Le rattachement est recalculé sur elles et sur les analyses du support ; celles qui
    ne servent plus quittent la version. `comptages` (`comptages_figes`) : ceux de cette version ;
    `None` (rejeu) les relit dans les sources.

    Spec 110 : `copies` (`copies_figees`), les analyses reprises d'une version."""
    dossier = projet_existant(racine, projet)
    if not isinstance(support, str) or not RE_PROJET.fullmatch(support):
        raise ErreurProjet(f"Identifiant de support invalide : {support!r}.")
    if contenus is None:
        lus = _lire_analyses(dossier, demande)
        if isinstance(lus, str):
            raise ErreurProjet(lus)
        contenus = lus
    tables = _tables(contenus)
    if isinstance(tables, str):
        raise ErreurProjet(tables)
    presents = {chemin for chemin, _, _ in _entrees(demande, mesures=True)}
    saisis = [c for c in dict.fromkeys(textes_saisis) if c in presents]
    documents = citations.Documents(racine, projet)  # spec 51 : hors de tout tour
    suivi = {} if suivi is None else suivi
    ombre: list[str] = []
    suivi["ombre"] = ombre
    # Spec 77 : la table transformée entre dans le contrôle des textes, comme à la composition.
    recette = {"requetes": requetes}
    rattaches = dict(rattaches or {})
    connues = {**rattaches, **contenus}
    regles = _masquage(dossier, recette, connues, copies)
    refus, vues = _controler_transformations(racine, dossier, demande, contenus, recette, regles)
    if refus:
        raise ErreurProjet(refus)
    # Spec 101 : une analyse déjà rattachée reste préférée à une autre du support. Réglage coupé,
    # rien de neuf n'est rattaché, mais une version publiée garde ses preuves.
    ordre = [*(i for i in rattaches if i in contenus), *contenus, *rattaches]
    if not config.PREUVE_RATTACHEE:
        ordre = list(rattaches)
    perimetre = _perimetre(
        racine,
        dossier,
        demande,
        contenus,
        vues,
        regles,
        documents,
        {i: connues[i] for i in ordre},
        comptages,
    )
    a_revoir, non_verifies = _controler_textes(
        demande,
        perimetre,
        set(saisis),
        documents,
        ombre,
    )
    if origine != "rejeu":
        # Édition et restauration : l'utilisateur agit sur cette version. Une citation qui ne
        # tient plus (document supprimé ou modifié) est signalée, elle ne bloque pas un autre texte.
        non_verifies += [
            {"chemin": t["chemin"], "nombres": t["nombres"]}
            for t in a_revoir
            if t.get("raison") == "citation"
        ]
        a_revoir = [t for t in a_revoir if t.get("raison") != "citation"]
    inutiles = set(rattaches) - set(contenus) - perimetre.utilisees()
    if inutiles:
        requetes = [r for r in requetes if r.get("id") not in inutiles]
        if provenance is not None:
            lues = provenance.get("analyses") or []
            provenance = {
                **provenance,
                "analyses": [a for a in lues if a.get("id") not in inutiles],
            }
    rejeu = {
        "demande": demande.model_dump(mode="json", exclude_none=True),
        "requetes": requetes,
        "sources": sources,
        "textes_saisis": saisis,
    }
    # Spec 31 : le sens, jamais bloquant ici. Au rejeu, un texte du modèle dont le sens ne tient
    # plus est à revoir (sauf en `coupe`) ; ailleurs, les constats vont dans la fiche.
    constats_sens: list[dict[str, Any]] = []
    if config.CONTROLE_SENS != "coupe" and not apercu:
        constats_sens, _ = _controler_sens(
            racine, dossier, projet, demande, contenus, rejeu, ombre, regles
        )
        if origine == "rejeu":
            deja = _sens_deja_signale(dossier, support)
            _a_revoir_sens(a_revoir, constats_sens, demande, set(saisis), deja)
    extra: dict[str, Any] = {"origine": origine}
    if automatisation is not None:
        extra["automatisation"] = automatisation
    # Une composition choisie par la règle est recalculée ; les autres sont reprises.
    imposees, origines_ = _par_chemin(compositions), _par_chemin(origines)
    gabarits_ = _par_chemin(gabarits)
    rendue, chemin_synthese = demande, None
    if _synthese_a_reconstruire(demande, gabarits_):
        # Spec 85 : la synthèse construite est refaite sur les titres et les données du jour.
        gabarits_ = {c: g for c, g in gabarits_.items() if g != "synthese"}
        rendue, chemin_synthese = _avec_synthese_construite(
            racine, dossier, demande, contenus, rejeu, regles
        )
        if chemin_synthese is not None:
            gabarits_[chemin_synthese] = "synthese"
    sortie_apercu: dict[str, Any] | None = {} if apercu else None
    resultat = _rendre_et_publier(
        racine,
        dossier,
        support,
        rendue,
        {**contenus, **{i: c for i, c in connues.items() if i in perimetre.utilisees()}},
        rejeu,
        perimetre,
        a_revoir=a_revoir,
        non_verifies=non_verifies,
        extra=extra,
        provenance=provenance,
        constats_sens=constats_sens,
        documents=documents,
        compositions={c: v for c, v in imposees.items() if origines_.get(c) != "regle"},
        origines=origines_,
        exigees=exigees,
        mesures=_mesures_par_chemin(mesures),
        gabarits=gabarits_,
        origines_gabarits=_par_chemin(origines_gabarits),
        vues=vues,
        suivi=suivi,
        construite=chemin_synthese,
        mises_en_avant=mises_en_avant_par_chemin(mises_en_avant),
        mesures_forcees=mesures_choisies(origines_mesures),
        apercu=sortie_apercu,
        controle=controle,
        mise_en_page=compte_rendu.valide(mise_en_page)
        or _mise_en_page_precedente(dossier, support),
        regles=regles,
    )
    if isinstance(resultat, list):
        raise TextesARevoir(resultat)
    if sortie_apercu is not None:
        if not resultat.ok:
            raise ErreurProjet(nettoye(resultat, racine).texte)
        return {"resolu": sortie_apercu["resolu"], "textes_non_verifies": non_verifies}
    resultat = nettoye(resultat, racine)
    if not resultat.ok or resultat.fiche is None:
        raise ErreurProjet(resultat.texte)
    if suivi is not None:
        suivi["texte"] = resultat.texte
    return resultat.fiche


def lire_rejeu(racine: Path, projet: str, support: str, version: int) -> tuple[Path, dict]:
    """Dossier de la version et contenu de son `rejeu.json`, ou un refus qui dit de recomposer."""
    dossier = projet_existant(racine, projet)
    if not isinstance(support, str) or not RE_PROJET.fullmatch(support):
        raise ErreurProjet(f"Identifiant de support invalide : {support!r}.")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ErreurProjet(f"Version de support invalide : {version!r}.")
    dossier_version = sous(dossier, "supports", support, f"v{version}")
    if not dossier_version.is_dir():
        raise ErreurProjet(f"Support inconnu : {support}, version {version}.")
    fichier = dossier_version / REJEU
    if not fichier.is_file():
        raise ErreurProjet(CORRECTIF_SANS_REJEU)
    rejeu = lire_json(fichier)
    if not isinstance(rejeu, dict):
        raise ErreurProjet(CORRECTIF_SANS_REJEU)
    # Spec 76 : une demande écrite avant la spec porte `intention`, retiré une seule fois ici.
    rejeu["demande"] = sans_intention(rejeu.get("demande"))
    return dossier_version, rejeu


# --- Spec 15 : modifier et lire les textes ------------------------------------------------------


def lire_textes(racine: Path, projet: str, support: str, version: int) -> dict[str, Any]:
    """`{textes: [{chemin, texte, limite}]}` de la demande de la version, dans l'ordre du
    support. `limite` (spec 55) : `{max, unite}`, la limite qui refuse le champ à l'édition
    (`unite` : `caracteres` ou `mots`)."""
    _, rejeu = lire_rejeu(racine, projet, support, version)
    demande = DemandeSupport.model_validate(rejeu.get("demande"))
    return {
        "textes": [
            {"chemin": c, "texte": t, "limite": limite_d_edition(c)}
            for c, t, _ in _entrees(demande)
        ]
    }


def limite_d_edition(chemin: str) -> dict[str, Any]:
    """`{max, unite}` : la limite bloquante du champ (spec 55), sinon son plafond en caractères."""
    genre = _genre(chemin)
    if genre is not None:
        code, maximum, _, _, unite, _ = _limites(genre)
        if code in config.REGLES_BLOQUANTES:
            return {"max": maximum, "unite": unite}
    return {"max": _plafond(genre), "unite": "caracteres"}


def _contenus_figes(dossier_version: Path, demande: DemandeSupport) -> dict[str, bytes]:
    """CSV figés (`donnees/`) des analyses citées par `demande`, ou un refus."""
    contenus: dict[str, bytes] = {}
    for section in demande.sections:
        for diapositive in section.diapositives:
            for id_analyse in diapositive.ids():
                if not RE_PROJET.fullmatch(id_analyse):
                    raise ErreurProjet(f"Id d'analyse invalide : {id_analyse!r}.")
                fichier = sous(dossier_version, DOSSIER_DONNEES, f"{id_analyse}.csv")
                if not fichier.is_file():
                    raise ErreurProjet(f"Données de la version absentes : {id_analyse}.")
                contenus[id_analyse] = fichier.read_bytes()
    return contenus


def modifier_textes(
    racine: Path,
    projet: str,
    support: str,
    version: int,
    modifications: list[dict[str, Any]],
) -> dict[str, Any]:
    """Publie la version suivante avec `modifications` (`[{chemin, texte}]`) appliquées, sur les
    données de la version modifiée (aucune requête relancée). Rend sa fiche."""
    if not isinstance(modifications, list) or not modifications:
        raise ErreurProjet("Aucune modification reçue.")
    textes: dict[str, str] = {}
    for modification in modifications:
        if not isinstance(modification, dict) or not isinstance(modification.get("chemin"), str):
            raise ErreurProjet("Modification invalide : `{chemin, texte}` attendu.")
        texte = modification.get("texte")
        if not isinstance(texte, str):
            raise ErreurProjet(f"{modification['chemin']} : texte attendu.")
        textes[modification["chemin"]] = texte
    _, rejeu = lire_rejeu(racine, projet, support, version)
    en_place = DemandeSupport.model_validate(rejeu.get("demande"))
    textes = textes_changes(en_place, textes)
    if not textes:
        raise ErreurProjet("Aucun texte modifié : chaque texte reçu est égal au texte en place.")
    from constat import edition  # import différé : `edition` importe ce module

    # Spec 89 : un cas de l'édition (données figées de la version, provenance figée).
    suivi: dict[str, Any] = {}
    changements = [{"type": "texte", "chemin": c, "texte": t} for c, t in textes.items()]
    fiche = edition.appliquer(racine, projet, support, version, changements, suivi=suivi)
    # Spec 32 : en dernier, les chemins des textes réécrits, jamais les textes.
    details = {"support": support, "version": fiche.get("version"), "chemins": list(textes)}
    if suivi.get("ombre"):
        details["ombre"] = suivi["ombre"]
    with contextlib.suppress(ErreurProjet, OSError):
        journal.noter(projet_existant(racine, projet), "texte_reecrit", details)
    return fiche


# --- Spec 29 : preuves, provenance et confiance d'une version -----------------------------------

FICHE = "fiche.json"
CHAMPS_LIGNAGE = ("preuves", "provenance", "confiance")
# Chemin du titre d'une diapositive (spec 14), contrôlé à part au rejeu (spec 55).
RE_TITRE_DIAPOSITIVE = re.compile(r"sections\[\d+\]\.diapositives\[\d+\]\.titre")


def _fiche_de(dossier_version: Path) -> dict[str, Any]:
    """`fiche.json` de la version, `{}` s'il manque ou ne se lit pas."""
    try:
        fiche = lire_json(dossier_version / FICHE)
    except (OSError, ValueError, ErreurProjet):
        return {}
    return fiche if isinstance(fiche, dict) else {}


def _meta(dossier: Path, id_analyse: str) -> dict[str, Any]:
    try:
        meta = lire_json(sous(dossier, "analyses", f"{id_analyse}.json"))
    except (OSError, ValueError, ErreurProjet):
        return {}
    return meta if isinstance(meta, dict) else {}


def _avertissements_analyse(brutes: Any) -> list[dict[str, str]]:
    return [
        {"code": a["code"], "texte": a["texte"]}
        for a in (brutes if isinstance(brutes, list) else [])
        if isinstance(a, dict)
        and isinstance(a.get("code"), str)
        and isinstance(a.get("texte"), str)
    ]


def _tables_lues(meta: dict[str, Any]) -> list[str]:
    """Spec 22 : les tables de `sources` de la méta, sinon celles que cite le SQL."""
    sources = meta.get("sources")
    if isinstance(sources, dict):
        return [t for t in sources if isinstance(t, str)]
    sql = meta.get("sql")
    if not isinstance(sql, str):
        return []
    # Lues dans l'arbre (`requetes.lire_arbre`), jamais par une liaison hors verrou.
    return tables_lues(sql) or []


def _source(dossier: Path, table: str, profil: dict[str, Any]) -> dict[str, Any]:
    """`{table, depose_le, empreinte, lignes, date_max}` ; `date_max` ignore les colonnes
    sensibles du contrat (aucune de leurs valeurs dans la fiche)."""
    sensibles = set(contrats.colonnes_sensibles(dossier, table))
    dates = [
        c["max"]
        for c in profil.get("colonnes") or []
        if isinstance(c, dict)
        and c.get("type") == "date"
        and c.get("nom") not in sensibles
        and isinstance(c.get("max"), str)
    ]
    return {
        "table": table,
        "depose_le": profil.get("depose_le"),
        "empreinte": profil.get("empreinte") or empreinte_source(dossier, table, profil),
        "lignes": profil.get("lignes"),
        "date_max": max(dates, default=None),
    }


def _outils(anciens: Any = None) -> dict[str, str]:
    """Versions de DuckDB (celle du calcul, gardée pour une version éditée) et du moteur de
    rendu de constat (spec 55)."""
    duckdb_avant = anciens.get("duckdb") if isinstance(anciens, dict) else None
    return {
        "duckdb": duckdb_avant if isinstance(duckdb_avant, str) else duckdb.__version__,
        "rendu": f"constat {reglages.version_paquet('constat-agent')}",
    }


def _provenance(dossier: Path, ids: list[str]) -> dict[str, Any]:
    """Sources lues par les analyses `ids`, ces analyses et les versions des outils."""
    profils = profils_des_sources(dossier)
    analyses: list[dict[str, Any]] = []
    lues: list[str] = []
    sans_empreinte: set[str] = set()
    for id_analyse in ids:
        meta = _meta(dossier, id_analyse)
        calculee_le = meta.get("calculee_le")
        analyses.append(
            {
                "id": id_analyse,
                "calculee_le": calculee_le if isinstance(calculee_le, str) else None,
                "certifiee": certifiees.est_certifiee(dossier, id_analyse),  # spec 30
                "avertissements": _avertissements_analyse(meta.get("avertissements")),
            }
        )
        lues.extend(t for t in _tables_lues(meta) if t not in lues)
        if not isinstance(meta.get("sources"), dict):
            sans_empreinte.update(_tables_lues(meta))
    sources = [_source(dossier, t, profils[t]) for t in lues if t in profils]
    return {
        # Spec 110 : une analyse d'avant la spec 22 ne dit pas quel dépôt elle a lu. Celui du jour
        # ferait passer ses valeurs pour celles de la source.
        "sources": [
            {**s, "empreinte": None} if s["table"] in sans_empreinte else s for s in sources
        ],
        "analyses": analyses,
        "outils": _outils(),
    }


def _confiance(
    preuves: list[dict[str, Any]],
    provenance: dict[str, Any],
    non_verifies: list[dict[str, Any]] | None,
    constats_sens: list[dict[str, Any]] | None = None,
    avec_citations: bool = False,
    demande: DemandeSupport | None = None,
    rattachees: Mapping[str, list[str]] | None = None,
) -> str:
    """`non_verifie` l'emporte sur `a_verifier`, qui l'emporte sur `verifie_avec_citations` (spec
    51 : au moins un chiffre repris d'un document), qui l'emporte sur `verifie`. Spec 55 : les
    nombres des titres de diapositive comptent comme ceux des autres textes ; aucun rendu vérifié
    n'est attendu. Spec 74 : `a_verifier` ne vient que d'une réserve (`demontre`) portée par une
    analyse citée par une diapositive hors annexe (`demande`), ou d'un constat de sens
    `demontre` ; une hypothèse, un éclairage ou une cause ne comptent pas. Spec 101 : une analyse
    rattachée à un texte hors annexe (`rattachees`) compte comme une analyse citée."""
    absent = any(n.get("etat") == "absent" for p in preuves for n in p["nombres"])
    if non_verifies or absent:
        return "non_verifie"
    analyses = provenance.get("analyses") or []
    citees = _analyses_hors_annexe(demande, rattachees or {})
    reserve = any(
        registre.classe(w["code"]) == registre.DEMONTRE
        for a in analyses
        if isinstance(a, dict) and (citees is None or a.get("id") in citees)
        for w in a.get("avertissements") or []
    )
    sens_demontre = any(
        registre.classe_du_constat(c) == registre.DEMONTRE for c in constats_sens or []
    )
    if reserve or sens_demontre:
        return "a_verifier"
    return "verifie_avec_citations" if avec_citations else "verifie"


def _analyses_hors_annexe(
    demande: DemandeSupport | None, rattachees: Mapping[str, list[str]]
) -> set[str] | None:
    """Spec 74 : les analyses citées par une diapositive hors annexe, ou rattachées (spec 101) à un
    texte hors annexe ; `None` sans demande."""
    if demande is None:
        return None
    annexes = tuple(f"{chemin}." for chemin, d in _diapositives(demande) if d.annexe is True)
    citees = {i for _, d in _diapositives(demande) if d.annexe is not True for i in d.ids()}
    return citees.union(*(ids for c, ids in rattachees.items() if not c.startswith(annexes)))


Masques = dict[str, tuple[list[str], list[list[str]]]]


def _masques(contenus: dict[str, bytes], regles: requetes.Masquage) -> tuple[Masques, Masques]:
    """Tableaux bruts et tableaux masqués (règles de l'aperçu), par analyse."""
    bruts: Masques = {}
    masques: Masques = {}
    for id_analyse, contenu in contenus.items():
        colonnes, lignes = requetes.tableau(contenu, id_analyse)
        bruts[id_analyse] = (colonnes, lignes)
        masques[id_analyse] = (colonnes, regles.masquer(id_analyse, lignes))
    return bruts, masques


def _cachee(masques: Masques) -> chiffres.Cachee:
    """Une cellule ne sort pas si l'aperçu la masque, si elle est introuvable, ou si son nom de
    colonne n'est pas unique (`csv.DictReader` garde la dernière, l'en-tête la première)."""

    def cachee(analyse: str, rang: int, colonne: str) -> bool:
        colonnes, lignes = masques.get(analyse, ([], []))
        if colonnes.count(colonne) != 1 or not 1 <= rang <= len(lignes):
            return True
        ligne = lignes[rang - 1]
        indice = colonnes.index(colonne)
        return indice >= len(ligne) or ligne[indice] == requetes.MASQUE

    return cachee


def copies_figees(
    rejeu: Mapping[str, Any], provenance: Any, contenus: Mapping[str, bytes]
) -> dict[str, requetes.Copie]:
    """Spec 110 : les analyses figées d'une version, avec ce qu'elle a noté de ses sources :
    empreintes (`provenance`) et colonnes (`rejeu["sources"]`)."""
    lues = provenance.get("sources") if isinstance(provenance, dict) else None
    empreintes = {
        s["table"]: s["empreinte"]
        for s in (lues if isinstance(lues, list) else [])
        if isinstance(s, dict)
        and isinstance(s.get("table"), str)
        and isinstance(s.get("empreinte"), str)
    }
    sources = rejeu.get("sources")
    colonnes = {
        table: {str(c.get("nom")): c.get("type") for c in liste if isinstance(c, dict)}
        for table, liste in (sources.items() if isinstance(sources, dict) else ())
        if isinstance(liste, list)
    }
    return {i: requetes.Copie(c, empreintes, colonnes) for i, c in contenus.items()}


def regles_de_version(
    dossier: Path, rejeu: dict[str, Any], provenance: Any, contenus: Mapping[str, bytes]
) -> requetes.Masquage:
    """Spec 110 : le seul chemin vers le masquage d'une version publiée. Ses données sont figées, non
    masquées : les valeurs sensibles que ses sources ont perdues se cherchent aussi en elles."""
    return _masquage(dossier, rejeu, contenus, copies_figees(rejeu, provenance, contenus))


def _masquage(
    dossier: Path,
    rejeu: dict[str, Any] | None,
    ids: Iterable[str],
    copies: Mapping[str, requetes.Copie] | None = None,
) -> requetes.Masquage:
    return requetes.masquage(dossier, _sqls(rejeu, list(ids)), copies)


def _sqls(rejeu: dict[str, Any] | None, ids: list[str]) -> dict[str, str | None]:
    """Le SQL de chaque analyse dans la recette de la version, `None` s'il manque."""
    requetes_ = (rejeu or {}).get("requetes")
    connus = {
        r["id"]: r.get("sql")
        for r in (requetes_ if isinstance(requetes_, list) else [])
        if isinstance(r, dict) and isinstance(r.get("id"), str)
    }
    return {i: s if isinstance(s := connus.get(i), str) else None for i in ids}


def _preuves(
    demande: DemandeSupport,
    perimetre: Perimetre,
    cachee: chiffres.Cachee,
    documents: citations.Documents,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """`([{chemin, nombres}], citations)` des textes qui portent un nombre, titres de diapositive
    compris (à titre d'information) ; même périmètre que le contrôle des chiffres. Spec 51 : un
    nombre repris d'un document a l'état `cite` ; `citations` : `{chemin, nombre, document,
    passage, tient}`."""
    sortie: list[dict[str, Any]] = []
    reprises: list[dict[str, Any]] = []
    for chemin, texte, ids in _entrees(demande, mesures=True, preuve=True):
        propres, contexte = perimetre.de(chemin, ids)
        nombres = citations.preuves(
            texte,
            propres,
            documents,
            cachee,
            citable=citations.est_citable(chemin),
            contexte=contexte,
        )
        reprises += citations.separer(chemin, nombres)
        if nombres:
            sortie.append({"chemin": chemin, "nombres": _tables_nommees(nombres)})
    return sortie, reprises


def _preuves_encadres(
    demande: DemandeSupport,
    tables: Mapping[str, list[dict[str, str]]],
    cachee: chiffres.Cachee,
    colonnes_sensibles: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Spec 78 : chaque cellule désignée par un encadré entre dans les preuves de la fiche,
    comme un nombre cité (`{analyse, colonne, ligne}`), sauf si le contrat du moment la masque
    ou si sa colonne est devenue sensible."""
    sortie: list[dict[str, Any]] = []
    for i, section in enumerate(demande.sections):
        for j, diapositive in enumerate(section.diapositives):
            ids = diapositive.ids()
            for k, encadre in enumerate(diapositive.encadres or []):
                id_analyse = encadre.analyse or (ids[0] if len(ids) == 1 else None)
                if not id_analyse or id_analyse not in tables:
                    continue
                ligne = encadre.rang()
                lignes = tables[id_analyse]
                if ligne < 1 or ligne > len(lignes) or encadre.colonne not in lignes[0]:
                    continue
                if encadre.colonne in (colonnes_sensibles or set()) or cachee(
                    id_analyse, ligne, encadre.colonne
                ):
                    continue
                cellule = lignes[ligne - 1].get(encadre.colonne, "")
                if not RE_NOMBRE.fullmatch(str(cellule).strip()):
                    continue
                sortie.append(
                    {
                        "chemin": f"sections[{i}].diapositives[{j}].encadres[{k}]",
                        "nombres": [
                            {
                                "nombre": str(cellule),
                                "etat": "retrouve",
                                "cellules": [
                                    {
                                        "analyse": id_analyse,
                                        "colonne": encadre.colonne,
                                        "ligne": ligne,
                                    }
                                ],
                            }
                        ],
                    }
                )
    return sortie


def _tables_nommees(nombres: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Spec 77 : une cellule d'une table transformée porte l'id d'origine (`analyse`) et la
    `transformation`, pas l'identité interne `<id>~<transformation>`."""
    sortie: list[dict[str, Any]] = []
    for n in nombres:
        cellules = []
        for c in n.get("cellules") or []:
            analyse, _, transformation = str(c.get("analyse")).partition(SEPARATEUR_TABLE)
            cellules.append(
                {**c, "analyse": analyse, "transformation": transformation} if transformation else c
            )
        sortie.append({**n, "cellules": cellules} if "cellules" in n else n)
    return sortie


def _masques_des_vues(
    vues: Mapping[str, rendu.Vue], regles: requetes.Masquage
) -> tuple[Masques, Masques]:
    """Spec 77 : les tableaux bruts et masqués des tables transformées, par identité."""
    bruts: Masques = {}
    masques: Masques = {}
    for cle, vue in vues.items():
        id_analyse = cle.split(SEPARATEUR_TABLE)[0]
        bruts[cle] = (vue.colonnes, vue.lignes)
        masques[cle] = (vue.colonnes, regles.masquer(id_analyse, vue.lignes))
    return bruts, masques


def _suivi_fois(texte: str, fin: Any) -> bool:
    return (
        isinstance(fin, int)
        and re.match(r"[\s\u00a0\u202f]*fois(?!\w)", texte[fin:], re.IGNORECASE) is not None
    )


def _cellule_calcul(
    analyse: str, colonne: str, rang: int, ligne: dict[str, str], cachee: chiffres.Cachee
) -> dict[str, Any]:
    return {
        "analyse": analyse,
        "colonne": colonne,
        "ligne": rang,
        "repere": chiffres._repere(analyse, rang, ligne, cachee),
    }


def _division(a: Decimal, b: Decimal) -> Decimal | None:
    if b == 0:
        return None
    try:
        return a / b
    except (InvalidOperation, ArithmeticError):
        return None


def _correspond(lu: Any, valeur: Decimal | None) -> bool:
    return valeur is not None and chiffres._echelle(lu, valeur) is not None


def _correspond_echelle(lu: Any, valeur: Decimal | None, echelle: int) -> bool:
    """Le nombre écrit vaut-il `valeur` à cette seule échelle ? (Spec 75 : un pourcentage ne se
    compare qu'à l'échelle -2 ; un rapport de 20 ne vaut pas « 20 % ».)"""
    if valeur is None:
        return False
    compare = valeur if lu.signe else abs(valeur)
    try:
        arrondi = compare.scaleb(lu.precision - echelle).to_integral_value(rounding=ROUND_HALF_UP)
    except (ArithmeticError, InvalidOperation):
        return False
    return arrondi == lu.attendu


def _unites_des_analyses(dossier: Path, ids: list[str]) -> dict[tuple[str, str], set[str]]:
    """Unités au contrat des colonnes de chaque analyse du fil, pour n'apparier sur une même
    ligne que deux colonnes de même unité (`""` si aucune unité connue)."""
    unites: dict[tuple[str, str], set[str]] = {}
    for id_analyse in ids:
        sources = _meta(dossier, id_analyse).get("sources")
        if not isinstance(sources, dict):
            continue
        for table in sources:
            if not isinstance(table, str):
                continue
            try:
                contrat = contrats.contrat_de(dossier, table)
            except (OSError, ValueError, ErreurProjet):
                continue
            for colonne in contrat.get("colonnes") or []:
                if not isinstance(colonne, dict) or not isinstance(colonne.get("nom"), str):
                    continue
                unite = str(colonne.get("unite") or "")
                unites.setdefault((id_analyse, colonne["nom"].lower()), set()).add(unite)
    return unites


def _unite(profil: dict[tuple[str, str], set[str]], analyse: str, colonne: str) -> str | None:
    valeurs = profil.get((analyse, colonne.lower()))
    if not valeurs:
        return ""
    return next(iter(valeurs)) if len(valeurs) == 1 else None


ABREVIATIONS_MOIS = frozenset(
    {"janv", "jan", "fevr", "fev", "avr", "juil", "sept", "sep", "oct", "nov", "dec"}
)


def _point_d_abreviation(texte: str, separateur: re.Match[str]) -> bool:
    """Un point après une abréviation de mois suivie d'une année (« nov. 2024 ») ne finit pas
    la phrase."""
    if separateur.group(0) != ".":
        return False
    avant = re.search(r"([A-Za-zÀ-ÖØ-öø-ÿ]+)$", texte[: separateur.start()])
    if avant is None or valeurs.forme(avant.group(1)) not in ABREVIATIONS_MOIS:
        return False
    return re.match(r"\s*\d{4}\b", texte[separateur.end() :]) is not None


def _phrase_du_nombre(texte: str, entree: dict[str, Any]) -> str:
    """La phrase de `texte` qui porte le nombre (mêmes séparateurs que `sens.RE_PHRASE`,
    abréviations de mois suivies d'une année comprises)."""
    debut = entree.get("debut")
    if not isinstance(debut, int):
        return texte
    pos = 0
    for separateur in sens.RE_PHRASE.finditer(texte):
        if _point_d_abreviation(texte, separateur):
            continue
        if pos <= debut < separateur.start():
            return texte[pos : separateur.start()]
        pos = separateur.end()
    return texte[pos:]


def _libelles_ligne(
    analyse: str, rang: int, ligne: dict[str, str], cachee: chiffres.Cachee
) -> list[str]:
    """Les libellés textuels d'une ligne d'analyse (cellules non numériques, non masquées)."""
    libelles: list[str] = []
    for colonne, valeur in ligne.items():
        if cachee(analyse, rang, colonne):
            continue
        texte = str(valeur).strip()
        if not texte:
            continue
        if chiffres._cellule_numerique(valeur) is not None and _cle_periode(texte) is None:
            continue
        libelles.append(texte)
    return libelles


MOIS_EN_LETTRES: dict[str, int] = {
    **{
        valeurs.forme(nom): rang
        for rang, nom in enumerate(
            (
                "janvier",
                "février",
                "mars",
                "avril",
                "mai",
                "juin",
                "juillet",
                "août",
                "septembre",
                "octobre",
                "novembre",
                "décembre",
            ),
            start=1,
        )
    },
    "janv": 1,
    "jan": 1,
    "fevr": 2,
    "fev": 2,
    "avr": 4,
    "juil": 7,
    "sept": 9,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}
RE_MOIS_LIBELLE = re.compile(r"(\d{4})[-/](0?[1-9]|1[0-2])")
RE_TRIMESTRE_LIBELLE = re.compile(r"(\d{4})[-/ ]?[TQ]([1-4])", re.IGNORECASE)
RE_ANNEE_LIBELLE = re.compile(r"\d{4}")


def _cle_periode(libelle: str) -> str | None:
    """Clé canonique d'un libellé de période (`2024-11` → `mois:2024-11`, `2024-T1` →
    `trimestre:2024-T1`, `2024` → `annee:2024`), ou `None`."""
    texte = libelle.strip()
    if trouve := RE_MOIS_LIBELLE.fullmatch(texte):
        return f"mois:{trouve[1]}-{int(trouve[2]):02d}"
    if trouve := RE_TRIMESTRE_LIBELLE.fullmatch(texte):
        return f"trimestre:{trouve[1]}-T{trouve[2]}"
    if RE_ANNEE_LIBELLE.fullmatch(texte):
        return f"annee:{texte}"
    return None


def _periodes_citees(mots: Sequence[tuple[str, str]]) -> set[str]:
    """Périodes écrites en toutes lettres dans la phrase : « novembre 2024 », « nov. 2024 »,
    « T1 2024 », « 2024 »."""
    formes = [f for _, f in mots]
    trouvees: set[str] = set()
    for i, forme in enumerate(formes):
        if RE_ANNEE_LIBELLE.fullmatch(forme):
            trouvees.add(f"annee:{forme}")
        if forme in MOIS_EN_LETTRES:
            mois = MOIS_EN_LETTRES[forme]
            for j in (i + 1, i - 1):
                if 0 <= j < len(formes) and RE_ANNEE_LIBELLE.fullmatch(formes[j]):
                    trouvees.add(f"mois:{formes[j]}-{mois:02d}")
        if (trimestre := re.fullmatch(r"[tq]([1-4])", forme)) is not None:
            for j in (i + 1, i - 1):
                if 0 <= j < len(formes) and RE_ANNEE_LIBELLE.fullmatch(formes[j]):
                    trouvees.add(f"trimestre:{formes[j]}-T{trimestre[1]}")
    return trouvees


def _cite_ligne(
    libelles: Sequence[str], mots: Sequence[tuple[str, str]], periodes: set[str] | None = None
) -> bool:
    periodes = _periodes_citees(mots) if periodes is None else periodes
    for libelle in libelles:
        if valeurs.terme_cite(libelle, mots) is not None:
            return True
        cle = _cle_periode(libelle)
        if cle is not None and cle in periodes:
            return True
    return False


def _calcul_du_nombre(
    entree: dict[str, Any],
    texte: str,
    tables: dict[str, list[dict[str, str]]],
    cachee: chiffres.Cachee,
    unites: dict[tuple[str, str], set[str]],
) -> tuple[str, list[dict[str, Any]]] | None:
    """Spec 75 (relecture) : un nombre absent, retrouvé par un calcul simple sur les cellules
    d'une même analyse du fil (colonnes hors données retirées, cellules masquées exclues,
    colonnes de calendrier et de rang jamais opérandes). Total = somme d'une colonne, sans
    condition ; part = cellule / total de sa colonne si la phrase cite le libellé de sa ligne ;
    écart, rapport et variation entre deux lignes si la phrase cite les libellés des deux
    lignes ; entre deux colonnes d'une même ligne seulement si les deux unités sont connues,
    égales, et que le libellé de la ligne est cité. Un libellé de période se reconnaît aussi
    écrit en toutes lettres (« novembre 2024 », « nov. 2024 », « T1 2024 », « 2024 »). Quand la
    phrase cite les libellés des opérandes, le calcul est permis quel que soit le nombre de
    lignes ; `MAX_LIGNES_RECONCILIEES` ne borne plus que les calculs sans libellé (aucun hors
    total)."""
    try:
        trouve = chiffres.RE_NOMBRE.fullmatch(str(entree.get("nombre", "")))
    except (re.error, TypeError):
        trouve = None
    if trouve is None:
        return None
    lu = chiffres._lu(trouve)
    if lu is None:
        return None
    suffixe = trouve["suffixe"]
    if suffixe == "%":
        mode = "pourcent"
    elif suffixe is None and _suivi_fois(texte, entree.get("fin")):
        mode = "fois"
    else:
        mode = "simple"
    mots = valeurs.mots_lus(_phrase_du_nombre(texte, entree))
    periodes = _periodes_citees(mots)
    libelles: dict[tuple[str, int], list[str]] = {}

    def citee(analyse: str, rang: int) -> bool:
        return _cite_ligne(libelles.get((analyse, rang), []), mots, periodes)

    colonnes: list[tuple[str, Decimal, list[tuple[int, Decimal, dict[str, Any]]]]] = []
    paires: list[list[tuple[Decimal, dict[str, Any]]]] = []
    for analyse, lignes in tables.items():
        par_colonne: dict[str, list[tuple[int, Decimal, dict[str, Any]]]] = {}
        for rang, ligne in enumerate(lignes, start=1):
            libelles[(analyse, rang)] = _libelles_ligne(analyse, rang, ligne, cachee)
            dans_ligne: list[tuple[Decimal, dict[str, Any]]] = []
            for colonne, brut in ligne.items():
                if chiffres._est_calendrier(str(colonne)):
                    continue
                if cachee(analyse, rang, colonne):
                    continue
                valeur = chiffres._cellule_numerique(brut)
                if valeur is None:
                    continue
                cellule = _cellule_calcul(analyse, colonne, rang, ligne, cachee)
                par_colonne.setdefault(colonne, []).append((rang, valeur, cellule))
                dans_ligne.append((valeur, cellule))
            if len(dans_ligne) >= 2 and citee(analyse, rang):
                for i in range(len(dans_ligne)):
                    for j in range(i + 1, len(dans_ligne)):
                        colonne_a = str(dans_ligne[i][1]["colonne"])
                        colonne_b = str(dans_ligne[j][1]["colonne"])
                        unite_a = _unite(unites, analyse, colonne_a)
                        unite_b = _unite(unites, analyse, colonne_b)
                        # Les deux unités doivent être connues et égales (spec 75, relecture).
                        if not unite_a or unite_a != unite_b:
                            continue
                        paires.append([dans_ligne[i], dans_ligne[j]])
        for colonne, cellules in par_colonne.items():
            total = sum((v for _, v, _ in cellules), Decimal(0))
            colonnes.append((colonne, total, cellules))
            for i in range(len(cellules)):
                for j in range(i + 1, len(cellules)):
                    if not (citee(analyse, cellules[i][0]) and citee(analyse, cellules[j][0])):
                        continue
                    paires.append(
                        [
                            (cellules[i][1], cellules[i][2]),
                            (cellules[j][1], cellules[j][2]),
                        ]
                    )

    if mode == "simple":
        for _colonne, total, cellules in colonnes:
            if cellules and _correspond(lu, total):
                return "total", [cellules[0][2]]
        for (a, ca), (b, cb) in paires:
            for valeur in (a - b, b - a):
                if _correspond(lu, valeur):
                    return "ecart", [ca, cb]
        return None
    if mode == "pourcent":
        for _colonne, total, cellules in colonnes:
            for _, valeur, cellule in cellules:
                if not citee(str(cellule["analyse"]), int(cellule["ligne"])):
                    continue
                if _correspond_echelle(lu, _division(valeur, total), -2):
                    premiere = cellules[0][2]
                    return "part", [cellule] if premiere == cellule else [cellule, premiere]
        for (a, ca), (b, cb) in paires:
            for valeur in (_division(a - b, b), _division(b - a, a)):
                if _correspond_echelle(lu, valeur, -2):
                    return "variation", [ca, cb]
        for (a, ca), (b, cb) in paires:
            for valeur in (_division(a, b), _division(b, a)):
                if _correspond_echelle(lu, valeur, -2):
                    return "rapport", [ca, cb]
        return None
    for (a, ca), (b, cb) in paires:
        for valeur in (_division(a, b), _division(b, a)):
            if _correspond(lu, valeur):
                return "rapport", [ca, cb]
    return None


def _nombre_ecrit_dans(texte: str, nombre: str) -> bool:
    return any(
        t.group(0).strip() == nombre
        for t in chiffres.RE_NOMBRE.finditer(chiffres._sans_dates(texte))
    )


def _lignes_des_sources_lues(dossier: Path, ids: list[str]) -> set[int]:
    comptes: set[int] = set()
    for id_analyse in ids:
        sources = _meta(dossier, id_analyse).get("sources")
        if not isinstance(sources, dict):
            continue
        for table in sources:
            if not isinstance(table, str):
                continue
            try:
                profil = lire_json(sous(dossier, "sources", f"{table}.profil.json"))
            except (OSError, ValueError, ErreurProjet):
                continue
            lignes = profil.get("lignes") if isinstance(profil, dict) else None
            if isinstance(lignes, int) and not isinstance(lignes, bool):
                comptes.add(lignes)
    return comptes


def _entier_nu(entree: dict[str, Any], texte: str) -> int | None:
    try:
        trouve = chiffres.RE_NOMBRE.fullmatch(str(entree.get("nombre", "")))
    except (re.error, TypeError):
        trouve = None
    if trouve is None:
        return None
    if trouve["signe"] or trouve["suffixe"] or trouve["decimales"]:
        return None
    fin = entree.get("fin")
    debut = entree.get("debut")
    if not isinstance(fin, int) or not isinstance(debut, int):
        return None
    if debut > 0 and texte[debut - 1] in chiffres.DEVISES_DEVANT:
        return None
    if chiffres.RE_UNITE.match(texte, fin) or chiffres.RE_DEVISE_APRES.match(texte, fin):
        return None
    entier = str(trouve["entier"])
    for blanc in (" ", chr(0xA0), chr(0x202F)):
        entier = entier.replace(blanc, "")
    try:
        return int(entier)
    except ValueError:
        return None


def preuves_du_fil(
    dossier: Path, ids: list[str], texte: str, question: str = ""
) -> list[dict[str, Any]]:
    """Spec 40 : `chiffres.preuves` de `texte` (avec `debut` et `fin`) contre les seules analyses
    `ids` du fil, lues dans `analyses/` à l'instant, colonnes hors données (spec 28) retirées.
    Une analyse manquante ou illisible est ignorée ; une cellule masquée par l'aperçu prouve sans
    être citée. Spec 75 : chaque nombre `absent` passe trois essais, dans l'ordre : un calcul
    simple sur une analyse du fil (`calcul`), la question du tour, puis le nombre de lignes d'une
    source lue. Lève si le contrôle ne sait pas répondre (l'appelant se tait)."""
    contenus: dict[str, bytes] = {}
    tables: dict[str, list[dict[str, str]]] = {}
    for id_analyse in ids:
        try:
            contenu = sous(dossier, "analyses", f"{id_analyse}.csv").read_bytes()
            tables[id_analyse] = _lignes(contenu)
        except (OSError, ErreurProjet, UnicodeDecodeError, csv.Error, ValueError):
            continue
        contenus[id_analyse] = contenu
    metas = {i: _meta(dossier, i) for i in tables}
    sqls = {i: s if isinstance(s := m.get("sql"), str) else None for i, m in metas.items()}
    copies = {i: requetes.copie_d_analyse(contenus[i], m) for i, m in metas.items()}  # spec 110
    _, masques = _masques(contenus, requetes.masquage(dossier, sqls, copies))
    tables = _sans_colonnes(tables, _hors_donnees(dossier, list(tables)))
    cachee = _cachee(masques)
    nombre_lignes = _lignes_des_sources_lues(dossier, ids)
    unites = _unites_des_analyses(dossier, ids)
    sortie = chiffres.preuves(texte, tables, cachee, positions=True)
    for entree in sortie:
        if entree.get("etat") != "absent":
            continue
        calcul = None
        try:
            calcul = _calcul_du_nombre(entree, texte, tables, cachee, unites)
        except Exception:
            calcul = None
        if calcul is not None:
            entree.update(etat="retrouve", calcul=calcul[0], cellules=calcul[1])
            continue
        if _nombre_ecrit_dans(question, str(entree.get("nombre", ""))):
            entree.update(etat="exempte", raison="écrit dans la question")
            continue
        lignes = _entier_nu(entree, texte)
        if lignes is not None and lignes in nombre_lignes:
            entree.update(etat="exempte", raison="nombre de lignes de la source")
    return sortie


def _lignage(
    dossier: Path,
    lue: DemandeSupport,
    contenus: dict[str, bytes],
    regles: requetes.Masquage,
    provenance: dict[str, Any] | None,
    non_verifies: list[dict[str, Any]] | None,
    constats_sens: list[dict[str, Any]] | None,
    documents: citations.Documents,
    vues: Mapping[str, rendu.Vue],
    perimetre: Perimetre,
) -> dict[str, Any]:
    """`preuves`, `provenance` et `confiance` d'une version, lus sur les CSV qu'elle publie. Les
    colonnes hors données (spec 28) ne prouvent rien ; une cellule masquée par l'aperçu (`regles`)
    prouve sans être citée. Spec 51 : avec au moins une citation, la fiche gagne `citations` et la
    provenance `documents` (les seuls documents cités)."""
    ids = list(contenus)
    tables = _tables(contenus)
    hors = _hors_donnees(dossier, ids)
    tables = _sans_colonnes(tables, hors) if isinstance(tables, dict) else {}
    _, masques = _masques(contenus, regles)
    masques = {**masques, **_masques_des_vues(vues, regles)[1]}
    cachee = _cachee(masques)
    sensibles: set[str] = set()
    with contextlib.suppress(Exception):
        for table in profils_des_sources(dossier):
            with contextlib.suppress(Exception):
                contrat = contrats.contrat_de(dossier, table)
                sensibles.update(
                    c["nom"]
                    for c in contrat.get("colonnes") or []
                    if isinstance(c, dict)
                    and c.get("sensible") is True
                    and isinstance(c.get("nom"), str)
                )
    preuves, reprises = _preuves(lue, perimetre, cachee, documents)
    preuves = [*preuves, *_preuves_encadres(lue, tables, cachee, sensibles)]
    if provenance is None:
        provenance = _provenance(dossier, ids)
    else:
        provenance = {**provenance, "outils": _outils(provenance.get("outils"))}
    provenance = {k: v for k, v in provenance.items() if k != "documents"}
    sortie: dict[str, Any] = {"preuves": preuves}
    if reprises:
        provenance["documents"] = documents.provenance(c["document"] for c in reprises)
        sortie["citations"] = reprises
    confiance = _confiance(
        preuves,
        provenance,
        non_verifies,
        constats_sens,
        bool(reprises),
        demande=lue,
        rattachees=perimetre.rattachees,
    )
    return {**sortie, "provenance": provenance, "confiance": confiance}


def _dossier_version(dossier: Path, support: Any, version: Any) -> Path:
    if not isinstance(support, str) or not RE_PROJET.fullmatch(support):
        raise ErreurProjet(f"Identifiant de support invalide : {support!r}.")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ErreurProjet(f"Version de support invalide : {version!r}.")
    dossier_version = sous(dossier, "supports", support, f"v{version}")
    if not dossier_version.is_dir():
        raise ErreurProjet(f"Support inconnu : {support}, version {version}.")
    return dossier_version


def _rejeu_de(dossier_version: Path) -> dict[str, Any]:
    try:
        rejeu = lire_json(dossier_version / REJEU)
    except (OSError, ValueError, ErreurProjet):
        return {}
    return rejeu if isinstance(rejeu, dict) else {}


def _donnees(dossier_version: Path) -> dict[str, bytes]:
    """CSV figés de la version (`donnees/`), par id d'analyse."""
    parent = dossier_version / DOSSIER_DONNEES
    if not parent.is_dir():
        return {}
    return {
        f.stem: f.read_bytes()
        for f in sorted(parent.glob("*.csv"))
        if RE_PROJET.fullmatch(f.stem) and f.is_file()
    }


def _cle_cellule(c: Mapping[str, Any]) -> str:
    """L'identité de la table d'une cellule de preuve (spec 77 : transformée ou d'origine)."""
    transformation = c.get("transformation")
    return cle_table(c["analyse"], transformation if isinstance(transformation, str) else None)


def _filtrer_preuves(preuves: Any, cachee: chiffres.Cachee) -> list[dict[str, Any]]:
    """Les preuves écrites, sans cellule ni colonne de repère que le contrat du moment cache."""

    def cellule(c: dict[str, Any]) -> dict[str, Any]:
        repere = c.get("repere")
        repere = repere if isinstance(repere, dict) else {}
        garde = {k: v for k, v in repere.items() if not cachee(_cle_cellule(c), c["ligne"], str(k))}
        return {**c, "repere": garde}

    def lisible(c: Any) -> bool:
        return (
            isinstance(c, dict)
            and isinstance(c.get("analyse"), str)
            and isinstance(c.get("ligne"), int)
            and isinstance(c.get("colonne"), str)
            and not cachee(_cle_cellule(c), c["ligne"], c["colonne"])
        )

    sortie: list[dict[str, Any]] = []
    for texte in preuves if isinstance(preuves, list) else []:
        if not isinstance(texte, dict):
            continue
        nombres = [
            {**n, "cellules": [cellule(c) for c in n.get("cellules") or [] if lisible(c)]}
            for n in texte.get("nombres") or []
            if isinstance(n, dict)
        ]
        sortie.append({**texte, "nombres": nombres})
    return sortie


def _provenance_lisible(
    provenance: Any, regles: requetes.Masquage, dossier: Path | None = None
) -> dict[str, Any]:
    """La provenance écrite, avertissements et dernière date passés au masquage du moment.
    `certifiee` (spec 30) est relu dans `requetes/` du projet `dossier` : une analyse certifiée
    ou retirée après la publication est marquée comme elle l'est à l'instant."""
    if not isinstance(provenance, dict):
        return {}
    analyses = [
        {
            **a,
            **(
                {"certifiee": certifiees.est_certifiee(dossier, a["id"])}
                if dossier is not None and isinstance(a.get("id"), str)
                else {}
            ),
            "avertissements": [
                {**w, "texte": regles.texte(w["texte"]), "classe": registre.classe(w["code"])}
                for w in _avertissements_analyse(a.get("avertissements"))
            ],
        }
        for a in provenance.get("analyses") or []
        if isinstance(a, dict)
    ]
    sources = [
        {
            **s,
            "date_max": None
            if str(s.get("date_max")) in regles.valeurs or regles.date_perdue(s.get("table"))
            else s.get("date_max"),
        }
        for s in provenance.get("sources") or []
        if isinstance(s, dict)
    ]
    return {**provenance, "sources": sources, "analyses": analyses}


def _vues_de_version(
    dossier: Path,
    rejeu: dict[str, Any],
    contenus: dict[str, bytes],
    regles: requetes.Masquage,
) -> tuple[list[tuple[str, str, str]], dict[str, rendu.Vue]]:
    """Spec 77 : `(plan, vues)` d'une version : le plan liste `(identité, id de l'analyse,
    transformation)` de chaque table transformée de sa recette ; `vues`, celles que le masquage du
    moment laisse calculer (une analyse verrouillée ou masquée n'a plus de table transformée)."""
    try:
        demande = _demande_de(rejeu)
    except ErreurProjet:
        return [], {}
    plan = [
        (d.cle_transformee() or "", d.analyse or "", d.transformation or "")
        for s in demande.sections
        for d in s.diapositives
        if d.cle_transformee() is not None
    ]
    if not plan:
        return [], {}
    contrats_, metriques_ = _contexte_rendu(dossier.parent.parent, dossier)
    vues: dict[str, rendu.Vue] = {}
    for s in demande.sections:
        for d in s.diapositives:
            cle = d.cle_transformee()
            if cle is None or cle in vues or d.analyse not in contenus or d.transformation is None:
                continue
            try:
                table = requetes.tableau(contenus[d.analyse], d.analyse)
            except ErreurProjet:
                continue
            a = rendu.analyse(d.analyse, table, contrats_, metriques_, regles)
            vue = rendu.transformer(
                a, table, contrats_, metriques_, d.transformation, d.n, d.mesure
            )
            if not isinstance(vue, str):
                vues[cle] = vue
    return list(dict.fromkeys(plan)), vues


def _lire_version(
    dossier: Path,
    dossier_version: Path,
    fiche: dict[str, Any],
    regles: requetes.Masquage | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
    """Preuves, provenance et analyses citées d'une version, masquées d'après le SQL de sa
    recette et le contrat du moment. `regles` : celles de la version, déjà calculées
    (`fiches_lisibles`) ; `None` les calcule."""
    contenus = _donnees(dossier_version)
    rejeu = _rejeu_de(dossier_version)
    if regles is None:
        regles = regles_de_version(dossier, rejeu, fiche.get("provenance"), contenus)
    bruts, masques = _masques(contenus, regles)
    plan, vues = _vues_de_version(dossier, rejeu, contenus, regles)
    bruts_vues, masques_vues = _masques_des_vues(vues, regles)
    masques = {**masques, **masques_vues}
    requetes_ = rejeu.get("requetes")
    metas = {
        r["id"]: r
        for r in (requetes_ if isinstance(requetes_, list) else [])
        if isinstance(r, dict) and isinstance(r.get("id"), str)
    }
    provenance = _provenance_lisible(fiche.get("provenance"), regles, dossier)
    avertissements = {a["id"]: a["avertissements"] for a in provenance.get("analyses", [])}
    analyses = [
        requetes.analyse_rendue(
            i, metas.get(i, {}), colonnes, lignes, regles, avertissements.get(i, [])
        )
        for i, (colonnes, lignes) in bruts.items()
    ]
    # Spec 77 : la table transformée, recalculée et masquée ; vide quand une cellule source est
    # masquée ou l'analyse verrouillée.
    for cle, id_analyse, transformation in plan:
        colonnes, lignes = bruts_vues.get(cle, ([], []))
        analyses.append(
            {
                **requetes.analyse_rendue(
                    id_analyse,
                    metas.get(id_analyse, {}),
                    colonnes,
                    lignes,
                    regles,
                    avertissements.get(id_analyse, []),
                ),
                "transformation": transformation,
            }
        )
    return _filtrer_preuves(fiche.get("preuves"), _cachee(masques)), provenance, analyses


def _citations_lisibles(
    dossier: Path, fiche: dict[str, Any], provenance: dict[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Spec 51 : les citations écrites et la provenance, relues à cette lecture contre les
    documents du moment (comme `certifiee`). `tient` dit si le document porte encore le nombre
    dans le même passage ; un document supprimé garde son entrée, marquée `supprime`. Rien ne
    lève : un document illisible ne tient plus."""
    documents = citations.Documents.du_dossier(dossier)
    lues = [
        {
            **c,
            "tient": isinstance(c.get("document"), str)
            and isinstance(c.get("nombre"), str)
            and isinstance(c.get("passage"), int)
            and documents.tient(c["document"], c["nombre"], c["passage"]),
        }
        for c in fiche.get("citations") or []
        if isinstance(c, dict)
    ]
    ecrits = [d for d in provenance.get("documents") or [] if isinstance(d, dict)]
    frais = {d["id"]: d for d in documents.provenance(str(d.get("id")) for d in ecrits)}
    documents_lus = [frais.get(str(d.get("id"))) or {**d, "supprime": True} for d in ecrits]
    return lues, {**provenance, "documents": documents_lus}


def lire_preuves(racine: Path, projet: str, support: str, version: int) -> dict[str, Any]:
    """Spec 29 : `{preuves, provenance, confiance, analyses, avertissements}` d'une version, ou
    `{etat: "non_disponibles"}` pour une version publiée avant la spec. `analyses` : SQL,
    description, choix, avertissements et tableau figé (`donnees/`) de chaque analyse citée,
    200 lignes au plus, masqués d'après le contrat du moment.

    Spec 51 : une version qui cite des documents rend aussi `citations` (`{chemin, nombre,
    document, passage, tient}`) et `provenance["documents"]`, relus à cette lecture."""
    dossier = projet_existant(racine, projet)
    dossier_version = _dossier_version(dossier, support, version)
    fiche = _fiche_de(dossier_version)
    if any(champ not in fiche for champ in CHAMPS_LIGNAGE):
        return {"etat": "non_disponibles"}
    preuves, provenance, analyses = _lire_version(dossier, dossier_version, fiche)
    avertissements = fiche.get("avertissements")
    reprises: dict[str, Any] = {}
    if fiche.get("citations"):
        reprises["citations"], provenance = _citations_lisibles(dossier, fiche, provenance)
    return {
        **reprises,
        "preuves": preuves,
        "provenance": provenance,
        "confiance": fiche["confiance"],
        "analyses": analyses,
        "avertissements": avertissements if isinstance(avertissements, list) else [],
        "sens": _sens_lisible(dossier, dossier_version, fiche),  # spec 31
        **_reserves_et_eclairages(dossier_version, preuves, provenance),  # spec 74
        # Spec 47 : ce que le menu des versions affiche, lu sur la version regardée.
        **{c: fiche[c] for c in ("origine", "publie_le", "textes_non_verifies") if c in fiche},
    }


RE_ECHELLE = re.compile(r"\s*[^\d%\s]+$")
RE_DIAPOSITIVE = re.compile(r"^(sections\[\d+\]\.diapositives\[\d+\])\.")


def _diapositives_par_analyse(rejeu: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """`{analyse: [{chemin, annexe}]}` d'après la demande de la recette, analyses rattachées à un
    texte de la diapositive comprises (spec 101) ; vide si elle ne se lit pas."""
    try:
        lue = DemandeSupport.model_validate(rejeu.get("demande"))
    except ValueError:
        return {}
    rattachees = _rattachees_lues(rejeu)
    sortie: dict[str, list[dict[str, Any]]] = {}
    for i, section in enumerate(lue.sections):
        for j, d in enumerate(section.diapositives):
            entree = {"chemin": f"sections[{i}].diapositives[{j}]", "annexe": d.annexe is True}
            ailleurs = [
                i
                for c, ids in rattachees.items()
                if c.startswith(f"{entree['chemin']}.")
                for i in ids
            ]
            for id_analyse in dict.fromkeys([*d.ids(), *ailleurs]):
                sortie.setdefault(id_analyse, []).append(entree)
    return sortie


def _chiffres_touches(preuves: list[dict[str, Any]], analyse: str, chemins: set[str]) -> list[str]:
    """Les nombres retrouvés, dans les textes des diapositives `chemins`, dont une cellule vient
    de `analyse`."""
    vus: dict[str, None] = {}
    for texte in preuves:
        trouve = RE_DIAPOSITIVE.match(str(texte.get("chemin")))
        if trouve is None or trouve[1] not in chemins:
            continue
        for n in texte.get("nombres") or []:
            cellules = n.get("cellules") or []
            if n.get("etat") == "retrouve" and any(c.get("analyse") == analyse for c in cellules):
                # « 420 k » devient « 420 » : l'échelle écrite après le nombre n'est pas le chiffre.
                vus[RE_ECHELLE.sub("", str(n["nombre"]))] = None
    return list(vus)


def _reserves_et_eclairages(
    dossier_version: Path, preuves: list[dict[str, Any]], provenance: dict[str, Any]
) -> dict[str, Any]:
    """Spec 74 : `reserves` (`{code, phrase, detail, analyse, diapositives, chiffres}`, une par
    réserve `demontre` d'une analyse citée) et `eclairages` (`{code, phrase, detail?, analyse?}`,
    avertissements `contexte` des analyses et documents périmés), calculés à la lecture : rien
    de neuf dans `fiche.json`, une version d'avant la spec se lit pareil. Les hypothèses et les
    consignes n'y entrent pas."""
    par_analyse = _diapositives_par_analyse(_rejeu_de(dossier_version))
    reserves: list[dict[str, Any]] = []
    eclairages: list[dict[str, Any]] = []
    for a in provenance.get("analyses") or []:
        if not isinstance(a, dict):
            continue
        id_analyse = str(a.get("id"))
        diapositives = par_analyse.get(id_analyse, [])
        for w in _avertissements_analyse(a.get("avertissements")):
            classe = registre.classe(w["code"])
            if classe == registre.DEMONTRE:
                chemins = {d["chemin"] for d in diapositives}
                reserves.append(
                    {
                        "code": w["code"],
                        "phrase": registre.phrase(w["code"]),
                        "detail": w["texte"],
                        "analyse": id_analyse,
                        "diapositives": diapositives,
                        "chiffres": _chiffres_touches(preuves, id_analyse, chemins),
                    }
                )
            elif classe == registre.CONTEXTE:
                eclairages.append(
                    {
                        "code": w["code"],
                        "phrase": registre.phrase(w["code"]),
                        "detail": w["texte"],
                        "analyse": id_analyse,
                    }
                )
    for d in provenance.get("documents") or []:
        if isinstance(d, dict) and d.get("perime") is True and _actif_avert("DOCUMENT_PERIME"):
            eclairages.append(
                {
                    "code": "DOCUMENT_PERIME",
                    "phrase": registre.phrase("DOCUMENT_PERIME"),
                    "detail": f"Chiffre repris d'un document périmé : @{d.get('id')}.",
                }
            )
    return {"reserves": reserves, "eclairages": eclairages}


def _sens_lisible(
    dossier: Path,
    dossier_version: Path,
    fiche: dict[str, Any],
    regles: requetes.Masquage | None = None,
) -> list[dict[str, Any]]:
    """Spec 31 : les constats de sens écrits dans la fiche, passés au masquage du moment (une
    valeur devenue sensible n'en sort pas). Version d'avant la spec : liste vide."""
    brutes = fiche.get("sens")
    constats = [
        c
        for c in (brutes if isinstance(brutes, list) else [])
        if isinstance(c, dict)
        and isinstance(c.get("constat"), str)
        and _actif_avert(registre.code_du_constat(c))
    ]
    if not constats:
        return []
    if regles is None:
        regles = regles_de_version(
            dossier,
            _rejeu_de(dossier_version),
            fiche.get("provenance"),
            _donnees(dossier_version),
        )
    return [
        {**c, "constat": regles.texte(c["constat"]), "classe": registre.classe_du_constat(c)}
        for c in constats
    ]


def fiche_lisible(
    dossier: Path, fiche: dict[str, Any], regles: requetes.Masquage | None = None
) -> dict[str, Any]:
    """Spec 29 : la fiche d'une version telle que la liste des supports la rend : `preuves` et
    `provenance` passées au même masquage que `lire_preuves`, `sens` de même (spec 31). Échec
    fermé : sans elles. `regles` : celles de la version, déjà calculées (`fiches_lisibles`)."""
    if "preuves" not in fiche:
        return fiche
    try:
        dossier_version = _dossier_version(dossier, fiche.get("support"), fiche.get("version"))
        preuves, provenance, _ = _lire_version(dossier, dossier_version, fiche, regles)
        lisible = {**fiche, "preuves": preuves, "provenance": provenance}
        if fiche.get("citations"):  # spec 51
            lisible["citations"], lisible["provenance"] = _citations_lisibles(
                dossier, fiche, provenance
            )
        if "sens" in fiche:
            lisible["sens"] = _sens_lisible(dossier, dossier_version, fiche, regles)
        lisible |= _reserves_et_eclairages(dossier_version, preuves, lisible["provenance"])
    except (OSError, ValueError, ErreurProjet):
        cache = ("preuves", "provenance", "sens", "citations")
        return {k: v for k, v in fiche.items() if k not in cache}
    return lisible


def fiches_lisibles(dossier: Path, fiches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`fiche_lisible` de chaque fiche (liste des supports d'`ouvrir_projet`), les valeurs
    sensibles lues une seule fois pour toutes les versions : un seul `requetes.masquage`, dont
    les clés sont `<rang de la fiche>/<id d'analyse>` (un même id peut avoir un SQL différent
    d'une version à l'autre)."""
    sqls: dict[str, str | None] = {}
    copies: dict[str, requetes.Copie] = {}
    lues: set[int] = set()
    for rang, fiche in enumerate(fiches):
        if "preuves" not in fiche:
            continue
        try:
            dossier_version = _dossier_version(dossier, fiche.get("support"), fiche.get("version"))
            contenus = _donnees(dossier_version)
            rejeu = _rejeu_de(dossier_version)
        except (OSError, ValueError, ErreurProjet):
            continue  # `fiche_lisible` rend la fiche sans ses preuves
        figees = copies_figees(rejeu, fiche.get("provenance"), contenus)
        sqls.update({f"{rang}/{i}": s for i, s in _sqls(rejeu, list(contenus)).items()})
        copies.update({f"{rang}/{i}": c for i, c in figees.items()})
        lues.add(rang)
    commun = requetes.masquage(dossier, sqls, copies) if lues else None
    sortie: list[dict[str, Any]] = []
    for rang, fiche in enumerate(fiches):
        regles = None
        if commun is not None and rang in lues:
            prefixe = f"{rang}/"
            cles = [c for c in sqls if c.startswith(prefixe)]
            regles = requetes.Masquage(
                commun.valeurs,
                frozenset(c.removeprefix(prefixe) for c in cles if c in commun.verrouillees),
                {c.removeprefix(prefixe): commun.choix[c] for c in cles},
                illisible=commun.illisible,  # échec fermé conservé pour les textes libres
                perdues={
                    c.removeprefix(prefixe): commun.perdues[c] for c in cles if c in commun.perdues
                },
                jugees={
                    c.removeprefix(prefixe): commun.jugees[c] for c in cles if c in commun.jugees
                },
            )
        sortie.append(fiche_lisible(dossier, fiche, regles))
    return sortie


# --- Spec 29 : proposition au rejeu --------------------------------------------------------------


def _version_d_origine(dossier: Path, support: str, demande: Any) -> Path | None:
    """La dernière version du support dont la recette porte exactement `demande`."""
    dossier_support = sous(dossier, "supports", support)
    if not dossier_support.is_dir():
        return None
    for _, dossier_version in sorted(versions_support(dossier_support).items(), reverse=True):
        if sans_intention(_rejeu_de(dossier_version).get("demande")) == sans_intention(demande):
            return dossier_version
    return None


def _cellule_brute(bruts: Masques, analyse: str, rang: int, colonne: str) -> str | None:
    colonnes, lignes = bruts.get(analyse, ([], []))
    if colonnes.count(colonne) != 1 or not 1 <= rang <= len(lignes):
        return None
    ligne = lignes[rang - 1]
    indice = colonnes.index(colonne)
    return ligne[indice] if indice < len(ligne) else None


def _sans_texte(cellules: Any) -> bool:
    """Aucune cellule de texte : la ligne n'a pas de quoi former un repère."""
    return all(chiffres.texte_repere(v) is None for v in cellules)


def _meme_repere(
    tables: dict[str, list[dict[str, str]]],
    cachee: chiffres.Cachee,
    cellule: dict[str, Any],
    bruts: Masques | None = None,
) -> str | None:
    """Condition 2 : la valeur de la seule ligne de la nouvelle analyse qui a le même repère et
    la même colonne ; `None` sans ligne, avec plusieurs, ou cellule masquée. Un repère vide ne
    correspond que si l'ancienne analyse (`bruts`, tableau brut de la version d'origine) et la
    nouvelle n'ont qu'une ligne, sans aucune cellule de texte (vide parce qu'il n'y a pas de
    texte, jamais parce qu'il est masqué) : « CA : 48 213 € »."""
    repere = cellule.get("repere")
    analyse, colonne = cellule["analyse"], cellule["colonne"]
    if not isinstance(repere, dict):
        return None
    lignes = tables.get(analyse, [])
    if not repere:
        _, anciennes = (bruts or {}).get(analyse, ([], []))
        if not (
            len(anciennes) == 1
            and _sans_texte(anciennes[0])
            and len(lignes) == 1
            and _sans_texte(lignes[0].values())
        ):
            return None
    rangs = [
        rang
        for rang, ligne in enumerate(lignes, start=1)
        if colonne in ligne
        and all(chiffres.texte_repere(ligne.get(k)) == v for k, v in repere.items())
    ]
    if len(rangs) != 1 or cachee(analyse, rangs[0], colonne):
        return None
    return tables[analyse][rangs[0] - 1][colonne]


def _proposition(
    texte: str,
    anciens: list[dict[str, Any]],
    nouvelles: dict[str, list[dict[str, str]]],
    bruts: Masques,
    cachee: chiffres.Cachee,
    anciennes: dict[str, list[dict[str, str]]] | None = None,
) -> str | None:
    """Spec 29 : le texte réécrit avec les nouvelles valeurs des nombres en cause, si chacun
    remplit les quatre conditions ; sinon `None`. Condition 1 : une seule cellule, cachées
    comprises, recomptée sur `anciennes` (tableaux bruts de la version d'origine, même
    périmètre) : une cellule masquée à la publication ou depuis compte aussi."""
    nouveaux = chiffres.preuves(texte, nouvelles)
    if [n["nombre"] for n in nouveaux] != [a.get("nombre") for a in anciens]:
        return None
    recomptes = chiffres.preuves(texte, anciennes) if anciennes is not None else anciens
    if [n.get("nombre") for n in recomptes] != [a.get("nombre") for a in anciens]:
        return None
    remplacements: dict[int, tuple[Any, Any]] = {}
    for i, (ancien, nouveau) in enumerate(zip(anciens, nouveaux, strict=True)):
        if nouveau["etat"] != "absent":
            continue
        cellules = ancien.get("cellules") or []
        toutes = recomptes[i].get("cellules") or []
        if (
            ancien.get("etat") != "retrouve"
            or len(cellules) != 1
            or ancien.get("plusieurs")
            or len(toutes) != 1
            or recomptes[i].get("plusieurs")
        ):
            return None  # condition 1
        cellule = cellules[0]
        avant = _cellule_brute(bruts, cellule["analyse"], cellule["ligne"], cellule["colonne"])
        apres = _meme_repere(nouvelles, cachee, cellule, bruts)
        if avant is None or apres is None:
            return None
        remplacements[i] = (avant, apres)
    return chiffres.proposer(texte, remplacements)  # conditions 3 et 4


def propositions(
    racine: Path, projet: str, support: str, demande: Any, textes: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Spec 29 : `textes` (à revoir au rejeu de `demande`, recette d'une version publiée), chacun
    avec `proposition` quand la spec le permet. Rien n'est appliqué ; en cas de doute (version
    d'origine sans preuves, fichier illisible), les textes sont rendus tels quels."""
    try:
        dossier = projet_existant(racine, projet)
        dossier_version = _version_d_origine(dossier, support, demande)
        if dossier_version is None:
            return textes
        fiche = _fiche_de(dossier_version)
        if any(champ not in fiche for champ in CHAMPS_LIGNAGE):
            return textes
        anciennes, _, _ = _lire_version(dossier, dossier_version, fiche)
        par_chemin = {
            p["chemin"]: p["nombres"] for p in anciennes if isinstance(p.get("chemin"), str)
        }
        donnees_origine = _donnees(dossier_version)
        bruts, _ = _masques(donnees_origine, requetes.Masquage(frozenset(), frozenset(), {}))
        # Tableaux bruts d'origine, cellules cachées comprises (condition 1 recomptée).
        tables_origine = _tables(donnees_origine)
        if isinstance(tables_origine, str):
            return textes
        tables_origine = _sans_colonnes(
            tables_origine, _hors_donnees(dossier, list(tables_origine))
        )
        lue = DemandeSupport.model_validate(sans_intention(demande))
        contenus = _lire_analyses(dossier, lue)
        tables = _tables(contenus) if isinstance(contenus, dict) else contenus
        if isinstance(contenus, str) or isinstance(tables, str):
            return textes
        ids = list(contenus)
        nouvelles = _sans_colonnes(tables, _hors_donnees(dossier, ids))
        sqls = {i: s if isinstance(s := _meta(dossier, i).get("sql"), str) else None for i in ids}
        _, masques = _masques(contenus, requetes.masquage(dossier, sqls))
        perimetres = {chemin: ids for chemin, _, ids in _entrees(lue, mesures=True)}
    except (OSError, ValueError, ErreurProjet, ValidationError):
        return textes
    sortie: list[dict[str, Any]] = []
    for texte in textes:
        chemin, anciens = texte.get("chemin"), par_chemin.get(texte.get("chemin"))
        ids_texte = perimetres.get(chemin) if isinstance(chemin, str) else None
        perimetre = (
            nouvelles
            if ids_texte is None
            else {i: nouvelles[i] for i in ids_texte if i in nouvelles}
        )
        origine = (
            tables_origine
            if ids_texte is None
            else {i: tables_origine[i] for i in ids_texte if i in tables_origine}
        )
        proposition = (
            _proposition(texte["texte"], anciens, perimetre, bruts, _cachee(masques), origine)
            if anciens and isinstance(texte.get("texte"), str)
            else None
        )
        sortie.append({**texte, "proposition": proposition} if proposition else texte)
    return sortie


# --- Spec 47 : comparer, restaurer, méthode, données plus récentes ------------------------------


def _demande_de(rejeu: dict[str, Any]) -> DemandeSupport:
    try:
        return DemandeSupport.model_validate(rejeu.get("demande"))
    except ValidationError:
        raise ErreurProjet(CORRECTIF_SANS_REJEU) from None


def _ids_cites(demande: DemandeSupport) -> list[str]:
    return list(dict.fromkeys(i for s in demande.sections for d in s.diapositives for i in d.ids()))


def _nombre_de_lignes(contenu: bytes | None, id_analyse: str) -> int | None:
    if contenu is None:
        return None
    try:
        return len(requetes.tableau(contenu, id_analyse)[1])
    except ErreurProjet:
        return None


def comparer_versions(
    racine: Path, projet: str, support: str, version_a: int, version_b: int
) -> dict[str, Any]:
    """Spec 47 : ce qui change entre deux versions, lu dans leurs `rejeu.json` et leurs `donnees/`.
    `textes` : `{chemin, etat, avant, apres}` (`inchange`, `modifie`, `ajoute`, `retire`) ;
    `analyses` : `{id, etat, lignes_avant, lignes_apres}` (`inchangee`, `changee`, `None` côté
    absent) ; `structure`. Aucune cellule : des textes déjà publiés et des comptes. Une version
    sans `rejeu.json` est refusée (`ErreurProjet`)."""
    lues: list[tuple[Path, DemandeSupport]] = []
    for numero in (version_a, version_b):
        dossier_version, rejeu = lire_rejeu(racine, projet, support, numero)
        lues.append((dossier_version, _demande_de(rejeu)))
    (dossier_a, demande_a), (dossier_b, demande_b) = lues
    avant = {c: t for c, t, _ in _entrees(demande_a, mesures=True)}
    apres = {c: t for c, t, _ in _entrees(demande_b, mesures=True)}
    textes = []
    for chemin in dict.fromkeys([*avant, *apres]):
        ancien, nouveau = avant.get(chemin), apres.get(chemin)
        if ancien is None:
            etat = "ajoute"
        elif nouveau is None:
            etat = "retire"
        else:
            etat = "inchange" if ancien == nouveau else "modifie"
        textes.append({"chemin": chemin, "etat": etat, "avant": ancien, "apres": nouveau})
    analyses = []
    for id_analyse in dict.fromkeys([*_ids_cites(demande_a), *_ids_cites(demande_b)]):
        contenus = []
        for dossier_version in (dossier_a, dossier_b):
            fichier = sous(dossier_version, DOSSIER_DONNEES, f"{id_analyse}.csv")
            contenus.append(fichier.read_bytes() if fichier.is_file() else None)
        ancien, nouveau = contenus
        analyses.append(
            {
                "id": id_analyse,
                "etat": "inchangee" if ancien is not None and ancien == nouveau else "changee",
                "lignes_avant": _nombre_de_lignes(ancien, id_analyse),
                "lignes_apres": _nombre_de_lignes(nouveau, id_analyse),
            }
        )
    return {
        "version_a": version_a,
        "version_b": version_b,
        "textes": textes,
        "analyses": analyses,
        "structure": {
            "sections_avant": len(demande_a.sections),
            "sections_apres": len(demande_b.sections),
            "diapositives_avant": sum(len(s.diapositives) for s in demande_a.sections),
            "diapositives_apres": sum(len(s.diapositives) for s in demande_b.sections),
        },
    }


def _mise_en_page_de(dossier_version: Path) -> dict[str, Any]:
    """Spec 93 : la mise en page de cette version ; sans la clé (ou d'un ancien moteur), le
    diaporama, pour qu'une restauration ne prenne pas celle de la dernière version."""
    try:
        resolu = _support_json(dossier_version)
    except (OSError, ValueError, ErreurProjet):
        resolu = {}
    return compte_rendu.valide(resolu.get("mise_en_page")) or {"forme": "diaporama", "pages": None}


def restaurer(
    racine: Path,
    projet: str,
    support: str,
    version: int,
) -> dict[str, Any]:
    """Spec 47 : publie une NOUVELLE version (`origine: "restauration"`) qui reprend la demande,
    les textes saisis et les données figées de `version`, par `recomposer` (aucune requête
    relancée, aucune version existante touchée). Rend sa fiche. Sans `rejeu.json` : refus."""
    dossier_version, rejeu = lire_rejeu(racine, projet, support, version)
    demande = _demande_de(rejeu)
    contenus = _contenus_figes(dossier_version, demande)
    saisis = rejeu.get("textes_saisis")
    rattaches = contenus_rattaches(dossier_version / DOSSIER_DONNEES, rejeu)
    figee = _fiche_de(dossier_version).get("provenance")
    suivi: dict[str, Any] = {}
    fiche = recomposer(
        racine,
        projet,
        support,
        demande,
        [c for c in (saisis if isinstance(saisis, list) else []) if isinstance(c, str)],
        "restauration",
        requetes=rejeu.get("requetes") or [],
        sources=rejeu.get("sources") or {},
        contenus=contenus,
        provenance=figee if isinstance(figee, dict) else {"sources": [], "analyses": []},
        compositions=rejeu.get("compositions"),
        origines=rejeu.get("origines"),
        mesures=rejeu.get("mesures"),
        gabarits=rejeu.get("gabarits"),
        origines_gabarits=rejeu.get("origines_gabarits"),
        suivi=suivi,
        origines_mesures=rejeu.get("origines_mesures"),
        mises_en_avant=rejeu.get("mises_en_avant"),
        mise_en_page=_mise_en_page_de(dossier_version),
        rattaches=rattaches,
        comptages=comptages_figes(rejeu),
        copies=copies_figees(rejeu, figee, {**rattaches, **contenus}),
    )
    # Une publication de plus : même événement `support` qu'une composition (aucun type neuf).
    with contextlib.suppress(Exception):
        journal_suivi = {"dossier": projet_existant(racine, projet), **suivi}
        _noter_composition(journal_suivi, Resultat(True, "", fiche))
    return fiche


# --- Spec 55 : lire un support, changer une composition -----------------------------------------

ANCIEN_MOTEUR = "Cette version a été publiée par l'ancien moteur. Restaure-la pour l'ouvrir."
TYPES_LOGO = {".svg": "image/svg+xml", ".png": "image/png"}


def _support_json(dossier_version: Path) -> dict[str, Any]:
    """`support.json` de la version ; une version de l'ancien moteur est refusée."""
    fichier = dossier_version / SUPPORT_JSON
    if not fichier.is_file():
        raise ErreurProjet(ANCIEN_MOTEUR)
    resolu = lire_json(fichier)
    if not isinstance(resolu, dict) or not isinstance(resolu.get("diapositives"), list):
        raise ErreurProjet("Support illisible : republie-le.")
    return resolu


def _logo_lisible(dossier_version: Path, resolu: dict[str, Any]) -> str | None:
    """La copie du logo de la version en adresse `data:`, ou `None`. Seuls les noms fixes de
    `marque.LOGOS` sont lus, jamais un chemin écrit dans un fichier."""
    marque = resolu.get("marque")
    nom = marque.get("logo") if isinstance(marque, dict) else None
    if nom not in LOGOS:
        return None
    fichier = dossier_version / str(nom)
    if not fichier.is_file():
        return None
    contenu = base64.b64encode(fichier.read_bytes()).decode("ascii")
    return f"data:{TYPES_LOGO[fichier.suffix]};base64,{contenu}"


def lire_support(racine: Path, projet: str, support: str, version: int) -> dict[str, Any]:
    """Spec 55 : `{support, logo}`. `support` est `support.json` où chaque graphique reçoit ses
    `donnees`, lues dans `donnees/` et masquées par le contrat du moment (comme `lire_preuves`) ;
    un graphique dont un axe est désormais masqué est rendu en tableau, sans réécrire le fichier.
    `logo` : la copie du logo de la version en adresse `data:`, ou `None`."""
    dossier = projet_existant(racine, projet)
    dossier_version = _dossier_version(dossier, support, version)
    resolu = _support_json(dossier_version)
    contenus = _donnees(dossier_version)
    cites = {
        g.get("analyse")
        for d in resolu["diapositives"]
        if isinstance(d, dict)
        for g in d.get("graphiques") or []
        if isinstance(g, dict)
    }
    if any(i not in contenus for i in cites):
        raise ErreurProjet(
            "Les données de cette version sont incomplètes : restaure-la ou recompose le support."
        )
    rejeu = _rejeu_de(dossier_version)
    # Une version sans fiche lisible n'a pas d'empreinte : ses sources comptent comme changées.
    provenance = _fiche_de(dossier_version).get("provenance")
    regles = regles_de_version(dossier, rejeu, provenance, contenus)
    tables: dict[str, rendu.Table] = {}
    for id_analyse, contenu in contenus.items():
        with contextlib.suppress(ErreurProjet):  # illisible : le graphique devient un tableau vide
            tables[id_analyse] = requetes.tableau(contenu, id_analyse)
    contrats_, metriques_ = _contexte_rendu(racine, dossier)
    # Les descriptions des analyses figées avec la version (`libelle` des graphiques).
    descriptions = {
        r["id"]: r["description"]
        for r in rejeu.get("requetes") or []
        if isinstance(r, dict) and isinstance(r.get("id"), str)
        if isinstance(r.get("description"), str)
    }
    lu = rendu.lisible(resolu, tables, contrats_, metriques_, regles, descriptions)
    # Spec 93 : les pages, calculées à la lecture pour tout support ; elles ne portent aucune valeur.
    mise_en_page = compte_rendu.valide(resolu.get("mise_en_page")) or {}
    lu["compte_rendu"] = compte_rendu.lectures(lu, mise_en_page.get("pages"))
    return {"support": lu, "logo": _logo_lisible(dossier_version, resolu)}


def changer_composition(
    racine: Path,
    projet: str,
    support: str,
    chemin: str,
    composition: str,
    version: int | None = None,
) -> dict[str, Any]:
    """Spec 55 : publie, depuis la dernière version, une version d'origine `edition` où le
    graphique `chemin` prend `composition` (`choisie_par` : `utilisateur`). Refus : graphique
    inconnu, composition hors de ses candidates. Aucun appel au modèle ni à Jev."""
    dossier = projet_existant(racine, projet)
    if not isinstance(support, str) or not RE_PROJET.fullmatch(support):
        raise ErreurProjet(f"Identifiant de support invalide : {support!r}.")
    dossier_support = sous(dossier, "supports", support)
    versions = versions_support(dossier_support) if dossier_support.is_dir() else {}
    if not versions:
        raise ErreurProjet(f"Support inconnu : {support}.")
    derniere = max(versions)
    if version is not None and version != derniere:
        raise ErreurProjet("Une version plus récente existe : rouvre le support.")
    dossier_version, _ = lire_rejeu(racine, projet, support, derniere)
    graphique = _graphiques(_support_json(dossier_version)).get(chemin)
    if graphique is None:
        raise ErreurProjet(f"Graphique inconnu dans ce support : {chemin!r}.")
    candidates = graphique.get("candidates") or []
    if composition not in candidates:
        raise ErreurProjet(
            f"Composition refusée : {composition!r} n'est pas proposée pour ce graphique "
            f"(possibles : {', '.join(map(str, candidates))})."
        )
    from constat import edition  # import différé : `edition` importe ce module

    # Spec 89 : un cas de l'édition, sur la dernière version.
    suivi: dict[str, Any] = {}
    changement = {"type": "composition", "chemin": chemin, "composition": composition}
    fiche = edition.appliquer(
        racine, projet, support, derniere, [changement], exigees={chemin: composition}, suivi=suivi
    )
    with contextlib.suppress(Exception):  # même événement `support` que la restauration
        _noter_composition({"dossier": dossier, **suivi}, Resultat(True, "", fiche))
    return fiche


ORIGINES = {
    "composition": "composition",
    "rejeu": "rejeu",
    "edition": "édition",
    "restauration": "restauration",
}
CONFIANCES_LISIBLES = {
    "verifie": "vérifié",
    "verifie_avec_citations": "vérifié, avec citations de documents",
    "a_verifier": "à vérifier",
    "non_verifie": "non vérifié",
}


def _ligne(texte: Any) -> str:
    """Une valeur sur une seule ligne, pour un titre ou un élément de liste Markdown."""
    return " ".join(str(texte).split())


def _bloc_sql(sql: str, regles: requetes.Masquage, sensibles: set[str]) -> list[str]:
    """Le SQL d'une analyse, valeurs sensibles masquées. Une requête qui compare une colonne
    sensible à une constante n'est pas reproduite (ses filtres, constantes masquées, sont
    donnés par ses choix)."""
    if certifiees.compare_une_sensible(sql, sensibles):
        return [
            "SQL non reproduit : il compare une colonne sensible à une constante "
            f"({requetes.MASQUE})."
        ]
    return ["```sql", regles.texte(sql).strip(), "```"]


def _lignes_choix(choix: dict[str, Any]) -> list[str]:
    noms = (
        ("tables", "Tables lues"),
        ("filtres", "Filtres"),
        ("groupes", "Groupes"),
        ("agregats", "Agrégats"),
    )
    return [
        f"- {titre} : " + ", ".join(_ligne(v) for v in choix[cle])
        for cle, titre in noms
        if isinstance(choix.get(cle), list) and choix[cle]
    ]


def _lignes_pliage(diapositive: Diapositive) -> list[str]:
    """Spec 77 : la transformation (« top_n, 5 premières ») et la répétition d'une diapositive.
    Jamais un nom de colonne ni une valeur."""
    lignes: list[str] = []
    if diapositive.transformation == "top_n":
        n = diapositive.n if diapositive.n is not None else transformations.N_DEFAUT
        lignes.append(f"- Transformation : top_n, {n} premières")
    elif diapositive.transformation is not None:
        lignes.append(f"- Transformation : {diapositive.transformation}")
    if diapositive.repeter_par is not None:
        lignes.append("- Répétition : une diapositive par modalité d'une colonne")
    return lignes


LIBELLES_CLASSES = {"demontre": "réserve", "hypothese": "hypothèse", "contexte": "éclairage"}
PREFIXE_DOCUMENT_PERIME = "Chiffre repris d'un document périmé"


def methode(racine: Path, projet: str, support: str, version: int) -> str:
    """Spec 47 : la méthode d'une version en Markdown, écrite par le code depuis sa fiche et son
    `rejeu.json`. Aucune valeur de cellule ; les valeurs sensibles du contrat du moment et les
    constantes comparées à une colonne sensible sont masquées. Sans `rejeu.json` : refus."""
    dossier_version, rejeu = lire_rejeu(racine, projet, support, version)
    dossier = projet_existant(racine, projet)
    demande = _demande_de(rejeu)
    fiche = _fiche_de(dossier_version)
    rattachees = ids_rattaches(rejeu)
    ids = list(dict.fromkeys([*_ids_cites(demande), *rattachees]))
    recette = {
        r["id"]: r
        for r in (rejeu.get("requetes") or [])
        if isinstance(r, dict) and isinstance(r.get("id"), str)
    }
    regles = requetes.masquage(
        dossier,
        _sqls(rejeu, ids),
        copies_figees(rejeu, fiche.get("provenance"), _donnees(dossier_version)),
    )
    sensibles = {
        c.lower()
        for table in profils_des_sources(dossier)
        for c in contrats.colonnes_sensibles(dossier, table)
    } | regles.colonnes_perdues()
    provenance = (
        _provenance_lisible(fiche.get("provenance"), regles, dossier)
        if "provenance" in fiche
        else None
    )
    avertissements_analyse = {
        a["id"]: a["avertissements"]
        for a in (provenance or {}).get("analyses", [])
        if isinstance(a.get("id"), str)
    }
    confiance = CONFIANCES_LISIBLES.get(str(fiche.get("confiance")), "inconnu")
    origine = ORIGINES.get(str(fiche.get("origine")), "inconnue")
    sortie = [
        f"# Méthode : {_ligne(regles.texte(demande.titre))}",
        "",
        f"- Version : v{version}",
        f"- Publiée le : {fiche.get('publie_le') or 'date inconnue'}",
        f"- Origine : {origine}",
        f"- Niveau de confiance : {confiance}",
        "",
        "## Sources lues",
        "",
    ]
    if provenance is None:
        sortie.append("Les sources lues ne sont pas enregistrées pour cette version.")
    else:
        for source in provenance.get("sources") or []:
            lignes = [
                f"déposée le {source.get('depose_le')}" if source.get("depose_le") else None,
                f"{source['lignes']} lignes" if source.get("lignes") is not None else None,
                f"dernière date des données : {source['date_max']}"
                if source.get("date_max")
                else None,
            ]
            detail = ", ".join(x for x in lignes if x)
            sortie.append(f"- {_ligne(source.get('table'))}" + (f" ({detail})" if detail else ""))
        if not provenance.get("sources"):
            sortie.append("Aucune source lue.")
    sortie += ["", "## Diapositives"]

    def analyse(id_analyse: str, pliage: list[str]) -> list[str]:
        meta = recette.get(id_analyse)
        if meta is None:
            return ["", f"Analyse `{id_analyse}` : recette non enregistrée."]
        rendue = requetes.analyse_rendue(
            id_analyse, meta, [], [], regles, avertissements_analyse.get(id_analyse)
        )
        lignes = ["", f"Analyse `{id_analyse}`", *pliage]
        if rendue["description"]:
            lignes.append(f"- Description : {_ligne(regles.texte(rendue['description']))}")
        lignes += _lignes_choix(rendue["choix"])
        for avertissement in rendue["avertissements"]:
            # Spec 74 : la phrase et la classe, jamais le code ni le texte (il cite des cellules).
            code = avertissement["code"]
            classe = LIBELLES_CLASSES.get(registre.classe(code), "hypothèse")
            lignes.append(f"- Avertissement ({classe}) : {_ligne(registre.phrase(code))}")
        if rendue["sql"]:
            lignes += ["", *_bloc_sql(rendue["sql"], regles, sensibles)]
        return lignes

    for section in demande.sections:
        sortie += ["", f"### {_ligne(regles.texte(section.titre))}"]
        for diapositive in section.diapositives:
            sortie += ["", f"#### {_ligne(regles.texte(diapositive.titre))}"]
            for id_analyse in diapositive.ids():
                sortie += analyse(id_analyse, _lignes_pliage(diapositive))
    montrees = set(_ids_cites(demande))
    ailleurs = [i for i in rattachees if i not in montrees]
    if ailleurs:
        # Spec 101 : elles prouvent un nombre d'un texte sans être dessinées.
        sortie += ["", "## Analyses rattachées à un texte"]
        for id_analyse in ailleurs:
            sortie += analyse(id_analyse, [])
    textes = {c: t for c, t, _ in _entrees(demande, mesures=True)}
    saisis = rejeu.get("textes_saisis")
    saisis = [c for c in (saisis if isinstance(saisis, list) else []) if c in textes]
    if saisis:
        sortie += ["", "## Textes saisis à la main", ""]
        sortie += [f"- {c} : {_ligne(regles.texte(textes[c]))}" for c in saisis]
    non_verifies = fiche.get("textes_non_verifies")
    if isinstance(non_verifies, list) and non_verifies:
        sortie += ["", "## Nombres non vérifiés", ""]
        sortie += [
            f"- {_ligne(e.get('chemin'))} : {', '.join(_ligne(n) for n in e.get('nombres') or [])}"
            for e in non_verifies
            if isinstance(e, dict)
        ]
    # Spec 74 : les consignes d'écriture sont pour le modèle ; seuls les éclairages restent.
    brutes = fiche.get("avertissements")
    rendu = [
        a
        for a in (brutes if isinstance(brutes, list) else [])
        if str(a).startswith(PREFIXE_DOCUMENT_PERIME)
    ]
    if rendu:
        sortie += ["", "## Avertissements du rendu", ""]
        sortie += [f"- {_ligne(regles.texte(str(a)))}" for a in rendu]
    if provenance is None:
        sortie += ["", "Cette version date d'avant le suivi de provenance : sans cette partie."]
    return "\n".join(sortie) + "\n"


def donnees_plus_recentes(dossier: Path, support: str, tables: list[str]) -> bool:
    """Spec 47 : vrai si une des `tables` a, dans le projet, une empreinte différente de celle que
    la dernière version de `support` a lue. Un contrôle qui ne sait pas se tait : support, version
    ou empreinte inconnus, `False`."""
    try:
        dossier_support = sous(dossier, "supports", support)
        versions = versions_support(dossier_support) if dossier_support.is_dir() else {}
        if not versions:
            return False
        provenance = _fiche_de(versions[max(versions)]).get("provenance")
        sources = provenance.get("sources") if isinstance(provenance, dict) else None
        lues = {
            s["table"]: s["empreinte"]
            for s in (sources if isinstance(sources, list) else [])
            if isinstance(s, dict)
            and isinstance(s.get("table"), str)
            and isinstance(s.get("empreinte"), str)
        }
        profils = profils_des_sources(dossier)
        for table in tables:
            if table in lues and table in profils:
                actuelle = empreinte_source(dossier, table, profils[table])
                if actuelle is not None and actuelle != lues[table]:
                    return True
    except (OSError, ValueError, ErreurProjet):
        return False
    return False
