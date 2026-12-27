"""Graphe `projet` : une façade sans modèle des fonctions de `projets.py` (décision 0002).

Un seul nœud aiguille l'action reçue vers la fonction correspondante. Aucune logique métier ici :
elle est dans `projets.py`. Le graphe ne lève jamais : une erreur prévue donne `ok: false`.
"""

import asyncio
import base64
import binascii
import inspect
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypedDict

import httpx
from langchain_core.runnables import RunnableLambda
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from constat import (
    affichages,
    agents,
    automatisations,
    catalogue,
    cles,
    compaction,
    config,
    connaissances,
    connexions,
    contrats,
    decisions,
    diagnostic,
    echanges,
    edition,
    enregistrements,
    fournisseurs,
    journal,
    liens,
    marque_liens,
    middleware,
    modeles,
    periodes,
    pieces,
    projets,
    reglages,
    requetes,
    skills,
    suggestions,
    supports,
    tableaux_de_bord,
    trames,
)
from constat import certifiees as module_certifiees
from constat import evenements as module_evenements
from constat import metriques as module_metriques
from constat import qualite as module_qualite
from constat import relations as module_relations
from constat.projets import ErreurProjet
from constat.resultat import sans_chemins
from constat.traces import brancher_masquage

ERREUR_GENERIQUE = (
    "Opération impossible : un fichier du projet est illisible ou le disque a refusé l'accès."
)


class Entree(TypedDict, total=False):
    """Action et arguments (tous facultatifs au niveau du type : le nœud les vérifie)."""

    action: str
    nom: str
    projet: str
    nom_fichier: str
    contenu_b64: str
    table: str
    colonne: str
    polarite: str
    texte: str
    support: str
    version: int
    # Spec 47 : deux versions à comparer.
    version_a: int
    version_b: int
    # Spec 08 : contrat d'une source, termes du glossaire, relations entre sources.
    # Spec 92 : `retirer_enregistrement` (« Annuler » sur un ajout de la conversation).
    objet: str
    cle: str
    empreinte: str
    contrat: dict
    termes: list
    relations: list
    # Spec 14 : automatisations. Spec 15 : textes d'une version.
    titre: str
    automatisation: str
    corrections: dict
    modifications: list
    # Spec 109 : affichage de la conversation, et sa forme choisie par l'utilisateur.
    affichage: str
    forme: str
    # Spec 55 : graphique (`chemin`) et composition choisie par l'utilisateur.
    chemin: str
    composition: str
    # Spec 89 : changements de l'édition en cours (`apercu_edition`, `publier_edition`).
    changements: list
    # Spec 16 : journal d'événements.
    evenements: list
    # Spec 17 : base de connaissances (`id` d'un document, son en-tête OKF).
    id: str
    entete: dict
    # Spec 18 : skills (`nom` sert aussi au nom du skill).
    portee: str
    description: str
    consignes: str
    actif: bool
    # `definir_skill` et `definir_agent` : vrai refuse un nom déjà pris dans la même portée.
    creation: Any
    # Spec 19 : marque à partir de liens.
    adresses: list
    fichiers: list
    roles: dict
    adresse: str
    # Spec 20 : agents de l'utilisateur (`nom`, `portee`, `description` servent aussi).
    skill: str
    outils: list
    modele: str
    # Spec 33 : niveau de raisonnement d'un agent ; période de `lire_usage` (`AAAA-MM-JJ`).
    raisonnement: str
    depuis: str
    jusqu_a: str
    # Spec 62 : `definir_reglages` (`{NOM: valeur}`, vérifié par la fonction).
    valeurs: Any
    # Spec 21 : feuille d'un classeur `.xlsx` à importer.
    feuille: str
    # Spec 25 : colonnes à confirmer (`confirmer_contrat` ; toutes si absent).
    colonnes: list
    # Spec 26 : métriques nommées (`definir_metriques`) ; `id` désigne aussi celle à tester.
    metriques: list
    # Spec 30 : requêtes certifiées (`analyse` désigne l'analyse certifiée ou retirée).
    analyse: str
    question: str
    # Spec 32 : avis de l'utilisateur (`message` : identifiant du message jugé ; `support` et
    # `version` servent aussi) et cas témoin (`evenement` : tel que `lire_journal` le rend).
    # Spec 54 : pour `preparer_relais`, `fil` est l'état du fil quitté (`messages`,
    # `analyses_du_fil`, `artefacts`, et `titre`, `date`, `resume` facultatifs).
    fil: str | dict
    message: str
    avis: str
    motif: str
    cible: str
    evenement: dict
    # Spec 34 : `definir_sensibilite` (booléen strict, vérifié par la fonction).
    sensible: Any
    # Spec 53 : `origine` de `definir_contrat` (`utilisateur` ou `import`, vérifiée par la fonction).
    origine: Any
    # Spec 46 : `inclure_archives` (lister), `epingle` et `archive` (booléens stricts, vérifiés
    # par la fonction), `confirmation` (nom retapé du projet à supprimer).
    inclure_archives: Any
    epingle: Any
    archive: Any
    confirmation: str
    # Décision 0020 : clé d'ordre d'une ligne épinglée (base 62, vérifiée par la fonction).
    ordre: Any
    # Spec 50 : `definir_calendrier` (objet vérifié par la fonction).
    calendrier: Any
    # Spec 60 : catalogue d'un fournisseur (`actualiser` : booléen) et `id` actifs de celui-ci.
    fournisseur: Any
    actualiser: Any
    actifs: Any
    # Spec 72 : `ajouter_fournisseur` (`id`, `nom`, `adresse` servent aussi ; booléen strict).
    cle_requise: Any
    # Spec 90 : chemin du fichier du poste à lier (vérifié par la fonction).
    chemin_fichier: Any
    # Spec 112 : tableau de bord, onglet à lire, choix par id de filtre, mise en page d'un onglet.
    tableau: Any
    onglet: Any
    filtres: Any
    grille: Any


