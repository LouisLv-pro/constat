"""Décomposition d'un écart en contributions (spec 37, skill `/pourquoi`).

Le calcul est du code, sans modèle. Pour une mesure et deux périodes, une analyse par dimension :
une ligne par modalité, triée par contribution absolue décroissante (au-delà de
`DECOMPOSITION_MODALITES`, les suivantes sont réunies en `autres`). Tout le calcul (tri, `autres`,
part de l'écart, effets) est dans le SQL que le code bâtit : il est exécuté par
`requetes.interroger` (verrou, délai, masquage, contrôles) et la méta le garde, donc le rejeu
rend le même CSV.

Ce qui entre dans le SQL : les noms de table et de colonne, comparés au profil et au contrat puis
mis entre guillemets ; les périodes, lues en dates puis réécrites par le code ; l'expression et
le filtre d'une métrique, tels que la spec 26 les valide. Rien d'autre ne vient de la demande.

Natures (spec 25) : somme ou compte (valeur en B moins valeur en A) ; ratio de deux sommes et
moyenne, vue comme `sum(x) / count(x)` (effet de niveau et effet de structure) ; le reste est
refusé avec la raison. Un refus lève `ErreurProjet` et n'écrit aucun fichier.
"""

import contextlib
import csv
import re
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import duckdb

from constat import config, contrats, metriques, requetes, skills, valeurs
from constat.projets import (
    RE_PROJET,
    ErreurProjet,
    ecrire_json,
    lire_json,
    profils_des_sources,
    projet_existant,
    sources_archivees,
    sous,
)

NOM = "pourquoi"
PREFIXE = "pourquoi-"
ORIGINE = "decomposition"
TOLERANCE = 1e-6
LONGUEUR_CITE = 60
AGREGATS_SOMMES = frozenset({"sum", "count", "count_star"})
MOIS = [
    "janvier",
    "fevrier",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "aout",
    "septembre",
    "octobre",
    "novembre",
    "decembre",
]
RE_PERIODE = re.compile(r"([0-9]{4})(?:-([0-9]{2})(?:-([0-9]{2}))?)?")
RE_ENTRE = re.compile(r"(?:^|\s)entre(?=\s|$)", re.IGNORECASE)
RE_ET = re.compile(r"\s+et\s+", re.IGNORECASE)
RE_AVG = re.compile(r"avg\s*\(", re.IGNORECASE)

_q = requetes._guillemets  # pyright: ignore[reportPrivateUsage]


def _cite(texte: object) -> str:
    """Texte de l'utilisateur cité dans un refus : sur une ligne, coupé."""
    ligne = " ".join(valeurs.RE_CONTROLE.sub(" ", str(texte)).split())
    if len(ligne) > LONGUEUR_CITE:
        ligne = ligne[: LONGUEUR_CITE - 1] + "…"
    return f"« {ligne} »"


