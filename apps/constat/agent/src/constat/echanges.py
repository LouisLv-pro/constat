"""Spec 53, décision 0015 : interopérabilité du contrat et du projet, sans modèle.

- Import (`proposer`) : un contrat ODCS v3.x ou un `schema.yml` de dbt devient une proposition,
  champ par champ. Rien n'est écrit : l'interface fait relire, puis appelle `definir_contrat`
  (`origine="import"`). Le fichier est une donnée non fiable : taille bornée, YAML en mode sûr,
  ni alias, ni étiquette, ni référence suivie, aucun chemin du fichier lu ou écrit ; ses textes
  sont coupés, sans caractère de contrôle ni chevron.
- Export ODCS (`enrichissements_odcs`, appelée par `contrats.exporter`) : synonymes, règles de
  qualité, métriques de la table.
- Export du projet (`bundle_okf`, `exporter_projet`) : archive ZIP d'un dossier OKF v0.2, une
  fiche par source, métrique, terme, événement, requête certifiée et document, plus `index.md`.
- Aucune valeur de cellule ne sort : ni exemples du profil, ni valeurs d'une colonne sensible, ni
  constante comparée à une colonne sensible (`certifiees.compare_une_sensible`).
"""

import base64
import contextlib
import importlib.metadata
import io
import math
import posixpath
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import groupby
from pathlib import Path
from typing import Any, TypeGuard

import duckdb
import yaml

from constat import (
    certifiees,
    config,
    connaissances,
    contrats,
    evenements,
    metriques,
    qualite,
    relations,
    requetes,
    valeurs,
)
from constat.projets import (
    CATEGORIES_INVISIBLES,
    RE_TABLE,
    ErreurProjet,
    _guillemets,
    _lire_termes,
    id_depuis_nom,
    lire_json,
    profils_des_sources,
    projet_existant,
    sous,
)

EXTENSIONS_IMPORT = ("yml", "yaml", "json")
RE_VERSION_ODCS = re.compile(r"v3\.\d+(?:\.\d+)?")
COMPARATEURS = (
    "mustBe",
    "mustNotBe",
    "mustBeGreaterThan",
    "mustBeGreaterThanOrEqualTo",
    "mustBeLessThan",
    "mustBeLessThanOrEqualTo",
    "mustBeBetween",
    "mustNotBeBetween",
)
LONGUEUR_VALEUR = 200
LONGUEUR_NOM_AFFICHE = 60
MAX_SYNONYMES = metriques.MAX_SYNONYMES
RE_APPEL_DBT = re.compile(r"(?:ref|source)\s*\(([^()]*)\)")
RE_CITE = re.compile(r"""['"]([^'"]+)['"]""")
SEVERITES_ODCS = {"bloquant": "error", "avertissement": "warning"}

_CHEVRONS = str.maketrans({"<": chr(0x2039), ">": chr(0x203A)})


# --- Textes d'un fichier non fiable -------------------------------------------------------------


def _invisible(caractere: str) -> bool:
    return unicodedata.category(caractere) in CATEGORIES_INVISIBLES


def _sans_controles(texte: str) -> str:
    """Chaque suite de caractères invisibles ou qui coupent la ligne (contrôle, format comme le
    sens d'écriture ou U+FEFF, séparateurs de ligne et de paragraphe) devient une espace."""
    return "".join(" " if cache else "".join(suite) for cache, suite in groupby(texte, _invisible))


def _propre(valeur: object) -> str:
    """Une donnée non fiable en une ligne : contrôles remplacés par une espace, chevrons
    neutralisés (comme tout texte de contrat avant d'entrer dans la tête)."""
    return _sans_controles(str(valeur).translate(_CHEVRONS)).strip()


def _court(texte: str, limite: int) -> str:
    return texte if len(texte) <= limite else texte[: limite - 1].rstrip() + "…"


def _affiche(valeur: object) -> str:
    return _court(_propre(valeur), LONGUEUR_NOM_AFFICHE)


def _nombre(valeur: object) -> TypeGuard[int | float]:
    return (
        isinstance(valeur, int | float) and not isinstance(valeur, bool) and math.isfinite(valeur)
    )


# --- Lecture sûre du fichier --------------------------------------------------------------------


def _limite_octets() -> int:
    return max(config.MAX_MARQUE_KO, 0) * 1024


def _trop_gros(octets: int) -> ErreurProjet:
    return ErreurProjet(
        f"Fichier trop gros : {octets // 1024} Ko, {max(config.MAX_MARQUE_KO, 0)} Ko au plus."
    )