class Sortie(TypedDict):
    ok: bool
    erreur: str | None
    resultat: Any


class Etat(Entree, Sortie):
    pass


def _decoder_base64(valeur: str) -> bytes:
    try:
        return base64.b64decode(valeur, validate=True)
    except (binascii.Error, ValueError, TypeError):
        raise ErreurProjet("Contenu du fichier invalide : base64 attendu.") from None


def _decoder_document(valeur: str) -> bytes:
    """Spec 17 : la longueur du base64 est contrôlée avant le décodage."""
    if isinstance(valeur, str):
        connaissances.verifier_taille_b64(len(valeur))
    return _decoder_base64(valeur)


def _importer_contrat(
    racine: Path, projet: str, table: str, nom_fichier: str, contenu_b64: str
) -> dict:
    """Spec 53 : la taille du base64 est contrôlée avant le décodage."""
    if isinstance(contenu_b64, str):
        echanges.verifier_taille_b64(len(contenu_b64))
    return echanges.proposer(racine, projet, table, nom_fichier, _decoder_base64(contenu_b64))


def _contrat_et_completude(contrat: dict) -> dict:
    """Même forme qu'une entrée de `contrats` dans le projet ouvert."""
    return {"contrat": contrat, "completude": contrats.completude(contrat)}


# Chaque action : arguments requis, puis la fonction qui les reçoit (racine en premier).
ACTIONS: dict[str, tuple[tuple[str, ...], Callable[..., Any]]] = {
    "lister": (
        (),
        lambda racine, inclure_archives: projets.lister_projets(
            racine, inclure_archives=inclure_archives is True
        ),
    ),
    # Spec 44 : questions de départ, fabriquées par le code (aucun modèle, aucun SQL).
    "suggerer": (("projet",), lambda racine, projet: suggestions.suggerer(racine, projet)),
    # Spec 46 : ranger les projets. `supprimer_projet` déplace le dossier dans `corbeille/`.
    "renommer_projet": (
        ("projet", "nom"),
        lambda racine, projet, nom: projets.renommer(racine, projet, nom),
    ),
    "definir_etat_projet": (
        ("projet",),
        lambda racine, projet, epingle, archive, ordre: projets.definir_etat(
            racine, projet, epingle=epingle, archive=archive, ordre=ordre
        ),
    ),
    # Spec 91 : où irait une pièce jointe, avant tout dépôt.
    "prevoir_depot": (
        ("projet", "nom_fichier"),
        lambda racine, projet, nom_fichier, feuille: pieces.prevoir_depot(
            racine, projet, nom_fichier, feuille
        ),
    ),
    # Spec 70, décision 0020 : état des lignes des supports et des sources (`lignes.json`) ;
    # un support supprimé part dans `corbeille/` avec toutes ses versions.
    "etat_support": (
        ("projet", "support"),
        lambda racine, projet, support, epingle, archive, titre, ordre: (
            projets.definir_etat_support(
                racine, projet, support, epingle=epingle, archive=archive, titre=titre, ordre=ordre
            )
        ),
    ),
    "etat_source": (
        ("projet", "table"),
        lambda racine, projet, table, epingle, archive, ordre: projets.definir_etat_source(
            racine, projet, table, epingle=epingle, archive=archive, ordre=ordre
        ),
    ),
    "supprimer_support": (
        ("projet", "support"),
        lambda racine, projet, support: projets.supprimer_support(racine, projet, support),
    ),
    "supprimer_projet": (
        ("projet", "confirmation"),
        lambda racine, projet, confirmation: projets.supprimer_projet(racine, projet, confirmation),
    ),
    "reglages": ((), lambda racine: reglages.lire_reglages(racine)),
    # Spec 62 : réglages modifiables (fichier de l'utilisateur, puis `config`).
    "definir_reglages": (
        ("valeurs",),
        lambda racine, valeurs: reglages.definir_reglages(racine, valeurs),
    ),
    "retablir_reglage": (
        ("nom",),
        lambda racine, nom: reglages.retablir_reglage(racine, nom),
    ),
    "creer": (("nom",), lambda racine, nom: projets.creer_projet_nomme(racine, nom)),
    "ouvrir": (("projet",), lambda racine, projet: projets.ouvrir_projet(racine, projet)),
    "ajouter_source": (
        ("projet", "nom_fichier", "contenu_b64"),
        lambda racine, projet, nom_fichier, contenu_b64, feuille: liens.deposer_a_la_main(
            racine, projet, nom_fichier, _decoder_base64(contenu_b64), feuille=feuille
        ),
    ),
    # Spec 90 : sources liées à un fichier CSV du poste.
    "lier_source": (
        ("projet", "chemin_fichier"),
        lambda racine, projet, chemin_fichier: liens.lier(racine, projet, chemin_fichier),
    ),
    "delier_source": (
        ("projet", "table"),
        lambda racine, projet, table: liens.delier(racine, projet, table),
    ),
    "actualiser_sources": (
        ("projet",),
        lambda racine, projet: liens.actualiser(racine, projet),
    ),
    "supprimer_source": (
        ("projet", "table"),
        lambda racine, projet, table: liens.supprimer_source(racine, projet, table),
    ),
    "definir_glossaire": (
        ("projet", "texte"),
        lambda racine, projet, texte: projets.definir_glossaire(racine, projet, texte),
    ),
    "definir_marque": (
        ("projet", "nom_fichier", "contenu_b64"),
        lambda racine, projet, nom_fichier, contenu_b64: projets.definir_marque(
            racine, projet, nom_fichier, _decoder_base64(contenu_b64)
        ),
    ),
    "definir_logo": (
        ("projet", "nom_fichier", "contenu_b64"),
        lambda racine, projet, nom_fichier, contenu_b64: projets.definir_logo(
            racine, projet, nom_fichier, _decoder_base64(contenu_b64)
        ),
    ),
    "supprimer_marque": (
        ("projet",),
        lambda racine, projet: projets.supprimer_marque(racine, projet),
    ),
    "definir_memoire": (
        ("projet", "texte"),
        lambda racine, projet, texte: projets.definir_memoire(racine, projet, texte),
    ),
    "definir_polarite": (
        ("projet", "table", "colonne", "polarite"),
        lambda racine, projet, table, colonne, polarite: projets.definir_polarite(
            racine, projet, table, colonne, polarite
        ),
    ),
    "definir_contrat": (
        ("projet", "table", "contrat"),
        lambda racine, projet, table, contrat, origine: _contrat_et_completude(
            contrats.definir_contrat(
                racine,
                projet,
                table,
                contrat,
                origine="utilisateur" if origine is None else origine,
            )
        ),
    ),
    # Spec 53 : une proposition à relire (rien n'est écrit) ; l'archive OKF du projet, sans données.
    "importer_contrat": (
        ("projet", "table", "nom_fichier", "contenu_b64"),
        lambda racine, projet, table, nom_fichier, contenu_b64: _importer_contrat(
            racine, projet, table, nom_fichier, contenu_b64
        ),
    ),
    "exporter_projet": (
        ("projet",),
        lambda racine, projet: echanges.exporter_projet(racine, projet),
    ),
    "confirmer_contrat": (
        ("projet", "table"),
        lambda racine, projet, table, colonnes: _contrat_et_completude(
            contrats.confirmer(racine, projet, table, colonnes)
        ),
    ),
    "definir_termes": (
        ("projet", "termes"),
        lambda racine, projet, termes: projets.definir_termes(racine, projet, termes),
    ),
    "retirer_enregistrement": (
        ("projet", "objet", "cle", "empreinte"),
        lambda racine, projet, objet, cle, empreinte: enregistrements.retirer(
            racine, projet, objet, cle, empreinte
        ),
    ),
    "definir_relations": (
        ("projet", "relations"),
        lambda racine, projet, relations: module_relations.definir_relations(
            racine, projet, relations
        ),
    ),
    "exporter_contrat": (
        ("projet", "table"),
        lambda racine, projet, table: {"yaml": contrats.exporter(racine, projet, table)},
    ),
    # Spec 55 : `{support, logo}`, données masquées par le contrat du moment.
    "lire_support": (
        ("projet", "support", "version"),
        lambda racine, projet, support, version: supports.lire_support(
            racine, projet, support, version
        ),
    ),
    # Spec 109, décision 0036 : une copie figée, masquée par le contrat du moment.
    "lire_affichage": (
        ("projet", "affichage"),
        lambda racine, projet, affichage: affichages.lire(racine, projet, affichage),
    ),
    "forme_affichage": (
        ("projet", "affichage", "forme"),
        lambda racine, projet, affichage, forme: affichages.changer_forme(
            racine, projet, affichage, forme
        ),
    ),
    # Spec 112 : le catalogue des trames et des grilles, avec ce que les données permettent.
    "lire_trames": (("projet",), lambda racine, projet: trames.catalogue(racine, projet)),
    # Spec 112, décision 0037 : un onglet recalculé sur les sources du moment. Rétablir, changer de
    # grille et supprimer passent par la file : un tour peut écrire le même tableau.
    "lire_tableau_de_bord": (
        ("projet", "tableau"),
        lambda racine, projet, tableau, onglet, filtres, version: tableaux_de_bord.lire(
            racine, projet, tableau, onglet=onglet, filtres=filtres, version=version
        ),
    ),
    "versions_tableau_de_bord": (
        ("projet", "tableau"),
        lambda racine, projet, tableau: tableaux_de_bord.versions(racine, projet, tableau),
    ),
    "etat_tableau_de_bord": (
        ("projet", "tableau"),
        lambda racine, projet, tableau, titre, epingle, archive, ordre: (
            tableaux_de_bord.definir_etat(
                racine, projet, tableau, titre=titre, epingle=epingle, archive=archive, ordre=ordre
            )
        ),
    ),
    "retablir_tableau_de_bord": (
        ("projet", "tableau", "version"),
        lambda racine, projet, tableau, version: tableaux_de_bord.retablir(
            racine, projet, tableau, version
        ),
    ),
    "grille_tableau_de_bord": (
        ("projet", "tableau", "onglet", "grille"),
        lambda racine, projet, tableau, onglet, grille: tableaux_de_bord.changer_grille(
            racine, projet, tableau, onglet, grille
        ),
    ),
    "supprimer_tableau_de_bord": (
        ("projet", "tableau"),
        lambda racine, projet, tableau: tableaux_de_bord.supprimer(racine, projet, tableau),
    ),
    "changer_composition": (
        ("projet", "support", "chemin", "composition"),
        lambda racine, projet, support, chemin, composition, version=None: (
            supports.changer_composition(racine, projet, support, chemin, composition, version)
        ),
    ),
    "creer_automatisation": (
        ("projet", "support", "version", "titre"),
        lambda racine, projet, support, version, titre: automatisations.creer(
            racine, projet, support, version, titre
        ),
    ),
    "supprimer_automatisation": (
        ("projet", "automatisation"),
        lambda racine, projet, automatisation: automatisations.supprimer(
            racine, projet, automatisation
        ),
    ),
    "rejouer": (
        ("projet", "automatisation", "corrections"),
        lambda racine, projet, automatisation, corrections: automatisations.rejouer(
            racine, projet, automatisation, corrections
        ),
    ),
    "definir_evenements": (
        ("projet", "evenements"),
        lambda racine, projet, evenements: module_evenements.definir(racine, projet, evenements),
    ),
    "importer_evenements": (
        ("projet", "nom_fichier", "contenu_b64"),
        lambda racine, projet, nom_fichier, contenu_b64: module_evenements.importer_csv(
            racine, projet, _decoder_base64(contenu_b64), nom_fichier
        ),
    ),
    "lire_textes": (
        ("projet", "support", "version"),
        lambda racine, projet, support, version: supports.lire_textes(
            racine, projet, support, version
        ),
    ),
    "modifier_textes": (
        ("projet", "support", "version", "modifications"),
        lambda racine, projet, support, version, modifications: supports.modifier_textes(
            racine, projet, support, version, modifications
        ),
    ),
    # Spec 89 : éditer la mise en scène ; l'aperçu n'écrit rien, la publication fait une version.
    "apercu_edition": (
        ("projet", "support", "version", "changements"),
        lambda racine, projet, support, version, changements: edition.apercu(
            racine, projet, support, version, changements
        ),
    ),
    "publier_edition": (
        ("projet", "support", "version", "changements"),
        lambda racine, projet, support, version, changements: edition.publier(
            racine, projet, support, version, changements
        ),
    ),
    # Spec 29 : preuves d'une version et tableau d'une analyse, masqués ; jamais au modèle.
    "lire_preuves": (
        ("projet", "support", "version"),
        lambda racine, projet, support, version: supports.lire_preuves(
            racine, projet, support, version
        ),
    ),
    # Spec 47 : finitions du support, sans modèle ni cellule.
    "comparer_versions": (
        ("projet", "support", "version_a", "version_b"),
        lambda racine, projet, support, version_a, version_b: supports.comparer_versions(
            racine, projet, support, version_a, version_b
        ),
    ),
    "restaurer_version": (
        ("projet", "support", "version"),
        lambda racine, projet, support, version: supports.restaurer(
            racine, projet, support, version
        ),
    ),
    "exporter_methode": (
        ("projet", "support", "version"),
        lambda racine, projet, support, version: {
            "markdown": supports.methode(racine, projet, support, version)
        },
    ),
    # Spec 48 : aperçu d'une source (cellules masquées ; `lignes` masqué dans les traces).
    "apercu_source": (
        ("projet", "table"),
        lambda racine, projet, table: projets.apercu_source(racine, projet, table),
    ),
    "lire_analyse": (
        ("projet", "analyse"),
        lambda racine, projet, analyse: requetes.lire_analyse(racine, projet, analyse),
    ),
    "ajouter_document": (
        ("projet", "nom_fichier", "contenu_b64"),
        lambda racine, projet, nom_fichier, contenu_b64: connaissances.ajouter_document(
            racine, projet, nom_fichier, _decoder_document(contenu_b64)
        ),
    ),
    "definir_entete": (
        ("projet", "id", "entete"),
        lambda racine, projet, id, entete: connaissances.definir_entete(racine, projet, id, entete),
    ),
    "supprimer_document": (
        ("projet", "id"),
        lambda racine, projet, id: connaissances.supprimer_document(racine, projet, id),
    ),
    "lire_document": (
        ("projet", "id"),
        lambda racine, projet, id: connaissances.lire_document(racine, projet, id),
    ),
    # Spec 18 : `projet` est facultatif (voir `FACULTATIFS`) sauf pour `activer_skill`.
    "lister_skills": ((), lambda racine, projet: skills.lister(racine, projet)),
    "lire_skill": (("nom",), lambda racine, nom, projet: skills.lire(racine, projet, nom)),
    "definir_skill": (
        ("portee", "nom", "description", "consignes"),
        lambda racine, portee, nom, description, consignes, projet, creation: skills.definir(
            racine, portee, projet, nom, description, consignes, creation is True
        ),
    ),
    "supprimer_skill": (
        ("portee", "nom"),
        lambda racine, portee, nom, projet: skills.supprimer(racine, portee, projet, nom),
    ),
    "activer_skill": (
        ("projet", "nom", "actif"),
        lambda racine, projet, nom, actif: skills.activer(racine, projet, nom, actif),
    ),
    # Spec 19 : les actions de `RESEAU` reçoivent en plus `resoudre` et `transport`.
    "extraire_marque": (
        ("projet",),
        lambda racine, projet, adresses, fichiers, **reseau: marque_liens.extraire_marque(
            racine, projet, adresses, fichiers, **reseau
        ),
    ),
    "composer_marque": (
        ("projet", "roles", "nom"),
        lambda racine, projet, roles, nom, adresses: marque_liens.composer_marque(
            racine, projet, roles, nom, adresses
        ),
    ),
    "definir_logo_depuis_adresse": (
        ("projet", "adresse"),
        lambda racine, projet, adresse, **reseau: marque_liens.definir_logo_depuis_adresse(
            racine, projet, adresse, **reseau
        ),
    ),
    # Spec 20 : agents de l'utilisateur. `projet` est facultatif pour un agent global.
    "lister_agents": (("projet",), lambda racine, projet: agents.lister(racine, projet)),
    "definir_agent": (
        ("portee", "nom", "description", "skill", "outils"),
        lambda racine, portee, projet, creation, **definition: agents.definir(
            racine, portee, projet, **definition, creation=creation is True
        ),
    ),
    "supprimer_agent": (
        ("portee", "nom"),
        lambda racine, portee, nom, projet: agents.supprimer(racine, portee, projet, nom),
    ),
    # Hors de `reglages`, dont la liste blanche est figée par la spec 13.
    "modeles_permis": ((), lambda racine: modeles.permis(racine)),
    # Spec 33 : manifeste et profils (état des clés compris, en mémoire), modèle du projet
    # (`""` l'efface), totaux du journal d'usage. Aucune ne crée ni n'appelle de modèle.
    "lister_modeles": ((), lambda racine: modeles.lister(racine)),
    "definir_modele_projet": (
        ("projet", "modele"),
        lambda racine, projet, modele: modeles.definir_modele_projet(racine, projet, modele),
    ),
    # Spec 60 : catalogue d'un fournisseur (réseau asynchrone, hors traçage, sans clé en entrée)
    # et modèles actifs (écrits dans `modeles.json`, permis dès l'appel suivant).
    "catalogue_fournisseur": (
        ("fournisseur",),
        lambda racine, fournisseur, actualiser: catalogue.catalogue_fournisseur(
            racine, fournisseur, actualiser
        ),
    ),
    "definir_modeles_actifs": (
        ("fournisseur", "actifs"),
        lambda racine, fournisseur, actifs: catalogue.definir_modeles_actifs(
            racine, fournisseur, actifs
        ),
    ),
    # Spec 72 : fournisseurs (sans aucune clé en entrée ; la clé passe par la route des clés).
    "lister_fournisseurs": ((), lambda racine: fournisseurs.lister(racine)),
    "ajouter_fournisseur": (
        ("id", "nom", "adresse", "cle_requise"),
        lambda racine, id, nom, adresse, cle_requise: fournisseurs.ajouter(
            racine, id, nom, adresse, cle_requise
        ),
    ),
    "modifier_adresse": (
        ("id", "adresse"),
        lambda racine, id, adresse: fournisseurs.modifier_adresse(racine, id, adresse),
    ),
    "retirer_fournisseur": (("id",), lambda racine, id: fournisseurs.retirer(racine, id)),
    "lire_usage": (
        ("depuis", "jusqu_a"),
        lambda racine, depuis, jusqu_a: modeles.lire_usage(racine, depuis, jusqu_a),
    ),
    # Spec 34 : connexions déclarées (sans aucune clé) et projet sensible. Aucune ne crée ni
    # n'appelle de modèle ; `definir_sensibilite` est permis traçage actif.
    "lister_connexions": ((), lambda racine: connexions.lister(racine)),
    "definir_sensibilite": (
        ("projet", "sensible"),
        lambda racine, projet, sensible: projets.definir_sensibilite(racine, projet, sensible),
    ),
    # Spec 45 : sans projet. `diagnostiquer` rend la liste des contrôles, `texte_diagnostic`
    # le texte prêt à copier.
    "diagnostiquer": ((), lambda racine: diagnostic.diagnostiquer()),
    "texte_diagnostic": ((), lambda racine: diagnostic.texte(diagnostic.diagnostiquer())),
    # Spec 26 : la liste entière est remplacée ; « Tester » rend `{id, valeur}`.
    "definir_metriques": (
        ("projet", "metriques"),
        lambda racine, projet, metriques: module_metriques.definir(racine, projet, metriques),
    ),
    "tester_metrique": (
        ("projet", "id"),
        lambda racine, projet, id: module_metriques.tester(racine, projet, id),
    ),
    # Spec 50 : calendrier du projet ; rend le calendrier validé (`calendrier` facultatif : son
    # absence est refusée par `periodes.valider`, avec la forme attendue).
    "definir_calendrier": (
        ("projet",),
        lambda racine, projet, calendrier: periodes.definir_calendrier(racine, projet, calendrier),
    ),
    # Spec 27 : tests proposés (rien n'est écrit), contrôle lancé et écrit, journal des dépôts.
    "proposer_tests": (
        ("projet", "table"),
        lambda racine, projet, table: module_qualite.proposer(racine, projet, table),
    ),
    "controler_qualite": (
        ("projet", "table"),
        lambda racine, projet, table: module_qualite.controler(racine, projet, table),
    ),
    "lire_depots": (
        ("projet", "table"),
        lambda racine, projet, table: module_qualite.lire_depots(racine, projet, table),
    ),
    # Spec 30 : certifier rend la requête écrite, retirer ne rend rien, relancer rend l'état de
    # chaque requête relancée (`{id, etat, relancee_le?, raison?}`).
    "certifier_requete": (
        ("projet", "analyse", "question"),
        lambda racine, projet, analyse, question: module_certifiees.certifier(
            racine, projet, analyse, question
        ),
    ),
    "retirer_certification": (
        ("projet", "analyse"),
        lambda racine, projet, analyse: module_certifiees.retirer(racine, projet, analyse),
    ),
    "relancer_requetes": (
        ("projet",),
        lambda racine, projet: module_certifiees.relancer(racine, projet),
    ),
    "creer_exemple": ((), lambda racine: projets.creer_exemple(racine)),
    # Spec 84 : second exemple ; la progression se lit par la route
    # `GET /constat/exemple-riche/progression` (décision 0025), hors de la file des runs.
    "creer_exemple_riche": (
        (),
        lambda racine: projets.creer_exemple_riche(
            racine,
            progression=lambda texte: projets.noter_progression_exemple_riche(racine, texte),
        ),
    ),
    "creer_depuis_fichier": (
        ("nom_fichier", "contenu_b64"),
        lambda racine, nom_fichier, contenu_b64: projets.creer_depuis_fichier(
            racine, nom_fichier, contenu_b64
        ),
    ),
    # Spec 32 : journal des corrections (avis, compteurs, cas témoin). Ces actions sont tracées
    # comme les autres ; `traces.masquer` en retire le journal (`derniers` de `lire_journal`,
    # `evenement` d'`exporter_cas`, `motif` d'un avis). Seuls les compteurs partent.
    "donner_avis": (
        ("projet", "avis", "cible"),
        lambda racine, projet, avis, cible, fil, message, motif, support, version: (
            journal.donner_avis(
                racine, projet, fil, message, avis, motif, cible, support=support, version=version
            )
        ),
    ),
    "lire_journal": (("projet",), lambda racine, projet: journal.lire(racine, projet)),
    # Spec 41 : la tête que le modèle recevrait (`contexte`, masqué dans les traces) et l'état de
    # chaque section face à son budget. Aucun modèle.
    "lire_contexte": (
        ("projet",),
        lambda racine, projet: middleware.lire_contexte(racine, projet),
    ),
    # Spec 42 : par décision Jev, les réponses journalisées, les accords avec le code et les écarts.
    "lire_decisions_jev": (
        ("projet",),
        lambda racine, projet: journal.lire_decisions_jev(racine, projet),
    ),
    "exporter_cas": (
        ("projet", "evenement"),
        lambda racine, projet, evenement: journal.exporter_cas(racine, projet, evenement),
    ),
    # Spec 54 : le texte du relais vers un fil neuf, écrit par le code depuis l'état du fil quitté
    # et les fichiers du projet. Aucun modèle.
    "preparer_relais": (
        ("projet", "fil"),
        lambda racine, projet, fil: compaction.preparer_relais(racine, projet, fil),
    ),
}
# Spec 96, décision 0030 : actions servies aussi par la route `POST /constat/projet/lecture`, hors
# de la file des runs. Une lecture seulement : `test_spec_96.py` vérifie qu'elle n'écrit rien.
LECTURES = frozenset(
    {
        "lister",
        "ouvrir",
        "reglages",
        "lister_modeles",
        "lister_fournisseurs",
        "lister_connexions",
        "catalogue_fournisseur",
        "lister_skills",
        "lire_skill",
        "lister_agents",
        "lire_usage",
        "lire_journal",
        "lire_contexte",
        "lire_decisions_jev",
        "lire_document",
        "apercu_source",
        "lire_depots",
        "proposer_tests",
        "diagnostiquer",
        # Spec 98. Jamais `lire_analyse` ni `apercu_edition` : elles lisent les données et le SQL
        # d'une analyse, que l'agent réécrit l'un après l'autre ; le masquage pourrait se tromper.
        "suggerer",
        "lire_support",
        "lire_textes",
        "lire_preuves",
        "comparer_versions",
        "exporter_methode",
        # Spec 104 : elles manquaient, et retenaient derrière elles toutes les autres lectures.
        "prevoir_depot",
        "texte_diagnostic",
        # Spec 109 : la copie d'un affichage ne se réécrit pas, contrairement à une analyse.
        "lire_affichage",
        # Spec 112. Un tableau de bord lit `sources/`, jamais `analyses/` ; la route vérifie que rien n'y
        # a changé pendant la lecture.
        "lire_trames",
        "lire_tableau_de_bord",
        "versions_tableau_de_bord",
    }
)
# Spec 104, décision 0034 : gestes de rangement, écrits aussi par la route `POST
# /constat/projet/geste`, sans attendre la fin d'un tour. Seulement ce qu'un tour ne lit ni n'écrit :
# la fiche du projet, `lignes.json` (sous leur verrou), une ligne du journal, et la forme d'un
# affichage (spec 109).
GESTES = frozenset(
    {
        "renommer_projet",
        "definir_etat_projet",
        "etat_support",
        "etat_source",
        "donner_avis",
        "forme_affichage",
        "etat_tableau_de_bord",
    }
)
# Actions qui lisent une adresse : le résolveur et le transport injectés leur sont passés.
RESEAU = frozenset({"extraire_marque", "definir_logo_depuis_adresse"})
# Arguments facultatifs : passés à la fonction, `None` s'ils sont absents. Sans projet, les
# skills sont ceux de tous les projets (intégrés et globaux).
FACULTATIFS: dict[str, tuple[str, ...]] = {
    "lister": ("inclure_archives",),
    "definir_etat_projet": ("epingle", "archive", "ordre"),
    "etat_support": ("epingle", "archive", "titre", "ordre"),
    "etat_source": ("epingle", "archive", "ordre"),
    "lire_tableau_de_bord": ("onglet", "filtres", "version"),
    "etat_tableau_de_bord": ("epingle", "archive", "titre", "ordre"),
    "ajouter_source": ("feuille",),
    "prevoir_depot": ("feuille",),
    "confirmer_contrat": ("colonnes",),
    "lister_skills": ("projet",),
    "lire_skill": ("projet",),
    "definir_skill": ("projet", "creation"),
    "supprimer_skill": ("projet",),
    "extraire_marque": ("adresses", "fichiers"),
    "composer_marque": ("adresses",),
    "definir_agent": ("projet", "modele", "raisonnement", "creation"),
    "supprimer_agent": ("projet",),
    "donner_avis": ("fil", "message", "motif", "support", "version"),
    "definir_contrat": ("origine",),
    "changer_composition": ("version",),
    "definir_calendrier": ("calendrier",),
    "catalogue_fournisseur": ("actualiser",),
}


