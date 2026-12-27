"""Contrat de données d'une source (spec 08, décision 0005).

Deux fichiers par source : `sources/<table>.profil.json` (faits calculés, recalculés à chaque
dépôt, polarité comprise) et `sources/<table>.contrat.json` (le sens, tenu par l'utilisateur,
jamais écrasé par un dépôt). Un projet sans contrat (specs 01 à 07) en reçoit un prérempli à la
lecture, sans rien écrire. Tout est calculé par règle : aucun modèle ici.
"""

import calendar
import contextlib
import copy
import itertools
import math
import re
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import yaml

from constat import journal
from constat.projets import (
    POLARITES,
    RE_TABLE,
    ErreurProjet,
    _guillemets,
    ecrire_json,
    lire_json,
    projet_existant,
    sous,
)

ROLES = ("mesure", "dimension", "date", "identifiant", "autre")
AGREGATIONS = ("somme", "moyenne", "aucune")
# Spec 25 : additivité d'une mesure, et origine de chaque champ décidé par règle. `jev`,
# `assistant` et `import` sont écrits par d'autres specs du lot.
ADDITIVITES = ("additive", "semi_additive", "non_additive")
ORIGINES = ("regle", "jev", "assistant", "utilisateur", "import")
CHAMPS_SUIVIS = ("role", "agregation", "sensible")
# Spec 53 : origines que `definir_contrat` accepte de l'appelant (`regle` et `jev` sont écrites
# par le code seul). Spec 92 : `assistant`, ce que l'agent enregistre dans la conversation.
ORIGINES_APPLICATION = ("utilisateur", "import", "assistant")
# Clé de la source : 3 colonnes au plus, cherchée parmi 12 colonnes de ces rôles.
MAX_COLONNES_CLE = 3
MAX_CANDIDATES_CLE = 12
ROLES_CLE = ("identifiant", "date", "dimension")
# Longueur maximale de chaque texte libre. La spec fixe `description` (500) et `grain` (200) ;
# les autres champs de la source reçoivent la même borne que le grain.
CHAMPS_SOURCE = {
    "titre": 200,
    "description": 500,
    "grain": 200,
    "proprietaire": 200,
    "origine": 200,
    "fraicheur": 200,
}
CHAMPS_COLONNE = {"libelle": 80, "description": 500, "unite": 80}
# Champs d'une colonne que `definir_contrat` lit dans ce que le client envoie.
CHAMPS_RECUS = (*CHAMPS_COLONNE, "role", "agregation", "sensible", "additivite", "non_additive_sur")
# Mots du nom (séparés par `_`, sans casse ni accent) qui décident d'une règle de préremplissage.
MOTS_IDENTIFIANT = frozenset({"id", "code", "num", "annee"})
MOTS_MOYENNE = frozenset({"taux", "prix", "moyen", "moyenne", "pct", "part"})
MOTS_SEMI_ADDITIFS = frozenset({"stock", "solde", "encours", "effectif", "inventaire"})
MOTS_SENSIBLES = frozenset(
    {"prenom", "email", "mail", "tel", "telephone", "adresse", "iban", "naissance", "salaire"}
)
# Spec 39 : effets du type sémantique d'une colonne sur le contrat prérempli, et libellé proposé.
TYPES_DIMENSION = frozenset(
    {
        "code_postal",
        "code_insee",
        "departement",
        "pays_iso",
        "annee",
        "mois",
        "latitude",
        "longitude",
    }
)
TYPES_IDENTIFIANT = frozenset({"siren", "siret", "identifiant"})
TYPES_MESURE = frozenset({"pourcentage", "montant"})
TYPES_SENSIBLES = frozenset({"courriel", "telephone", "iban"})
LIBELLES_DES_TYPES = {
    "code_postal": "Code postal",
    "code_insee": "Code INSEE",
    "departement": "Département",
    "pays_iso": "Pays (code ISO)",
    "siren": "Numéro SIREN",
    "siret": "Numéro SIRET",
    "iban": "IBAN",
    "courriel": "Courriel",
    "telephone": "Téléphone",
    "url": "Adresse web",
    "pourcentage": "Pourcentage",
    "montant": "Montant",
    "annee": "Année",
    "mois": "Mois",
    "identifiant": "Identifiant",
    "booleen_texte": "Oui ou non",
    "latitude": "Latitude",
    "longitude": "Longitude",
}
TYPES_ODCS = {"texte": "string", "nombre": "number", "date": "date", "booleen": "boolean"}


# --- Noms ---------------------------------------------------------------------------------------


def normaliser(nom: object) -> str:
    """Nom sans accent ni casse : `Région` donne `region`."""
    decompose = unicodedata.normalize("NFKD", str(nom))
    return "".join(c for c in decompose if not unicodedata.combining(c)).lower()


def mots(nom: object) -> set[str]:
    """Les mots d'un nom de colonne : `NUM_facture` donne `{"num", "facture"}`."""
    return {m for m in re.split(r"[^a-z0-9]+", normaliser(nom)) if m}


# --- Préremplissage -----------------------------------------------------------------------------


