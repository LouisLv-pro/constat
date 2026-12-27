"""Masquage des traces LangSmith (spec 07) : le contenu d'un fichier déposé (`contenu_b64`), le
support lu et la copie de son logo (`support`, `logo`, spec 55 ; `html` des fils anciens), le texte d'un document rendu par `lire_document` (spec 17), les
tableaux d'analyse (`lignes`), les repères des preuves (`repere`, spec 29) et la tête du projet
rendue par `lire_contexte` (`contexte`, spec 41) ne partent jamais. Ni le journal (spec 32 : les
`derniers` événements, l'`evenement` d'un cas témoin, le `motif` d'un avis, les `ecarts` Jev de
`lire_decisions_jev`, spec 42), ni les exemples et l'étendue du profil d'une colonne sensible
rendus par `ouvrir` (relecture du lot 3), ni ceux d'un profil rendu par un dépôt
(`ajouter_source`, `creer_depuis_fichier`). Ni le `contexte` d'un assistant (spec 52 : valeurs
sensibles de `documenter`), ni le fil passé à `preparer_relais` et le `relais` des métadonnées
d'un fil (spec 54). Ni le tableau de bord lu, ni les valeurs choisies dans ses filtres (spec 112).

`masquer` est pure. `brancher_masquage` l'installe sur le client LangSmith global du processus
(`langsmith.configure(client=Client(hide_inputs=..., hide_outputs=..., hide_metadata=...))`, moyen documenté par
LangSmith pour un masquage global). Le traceur de LangChain et LangGraph (`LangChainTracer`), que
le serveur crée pour chaque exécution, prend ce client global : les deux graphes du serveur sont
donc couverts. Appelée par `make_graph()` et `make_graphe_projet()`, jamais à l'import.
"""

import functools
import warnings
from collections.abc import Mapping
from typing import Any

import langsmith
from langsmith.utils import LangSmithMissingAPIKeyWarning

from constat import envoi_traces

# Spec 90 : `chemin_fichier` d'une source liée porte le nom du compte de l'utilisateur.
CHAMPS_MASQUES = frozenset({"contenu_b64", "html", "chemin_fichier"})


def _marque(valeur: Any) -> str:
    longueur = len(valeur) if isinstance(valeur, str | bytes) else len(str(valeur))
    return f"[masqué : {longueur} caractères]"


def _masque(cle: Any, donnees: Mapping) -> bool:
    # Spec 17 : le `texte` d'un document (`lire_document`, dont la fiche porte `taille_texte`) ;
    # les `texte` des textes d'un support (spec 15) restent lisibles.
    # Spec 29 : le `repere` d'une preuve et les `lignes` d'un tableau d'analyse (une liste) ;
    # `lignes` d'une source (un nombre de lignes) reste lisible.
    # Relecture lot 3 (spec 30) : le `sql` d'une requête certifiée (dict qui porte
    # `certifiee_le`), rendu à l'interface par `ouvrir` ou `certifier_requete`, peut comparer une
    # colonne sensible à une constante ; le SQL d'une analyse reste lisible.
    return (
        cle in CHAMPS_MASQUES
        # Spec 55 : le support lu (un objet, ses données à dessiner) et la copie du logo en
        # adresse `data:` ; l'id `support` des autres actions et un nom de logo restent lisibles.
        or (cle == "support" and isinstance(donnees[cle], Mapping))
        # Spec 109 : l'affichage lu (un objet) ; son id, dans la demande et l'état, reste lisible.
        or (cle == "affichage" and isinstance(donnees[cle], Mapping))
        # Spec 112 : le tableau de bord lu, et les valeurs choisies dans la demande de lecture (un
        # objet par id de filtre) ; les filtres que déclare l'outil, une liste, restent lisibles.
        or (cle in ("tableau_de_bord", "filtres") and isinstance(donnees[cle], Mapping))
        or (cle == "logo" and isinstance(donnees[cle], str) and donnees[cle].startswith("data:"))
        or cle == "repere"
        or (cle == "sql" and "certifiee_le" in donnees)
        or (cle == "lignes" and isinstance(donnees[cle], list))
        or (cle == "texte" and "taille_texte" in donnees)
        # Spec 41 : la tête du projet rendue par `lire_contexte` (glossaire, sources, mémoire).
        # Spec 52 : le `contexte` d'un assistant aussi, quelle que soit sa forme (celui de
        # `documenter` porte les valeurs sensibles qu'une proposition ne doit pas reprendre).
        or cle == "contexte"
        # Spec 42 : les écarts Jev de `lire_decisions_jev`, tirés du journal (qui ne quitte pas
        # le poste) ; les compteurs restent lisibles. Clé `ecarts` d'une autre forme : lisible.
        or (cle == "ecarts" and "part_accords" in donnees)
        # Spec 54 : l'état du fil passé à `preparer_relais` (messages et résultats d'outils) et
        # le texte du relais porté par les métadonnées d'un fil neuf.
        or (cle == "fil" and isinstance(donnees[cle], Mapping))
        or (cle == "relais" and isinstance(donnees[cle], str))
        # Spec 89 : les changements d'une édition (textes saisis, modalités mises en avant,
        # qui sont des valeurs de cellule).
        or (cle == "changements" and isinstance(donnees[cle], list))
        # Relecture lot 3 (spec 32 : le journal ne quitte pas le poste) : les événements rendus
        # par `lire_journal` (`derniers`, une liste ; les compteurs restent lisibles), l'événement
        # passé à `exporter_cas` (`evenement`, un dict) et le `motif` d'un avis (texte libre),
        # dans l'entrée et la sortie de `donner_avis`. Le `motif` d'un refus hors de ces deux
        # clés (code fixe, sans `avis` à côté) reste lisible.
        or (cle == "derniers" and isinstance(donnees[cle], list))
        or (cle == "evenement" and isinstance(donnees[cle], Mapping))
        or (cle == "motif" and ("avis" in donnees or donnees.get("action") == "donner_avis"))
    )


