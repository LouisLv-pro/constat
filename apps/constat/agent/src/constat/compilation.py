"""Mesure compilée (spec 50, partie 2, décision 0011 proposée) : le modèle choisit, le code écrit.

`interroger` reçoit, à la place de `sql`, une `mesure` : `{metrique, dimensions, filtres, periode,
grain, comparaison}`. `compiler` la valide puis écrit un seul `SELECT` (un `WITH … SELECT` avec
une comparaison), exécuté ensuite par `requetes.interroger` comme tout SQL : verrou, délai,
masquage, contrôles, analyse écrite avec son SQL (rejouable, spec 14).

Ce qui entre dans le SQL, comme pour la décomposition (spec 37) : les noms de table et de colonne,
comparés au contrat puis mis entre guillemets doublés ; les périodes, lues par `periodes.lire`
puis réécrites par `decomposition.predicat` ; l'expression et le filtre d'une métrique, tels que
la spec 26 les valide ; les valeurs de filtre, présentes dans l'index de la colonne (spec 24) et
écrites en constantes de texte (apostrophe doublée). Rien n'est concaténé tel que reçu.

Une table reliée par une relation `n-1` (ou `1-1`) confirmée depuis la table de la métrique est
jointe par une sous-requête qui ne projette que la clé et les colonnes demandées, sous des noms
`table.colonne` : les colonnes de la table de la métrique (expression, filtre, date) restent
sans ambiguïté. Ce que la forme ne sait pas exprimer est refusé avec la raison (`Refus`), sans
rien écrire, et la voie du SQL libre est proposée.

Coupée par défaut (`config.MESURE_COMPILEE`) : `requetes.interroger` refuse alors toute `mesure`.
"""

import calendar
import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import duckdb

from constat import config, contrats, decomposition, metriques, periodes, relations, requetes
from constat import valeurs as module_valeurs
from constat.projets import (
    ErreurProjet,
    lire_json,
    profils_des_sources,
    projet_existant,
    sources_archivees,
)

CHAMPS = ("metrique", "dimensions", "filtres", "periode", "grain", "comparaison")
CHAMPS_FILTRE = ("colonne", "valeurs")
MAX_DIMENSIONS = 3
MAX_DIMENSIONS_TETE = 8
ROLES_DIMENSION = ("dimension", "date")
CARDINALITES_JOINTES = ("n-1", "1-1")
GRAINS = ("jour", "semaine", "mois", "trimestre", "annee")
COMPARAISONS = ("precedente", "annee_precedente")
COLONNES_COMPARAISON = ("reference", "ecart", "evolution_pct")
LONGUEUR_CITE = 60
SQL_LIBRE = "Sinon, écris le SELECT toi-même dans sql."
FORMES_PERIODE = (
    "AAAA, AAAA-MM, AAAA-MM-JJ, début..fin, T1 2026, S1 2026, T1 exercice 2026, exercice 2026, "
    "mois dernier, ce mois, trimestre dernier, année dernière, 12 derniers mois, depuis le début "
    "de l'année, depuis le début de l'exercice"
)
_TRONCATURES = {"jour": "day", "semaine": "week", "mois": "month", "trimestre": "quarter"}
_TRONCATURES["annee"] = "year"
_CHEVRONS = str.maketrans({"<": chr(0x2039), ">": chr(0x203A)})

_q = requetes._guillemets  # pyright: ignore[reportPrivateUsage]


@dataclass(frozen=True)
class Refus:
    """Ce que la forme compilée ne sait pas exprimer : la raison, pour le modèle."""

    raison: str


@dataclass(frozen=True)
class Compilee:
    """Le SQL compilé, l'id de la métrique et l'empreinte de sa définition (méta de l'analyse)."""

    sql: str
    metrique: str
    empreinte: str


class _RefusError(Exception):
    pass


def _cite(texte: object) -> str:
    """Texte reçu cité dans un refus : sur une ligne, chevrons neutralisés, coupé."""
    ligne = " ".join(module_valeurs.RE_CONTROLE.sub(" ", str(texte)).translate(_CHEVRONS).split())
    if len(ligne) > LONGUEUR_CITE:
        ligne = ligne[: LONGUEUR_CITE - 1] + "…"
    return f"« {ligne} »"


