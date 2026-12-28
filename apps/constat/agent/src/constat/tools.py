"""Outils du modèle : fines enveloppes autour de `requetes.interroger` et `supports.composer`.

Le projet vient de l'état (`projet`), le dossier des données d'une fermeture (`racine`) : le
modèle ne donne jamais de chemin. La docstring de chaque outil est lue par le modèle.
"""

import contextlib
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated, Any, Literal, NotRequired

from langchain.tools import ToolRuntime
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, tool
from langgraph.types import Command
from pydantic import BeforeValidator, ConfigDict, SerializeAsAny, WrapValidator, with_config
from typing_extensions import TypedDict

from constat import (
    affichages,
    certifiees,
    compositeur,
    config,
    decisions,
    decomposition,
    enregistrements,
    journal,
    projets,
    requetes,
    supports,
    tableaux_de_bord,
)
from constat.projets import ErreurProjet
from constat.resultat import Resultat, sans_chemins
from constat.supports import Section, Synthese, liste_json, liste_json_d_objets


def _sans_titres(schema: dict[str, Any]) -> None:
    """Spec 50 : schéma de `mesure` sans les titres que pydantic ajoute (`"title": "Grain"`…) :
    ils ne disent rien de plus au modèle et pèsent sur le contexte fixe."""
    schema.pop("title", None)
    for propriete in (schema.get("properties") or {}).values():
        if isinstance(propriete, dict):
            propriete.pop("title", None)


# Spec 50 : égalité d'une colonne à une ou plusieurs valeurs de son index. Pas de docstring : elle
# entrerait dans le schéma montré au modèle.
@with_config(ConfigDict(json_schema_extra=_sans_titres))
class Filtre(TypedDict):
    colonne: str
    valeurs: list[str]


# Spec 50, partie 2 : la mesure que le code compile en SQL (`compilation.preparer`).
@with_config(ConfigDict(json_schema_extra=_sans_titres))
class Mesure(TypedDict):
    metrique: str
    dimensions: NotRequired[list[str]]
    filtres: NotRequired[list[Filtre]]
    periode: NotRequired[str]
    grain: NotRequired[Literal["jour", "semaine", "mois", "trimestre", "annee"]]
    comparaison: NotRequired[Literal["precedente", "annee_precedente"]]


def _projet(runtime: ToolRuntime) -> str:
    projet = runtime.state.get("projet")
    return projet if isinstance(projet, str) else ""


def _message(resultat: Resultat, runtime: ToolRuntime) -> ToolMessage:
    """Un refus part avec `status="error"` : l'interface l'affiche « refusé », pas « réussi »."""
    artefact = (
        {"avertissements": resultat.avertissements}
        if resultat.ok and resultat.avertissements is not None
        else None
    )
    return ToolMessage(
        content=resultat.texte,
        tool_call_id=runtime.tool_call_id or "",
        status="success" if resultat.ok else "error",
        artifact=artefact,  # spec 74 : pour l'interface, pas envoyé au modèle
    )


def _noms(valeur: Any) -> Any:
    """Une liste de noms écrite en chaîne, en JSON ou séparée par des virgules, redevient une liste."""
    lue = liste_json(valeur)
    if isinstance(lue, str):
        return [nom.strip() for nom in lue.split(",") if nom.strip()]
    return lue


def _objets(valeur: Any) -> Any:
    """`liste_json_d_objets`, sans les champs nuls : un modèle écrit `"forme": null` pour « aucune »."""
    lue = liste_json_d_objets(valeur)
    if not isinstance(lue, list):
        return lue
    return [
        {c: v for c, v in e.items() if v is not None} if isinstance(e, dict) else e for e in lue
    ]


# Spec 112 : un champ inconnu passe la validation, l'outil le retire et le dit. Pas de docstring sur
# ces trois types, comme `Filtre`.
_TOLERANT = ConfigDict(extra="allow", json_schema_extra=supports._sans_titres)
Noms = Annotated[list[str], BeforeValidator(_noms)]