def _role(colonne: dict, lignes: int) -> str:
    type_ = colonne.get("type")
    if type_ == "date":
        return "date"
    if type_ == "nombre":
        # Le nom seul décide : sur une petite table, une mesure a souvent des valeurs distinctes.
        return "identifiant" if mots(colonne.get("nom", "")) & MOTS_IDENTIFIANT else "mesure"
    if type_ == "texte":
        renseignees = lignes - (colonne.get("manquants") or 0)
        distinctes = colonne.get("distincts")
        return "identifiant" if renseignees > 0 and distinctes == renseignees else "dimension"
    return "dimension"  # booléen : une catégorie à deux valeurs


def _type_semantique(colonne: dict) -> str:
    """Le type sémantique du profil (spec 39), ou `""`."""
    type_ = colonne.get("type_semantique")
    return type_ if isinstance(type_, str) else ""


def role_propose(colonne: dict, lignes: int) -> str:
    """Rôle que la règle propose : celui du type de la colonne (spec 08), corrigé par son type
    sémantique (spec 39 : un code postal numérique n'est jamais une mesure)."""
    type_ = _type_semantique(colonne)
    if type_ in TYPES_DIMENSION:
        return "dimension"
    if type_ in TYPES_IDENTIFIANT:
        return "identifiant"
    if type_ in TYPES_MESURE and colonne.get("type") == "nombre":
        return "mesure"
    return _role(colonne, lignes)


def _colonne_preremplie(
    colonne: dict, lignes: int, table_a_prenom: bool, formule: str = ""
) -> dict:
    nom = str(colonne.get("nom", ""))
    type_ = _type_semantique(colonne)
    role = role_propose(colonne, lignes)
    agregation = "aucune"
    if role == "mesure":
        pourcentage = type_ == "pourcentage"  # jamais sommé
        agregation = "moyenne" if pourcentage or mots(nom) & MOTS_MOYENNE else "somme"
    sensible = (
        bool(mots(nom) & MOTS_SENSIBLES)
        or (normaliser(nom) == "nom" and table_a_prenom)
        or type_ in TYPES_SENSIBLES  # spec 39 : par les valeurs, en plus de la liste de mots
    )
    return {
        "nom": nom,
        "libelle": LIBELLES_DES_TYPES.get(type_, ""),
        "description": formule,
        "role": role,
        "unite": "%" if type_ == "pourcentage" else "",
        "agregation": agregation,
        "sensible": sensible,
    }


def sensibles_du_depot(profil: dict, ancien: dict | None) -> set[str]:
    """Noms des colonnes que le dépôt tient pour sensibles : celles que la règle propose (mots du
    nom, type sémantique) et celles que l'ancien contrat marque. Spec 39 : elles n'entrent ni dans
    les dépendances ni dans les dérivées."""
    noms = {c["nom"] for c in preremplir(profil)["colonnes"] if c.get("sensible") is True}
    for c in (ancien or {}).get("colonnes") or []:
        if isinstance(c, dict) and c.get("sensible") is True and isinstance(c.get("nom"), str):
            noms.add(c["nom"])
    return noms


def _colonnes_du_profil(profil: dict) -> list[dict]:
    return [
        c
        for c in profil.get("colonnes") or []
        if isinstance(c, dict) and isinstance(c.get("nom"), str)
    ]


def preremplir(profil: dict) -> dict:
    """Contrat proposé pour un profil : rôle, agrégation et « sensible » par règle, le reste vide.

    La polarité n'y est pas : elle reste dans le profil (spec 05).
    """
    colonnes = _colonnes_du_profil(profil)
    brut = profil.get("lignes")
    lignes = brut if isinstance(brut, int) else 0
    a_prenom = any(normaliser(c["nom"]) == "prenom" for c in colonnes)
    # Spec 39 : la formule d'une colonne dérivée se propose dans la description (vide).
    formules = {
        d["colonne"]: d["formule"]
        for d in profil.get("derivees") or []
        if isinstance(d, dict)
        and isinstance(d.get("colonne"), str)
        and isinstance(d.get("formule"), str)
    }
    return _completer(
        {
            "table": profil.get("table", ""),
            **dict.fromkeys(CHAMPS_SOURCE, ""),
            "colonnes": [
                _colonne_preremplie(c, lignes, a_prenom, formules.get(c["nom"], ""))
                for c in colonnes
            ],
            "colonnes_retirees": [],
        }
    )


def fusionner(ancien: dict, profil: dict) -> dict:
    """Contrat après un nouveau dépôt : colonnes de même nom gardées telles quelles (champs et
    origines), colonnes nouvelles préremplies, colonnes disparues retirées et notées dans
    `colonnes_retirees`. La clé est gardée, ou vidée si l'une de ses colonnes a disparu (spec 25)."""
    neuf = preremplir(profil)
    anciennes = {
        c["nom"]: c
        for c in ancien.get("colonnes") or []
        if isinstance(c, dict) and isinstance(c.get("nom"), str)
    }
    noms = {c["nom"] for c in neuf["colonnes"]}
    avant = ancien.get("cle")
    cle = avant if isinstance(avant, list) and all(n in noms for n in avant) else []
    cassee = bool(avant) and not cle  # une colonne de la clé a disparu : elle sera reproposée
    # Spec 27 : un test dont une colonne a disparu est retiré (le compte rendu du dépôt le dit).
    from constat import qualite  # import différé : `qualite` importe ce module

    tests = [
        t
        for t in ancien.get("tests") or []
        if isinstance(t, dict) and all(n in noms for n in qualite.colonnes_du_test(t))
    ]
    # Spec 109 : une colonne sensible retirée du fichier le reste pour les affichages qui la montrent.
    # Contrairement à `colonnes_retirees`, la liste s'accumule d'un dépôt à l'autre.
    sensibles = {n for n, c in anciennes.items() if n not in noms and c.get("sensible") is True}
    sensibles |= set(ancien.get("sensibles_retirees") or [])
    return _completer(
        {
            **neuf,
            **({"sensibles_retirees": sorted(sensibles)} if sensibles else {}),
            **{champ: ancien.get(champ) or "" for champ in CHAMPS_SOURCE},
            "colonnes": [copy.deepcopy(anciennes.get(c["nom"], c)) for c in neuf["colonnes"]],
            "colonnes_retirees": [nom for nom in anciennes if nom not in noms],
            "cle": cle,
            "origine_cle": "regle" if cassee else ancien.get("origine_cle"),
            "tests": tests,
        }
    )


