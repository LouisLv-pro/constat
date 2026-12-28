"""Compaction d'un fil (spec 54, décision 0013) : le code allège le fil sans rien résumer.

- Élagage : au début d'un tour seulement, si le contexte du dernier appel dépasse
  `SEUIL_ELAGAGE_TOKENS`, les anciens résultats réussis d'`interroger` ou de `relire` sont désignés
  (`a_elaguer`, par paliers) et gardés dans `elagues`. À l'envoi (`Compaction.wrap_model_call`),
  leur contenu est remplacé par une ligne fixe écrite par le code (`ligne_elaguee`), lue dans les
  fichiers de l'analyse au moment de l'envoi. L'état du fil n'est pas modifié : l'interface montre
  les résultats d'origine. L'appel d'outil (le SQL du modèle) est gardé.
- Relais : `relais` écrit, depuis l'état d'un fil et les fichiers du projet, le texte qui ouvre un
  fil neuf (analyses du fil et leurs filtres, supports, notes approuvées, dernières demandes
  telles que tapées). Aucun texte de l'assistant, aucune valeur de cellule. Le fil neuf le reçoit
  par sa métadonnée `relais`, que `middleware.queue_du_tour` place dans la queue du tour.
- Résumé par un modèle (option coupée, `RESUME_PAR_MODELE`) : `controler_resume` garde les lignes
  dont chaque nombre se retrouve dans une analyse du fil ; l'assistant `resumer` et `relais` s'en
  servent tous deux (le résumé repasse par l'interface avant le relais).
"""

import asyncio
import contextlib
import csv
import logging
from collections.abc import Awaitable, Callable, Collection, Sequence
from pathlib import Path
from typing import Annotated, Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain.agents.middleware.types import PrivateStateAttr
from langchain_core.messages import BaseMessage, ToolMessage
from langgraph.runtime import Runtime
from pydantic import BaseModel, ConfigDict, Field

from constat import certifiees, config, enregistrements, middleware, requetes, supports
from constat.projets import RE_PROJET, ErreurProjet, lire_json, projet_existant, sous
from constat.state import EtatConstat

_journal = logging.getLogger(__name__)

PREFIXE_ELAGUE = "Aperçu retiré pour alléger la conversation."
OUTILS_ELAGUES = requetes.ID_D_ANALYSE  # ceux qui rendent un aperçu
LONGUEUR_ID = 60
LONGUEUR_TITRE = 80
LONGUEUR_DEMANDE = 300
LONGUEUR_NOTE = 200
MAX_ANALYSES_RELAIS = 20
MAX_LIGNES_RESUME = 8
LONGUEUR_LIGNE_RESUME = 200

INTITULE_ANALYSES = "Analyses de cette conversation :"
INTITULE_SUPPORTS = "Supports :"
INTITULE_NOTES = "Notes retenues pendant la conversation :"
INTITULE_DEMANDES = "Dernières demandes de l'utilisateur :"
INTITULE_RESUME = "Résumé proposé par le modèle (contrôlé) :"
MENTION_QUESTION = "(question ouverte) "


# --- Lecture tolérante des messages (objets LangChain ou dicts venus de l'interface) ------------


def _champ(message: object, nom: str) -> Any:
    if isinstance(message, dict):
        return message.get(nom)
    return getattr(message, nom, None)


def _genre(message: object) -> str:
    """`human`, `ai`, `tool`, `system` ou `""` : le type d'un message, objet ou dict
    (`model_dump`, ou forme `role` des SDK)."""
    if isinstance(message, BaseMessage):
        return message.type
    if isinstance(message, dict):
        genre = message.get("type") or message.get("role")
        return {"user": "human", "assistant": "ai"}.get(str(genre), str(genre or ""))
    return ""


def _texte(message: object) -> str:
    contenu = _champ(message, "content")
    if isinstance(contenu, str):
        return contenu
    if isinstance(contenu, list):
        return " ".join(
            bloc["text"]
            for bloc in contenu
            if isinstance(bloc, dict) and isinstance(bloc.get("text"), str)
        )
    return ""


def _appels(message: object) -> list[dict[str, Any]]:
    appels = _champ(message, "tool_calls") if _genre(message) == "ai" else None
    return [a for a in appels if isinstance(a, dict)] if isinstance(appels, list) else []