@with_config(_TOLERANT)
class Vignette(TypedDict):
    vignette: NotRequired[str]
    analyse: NotRequired[str]
    titre: NotRequired[str]
    forme: NotRequired[str]
    mesures: NotRequired[Noms]
    hors_filtres: NotRequired[Noms]


@with_config(_TOLERANT)
class Onglet(TypedDict):
    titre: str
    grille: NotRequired[str]
    vignettes: Annotated[list[Vignette], BeforeValidator(_objets)]


@with_config(_TOLERANT)
class FiltreCommun(TypedDict):
    libelle: str
    colonnes: Noms
    defaut: NotRequired[str]


def _retirer_inconnus(elements: Sequence[Any], type_: type, chemin: str) -> list[str]:
    """Retire les champs que `type_` ne déclare pas, et rend leur chemin."""
    retires: list[str] = []
    for rang, element in enumerate(elements, start=1):
        for champ in [c for c in element if c not in type_.__annotations__]:
            del element[champ]
            retires.append(f"{chemin}[{rang}].{champ}")
    return retires


def _analyses_demandees(messages: Sequence[Any]) -> list[tuple[str, Any]]:
    """`(id d'analyse, appel)` de chaque `interroger` ou `relire` de ces messages, dans l'ordre."""
    return [
        (str(a["args"].get(requetes.ID_D_ANALYSE[a["name"]])), a)
        for m in messages
        for a in getattr(m, "tool_calls", None) or []
        if a["name"] in requetes.ID_D_ANALYSE and isinstance(a.get("args"), dict)
    ]


def _tableaux_du_message(messages: Sequence[Any]) -> list[Any]:
    """Spec 112 : le `tableau` que vise chaque appel à `composer_tableau_de_bord` de ces messages."""
    return [
        a["args"].get("tableau")
        for m in messages
        for a in getattr(m, "tool_calls", None) or []
        if a["name"] == "composer_tableau_de_bord" and isinstance(a.get("args"), dict)
    ]


def _sql_du_fil(
    messages: Sequence[Any], analyse: str, enregistre: Callable[[], str | None]
) -> str | None:
    """Spec 109 : la requête de la dernière réussite d'`interroger` sous cet id dans ce fil ; `None`
    si aucune (décomposition du code) ou si le code l'a écrite (mesure compilée).
    Spec 115 : après un `relire`, le SQL `enregistre` s'il est encore celui que le fil a relu, sinon
    une chaîne vide, qui diffère de toute requête. `/pourquoi` réécrit une décomposition sans appel
    d'outil : elle ne se compare pas."""
    if analyse.startswith(decomposition.PREFIXE):
        return None
    retours = {m.tool_call_id: m for m in messages if isinstance(m, ToolMessage)}
    for id_, appel in reversed(_analyses_demandees(messages)):
        retour = retours.get(appel["id"])
        if id_ != analyse or (retour is not None and retour.status == "error"):
            continue
        if appel["name"] == "relire":
            artefact = retour.artifact if retour is not None else None
            relue = artefact.get("requete") if isinstance(artefact, dict) else None
            sql = enregistre()
            return sql if relue == requetes.empreinte_requete(sql) else ""
        sql = appel["args"].get("sql")
        return sql if isinstance(sql, str) else None
    return None


