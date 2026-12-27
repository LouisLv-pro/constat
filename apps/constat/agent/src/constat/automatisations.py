"""Automatisations (spec 14, décision 0006) : un support rejoué sans modèle sur une source
redéposée de même forme.

`automatisations/<id>.json` recopie la recette `rejeu.json` d'une version publiée. `rejouer`
contrôle la forme des sources, relance les requêtes sous leur id, contrôle les textes, puis
publie une nouvelle version du même support par `supports.recomposer`.
"""

import contextlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from constat import certifiees, journal, qualite, requetes, supports
from constat.projets import (
    LIGNES_ILLISIBLES,
    RE_PROJET,
    ErreurProjet,
    ecrire_json,
    id_depuis_nom,
    lignes_illisibles,
    lire_json,
    profils_des_sources,
    projet_existant,
    sous,
    versions_support,
)

DOSSIER = "automatisations"
SUPPORT_SUPPRIME = "Le support de cette automatisation a été supprimé."


def _fichier(dossier: Path, id_automatisation: str) -> Path:
    if not isinstance(id_automatisation, str) or not RE_PROJET.fullmatch(id_automatisation):
        raise ErreurProjet(f"Identifiant d'automatisation invalide : {id_automatisation!r}.")
    return sous(dossier, DOSSIER, f"{id_automatisation}.json")


def _resume(dossier: Path, automatisation: dict[str, Any]) -> dict[str, Any]:
    """Ce que liste `ouvrir_projet` : id, titre, support, sources attendues, dernière exécution.
    Spec 47, `sources_plus_recentes` : une source attendue a été redéposée (empreinte) depuis la
    dernière version du support ; `False` quand on ne sait pas."""
    support = automatisation.get("support")
    sources = automatisation.get("sources")
    return {
        "id": automatisation.get("id"),
        "titre": automatisation.get("titre"),
        "support": support,
        "sources": sources,
        "derniere_execution": automatisation.get("derniere_execution"),
        "sources_plus_recentes": isinstance(support, str)
        and isinstance(sources, dict)
        and supports.donnees_plus_recentes(dossier, support, list(sources)),
    }


def creer(
    racine: Path,
    projet: str,
    support: str,
    version: int | None = None,
    titre: str | None = None,
) -> dict[str, Any]:
    """Sauvegarde la recette d'une version (la dernière si `version` est absente). Le titre
    (celui du support par défaut) donne l'id ; une automatisation de même id est remplacée."""
    dossier = projet_existant(racine, projet)
    if not isinstance(support, str) or not RE_PROJET.fullmatch(support):
        raise ErreurProjet(f"Identifiant de support invalide : {support!r}.")
    if version is None:
        dossier_support = sous(dossier, "supports", support)
        versions = versions_support(dossier_support) if dossier_support.is_dir() else {}
        if not versions:
            raise ErreurProjet(f"Support inconnu : {support}.")
        version = max(versions)
    _, rejeu = supports.lire_rejeu(racine, projet, support, version)
    demande = rejeu.get("demande")
    if titre is None and isinstance(demande, dict):
        titre = demande.get("titre")
    titre = titre.strip() if isinstance(titre, str) else ""
    id_automatisation = id_depuis_nom(titre)
    if not RE_PROJET.fullmatch(id_automatisation):
        raise ErreurProjet("Le titre doit contenir au moins une lettre ou un chiffre.")
    automatisation = {
        "id": id_automatisation,
        "titre": titre,
        "support": support,
        "creee_le": datetime.now(UTC).isoformat(),
        "derniere_execution": None,
        "demande": demande,
        "requetes": rejeu.get("requetes") or [],
        "sources": rejeu.get("sources") or {},
        "textes_saisis": rejeu.get("textes_saisis") or [],
        # Spec 55 : la composition de chaque graphique et son origine, reprises au rejeu.
        "compositions": rejeu.get("compositions") or {},
        "origines": rejeu.get("origines") or {},
        # Spec 78 : gabarits et origines des diapositives, repris au rejeu.
        "gabarits": rejeu.get("gabarits") or {},
        "origines_gabarits": rejeu.get("origines_gabarits") or {},
        # Spec 89 : mesures et mises en avant choisies par l'utilisateur, reprises au rejeu.
        "mesures": {
            c: m
            for c, m in supports._mesures_par_chemin(rejeu.get("mesures")).items()
            if c in supports.mesures_choisies(rejeu.get("origines_mesures"))
        },
        "origines_mesures": rejeu.get("origines_mesures") or {},
        "mises_en_avant": rejeu.get("mises_en_avant") or {},
        # Spec 101 : les analyses rattachées aux textes, rejouées avec les autres.
        "preuves_rattachees": rejeu.get("preuves_rattachees") or {},
    }
    ecrire_json(_fichier(dossier, id_automatisation), automatisation)
    return _resume(dossier, automatisation)