# --- Spec 25 : additivité, origines, clé --------------------------------------------------------


def _additivite_par_regle(colonne: dict, colonnes: list[dict]) -> tuple[str, str]:
    """`(additivite, non_additive_sur)` d'une mesure : `moyenne` donne `non_additive` ; un mot de
    stock avec une colonne de rôle `date` donne `semi_additive` sur la première ; sinon `additive`."""
    if colonne.get("agregation") == "moyenne":
        return "non_additive", ""
    if mots(colonne.get("nom", "")) & MOTS_SEMI_ADDITIFS:
        date = next((c["nom"] for c in colonnes if c.get("role") == "date"), None)
        if date is not None:
            return "semi_additive", date
    return "additive", ""


def _completer(contrat: dict) -> dict:
    """Complète en place un contrat d'avant la spec 25 ou fraîchement préremplie : `origines` par
    colonne (`regle` par défaut), `additivite` et `non_additive_sur` des mesures par règle,
    `cle` (vide) et `origine_cle`. Une colonne qui n'est pas une mesure n'a pas d'additivité."""
    colonnes = [c for c in contrat.get("colonnes") or [] if isinstance(c, dict)]
    noms = {c.get("nom") for c in colonnes}
    for colonne in colonnes:
        brutes = colonne.get("origines")
        origines = brutes if isinstance(brutes, dict) else {}
        colonne["origines"] = origines
        for champ in (*CHAMPS_SUIVIS, "additivite"):
            if origines.get(champ) not in ORIGINES:
                origines[champ] = "regle"
        if colonne.get("role") != "mesure":
            for champ in ("additivite", "non_additive_sur"):
                colonne.pop(champ, None)
            origines.pop("additivite", None)
            continue
        additivite = colonne.get("additivite")
        sur = colonne.get("non_additive_sur")
        valide = additivite in ADDITIVITES and (
            additivite != "semi_additive" or (isinstance(sur, str) and sur in noms)
        )
        if not valide:
            colonne["additivite"], colonne["non_additive_sur"] = _additivite_par_regle(
                colonne, colonnes
            )
            origines["additivite"] = "regle"
        elif additivite != "semi_additive" or not isinstance(sur, str):
            colonne["non_additive_sur"] = ""
    cle = contrat.get("cle")
    if not isinstance(cle, list) or not all(isinstance(n, str) for n in cle):
        contrat["cle"] = []
    if contrat.get("origine_cle") not in ORIGINES:
        contrat["origine_cle"] = "regle"
    # Spec 27 : tests de qualité (liste vide pour un contrat d'avant la spec).
    tests = contrat.get("tests")
    contrat["tests"] = [t for t in tests if isinstance(t, dict)] if isinstance(tests, list) else []
    return contrat


def _est_unique(con: duckdb.DuckDBPyConnection, table: str, cle: list[str]) -> bool | None:
    """La combinaison de colonnes est-elle sans doublon ni manquant ? `None` pour une clé vide."""
    if not cle:
        return None
    t = _guillemets(table)
    colonnes = ", ".join(_guillemets(c) for c in cle)
    renseignees = " AND ".join(f"{_guillemets(c)} IS NOT NULL" for c in cle)
    ligne = con.execute(
        f"SELECT (SELECT count(*) FROM {t}) = "
        f"(SELECT count(*) FROM (SELECT DISTINCT {colonnes} FROM {t} WHERE {renseignees}))"
    ).fetchone()
    return bool(ligne[0]) if ligne else None


def proposer_cle(con: duckdb.DuckDBPyConnection, table: str, colonnes: list[str]) -> list[str]:
    """La plus petite combinaison (1, 2 puis 3 colonnes) sans manquant dont les valeurs distinctes
    égalent le nombre de lignes, parmi `colonnes` ; à taille égale, la première dans leur ordre.
    Liste vide si aucune. Un produit de comptes distincts sous le nombre de lignes écarte une
    combinaison sans la requêter."""
    if not colonnes:
        return []
    t = _guillemets(table)
    comptes = ", ".join(
        f"count({_guillemets(c)}), count(DISTINCT {_guillemets(c)})" for c in colonnes
    )
    ligne = con.execute(f"SELECT count(*), {comptes} FROM {t}").fetchone()
    if not ligne or not ligne[0]:
        return []
    lignes = ligne[0]
    distincts = {
        c: ligne[2 + 2 * i] for i, c in enumerate(colonnes) if ligne[1 + 2 * i] == lignes
    }  # une colonne avec un manquant n'entre jamais dans la clé
    candidates = [c for c in colonnes if c in distincts]
    # Sans unicité de l'ensemble des candidates, aucune combinaison ne l'est : une seule requête.
    if not candidates or not _est_unique(con, table, candidates):
        return []
    for taille in range(1, MAX_COLONNES_CLE + 1):
        for combinaison in itertools.combinations(candidates, taille):
            if math.prod(distincts[c] for c in combinaison) < lignes:
                continue
            if _est_unique(con, table, list(combinaison)):
                return list(combinaison)
    return []