def _polariser(racine: Path, classifieur: Any, projet: str, profil: dict) -> dict:
    """Spec 05 : après le dépôt, une polarité par colonne `nombre` (Jev). Sans classifieur, ou
    en cas de panne, le profil déposé est rendu tel quel (`polarite` à `null`).

    Spec 08 : seules les colonnes sans polarité sont classées ; une polarité décidée reprise de
    l'ancien profil par `ajouter_source` n'est pas redemandée."""
    nombres = [
        c["nom"]
        for c in profil.get("colonnes", [])
        if c.get("type") == "nombre" and c.get("polarite") is None
    ]
    # Spec 42 : un projet sensible n'appelle jamais Jev. Sans colonne à classer, aucune requête
    # ne part : la batterie du dépôt voyage avec la requête de la polarité.
    if classifieur is None or not nombres or projets.est_sensible(racine, projet):
        return profil
    glossaire = projets.ouvrir_projet(racine, projet).get("glossaire") or ""
    choisies = decisions.polariser_au_depot(racine, projet, profil, classifieur, nombres, glossaire)
    if not choisies:
        return profil
    relu = projets.enregistrer_polarites(racine, projet, profil["table"], choisies)
    # Spec 27 : le profil relu n'a pas le compte rendu du dépôt, que `profil.json` ne porte pas ;
    # ni, spec 90, `lien_retire`.
    return {**relu, **{c: profil[c] for c in ("compte_rendu", "lien_retire") if c in profil}}


