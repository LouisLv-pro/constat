"""Relations entre les sources d'un projet (spec 08).

`relations.json`, au niveau du projet : une liste de `{ de, vers, cardinalite, statut }`, où
`de` et `vers` valent `table.colonne`. Le fichier n'existe que s'il y a au moins une relation.
Le code propose à chaque dépôt ; l'utilisateur confirme ou écarte. Aucun modèle ici.
"""

import re
from pathlib import Path

import duckdb

from constat import config
from constat.contrats import normaliser
from constat.projets import (
    ErreurProjet,
    ecrire_json,
    lire_json,
    profils_des_sources,
    projet_existant,
    sous,
)

CARDINALITES = ("n-1", "1-1")
STATUTS = ("proposee", "confirmee", "ecartee")
CHAMPS = ("de", "vers", "cardinalite", "statut")
# Clé étrangère vers la clé d'une table nommée `<x>` ou `<x>s` : motif du nom de départ, puis
# nom de la colonne d'arrivée.
MOTIFS_CLE = (
    (re.compile(r"(.+)_id"), "id"),
    (re.compile(r"id_(.+)"), "id"),
    (re.compile(r"code_(.+)"), "code"),
)


def _fichier(dossier: Path) -> Path:
    return sous(dossier, "relations.json")


def _lire(dossier: Path) -> list[dict]:
    chemin = _fichier(dossier)
    if not chemin.is_file():
        return []
    try:
        donnees = lire_json(chemin)
    except (OSError, ValueError):
        return []
    if not isinstance(donnees, list):
        return []
    return [
        {k: r[k] for k in CHAMPS}
        for r in donnees
        if isinstance(r, dict) and all(isinstance(r.get(k), str) for k in CHAMPS)
    ]


def _ecrire(dossier: Path, liste: list[dict]) -> None:
    """Écrit la liste, ou retire le fichier quand elle est vide."""
    if liste:
        ecrire_json(_fichier(dossier), liste)
    else:
        _fichier(dossier).unlink(missing_ok=True)


def lire_relations(racine: Path, id_projet: str) -> list[dict]:
    return _lire(projet_existant(racine, id_projet))


def _colonnes(profils: dict[str, dict]) -> dict[str, dict[str, dict]]:
    """`{table: {colonne: profil de la colonne}}`."""
    return {
        table: {
            c["nom"]: c
            for c in profil.get("colonnes") or []
            if isinstance(c, dict) and isinstance(c.get("nom"), str)
        }
        for table, profil in profils.items()
    }


def _existe(reference: object, colonnes: dict[str, dict[str, dict]]) -> bool:
    if not isinstance(reference, str) or "." not in reference:
        return False
    table, colonne = reference.split(".", 1)  # une table n'a jamais de point, une colonne si
    return table in colonnes and colonne in colonnes[table]


def definir_relations(racine: Path, id_projet: str, relations: list[dict]) -> list[dict]:
    """Remplace les relations du projet ; rend la liste enregistrée. Une colonne inconnue, une
    cardinalité ou un statut inconnus sont refusés, et rien n'est écrit."""
    dossier = projet_existant(racine, id_projet)
    if not isinstance(relations, list):
        raise ErreurProjet("Les relations doivent être une liste.")
    colonnes = _colonnes(profils_des_sources(dossier))
    liste: list[dict] = []
    vues: set[tuple[str, str]] = set()
    for relation in relations:
        if not isinstance(relation, dict):
            raise ErreurProjet("Chaque relation doit être un objet.")
        de, vers = relation.get("de"), relation.get("vers")
        for reference in (de, vers):
            if not _existe(reference, colonnes):
                raise ErreurProjet(
                    f"Colonne inconnue : {reference!r} (attendu : table.colonne d'une source)."
                )
        if relation.get("cardinalite") not in CARDINALITES:
            raise ErreurProjet(
                f"Cardinalité inconnue : {relation.get('cardinalite')!r}. "
                f"Valeurs : {', '.join(CARDINALITES)}."
            )
        if relation.get("statut") not in STATUTS:
            raise ErreurProjet(
                f"Statut inconnu : {relation.get('statut')!r}. Valeurs : {', '.join(STATUTS)}."
            )
        cle = (str(de), str(vers))
        if de == vers or cle in vues:
            raise ErreurProjet(f"Relation invalide ou en double : {de} → {vers}.")
        vues.add(cle)
        liste.append({k: relation[k] for k in CHAMPS})
    _ecrire(dossier, liste)
    return liste