def _reussi(message: object) -> bool:
    return _champ(message, "status") != "error"


def _dernier_humain(messages: Sequence[object]) -> int | None:
    for i in range(len(messages) - 1, -1, -1):
        if _genre(messages[i]) == "human":
            return i
    return None


# --- Élagage --------------------------------------------------------------------------------------


def a_elaguer(
    messages: Sequence[object], elagues: Sequence[str], taille: int, reglages: Any
) -> list[str]:
    """Les `tool_call_id` à élaguer de plus sur ce tour (`[]` : rien à faire).

    Seulement si `ELAGAGE` est vrai et `taille` dépasse `SEUIL_ELAGAGE_TOKENS`. Candidats : les
    résultats réussis d'`interroger` des tours passés (avant le dernier message de
    l'utilisateur), hors les `GARDER_APERCUS` plus récents. Jamais un refus, un autre outil, un
    message de l'utilisateur ou de l'assistant, ni un résultat du tour en cours. Tous les
    candidats d'un coup, et seulement quand `PALIER_ELAGAGE` nouveaux attendent, premier élagage
    compris : chacun fait réécrire l'historique gardé en cache (spec 23)."""
    if not reglages.ELAGAGE or taille <= reglages.SEUIL_ELAGAGE_TOKENS:
        return []
    debut = _dernier_humain(messages)
    if debut is None:
        return []
    passes = messages[:debut]
    noms = {appel.get("id"): appel.get("name") for message in passes for appel in _appels(message)}
    apercus: list[str] = []
    for message in passes:
        if _genre(message) != "tool" or not _reussi(message):
            continue
        identifiant = _champ(message, "tool_call_id")
        if not isinstance(identifiant, str) or not identifiant:
            continue
        # `tools.py` ne nomme pas le `ToolMessage` : le nom vient de l'appel du modèle.
        if (_champ(message, "name") or noms.get(identifiant)) in OUTILS_ELAGUES:
            apercus.append(identifiant)
    garder = max(int(reglages.GARDER_APERCUS), 0)
    anciens = apercus[: max(len(apercus) - garder, 0)]
    deja = set(elagues)
    nouveaux = [i for i in anciens if i not in deja]
    return nouveaux if len(nouveaux) >= max(int(reglages.PALIER_ELAGAGE), 1) else []


def _une_ligne(texte: object, limite: int | None = None) -> str:
    return middleware._propre(texte, limite)


def _sensibles(dossier: Path) -> frozenset[str]:
    try:
        return frozenset(certifiees.colonnes_sensibles(dossier))
    except (OSError, ErreurProjet):
        return frozenset()


def _perimees(dossier: Path) -> dict[str, list[str]]:
    try:
        return requetes.perimees(dossier)
    except (OSError, ErreurProjet):
        return {}


def _forme(
    dossier: Path, id_analyse: str, regles: requetes.Masquage | None
) -> tuple[list[str], int] | None:
    """`(colonnes, lignes)` du CSV de l'analyse, lus à l'instant ; `None` s'il manque. Un nom de
    colonne peut être une valeur devenue sensible (spec 115) : `regles` passe avant la coupe, et
    sans elles (valeurs sensibles illisibles) chaque nom est masqué."""
    try:
        with sous(dossier, "analyses", f"{id_analyse}.csv").open(encoding="utf-8", newline="") as f:
            lecteur = csv.reader(f)
            entetes = next(lecteur, [])
            nombre = sum(1 for _ in lecteur)
    except (OSError, ErreurProjet, UnicodeDecodeError, csv.Error):
        return None
    noms = [requetes.MASQUE if regles is None else regles.texte(c) for c in entetes]
    return [_une_ligne(c, middleware.LONGUEUR_NOM) for c in noms], nombre


def _meta(dossier: Path, id_analyse: str) -> dict[str, Any]:
    with contextlib.suppress(OSError, ValueError, ErreurProjet):
        meta = lire_json(sous(dossier, "analyses", f"{id_analyse}.json"))
        if isinstance(meta, dict):
            return meta
    return {}