def _executer(
    racine: Path, entree: Entree, classifieur: Any = None, reseau: dict | None = None
) -> Any:
    action = entree.get("action")
    if not isinstance(action, str) or action not in ACTIONS:
        raise ErreurProjet(f"Action inconnue : {action!r}.")
    # Spec 34 : traçage actif, un projet sensible n'est ni lu ni écrit (sauf pour le démarquer).
    if (
        action != "definir_sensibilite"
        and connexions.tracage_actif()
        and projets.est_sensible(racine, entree.get("projet"))
    ):
        raise ErreurProjet(connexions.REFUS_TRACES)
    requis, fonction = ACTIONS[action]
    manquants = [nom for nom in requis if entree.get(nom) is None]
    if manquants:
        raise ErreurProjet(f"Argument manquant pour {action} : {', '.join(manquants)}.")
    options = {nom: entree.get(nom) for nom in FACULTATIFS.get(action, ())}
    if action in RESEAU:
        options |= reseau or {}
    resultat = fonction(racine, **{nom: entree[nom] for nom in requis}, **options)  # type: ignore[literal-required]
    # Spec 60 : une action asynchrone rend sa coroutine, que l'appelant attend (`projet` et
    # `aprojet`) ; aucune n'a de suite à donner.
    if inspect.iscoroutine(resultat):
        return resultat
    # Spec 21 : « feuille à choisir » n'a rien écrit ; elle est rendue telle quelle.
    if action == "ajouter_source" and resultat.get("etat") != "feuille_a_choisir":
        resultat = _polariser(racine, classifieur, entree["projet"], resultat)  # type: ignore[typeddict-item]
    # Spec 90 : une source liée ou actualisée est polarisée comme un dépôt ordinaire.
    if action == "lier_source":
        resultat = _polariser(racine, classifieur, entree["projet"], resultat)  # type: ignore[typeddict-item]
    if action == "actualiser_sources":
        for verifiee in resultat:
            if "source" in verifiee:
                verifiee["source"] = _polariser(
                    racine,
                    classifieur,
                    entree["projet"],  # type: ignore[typeddict-item]
                    verifiee["source"],
                )
    # Spec 45 : la source d'un projet créé par dépôt est polarisée comme un dépôt ordinaire.
    if action == "creer_depuis_fichier" and resultat["source"].get("etat") != "feuille_a_choisir":
        resultat["source"] = _polariser(
            racine, classifieur, resultat["projet"]["id"], resultat["source"]
        )
    return resultat