# --- Proposition au dépôt -----------------------------------------------------------------------


def _noms_correspondent(depart: str, table_arrivee: str, arrivee: str) -> bool:
    a, b = normaliser(depart), normaliser(arrivee)
    if a == b:
        return True
    for motif, cle in MOTIFS_CLE:
        trouve = motif.fullmatch(a)
        if b == cle and trouve and table_arrivee in (trouve.group(1), trouve.group(1) + "s"):
            return True
    return False


def _guillemets(nom: str) -> str:
    return '"' + nom.replace('"', '""') + '"'


def _inclusion(
    con: duckdb.DuckDBPyConnection, csv_a: Path, colonne_a: str, csv_b: Path, colonne_b: str
) -> float | None:
    """Part des valeurs distinctes de A présentes dans B, ou `None` si A est vide ou illisible."""
    a, b = _guillemets(colonne_a), _guillemets(colonne_b)
    try:
        ligne = con.execute(
            # Spec 22 : types décidés sur tout le fichier, comme au profil et à la requête.
            f"WITH a AS (SELECT DISTINCT {a} AS v FROM read_csv(?, header=true, sample_size=-1) "
            f"WHERE {a} IS NOT NULL), "
            f"b AS (SELECT DISTINCT {b} AS v FROM read_csv(?, header=true, sample_size=-1)) "
            "SELECT count(*), count(*) FILTER (WHERE v IN (SELECT v FROM b)) FROM a",
            [str(csv_a), str(csv_b)],
        ).fetchone()
    except duckdb.Error:
        return None
    if not ligne or not ligne[0]:
        return None
    return ligne[1] / ligne[0]


def _candidats(dossier: Path, profils: dict[str, dict]) -> list[dict]:
    colonnes = _colonnes(profils)
    seuil = config.SEUIL_INCLUSION_RELATION
    candidats: list[dict] = []
    con = duckdb.connect(":memory:")
    try:
        for table_a, profil_a in profils.items():
            for table_b, profil_b in profils.items():
                if table_a == table_b:
                    continue
                lignes_a, lignes_b = profil_a.get("lignes"), profil_b.get("lignes")
                for nom_a, col_a in colonnes[table_a].items():
                    for nom_b, col_b in colonnes[table_b].items():
                        if col_a.get("type") != col_b.get("type"):
                            continue
                        if not _noms_correspondent(nom_a, table_b, nom_b):
                            continue
                        # B sans doublon ni manquant.
                        if col_b.get("manquants") or col_b.get("distincts") != lignes_b:
                            continue
                        part = _inclusion(
                            con,
                            sous(dossier, "sources", f"{table_a}.csv"),
                            nom_a,
                            sous(dossier, "sources", f"{table_b}.csv"),
                            nom_b,
                        )
                        if part is None or part < seuil:
                            continue
                        renseignees = (lignes_a or 0) - (col_a.get("manquants") or 0)
                        un_un = col_a.get("distincts") == renseignees
                        de, vers = f"{table_a}.{nom_a}", f"{table_b}.{nom_b}"
                        # Une relation 1-1 n'est proposée que dans un sens.
                        if un_un and any(c["de"] == vers and c["vers"] == de for c in candidats):
                            continue
                        candidats.append(
                            {
                                "de": de,
                                "vers": vers,
                                "cardinalite": "1-1" if un_un else "n-1",
                                "statut": "proposee",
                            }
                        )
    finally:
        con.close()
    return candidats


def actualiser(dossier: Path) -> list[dict]:
    """Au dépôt : retire les relations dont une colonne a disparu, garde celles que
    l'utilisateur a confirmées ou écartées, et remplace les proposées par les candidates du
    moment. Rend la liste enregistrée."""
    profils = profils_des_sources(dossier)
    colonnes = _colonnes(profils)
    gardees = [
        r
        for r in _lire(dossier)
        if r["statut"] != "proposee" and _existe(r["de"], colonnes) and _existe(r["vers"], colonnes)
    ]
    connues = {(r["de"], r["vers"]) for r in gardees}
    nouvelles = [c for c in _candidats(dossier, profils) if (c["de"], c["vers"]) not in connues]
    liste = gardees + nouvelles
    _ecrire(dossier, liste)
    return liste


def proposer(racine: Path, id_projet: str) -> list[dict]:
    """Calcule les relations proposées entre les sources du projet, les fusionne avec celles
    déjà décidées et enregistre le tout (voir `actualiser`)."""
    return actualiser(projet_existant(racine, id_projet))