def contrat_du_depot(con: duckdb.DuckDBPyConnection, profil: dict, ancien: dict | None) -> dict:
    """Contrat d'une source qu'on dépose (table `t` ouverte dans `con`) : préremplissage, ou
    fusion avec l'ancien contrat. La clé est proposée au premier dépôt (ou pour un contrat
    d'avant la spec 25) et gardée ensuite. Pose `cle_unique` dans `profil`."""
    if ancien is None:
        contrat, proposer = preremplir(profil), True
    else:
        # Proposée tant que l'utilisateur n'a pas décidé : clé vide lue avant le dépôt (contrat
        # d'avant la spec compris) et d'origine autre qu'`utilisateur`. Une clé qui vient de
        # casser dans ce dépôt n'est pas reproposée dans le même dépôt.
        lu = _completer(copy.deepcopy(ancien))
        contrat = fusionner(ancien, profil)
        proposer = not lu["cle"] and lu["origine_cle"] != "utilisateur"
    if proposer:
        candidates = [c["nom"] for c in contrat["colonnes"] if c.get("role") in ROLES_CLE]
        contrat["cle"] = proposer_cle(con, "t", candidates[:MAX_CANDIDATES_CLE])
        contrat["origine_cle"] = "regle"
    profil["cle_unique"] = _est_unique(con, "t", contrat["cle"])
    return contrat


RE_PERIODE = re.compile(
    r"\d{4}(?:[-/]\d{1,2}|[-/ ]?[QT][1-4])?"
    r"|\d{1,2}[-/]\d{4}",
    re.IGNORECASE,
)


def _forme_periode(valeur: str) -> bool:
    """Valeur textuelle de période : année, année-mois, trimestre (ou début de mois)."""
    texte = valeur.strip()
    if not RE_PERIODE.fullmatch(texte):
        return False
    if re.fullmatch(r"\d{4}[-/]\d{1,2}", texte):
        mois = int(texte[-2:] if texte[-3] in "-/" else texte[-1])
        return 1 <= mois <= 12
    if re.fullmatch(r"\d{1,2}[-/]\d{4}", texte):
        mois = int(texte.split("-")[0].split("/")[0])
        return 1 <= mois <= 12
    return True


def _date_est_periode(colonne: dict) -> bool:
    """Spec 75 (relecture) : la date d'une clé proposée ouvre une période : débuts de mois,
    de trimestre ou d'année (`grain_temps`), fins de mois régulières, ou valeurs textuelles
    année-mois / trimestre / année."""
    type_ = colonne.get("type")
    if type_ == "date":
        if colonne.get("grain_temps") in ("mois", "trimestre", "annee"):
            return True
        try:
            debut = date.fromisoformat(str(colonne.get("min"))[:10])
            fin = date.fromisoformat(str(colonne.get("max"))[:10])
        except ValueError:
            return False
        distincts = colonne.get("distincts")
        if not isinstance(distincts, int):
            return False
        if debut.day != calendar.monthrange(debut.year, debut.month)[1]:
            return False
        if fin.day != calendar.monthrange(fin.year, fin.month)[1]:
            return False
        couverts = (fin.year - debut.year) * 12 + fin.month - debut.month + 1
        return distincts == couverts
    if type_ == "texte":
        exemples = colonne.get("exemples")
        return (
            isinstance(exemples, list)
            and bool(exemples)
            and all(isinstance(v, str) and _forme_periode(v) for v in exemples)
        )
    return False


def est_agregee(contrat: dict, profil: dict) -> bool:
    """Spec 75 (relecture) : la source est agrégée quand sa clé est unique au dernier dépôt,
    que chaque colonne de la clé a le rôle `date` ou `dimension` et qu'au moins une a le rôle
    `date`. Une clé choisie par l'utilisateur suffit ; une clé proposée doit en plus contenir
    au moins une dimension et sa date doit être une période (début ou fin de mois régulière,
    année-mois, trimestre, année). Clé vide, non unique, ou à `identifiant` : grain de la
    ligne."""
    cle = contrat.get("cle")
    if not isinstance(cle, list) or not cle or profil.get("cle_unique") is not True:
        return False
    roles = {
        str(c["nom"]).lower(): c.get("role")
        for c in contrat.get("colonnes") or []
        if isinstance(c, dict) and isinstance(c.get("nom"), str)
    }
    roles_cle = [roles.get(str(nom).lower()) for nom in cle if isinstance(nom, str)]
    if len(roles_cle) != len(cle) or any(r not in ("date", "dimension") for r in roles_cle):
        return False
    if "date" not in roles_cle:
        return False
    if contrat.get("origine_cle") == "utilisateur":
        return True
    if "dimension" not in roles_cle:
        return False
    colonnes = {
        str(c["nom"]).lower(): c
        for c in profil.get("colonnes") or []
        if isinstance(c, dict) and isinstance(c.get("nom"), str)
    }
    dates = [str(nom).lower() for nom, role in zip(cle, roles_cle, strict=True) if role == "date"]
    return all(
        isinstance(colonnes.get(nom), dict) and _date_est_periode(colonnes[nom]) for nom in dates
    )


