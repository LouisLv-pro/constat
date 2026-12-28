"""État de la conversation du graphe `agent` (spec 02). L'interface le reflète dans `AgentState`."""

import operator
from typing import Annotated, Any, Literal, NotRequired, TypedDict

from langchain.agents.middleware import AgentState


class Fiche(TypedDict):
    """Fiche d'un support produit dans ce fil (l'« artefact » du glossaire)."""

    support: str
    version: int
    titre: str
    diapositives: int
    avertissements: list[str]
    # Spec 29 : niveau de confiance de la version (absent d'une fiche d'avant la spec). Ni
    # `preuves` ni `provenance` dans l'état du fil : l'interface les lit par `lire_preuves`.
    # Spec 51 : `verifie_avec_citations` (au moins un chiffre repris d'un document).
    confiance: NotRequired[
        Literal["verifie", "verifie_avec_citations", "a_verifier", "non_verifie"]
    ]
    # Spec 31 : constats de sens `{chemin, nature, constat, origine?}`, absents s'il n'y en a pas.
    sens: NotRequired[list[dict[str, str]]]


def cumuler_sans_doublon(avant: list[str] | None, apres: list[str] | None) -> list[str]:
    """Réducteur de `analyses_du_fil` : les ids déjà là gardent leur place, les nouveaux s'ajoutent."""
    cumul = list(avant or [])
    cumul += [i for i in (apres or []) if i not in cumul]
    return cumul


def fusionner_par_appel(
    avant: dict[str, list[dict[str, str]]] | None, apres: dict[str, list[dict[str, str]]] | None
) -> dict[str, list[dict[str, str]]]:
    """Réducteur de `avertissements_outils` : une entrée par id d'appel, les nouvelles s'ajoutent."""
    return {**(avant or {}), **(apres or {})}


def fusionner_enregistrements(
    avant: dict[str, dict[str, Any]] | None, apres: dict[str, dict[str, Any]] | None
) -> dict[str, dict[str, Any]]:
    """Réducteur de `enregistrements` (spec 92) : par id d'appel, puis champ par champ."""
    fusion = dict(avant or {})
    for appel, champs in (apres or {}).items():
        fusion[appel] = {**fusion.get(appel, {}), **champs}
    return fusion


def fusionner_affichages(
    avant: dict[str, dict[str, Any]] | None, apres: dict[str, dict[str, Any]] | None
) -> dict[str, dict[str, Any]]:
    """Réducteur de `affichages` (spec 109) et de `tableaux_de_bord` (spec 112) : une référence par
    id d'appel, les nouvelles s'ajoutent."""
    return {**(avant or {}), **(apres or {})}


# Spec 41 : clé d'une mise à jour de `detail_du_tour` qui ouvre un nouveau tour (l'ancien relevé
# est remplacé). Retirée par le réducteur : elle n'est jamais gardée dans l'état.
NOUVEAU_TOUR = "nouveau_tour"


def fusionner_detail(avant: dict[str, Any] | None, apres: dict[str, Any] | None) -> dict[str, Any]:
    """Réducteur de `detail_du_tour` (spec 41) : chaque middleware écrit sa part du relevé.

    Une mise à jour qui porte `NOUVEAU_TOUR` remplace tout (début de tour). Sinon chaque bloc
    est fusionné d'un niveau (`gardes.perimetre` n'efface pas `gardes.skill`), et les listes
    `appels.modele` et `appels.outils` s'allongent (un appel ne remplace pas le précédent, deux
    outils du même message écrivent au même pas)."""
    if not isinstance(apres, dict):
        return dict(avant or {})
    fusion: dict[str, Any] = {} if apres.get(NOUVEAU_TOUR) else dict(avant or {})
    for bloc, valeur in apres.items():
        if bloc == NOUVEAU_TOUR:
            continue
        ancien = fusion.get(bloc)
        if bloc == "appels" and isinstance(valeur, dict) and isinstance(ancien, dict):
            fusion[bloc] = {
                cle: [*(ancien.get(cle) or []), *(valeur.get(cle) or [])]
                for cle in {**ancien, **valeur}
            }
        elif isinstance(valeur, dict) and isinstance(ancien, dict):
            fusion[bloc] = {**ancien, **valeur}
        else:
            fusion[bloc] = valeur
    return fusion