def _texte_sql(valeur: str) -> str:
    return "'" + valeur.replace("'", "''") + "'"


# --- Tables reliées et dimensions permises (tête et compilation) --------------------------------


def _bout(reference: object) -> tuple[str, str] | None:
    if not isinstance(reference, str) or "." not in reference:
        return None
    table, colonne = reference.split(".", 1)
    return table, colonne


def tables_jointes(table: str, liste_relations: Sequence[Any]) -> dict[str, tuple[str, str] | None]:
    """`{table reliée: (colonne locale, colonne distante)}` des relations confirmées `n-1` vues
    depuis `table` (une `1-1` dans les deux sens). `None` : plusieurs relations y mènent, la
    jointure serait ambiguë."""
    jointes: dict[str, tuple[str, str] | None] = {}
    for r in liste_relations:
        if not isinstance(r, Mapping) or r.get("statut") != "confirmee":
            continue
        de, vers = _bout(r.get("de")), _bout(r.get("vers"))
        if de is None or vers is None or r.get("cardinalite") not in CARDINALITES_JOINTES:
            continue
        if de[0] == table and vers[0] != table:
            autre, cle = vers[0], (de[1], vers[1])
        elif r.get("cardinalite") == "1-1" and vers[0] == table and de[0] != table:
            autre, cle = de[0], (vers[1], de[1])
        else:
            continue
        jointes[autre] = None if autre in jointes else cle
    return jointes