def _slug(texte: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", contrats.normaliser(texte)).strip("-")


# --- Périodes ------------------------------------------------------------------------------------


def _borne(texte: str, fin: bool) -> date:
    trouve = RE_PERIODE.fullmatch(texte)
    if trouve is None:
        raise ValueError(texte)
    annee, mois, jour = trouve[1], trouve[2], trouve[3]
    if jour:
        return date(int(annee), int(mois), int(jour))
    if mois:
        premier = date(int(annee), int(mois), 1)
        if not fin:
            return premier
        suivant = date(premier.year + (premier.month == 12), premier.month % 12 + 1, 1)
        return suivant - timedelta(days=1)
    return date(int(annee), 12, 31) if fin else date(int(annee), 1, 1)


def lire_periode(texte: object) -> tuple[date, date]:
    """`(premier jour, dernier jour)` de `AAAA`, `AAAA-MM`, `AAAA-MM-JJ` ou `début..fin` (bornes
    comprises). Refus (`ErreurProjet`) de toute autre forme."""
    illisible = ErreurProjet(
        f"Période illisible : {_cite(texte)}. Formes lues : AAAA, AAAA-MM, AAAA-MM-JJ ou "
        "début..fin."
    )
    if not isinstance(texte, str):
        raise illisible
    parties = texte.split("..")
    try:
        if len(parties) == 1:
            debut, fin = _borne(parties[0], False), _borne(parties[0], True)
        elif len(parties) == 2:
            debut, fin = _borne(parties[0], False), _borne(parties[1], True)
        else:
            raise illisible
    except (ValueError, OverflowError):
        raise illisible from None
    if fin < debut:
        raise ErreurProjet(f"Période à l'envers : {_cite(texte)} finit avant de commencer.")
    return debut, fin


def predicat(colonne: str, periode: tuple[date, date]) -> str:
    """`colonne` (nom de la table, mis entre guillemets) dans `periode`, bornes réécrites par le
    code. Sert aussi la mesure compilée (spec 50)."""
    debut, fin = periode
    return (
        f"CAST({_q(colonne)} AS DATE) BETWEEN DATE '{debut.isoformat()}' "
        f"AND DATE '{fin.isoformat()}'"
    )


# --- La mesure -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Mesure:
    id: str
    libelle: str
    table: str
    expression: str  # celle de la métrique, ou `sum("colonne")`
    filtre: str
    nature: str  # `somme`, `ratio` (une moyenne en est un)
    numerateur: str
    denominateur: str
    semi: bool
    date_propre: str  # `non_additive_sur`, ou `""`


def _positions_division(texte: str) -> list[int]:
    positions: list[int] = []
    profondeur, guillemet = 0, ""
    for i, c in enumerate(texte):
        if guillemet:
            guillemet = "" if c == guillemet else guillemet
        elif c in "'\"":
            guillemet = c
        elif c == "(":
            profondeur += 1
        elif c == ")":
            profondeur -= 1
        elif c == "/" and profondeur == 0:
            positions.append(i)
    return positions


def _argument_avg(texte: str) -> str | None:
    """Le texte entre les parenthèses de `avg(...)` quand l'expression n'est que cela."""
    texte = texte.strip()
    debut = RE_AVG.match(texte)
    if debut is None:
        return None
    profondeur, guillemet = 1, ""
    for i in range(debut.end(), len(texte)):
        c = texte[i]
        if guillemet:
            guillemet = "" if c == guillemet else guillemet
        elif c in "'\"":
            guillemet = c
        elif c == "(":
            profondeur += 1
        elif c == ")":
            profondeur -= 1
            if profondeur == 0:
                return texte[debut.end() : i].strip() if i == len(texte) - 1 else None
    return None


def _classer(id_: str, expression: str) -> tuple[str, str, str]:
    """`(nature, numérateur, dénominateur)` d'une métrique non additive, ou un refus qui dit
    pourquoi. L'arbre est lu par `requetes.lire_arbre` (analyse sans lier ni exécuter)."""
    con = duckdb.connect(":memory:")
    try:
        arbre = requetes.lire_arbre(con, f"SELECT (\n{expression}\n)")
    finally:
        con.close()
    noeud = arbre.get("node") if isinstance(arbre, dict) else None
    liste = noeud.get("select_list") if isinstance(noeud, dict) else None
    if not isinstance(liste, list) or len(liste) != 1 or not isinstance(liste[0], dict):
        raise ErreurProjet(f"La mesure {id_} : l'expression ne se lit pas, décomposition refusée.")
    haut = liste[0]
    agregats = [
        f
        for f in metriques._fonctions(haut)  # pyright: ignore[reportPrivateUsage]
        if metriques._est_agregat(f)  # pyright: ignore[reportPrivateUsage]
    ]
    for agregat in agregats:
        nom = str(agregat.get("function_name", "")).lower()
        if agregat.get("distinct"):
            nom = f"{nom}(DISTINCT …)"
        if agregat.get("distinct") or nom not in AGREGATS_SOMMES | {"avg"}:
            raise ErreurProjet(
                f"La mesure {id_} se calcule avec {nom} : une décomposition en contributions ne "
                "se lit que pour une somme, un compte, un ratio de deux sommes ou une moyenne."
            )
    illisible = ErreurProjet(
        f"La mesure {id_} : forme d'expression que la décomposition ne sait pas lire (une somme, "
        "un compte, un ratio de deux sommes ou une moyenne)."
    )
    if "--" in expression or "/*" in expression:
        raise illisible
    nom_haut = str(haut.get("function_name", "")).lower()
    if nom_haut == "avg" and not haut.get("is_operator") and len(agregats) == 1:
        argument = _argument_avg(expression)
        if not argument:
            raise illisible
        return "ratio", f"sum({argument})", f"count({argument})"
    if (
        nom_haut == "/"
        and haut.get("is_operator")
        and all(str(a.get("function_name", "")).lower() in AGREGATS_SOMMES for a in agregats)
    ):
        positions = _positions_division(expression)
        if len(positions) == 1:
            numerateur = expression[: positions[0]].strip()
            denominateur = expression[positions[0] + 1 :].strip()
            if numerateur and denominateur:
                return "ratio", numerateur, denominateur
    raise illisible


def _colonnes_du_contrat(dossier: Path, table: str) -> list[dict[str, Any]]:
    return [c for c in contrats.contrat_de(dossier, table).get("colonnes") or [] if _est_colonne(c)]


def _est_colonne(c: object) -> bool:
    return isinstance(c, dict) and isinstance(c.get("nom"), str)  # type: ignore[reportUnknownMemberType]


def _mesure(racine: Path, id_projet: str, dossier: Path, nom: object) -> _Mesure:
    if not isinstance(nom, str) or not nom.strip():
        raise ErreurProjet("Mesure vide : donne l'id d'une métrique ou une colonne de mesure.")
    metrique = next((m for m in metriques.lire(racine, id_projet) if m["id"] == nom), None)
    if metrique is not None:
        if metrique["etat"] != "valide":
            raise ErreurProjet(f"La métrique {nom} est cassée : {metrique['raison']}.")
        nature, numerateur, denominateur = "somme", "", ""
        if metrique["additivite"] == "non_additive":
            nature, numerateur, denominateur = _classer(nom, metrique["expression"])
        return _Mesure(
            nom,
            str(metrique["libelle"]),
            metrique["table"],
            metrique["expression"],
            metrique["filtre"],
            nature,
            numerateur,
            denominateur,
            metrique["additivite"] == "semi_additive",
            str(metrique.get("non_additive_sur") or ""),
        )
    trouvees: list[tuple[str, dict[str, Any]]] = []
    autres_roles: list[str] = []
    for table in profils_des_sources(dossier):
        for colonne in _colonnes_du_contrat(dossier, table):
            if colonne["nom"] != nom:
                continue
            if colonne.get("role") == "mesure":
                trouvees.append((table, colonne))
            else:
                autres_roles.append(str(colonne.get("role")))
    if len(trouvees) > 1:
        raise ErreurProjet(
            f"La mesure {_cite(nom)} existe dans plusieurs tables : "
            "définis une métrique pour choisir."
        )
    if not trouvees:
        if autres_roles:
            raise ErreurProjet(
                f"{_cite(nom)} n'est pas une mesure (rôle {autres_roles[0]}) : "
                "choisis une métrique ou une colonne de rôle mesure."
            )
        raise ErreurProjet(
            f"Mesure inconnue : {_cite(nom)}. Donne l'id d'une métrique ou une colonne de mesure."
        )
    table, colonne = trouvees[0]
    if colonne.get("sensible") is True:
        raise ErreurProjet(f"La colonne {_cite(nom)} est sensible : elle ne se décompose pas.")
    # Relecture lot 3 : l'agrégation du contrat (spec 25) décide. `somme` : une somme ;
    # `moyenne` : un ratio `sum(x) / count(x)`, comme une métrique `avg(x)` ; le reste est refusé.
    additivite = colonne.get("additivite")
    agregation = colonne.get("agregation")
    semi = additivite == "semi_additive"
    date_propre = str(colonne.get("non_additive_sur") or "")
    if agregation == "moyenne":
        somme, compte = f"sum({_q(nom)})", f"count({_q(nom)})"
        return _Mesure(
            nom, nom, table, f"{somme} / {compte}", "", "ratio", somme, compte, semi, date_propre
        )
    if agregation != "somme":
        raise ErreurProjet(
            f"La colonne {_cite(nom)} a l'agrégation {_cite(agregation)[2:-2]} au contrat : "
            "seule une somme ou une moyenne se décompose en contributions."
        )
    if additivite == "non_additive":
        raise ErreurProjet(
            f"La colonne {_cite(nom)} est non additive (une moyenne, par exemple) : "
            "elle ne se décompose pas en contributions."
        )
    return _Mesure(nom, nom, table, f"sum({_q(nom)})", "", "somme", "", "", semi, date_propre)


def _colonne_de_date(dossier: Path, mesure: _Mesure) -> str:
    colonnes = _colonnes_du_contrat(dossier, mesure.table)
    noms = {c["nom"] for c in colonnes}
    if mesure.date_propre and mesure.date_propre in noms:
        return mesure.date_propre
    trouvee = next((c["nom"] for c in colonnes if c.get("role") == "date"), None)
    if trouvee is None:
        raise ErreurProjet(
            f"La table {mesure.table} n'a aucune colonne de date : les périodes ne se lisent pas."
        )
    return trouvee


def _dimensions(dossier: Path, mesure: _Mesure, demandees: list[str] | None) -> list[str]:
    colonnes = _colonnes_du_contrat(dossier, mesure.table)
    par_nom = {c["nom"]: c for c in colonnes}
    if demandees is not None:
        choisies: list[str] = []
        for nom in demandees:
            colonne = par_nom.get(nom) if isinstance(nom, str) else None
            if colonne is None:
                raise ErreurProjet(
                    f"Dimension inconnue dans {mesure.table} : {_cite(nom)}. "
                    "Donne le nom d'une colonne de rôle dimension."
                )
            if colonne.get("sensible") is True:
                raise ErreurProjet(f"La dimension {_cite(nom)} est sensible : refusée.")
            if colonne.get("role") != "dimension":
                raise ErreurProjet(
                    f"La colonne {_cite(nom)} n'est pas une dimension (rôle {colonne.get('role')})."
                )
            if nom not in choisies:
                choisies.append(nom)
        if not choisies:
            raise ErreurProjet("Aucune dimension demandée.")
        return choisies
    profil = profils_des_sources(dossier).get(mesure.table) or {}
    distincts: dict[str, int] = {
        c["nom"]: c["distincts"]
        for c in profil.get("colonnes") or []
        if isinstance(c, dict)
        and isinstance(c.get("nom"), str)
        and isinstance(c.get("distincts"), int)
    }
    candidates = [
        (distincts[c["nom"]], c["nom"])
        for c in colonnes
        if c.get("role") == "dimension"
        and c.get("sensible") is not True
        and distincts.get(c["nom"], config.DECOMPOSITION_VALEURS_MAX + 1)
        <= config.DECOMPOSITION_VALEURS_MAX
    ]
    candidates.sort(key=lambda couple: couple[0])  # stable : l'ordre du fichier départage
    noms = [nom for _, nom in candidates[: config.DECOMPOSITION_DIMENSIONS]]
    if not noms:
        raise ErreurProjet(
            f"Aucune dimension utilisable dans {mesure.table} : une colonne de rôle dimension, "
            f"non sensible, de {config.DECOMPOSITION_VALEURS_MAX} valeurs distinctes au plus."
        )
    return noms


# --- Le SQL --------------------------------------------------------------------------------------


def _ou(mesure: _Mesure, predicat: str) -> str:
    morceaux = [f"(\n{mesure.filtre}\n)"] if mesure.filtre else []
    return " WHERE " + " AND ".join([*morceaux, predicat])


def _sql_controle(mesure: _Mesure, pa: str, pb: str) -> str:
    """Lignes de chaque période (filtre compris) et écart global de la mesure."""
    table = _q(mesure.table)
    expression = f"(\n{mesure.expression}\n)"
    wa, wb = _ou(mesure, pa), _ou(mesure, pb)
    return (
        f"SELECT (SELECT count(*) FROM {table}{wa}) AS lignes_a, "
        f"(SELECT count(*) FROM {table}{wb}) AS lignes_b, "
        f"(SELECT {expression} FROM {table}{wb}) - (SELECT {expression} FROM {table}{wa}) "
        "AS ecart"
    )


_PARTIE_FINALE = (
    "CAST({c} AS DOUBLE) * 100.0 / NULLIF(CAST({e} AS DOUBLE), 0)"  # part de l'écart, en %
)


def _sql_dimension(mesure: _Mesure, dimension: str, pa: str, pb: str) -> str:
    table, dim = _q(mesure.table), _q(dimension)
    garde = config.DECOMPOSITION_MODALITES
    rang = (
        "row_number() OVER (ORDER BY abs(contribution) DESC, modalite ASC NULLS LAST) AS rang, "
        "sum(contribution) OVER () AS ecart"
    )
    if mesure.nature == "somme":
        valeur = f"(\n{mesure.expression}\n)"
        periodes = ", ".join(
            f'"Période {lettre}" AS (SELECT {dim} AS modalite, {valeur} AS v '
            f"FROM {table}{_ou(mesure, p)} GROUP BY 1)"
            for lettre, p in (("A", pa), ("B", pb))
        )
        corps = (
            f"{periodes}, "
            '"Modalités" AS (SELECT modalite, coalesce(sum(va), 0) AS va, '
            "coalesce(sum(vb), 0) AS vb FROM ("
            'SELECT modalite, v AS va, NULL AS vb FROM "Période A" UNION ALL '
            'SELECT modalite, NULL, v FROM "Période B") GROUP BY modalite), '
            '"Contributions" AS (SELECT modalite, va, vb, vb - va AS contribution '
            'FROM "Modalités"), '
            f'"Rangs" AS (SELECT modalite, va, vb, contribution, {rang} FROM "Contributions")'
        )
        part = _PARTIE_FINALE.format(c="contribution", e="ecart")
        part_autres = _PARTIE_FINALE.format(c="sum(contribution)", e="max(ecart)")
        premiere = (
            "SELECT 0 AS grp, rang, CAST(modalite AS VARCHAR) AS modalite, va AS valeur_a, "
            f"vb AS valeur_b, contribution, {part} AS part_ecart_pct "
            f'FROM "Rangs" WHERE rang <= {garde}'
        )
        autres = (
            f"SELECT 1, {garde + 1}, 'autres', sum(va), sum(vb), sum(contribution), "
            f'{part_autres} FROM "Rangs" WHERE rang > {garde} HAVING count(*) > 0'
        )
        colonnes = "modalite AS {dim}, valeur_a, valeur_b, contribution, part_ecart_pct"
    else:
        numerateur = f"CAST((\n{mesure.numerateur}\n) AS DOUBLE)"
        denominateur = f"CAST((\n{mesure.denominateur}\n) AS DOUBLE)"
        periodes = ", ".join(
            f'"Période {lettre}" AS (SELECT {dim} AS modalite, {numerateur} AS n, '
            f"{denominateur} AS d FROM {table}{_ou(mesure, p)} GROUP BY 1)"
            for lettre, p in (("A", pa), ("B", pb))
        )
        corps = (
            f"{periodes}, "
            '"Modalités" AS (SELECT modalite, coalesce(sum(na), 0) AS na, '
            "coalesce(sum(da), 0) AS da, coalesce(sum(nb), 0) AS nb, "
            "coalesce(sum(db), 0) AS db FROM ("
            'SELECT modalite, n AS na, d AS da, NULL AS nb, NULL AS db FROM "Période A" '
            'UNION ALL SELECT modalite, NULL, NULL, n, d FROM "Période B") GROUP BY modalite), '
            '"Totaux" AS (SELECT sum(na) AS ta, sum(da) AS tda, sum(nb) AS tb, '
            'sum(db) AS tdb FROM "Modalités"), '
            '"Rapports" AS (SELECT m.modalite, m.na, m.da, m.nb, m.db, '
            "CASE WHEN m.da <> 0 THEN m.na / m.da WHEN m.db <> 0 THEN m.nb / m.db ELSE 0 END "
            "AS ra, "
            "CASE WHEN m.db <> 0 THEN m.nb / m.db WHEN m.da <> 0 THEN m.na / m.da ELSE 0 END "
            "AS rb, "
            "m.da / NULLIF(t.tda, 0) AS pa, m.db / NULLIF(t.tdb, 0) AS pb, "
            "t.ta / NULLIF(t.tda, 0) AS ga, t.tb / NULLIF(t.tdb, 0) AS gb, "
            # Relecture lot 3 : le numérateur d'une modalité sans dénominateur (CA annulé par des
            # avoirs) pèse sur le ratio global sans poids : il va dans son effet de structure.
            # Les contributions somment alors exactement à l'écart (voir la note technique).
            "CASE WHEN m.db = 0 THEN m.nb / NULLIF(t.tdb, 0) ELSE 0 END "
            "- CASE WHEN m.da = 0 THEN m.na / NULLIF(t.tda, 0) ELSE 0 END AS reste "
            'FROM "Modalités" m CROSS JOIN "Totaux" t), '
            '"Effets" AS (SELECT modalite, na, da, nb, db, '
            "(rb - ra) * (pa + pb) / 2 AS niveau, "
            "(pb - pa) * ((ra + rb) / 2 - (ga + gb) / 2) + reste AS structure "
            'FROM "Rapports"), '
            '"Contributions" AS (SELECT modalite, na, da, nb, db, niveau, structure, '
            'niveau + structure AS contribution FROM "Effets"), '
            f'"Rangs" AS (SELECT modalite, na, da, nb, db, niveau, structure, contribution, '
            f'{rang} FROM "Contributions")'
        )
        part = _PARTIE_FINALE.format(c="contribution", e="ecart")
        part_autres = _PARTIE_FINALE.format(c="sum(contribution)", e="max(ecart)")
        premiere = (
            "SELECT 0 AS grp, rang, CAST(modalite AS VARCHAR) AS modalite, "
            "CASE WHEN da <> 0 THEN na / da END AS valeur_a, "
            "CASE WHEN db <> 0 THEN nb / db END AS valeur_b, "
            f"contribution, {part} AS part_ecart_pct, niveau AS effet_niveau, "
            f'structure AS effet_structure FROM "Rangs" WHERE rang <= {garde}'
        )
        autres = (
            f"SELECT 1, {garde + 1}, 'autres', "
            "CASE WHEN sum(da) <> 0 THEN sum(na) / sum(da) END, "
            "CASE WHEN sum(db) <> 0 THEN sum(nb) / sum(db) END, "
            f"sum(contribution), {part_autres}, sum(niveau), sum(structure) "
            f'FROM "Rangs" WHERE rang > {garde} HAVING count(*) > 0'
        )
        colonnes = (
            "modalite AS {dim}, valeur_a, valeur_b, contribution, part_ecart_pct, "
            "effet_niveau, effet_structure"
        )
    colonnes = colonnes.replace("{dim}", dim)
    # Tri sur les colonnes qualifiées de la sous-requête : une dimension nommée `rang` ou `grp`
    # (alias de sortie) ne peut pas les masquer.
    return (
        f'WITH {corps} SELECT {colonnes} FROM ({premiere} UNION ALL {autres}) AS "Lignes" '
        'ORDER BY "Lignes".grp, "Lignes".rang'
    )


# --- Le calcul -----------------------------------------------------------------------------------


def _lire_csv(chemin: Path) -> list[list[str]]:
    with chemin.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def _effacer(dossier: Path, ids: list[str]) -> None:
    for id_ in ids:
        for extension in ("csv", "json"):
            with contextlib.suppress(OSError, ErreurProjet):
                sous(dossier, "analyses", f"{id_}.{extension}").unlink(missing_ok=True)


def _nombre(cellule: str) -> float | None:
    try:
        valeur = float(cellule)
    except ValueError:
        return None
    return valeur if valeur == valeur and abs(valeur) != float("inf") else None


def _ecart(
    racine: Path,
    id_projet: str,
    dossier: Path,
    mesure: _Mesure,
    pa: str,
    pb: str,
    textes: tuple[str, str],
) -> float:
    """Écart global de la mesure, par une requête de contrôle (`interroger`, fichier effacé,
    rien au journal) ; refus d'une période sans ligne. L'id du contrôle est unique par lancement
    (deux tours concurrents) et porte `--`, que `_slug` ne produit jamais : il ne se confond
    avec aucune analyse `pourquoi-<mesure>-<dimension>`."""
    id_controle = f"{PREFIX_CONTROLE}{uuid.uuid4().hex[:16]}"
    resultat = requetes.interroger(
        racine,
        id_projet,
        _sql_controle(mesure, pa, pb),
        id_controle,
        "Contrôle de la décomposition (écart global).",
        journaliser=False,
    )
    try:
        if not resultat.ok:
            raise ErreurProjet(f"Décomposition refusée : {resultat.texte}")
        lignes = _lire_csv(sous(dossier, "analyses", f"{id_controle}.csv"))
    except OSError:
        raise ErreurProjet("Décomposition refusée : le contrôle ne se lit pas.") from None
    finally:
        _effacer(dossier, [id_controle])
    if len(lignes) != 2 or len(lignes[1]) != 3:
        raise ErreurProjet("Décomposition refusée : le contrôle ne se lit pas.")
    for cellule, texte in zip(lignes[1][:2], textes, strict=True):
        if _nombre(cellule) in (None, 0):
            raise ErreurProjet(
                f"Aucune ligne dans la période {_cite(texte)} pour {mesure.id} : "
                "elle est hors des données."
            )
    ecart = _nombre(lignes[1][2])
    if ecart is None:
        raise ErreurProjet(
            f"L'écart de {mesure.id} entre {_cite(textes[0])} et {_cite(textes[1])} n'est pas "
            "défini (un dénominateur est nul ou la mesure est vide)."
        )
    return ecart


PREFIX_CONTROLE = f"{PREFIXE}-controle-"


def decomposer(
    racine: Path,
    id_projet: str,
    mesure: str,
    periode_a: str,
    periode_b: str,
    dimensions: list[str] | None = None,
) -> dict[str, Any]:
    """Écrit une analyse `pourquoi-<mesure>-<dimension>` par dimension et rend
    `{mesure, libelle, periode_a, periode_b, ecart, analyses: [{analyse, dimension}]}`.

    Tout est vérifié avant la première écriture ; un refus lève `ErreurProjet`. La somme des
    contributions de chaque dimension est contrôlée contre l'écart global (à `TOLERANCE` près) :
    un écart de plus est un bug. Un échec en cours de route remet les analyses du lancement
    précédent telles quelles (ou retire celles qui n'existaient pas)."""
    dossier = projet_existant(racine, id_projet)
    periodes = (lire_periode(periode_a), lire_periode(periode_b))
    cible = _mesure(racine, id_projet, dossier, mesure)
    colonne_date = _colonne_de_date(dossier, cible)
    if cible.semi and any(debut != fin for debut, fin in periodes):
        raise ErreurProjet(
            f"La mesure {cible.id} est semi-additive : elle se décompose entre deux dates "
            "isolées, pas entre deux intervalles (un mois est un intervalle)."
        )
    choisies = _dimensions(dossier, cible, dimensions)
    slug_mesure = _slug(cible.id)
    if not slug_mesure:
        raise ErreurProjet(f"La mesure {_cite(cible.id)} n'a pas de nom d'analyse lisible.")
    ids: list[str] = []
    for dimension in choisies:
        id_ = f"{PREFIXE}{slug_mesure}-{_slug(dimension)}"
        if not RE_PROJET.fullmatch(id_) or id_ in ids:
            raise ErreurProjet(
                f"Identifiant d'analyse impossible pour la dimension {_cite(dimension)} "
                f"({id_[:80]}) : trop long, vide ou déjà pris par une autre dimension."
            )
        meta_existante: object = None
        with contextlib.suppress(OSError, ValueError, ErreurProjet):
            meta_existante = lire_json(sous(dossier, "analyses", f"{id_}.json"))
        autre = meta_existante.get("mesure") if isinstance(meta_existante, dict) else None
        if isinstance(autre, str) and autre != cible.id:
            raise ErreurProjet(
                f"L'analyse {id_} existe déjà pour la mesure {autre} : "
                f"{cible.id} donnerait le même identifiant."
            )
        ids.append(id_)
    pa = predicat(colonne_date, periodes[0])
    pb = predicat(colonne_date, periodes[1])
    ecart = _ecart(racine, id_projet, dossier, cible, pa, pb, (periode_a, periode_b))
    # Relecture lot 3 : le jeu précédent est gardé en mémoire (quelques lignes par analyse) ; un
    # échec en cours de route le remet tel quel, un succès le remplace en entier.
    sauvegarde = _sauvegarder(dossier, ids)
    try:
        _ecrire_analyses(
            racine,
            id_projet,
            dossier,
            cible,
            choisies,
            ids,
            (pa, pb),
            (periode_a, periode_b),
            ecart,
        )
    except Exception:
        _restaurer(dossier, ids, sauvegarde)
        raise
    return {
        "mesure": cible.id,
        "libelle": cible.libelle,
        "periode_a": periode_a,
        "periode_b": periode_b,
        "ecart": ecart,
        "analyses": [{"analyse": i, "dimension": d} for i, d in zip(ids, choisies, strict=True)],
    }


def _sauvegarder(dossier: Path, ids: list[str]) -> dict[str, bytes]:
    """Le contenu des analyses `ids` déjà écrites (CSV et méta), par nom de fichier."""
    gardes: dict[str, bytes] = {}
    for id_ in ids:
        for extension in ("csv", "json"):
            nom = f"{id_}.{extension}"
            with contextlib.suppress(OSError, ErreurProjet):
                gardes[nom] = sous(dossier, "analyses", nom).read_bytes()
    return gardes


def _restaurer(dossier: Path, ids: list[str], gardes: dict[str, bytes]) -> None:
    """Remet les analyses `ids` dans l'état de `gardes` : réécrites, ou retirées si absentes."""
    for id_ in ids:
        for extension in ("csv", "json"):
            nom = f"{id_}.{extension}"
            with contextlib.suppress(OSError, ErreurProjet):
                chemin = sous(dossier, "analyses", nom)
                if nom in gardes:
                    chemin.write_bytes(gardes[nom])
                else:
                    chemin.unlink(missing_ok=True)


def _ecrire_analyses(
    racine: Path,
    id_projet: str,
    dossier: Path,
    cible: _Mesure,
    choisies: list[str],
    ids: list[str],
    predicats: tuple[str, str],
    textes: tuple[str, str],
    ecart: float,
) -> None:
    """Une analyse par dimension, contrôlée contre l'écart ; un refus lève `ErreurProjet` (le
    jeu précédent est remis par `decomposer`)."""
    pa, pb = predicats
    periode_a, periode_b = textes
    for rang, (dimension, id_) in enumerate(zip(choisies, ids, strict=True)):
        description = (
            f"Décomposition de {_cite(cible.libelle)[2:-2]} entre {periode_a} et {periode_b}, "
            f"par {_cite(dimension)[2:-2]}."
        )
        resultat = requetes.interroger(
            racine, id_projet, _sql_dimension(cible, dimension, pa, pb), id_, description
        )
        if not resultat.ok:
            raise ErreurProjet(f"Décomposition refusée : {resultat.texte}")
        try:
            lignes = _lire_csv(sous(dossier, "analyses", f"{id_}.csv"))[1:]
            total = sum(_nombre(ligne[3]) or 0.0 for ligne in lignes)
            if abs(total - ecart) > max(TOLERANCE, 1e-9 * abs(ecart)):
                raise ErreurProjet(
                    f"Contrôle de la décomposition échoué pour {id_} : les contributions "
                    f"somment à {total:g} pour un écart de {ecart:g}."
                )
            chemin = sous(dossier, "analyses", f"{id_}.json")
            meta = lire_json(chemin)
            meta.update(
                {
                    "origine": ORIGINE,
                    "mesure": cible.id,
                    "periode_a": periode_a,
                    "periode_b": periode_b,
                    "dimension": dimension,
                    "rang": rang,
                }
            )
            ecrire_json(chemin, meta)
        except (OSError, ValueError, IndexError):
            raise ErreurProjet("Décomposition refusée : une analyse ne se relit pas.") from None


# --- Lire la demande -----------------------------------------------------------------------------


def _mesures_connues(racine: Path, id_projet: str) -> list[tuple[str, list[str]]]:
    """`(nom à passer à decomposer, formes qui le désignent)` : métriques valides, puis colonnes
    de rôle mesure."""
    connues: list[tuple[str, list[str]]] = []
    with contextlib.suppress(ErreurProjet, OSError, ValueError, KeyError):
        dossier = projet_existant(racine, id_projet)
        archivees = sources_archivees(dossier)  # spec 71 : ni proposées ni nommées
        for m in metriques.lire(racine, id_projet):
            if m["etat"] == "valide" and m.get("table") not in archivees:
                noms = [m["id"], m["libelle"], *(m.get("synonymes") or [])]
                connues.append((m["id"], [valeurs.forme(n) for n in noms if n]))
        for table in profils_des_sources(dossier):
            if table in archivees:
                continue
            for c in _colonnes_du_contrat(dossier, table):
                if c.get("role") == "mesure":
                    connues.append((c["nom"], [valeurs.forme(c["nom"])]))
    return connues


def _reponse(raison: str, exemple: str) -> str:
    return (
        f"{raison}\nForme attendue : /pourquoi <mesure> entre <période> et <période>. "
        f"Exemple : /pourquoi {exemple} entre février et mars 2026."
    )


def reponse_de_refus(racine: Path, id_projet: str, message: str) -> str:
    """Réponse fixe d'un refus de `decomposer` : la raison, puis la forme attendue."""
    connues = _mesures_connues(racine, id_projet)
    return _reponse(f"Décomposition impossible : {message}", connues[0][0] if connues else "ca")


def _lire_texte_periode(texte: str) -> tuple[int | None, int | None, str | None]:
    """`(année, mois, forme ISO)` d'un morceau de demande : une forme ISO (gardée telle quelle),
    `<mois> <année>`, `<mois>` ou `<année>`. `ValueError` si illisible."""
    brut = texte.strip()
    if RE_PERIODE.match(brut) or ".." in brut:
        lire_periode(brut)  # ErreurProjet : forme ISO invalide
        return int(brut[:4]), None, brut
    mots = valeurs.forme(brut).split()
    if len(mots) == 1 and mots[0] in MOIS:
        return None, MOIS.index(mots[0]) + 1, None
    if len(mots) == 2 and mots[0] in MOIS and re.fullmatch(r"[0-9]{4}", mots[1]):
        return int(mots[1]), MOIS.index(mots[0]) + 1, None
    raise ValueError(texte)


def lire_demande(racine: Path, id_projet: str, texte: str) -> dict[str, str] | str:
    """`/pourquoi <mesure> entre <période> et <période>` (`texte` : ce qui suit `/pourquoi`) lu
    en `{mesure, periode_a, periode_b}` (périodes en `AAAA-MM` ou forme ISO), ou la réponse fixe
    qui dit ce qui manque, avec un exemple. Rien n'est calculé ni écrit."""
    connues = _mesures_connues(racine, id_projet)
    exemple = connues[0][0] if connues else "ca"
    texte = " ".join(texte.split())
    if not texte:
        return _reponse("Précise la mesure et deux périodes.", exemple)
    manque_periodes = _reponse(
        "Il me faut deux périodes lisibles, avec l'année : une année (2026), un mois (2026-03 ou "
        "mars 2026), un jour ou un intervalle (2026-02-01..2026-02-28).",
        exemple,
    )
    entre = RE_ENTRE.search(texte)
    if entre is None:
        return manque_periodes
    nom, reste = texte[: entre.start()].strip(), texte[entre.end() :].strip()
    morceaux = RE_ET.split(reste)
    if len(morceaux) != 2:
        return manque_periodes
    try:
        lues = [_lire_texte_periode(m) for m in morceaux]
    except (ValueError, ErreurProjet):
        return manque_periodes
    periodes: list[str] = []
    for i, (annee, mois, iso) in enumerate(lues):
        if iso is not None:
            periodes.append(iso)
            continue
        autre_annee, autre_mois, _ = lues[1 - i]
        if annee is None and autre_annee is not None:
            # « décembre et janvier 2026 » : l'année donnée est celle du second mois ; un premier
            # mois qui le suit est de l'année précédente. Une année tapée n'est jamais changée.
            recule = i == 0 and autre_mois is not None and mois is not None and mois > autre_mois
            annee = autre_annee - 1 if recule else autre_annee
        if annee is None or mois is None:
            return manque_periodes
        periodes.append(f"{annee:04d}-{mois:02d}")
    if not nom:
        return _reponse("Précise la mesure.", exemple)
    forme = valeurs.forme(nom)
    trouvee = next((n for n, formes in connues if forme in formes), None)
    if trouvee is None:
        liste = ", ".join(dict.fromkeys(n for n, _ in connues[:6])) or "aucune"
        return _reponse(
            f"Je ne reconnais pas la mesure {_cite(nom)}. Mesures lues : {liste}.", exemple
        )
    return {"mesure": trouvee, "periode_a": periodes[0], "periode_b": periodes[1]}


# --- Pour la queue du tour -----------------------------------------------------------------------

TOP = 3


def resume(racine: Path, id_projet: str, demande: str) -> dict[str, Any] | None:
    """Ce que la queue du tour montre d'une décomposition déjà calculée pour `demande` (le
    message `/pourquoi ...` du tour) : `{libelle, periode_a, periode_b, dimensions: [{analyse,
    dimension, tops: [(modalité, contribution)]}]}`, lu par `requetes.lire_analyse` (cellules
    masquées par les règles de l'aperçu). `None` sans `/pourquoi` lisible, sans skill intégré
    actif ou sans analyse correspondante. Ne lit que des fichiers : rien n'est calculé."""
    try:
        trouve = skills.appel(demande)
        if trouve is None or trouve[0] != NOM:
            return None
        fiche = skills.lire(racine, id_projet, NOM)
        if not fiche["actif"] or fiche["origine"] != "integre":
            return None
        lue = lire_demande(racine, id_projet, trouve[1])
        if isinstance(lue, str):
            return None
        dossier = projet_existant(racine, id_projet)
        analyses = sous(dossier, "analyses")
        trouvees: list[tuple[int, str, str]] = []
        for chemin in sorted(analyses.glob(f"{PREFIXE}{_slug(lue['mesure'])}-*.json")):
            meta = lire_json(chemin)
            if (
                isinstance(meta, dict)
                and meta.get("origine") == ORIGINE
                and meta.get("mesure") == lue["mesure"]
                and meta.get("periode_a") == lue["periode_a"]
                and meta.get("periode_b") == lue["periode_b"]
                and isinstance(meta.get("dimension"), str)
            ):
                rang = meta.get("rang")
                trouvees.append(
                    (rang if isinstance(rang, int) else 99, chemin.stem, meta["dimension"])
                )
        if not trouvees:
            return None
        dimensions: list[dict[str, Any]] = []
        for _, analyse, dimension in sorted(trouvees):
            rendue = requetes.lire_analyse(racine, id_projet, analyse)
            tops = [(ligne[0], ligne[3]) for ligne in rendue["lignes"][:TOP] if len(ligne) > 3]
            dimensions.append({"analyse": analyse, "dimension": dimension, "tops": tops})
        libelle = next(
            (m["libelle"] for m in metriques.lire(racine, id_projet) if m["id"] == lue["mesure"]),
            lue["mesure"],
        )
        return {
            "libelle": libelle,
            "periode_a": lue["periode_a"],
            "periode_b": lue["periode_b"],
            "dimensions": dimensions,
        }
    except (ErreurProjet, OSError, ValueError, KeyError):
        return None