def lister(racine: Path, projet: str) -> list[dict[str, Any]]:
    """Les automatisations du projet, par id (fichiers illisibles ignorés)."""
    dossier = projet_existant(racine, projet)
    parent = sous(dossier, DOSSIER)
    if not parent.is_dir():
        return []
    liste = []
    for fichier in sorted(parent.glob("*.json")):
        if not RE_PROJET.fullmatch(fichier.stem):
            continue
        try:
            automatisation = lire_json(fichier)
        except (OSError, ValueError):
            continue
        if isinstance(automatisation, dict):
            liste.append(_resume(dossier, automatisation))
    return liste


def supprimer(racine: Path, projet: str, automatisation: str) -> None:
    fichier = _fichier(projet_existant(racine, projet), automatisation)
    if not fichier.is_file():
        raise ErreurProjet(f"Automatisation inconnue : {automatisation}.")
    fichier.unlink()


def _ecarts(attendues: Any, profils: dict[str, dict]) -> list[str]:
    """Écarts de forme : table absente, colonne absente ou de type changé (colonne en plus
    tolérée)."""
    ecarts: list[str] = []
    for table, colonnes in (attendues or {}).items():
        profil = profils.get(table)
        if profil is None:
            ecarts.append(f"{table} : table absente")
            continue
        types = {
            c.get("nom"): c.get("type") for c in profil.get("colonnes") or [] if isinstance(c, dict)
        }
        for colonne in colonnes:
            nom, attendu = colonne.get("nom"), colonne.get("type")
            if nom not in types:
                ecarts.append(f"{table} : colonne `{nom}` absente")
            elif types[nom] != attendu:
                ecarts.append(f"{table} : `{nom}` est {types[nom]}, attendu {attendu}")
    return ecarts


def _remettre_certifiees(
    racine: Path, projet: str, recette: dict[str, Any], reecrites: int | None = None
) -> None:
    """Spec 30 : le rejeu exécute le SQL de sa recette, même sous un `id` certifié avec un autre
    SQL. Ensuite, les requêtes certifiées dont l'analyse vient d'être réécrite sont relancées :
    le résultat certifié reprend sa place. Jamais un échec du rejeu. `reecrites` : le nombre de
    requêtes de la recette exécutées avec succès (un rejeu arrêté en route) ; `None` : toutes."""
    executees = (recette.get("requetes") or [])[:reecrites]
    ids = {r.get("id") for r in executees if isinstance(r, dict)}
    with contextlib.suppress(OSError, ErreurProjet):
        certifiees.relancer(racine, projet, ids={i for i in ids if isinstance(i, str)})


def rejouer(
    racine: Path,
    projet: str,
    automatisation: str,
    corrections: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Rejoue l'automatisation : `{etat: "publie", fiche}`, `{etat: "forme_changee", ecarts}`,
    `{etat: "requete_en_echec", analyse, message}`, `{etat: "textes_a_revoir", textes}` (spec
    29 : chaque texte peut porter `proposition` ; spec 31 : `raison: "sens"` et `constat` pour un
    sens qui ne tient plus, sans `nombres`) ou
    `{etat: "qualite_en_echec", table, tests}` (spec 27 : un test bloquant échoue).

    Une correction refusée lève `ErreurProjet` avant tout calcul. Seul un rejeu publié met à
    jour `derniere_execution`. Spec 32 : en dernier, l'événement `rejeu` du journal (l'id de
    l'automatisation et le code de l'état) ; un refus levé n'en écrit pas. Un rejeu publié avec
    des corrections note d'abord `texte_reecrit` (les chemins, jamais les textes)."""
    suivi: dict[str, Any] = {}
    resultat = _rejouer(racine, projet, automatisation, corrections, suivi)
    with contextlib.suppress(Exception):  # un journal en échec ne change pas le rejeu
        dossier = projet_existant(racine, projet)
        fiche = resultat.get("fiche")
        if resultat.get("etat") == "publie" and suivi.get("chemins") and isinstance(fiche, dict):
            reecrits = {
                "support": fiche.get("support"),
                "version": fiche.get("version"),
                "chemins": suivi["chemins"],
            }
            journal.noter(dossier, "texte_reecrit", reecrits)
        details = {"automatisation": automatisation, "etat": resultat.get("etat")}
        if suivi.get("ombre"):
            details["ombre"] = suivi["ombre"]
        journal.noter(dossier, "rejeu", details)
    return resultat