def est_lecture(demande: Any) -> bool:
    """Vrai si la demande peut être servie hors de la file. Actualiser un catalogue appelle le
    réseau et écrit : ce n'est pas une lecture."""
    if not isinstance(demande, dict):
        return False
    action = demande.get("action")
    return isinstance(action, str) and action in LECTURES and demande.get("actualiser") is not True


def est_geste(demande: Any) -> bool:
    """Vrai si la demande peut s'écrire hors de la file. Archiver une source change ce que l'agent
    peut interroger : pas au milieu de son tour."""
    if not isinstance(demande, dict):
        return False
    action = demande.get("action")
    if not isinstance(action, str) or action not in GESTES:
        return False
    return action != "etat_source" or demande.get("archive") is None


def _rendre(resultat: Any) -> Sortie:
    return {"ok": True, "erreur": None, "resultat": resultat}


def _refuser(racine: Path, exception: Exception) -> Sortie:
    if isinstance(exception, ErreurProjet):
        return {"ok": False, "erreur": sans_chemins(str(exception), racine), "resultat": None}
    # Fichier corrompu (`profil.json`, `fiche.json`) ou erreur de disque : le détail
    # citerait un chemin du poste.
    return {"ok": False, "erreur": ERREUR_GENERIQUE, "resultat": None}