def _colonnes(contrat: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    colonnes = contrat.get("colonnes") if isinstance(contrat, Mapping) else None
    return [c for c in colonnes or [] if isinstance(c, dict) and isinstance(c.get("nom"), str)]


def _est_dimension(colonne: Mapping[str, Any], sensibles: set[str]) -> bool:
    return (
        colonne.get("role") in ROLES_DIMENSION
        and colonne.get("sensible") is not True
        and str(colonne["nom"]).lower() not in sensibles
    )


def dimensions_permises(
    table: str, contrats_par_table: Mapping[str, Any], liste_relations: Sequence[Any]
) -> list[str]:
    """Les dimensions qu'accepte une métrique de `table` : colonnes de rôle `dimension` ou `date`,
    non sensibles, de sa table (nom nu) puis des tables reliées `n-1` confirmées
    (`table.colonne`). `contrats_par_table` : `{table: contrat}`. Aucun accès disque."""
    # Comme `requetes` : une colonne est sensible par son nom, dans tout le projet.
    sensibles = {
        c["nom"].lower()
        for contrat in contrats_par_table.values()
        for c in _colonnes(contrat)
        if c.get("sensible") is True
    }
    noms = [
        c["nom"] for c in _colonnes(contrats_par_table.get(table)) if _est_dimension(c, sensibles)
    ]
    for autre, cle in tables_jointes(table, liste_relations).items():
        if cle is not None:
            colonnes = _colonnes(contrats_par_table.get(autre))
            noms += [f"{autre}.{c['nom']}" for c in colonnes if _est_dimension(c, sensibles)]
    return noms


# --- Lecture de la demande -----------------------------------------------------------------------


@dataclass(frozen=True)
class _Colonne:
    table: str  # table de la métrique, ou table jointe
    nom: str
    contrat: dict[str, Any]
    jointe: bool

    @property
    def reference(self) -> str:
        """La colonne dans le SQL : son nom, ou `table.colonne` projeté par la jointure."""
        return _q(f"{self.table}.{self.nom}" if self.jointe else self.nom)


@dataclass
class _Projet:
    dossier: Path
    racine: Path
    id: str
    table: str
    contrats: dict[str, dict[str, Any]]
    relations: list[dict]
    jointes: dict[str, tuple[str, str] | None]
    profils: dict[str, dict]
    sensibles: set[str]  # noms (sans casse) des colonnes sensibles de tout le projet


def _racine_et_id(dossier: Path) -> tuple[Path, str]:
    """Un dossier de projet est `<racine>/projets/<id>` (`projets._dossier_projet`)."""
    racine, id_projet = dossier.parent.parent, dossier.name
    if projet_existant(racine, id_projet) != dossier.resolve():
        raise ErreurProjet("Projet inconnu.")
    return racine, id_projet


def _relation_entre(p: _Projet, autre: str) -> str:
    """Pourquoi `autre` n'est pas jointe : la relation qui existe et ce qui lui manque."""
    for r in p.relations:
        de, vers = _bout(r.get("de")), _bout(r.get("vers"))
        if de is None or vers is None or {de[0], vers[0]} != {p.table, autre}:
            continue
        texte = f"{r['de']} → {r['vers']} ({r.get('cardinalite')})"
        if r.get("statut") != "confirmee":
            return f"la relation {texte} n'est pas confirmée ({r.get('statut')})"
        return f"la relation {texte} est 1-n depuis {p.table} : la jointure répéterait ses lignes"
    return f"la table {autre} n'est pas reliée à {p.table} par une relation n-1 confirmée"


def _colonne(p: _Projet, nom: object, usage: str) -> _Colonne:
    """La colonne `nom` (nue : table de la métrique ; `table.colonne` : table reliée)."""
    if not isinstance(nom, str) or not nom.strip():
        raise _RefusError(f"{usage} vide ou invalide : donne le nom d'une colonne.")
    locales = {c["nom"]: c for c in _colonnes(p.contrats.get(p.table))}
    table, colonne = p.table, nom
    if nom not in locales and "." in nom:
        table, colonne = nom.split(".", 1)
    if table == p.table:
        if colonne not in locales:
            raise _RefusError(f"{usage} inconnue dans {p.table} : {_cite(nom)}. {SQL_LIBRE}")
        return _Colonne(table, colonne, locales[colonne], jointe=False)
    if table not in p.profils:
        raise _RefusError(f"{usage} inconnue : {_cite(nom)}. {SQL_LIBRE}")
    if table not in p.jointes:
        raise _RefusError(
            f"{usage} {_cite(nom)} refusée : {_relation_entre(p, table)}. {SQL_LIBRE}"
        )
    if p.jointes[table] is None:
        raise _RefusError(
            f"{usage} {_cite(nom)} refusée : plusieurs relations relient {p.table} à {table}. "
            f"{SQL_LIBRE}"
        )
    distantes = {c["nom"]: c for c in _colonnes(p.contrats.get(table))}
    if colonne not in distantes:
        raise _RefusError(f"{usage} inconnue dans {table} : {_cite(nom)}. {SQL_LIBRE}")
    return _Colonne(table, colonne, distantes[colonne], jointe=True)


def _non_sensible(p: _Projet, c: _Colonne, usage: str) -> None:
    if c.contrat.get("sensible") is True or c.nom.lower() in p.sensibles:
        raise _RefusError(f"{usage} {c.table}.{c.nom} est sensible : refusée.")


def _dimensions(p: _Projet, demandees: object) -> list[_Colonne]:
    if demandees is None:
        return []
    if not isinstance(demandees, list):
        raise _RefusError("dimensions est une liste de noms de colonnes.")
    uniques = list(dict.fromkeys(d if isinstance(d, str) else repr(d) for d in demandees))
    if len(uniques) > MAX_DIMENSIONS:
        raise _RefusError(
            f"{MAX_DIMENSIONS} dimensions au plus ({len(uniques)} reçues). {SQL_LIBRE}"
        )
    choisies: list[_Colonne] = []
    for nom in demandees:
        c = _colonne(p, nom, "Dimension")
        _non_sensible(p, c, "La dimension")
        if c.contrat.get("role") not in ROLES_DIMENSION:
            raise _RefusError(
                f"{c.table}.{c.nom} n'est pas une dimension (rôle {c.contrat.get('role')}). "
                f"{SQL_LIBRE}"
            )
        if all((c.table, c.nom) != (d.table, d.nom) for d in choisies):
            choisies.append(c)
    return choisies


def _valeurs_sensibles(p: _Projet) -> set[str]:
    """Valeurs des colonnes sensibles de texte, lues dans l'index brut (`lire_index` les retire) :
    elles ne sont jamais proposées comme valeur proche (règle de la spec 08, comme le refus d'un
    résultat vide). Seul usage de l'index brut ; un index illisible n'exclut rien."""
    exclues: set[str] = set()
    for table in p.profils:
        sensibles = set(contrats.colonnes_sensibles(p.dossier, table))
        chemin = module_valeurs.chemin_index(p.dossier, table)
        if not sensibles or not chemin.is_file():
            continue
        try:
            colonnes = lire_json(chemin).get("colonnes") or {}
        except (OSError, ValueError, AttributeError):
            continue
        for nom in sensibles & set(colonnes):
            paires = colonnes[nom].get("valeurs") if isinstance(colonnes[nom], dict) else None
            exclues |= {v[0] for v in paires or [] if isinstance(v, list) and v}
    return exclues


def _non_archivee(p: _Projet, table: str) -> None:
    """Spec 71 : refus d'une source archivée, avec la raison de `requetes.interroger`."""
    if table in sources_archivees(p.dossier):
        raise _RefusError(requetes.raison_archivee(table))


def _filtre(p: _Projet, filtre: object, exclues: set[str] | None) -> tuple[str, set[str] | None]:
    """Le prédicat d'un filtre (égalité à une ou plusieurs valeurs de l'index), et les valeurs
    sensibles lues (une fois par demande)."""
    if not isinstance(filtre, Mapping) or set(filtre) - set(CHAMPS_FILTRE):
        raise _RefusError("Chaque filtre est un objet {colonne, valeurs}.")
    c = _colonne(p, filtre.get("colonne"), "Colonne de filtre")
    _non_sensible(p, c, "La colonne de filtre")
    _non_archivee(p, c.table)  # spec 71 : avant toute lecture de l'index de ses valeurs
    demandees = filtre.get("valeurs")
    if (
        not isinstance(demandees, list)
        or not demandees
        or len(demandees) > config.MAX_VALEURS_FILTRE_MESURE
        or not all(isinstance(v, str) for v in demandees)
    ):
        raise _RefusError(
            f"Filtre sur {c.table}.{c.nom} : valeurs est une liste de 1 à "
            f"{config.MAX_VALEURS_FILTRE_MESURE} textes."
        )
    entree = module_valeurs.lire_index(p.dossier, c.table)["colonnes"].get(c.nom)
    if entree is None:
        raise _RefusError(
            f"Filtre sur {c.table}.{c.nom} : seules les colonnes de texte indexées se filtrent. "
            f"{SQL_LIBRE}"
        )
    connues = {v for v, _ in entree["valeurs"]}
    absentes = [v for v in dict.fromkeys(demandees) if v not in connues]
    if absentes:
        exclues = _valeurs_sensibles(p) if exclues is None else exclues
        morceaux = []
        for v in absentes:
            proches = [
                x["valeur"]
                for x in module_valeurs.proches(p.racine, p.id, [c.table], v)
                if x["colonne"] == c.nom and x["valeur"] not in exclues
            ]
            suite = f" ; proche : {', '.join(_cite(x) for x in proches)}" if proches else ""
            morceaux.append(f"{_cite(v)} absent de {c.table}.{c.nom}{suite}")
        raise _RefusError(f"Valeur de filtre absente : {' ; '.join(morceaux)}. {SQL_LIBRE}")
    valeurs_sql = [_texte_sql(v) for v in dict.fromkeys(demandees)]
    if len(valeurs_sql) == 1:
        return f"{c.reference} = {valeurs_sql[0]}", exclues
    return f"{c.reference} IN ({', '.join(valeurs_sql)})", exclues


def _colonne_de_date(p: _Projet, m: Mapping[str, Any]) -> str:
    """La colonne de date de la table de la métrique : celle de `non_additive_sur` pour une
    métrique semi-additive, sinon la première de rôle `date` du contrat."""
    colonnes = _colonnes(p.contrats.get(p.table))
    sur = m.get("non_additive_sur") or ""
    if sur and any(c["nom"] == sur for c in colonnes):
        nom = sur
    else:
        nom = next((c["nom"] for c in colonnes if c.get("role") == "date"), "")
    if not nom:
        raise _RefusError(
            f"La table {p.table} n'a aucune colonne de date : ni période ni grain. {SQL_LIBRE}"
        )
    if any(c["nom"] == nom and c.get("sensible") is True for c in colonnes):
        raise _RefusError(f"La colonne de date {p.table}.{nom} est sensible : refusée.")
    return nom


def _profil_colonne(p: _Projet, nom: str) -> dict[str, Any]:
    profil = p.profils.get(p.table) or {}
    return next(
        (c for c in profil.get("colonnes") or [] if isinstance(c, dict) and c.get("nom") == nom),
        {},
    )


def _jour_iso(valeur: object) -> date | None:
    try:
        return date.fromisoformat(str(valeur)[:10]) if valeur else None
    except ValueError:
        return None


def _dans_les_donnees(p: _Projet, colonne: str, intervalle: tuple[date, date], quoi: str) -> None:
    """Refuse une période qui ne touche pas les données (min et max du profil). Sans bornes
    lisibles, le contrôle se tait."""
    profil = _profil_colonne(p, colonne)
    debut_donnees, fin_donnees = _jour_iso(profil.get("min")), _jour_iso(profil.get("max"))
    if debut_donnees is None or fin_donnees is None:
        return
    debut, fin = intervalle
    if fin < debut_donnees or debut > fin_donnees:
        raise _RefusError(
            f"{quoi} (du {debut.isoformat()} au {fin.isoformat()}) est hors des données de "
            f"{p.table}.{colonne} (du {debut_donnees.isoformat()} au "
            f"{fin_donnees.isoformat()}). {SQL_LIBRE}"
        )


def _un_an_avant(jour: date) -> date:
    try:
        return jour.replace(year=jour.year - 1)
    except ValueError:  # 29 février
        return jour.replace(year=jour.year - 1, day=28)


def _fin_de_mois_un_an_avant(fin: date) -> date:
    """Le dernier jour du même mois un an plus tôt (`2025-02-28` donne `2024-02-29`)."""
    annee = fin.year - 1
    return date(annee, fin.month, calendar.monthrange(annee, fin.month)[1])


def periode_de_reference(intervalle: tuple[date, date], comparaison: str) -> tuple[date, date]:
    """`precedente` : la période de même durée (en jours) qui précède ; `annee_precedente` : les
    mêmes bornes un an plus tôt (un 29 février de début devient un 28 ; une fin de mois reste une
    fin de mois : « 2025-02 » a pour référence tout février 2024, 29 jours). Hors des dates
    représentables : `OverflowError` ou `ValueError`."""
    debut, fin = intervalle
    if comparaison == "precedente":
        duree = (fin - debut).days + 1
        return debut - timedelta(days=duree), debut - timedelta(days=1)
    dernier = (fin + timedelta(days=1)).day == 1
    return _un_an_avant(debut), _fin_de_mois_un_an_avant(fin) if dernier else _un_an_avant(fin)


def _sommes_non_additives(p: _Projet, expression: str) -> list[str]:
    """Colonnes de contrat `non_additive` sommées par l'expression (`sum` sans DISTINCT) : leur
    total n'a pas de sens (`metriques._additivite` ne regarde que les semi-additives)."""
    con = duckdb.connect(":memory:")
    try:
        arbre = requetes.lire_arbre(con, f"SELECT (\n{expression}\n)")
    finally:
        con.close()
    non_additives = {
        c["nom"].lower(): c["nom"]
        for c in _colonnes(p.contrats.get(p.table))
        if c.get("additivite") == "non_additive"
    }
    sommees: list[str] = []
    for fonction in metriques._fonctions(arbre):  # pyright: ignore[reportPrivateUsage]
        if str(fonction.get("function_name", "")).lower() != "sum" or fonction.get("distinct"):
            continue
        for nom in metriques._colonnes_sous(fonction.get("arguments")):  # pyright: ignore[reportPrivateUsage]
            if nom in non_additives and non_additives[nom] not in sommees:
                sommees.append(non_additives[nom])
    return sommees


def _grain_permis(p: _Projet, colonne: str, grain: str) -> None:
    donnees = _profil_colonne(p, colonne).get("grain_temps")
    if donnees in GRAINS and GRAINS.index(grain) < GRAINS.index(donnees):
        raise _RefusError(
            f"Le grain {grain} est plus fin que celui des données de {p.table}.{colonne} "
            f"({donnees}). {SQL_LIBRE}"
        )


def _expression_grain(colonne: str, grain: str, calendrier: Mapping[str, Any]) -> str:
    jour = f"CAST({_q(colonne)} AS DATE)"
    if grain == "semaine" and calendrier.get("debut_semaine") == "dimanche":
        return f"CAST(date_trunc('week', {jour} + 1) AS DATE) - 1"
    return f"CAST(date_trunc('{_TRONCATURES[grain]}', {jour}) AS DATE)"


# --- Construction du SQL -------------------------------------------------------------------------


def _alias(dimensions: list[_Colonne], pris: set[str]) -> list[str]:
    """Nom de chaque colonne de dimension dans le résultat : la colonne, sinon `table_colonne`."""
    noms: list[str] = []
    for c in dimensions:
        nom = c.nom if c.nom not in pris else f"{c.table}_{c.nom}"
        if nom in pris:
            raise _RefusError(f"Deux colonnes du résultat s'appelleraient {nom}. {SQL_LIBRE}")
        pris.add(nom)
        noms.append(nom)
    return noms


def _jointures(p: _Projet, colonnes: list[_Colonne]) -> str:
    """Une jointure par table reliée utilisée, sur une sous-requête qui ne projette que la clé et
    les colonnes demandées (noms `table.colonne`, distincts de ceux de la table de la métrique)."""
    textes: list[str] = []
    for table in dict.fromkeys(c.table for c in colonnes if c.jointe):
        cle = p.jointes[table]
        assert cle is not None  # écarté par `_colonne`
        locale, distante = cle
        noms = list(dict.fromkeys([distante, *(c.nom for c in colonnes if c.table == table)]))
        projetees = ", ".join(f"{_q(n)} AS {_q(f'{table}.{n}')}" for n in noms)
        textes.append(
            f"LEFT JOIN (SELECT {projetees} FROM {_q(table)}) AS {_q(table)} "
            f"ON {_q(locale)} = {_q(f'{table}.{distante}')}"
        )
    return "".join(f"\n{t}" for t in textes)


def _corps(
    p: _Projet, selection: list[str], groupes: list[str], conditions: list[str], jointures: str
) -> str:
    sql = f"SELECT {', '.join(selection)}\nFROM {_q(p.table)}{jointures}"
    if conditions:
        sql += "\nWHERE " + "\n  AND ".join(conditions)
    if groupes:
        sql += f"\nGROUP BY {', '.join(groupes)}"
    return sql


def _projet(dossier: Path, m: Mapping[str, Any]) -> _Projet:
    racine, id_projet = _racine_et_id(dossier)
    table = m["table"]
    liste = relations.lire_relations(racine, id_projet)
    jointes = tables_jointes(table, liste)
    profils = profils_des_sources(dossier)
    lues = [table, *(t for t in jointes if t in profils)]
    return _Projet(
        dossier,
        racine,
        id_projet,
        table,
        {t: contrats.contrat_de(dossier, t) for t in lues},
        liste,
        jointes,
        profils,
        requetes._colonnes_sensibles(dossier, list(profils)),  # pyright: ignore[reportPrivateUsage]
    )


def _metrique(dossier: Path, nom: object) -> dict[str, Any]:
    if not isinstance(nom, str) or not nom.strip():
        raise _RefusError(
            "La mesure doit nommer une métrique (metrique : l'id d'une métrique du contexte)."
        )
    racine, id_projet = _racine_et_id(dossier)
    liste = metriques.lire(racine, id_projet)
    m = next((x for x in liste if x.get("id") == nom), None)
    if m is None:
        archivees = sources_archivees(dossier)  # spec 71 : jamais nommées au modèle
        connues = (
            ", ".join(x["id"] for x in metriques.valides(liste) if x.get("table") not in archivees)
            or "aucune"
        )
        raise _RefusError(
            f"Métrique inconnue : {_cite(nom)} (métriques valides : {connues}). {SQL_LIBRE}"
        )
    if m.get("etat") != metriques.VALIDE:
        raise _RefusError(f"La métrique {m['id']} est cassée : {m.get('raison')}. {SQL_LIBRE}")
    return m


def preparer(projet: Path, mesure: Mapping[str, Any], jour: date | None = None) -> Compilee | Refus:
    """La `mesure` compilée (SQL, id de la métrique, empreinte de sa définition) ou le refus qui
    dit ce qui manque. `projet` : le dossier du projet ; `jour` : celui des périodes relatives
    (la date du contexte, `middleware.aujourd_hui`, par défaut). Rien n'est exécuté ni écrit."""
    try:
        return _preparer(projet.resolve(), mesure, jour)
    except _RefusError as refus:
        return Refus(str(refus))
    except (ErreurProjet, OSError, ValueError) as erreur:
        return Refus(f"Mesure non compilée : {erreur} {SQL_LIBRE}")


def compiler(projet: Path, mesure: Mapping[str, Any], jour: date | None = None) -> str | Refus:
    """Le SQL compilé de `mesure` (spec 50), ou le refus (`Refus.raison`)."""
    compilee = preparer(projet, mesure, jour)
    return compilee if isinstance(compilee, Refus) else compilee.sql


def _preparer(dossier: Path, mesure: Mapping[str, Any], jour: date | None) -> Compilee:
    if not isinstance(mesure, Mapping):
        raise _RefusError(f"mesure est un objet {{{', '.join(CHAMPS)}}}.")
    if inconnus := [str(k) for k in mesure if k not in CHAMPS]:
        raise _RefusError(
            f"Champ de mesure inconnu : {_cite(', '.join(inconnus))} (champs : {', '.join(CHAMPS)})."
        )
    m = _metrique(dossier, mesure.get("metrique"))
    p = _projet(dossier, m)
    _non_archivee(p, p.table)  # spec 71 : avant les dimensions, les filtres et leurs valeurs
    if jour is None:
        from constat.middleware import aujourd_hui  # import différé : ce module l'importe

        jour = aujourd_hui()
    calendrier = periodes.lire_calendrier(dossier)

    dimensions = _dimensions(p, mesure.get("dimensions"))
    filtres = mesure.get("filtres")
    maximum = config.MAX_FILTRES_MESURE
    if filtres is not None and (not isinstance(filtres, list) or len(filtres) > maximum):
        raise _RefusError(f"filtres est une liste de {maximum} filtres au plus.")
    conditions = [f"(\n{m['filtre']}\n)"] if m.get("filtre") else []
    colonnes_filtrees: list[_Colonne] = []
    exclues: set[str] | None = None
    for f in filtres or []:
        predicat, exclues = _filtre(p, f, exclues)
        conditions.append(predicat)
        colonnes_filtrees.append(_colonne(p, f.get("colonne"), "Colonne de filtre"))

    comparaison, grain, texte_periode = (
        mesure.get("comparaison"),
        mesure.get("grain"),
        mesure.get("periode"),
    )
    if comparaison is not None and comparaison not in COMPARAISONS:
        raise _RefusError(
            f"Comparaison inconnue : {_cite(comparaison)} (valeurs : {', '.join(COMPARAISONS)}). "
            f"{SQL_LIBRE}"
        )
    if grain is not None and grain not in GRAINS:
        raise _RefusError(
            f"Grain inconnu : {_cite(grain)} (valeurs : {', '.join(GRAINS)}). {SQL_LIBRE}"
        )
    if comparaison is not None and texte_periode is None:
        raise _RefusError("Une comparaison demande une période (periode).")
    if comparaison is not None and grain is not None:
        raise _RefusError(f"Une comparaison ne se combine pas avec un grain. {SQL_LIBRE}")
    if comparaison is not None and (
        dates := [d for d in dimensions if d.contrat.get("role") == "date"]
    ):
        raise _RefusError(
            f"{dates[0].table}.{dates[0].nom} est une date : ses valeurs ne se recoupent pas "
            f"entre la période et sa référence, l'écart serait toujours vide. {SQL_LIBRE}"
        )

    colonne_date = ""
    intervalle: tuple[date, date] | None = None
    if texte_periode is not None or grain is not None:
        colonne_date = _colonne_de_date(p, m)
    if texte_periode is not None:
        intervalle = (
            periodes.lire(texte_periode, calendrier, jour)
            if isinstance(texte_periode, str)
            else None
        )
        if intervalle is None:
            raise _RefusError(
                f"Période non reconnue : {_cite(texte_periode)} (formes lues : {FORMES_PERIODE}). "
                f"{SQL_LIBRE}"
            )
        _dans_les_donnees(p, colonne_date, intervalle, f"La période {_cite(texte_periode)}")
    if grain is not None:
        _grain_permis(p, colonne_date, grain)
        if any(not d.jointe and d.nom == colonne_date for d in dimensions):
            raise _RefusError(
                f"{colonne_date} est à la fois une dimension et la colonne du grain : garde l'un "
                "des deux."
            )

    if sommees := _sommes_non_additives(p, m["expression"]):
        raise _RefusError(
            f"La métrique {m['id']} somme {', '.join(sommees)}, colonne non additive (spec 25) : "
            f"son total n'a pas de sens. {SQL_LIBRE}"
        )
    if m.get("additivite") == "semi_additive":
        sur = m.get("non_additive_sur") or ""
        fixee = (
            any(not d.jointe and d.nom == sur for d in dimensions)
            or (
                grain is not None
                and colonne_date == sur
                and _profil_colonne(p, sur).get("grain_temps") == grain
            )
            or (intervalle is not None and colonne_date == sur and intervalle[0] == intervalle[1])
        )
        if not fixee:
            raise _RefusError(
                f"La métrique {m['id']} est semi-additive sur {sur} : elle ne se somme pas sur "
                f"plusieurs valeurs de {sur}. Ajoute {sur} aux dimensions. {SQL_LIBRE}"
            )

    valeur = _q(m["id"])
    pris = {m["id"], *(COLONNES_COMPARAISON if comparaison else ())}
    if grain is not None:
        pris.add(grain)
    noms = _alias(dimensions, pris)
    selection = [
        d.reference if not d.jointe and d.nom == nom else f"{d.reference} AS {_q(nom)}"
        for d, nom in zip(dimensions, noms, strict=True)
    ]
    groupes = [d.reference for d in dimensions]
    if grain is not None:
        tronque = _expression_grain(colonne_date, grain, calendrier)
        selection.insert(0, f"{tronque} AS {_q(grain)}")
        groupes.insert(0, tronque)
    selection.append(f"(\n{m['expression']}\n) AS {valeur}")
    jointures = _jointures(p, [*dimensions, *colonnes_filtrees])
    limite = f"\nLIMIT {int(config.MAX_LIGNES_ANALYSE)}"

    if comparaison is None or intervalle is None:
        if intervalle is not None:
            conditions.append(decomposition.predicat(colonne_date, intervalle))
        sql = _corps(p, selection, groupes, conditions, jointures)
        if grain is not None:
            sql += f"\nORDER BY {', '.join([_q(grain), *map(_q, noms)])}"
        elif dimensions:
            sql += f"\nORDER BY {', '.join([f'{valeur} DESC NULLS LAST', *map(_q, noms)])}"
        sql += limite
    else:
        try:
            reference = periode_de_reference(intervalle, comparaison)
        except (OverflowError, ValueError):
            raise _RefusError(
                f"La période de référence de {_cite(texte_periode)} sort des dates possibles. "
                f"{SQL_LIBRE}"
            ) from None
        _dans_les_donnees(p, colonne_date, reference, "La période de référence")
        ctes = []
        for nom_cte, bornes in (("Période", intervalle), ("Référence", reference)):
            corps = _corps(
                p,
                selection,
                groupes,
                [*conditions, decomposition.predicat(colonne_date, bornes)],
                jointures,
            )
            ctes.append(f"{_q(nom_cte)} AS (\n{corps}\n)")
        cp, cr = _q("Période"), _q("Référence")
        colonnes = [f"coalesce({cp}.{_q(n)}, {cr}.{_q(n)}) AS {_q(n)}" for n in noms]
        v, r = f"{cp}.{valeur}", f"{cr}.{valeur}"
        colonnes += [
            f"{v} AS {valeur}",
            f"{r} AS {_q('reference')}",
            f"{v} - {r} AS {_q('ecart')}",
            f"round(CAST({v} - {r} AS DOUBLE) * 100 / NULLIF(CAST({r} AS DOUBLE), 0), 1) "
            f"AS {_q('evolution_pct')}",
        ]
        if noms:
            egalites = " AND ".join(f"{cp}.{_q(n)} IS NOT DISTINCT FROM {cr}.{_q(n)}" for n in noms)
            source = f"{cp} FULL JOIN {cr} ON {egalites}"
        else:
            source = f"{cp} CROSS JOIN {cr}"
        sql = f"WITH {', '.join(ctes)}\nSELECT {', '.join(colonnes)}\nFROM {source}"
        if noms:
            sql += f"\nORDER BY {', '.join([f'{valeur} DESC NULLS LAST', *map(_q, noms)])}"
        sql += limite

    empreinte = hashlib.sha256(metriques.sql_de(m).encode("utf-8")).hexdigest()
    return Compilee(sql, m["id"], empreinte)