def completude(contrat: dict) -> float:
    """Part des colonnes qui ont un libellé et une description, de 0 à 1."""
    colonnes = [c for c in contrat.get("colonnes") or [] if isinstance(c, dict)]
    if not colonnes:
        return 0.0

    def documentee(c: dict) -> bool:
        return all(isinstance(c.get(k), str) and c[k].strip() for k in ("libelle", "description"))

    return sum(1 for c in colonnes if documentee(c)) / len(colonnes)


# --- Lecture et écriture ------------------------------------------------------------------------


def _profil(dossier: Path, table: object) -> dict:
    if not isinstance(table, str) or not RE_TABLE.fullmatch(table):
        raise ErreurProjet(f"Nom de table invalide : {table!r}.")
    chemin = sous(dossier, "sources", f"{table}.profil.json")
    if not chemin.is_file():
        raise ErreurProjet(f"Source inconnue : {table}.")
    profil = lire_json(chemin)
    if not isinstance(profil, dict):
        raise ValueError("profil illisible")
    return profil


def contrat_enregistre(dossier: Path, table: str) -> dict | None:
    """Le contrat écrit sur le disque, tel quel (avant la spec 25 compris), ou `None`."""
    chemin = sous(dossier, "sources", f"{table}.contrat.json")
    if not chemin.is_file():
        return None
    try:
        contrat = lire_json(chemin)
    except (OSError, ValueError):
        return None
    if not isinstance(contrat, dict) or not isinstance(contrat.get("colonnes"), list):
        return None
    return contrat


def contrat_de(dossier: Path, table: str) -> dict:
    """Le contrat enregistré, ou à défaut le contrat prérempli depuis le profil (rien d'écrit).
    Un contrat d'avant la spec 25 est complété à la lecture (origines `regle`, additivité)."""
    profil = _profil(dossier, table)
    enregistre = contrat_enregistre(dossier, table)
    return _completer(enregistre) if enregistre else preremplir(profil)


def lire_contrat(racine: Path, id_projet: str, table: str) -> dict:
    return contrat_de(projet_existant(racine, id_projet), table)


def ecrire_au_depot(dossier: Path, table: str, contrat: dict) -> None:
    """Appelé par `ajouter_source` après l'écriture du profil, avec le contrat que
    `contrat_du_depot` a calculé (fusion avec l'existant, sinon préremplissage)."""
    ecrire_json(sous(dossier, "sources", f"{table}.contrat.json"), contrat)


def _texte(valeur: object, champ: str, limite: int) -> str:
    if valeur is None:
        return ""
    if not isinstance(valeur, str):
        raise ErreurProjet(f"Champ {champ} : un texte est attendu.")
    if len(valeur) > limite:
        raise ErreurProjet(f"Champ {champ} trop long : {len(valeur)} caractères, {limite} au plus.")
    return valeur


def _additivite_validee(nom: str, champs: dict, noms: list[str]) -> tuple[str, str]:
    """`(additivite, non_additive_sur)` d'une mesure ; refus qui nomme la colonne et le champ."""
    additivite, sur = champs["additivite"], champs.get("non_additive_sur") or ""
    if additivite not in ADDITIVITES:
        raise ErreurProjet(
            f"Additivité inconnue pour {nom} : {additivite!r}. Valeurs : {', '.join(ADDITIVITES)}."
        )
    if additivite != "semi_additive":
        sur = ""
    elif sur not in noms or sur == nom:
        raise ErreurProjet(
            f"{nom} est semi_additive : non_additive_sur doit nommer une autre colonne de la "
            f"source ({sur!r} ne convient pas)."
        )
    if additivite == "non_additive" and champs["agregation"] == "somme":
        raise ErreurProjet(
            f"{nom} est non_additive mais son agrégation vaut somme : change l'agrégation "
            "(moyenne ou aucune) ou l'additivité."
        )
    return additivite, sur