class EtatConstat(AgentState):
    """`messages`, plus le projet courant, les supports produits et les tokens consommés."""

    # Identifiant du projet, envoyé par l'interface avec chaque message.
    projet: NotRequired[str | None]
    # Une fiche par support produit dans ce fil, dans l'ordre : chaque réussite s'ajoute.
    artefacts: NotRequired[Annotated[list[Fiche], operator.add]]
    # Cumul des tokens (entrée et sortie) consommés par le modèle dans ce fil.
    tokens: NotRequired[int]
    # Spec 23 : cumul des tokens d'entrée lus en cache dans ce fil (déjà comptés dans `tokens`),
    # tels que rapportés par le fournisseur (`input_token_details.cache_read`) ; jamais estimé.
    tokens_cache: NotRequired[int]
    # Spec 23 : texte exact de la queue du tour (`<contexte_tour>`), calculé une fois au début
    # du tour, inséré tel quel à chaque appel du tour (reprise comprise) et remplacé au suivant.
    contexte_tour: NotRequired[str]
    # Budget de tokens du fil (`BUDGET_TOKENS_PAR_FIL`), posé à chaque tour (spec 07).
    budget: NotRequired[int]
    # Ids des documents chargés pour le tour (spec 17), choisis avant le premier appel au
    # modèle et remplacés à chaque tour.
    documents: NotRequired[list[str]]
    # Nom du skill appelé par `/nom` pour le tour (spec 18), `None` sans appel ; remplacé à
    # chaque tour.
    skill: NotRequired[str | None]
    # Nom de l'agent de l'utilisateur choisi pour le tour (spec 20), envoyé par l'interface avec
    # chaque message ; `None` : l'analyste par défaut.
    agent_utilisateur: NotRequired[str | None]
    # Spec 61 : niveau de réflexion de la conversation (`low`, `medium`, `high`, `xhigh`, `max`),
    # envoyé par l'interface avec chaque message ; `None` ou `""` : « Auto » (efface le niveau
    # gardé par le point de reprise). Hors des cinq niveaux : refusé avant tout appel.
    raisonnement: NotRequired[str | None]
    # Spec 09 : échec classé du dernier appel au modèle (`erreurs.classer`), `None` sinon.
    erreur: NotRequired[dict[str, Any] | None]
    # Spec 33 : modèle choisi pour le fil (un `id` de `MODELES_PERMIS`), envoyé par l'interface
    # avec chaque message ; `None` : celui du projet, sinon le défaut. Refusé : remis à `None`.
    modele: NotRequired[str | None]
    # Spec 33 : cumul de l'usage du fil, `{entree, cache_lu, cache_ecrit, sortie, cout, origine}`
    # (`entree` hors cache ; `cout` en dollars, `None` si inconnu ; `origine` : `rapporte`,
    # `estime` ou `inconnu`).
    usage: NotRequired[dict[str, Any]]
    # Spec 40 : ids des analyses que le fil a calculées (`interroger` réussi), composées dans un
    # support (`composer_support` réussi) ou écrites par une décomposition ; cumulés sur le fil,
    # sans doublon. Seules ces analyses prouvent un nombre de la conversation.
    analyses_du_fil: NotRequired[Annotated[list[str], cumuler_sans_doublon]]
    # Spec 74 : avertissements classés `{code, classe, phrase, detail?}` d'`interroger`, par id
    # d'appel (le même contenu que `artifact` du message d'outil). L'interface les lit ici : le flux
    # du SDK reconstruit le message d'outil sans `artifact`.
    avertissements_outils: NotRequired[
        Annotated[dict[str, list[dict[str, str]]], fusionner_par_appel]
    ]
    # Spec 109 : `{affichage, analyse, forme, lignes}` de chaque `afficher` réussi, par id d'appel.
    # Une référence, jamais une valeur : l'interface lit les données par `lire_affichage`.
    affichages: NotRequired[Annotated[dict[str, dict[str, Any]], fusionner_affichages]]
    # Spec 112 : `{tableau, version, titre}` de chaque `composer_tableau_de_bord` réussi, par id
    # d'appel. Aucune valeur : l'interface lit le tableau par `lire_tableau_de_bord`.
    tableaux_de_bord: NotRequired[Annotated[dict[str, dict[str, Any]], fusionner_affichages]]
    # Spec 112 : id du tableau de bord ouvert dans le panneau, envoyé par l'interface avec chaque
    # message ; `None` : aucun.
    tableau_ouvert: NotRequired[str | None]
    # Spec 40 : `{message: <id du dernier message>, nombres: [{nombre, debut, fin, etat,
    # cellules, raison?, plusieurs?}]}` pour la réponse finale du tour (`chiffres.preuves`),
    # `None` sans contrôle (tour arrêté, erreur, réglage à 0). Remplacé à chaque tour.
    chiffres_du_tour: NotRequired[dict[str, Any] | None]
    # Spec 41 : relevé du dernier tour, sans aucun contenu (tailles, comptes, codes, ids, noms de
    # colonnes et de termes) : `{gardes, tete, queue, modele, appels, contexte_fixe}`. Ouvert par
    # `GardeProjet` à chaque tour (`NOUVEAU_TOUR`), complété par chaque middleware
    # (`fusionner_detail`).
    detail_du_tour: NotRequired[Annotated[dict[str, Any], fusionner_detail]]
    # Spec 92 : ce que `memoriser` et `enregistrer` font de chaque appel, par id d'appel :
    # `{objet, nature, carte, avant, apres, cle, empreinte, libelle, etat}` (`etat` : `prevu`,
    # `fait` ou `refuse`). Posé après la réponse du modèle, avant la validation. Spec 114 : `proche`,
    # la clé de l'élément que Jev a reconnu, `relation` (`meme` ou `contredit`), et `remplace`, la même
    # clé quand l'ajout prend sa place.
    enregistrements: NotRequired[Annotated[dict[str, dict[str, Any]], fusionner_enregistrements]]
    # Spec 42 : réponses de la batterie Jev du tour,
    # `{nature|a_enregistrer|destination|skill|trame: {mode, reponse,
    # probabilite}}` (`mode` : `ombre` ou `actif`), remplacées à chaque tour ; `{}` sans
    # décision (message court, panne, projet sensible, modes coupés).
    decisions_du_tour: NotRequired[dict[str, dict[str, Any]]]
    # Spec 54 : taille du contexte du dernier appel au modèle, en tokens : entrée rapportée par le
    # fournisseur (cache compris), sinon estimée (`count_tokens_approximately`) ; réécrite à
    # chaque appel, donc celle du dernier appel du tour précédent au début d'un tour.
    taille_contexte: NotRequired[int]
    # Spec 54 : `tool_call_id` des résultats d'`interroger` élagués à l'envoi (remplacés par une
    # ligne fixe dans ce que le modèle reçoit ; le message de l'état reste celui d'origine).
    # Décidé en début de tour seulement, par paliers ; sans réducteur : la liste entière est écrite.
    elagues: NotRequired[list[str]]
