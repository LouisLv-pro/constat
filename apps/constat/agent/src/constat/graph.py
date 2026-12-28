"""Graphe `agent` (spec 02). `make_graph` est le point d'entrée déclaré dans `langgraph.json`.

`create_agent` (décision 0001) avec cinq outils et des middlewares, dans cet ordre :
erreurs du modèle classées (spec 09), garde d'entrée et budget, garde de périmètre (Jev), skill
appelé par `/nom` (spec 18), agent de l'utilisateur (spec 20), modèle du fil ou du projet et
niveau de raisonnement (spec 33), modèle par défaut créé au premier appel (spec 09, serveur
seulement), choix des documents du tour (spec 17), plafonds d'appels par tour (messages en
français), élagage des aperçus anciens (spec 54), contexte du projet, plafond du contexte d'un
appel (spec 54), compteur de tokens et d'usage (spec 33), validation humaine de
`memoriser` et `enregistrer` (selon le cas, spec 92), reprise d'un appel d'outil illisible
(spec 97), fin du tour sur une
erreur du modèle (spec 09).
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Checkpointer

from constat import cles, compositeur, config, connexions, fournisseurs, modeles
from constat.agents import CacheModeles
from constat.compaction import Compaction
from constat.decisions import creer_classifieur
from constat.middleware import (
    OUTILS_ENREGISTREMENT,
    AgentUtilisateur,
    AppelSkill,
    ChoixDocuments,
    ChoixModele,
    CompteurTokens,
    ContexteProjet,
    ControleConversation,
    ErreurModele,
    FinSurErreur,
    GardePerimetre,
    GardeProjet,
    GardeSensible,
    ModeleACreer,
    ModeleDiffere,
    PlafondAppelsModele,
    PlafondAppelsOutils,
    PlafondContexte,
    PreparationEnregistrements,
    RepriseAppelIllisible,
    ValidationMemoriser,
    carte_demandee,
)
from constat.prompts import SYSTEM_PROMPT
from constat.state import EtatConstat
from constat.tools import creer_outils
from constat.traces import brancher_masquage


def build_agent(
    model: BaseChatModel | Callable[[], BaseChatModel],
    checkpointer: Checkpointer = None,
    racine: Path | None = None,
    classifieur: Any = None,
) -> CompiledStateGraph:
    """Assemble l'agent autour d'un modèle. Les tests y passent un faux modèle et `racine`.

    `model` peut aussi être une fonction qui le crée : elle n'est appelée qu'au premier appel
    qui se sert du modèle par défaut (spec 09, `ModeleDiffere`). Les plafonds et seuils sont lus
    dans `config` ici, à la construction (les tests les modifient avant). `classifieur` (Jev,
    spec 05) active la garde de périmètre ; `None` la coupe.
    """
    dossier = Path(racine) if racine is not None else Path(config.DATA_DIR)
    crees = CacheModeles(dossier)  # modèles d'un agent, du fil ou du projet, un par `id` (spec 33)
    differe: list[AgentMiddleware[Any, Any, Any]] = []
    defaut: Callable[[], BaseChatModel]
    if isinstance(model, BaseChatModel):
        instance = model
        defaut = lambda: instance  # noqa: E731
    else:
        substitut = ModeleACreer()
        paresseux = ModeleDiffere(substitut, model)
        differe.append(paresseux)
        defaut = (
            paresseux.modele
        )  # le même modèle créé une fois, pour la conversation et le compositeur
        model = substitut
    # Spec 09 : `ErreurModele` en premier (remise à zéro avant les gardes, `wrap_model_call`
    # extérieur à tous, création d'un modèle comprise) ; `FinSurErreur` en dernier.
    # Spec 34 : `GardeSensible` juste après `GardeProjet`, avant toute décision (Jev) ou création
    # de modèle : un projet sensible sans modèle local ou traces coupées répond un texte fixe.
    middlewares: list[AgentMiddleware[Any, Any, Any]] = [
        ErreurModele(),
        GardeProjet(dossier),
        GardeSensible(dossier),
    ]
    if classifieur is not None:
        middlewares.append(
            GardePerimetre(
                classifieur, config.SEUIL_HORS_SUJET, config.MIN_CARACTERES_GARDE, dossier
            )
        )
    middlewares += [
        # Spec 18 : `/nom` en tête du message, après les gardes (qui lisent le message entier)
        # et avant le choix des documents (un skill inconnu ne consulte pas Jev). Son
        # `wrap_model_call`, extérieur à celui du contexte, ajoute les consignes à chaque appel.
        AppelSkill(dossier),
        # Spec 20 : agent de l'utilisateur, après `/nom` (un skill tapé l'emporte sur le sien).
        # Il restreint les outils, choisit le modèle et refuse un outil retiré.
        AgentUtilisateur(dossier, crees),
        # Spec 33 : modèle du fil ou du projet (même cache, un modèle par `id`) et niveau de
        # raisonnement ; un modèle refusé répond un message fixe, sans appel.
        ChoixModele(dossier, crees),
        # Spec 09 : modèle par défaut créé au premier appel, intérieur à `AgentUtilisateur` et à
        # `ChoixModele` (un appel avec un autre modèle ne le crée pas). Ne change pas les messages.
        *differe,
        # Spec 17 : documents du tour, choisis une fois après les gardes (mentions, puis Jev).
        ChoixDocuments(dossier, classifieur, config.MIN_CARACTERES_GARDE),
        PlafondAppelsModele(run_limit=config.MAX_APPELS_MODELE_PAR_TOUR, exit_behavior="end"),
        PlafondAppelsOutils(run_limit=config.MAX_APPELS_OUTILS_PAR_TOUR, exit_behavior="end"),
        # Spec 23 : la queue du tour se calcule ici, en `before_agent`, après les gardes et le
        # choix des documents. Le contexte avant le compteur : l'estimation des tokens (sans
        # usage rapporté) voit alors la tête et la queue, comme le modèle. Son
        # `wrap_model_call`, intérieur à celui d'`AgentUtilisateur`, sait le modèle de l'appel
        # (point de cache) ; intérieur à celui d'`AppelSkill`, il place la queue avant les
        # consignes du skill.
        # Spec 54 : élagage des aperçus anciens, décidé en `before_agent`, appliqué à l'envoi ;
        # extérieur à `ContexteProjet` : la tête et la queue ne sont jamais touchées.
        Compaction(dossier),
        ContexteProjet(dossier),
        # Spec 54 : plafond du contexte d'un appel, mesuré sur la requête entière (tête, queue,
        # aperçus après élagage) ; extérieur au compteur : un appel bloqué n'est pas compté.
        PlafondContexte(dossier),
        CompteurTokens(dossier),
        # Décision 0003 : `memoriser` et `enregistrer` écrivent hors de `analyses/` et `supports/` :
        # validation humaine, approuver ou refuser. L'interruption exige un point de reprise (le
        # serveur LangGraph en fournit un) ; sans lui, l'agent marche tant qu'aucune carte n'est
        # demandée. Spec 92 (décision 0028) : la carte n'est demandée que selon le cas, choisi par
        # `PreparationEnregistrements`. Un appel déjà refusé (outil retiré par l'agent de
        # l'utilisateur) ne sera pas exécuté : pas de validation.
        # Spec 32 : la décision de l'utilisateur est notée au journal du projet.
        ValidationMemoriser(
            dossier,
            interrupt_on={
                nom: {"allowed_decisions": ["approve", "reject"], "when": carte_demandee}
                for nom in OUTILS_ENREGISTREMENT
            },
        ),
        # Spec 92 : après la validation dans la liste, donc son `after_model` passe avant elle.
        # Spec 114 : Jev y compare une note ou un événement à ceux du projet.
        PreparationEnregistrements(dossier, classifieur),
        # Spec 40 : nombres de la réponse finale, signalés (`after_model`, après un vrai appel
        # au modèle seulement). Avant `FinSurErreur` : après un échec du modèle, rien n'est lu.
        ControleConversation(dossier),
        # Spec 97 : un appel d'outil au JSON illisible rappelle le modèle au lieu de finir le tour.
        RepriseAppelIllisible(),
        # Spec 09 : dernier, son `after_model` passe le premier et arrête le tour après un
        # appel en échec, avant que plafonds et validation ne revoient l'`AIMessage` précédent.
        FinSurErreur(),
    ]
    return create_agent(
        model,
        tools=creer_outils(dossier, classifieur, compositeur.FabriqueModeles(defaut, crees)),
        system_prompt=SYSTEM_PROMPT,
        state_schema=EtatConstat,
        middleware=middlewares,
        checkpointer=checkpointer,
    )


def make_graph() -> CompiledStateGraph:
    """Agent réel, pour le serveur et les evals. Le modèle exige sa clé d'API dès sa création :
    il n'est créé ni à l'import ni ici, mais au premier appel (`creer_modele`, spec 09).
    Pas de checkpointer : le serveur LangGraph (`langgraph dev`) fournit la persistance.
    """
    cles.charger()  # spec 59 : clés du trousseau en place (sans effet si le lifespan l'a fait)
    brancher_masquage()  # traces LangSmith : `contenu_b64` et `html` masqués (spec 07)
    # Jev ne se crée qu'ici : sans clé ou décisions coupées, `None` (la garde est coupée).
    return build_agent(creer_modele, racine=Path(config.DATA_DIR), classifieur=creer_classifieur())


def creer_modele() -> BaseChatModel:
    """Le modèle par défaut (`config.MODEL`). Appelé au premier envoi, pas par `make_graph` :
    sans clé, le graphe se construit et un fil se relit ; l'envoi rend `cle_absente` (spec 09)."""
    # Spec 34 et 72 : `MODEL` peut être le modèle d'un fournisseur compatible.
    # Spec 81 : le plafond effectif, borné par la sortie maximale et la moitié de la fenêtre.
    max_tokens = modeles.plafond_sortie_du_modele(config.MODEL, config.MAX_TOKENS_SORTIE)
    trouve = fournisseurs.trouver_compatible(Path(config.DATA_DIR), config.MODEL)
    if trouve is not None:
        return connexions.creer_modele(*trouve, max_tokens=max_tokens)
    return init_chat_model(config.MODEL, max_tokens=max_tokens)