def _colonne_validee(
    recue: dict, actuelle: dict, noms: list[str], origine: str = "utilisateur"
) -> dict:
    """La colonne validée, avec ses origines : `origine` (`utilisateur`, ou `import` pour
    l'application d'un import, spec 53) pour un champ dont la valeur reçue diffère de la valeur
    enregistrée. Une mesure sans additivité la reçoit de `_completer`."""
    nom = actuelle["nom"]
    # Seuls ces champs viennent du client : `origines` est calculé ici, jamais reçu. Un `null`
    # d'additivité veut dire « inchangé ».
    champs = {**actuelle, **{k: v for k, v in recue.items() if k in CHAMPS_RECUS}}
    for champ in ("additivite", "non_additive_sur"):
        if recue.get(champ) is None:
            champs[champ] = actuelle.get(champ)
    colonne: dict[str, Any] = {"nom": nom}
    for champ, limite in CHAMPS_COLONNE.items():
        colonne[champ] = _texte(champs.get(champ), f"{champ} de {nom}", limite)
    if champs.get("role") not in ROLES:
        raise ErreurProjet(
            f"Rôle inconnu pour {nom} : {champs.get('role')!r}. Valeurs : {', '.join(ROLES)}."
        )
    if champs.get("agregation") not in AGREGATIONS:
        raise ErreurProjet(
            f"Agrégation inconnue pour {nom} : {champs.get('agregation')!r}. "
            f"Valeurs : {', '.join(AGREGATIONS)}."
        )
    if not isinstance(champs.get("sensible"), bool):
        raise ErreurProjet(f"Champ sensible de {nom} : vrai ou faux attendu.")
    # Spec 53, décision 0015 : l'import ne relâche rien.
    if origine == "import" and actuelle.get("sensible") is True and champs["sensible"] is False:
        raise ErreurProjet(f"Un import ne peut pas retirer « sensible » de {nom}.")
    if origine == "import" and champs["role"] != actuelle.get("role"):
        raise ErreurProjet(f"Un import ne peut pas changer le rôle de {nom}.")
    colonne["role"] = champs["role"]
    colonne["agregation"] = champs["agregation"]
    colonne["sensible"] = champs["sensible"]
    avant = actuelle.get("origines") or {}
    origines = {
        champ: origine if colonne[champ] != actuelle.get(champ) else avant.get(champ, "regle")
        for champ in CHAMPS_SUIVIS
    }
    # Le libellé : origine notée seulement quand quelqu'un le change (le rendu ignore celui d'une règle).
    origine_libelle = (
        origine if colonne["libelle"] != actuelle.get("libelle") else avant.get("libelle")
    )
    if origine_libelle:
        origines["libelle"] = origine_libelle
    if colonne["role"] == "mesure" and champs.get("additivite") is not None:
        additivite, sur = _additivite_validee(nom, champs, noms)
        colonne["additivite"], colonne["non_additive_sur"] = additivite, sur
        change = (additivite, sur) != (actuelle.get("additivite"), actuelle.get("non_additive_sur"))
        origines["additivite"] = origine if change else avant.get("additivite", "regle")
    colonne["origines"] = origines
    return colonne


def definir_contrat(
    racine: Path, id_projet: str, table: str, contrat: dict, *, origine: str = "utilisateur"
) -> dict:
    """Valide puis enregistre le contrat d'une source ; rend le contrat enregistré.

    Une colonne inconnue du profil, un rôle, une agrégation ou un texte trop long sont refusés,
    et rien n'est écrit. Un champ ou une colonne absents du contrat reçu gardent leur valeur.
    `origine` (spec 53) : celle des champs suivis et de la clé qui changent, `utilisateur` ou
    `import` (l'interface applique ce que l'utilisateur a coché dans un import) ; toute autre
    valeur est refusée. Un champ qui ne change pas garde son origine.
    """
    if origine not in ORIGINES_APPLICATION:
        raise ErreurProjet(
            f"Origine inconnue : {str(origine)[:40]!r}. Valeurs : {', '.join(ORIGINES_APPLICATION)}."
        )
    dossier = projet_existant(racine, id_projet)
    actuel = contrat_de(dossier, table)
    if not isinstance(contrat, dict):
        raise ErreurProjet("Le contrat doit être un objet.")
    if contrat.get("table") not in (None, table):
        raise ErreurProjet(f"Le contrat reçu décrit {contrat.get('table')!r}, pas {table}.")
    recues = contrat.get("colonnes", [])
    if not isinstance(recues, list) or not all(
        isinstance(c, dict) and isinstance(c.get("nom"), str) for c in recues
    ):
        raise ErreurProjet("Les colonnes du contrat doivent être une liste d'objets nommés.")
    noms_profil = [c["nom"] for c in _colonnes_du_profil(_profil(dossier, table))]
    par_nom: dict[str, dict] = {}
    for colonne in recues:
        nom = colonne["nom"]
        if nom not in noms_profil:
            raise ErreurProjet(f"Colonne inconnue dans {table} : {nom!r}.")
        if nom in par_nom:
            raise ErreurProjet(f"Colonne en double dans le contrat : {nom!r}.")
        par_nom[nom] = colonne
    actuelles = {
        c["nom"]: c
        for c in actuel.get("colonnes") or []
        if isinstance(c, dict) and isinstance(c.get("nom"), str)
    }
    prerempli = {c["nom"]: c for c in preremplir(_profil(dossier, table))["colonnes"]}
    colonnes = []
    for nom in noms_profil:
        base = {**prerempli[nom], **actuelles.get(nom, {})}
        base = {
            k: base[k] for k in (*prerempli[nom], "additivite", "non_additive_sur") if k in base
        }
        colonnes.append(_colonne_validee(par_nom.get(nom, {}), base, noms_profil, origine))
    # Spec 25 : la clé, 3 colonnes de la source au plus ; son origine passe à `utilisateur` si elle change.
    cle = contrat.get("cle", actuel["cle"])
    if not isinstance(cle, list) or not all(isinstance(n, str) for n in cle):
        raise ErreurProjet("La clé doit être une liste de noms de colonnes.")
    if len(cle) > MAX_COLONNES_CLE or len(set(cle)) != len(cle):
        raise ErreurProjet(f"Clé invalide : {MAX_COLONNES_CLE} colonnes distinctes au plus.")
    for nom in cle:
        if nom not in noms_profil:
            raise ErreurProjet(f"Colonne inconnue dans {table} : {nom!r}.")
    # Spec 27 : tests de qualité, validés avant toute écriture ; absents, ils restent tels quels.
    from constat import qualite, relations  # imports différés : ils importent ce module

    recus = contrat.get("tests", actuel["tests"])
    # Des tests renvoyés tels quels ne sont pas rejugés (une relation écartée depuis ne doit pas
    # empêcher d'enregistrer un libellé).
    tests = (
        actuel["tests"]
        if recus == actuel["tests"]
        else qualite.valider_tests(
            recus,
            actuel["tests"],
            qualite._types(_profil(dossier, table)),
            table,
            relations.lire_relations(racine, id_projet),
        )
    )
    enregistre = _completer(
        {
            "table": table,
            **{
                champ: _texte(contrat.get(champ, actuel.get(champ)), champ, limite)
                for champ, limite in CHAMPS_SOURCE.items()
            },
            "colonnes": colonnes,
            "colonnes_retirees": list(actuel.get("colonnes_retirees") or []),
            **{k: actuel[k] for k in ("sensibles_retirees",) if actuel.get(k)},  # spec 109
            "cle": cle,
            "origine_cle": origine if cle != actuel["cle"] else actuel["origine_cle"],
            "tests": tests,
        }
    )
    # `cle_unique` du profil suit la clé : calculé avant toute écriture, car il peut échouer.
    changee = cle != actuel["cle"]
    unique = _unicite_du_fichier(dossier, table, cle) if changee else None
    ecrire_json(sous(dossier, "sources", f"{table}.contrat.json"), enregistre)
    if changee:
        _ecrire_cle_unique(dossier, table, unique)

    # Spec 27 : les tests ont changé, le dernier contrôle est périmé. Le contrat est enregistré
    # quoi qu'il arrive : un contrôle qui échoue ici se relance par `controler_qualite`.
    # Idem quand une colonne devient sensible : ses valeurs, citées par un contrôle ou par le
    # journal, doivent disparaître.
    def sensibles(c: dict) -> set[str]:
        return {x["nom"] for x in c["colonnes"] if x.get("sensible") is True}

    with contextlib.suppress(OSError, ValueError, duckdb.Error, ErreurProjet):
        if sensibles(enregistre) - sensibles(actuel):
            qualite.apres_changement_de_sensibilite(racine, id_projet, table)
        elif tests != actuel["tests"]:
            qualite.controler(racine, id_projet, table)
    # Spec 32 : en dernier, les champs passés à l'origine `utilisateur` (`colonne.champ`, `cle`),
    # jamais leur valeur. Rien de passé : rien de noté.
    # Un import appliqué n'est pas une correction de l'utilisateur : rien de noté.
    with contextlib.suppress(Exception):  # un journal en échec ne change pas le contrat écrit
        champs = _champs_corriges(actuel, enregistre) if origine == "utilisateur" else []
        if champs:
            journal.noter(dossier, "contrat_corrige", {"table": table, "champs": champs})
    return enregistre