def _rejouer(
    racine: Path,
    projet: str,
    automatisation: str,
    corrections: dict[str, str] | None,
    suivi: dict[str, Any],
) -> dict[str, Any]:
    """`suivi` (spec 32) reçoit les chemins des corrections appliquées."""
    dossier = projet_existant(racine, projet)
    fichier = _fichier(dossier, automatisation)
    if not fichier.is_file():
        raise ErreurProjet(f"Automatisation inconnue : {automatisation}.")
    recette = lire_json(fichier)
    # Spec 70 : un support supprimé (parti en corbeille) n'est pas recréé par le rejeu de son
    # automatisation. Refus avant tout calcul : rien n'est publié.
    support = recette.get("support") if isinstance(recette, dict) else None
    if (
        not isinstance(support, str)
        or not RE_PROJET.fullmatch(support)
        or not sous(dossier, "supports", support).is_dir()
    ):
        raise ErreurProjet(SUPPORT_SUPPRIME)
    if corrections is None:
        corrections = {}
    if not isinstance(corrections, dict):
        raise ErreurProjet("Corrections invalides : `{chemin: texte}` attendu.")
    en_place = supports.DemandeSupport.model_validate(
        supports.sans_intention(recette.get("demande"))
    )
    # Une correction égale au texte en place est ignorée : le texte reste celui du modèle.
    corrections = supports.textes_changes(en_place, corrections)
    demande = supports.remplacer_textes(en_place, corrections)
    suivi["chemins"] = list(corrections)

    # Spec 71 : une requête de la recette qui lit une source archivée arrête le rejeu avant
    # tout calcul (aucune analyse réécrite, rien de publié), avec le refus de `interroger`.
    for requete in recette.get("requetes") or []:
        if lignes_illisibles(dossier):
            message = f"Refusé : {LIGNES_ILLISIBLES}"
            return {"etat": "requete_en_echec", "analyse": requete.get("id"), "message": message}
        lues = requetes.tables_lues(requete.get("sql"))
        archivees = requetes.archivees_lues(dossier, None if lues is None else set(lues))
        if archivees:
            message = requetes.refus_archivee(archivees[0])
            return {"etat": "requete_en_echec", "analyse": requete.get("id"), "message": message}

    ecarts = _ecarts(recette.get("sources"), profils_des_sources(dossier))
    if ecarts:
        return {"etat": "forme_changee", "ecarts": ecarts}

    # Spec 27 : un test bloquant en échec, au dernier contrôle d'une source attendue, arrête le
    # rejeu avant tout calcul. Sans contrôle enregistré, rien ne s'arrête.
    bloque = qualite.tests_bloquants_du_projet(dossier, list(recette.get("sources") or {}))
    if bloque is not None:
        return {"etat": "qualite_en_echec", "table": bloque[0], "tests": bloque[1]}

    for rang, requete in enumerate(recette.get("requetes") or []):
        resultat = requetes.interroger(
            racine, projet, requete["sql"], requete["id"], requete.get("description") or ""
        )
        if not resultat.ok:
            # Seules les requêtes d'avant ont réécrit leur analyse (un refus n'écrit rien).
            _remettre_certifiees(racine, projet, recette, reecrites=rang)
            return {"etat": "requete_en_echec", "analyse": requete["id"], "message": resultat.texte}

    saisis = [*(recette.get("textes_saisis") or []), *corrections]
    try:
        fiche = supports.recomposer(
            racine,
            projet,
            recette["support"],
            demande,
            saisis,
            "rejeu",
            requetes=recette.get("requetes") or [],
            sources=recette.get("sources") or {},
            automatisation=automatisation,
            compositions=recette.get("compositions"),
            origines=recette.get("origines"),
            gabarits=recette.get("gabarits"),
            origines_gabarits=recette.get("origines_gabarits"),
            suivi=suivi,
            mesures=recette.get("mesures"),
            origines_mesures=recette.get("origines_mesures"),
            mises_en_avant=recette.get("mises_en_avant"),
            rattaches=supports.contenus_rattaches(sous(dossier, "analyses"), recette),
        )
    except supports.TextesARevoir as a_revoir:
        # Spec 29 : une proposition par texte quand la spec le permet, lue sur les analyses que le
        # rejeu vient de calculer (avant que la spec 30 remette les certifiées) ; rien n'est
        # appliqué.
        textes = supports.propositions(
            racine, projet, recette["support"], recette.get("demande"), a_revoir.textes
        )
        _remettre_certifiees(racine, projet, recette)
        return {"etat": "textes_a_revoir", "textes": textes}

    # Les corrections publiées restent dans l'automatisation : demande et chemins saisis repris
    # de la version publiée, pour que le rejeu suivant ne s'arrête pas sur les mêmes textes.
    _, publie = supports.lire_rejeu(racine, projet, recette["support"], fiche["version"])
    recette["demande"] = publie.get("demande")
    recette["textes_saisis"] = publie.get("textes_saisis") or []
    recette["compositions"] = publie.get("compositions") or {}
    recette["origines"] = publie.get("origines") or {}
    recette["preuves_rattachees"] = publie.get("preuves_rattachees") or {}
    recette["derniere_execution"] = datetime.now(UTC).isoformat()
    ecrire_json(fichier, recette)
    _remettre_certifiees(racine, projet, recette)
    reponse: dict[str, Any] = {"etat": "publie", "fiche": fiche}
    if suivi.get("texte"):
        reponse["message"] = suivi["texte"]
    return reponse