ERREURS_RENDUES = (ErreurProjet, OSError, ValueError, KeyError)


async def executer(
    racine: Path, entree: Entree, classifieur: Any = None, reseau: dict | None = None
) -> Sortie:
    """Chemin du serveur, commun au nœud du graphe et à la route de lecture (spec 96) : les
    lectures de fichiers se font hors de la boucle, et les actions asynchrones (catalogue d'un
    fournisseur) sont attendues sur elle."""
    try:
        resultat = await asyncio.to_thread(_executer, racine, entree, classifieur, reseau)
        if inspect.iscoroutine(resultat):
            resultat = await resultat
        return _rendre(resultat)
    except ERREURS_RENDUES as exception:
        # Hors de la boucle aussi : le nettoyage des chemins résout des dossiers.
        return await asyncio.to_thread(_refuser, racine, exception)


def build_graphe_projet(
    racine: Path,
    classifieur: Any = None,
    resoudre: marque_liens.Resolveur | None = None,
    transport: httpx.BaseTransport | None = None,
) -> CompiledStateGraph:
    """Graphe lié à une racine donnée (les tests passent un dossier temporaire).

    `classifieur` : le classifieur Jev de la polarité (spec 05), ou `None` pour la désactiver.
    `resoudre` et `transport` (spec 19) : résolution de nom et transport HTTP de la lecture
    d'adresses ; `None` en service (DNS du système, transport par défaut de httpx).
    """
    reseau = {"resoudre": resoudre, "transport": transport}

    def projet(state: Etat) -> Sortie:
        try:
            resultat = _executer(racine, state, classifieur, reseau)
            if inspect.iscoroutine(resultat):  # spec 60 : appel par `invoke`, sans boucle
                try:
                    asyncio.get_running_loop()
                except RuntimeError:
                    resultat = asyncio.run(resultat)
                else:  # `asyncio.run` ne tourne pas dans une boucle active : un refus, pas un crash
                    resultat.close()
                    raise ErreurProjet(
                        "Cette action est asynchrone : appelle le graphe avec `ainvoke`."
                    ) from None
            return _rendre(resultat)
        except ERREURS_RENDUES as exception:
            return _refuser(racine, exception)

    async def aprojet(state: Etat) -> Sortie:
        return await executer(racine, state, classifieur, reseau)

    # `contenu_b64` est dans l'entrée seulement : la sortie ne le renvoie pas.
    graphe = StateGraph(Etat, input_schema=Entree, output_schema=Sortie)
    graphe.add_node("projet", RunnableLambda(projet, afunc=aprojet))
    graphe.add_edge(START, "projet")
    graphe.add_edge("projet", END)
    return graphe.compile()


def make_graphe_projet() -> CompiledStateGraph:
    """Point d'entrée du serveur : la racine est lue dans `config` au moment de l'appel.

    Les traces LangSmith de ce processus masquent `contenu_b64` et `html` (spec 07).
    """
    cles.charger()  # spec 59 : clés du trousseau en place (sans effet si le lifespan l'a fait)
    brancher_masquage()
    # Jev ne se crée qu'ici : sans clé ou décisions coupées, `None` (polarité `null`).
    return build_graphe_projet(Path(config.DATA_DIR), decisions.creer_classifieur())