def _filtres(meta: dict[str, Any], sensibles: frozenset[str], regles: requetes.Masquage) -> str:
    """Les filtres simples de la méta (spec 28), déjà masqués à l'interrogation, et masqués
    encore par les règles du moment (colonne ou valeur devenue sensible depuis) ; `<` neutralisé et
    caractères de contrôle retirés, comme dans la queue du tour ; `aucun` sans filtre."""
    choix = meta.get("choix")
    brutes = choix.get("filtres") if isinstance(choix, dict) else None
    textes = [
        regles.texte(middleware._filtre_du_moment(f, sensibles))
        for f in (brutes if isinstance(brutes, list) else [])
        if isinstance(f, str)
    ]
    if not textes:
        return "aucun"
    filtre = middleware.RE_CONTROLE.sub(" ", ", ".join(textes).replace("<", chr(0x2039))).strip()
    if len(filtre) > middleware.LONGUEUR_FILTRES:
        filtre = filtre[: middleware.LONGUEUR_FILTRES - 1] + "…"
    return filtre


def _a_verifier(meta: dict[str, Any]) -> int:
    avertissements = meta.get("avertissements")
    return len(avertissements) if isinstance(avertissements, list) else 0


def _ligne(
    dossier: Path,
    id_analyse: str,
    perimees: dict[str, list[str]],
    sensibles: frozenset[str],
    regles: requetes.Masquage,
) -> str:
    nom = _une_ligne(id_analyse, LONGUEUR_ID)
    relancer = f"{PREFIXE_ELAGUE} Analyse {nom} : à relancer."
    if not RE_PROJET.fullmatch(id_analyse) or id_analyse in perimees:
        return relancer
    forme = _forme(dossier, id_analyse, regles)
    if forme is None:
        return relancer
    colonnes, nombre = forme
    meta = _meta(dossier, id_analyse)
    filtres = _filtres(meta, sensibles, regles)
    details = f"{', '.join(colonnes)} ; {nombre} lignes ; filtres : {filtres}"
    if compte := _a_verifier(meta):
        details += f" ; à vérifier : {compte}"
    return f"{PREFIXE_ELAGUE} Analyse {id_analyse} gardée ({details})."


def lignes_elaguees(dossier: Path, ids: Sequence[str]) -> dict[str, str]:
    """`{id d'analyse: ligne}` : `ligne_elaguee` pour plusieurs analyses, péremption et colonnes
    sensibles lues une seule fois."""
    perimees = _perimees(dossier)
    sensibles = _sensibles(dossier)
    regles = middleware.regles_des_analyses(dossier, [i for i in ids if RE_PROJET.fullmatch(i)])
    return {i: _ligne(dossier, i, perimees, sensibles, regles) for i in ids}


def ligne_elaguee(dossier: Path, id_analyse: str) -> str:
    """La ligne qui remplace, à l'envoi, l'aperçu élagué de l'analyse `id_analyse` :
    « Aperçu retiré pour alléger la conversation. Analyse <id> gardée (<colonnes> ; <n> lignes ;
    filtres : <filtres>[ ; à vérifier : <n>]). » Forme du moment (une analyse remplacée donne sa
    forme actuelle) ; supprimée, périmée (spec 22) ou illisible : « Analyse <id> : à relancer. »
    Aucune valeur de cellule ; une constante comparée à une colonne sensible reste masquée."""
    return lignes_elaguees(dossier, [id_analyse])[id_analyse]


class EtatCompaction(EtatConstat):
    """État du middleware `Compaction` : `lignes_elaguees` (`{tool_call_id: ligne}`), les lignes
    qui remplacent les aperçus élagués, calculées une fois au début du tour. Privé : ni en
    entrée ni en sortie du graphe (l'interface ne le voit pas), gardé par le checkpointer pour
    qu'une reprise de tour envoie le même préfixe."""

    lignes_elaguees: NotRequired[Annotated[dict[str, str], PrivateStateAttr]]