def _champs_corriges(avant: dict, apres: dict) -> list[str]:
    """Les champs passés à l'origine `utilisateur` : ceux qui ont une origine (spec 25) et la
    voient devenir `utilisateur`, et les textes, toujours de l'utilisateur, dont la valeur
    change. `colonne.champ` pour une colonne, le nom seul pour la source (`description`, `cle`)."""
    anciennes = {
        c["nom"]: c
        for c in avant.get("colonnes") or []
        if isinstance(c, dict) and isinstance(c.get("nom"), str)
    }
    champs = [champ for champ in CHAMPS_SOURCE if apres.get(champ) != avant.get(champ)]
    for colonne in apres.get("colonnes") or []:
        if not isinstance(colonne, dict) or not isinstance(colonne.get("nom"), str):
            continue
        ancienne = anciennes.get(colonne["nom"], {})
        brutes = colonne.get("origines")
        origines: dict = brutes if isinstance(brutes, dict) else {}
        anciennes_origines = ancienne.get("origines") or {}
        noms = [c for c in CHAMPS_COLONNE if colonne.get(c) != ancienne.get(c)]
        noms += [
            champ
            for champ, origine in origines.items()
            if origine == "utilisateur" and anciennes_origines.get(champ) != "utilisateur"
        ]
        champs += [f"{colonne['nom']}.{champ}" for champ in noms]
    if apres.get("origine_cle") == "utilisateur" and avant.get("origine_cle") != "utilisateur":
        champs.append("cle")
    return champs


def _unicite_du_fichier(dossier: Path, table: str, cle: list[str]) -> bool | None:
    """Unicité de la clé sur `sources/<table>.csv` ; `None` sans clé ou si le fichier ne se lit
    pas (un contrôle qui ne sait pas se tait)."""
    if not cle:
        return None
    con = duckdb.connect()
    try:
        con.execute(
            "CREATE TABLE t AS SELECT * FROM read_csv(?, header=true, sample_size=-1)",
            [str(sous(dossier, "sources", f"{table}.csv"))],
        )
        return _est_unique(con, "t", cle)
    except duckdb.Error:
        return None
    finally:
        con.close()


def _ecrire_cle_unique(dossier: Path, table: str, valeur: bool | None) -> None:
    chemin = sous(dossier, "sources", f"{table}.profil.json")
    profil = _profil(dossier, table)
    profil["cle_unique"] = valeur
    ecrire_json(chemin, profil)