def verifier_taille_b64(longueur: int) -> None:
    """Avant de décoder : un base64 de `longueur` caractères dépasse-t-il la taille permise ?"""
    if longueur * 3 // 4 > _limite_octets() + 3:
        raise _trop_gros(longueur * 3 // 4)


def _borner(texte: str) -> None:
    """Parcourt les événements du YAML sans rien construire : ni alias (ancre récursive, bombe
    d'alias), ni plusieurs documents, ni trop de nœuds, ni trop d'imbrication."""
    noeuds = profondeur = documents = 0
    for evenement in yaml.parse(texte, Loader=yaml.SafeLoader):
        if isinstance(evenement, yaml.AliasEvent):
            raise ErreurProjet("Fichier refusé : les alias YAML (*nom) ne sont pas pris en charge.")
        if isinstance(evenement, yaml.DocumentStartEvent):
            documents += 1
            if documents > 1:
                raise ErreurProjet("Fichier refusé : un seul document YAML est attendu.")
        if isinstance(
            evenement, yaml.ScalarEvent | yaml.MappingStartEvent | yaml.SequenceStartEvent
        ):
            noeuds += 1
            if noeuds > config.MAX_NOEUDS_IMPORT:
                raise ErreurProjet("Fichier refusé : trop d'éléments.")
        if isinstance(evenement, yaml.MappingStartEvent | yaml.SequenceStartEvent):
            profondeur += 1
            if profondeur > config.PROFONDEUR_IMPORT:
                raise ErreurProjet("Fichier refusé : trop imbriqué.")
        elif isinstance(evenement, yaml.MappingEndEvent | yaml.SequenceEndEvent):
            profondeur -= 1


def _charger(contenu: bytes) -> Any:
    if len(contenu) > _limite_octets():
        raise _trop_gros(len(contenu))
    try:
        texte = contenu.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ErreurProjet("Fichier illisible : du texte UTF-8 est attendu.") from None
    if not texte.strip():
        raise ErreurProjet("Fichier vide.")
    try:
        _borner(texte)
        return yaml.safe_load(texte)
    except (yaml.YAMLError, ValueError, RecursionError):
        # Le message de l'analyseur citerait un morceau du fichier : une phrase fixe.
        raise ErreurProjet(
            "Fichier illisible : YAML invalide, ou étiquette non prise en charge."
        ) from None


# --- Proposition --------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Cible:
    table: str
    colonnes: tuple[str, ...]
    relations: frozenset[tuple[str, str]]  # relations confirmées du projet
    places: int  # tests qu'on peut encore ajouter au contrat
    sensibles: frozenset[str] = frozenset()  # colonnes sensibles du contrat actuel

    def colonne(self, nom: object) -> str | None:
        """Le nom de colonne de la source qui correspond à `nom` (exact, sinon même forme)."""
        if not isinstance(nom, str):
            return None
        if nom in self.colonnes:
            return nom
        forme = valeurs.forme(nom)
        trouvees = [c for c in self.colonnes if valeurs.forme(c) == forme]
        return trouvees[0] if len(trouvees) == 1 else None


class _Proposition:
    def __init__(self, cible: _Cible) -> None:
        self.cible = cible
        self.source: dict[str, str] = {}
        self.cle: list[str] = []
        self.tests: list[dict[str, Any]] = []
        self.rejets: list[str] = []
        self._colonnes: dict[str, dict[str, Any]] = {}
        self._plein = False

    def rejeter(self, texte: str) -> None:
        self.rejets.append(texte)

    def texte(self, valeur: object, limite: int, etiquette: str) -> str | None:
        """Un texte propre, coupé à `limite` (et dit) ; `None` s'il est absent ou vide."""
        if not isinstance(valeur, str):
            return None
        texte = _propre(valeur)
        if not texte:
            return None
        if len(texte) > limite:
            texte = _court(texte, limite)
            self.rejeter(f"{etiquette} : texte coupé à {limite} caractères.")
        return texte

    def colonne(self, nom: str) -> dict[str, Any]:
        return self._colonnes.setdefault(nom, {"nom": nom})

    def sensible(self, nom: str) -> bool:
        """Sensible dans le contrat actuel, ou proposée sensible par le fichier."""
        return nom in self.cible.sensibles or self._colonnes.get(nom, {}).get("sensible") is True

    def ajouter_test(self, test: dict[str, Any]) -> None:
        """Ajoute `test`, sauf un test de même type sur les mêmes colonnes (le premier gagne) et
        les valeurs admises d'une colonne sensible (jamais proposées : elles partiraient dans la
        réponse de l'action, donc dans la trace)."""
        if any(_cle_test(t) == _cle_test(test) for t in self.tests):
            return
        if test.get("type") == "valeurs_admises" and self.sensible(test["colonne"]):
            self.rejeter(
                f"Test valeurs_admises (colonne {_affiche(test['colonne'])}) : non proposé, la "
                "colonne est sensible (ses valeurs ne sont pas reprises)."
            )
            return
        if len(self.tests) >= self.cible.places:
            if not self._plein:
                self._plein = True
                self.rejeter(
                    f"Trop de tests : {config.MAX_TESTS_PAR_SOURCE} au plus par source, "
                    "les suivants sont ignorés."
                )
            return
        self.tests.append(test)

    def rendre(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "colonnes": [c for c in self._colonnes.values() if len(c) > 1],
            "cle": self.cle,
            "tests": self.tests,
            "rejets": self.rejets,
        }


def _cle_test(test: dict[str, Any]) -> tuple[Any, ...]:
    """Ce qui fait deux fois le même test, sévérité et seuils mis à part."""
    relation = test.get("relation")
    lien = (relation.get("de"), relation.get("vers")) if isinstance(relation, dict) else None
    return (test.get("type"), tuple(qualite.colonnes_du_test(test)), lien)


def _liste(valeur: object, quoi: str) -> list[Any]:
    """`valeur` si c'est une liste, `[]` si elle est absente ; sinon un refus classé (un nombre
    ou un texte à la place d'une liste ferait lever le parcours)."""
    if valeur is None:
        return []
    if not isinstance(valeur, list):
        raise ErreurProjet(f"Fichier refusé : {quoi} doit être une liste.")
    return valeur


def _meme_nom(nom: object, table: str) -> bool:
    return isinstance(nom, str) and valeurs.forme(nom) == valeurs.forme(table)


def _severite(valeur: object, bloquante: str = "error") -> str:
    return "bloquant" if valeur == bloquante else "avertissement"


def _valeurs_admises(brutes: object) -> list[Any] | None:
    """Les valeurs d'un test `valeurs_admises` : 1 à 50 textes ou nombres, textes propres."""
    if not isinstance(brutes, list) or not 1 <= len(brutes) <= qualite.MAX_VALEURS_ADMISES:
        return None
    propres: list[Any] = []
    for valeur in brutes:
        if isinstance(valeur, str):
            texte = _propre(valeur)
            if not texte or len(texte) > LONGUEUR_VALEUR:
                return None
            propres.append(texte)
        elif _nombre(valeur):
            propres.append(valeur)
        else:
            return None
    return propres


# --- ODCS ---------------------------------------------------------------------------------------


def _zero(regle: dict) -> bool:
    """La règle ODCS demande-t-elle « aucune valeur en défaut » ? Sans seuil : oui (le défaut)."""
    presents = [c for c in COMPARATEURS if c in regle]
    if not presents:
        return regle.get("unit") != "percent"
    if len(presents) != 1 or regle.get("unit") == "percent":
        return False
    seuil = regle[presents[0]]
    if not _nombre(seuil):
        return False
    return {"mustBe": 0, "mustBeLessThanOrEqualTo": 0, "mustBeLessThan": 1}.get(
        presents[0]
    ) == seuil


def _colonnes_de_la_regle(regle: dict, colonne: str | None, p: _Proposition) -> list[str] | None:
    if colonne is not None:
        return [colonne]
    arguments = regle.get("arguments")
    brutes = regle.get("columns")
    if not isinstance(brutes, list) and isinstance(arguments, dict):
        brutes = arguments.get("properties", arguments.get("columns"))
    if not isinstance(brutes, list) or not brutes:
        return None
    noms = [p.cible.colonne(n) for n in brutes]
    if any(n is None for n in noms):
        return None
    uniques = list(dict.fromkeys(n for n in noms if n is not None))
    if not 1 <= len(uniques) <= qualite.MAX_COLONNES_UNICITE:
        return None
    return uniques


def _test_odcs(regle: dict, colonne: str | None, p: _Proposition) -> dict[str, Any] | None:
    """Le test de la spec 27 qui traduit une règle de qualité ODCS, ou `None` (sans équivalent)."""
    if regle.get("type") != "library":
        return None
    severite = _severite(regle.get("severity"))
    metrique = regle.get("metric")
    if metrique == "nullValues" and colonne is not None and _zero(regle):
        return {"type": "non_nul", "severite": severite, "colonne": colonne}
    if metrique == "duplicateValues" and _zero(regle):
        noms = _colonnes_de_la_regle(regle, colonne, p)
        if noms is not None:
            return {"type": "unique", "severite": severite, "colonnes": noms}
    if metrique == "rowCount" and colonne is None:
        seuil = regle.get("mustBeGreaterThanOrEqualTo")
        if (
            _nombre(seuil)
            and seuil == int(seuil)
            and seuil >= 0
            and len([c for c in COMPARATEURS if c in regle]) == 1
        ):
            return {"type": "lignes_min", "severite": severite, "minimum": int(seuil)}
    if metrique == "invalidValues" and colonne is not None and _zero(regle):
        arguments = regle.get("arguments")
        admises = _valeurs_admises(
            arguments.get("validValues") if isinstance(arguments, dict) else None
        )
        if admises is not None:
            return {
                "type": "valeurs_admises",
                "severite": severite,
                "colonne": colonne,
                "valeurs": admises,
            }
    return None


def _regles_odcs(regles: object, colonne: str | None, p: _Proposition) -> None:
    if not isinstance(regles, list):
        return
    for regle in regles:
        if not isinstance(regle, dict):
            continue
        test = _test_odcs(regle, colonne, p)
        if test is not None:
            p.ajouter_test(test)
            continue
        nom = "/".join(_affiche(regle[c]) for c in ("type", "metric") if regle.get(c))
        lieu = f" (colonne {_affiche(colonne)})" if colonne else ""
        p.rejeter(f"Règle de qualité sans équivalent : {nom or 'inconnue'}{lieu}.")


def _synonymes(brutes: object, nom: str, p: _Proposition) -> list[str]:
    if not isinstance(brutes, list):
        return []
    retenus: dict[str, str] = {}
    for brut in brutes:
        texte = _propre(brut) if isinstance(brut, str) else ""
        if not texte:
            continue
        if len(texte) > projets_longueur_synonyme():
            p.rejeter(f"{_affiche(nom)}, synonyme trop long ({_affiche(texte)}) : ignoré.")
        elif len(retenus) >= MAX_SYNONYMES:
            p.rejeter(f"{_affiche(nom)} : {MAX_SYNONYMES} synonymes au plus, les suivants ignorés.")
            break
        else:
            retenus.setdefault(valeurs.forme(texte), texte)
    return list(retenus.values())


def projets_longueur_synonyme() -> int:
    return metriques.LONGUEUR_SYNONYME


def _cle_odcs(positions: list[tuple[int, int, str]], cassee: bool, p: _Proposition) -> None:
    if cassee:
        p.rejeter("Clé primaire ignorée : l'une de ses colonnes est absente de la source.")
        return
    cle = [nom for _, _, nom in sorted(positions)]
    if len(cle) > contrats.MAX_COLONNES_CLE:
        p.rejeter(
            f"Clé primaire ignorée : {len(cle)} colonnes, {contrats.MAX_COLONNES_CLE} au plus."
        )
        return
    p.cle = cle


def lire_odcs(donnees: dict, cible: _Cible) -> dict[str, Any]:
    """Proposition tirée d'un contrat ODCS v3.x (la table `cible.table`, ou la seule du contrat)."""
    version = donnees.get("apiVersion")
    if not isinstance(version, str) or not RE_VERSION_ODCS.fullmatch(version.strip()):
        raise ErreurProjet(
            f"Version d'ODCS non prise en charge : {_affiche(version)!r} (v3.x attendue)."
        )
    if donnees.get("kind") not in (None, "DataContract"):
        raise ErreurProjet("Fichier refusé : ce n'est pas un contrat de données (kind).")
    schemas = [s for s in _liste(donnees.get("schema"), "schema") if isinstance(s, dict)]
    if not schemas:
        raise ErreurProjet("Fichier refusé : le contrat ne décrit aucune table (schema).")
    choisi = next((s for s in schemas if _meme_nom(s.get("name"), cible.table)), None)
    if choisi is None and len(schemas) == 1:
        choisi = schemas[0]
    if choisi is None:
        raise ErreurProjet(
            f"Aucune table de ce contrat ne s'appelle {cible.table} ({len(schemas)} tables)."
        )
    p = _Proposition(cible)
    for champ, cle_odcs, etiquette in (
        ("titre", "businessName", "titre"),
        ("description", "description", "description"),
        ("grain", "dataGranularityDescription", "grain (dataGranularityDescription)"),
    ):
        texte = p.texte(choisi.get(cle_odcs), contrats.CHAMPS_SOURCE[champ], etiquette)
        if texte is not None:
            p.source[champ] = texte
    _regles_odcs(choisi.get("quality"), None, p)
    positions: list[tuple[int, int, str]] = []
    cassee = False
    vues: set[str] = set()
    proprietes = choisi.get("properties")
    for ordre, propriete in enumerate(proprietes if isinstance(proprietes, list) else []):
        if not isinstance(propriete, dict) or not isinstance(propriete.get("name"), str):
            continue
        nom = cible.colonne(propriete["name"])
        if nom is None:
            p.rejeter(f"Colonne {_affiche(propriete['name'])} absente de la source : ignorée.")
            cassee = cassee or propriete.get("primaryKey") is True
            continue
        if nom in vues:
            p.rejeter(f"Colonne {_affiche(nom)} en double dans le fichier : la suivante ignorée.")
            continue
        vues.add(nom)
        _lire_colonne_odcs(propriete, nom, p)
        if propriete.get("primaryKey") is True:
            rang = propriete.get("primaryKeyPosition")
            positions.append((int(rang) if _nombre(rang) else 10**6, ordre, nom))
    _cle_odcs(positions, cassee, p)
    return p.rendre()


def _lire_colonne_odcs(propriete: dict, nom: str, p: _Proposition) -> None:
    for champ, cle_odcs in (("libelle", "businessName"), ("description", "description")):
        texte = p.texte(
            propriete.get(cle_odcs), contrats.CHAMPS_COLONNE[champ], f"{_affiche(nom)}, {champ}"
        )
        if texte is not None:
            p.colonne(nom)[champ] = texte
    classification = propriete.get("classification")
    # Jamais l'inverse : `public` ne propose rien, et ne retire donc pas « sensible ».
    if (
        isinstance(classification, str)
        and _propre(classification)
        and valeurs.forme(classification) != "public"
    ):
        p.colonne(nom)["sensible"] = True
    synonymes = _synonymes(propriete.get("synonyms"), nom, p)
    if synonymes:
        p.colonne(nom)["synonymes"] = synonymes
    # Classification lue avant les règles : une colonne proposée sensible ne reçoit pas de
    # valeurs admises. Les règles explicites passent avant `required` et `unique` (leur
    # sévérité est dite).
    _regles_odcs(propriete.get("quality"), nom, p)
    if propriete.get("required") is True:
        p.ajouter_test({"type": "non_nul", "severite": "bloquant", "colonne": nom})
    if propriete.get("unique") is True:
        p.ajouter_test({"type": "unique", "severite": "bloquant", "colonnes": [nom]})
    if propriete.get("examples") is not None:
        # Des valeurs de cellule : jamais reprises, ni citées dans le rejet.
        p.rejeter(f"Colonne {_affiche(nom)} : exemples (examples) ignorés, aucune valeur reprise.")


# --- dbt ----------------------------------------------------------------------------------------


def _table_dbt(valeur: object) -> str | None:
    """`villes` d'un `ref('villes')`, d'un `source('s', 'villes')` ou d'un nom nu."""
    if not isinstance(valeur, str):
        return None
    appel = RE_APPEL_DBT.search(valeur)
    if appel is None:
        nom = valeur.strip()
    else:
        citees = RE_CITE.findall(appel.group(1))
        nom = citees[-1] if citees else ""
    return nom if RE_TABLE.fullmatch(nom) else None


def _test_dbt(entree: object, colonne: str, p: _Proposition) -> dict[str, Any] | None:
    """Le test de la spec 27 qui traduit un test dbt de colonne ; `None` : sans équivalent
    (le rejet est écrit ici, avec la raison)."""
    if isinstance(entree, str):
        nom, params = entree, {}
    elif isinstance(entree, dict) and len(entree) == 1:
        nom, brut = next(iter(entree.items()))
        params = brut if isinstance(brut, dict) else {}
    else:
        p.rejeter(f"Test dbt illisible (colonne {_affiche(colonne)}) : ignoré.")
        return None
    arguments = params.get("arguments")
    if isinstance(arguments, dict):
        params = {**params, **arguments}
    configuration = params.get("config")
    gravite = (
        configuration.get("severity") if isinstance(configuration, dict) else params.get("severity")
    )
    severite = "avertissement" if gravite == "warn" else "bloquant"
    if nom == "not_null":
        return {"type": "non_nul", "severite": severite, "colonne": colonne}
    if nom == "unique":
        return {"type": "unique", "severite": severite, "colonnes": [colonne]}
    if nom == "accepted_values":
        admises = _valeurs_admises(params.get("values"))
        if admises is not None:
            return {
                "type": "valeurs_admises",
                "severite": severite,
                "colonne": colonne,
                "valeurs": admises,
            }
        p.rejeter(f"Test accepted_values (colonne {_affiche(colonne)}) : valeurs illisibles.")
        return None
    if nom == "relationships":
        arrivee, champ = _table_dbt(params.get("to")), params.get("field")
        if arrivee is not None and isinstance(champ, str) and RE_TABLE.fullmatch(champ):
            de, vers = f"{p.cible.table}.{colonne}", f"{arrivee}.{champ}"
            if (de, vers) in p.cible.relations:
                return {
                    "type": "reference",
                    "severite": severite,
                    "relation": {"de": de, "vers": vers},
                }
            p.rejeter(
                f"Test relationships {_affiche(de)} → {_affiche(vers)} : relation non confirmée."
            )
        else:
            p.rejeter(f"Test relationships (colonne {_affiche(colonne)}) : cible illisible.")
        return None
    p.rejeter(f"Test dbt sans équivalent : {_affiche(nom)} (colonne {_affiche(colonne)}).")
    return None


def _tests_dbt(element: dict, lieu: str) -> list[Any]:
    """Les `data_tests` puis les `tests` (ancien nom) d'un modèle ou d'une colonne dbt."""
    return [
        *_liste(element.get("data_tests"), f"data_tests ({lieu})"),
        *_liste(element.get("tests"), f"tests ({lieu})"),
    ]


def lire_dbt(donnees: dict, cible: _Cible) -> dict[str, Any]:
    """Proposition tirée d'un `schema.yml` de dbt : le modèle de `cible.table`, ou le seul."""
    if donnees.get("version") not in (None, 2):
        raise ErreurProjet("Version de schema.yml non prise en charge (2 attendue).")
    modeles = [m for m in _liste(donnees.get("models"), "models") if isinstance(m, dict)]
    choisi = next((m for m in modeles if _meme_nom(m.get("name"), cible.table)), None)
    if choisi is None and len(modeles) == 1:
        choisi = modeles[0]
    if choisi is None:
        noms = ", ".join(_affiche(m.get("name")) for m in modeles[:5])
        raise ErreurProjet(
            f"Aucun modèle de ce fichier ne s'appelle {cible.table} ({noms or 'aucun modèle'})."
        )
    p = _Proposition(cible)
    texte = p.texte(choisi.get("description"), contrats.CHAMPS_SOURCE["description"], "description")
    if texte is not None:
        p.source["description"] = texte
    for test in _tests_dbt(choisi, "modèle"):
        nom = next(iter(test), test) if isinstance(test, dict) else test
        p.rejeter(f"Test de modèle sans équivalent : {_affiche(nom)}.")
    vues: set[str] = set()
    colonnes = choisi.get("columns")
    for brute in colonnes if isinstance(colonnes, list) else []:
        if not isinstance(brute, dict) or not isinstance(brute.get("name"), str):
            continue
        nom = cible.colonne(brute["name"])
        if nom is None:
            p.rejeter(f"Colonne {_affiche(brute['name'])} absente de la source : ignorée.")
            continue
        if nom in vues:
            p.rejeter(f"Colonne {_affiche(nom)} en double dans le fichier : la suivante ignorée.")
            continue
        vues.add(nom)
        texte = p.texte(
            brute.get("description"),
            contrats.CHAMPS_COLONNE["description"],
            f"{_affiche(nom)}, description",
        )
        if texte is not None:
            p.colonne(nom)["description"] = texte
        for entree in _tests_dbt(brute, f"colonne {_affiche(nom)}"):
            test = _test_dbt(entree, nom, p)
            if test is not None:
                p.ajouter_test(test)
    return p.rendre()


def proposer(
    racine: Path, id_projet: str, table: str, nom_fichier: str, contenu: bytes
) -> dict[str, Any]:
    """La proposition d'import d'un contrat pour `table` : `{source, colonnes, cle, tests,
    rejets}`. N'écrit rien. `nom_fichier` ne sert qu'à contrôler l'extension : aucun chemin n'est
    lu ni écrit. Refus (`ErreurProjet`) : fichier illisible, piégé, trop gros, version inconnue,
    plusieurs modèles dbt sans correspondance."""
    contrat = contrats.lire_contrat(racine, id_projet, table)
    extension = nom_fichier.rsplit(".", 1)[-1].lower() if isinstance(nom_fichier, str) else ""
    if extension not in EXTENSIONS_IMPORT:
        raise ErreurProjet("Format refusé : un fichier .yml, .yaml ou .json est attendu.")
    if not isinstance(contenu, bytes | bytearray):
        raise ErreurProjet("Contenu du fichier invalide.")
    donnees = _charger(bytes(contenu))
    cible = _Cible(
        table=table,
        colonnes=tuple(c["nom"] for c in contrat["colonnes"]),
        relations=frozenset(
            (r["de"], r["vers"])
            for r in relations.lire_relations(racine, id_projet)
            if r.get("statut") == "confirmee"
        ),
        places=max(config.MAX_TESTS_PAR_SOURCE - len(contrat.get("tests") or []), 0),
        sensibles=frozenset(c["nom"] for c in contrat["colonnes"] if c.get("sensible") is True),
    )
    if not isinstance(donnees, dict):
        raise ErreurProjet(
            "Format non reconnu : un contrat ODCS ou un schema.yml de dbt est attendu."
        )
    if "apiVersion" in donnees or donnees.get("kind") == "DataContract":
        return lire_odcs(donnees, cible)
    if "models" in donnees:
        return lire_dbt(donnees, cible)
    raise ErreurProjet("Format non reconnu : un contrat ODCS ou un schema.yml de dbt est attendu.")


# --- Export ODCS : ce que `contrats.exporter` ajoute --------------------------------------------


def _synonymes_des_colonnes(dossier: Path, table: str) -> dict[str, list[str]]:
    """Le terme et les synonymes de chaque terme du glossaire lié à une colonne de `table`."""
    par_colonne: dict[str, list[str]] = {}
    for terme in _lire_termes(dossier):
        noms = [terme.get("terme"), *(terme.get("synonymes") or [])]
        propres = [n.strip() for n in noms if isinstance(n, str) and n.strip()]
        for lien in terme.get("colonnes") or []:
            if isinstance(lien, str) and lien.startswith(f"{table}."):
                liste = par_colonne.setdefault(lien.split(".", 1)[1], [])
                liste.extend(n for n in propres if n not in liste)
    return par_colonne


def _borne_sql(valeur: object, type_: str) -> str | None:
    """Une borne de plage écrite en SQL, ou `None` si elle ne se lit pas (fichier altéré)."""
    if type_ == "nombre":
        return repr(valeur) if _nombre(valeur) else None
    if type_ == "date" and isinstance(valeur, str):
        try:
            return f"CAST('{date.fromisoformat(valeur).isoformat()}' AS DATE)"
        except ValueError:
            return None
    return None


def _regle_odcs(
    test: dict, table: str, types: dict[str, str], sensibles: set[str]
) -> tuple[dict[str, Any], str | None] | None:
    """`(règle ODCS, colonne)` d'un test de la spec 27 (`colonne` : où l'écrire, `None` : au
    schéma), ou `None` quand le test ne s'exporte pas (valeurs ou bornes d'une colonne sensible,
    test illisible)."""
    severite = SEVERITES_ODCS.get(str(test.get("severite")), "warning")
    t = _guillemets(table)
    type_ = test.get("type")
    colonnes = qualite.colonnes_du_test(test)
    if type_ != "reference" and any(c not in types for c in colonnes):
        return None
    base: dict[str, Any] = {"type": "library", "mustBe": 0, "severity": severite}
    if type_ == "non_nul" and len(colonnes) == 1:
        return {**base, "metric": "nullValues"}, colonnes[0]
    if type_ == "unique" and colonnes:
        if len(colonnes) == 1:
            return {**base, "metric": "duplicateValues"}, colonnes[0]
        return {**base, "metric": "duplicateValues", "arguments": {"properties": colonnes}}, None
    if type_ == "lignes_min" and _nombre(test.get("minimum")):
        regle = {
            "type": "library",
            "metric": "rowCount",
            "mustBeGreaterThanOrEqualTo": test["minimum"],
            "severity": severite,
        }
        return regle, None
    if len(colonnes) != 1 and type_ != "reference":
        return None
    if type_ in ("valeurs_admises", "plage") and colonnes[0].lower() in sensibles:
        return None
    if type_ == "valeurs_admises" and isinstance(test.get("valeurs"), list):
        regle = {**base, "metric": "invalidValues", "arguments": {"validValues": test["valeurs"]}}
        return regle, colonnes[0]
    if type_ == "plage":
        nom = colonnes[0]
        c = _guillemets(nom)
        hors = [
            f"{c} {signe} {borne}"
            for signe, cle in (("<", "min"), (">", "max"))
            if test.get(cle) is not None
            and (borne := _borne_sql(test[cle], types[nom])) is not None
        ]
        if not hors:
            return None
        requete = f"SELECT count(*) FROM {t} WHERE {c} IS NOT NULL AND ({' OR '.join(hors)})"
        return _regle_sql(requete, severite, "Valeurs hors plage"), nom
    if type_ == "fraicheur" and _nombre(test.get("jours")):
        c = _guillemets(colonnes[0])
        requete = (
            f"SELECT CASE WHEN max(CAST({c} AS DATE)) >= current_date - {int(test['jours'])} "
            f"THEN 0 ELSE 1 END FROM {t}"
        )
        return _regle_sql(requete, severite, "Données plus anciennes que la limite"), colonnes[0]
    if type_ == "reference":
        relation = test.get("relation")
        de = relation.get("de") if isinstance(relation, dict) else None
        vers = relation.get("vers") if isinstance(relation, dict) else None
        if not isinstance(de, str) or not isinstance(vers, str) or "." not in de + vers:
            return None
        (_, col_de), (table_vers, col_vers) = de.split(".", 1), vers.split(".", 1)
        if not (RE_TABLE.fullmatch(table_vers) and col_de and col_vers) or col_de not in types:
            return None
        d, v = _guillemets(col_de), _guillemets(col_vers)
        requete = (
            f"SELECT count(DISTINCT {d}) FROM {t} WHERE {d} IS NOT NULL AND {d} NOT IN "
            f"(SELECT {v} FROM {_guillemets(table_vers)} WHERE {v} IS NOT NULL)"
        )
        return _regle_sql(requete, severite, f"Valeurs absentes de {vers}"), col_de
    return None


def _regle_sql(requete: str, severite: str, description: str) -> dict[str, Any]:
    return {
        "type": "sql",
        "query": requete,
        "mustBe": 0,
        "description": description,
        "severity": severite,
    }


def _metriques_de_la_table(
    racine: Path, id_projet: str, table: str, sensibles: set[str]
) -> list[dict[str, Any]]:
    """`id`, `expression`, `filtre`, `unite` des métriques valides de `table`. Une métrique dont le
    SQL compare une colonne sensible à une constante sort sans expression ni filtre."""
    with contextlib.suppress(OSError, ValueError, duckdb.Error, ErreurProjet):
        sortie = []
        for m in metriques.valides(metriques.lire(racine, id_projet)):
            if m.get("table") != table:
                continue
            secret = certifiees.compare_une_sensible(metriques.sql_de(m), sensibles)
            champs = {
                "id": m["id"],
                "expression": None if secret else m.get("expression"),
                "filtre": None if secret else m.get("filtre"),
                "unite": m.get("unite"),
            }
            sortie.append({k: v for k, v in champs.items() if v not in ("", None)})
        return sortie
    return []


def enrichissements_odcs(
    racine: Path, id_projet: str, table: str, contrat: dict, profil: dict
) -> dict[str, Any]:
    """Ce que l'export ODCS ajoute au contrat (spec 53) : `synonymes` et `qualite_colonnes`
    par colonne, `qualite` au schéma, `metriques` de la table. Aucune valeur de cellule."""
    dossier = projet_existant(racine, id_projet)
    sensibles = certifiees.colonnes_sensibles(dossier)
    types = qualite._types(profil)
    au_schema: list[dict[str, Any]] = []
    par_colonne: dict[str, list[dict[str, Any]]] = {}
    for test in contrat.get("tests") or []:
        regle = _regle_odcs(test, table, types, sensibles) if isinstance(test, dict) else None
        if regle is None:
            continue
        if regle[1] is None:
            au_schema.append(regle[0])
        else:
            par_colonne.setdefault(regle[1], []).append(regle[0])
    return {
        "synonymes": _synonymes_des_colonnes(dossier, table),
        "qualite_colonnes": par_colonne,
        "qualite": au_schema,
        "metriques": _metriques_de_la_table(racine, id_projet, table, sensibles),
    }


# --- Bundle OKF ---------------------------------------------------------------------------------

DOSSIERS = {
    "Dataset": "sources",
    "Metric": "metriques",
    "Glossary Term": "termes",
    "Event": "evenements",
    "Attested Computation": "requetes-certifiees",
    "Document": "documents",
}
RE_LIEN_CASSE = re.compile(r"\]\(")


def _version() -> str:
    try:
        return importlib.metadata.version("constat-agent")
    except importlib.metadata.PackageNotFoundError:
        return "inconnue"


def _une_ligne(valeur: object) -> str:
    """Un texte du projet sur une ligne, sans `](` qui ferait un faux lien Markdown."""
    return RE_LIEN_CASSE.sub("] (", _sans_controles(str(valeur)).strip())


def _cellule(valeur: object) -> str:
    return _une_ligne(valeur).replace("|", "\\|")


def _code(valeur: object) -> str:
    return "`" + _une_ligne(valeur).replace("`", "'") + "`"


@dataclass
class _Fiche:
    type: str
    titre: str
    chemin: str
    texte: str = ""


class _Bundle:
    def __init__(self) -> None:
        self.fiches: list[_Fiche] = []
        self._chemins: set[str] = {"index.md"}
        self.genere = {
            "by": f"process:constat/{_version()}",
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
        }

    def ajouter(self, type_: str, titre: str, base: str, dossier: str | None = None) -> _Fiche:
        """Réserve un chemin sûr et unique : le nom est un slug, jamais celui du poste."""
        racine = dossier or DOSSIERS[type_]
        slug = id_depuis_nom(base) or "fiche"
        chemin, n = f"{racine}/{slug}.md", 1
        while chemin in self._chemins:
            n += 1
            chemin = f"{racine}/{slug}-{n}.md"
        self._chemins.add(chemin)
        fiche = _Fiche(type_, titre, chemin)
        self.fiches.append(fiche)
        return fiche

    def entete(self, fiche: _Fiche, description: str, statut: str, sources: list[str]) -> str:
        champs: dict[str, Any] = {
            "type": fiche.type,
            "title": _court(_une_ligne(fiche.titre), 200) or fiche.chemin,
            "description": _une_ligne(description),
            "tags": [],
            "status": statut,
            "generated": dict(self.genere),
        }
        if sources:
            champs["sources"] = sources
        texte = yaml.safe_dump(
            champs, allow_unicode=True, sort_keys=False, default_flow_style=False, width=10**6
        )
        return f"---\n{texte}---\n"


def _lien(depuis: str, vers: str, texte: str) -> str:
    cible = posixpath.relpath(vers, posixpath.dirname(depuis) or ".")
    propre = _une_ligne(texte).replace("[", "(").replace("]", ")") or vers
    return f"[{propre}]({cible})"


def _lien_vers_table(depuis: str, reference: str, sources: dict[str, _Fiche]) -> str:
    """`table.colonne` (ou `table`) en lien vers la fiche de sa source, en texte sinon."""
    fiche = sources.get(reference.split(".", 1)[0])
    return _lien(depuis, fiche.chemin, reference) if fiche else _une_ligne(reference)


def _ligne_test(test: dict, sensibles: set[str]) -> str:
    colonnes = qualite.colonnes_du_test(test)
    sur = ", ".join(colonnes)
    severite = _une_ligne(test.get("severite", ""))
    secret = any(c.lower() in sensibles for c in colonnes)
    detail = ""
    if test.get("type") == "valeurs_admises" and not secret:
        brutes = test.get("valeurs")
        detail = f" : {', '.join(map(str, brutes))}" if isinstance(brutes, list) else ""
    elif test.get("type") == "plage" and not secret:
        detail = f" : de {test.get('min', '...')} à {test.get('max', '...')}"
    elif test.get("type") == "lignes_min":
        detail = f" : {test.get('minimum')}"
    elif test.get("type") == "fraicheur":
        detail = f" : {test.get('jours')} jours"
    elif test.get("type") == "reference":
        relation = test.get("relation")
        if isinstance(relation, dict):
            detail = f" : {relation.get('de')} → {relation.get('vers')}"
    return f"- {_une_ligne(test.get('type', ''))} ({sur}), {severite}{detail}".replace("(), ", "")


def _fiche_source(
    bundle: _Bundle,
    fiche: _Fiche,
    table: str,
    contrat: dict,
    profil: dict,
    metriques_liees: list[_Fiche],
    sensibles: set[str],
) -> str:
    colonnes = [c for c in contrat.get("colonnes") or [] if isinstance(c, dict)]
    types = {
        c.get("nom"): c.get("type") for c in profil.get("colonnes") or [] if isinstance(c, dict)
    }
    lignes = [f"# {_une_ligne(fiche.titre)}", ""]
    if contrat.get("description"):
        lignes += [_une_ligne(contrat["description"]), ""]
    for etiquette, cle in (
        ("Grain", "grain"),
        ("Propriétaire", "proprietaire"),
        ("Origine", "origine"),
        ("Fraîcheur", "fraicheur"),
    ):
        if contrat.get(cle):
            lignes.append(f"**{etiquette} :** {_une_ligne(contrat[cle])}")
    if contrat.get("cle"):
        lignes.append(f"**Clé :** {', '.join(_une_ligne(n) for n in contrat['cle'])}")
    lignes += [
        "",
        "## Colonnes",
        "",
        "| Nom | Libellé | Type | Rôle | Unité |",
        "|---|---|---|---|---|",
    ]
    for c in colonnes:
        cellules = (
            c.get("nom"),
            c.get("libelle"),
            types.get(c.get("nom")),
            c.get("role"),
            c.get("unite"),
        )
        lignes.append("| " + " | ".join(_cellule(x or "") for x in cellules) + " |")
    if metriques_liees:
        lignes += ["", "## Métriques", ""]
        lignes += [f"- {_lien(fiche.chemin, m.chemin, m.titre)}" for m in metriques_liees]
    tests = [t for t in contrat.get("tests") or [] if isinstance(t, dict)]
    if tests:
        lignes += ["", "## Tests de qualité", ""]
        lignes += [_ligne_test(t, sensibles) for t in tests]
    return "\n".join(lignes)


def _fiche_metrique(fiche: _Fiche, m: dict, source: _Fiche | None, sensibles: set[str]) -> str:
    secret = (
        certifiees.compare_une_sensible(metriques.sql_de(m), sensibles)
        if m.get("expression")
        else False
    )
    lignes = [f"# {_une_ligne(m.get('libelle', fiche.titre))}", ""]
    if m.get("description"):
        lignes += [_une_ligne(m["description"]), ""]
    if secret:
        lignes.append(
            "**Expression :** non exportée (elle compare une colonne sensible à une valeur)."
        )
    else:
        lignes.append(f"**Expression :** {_code(m.get('expression', ''))}")
        if m.get("filtre"):
            lignes.append(f"**Filtre :** {_code(m['filtre'])}")
    for etiquette, cle in (("Unité", "unite"),):
        if m.get(cle):
            lignes.append(f"**{etiquette} :** {_une_ligne(m[cle])}")
    if m.get("polarite") in metriques.LIBELLES_POLARITE:
        lignes.append(f"**Polarité :** {metriques.LIBELLES_POLARITE[m['polarite']]}")
    synonymes = [_une_ligne(s) for s in m.get("synonymes") or [] if isinstance(s, str)]
    if synonymes:
        lignes.append(f"**Synonymes :** {', '.join(synonymes)}")
    if source is not None:
        lignes.append(f"**Source :** {_lien(fiche.chemin, source.chemin, source.titre)}")
    return "\n".join(lignes)


def _fiche_terme(
    fiche: _Fiche, terme: dict, sources: dict[str, _Fiche], metriques_fiches: dict[str, _Fiche]
) -> str:
    lignes = [
        f"# {_une_ligne(terme.get('terme', ''))}",
        "",
        _une_ligne(terme.get("definition", "")),
    ]
    if terme.get("formule"):
        lignes += ["", f"**Formule :** {_une_ligne(terme['formule'])}"]
    synonymes = [_une_ligne(s) for s in terme.get("synonymes") or [] if isinstance(s, str)]
    if synonymes:
        lignes += ["", f"**Synonymes :** {', '.join(synonymes)}"]
    liees = [c for c in terme.get("colonnes") or [] if isinstance(c, str)]
    if liees:
        lignes += ["", "**Colonnes liées :**", ""]
        lignes += [f"- {_lien_vers_table(fiche.chemin, c, sources)}" for c in liees]
    metrique = metriques_fiches.get(str(terme.get("metrique")))
    if metrique is not None:
        lignes += ["", f"**Métrique :** {_lien(fiche.chemin, metrique.chemin, metrique.titre)}"]
    return "\n".join(lignes)


def _fiche_evenement(fiche: _Fiche, evenement: dict, sources: dict[str, _Fiche]) -> str:
    debut = _une_ligne(evenement.get("debut", ""))
    fin = _une_ligne(evenement.get("fin") or debut)
    lignes = [f"# {_une_ligne(evenement.get('titre', ''))}", "", f"**Période :** {debut} → {fin}"]
    if evenement.get("description"):
        lignes += ["", _une_ligne(evenement["description"])]
    mesures = [m for m in evenement.get("mesures") or [] if isinstance(m, str)]
    if mesures:
        lignes += ["", "**Mesures touchées :**", ""]
        lignes += [f"- {_lien_vers_table(fiche.chemin, m, sources)}" for m in mesures]
    return "\n".join(lignes)


def _fiche_requete(
    fiche: _Fiche, requete: dict, sources: dict[str, _Fiche], sensibles: set[str]
) -> str:
    sql = requete["sql"]
    lignes = [
        f"# {_une_ligne(requete['question'])}",
        "",
        f"**Question :** {_une_ligne(requete['question'])}",
    ]
    if certifiees.compare_une_sensible(sql, sensibles):
        lignes += ["", "SQL non exporté : la requête compare une colonne sensible à une valeur."]
    else:
        lignes += ["", "**SQL approuvé :**", "", "```sql", sql.strip().replace("```", "'''"), "```"]
    tables = [t for t in requetes.tables_lues(sql) or [] if t in sources]
    if tables:
        lignes += ["", "**Tables :**", ""]
        lignes += [f"- {_lien(fiche.chemin, sources[t].chemin, t)}" for t in tables]
    if requete.get("certifiee_le"):
        lignes += ["", f"**Certifiée le :** {_une_ligne(requete['certifiee_le'])}"]
    return "\n".join(lignes)


def _documents(dossier: Path, racine: Path, id_projet: str) -> list[tuple[dict, str]]:
    """`(fiche, texte)` de chaque document, le texte tel quel (en-tête compris)."""
    lus = []
    for fiche in connaissances.lister(racine, id_projet):
        with contextlib.suppress(OSError, ValueError):
            chemin = sous(dossier, connaissances.DOSSIER, f"{fiche['id']}.md")
            lus.append((fiche, chemin.read_text(encoding="utf-8")))
    return lus


def _index(bundle: _Bundle, nom: str) -> str:
    lignes = [f"# {_une_ligne(nom)}", "", "Export du projet (OKF v0.2), sans les données.", ""]
    types = list(dict.fromkeys(f.type for f in bundle.fiches))
    for type_ in types:
        lignes += [f"## {_une_ligne(type_)}", ""]
        lignes += [
            f"- {_lien('index.md', f.chemin, f.titre)}" for f in bundle.fiches if f.type == type_
        ]
        lignes.append("")
    return "\n".join(lignes)


def _construire(racine: Path, id_projet: str) -> tuple[bytes, int]:
    dossier = projet_existant(racine, id_projet)
    bundle = _Bundle()
    sensibles = certifiees.colonnes_sensibles(dossier)
    profils = profils_des_sources(dossier)
    sources: dict[str, _Fiche] = {}
    contrats_des_sources = {t: contrats.contrat_de(dossier, t) for t in profils}
    for table in profils:
        titre = contrats_des_sources[table].get("titre") or table
        sources[table] = bundle.ajouter("Dataset", titre, table)
    liste_metriques: list[dict] = []
    with contextlib.suppress(OSError, ValueError, duckdb.Error, ErreurProjet):
        liste_metriques = metriques.lire(racine, id_projet)
    fiches_metriques = {
        m["id"]: bundle.ajouter("Metric", m.get("libelle") or m["id"], m["id"])
        for m in liste_metriques
        if isinstance(m.get("id"), str)
    }
    termes = _lire_termes(dossier)
    fiches_termes = [
        bundle.ajouter("Glossary Term", t.get("terme", ""), t.get("terme", "")) for t in termes
    ]
    liste_evenements = evenements.lire(racine, id_projet)
    fiches_evenements = [
        bundle.ajouter("Event", e.get("titre", ""), f"{e.get('debut', '')}-{e.get('titre', '')}")
        for e in liste_evenements
    ]
    requetes_certifiees = certifiees.lister(racine, id_projet)
    fiches_requetes = [
        bundle.ajouter("Attested Computation", r["question"], r["id"]) for r in requetes_certifiees
    ]
    documents = _documents(dossier, racine, id_projet)
    fiches_documents = [
        bundle.ajouter(d["type"], d["titre"], d["id"], DOSSIERS["Document"]) for d, _ in documents
    ]
    # Contenu : tous les chemins sont réservés, les liens relatifs sont donc valides.
    sources_de_fichier = {
        t: [Path(str(p.get("fichier") or f"{t}.csv").replace("\\", "/")).name]
        for t, p in profils.items()
    }
    ecritures: list[tuple[_Fiche, str, str, str, list[str], str]] = []
    for table, fiche in sources.items():
        contrat = contrats_des_sources[table]
        liees = [
            fiches_metriques[m["id"]]
            for m in liste_metriques
            if m.get("table") == table and m.get("id") in fiches_metriques
        ]
        corps = _fiche_source(bundle, fiche, table, contrat, profils[table], liees, sensibles)
        ecritures.append(
            (
                fiche,
                corps,
                contrat.get("description") or "",
                "stable",
                sources_de_fichier[table],
                "",
            )
        )
    for m in liste_metriques:
        fiche = fiches_metriques.get(m.get("id"))
        if fiche is None:
            continue
        corps = _fiche_metrique(fiche, m, sources.get(str(m.get("table"))), sensibles)
        statut = "stable" if m.get("etat") == metriques.VALIDE else "draft"
        ecritures.append((fiche, corps, m.get("description") or "", statut, [], ""))
    for terme, fiche in zip(termes, fiches_termes, strict=True):
        corps = _fiche_terme(fiche, terme, sources, fiches_metriques)
        ecritures.append((fiche, corps, terme.get("definition") or "", "stable", [], ""))
    for evenement, fiche in zip(liste_evenements, fiches_evenements, strict=True):
        corps = _fiche_evenement(fiche, evenement, sources)
        ecritures.append((fiche, corps, evenement.get("description") or "", "stable", [], ""))
    for requete, fiche in zip(requetes_certifiees, fiches_requetes, strict=True):
        corps = _fiche_requete(fiche, requete, sources, sensibles)
        statut = "stable" if requete.get("etat") == "a_jour" else "draft"
        ecritures.append((fiche, corps, "Requête certifiée par l'utilisateur.", statut, [], ""))
    fichiers: dict[str, str] = {}
    for fiche, corps, description, statut, origine, _ in ecritures:
        fichiers[fiche.chemin] = (
            bundle.entete(fiche, description, statut, origine) + corps.strip() + "\n"
        )
    for (_, texte), fiche in zip(documents, fiches_documents, strict=True):
        fichiers[fiche.chemin] = texte
    nom = id_projet
    with contextlib.suppress(OSError, ValueError):
        brut = lire_json(sous(dossier, "projet.json"))
        nom = brut.get("nom") or id_projet if isinstance(brut, dict) else id_projet
    fichiers["index.md"] = _index(bundle, str(nom))
    return _archive(fichiers, bundle.genere["at"]), len(bundle.fiches)


def _archive(fichiers: dict[str, str], moment: str) -> bytes:
    plafond = max(config.MAX_BUNDLE_KO, 0) * 1024
    horodatage = datetime.fromisoformat(moment).timetuple()[:6]
    total = 0
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as archive:
        for chemin, texte in fichiers.items():
            if chemin.startswith("/") or ".." in chemin.split("/") or "\\" in chemin:
                raise ErreurProjet("Export refusé : nom de fiche invalide.")
            octets = texte.encode("utf-8")
            total += len(octets)
            if total > plafond:
                raise ErreurProjet(f"Export trop gros : {config.MAX_BUNDLE_KO} Ko au plus.")
            entree = zipfile.ZipInfo(chemin, date_time=horodatage)
            entree.compress_type = zipfile.ZIP_DEFLATED
            entree.external_attr = 0o644 << 16
            archive.writestr(entree, octets)
    return tampon.getvalue()


def bundle_okf(racine: Path, id_projet: str) -> bytes:
    """L'archive ZIP d'un dossier OKF v0.2 du projet : `index.md` à la racine, un sous-dossier par
    type de fiche. Jamais de données : aucune ligne des sources, aucun exemple, aucune analyse,
    aucun support, pas la mémoire. Projet inconnu : `ErreurProjet`."""
    return _construire(racine, id_projet)[0]


def exporter_projet(racine: Path, id_projet: str) -> dict[str, Any]:
    """Réponse de l'action `exporter_projet` : `{nom_fichier, contenu_b64, fiches}`. Le nom est
    dérivé de l'id du projet ; `contenu_b64` est masqué dans les traces."""
    octets, fiches = _construire(racine, id_projet)
    return {
        "nom_fichier": f"{id_projet}-okf.zip",
        "contenu_b64": base64.b64encode(octets).decode("ascii"),
        "fiches": fiches,
    }