class Compaction(AgentMiddleware[EtatCompaction]):
    """Élagage des aperçus anciens (spec 54).

    `before_agent` (une fois par tour, jamais entre deux appels d'un même tour) : décide de
    l'élagage (`a_elaguer`), pose `elagues`, et calcule la ligne fixe de chaque aperçu élagué
    (`lignes_elaguees`, forme des analyses au début du tour). `wrap_model_call` : remplace à
    l'envoi le contenu des résultats élagués par ces lignes, sur des copies (l'état garde les
    messages d'origine). Les lignes ne sont pas relues à chaque appel : une analyse relancée
    pendant le tour ne change pas le préfixe envoyé (spec 23, cache). Avant `ContexteProjet` : la
    tête et la queue ne sont pas touchées, et `CompteurTokens` (intérieur) mesure ce qui est
    réellement envoyé. Une panne ne fait jamais échouer le tour : les messages partent alors
    tels quels."""

    state_schema = EtatCompaction

    def __init__(self, racine: Path) -> None:
        super().__init__()
        self.racine = racine

    def before_agent(self, state: EtatCompaction, runtime: Runtime) -> dict[str, Any] | None:
        try:
            elagues = [i for i in state.get("elagues") or [] if isinstance(i, str)]
            taille = state.get("taille_contexte")
            nouveaux = a_elaguer(
                state.get("messages") or [],
                elagues,
                taille if isinstance(taille, int) else 0,
                config,
            )
        except Exception as erreur:  # l'élagage ne fait jamais échouer un tour
            _journal.warning("Élagage non décidé (%s).", type(erreur).__name__)
            return None
        tous = [*elagues, *nouveaux]
        mise_a_jour: dict[str, Any] = {"elagues": tous} if nouveaux else {}
        projet = state.get("projet")
        if config.ELAGAGE and tous and isinstance(projet, str):
            try:
                lignes = self._lignes(state.get("messages") or [], set(tous), projet)
            except Exception as erreur:  # lignes absentes : relues à l'envoi
                _journal.warning("Lignes élaguées non calculées (%s).", type(erreur).__name__)
                lignes = {}
            mise_a_jour["lignes_elaguees"] = lignes
        return mise_a_jour or None

    # Relecture lot 3 : les lignes se lisent sur le disque, dans un fil (le serveur refuse une
    # E/S bloquante sur sa boucle d'événements).
    async def abefore_agent(self, state: EtatCompaction, runtime: Runtime) -> dict[str, Any] | None:
        return await asyncio.to_thread(self.before_agent, state, runtime)

    def _lignes(self, messages: Sequence[object], cibles: set[str], projet: str) -> dict[str, str]:
        """`{tool_call_id: ligne}` pour chaque résultat élagué de `cibles`, lu sur le disque."""
        analyses = {
            appel.get("id"): (appel.get("args") or {}).get(
                OUTILS_ELAGUES.get(str(appel.get("name")), "id")
            )
            for message in messages
            for appel in _appels(message)
            if appel.get("id") in cibles and isinstance(appel.get("args"), dict)
        }
        ids = sorted({i for i in analyses.values() if isinstance(i, str)})
        lignes = lignes_elaguees(projet_existant(self.racine, projet), ids)
        relancer = f"{PREFIXE_ELAGUE} Analyse : à relancer."
        sortie: dict[str, str] = {}
        for identifiant in cibles:
            id_analyse = analyses.get(identifiant)
            ligne = lignes.get(id_analyse) if isinstance(id_analyse, str) else None
            sortie[identifiant] = ligne or relancer
        return sortie

    def _requete(self, request: ModelRequest) -> ModelRequest:
        elagues = request.state.get("elagues")
        projet = request.state.get("projet")
        if not config.ELAGAGE or not elagues or not isinstance(projet, str):
            return request
        try:
            cibles = set(elagues)
            # Lignes du début du tour ; absentes (état d'avant, panne) : lues maintenant.
            lignes = request.state.get("lignes_elaguees")
            if not isinstance(lignes, dict) or not cibles <= lignes.keys():
                lignes = self._lignes(request.messages, cibles, projet)
            messages: list[Any] = []
            for message in request.messages:
                if isinstance(message, ToolMessage) and message.tool_call_id in cibles:
                    message = message.model_copy(update={"content": lignes[message.tool_call_id]})
                messages.append(message)
        except Exception as erreur:
            _journal.warning("Élagage non appliqué (%s).", type(erreur).__name__)
            return request
        return request.override(messages=messages)

    def wrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], ModelResponse]
    ) -> ModelResponse:
        return handler(self._requete(request))

    async def awrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], Awaitable[ModelResponse]]
    ) -> ModelResponse:
        return await handler(await asyncio.to_thread(self._requete, request))