# Relecture lot 3 : faits du profil qui portent des valeurs de la colonne.
FAITS_DE_VALEURS = ("exemples", "min", "max", "moyenne")


def _sans_profils_sensibles(donnees: Mapping) -> Mapping:
    """Le projet rendu par `ouvrir` (un dict qui porte `sources`, liste de profils, et
    `contrats`) avec, pour chaque colonne que son contrat marque sensible, les faits du profil
    qui portent des valeurs (`FAITS_DE_VALEURS`) masqués. L'interface les reçoit en clair (elle
    les affiche) ; la trace, jamais. Toute autre forme est rendue telle quelle."""
    sources, contrats = donnees.get("sources"), donnees.get("contrats")
    if not isinstance(sources, list) or not isinstance(contrats, Mapping):
        return donnees
    sensibles: set[tuple[Any, Any]] = set()
    for table, entree in contrats.items():
        contrat = entree.get("contrat") if isinstance(entree, Mapping) else None
        colonnes = contrat.get("colonnes") if isinstance(contrat, Mapping) else None
        for colonne in colonnes if isinstance(colonnes, list) else []:
            if isinstance(colonne, Mapping) and colonne.get("sensible") is True:
                sensibles.add((table, colonne.get("nom")))
    if not sensibles:
        return donnees

    def profil(p: Any) -> Any:
        if not isinstance(p, Mapping) or not isinstance(p.get("colonnes"), list):
            return p
        colonnes = [
            {k: _marque(v) if k in FAITS_DE_VALEURS and v is not None else v for k, v in c.items()}
            if isinstance(c, Mapping) and (p.get("table"), c.get("nom")) in sensibles
            else c
            for c in p["colonnes"]
        ]
        return {**p, "colonnes": colonnes}

    return {**donnees, "sources": [profil(p) for p in sources]}


def _sans_valeurs_de_depot(donnees: Mapping) -> Mapping:
    """Le profil rendu par un dépôt (`ajouter_source`, et la `source` de `creer_depuis_fichier` :
    un dict qui porte `colonnes` et `compte_rendu`, que seul un dépôt rend) avec les faits qui
    portent des valeurs (`FAITS_DE_VALEURS`) masqués pour toutes ses colonnes. Le contrat n'est
    pas à côté du profil, et il peut marquer sensible une colonne que les noms ne trahissent pas
    (contrat repris d'un ancien dépôt) : échec fermé, aucune valeur. Toute autre forme est rendue
    telle quelle."""
    colonnes = donnees.get("colonnes")
    if "compte_rendu" not in donnees or not isinstance(colonnes, list):
        return donnees
    return {
        **donnees,
        "colonnes": [
            {k: _marque(v) if k in FAITS_DE_VALEURS and v is not None else v for k, v in c.items()}
            if isinstance(c, Mapping)
            else c
            for c in colonnes
        ],
    }


def masquer(donnees: Any) -> Any:
    """Copie de `donnees` où `contenu_b64`, `html`, `chemin_fichier`, le `texte` d'un document, `repere`, un
    tableau `lignes`, le `motif` d'un avis et les valeurs du profil d'une colonne sensible (dans
    le projet rendu par `ouvrir`) sont remplacés, à
    toute profondeur (dans les dictionnaires, listes et tuples), par `"[masqué : N caractères]"`.
    L'entrée n'est pas modifiée."""
    if isinstance(donnees, Mapping):
        donnees = _sans_valeurs_de_depot(_sans_profils_sensibles(donnees))
        return {
            cle: _marque(valeur)
            if _masque(cle, donnees) and valeur is not None
            else masquer(valeur)
            for cle, valeur in donnees.items()
        }
    if isinstance(donnees, list):
        return [masquer(element) for element in donnees]
    if isinstance(donnees, tuple):
        return tuple(masquer(element) for element in donnees)
    return donnees


def _masquer_dict(donnees: dict) -> dict:
    masque = masquer(donnees)
    return masque if isinstance(masque, dict) else {}


@functools.cache
def brancher_masquage() -> None:
    """Installe `masquer` sur le client LangSmith global, une seule fois par processus (un seul
    client : chaque client a ses fils d'envoi). Si le client ne peut pas être créé, le traçage
    est coupé : rien ne part sans masque."""
    try:
        with warnings.catch_warnings():
            # Sans clé (tests, poste sans LangSmith), rien ne partira : l'avertissement est inutile.
            warnings.simplefilter("ignore", LangSmithMissingAPIKeyWarning)
            # Spec 54 : les métadonnées d'un fil neuf portent le texte du relais (`relais`).
            client = langsmith.Client(
                api_url=envoi_traces.adresse(),  # spec 108 : région du compte
                hide_inputs=_masquer_dict,
                hide_outputs=_masquer_dict,
                hide_metadata=_masquer_dict,
            )
        envoi_traces.suivre(client)
    except Exception:
        langsmith.configure(enabled=False)
        return
    langsmith.configure(client=client)


def rebrancher() -> None:
    """Spec 108 : la clé ou la région LangSmith a changé. Un client neuf, déjà masqué, remplace
    l'ancien d'un seul geste. Sans effet tant qu'aucun graphe n'a branché le premier."""
    with envoi_traces.VERROU:
        if brancher_masquage.cache_info().currsize:
            brancher_masquage.cache_clear()
            brancher_masquage()