def creer_outils(
    racine: Path,
    classifieur: Any = None,
    fabrique: compositeur.FabriqueModeles | None = None,
) -> list[BaseTool]:
    """Les sept outils de l'agent, branchés sur le dossier des données `racine`.

    `classifieur` (Jev, spec 31 partie 2) est passé à `composer_support` et, spec 112, à
    `composer_tableau_de_bord` ; `None` le coupe.
    Spec 79 : `fabrique` (le modèle du tour) ne sert qu'au compositeur, actif si
    `config.COMPOSITEUR` l'est (lu ici) ; sans elle, `composer_support` est celui d'avant.
    Spec 50 : `interroger` ne déclare `mesure` que si `config.MESURE_COMPILEE` est actif ; coupé,
    son schéma et sa docstring sont ceux d'avant, au caractère près."""

    def analyse_lue(
        id: str, resultat: Resultat, runtime: ToolRuntime, requete: str | None = None
    ) -> Command:
        """La réussite d'`interroger` ou de `relire` : le modèle a cette analyse sous les yeux.
        `requete` : l'empreinte de la requête relue, que `_sql_du_fil` compare plus tard."""
        # Spec 76 : après une réussite, les graphiques possibles, une dernière ligne.
        possibles = supports.graphiques_possibles(racine, _projet(runtime), id)
        # Spec 80 : plusieurs mesures ? Les compositions qu'une seule ouvrirait, noms seulement.
        ouvertes = supports.graphiques_une_mesure(racine, _projet(runtime), id)
        if ouvertes:
            possibles += f" Une analyse à une seule mesure ouvrirait aussi : {', '.join(ouvertes)}."
        # Spec 74 : le message garde son artefact (avertissements classés) pour l'interface.
        message = _message(resultat, runtime)
        message.content = f"{resultat.texte}\nGraphiques possibles : {possibles}"
        if requete is not None:
            message.artifact = {**(message.artifact or {}), "requete": requete}
        # Spec 40 : l'analyse réussie entre dans le fil ; un refus n'ajoute rien.
        update: dict[str, Any] = {"analyses_du_fil": [id], "messages": [message]}
        if resultat.avertissements is not None and runtime.tool_call_id:
            update["avertissements_outils"] = {runtime.tool_call_id: resultat.avertissements}
        return Command(update=update)

    def sql_du_fil(messages: Sequence[Any], analyse: str, runtime: ToolRuntime) -> str | None:
        return _sql_du_fil(
            messages, analyse, lambda: requetes.requete_de(racine, _projet(runtime), analyse)
        )

    def executer_interroger(
        sql: str | None,
        id: str,
        description: str,
        runtime: ToolRuntime,
        mesure: dict[str, Any] | None = None,
    ) -> Command | ToolMessage:
        # Spec 30 : l'id d'une requête certifiée est réservé au SQL certifié. La réserve ne vaut
        # que pour cet outil : le rejeu et la relance appellent `requetes.interroger` directement.
        # Spec 37 : le préfixe `pourquoi-` est réservé aux décompositions du code, sur le même
        # principe (refus avant toute écriture).
        try:
            dossier = projets.projet_existant(racine, _projet(runtime))
        except ErreurProjet:
            dossier = None  # `requetes.interroger` rend le refus du projet
        if isinstance(id, str) and id.startswith(decomposition.PREFIXE):
            refus = _message(
                Resultat(
                    False,
                    f"Refusé : les ids qui commencent par {decomposition.PREFIXE} sont réservés "
                    "aux décompositions calculées par le code. Choisis un autre id.",
                ),
                runtime,
            )
            if dossier is not None:  # spec 32 : un id réservé refusé est noté, en dernier
                journal.noter(
                    dossier, "refus_requete", {"motif": "reserve"}, fil=journal.fil_courant()
                )
            return refus
        # Spec 50 : une mesure ne prend pas non plus l'id d'une requête certifiée (le SQL compilé
        # n'est pas encore écrit : comparé comme un SQL vide, il diffère toujours).
        compare = sql if mesure is None or isinstance(sql, str) else ""
        if dossier is not None and certifiees.est_reserve(dossier, id, compare):  # type: ignore[arg-type]
            refus = _message(
                Resultat(
                    False,
                    f"Refusé : l'id {id} est celui d'une requête certifiée. Choisis un autre id.",
                ),
                runtime,
            )
            # Spec 32 : le refus est prononcé ici, il est noté ici (en dernier).
            journal.noter(dossier, "refus_requete", {"motif": "reserve"}, fil=journal.fil_courant())
            return refus
        # Spec 32 : ce que `requetes.interroger` note porte le fil de la conversation.
        with journal.dans_le_fil(journal.fil_courant()):
            resultat = requetes.interroger(
                racine, _projet(runtime), sql, id, description, mesure=mesure
            )
        return analyse_lue(id, resultat, runtime) if resultat.ok else _message(resultat, runtime)

    compositeur_actif = config.COMPOSITEUR and fabrique is not None

    if config.MESURE_COMPILEE:

        @tool
        def interroger(  # pyright: ignore[reportRedeclaration]
            sql: str | None = None,
            *,
            id: str,
            description: str,
            runtime: ToolRuntime,
            mesure: Mesure | None = None,
        ) -> Command | ToolMessage:
            """Exécute une requête SQL (DuckDB, lecture seule) sur les tables du contexte et
            l'enregistre comme analyse. À appeler avant de citer un nombre.

            - sql : un seul SELECT (ou WITH ... SELECT), 1 à 200 lignes.
            - mesure (à la place de sql) : une métrique du contexte, 0 à 3 de ses dimensions,
              une période en clair (ex. T1 exercice 2026) ; le code écrit le SELECT.
            - id : kebab-case (ex. ventes-par-ville) ; un id pris est remplacé.
            - description : mesure, unité, périmètre.
            """
            demande = None if mesure is None else dict(mesure)
            return executer_interroger(sql, id, description, runtime, demande)

    else:

        @tool
        def interroger(
            sql: str,
            id: str,
            description: str,
            runtime: ToolRuntime,
        ) -> Command | ToolMessage:
            """Exécute une requête SQL (DuckDB, lecture seule) sur les tables du contexte et
            l'enregistre comme analyse. À appeler avant de citer un nombre.

            - sql : un seul SELECT (ou WITH ... SELECT), 1 à 200 lignes.
            - id : kebab-case (ex. ventes-par-ville) ; un id pris est remplacé.
            - description : mesure, unité, périmètre.
            """
            return executer_interroger(sql, id, description, runtime)

    @tool
    def relire(analyse: str, runtime: ToolRuntime) -> Command | ToolMessage:
        """Rend le résultat d'une analyse déjà calculée, même dans une autre conversation. Ses
        valeurs se citent et s'affichent ensuite.

        - analyse : son id.
        """
        messages = runtime.state.get("messages") or []
        if any(
            a["name"] == "interroger" for i, a in _analyses_demandees(messages[-1:]) if i == analyse
        ):
            refus = f"Refusé : {analyse} est recalculée dans ce même message. Attends son résultat."
            return _message(Resultat(False, refus), runtime)
        with journal.dans_le_fil(journal.fil_courant()):  # une analyse périmée est recalculée
            resultat = requetes.relire(racine, _projet(runtime), analyse)
        if not resultat.ok:
            return _message(resultat, runtime)
        sql = requetes.requete_de(racine, _projet(runtime), analyse)
        return analyse_lue(analyse, resultat, runtime, requetes.empreinte_requete(sql))

    @tool
    def afficher(
        analyse: str,
        runtime: ToolRuntime,
        forme: str | None = None,
        mesures: Annotated[list[str] | None, BeforeValidator(_noms)] = None,
    ) -> Command | ToolMessage:
        """Montre dans la conversation une analyse déjà calculée, en graphique ou en tableau.

        - analyse : son id.
        - forme : courbe, barres, camembert, nuage, intervalles, escalier, tableau… ; sans elle, la
          plus lisible est choisie.
        - mesures : les colonnes à dessiner ensemble, si l'analyse en a d'autres.
        """
        appel = runtime.tool_call_id or ""
        messages = runtime.state.get("messages") or []
        # Les outils d'un même message tournent ensemble : l'analyse serait lue à moitié réécrite.
        recalculees = {i for i, _ in _analyses_demandees(messages[-1:])}
        resultat, reference = affichages.creer(
            racine,
            _projet(runtime),
            analyse,
            forme,
            mesures or (),
            analyses_du_fil=runtime.state.get("analyses_du_fil"),
            recalculees=recalculees,
            sql_du_fil=sql_du_fil(messages, analyse, runtime),
            appel=f"{journal.fil_courant()}/{appel}",
        )
        message = _message(resultat, runtime)
        if reference is None:
            return message
        return Command(update={"affichages": {appel: reference}, "messages": [message]})

    @tool
    def composer_support(
        titre: str,
        # Spec 80 : une liste rendue en chaîne JSON est décodée avant validation ; schéma inchangé.
        # Spec 102 : puis un champ inconnu passe, `supports.composer` le retire et le dit.
        # `SerializeAsAny` : sinon pydantic écrit un extrait de ce champ dans les journaux.
        sections: Annotated[
            SerializeAsAny[list[Section]],
            WrapValidator(supports.tolerer_inconnus),
            BeforeValidator(liste_json_d_objets),
        ],
        conclusion: Annotated[list[str], BeforeValidator(liste_json)],
        runtime: ToolRuntime,
        sous_titre: str | None = None,
        # Spec 85 : une synthèse rendue en chaîne JSON est décodée, comme les sections.
        synthese: Annotated[
            SerializeAsAny[Synthese | None],
            WrapValidator(supports.tolerer_inconnus),
            BeforeValidator(supports.objet_json),
        ] = None,
    ) -> Command | ToolMessage:
        """Publie un support tiré d'analyses déjà calculées ; un refus liste les corrections."""
        # La validation complète (et ses refus en français) se fait dans `supports.composer`.
        demande: dict[str, Any] = {
            "titre": titre,
            "sections": [
                s.model_dump(exclude_none=True) if isinstance(s, Section) else s for s in sections
            ],
            "conclusion": conclusion,
        }
        if sous_titre is not None:
            demande["sous_titre"] = sous_titre
        if synthese is not None:
            demande["synthese"] = (
                synthese.model_dump(exclude_none=True)
                if isinstance(synthese, Synthese)
                else synthese
            )
        # Spec 85 : la forme nommée par la dernière demande de l'utilisateur (lexique, spec 76).
        derniere = compositeur.derniere_demande(runtime.state)
        forme = decisions.forme_dans_message(derniere)
        # Spec 93 : diaporama ou compte rendu ; une demande muette garde celle du dernier support
        # du fil (son titre, donc son id, a pu changer).
        artefacts = runtime.state.get("artefacts") or []
        precedente = (
            supports.mise_en_page_publiee(racine, _projet(runtime), artefacts[-1])
            if artefacts
            else None
        )
        mise_en_page = decisions.mise_en_page_demandee(derniere, precedente)
        # Spec 51 : seuls les documents chargés pour ce tour (`documents` de l'état) sont citables.
        charges = runtime.state.get("documents")
        # Spec 34 : un projet sensible ne consulte jamais Jev (service externe).
        sensible = projets.est_sensible(racine, _projet(runtime))
        documents = charges if isinstance(charges, list) else None
        mise_a_jour: dict[str, Any] = {}
        derivees: list[str] = []
        with journal.dans_le_fil(journal.fil_courant()):  # spec 32
            if compositeur_actif and fabrique is not None:
                # Spec 79 : le message du modèle porte-t-il plus d'un `composer_support` ? Leur usage
                # s'écraserait dans l'état (pas de réducteur) : le chemin direct sert alors seul.
                dernier = (runtime.state.get("messages") or [None])[-1]
                appels_du_message = [
                    a for a in getattr(dernier, "tool_calls", []) if a["name"] == "composer_support"
                ]
                sortie = compositeur.composer(
                    racine,
                    _projet(runtime),
                    demande,
                    state=runtime.state,
                    fabrique=fabrique,
                    classifieur=None if sensible else classifieur,
                    documents=documents,
                    plusieurs=len(appels_du_message) > 1,
                    mise_en_page=mise_en_page,
                )
                resultat = sortie.resultat
                mise_a_jour, derivees = sortie.mise_a_jour(runtime.state), sortie.derivees
            else:
                resultat = supports.composer(
                    racine,
                    _projet(runtime),
                    demande,
                    classifieur=None if sensible else classifieur,
                    documents=documents,
                    forme_demandee=forme,
                    mise_en_page=mise_en_page,
                    # Spec 101 : une analyse du fil peut prouver un nombre sans être montrée.
                    analyses_du_fil=runtime.state.get("analyses_du_fil"),
                )
        message = _message(resultat, runtime)
        if not resultat.ok or resultat.fiche is None:
            if not mise_a_jour and not derivees:
                return message
            # Spec 79 : un refus après des appels du compositeur les compte quand même.
            return Command(
                update={**mise_a_jour, "analyses_du_fil": derivees, "messages": [message]}
            )
        # Spec 29 : la fiche de l'état reste légère (`confiance` oui ; preuves, provenance et
        # citations non : l'interface les lit par `lire_preuves`).
        legere = ("preuves", "provenance", "citations")
        fiche = {k: v for k, v in resultat.fiche.items() if k not in legere}
        # Spec 40 : les analyses citées par le support publié entrent dans le fil.
        provenance = resultat.fiche.get("provenance")
        analyses = provenance.get("analyses") if isinstance(provenance, dict) else None
        ids = [
            a["id"] for a in analyses or [] if isinstance(a, dict) and isinstance(a.get("id"), str)
        ]
        return Command(
            update={
                **mise_a_jour,
                "artefacts": [fiche],
                "analyses_du_fil": [*derivees, *ids],
                "messages": [message],
            }
        )

    @tool
    def composer_tableau_de_bord(
        titre: str,
        onglets: Annotated[list[Onglet], BeforeValidator(_objets)],
        runtime: ToolRuntime,
        filtres: Annotated[list[FiltreCommun] | None, BeforeValidator(_objets)] = None,
        tableau: str | None = None,
    ) -> Command | ToolMessage:
        """Crée un tableau de bord interactif, recalculé quand les données changent ; un refus liste
        les corrections.

        - onglets : 1 à 6, de 1 à 12 vignettes. Une vignette montre une analyse déjà calculée ; forme
          et mesures comme dans afficher, si on te les demande ; hors_filtres : libellés des filtres
          qu'elle ignore.
        - filtres : colonnes (table.colonne) d'un même filtre, une par table lue. Une date donne une
          période ; defaut : dernier_mois, 3_mois, 12_mois ou annee.
        - tableau : l'id de celui à modifier. Renvoie alors tous ses onglets ; une vignette gardée est
          {vignette: v3}, plus les seuls champs à changer. Sans filtres, les siens restent.
        """
        vignettes: list[Any] = [v for o in onglets for v in o["vignettes"]]
        inconnus = [
            *_retirer_inconnus(onglets, Onglet, "onglets"),
            *(
                champ
                for rang, o in enumerate(onglets, start=1)
                for champ in _retirer_inconnus(
                    o["vignettes"], Vignette, f"onglets[{rang}].vignettes"
                )
            ),
            *_retirer_inconnus(filtres or [], FiltreCommun, "filtres"),
        ]
        demande: dict[str, Any] = {"titre": titre, "onglets": onglets}
        if filtres is not None:
            demande["filtres"] = filtres
        if tableau:
            demande["tableau"] = tableau
        appel = runtime.tool_call_id or ""
        messages = runtime.state.get("messages") or []
        if tableau and _tableaux_du_message(messages[-1:]).count(tableau) > 1:
            # Chacun porte la structure entière d'avant le message : le second effacerait le premier.
            refus = (
                f"Refusé : plusieurs appels modifient {tableau} dans ce même message, et rien n'est "
                "écrit. Fais un seul appel, avec tous les changements."
            )
            return _message(Resultat(False, refus), runtime)
        # Comme `afficher` : une analyse du même message n'a pas encore été lue par le modèle.
        recalculees = {i for i, _ in _analyses_demandees(messages[-1:])}
        projet, fil = _projet(runtime), journal.fil_courant()
        with journal.dans_le_fil(fil):  # spec 32
            resultat, reference = tableaux_de_bord.composer(
                racine,
                projet,
                demande,
                analyses_du_fil=runtime.state.get("analyses_du_fil"),
                recalculees=recalculees,
                sql_du_fil={
                    v["analyse"]: sql_du_fil(messages, v["analyse"], runtime)
                    for v in vignettes
                    if "analyse" in v
                },
                appel=f"{fil}/{appel}",
                # Spec 34 : un projet sensible ne consulte jamais Jev (service externe).
                classifieur=None if projets.est_sensible(racine, projet) else classifieur,
                demande_utilisateur=compositeur.derniere_demande(runtime.state),
            )
        message = _message(resultat, runtime)
        if inconnus:
            message.content = f"{resultat.texte}\nChamps inconnus, ignorés : {', '.join(inconnus)}."
        if reference is None:
            return message
        return Command(update={"tableaux_de_bord": {appel: reference}, "messages": [message]})

    def executer_enregistrement(
        objet: str, contenu: object, confirmation: str, runtime: ToolRuntime
    ) -> Command | ToolMessage:
        """Spec 92 : écrit selon le choix gardé dans l'état (`PreparationEnregistrements`). Un
        outil qui tourne avec une carte a été approuvé ; le refus est noté par
        `ValidationMemoriser`. Le journal ne porte jamais le texte."""
        appel = runtime.tool_call_id or ""
        suivi = (runtime.state.get("enregistrements") or {}).get(appel) or {}
        carte = bool(suivi.get("carte", True))
        projet = _projet(runtime)
        try:
            if suivi.get("nature") == "refus":  # jugé avant : un refus reste un refus
                raise ErreurProjet(str(suivi.get("raison")))
            fait = enregistrements.appliquer(
                racine,
                projet,
                objet,
                contenu,
                ajout_seul=suivi.get("nature") == "ajout",
                remplace=str(suivi.get("remplace") or ""),
            )
        except ErreurProjet as erreur:
            message = ToolMessage(
                content=f"Refusé : {sans_chemins(str(erreur), racine)}",
                tool_call_id=appel,
                status="error",
            )
            return Command(
                update={"messages": [message], "enregistrements": {appel: {"etat": "refuse"}}}
            )
        with contextlib.suppress(ErreurProjet, OSError):
            enregistrements.noter(
                projets.projet_existant(racine, projet),
                objet,
                fait["nature"],
                "approuve" if carte else "direct",
                **({} if carte else {"empreinte": fait["empreinte"], "appel": appel}),
            )
        if objet == "note" and carte:
            journal.noter_decision(racine, projet, "approuvee")  # spec 32
        champs = {k: fait[k] for k in ("objet", "nature", "cle", "empreinte", "libelle")}
        return Command(
            update={
                "messages": [ToolMessage(content=confirmation, tool_call_id=appel)],
                "enregistrements": {appel: {**champs, "carte": carte, "etat": "fait"}},
            }
        )

    @tool
    def memoriser(note: str, runtime: ToolRuntime) -> Command | ToolMessage:
        """Retient une note durable (une phrase) dans la mémoire du projet."""
        return executer_enregistrement("note", {"note": note}, "Note retenue.", runtime)

    @tool
    def enregistrer(
        objet: Literal["evenement", "terme", "metrique", "source"],
        # Leçon de la spec 80 : un objet rendu en chaîne JSON est décodé ; schéma inchangé.
        contenu: Annotated[dict[str, Any], BeforeValidator(supports.objet_json)],
        runtime: ToolRuntime,
    ) -> Command | ToolMessage:
        """Enregistre dans le projet ce que l'utilisateur t'apprend ; un refus liste les corrections.

        - evenement : debut, fin?, titre, description
        - terme : terme, definition, formule?, synonymes?, colonnes? (table.colonne)
        - metrique : id, libelle, table, expression, filtre?, unite, polarite
        - source : table, titre, description, grain, colonnes [{nom, libelle, description, unite}]
        """
        return executer_enregistrement(objet, contenu, "Enregistré.", runtime)

    return [
        interroger,
        relire,
        afficher,
        composer_support,
        composer_tableau_de_bord,
        memoriser,
        enregistrer,
    ]