def confirmer(racine: Path, id_projet: str, table: str, colonnes: list[str] | None = None) -> dict:
    """Passe à `utilisateur` l'origine des champs des colonnes nommées (toutes sans liste) et celle
    de la clé, sans changer aucune valeur. Une colonne inconnue est refusée, rien n'est écrit."""
    dossier = projet_existant(racine, id_projet)
    contrat = contrat_de(dossier, table)
    if colonnes is not None:
        if not isinstance(colonnes, list) or not all(isinstance(n, str) for n in colonnes):
            raise ErreurProjet("Les colonnes à confirmer doivent être une liste de noms.")
        connues = {c["nom"] for c in contrat["colonnes"]}
        for nom in colonnes:
            if nom not in connues:
                raise ErreurProjet(f"Colonne inconnue dans {table} : {nom!r}.")
    for colonne in contrat["colonnes"]:
        if colonnes is None or colonne["nom"] in colonnes:
            colonne["origines"] = dict.fromkeys(colonne["origines"], "utilisateur")
    contrat["origine_cle"] = "utilisateur"
    ecrire_json(sous(dossier, "sources", f"{table}.contrat.json"), contrat)
    return contrat


def colonnes_sensibles(dossier: Path, table: str) -> list[str]:
    """Noms des colonnes marquées sensibles dans le contrat (enregistré ou prérempli)."""
    return [
        c["nom"]
        for c in contrat_de(dossier, table).get("colonnes") or []
        if isinstance(c, dict) and c.get("sensible") is True and isinstance(c.get("nom"), str)
    ]


# --- Export ODCS v3.2.0 (décision 0005) ---------------------------------------------------------


def _proprietes(champs: dict[str, Any]) -> list[dict]:
    """`customProperties` : un élément `{ property, value }` par champ rempli."""
    return [{"property": k, "value": v} for k, v in champs.items() if v not in ("", None)]


def _sans_vides(objet: dict) -> dict:
    return {k: v for k, v in objet.items() if v not in ("", None, [], {})}


def exporter(racine: Path, id_projet: str, table: str) -> str:
    """Le contrat d'une source en YAML ODCS v3.2.0. Un champ vide n'est pas écrit."""
    # imports différés : ces modules importent celui-ci
    from constat import echanges, relations

    dossier = projet_existant(racine, id_projet)
    profil = _profil(dossier, table)
    contrat = contrat_de(dossier, table)
    profils = {c["nom"]: c for c in _colonnes_du_profil(profil)}
    cle = contrat.get("cle") or []
    # Spec 53 : synonymes, règles de qualité et métriques, sans valeur de cellule.
    plus = echanges.enrichissements_odcs(racine, id_projet, table, contrat, profil)
    proprietes = []
    for colonne in contrat.get("colonnes") or []:
        if not isinstance(colonne, dict):
            continue
        faits = profils.get(colonne.get("nom"), {})
        polarite = faits.get("polarite")
        en_cle = colonne.get("nom") in cle
        propriete = {
            "name": colonne.get("nom"),
            "logicalType": TYPES_ODCS.get(faits.get("type", ""), "string"),
            "businessName": colonne.get("libelle"),
            "description": colonne.get("description"),
            "classification": "confidential" if colonne.get("sensible") is True else None,
            # Spec 25 : `primaryKey` et sa position, dans l'ordre de la clé.
            "primaryKey": True if en_cle else None,
            "primaryKeyPosition": cle.index(colonne.get("nom")) + 1 if en_cle else None,
            "synonyms": plus["synonymes"].get(colonne.get("nom")),
            "quality": plus["qualite_colonnes"].get(colonne.get("nom")),
            "customProperties": _proprietes(
                {
                    "role": colonne.get("role"),
                    "unite": colonne.get("unite"),
                    "agregation": colonne.get("agregation"),
                    "polarite": polarite if polarite in POLARITES else None,
                    "additivite": colonne.get("additivite"),
                    "non_additive_sur": colonne.get("non_additive_sur"),
                    "grain_temps": faits.get("grain_temps"),
                }
            ),
        }
        proprietes.append(_sans_vides(propriete))
    liens = [
        _sans_vides(
            {
                "type": "foreignKey",
                "from": r["de"],
                "to": r["vers"],
                "customProperties": _proprietes({"cardinalite": r.get("cardinalite")}),
            }
        )
        for r in relations.lire_relations(racine, id_projet)
        if r.get("statut") == "confirmee" and str(r.get("de", "")).split(".", 1)[0] == table
    ]
    schema = _sans_vides(
        {
            "name": table,
            "logicalType": "object",
            "businessName": contrat.get("titre"),
            "description": contrat.get("description"),
            "dataGranularityDescription": contrat.get("grain"),
            "properties": proprietes,
            "relationships": liens,
            "quality": plus["qualite"],
            "customProperties": (
                [{"property": "metriques", "value": plus["metriques"]}] if plus["metriques"] else []
            ),
        }
    )
    document = _sans_vides(
        {
            "apiVersion": "v3.2.0",
            "kind": "DataContract",
            "id": f"{id_projet}.{table}",
            "version": "1.0.0",
            "status": "draft",
            "name": table,
            "schema": [schema],
            "customProperties": _proprietes(
                {k: contrat.get(k) for k in ("proprietaire", "origine", "fraicheur")}
            ),
        }
    )
    return yaml.safe_dump(document, allow_unicode=True, sort_keys=False)
