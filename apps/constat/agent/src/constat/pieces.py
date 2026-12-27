"""Pièces jointes d'un message (spec 91) : des références à ce qui est entré dans le projet,
jamais le contenu d'un fichier. Elles suivent le message dans `additional_kwargs["pieces"]`."""

from pathlib import Path

from langchain_core.messages import BaseMessage

from constat import config, connaissances, contrats, projets

POINTS_A_PRECISER = 6


def lire(message: BaseMessage) -> list[dict]:
    """Les références `{nature, id, nom}` bien formées du message, sans doublon,
    `MAX_PIECES_PAR_MESSAGE` au plus. La forme seule est vérifiée ; elles viennent du client."""
    brutes = message.additional_kwargs.get("pieces")
    if not isinstance(brutes, list):
        return []
    lues: dict[tuple[str, str], dict] = {}
    for brute in brutes:
        if not isinstance(brute, dict):
            continue
        nature, id_, nom = brute.get("nature"), brute.get("id"), brute.get("nom")
        if not (isinstance(nature, str) and isinstance(id_, str) and isinstance(nom, str) and nom):
            continue
        forme = {"source": projets.RE_TABLE, "document": connaissances.RE_ID}.get(nature)
        if forme is None or not forme.fullmatch(id_):
            continue
        lues.setdefault((nature, id_), {"nature": nature, "id": id_, "nom": nom})
    return list(lues.values())[: config.MAX_PIECES_PAR_MESSAGE]


def a_preciser(racine: Path, projet: str, table: str) -> list[str]:
    """Ce qui manque au contrat d'une source, dans l'ordre : grain, clé, unités des mesures,
    rôles à confirmer (colonnes `nombre` : sur un fichier neuf, tous les rôles viennent d'une
    règle, sûre pour un texte ou une date), descriptions ; `POINTS_A_PRECISER` au plus."""
    contrat = contrats.lire_contrat(racine, projet, table)
    profil = projets.profils_des_sources(projets.projet_existant(racine, projet)).get(table, {})
    colonnes = contrat["colonnes"]
    nombres = {c["nom"] for c in profil.get("colonnes") or [] if c.get("type") == "nombre"}
    points: list[str] = []
    if not str(contrat.get("grain") or "").strip():
        points.append("grain absent (ce que représente une ligne)")
    if profil.get("cle_unique") is False:
        points.append(f"clé non unique : {', '.join(contrat.get('cle') or [])}")
    points += [
        f"mesure sans unité : {c['nom']}"
        for c in colonnes
        if c.get("role") == "mesure" and not str(c.get("unite") or "").strip()
    ]
    points += [
        f"rôle à confirmer : {c['nom']} ({c.get('role')})"
        for c in colonnes
        if c["nom"] in nombres and (c.get("origines") or {}).get("role") != "utilisateur"
    ]
    points += [
        f"colonne sans description : {c['nom']}"
        for c in colonnes
        if not str(c.get("description") or "").strip()
    ]
    return points[:POINTS_A_PRECISER]


def prevoir_depot(racine: Path, projet: str, nom_fichier: str, feuille: str | None = None) -> dict:
    """Où irait ce fichier au dépôt, sans rien écrire : `{destination, table, remplace}`.
    `feuille` : celle choisie dans un classeur `.xlsx`, qui entre dans le nom de la table."""
    dossier = projets.projet_existant(racine, projet)
    nom = Path(str(nom_fichier).replace("\\", "/")).name
    extension = Path(nom).suffix.lower()
    refus = {"destination": "refuse", "table": None, "remplace": False}
    if extension in projets.EXTENSIONS_TEXTE | projets.EXTENSIONS_CONVERTIES:
        try:
            choisie = feuille if extension == ".xlsx" and isinstance(feuille, str) else None
            table = projets.nom_de_table(nom, choisie)
        except projets.ErreurProjet:
            return refus
        remplace = (dossier / "sources" / f"{table}.profil.json").is_file()
        return {"destination": "source", "table": table, "remplace": remplace}
    if extension.lstrip(".") in connaissances.FORMATS:
        return {"destination": "document", "table": None, "remplace": False}
    return refus