# --- Résumé par un modèle : contrôle des lignes (décision 0013, point 5) -----------------------

RESUME_COUPE = (
    "Résumé par un modèle coupé (CONSTAT_RESUME_PAR_MODELE=0) : le relais du code sert seul."
)


class PropositionResume(BaseModel):
    """Proposition de l'assistant `resumer` (outil `proposer`)."""

    model_config = ConfigDict(extra="forbid")

    decisions: list[str] = Field(
        default_factory=list, description="Ce qui a été décidé ou retenu, une idée par ligne."
    )
    questions_ouvertes: list[str] = Field(
        default_factory=list, description="Ce qui reste à regarder ou à trancher."
    )


def echanges(messages: object) -> list[tuple[str, str]]:
    """`(qui, texte)` des demandes de l'utilisateur et des réponses de l'assistant d'un fil, dans
    l'ordre : jamais un résultat d'outil (aperçu) ni un appel d'outil sans texte."""
    sortie: list[tuple[str, str]] = []
    for message in messages if isinstance(messages, list) else []:
        qui = {"human": "utilisateur", "ai": "assistant"}.get(_genre(message))
        texte = _texte(message).strip()
        if qui is not None and texte:
            sortie.append((qui, texte))
    return sortie


def valider_resume(
    args: dict[str, Any], contexte: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """Valideur de `resumer` (graphe `assistant`) : la forme (Pydantic, clés inconnues écartées
    et nommées), puis `controler_resume` contre les analyses du fil. `ValidationError` : réponse
    illisible."""
    rejets = [
        f"clé {middleware._propre(cle, 80)} écartée (non proposable)."
        for cle in args
        if cle not in PropositionResume.model_fields
    ]
    lue = PropositionResume.model_validate(
        {cle: v for cle, v in args.items() if cle in PropositionResume.model_fields}
    )
    gardees, nouveaux = controler_resume(
        Path(contexte["dossier"]), contexte.get("analyses") or [], lue.model_dump()
    )
    return dict(gardees), [*rejets, *nouveaux]


def controler_resume(
    dossier: Path, analyses_du_fil: Sequence[object], proposition: object
) -> tuple[dict[str, list[str]], list[str]]:
    """`({decisions, questions_ouvertes}, rejets)` : les lignes gardées d'un résumé proposé.

    Une ligne est gardée si elle tient en `LONGUEUR_LIGNE_RESUME` caractères (une seule ligne),
    si chacun de ses nombres se retrouve dans une analyse du fil (`supports.preuves_du_fil` :
    les seules analyses `analyses_du_fil`, colonnes hors données retirées, années exemptées) et
    si elle ne reprend aucune valeur d'une colonne sensible. `MAX_LIGNES_RESUME` au plus, dans
    l'ordre. Contrôle impossible : la ligne est rejetée."""
    gardees: dict[str, list[str]] = {"decisions": [], "questions_ouvertes": []}
    rejets: list[str] = []
    if not isinstance(proposition, dict):
        return gardees, rejets
    ids = [i for i in analyses_du_fil if isinstance(i, str) and RE_PROJET.fullmatch(i)]
    try:
        masquage: requetes.Masquage | None = requetes.masquage(dossier, {})
    except Exception:
        masquage = None
    if masquage is not None and masquage.illisible:
        masquage = None  # valeurs sensibles illisibles : aucune ligne ne passe
    total = 0
    for champ in ("decisions", "questions_ouvertes"):
        brutes = proposition.get(champ)
        for rang, brute in enumerate(brutes if isinstance(brutes, list) else [], start=1):
            lieu = f"{champ}, ligne {rang}"
            if not isinstance(brute, str):
                rejets.append(f"{lieu} : illisible, écartée.")
                continue
            ligne = " ".join(middleware.RE_CONTROLE.sub(" ", brute).split())
            if not ligne:
                continue
            if len(ligne) > LONGUEUR_LIGNE_RESUME:
                rejets.append(
                    f"{lieu} : trop longue ({len(ligne)} caractères, "
                    f"{LONGUEUR_LIGNE_RESUME} au plus), écartée."
                )
                continue
            if total >= MAX_LIGNES_RESUME:
                rejets.append(f"{lieu} : au-delà de {MAX_LIGNES_RESUME} lignes, écartée.")
                continue
            try:
                nombres = supports.preuves_du_fil(dossier, ids, ligne)
            except Exception:
                rejets.append(f"{lieu} : chiffres non contrôlables, écartée.")
                continue
            if any(n.get("etat") == "absent" for n in nombres):
                rejets.append(f"{lieu} : un nombre absent des analyses du fil, écartée.")
                continue
            if masquage is None or masquage.texte(ligne) != ligne:
                rejets.append(f"{lieu} : reprend une valeur d'une colonne sensible, écartée.")
                continue
            gardees[champ].append(ligne)
            total += 1
    return gardees, rejets


# --- Relais vers un fil neuf ---------------------------------------------------------------------


def _ligne_relais(
    dossier: Path,
    id_analyse: str,
    perimees: dict[str, list[str]],
    sensibles: frozenset[str],
    certifiees_a_jour: frozenset[str],
    regles: requetes.Masquage | None,
) -> str:
    """`- <id> : <description> (<colonnes> ; filtres : <filtres>) [certifiée] [à vérifier : n]` ;
    périmée : `- <id> : <description> [périmée]` ; supprimée ou illisible : `[à relancer]`.
    Sans `regles` (valeurs sensibles illisibles) : `- <id> (…)`, sans texte libre."""
    if regles is not None:
        texte = middleware._description(sous(dossier, "analyses", f"{id_analyse}.csv"), regles)
        tete = f"- {id_analyse} : {texte}".rstrip()
    else:
        tete = f"- {id_analyse}"
    if id_analyse in perimees:
        return f"{tete} [périmée]"
    forme = _forme(dossier, id_analyse, regles)
    if forme is None:
        return f"{tete} [à relancer]"
    meta = _meta(dossier, id_analyse)
    filtres = requetes.MASQUE if regles is None else _filtres(meta, sensibles, regles)
    ligne = f"{tete} ({', '.join(forme[0])} ; filtres : {filtres})"
    if id_analyse in certifiees_a_jour:
        ligne += " [certifiée]"
    if compte := _a_verifier(meta):
        ligne += f" [à vérifier : {compte}]"
    return ligne


def _ids_du_fil(analyses_du_fil: object) -> list[str]:
    """Les analyses du fil, de la plus récente à la plus ancienne (ordre inverse de leur entrée
    dans `analyses_du_fil`), ids valides seulement."""
    ids: list[str] = []
    for i in reversed(analyses_du_fil if isinstance(analyses_du_fil, list) else []):
        if isinstance(i, str) and RE_PROJET.fullmatch(i) and i not in ids:
            ids.append(i)
    return ids


def _lignes_analyses(
    dossier: Path, ids: Sequence[str], regles: requetes.Masquage | None
) -> list[str]:
    """`_ligne_relais` de chaque analyse ; sans leur description si `regles` est `None`."""
    if not ids:
        return []
    perimees = _perimees(dossier)
    sensibles = _sensibles(dossier) | (regles.colonnes_perdues() if regles else frozenset())
    try:
        certifiees_a_jour = certifiees.ids_a_jour(dossier)
    except OSError:
        certifiees_a_jour = frozenset()
    return [_ligne_relais(dossier, i, perimees, sensibles, certifiees_a_jour, regles) for i in ids]


def _lignes_supports(artefacts: object, titres: bool = True) -> list[str]:
    """Une ligne par support, sa dernière version, du plus récent au plus ancien ; sans son
    titre (texte libre) si `titres` est faux."""
    dernieres: dict[str, dict[str, Any]] = {}
    for fiche in artefacts if isinstance(artefacts, list) else []:
        if not isinstance(fiche, dict) or not isinstance(fiche.get("support"), str):
            continue
        version = fiche.get("version")
        ancienne = dernieres.pop(fiche["support"], None)
        if (
            ancienne is not None
            and isinstance(version, int)
            and isinstance(ancienne.get("version"), int)
            and ancienne["version"] > version
        ):
            fiche = ancienne
        dernieres[fiche["support"]] = fiche
    lignes = []
    for fiche in reversed(list(dernieres.values())):
        titre = _une_ligne(fiche.get("titre") or "", LONGUEUR_TITRE) if titres else ""
        titre = titre or "(sans titre)"
        support = _une_ligne(fiche["support"], LONGUEUR_ID)
        version = fiche.get("version")
        ligne = f"- {titre} ({support}, v{version if isinstance(version, int) else '?'})"
        confiance = supports.CONFIANCES_LISIBLES.get(str(fiche.get("confiance")))
        lignes.append(f"{ligne}, {confiance}" if confiance else ligne)
    return lignes


def _lignes_notes(messages: Sequence[object], annulees: Collection[str] = ()) -> list[str]:
    """Les notes que `memoriser` a écrites pendant le fil : l'outil a réussi. Une note refusée, en
    attente de validation ou annulée depuis (`annulees`, ids d'appel, spec 92) n'y est pas."""
    notes: dict[str, str] = {}
    for message in messages:
        for appel in _appels(message):
            args = appel.get("args")
            if appel.get("name") == "memoriser" and isinstance(args, dict):
                note = args.get("note")
                if isinstance(appel.get("id"), str) and isinstance(note, str):
                    notes[appel["id"]] = note
    return [
        f"- {_une_ligne(notes[identifiant], LONGUEUR_NOTE)}"
        for message in messages
        if _genre(message) == "tool"
        and _reussi(message)
        and isinstance(identifiant := _champ(message, "tool_call_id"), str)
        and identifiant in notes
        and identifiant not in annulees
    ]


def _couper(texte: str, limite: int) -> str:
    return texte if len(texte) <= limite else texte[: limite - 1] + "…"


def _lignes_demandes(messages: Sequence[object]) -> list[str]:
    """Les `DEMANDES_DU_RELAIS` derniers messages de l'utilisateur, tels quels, entre guillemets
    (des citations, pas des messages), chacun en une ligne et coupé à `LONGUEUR_DEMANDE`."""
    textes = [_une_ligne(_texte(m)) for m in messages if _genre(m) == "human"]
    textes = [t for t in textes if t]
    nombre = max(int(config.DEMANDES_DU_RELAIS), 0)
    return [f"- « {_couper(t, LONGUEUR_DEMANDE)} »" for t in (textes[-nombre:] if nombre else [])]


def _lignes_resume(dossier: Path, etat: dict[str, Any]) -> list[str]:
    """Spec 54, option coupée : les lignes du résumé, recontrôlées ici (il a pu passer par
    l'interface). Sans réglage, sans résumé ou sans ligne gardée : aucune."""
    if not config.RESUME_PAR_MODELE or not isinstance(etat.get("resume"), dict):
        return []
    gardees, _ = controler_resume(dossier, etat.get("analyses_du_fil") or [], etat["resume"])
    return [f"- {ligne}" for ligne in gardees["decisions"]] + [
        f"- {MENTION_QUESTION}{ligne}" for ligne in gardees["questions_ouvertes"]
    ]


def _section(intitule: str, lignes: Sequence[str]) -> list[str]:
    return [intitule, *lignes] if lignes else []


def _rendre(
    entete: str,
    analyses: Sequence[str],
    omises: int,
    blocs: Sequence[tuple[str, Sequence[str]]],
) -> str:
    lignes_analyses = list(analyses)
    if omises:
        lignes_analyses.append(f"- … et {omises} autre{'s' if omises > 1 else ''}.")
    corps = _section(INTITULE_ANALYSES, lignes_analyses)
    for intitule, lignes in blocs:
        corps += _section(intitule, lignes)
    return "\n".join([entete, "", *corps]) if corps else entete


def relais(racine: Path, projet: str, etat: dict[str, Any]) -> str:
    """Le relais d'un fil vers un fil neuf, écrit par le code, sans modèle (spec 54).

    `etat` : l'état du fil (`messages`, objets ou dicts, `analyses_du_fil`, `artefacts`), plus
    `titre` et `date` facultatifs et, option coupée, `resume`. Analyses du fil (20 au plus, les
    plus récentes d'abord ; périmées et certifiées marquées), supports (dernière version et
    confiance), notes approuvées, dernières demandes ; aucun texte de l'assistant, aucun
    résultat d'outil, aucune valeur de cellule. Sous `MAX_RELAIS_CARACTERES` : les analyses les
    plus anciennes sont comptées, puis, en dernier recours, les plus vieilles demandes, le
    résumé, les notes et les supports cèdent, et le texte est coupé. Projet inconnu :
    `ErreurProjet`."""
    dossier = projet_existant(racine, projet)
    # Aucune valeur d'une colonne sensible (contrat du moment) : le texte rendu passe par le
    # masquage des messages (`•••`, jamais plus long que la valeur, le plafond tient). Valeurs
    # illisibles (source qui ne se lit pas, ou panne) : échec fermé, les textes libres (titre
    # du fil, descriptions des analyses, notes, demandes) ne sont pas repris. Spec 111 : une analyse
    # du fil a pu garder une valeur que sa source a perdue.
    ids = _ids_du_fil(etat.get("analyses_du_fil"))
    regles = middleware.regles_des_analyses(dossier, ids)
    lisible = not regles.illisible
    messages = etat.get("messages")
    messages = messages if isinstance(messages, list) else []
    titre = _une_ligne(etat.get("titre") or "", LONGUEUR_TITRE) or "sans titre"
    jour = _une_ligne(etat.get("date") or "", 20) or middleware.aujourd_hui().isoformat()
    entete = (
        f"Suite de la conversation « {titre} » ({jour})."
        if lisible
        else f"Suite de la conversation ({jour})."
    )
    analyses = _lignes_analyses(dossier, ids, regles if lisible else None)
    supports_ = _lignes_supports(etat.get("artefacts"), titres=lisible)
    suivis = etat.get("enregistrements")
    annulees = {
        appel
        for appel, suivi in (suivis if isinstance(suivis, dict) else {}).items()
        if isinstance(suivi, dict) and enregistrements.retires(racine, projet, {appel: suivi})
    }
    notes = _lignes_notes(messages, annulees) if lisible else []
    demandes = _lignes_demandes(messages) if lisible else []
    resume = _lignes_resume(dossier, etat)  # `controler_resume` n'en garde aucune si illisible
    plafond = max(int(config.MAX_RELAIS_CARACTERES), 0)
    texte = _ajuster(entete, analyses, supports_, notes, demandes, resume, plafond)
    return regles.texte(texte) if lisible else texte


def _ajuster(
    entete: str,
    analyses: list[str],
    supports_: list[str],
    notes: list[str],
    demandes: list[str],
    resume: list[str],
    plafond: int,
) -> str:
    """Le relais rendu sous `plafond` (voir `relais`)."""

    def blocs() -> list[tuple[str, Sequence[str]]]:
        return [
            (INTITULE_SUPPORTS, supports_),
            (INTITULE_NOTES, notes),
            (INTITULE_DEMANDES, demandes),
            (INTITULE_RESUME, resume),
        ]

    for gardees in range(min(len(analyses), MAX_ANALYSES_RELAIS), -1, -1):
        texte = _rendre(entete, analyses[:gardees], len(analyses) - gardees, blocs())
        if len(texte) <= plafond:
            return texte
    # Dernier recours (plafond très bas) : ce qui cède, dans l'ordre, sans analyse listée.
    for liste in (demandes, resume, notes, supports_):
        while liste:
            liste.pop(0)
            texte = _rendre(entete, [], len(analyses), blocs())
            if len(texte) <= plafond:
                return texte
    texte = _rendre(entete, [], len(analyses), blocs())
    return texte if len(texte) <= plafond else _couper(texte, plafond) if plafond else ""


def preparer_relais(racine: Path, projet: object, fil: object) -> str:
    """Action `preparer_relais` du graphe `projet` : `relais` sur l'état du fil reçu (un objet,
    tel que l'interface le lit dans le fil quitté). Projet ou fil invalide : `ErreurProjet`."""
    if not isinstance(projet, str) or not RE_PROJET.fullmatch(projet):
        raise ErreurProjet("Projet inconnu.")
    if not isinstance(fil, dict):
        raise ErreurProjet("Fil invalide : l'état du fil est attendu.")
    return relais(racine, projet, fil)
