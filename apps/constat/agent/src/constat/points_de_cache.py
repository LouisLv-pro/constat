"""Points de cache d'un modèle d'Anthropic en direct (spec 23, issue 134).

DeepSeek garde en cache tout préfixe déjà vu. Anthropic ne garde que ce qui précède un point
`cache_control` posé dans la requête, et ne le relit que si une requête suivante a un point à
moins de 20 blocs de là. Quatre points au plus par requête :

1. la fin de la tête, posée par `ContexteProjet` ;
2. la fin de l'historique du tour précédent (`marquer_l_historique`) : écrite au tour d'avant,
   relue même si ce tour a fait plus de 20 blocs ;
3. la fin de l'historique de ce tour, juste avant la queue du tour (même fonction) ;
4. le dernier bloc de la requête (`reglages_de_cache`) : chaque appel d'un tour relit le
   précédent en entier.

Sans effet de bord : ni fichier, ni réglage, ni modèle. L'appelant décide quand les poser.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

POINT = {"type": "ephemeral"}


def _avec_point(message: AnyMessage) -> AnyMessage | None:
    """Une copie du message, un point sur son dernier texte ; `None` sans texte. Un résultat
    d'outil n'est jamais marqué : la réponse qui le suit l'est."""
    if not isinstance(message, AIMessage | HumanMessage):
        return None
    contenu = message.content
    blocs: list[Any] = (
        [{"type": "text", "text": contenu}] if isinstance(contenu, str) else list(contenu)
    )
    for i in range(len(blocs) - 1, -1, -1):
        bloc = blocs[i]
        if not isinstance(bloc, dict) or bloc.get("type") != "text":
            continue
        # `langchain-anthropic` n'envoie pas un texte vide : son point serait perdu.
        if str(bloc.get("text") or "").strip():
            blocs[i] = {**bloc, "cache_control": dict(POINT)}
            return message.model_copy(update={"content": blocs})
    return None


def marquer_l_historique(messages: Sequence[AnyMessage], fin: int) -> list[AnyMessage]:
    """Les mêmes messages, avec un point en fin d'historique (`messages[:fin]`, `fin` : la place
    de la queue du tour) et un en fin d'historique du tour précédent (ce qui était avant sa
    demande). Un message sans texte laisse sa place à celui d'avant. Les messages reçus ne sont
    jamais modifiés."""
    sortie = list(messages)
    demande_precedente = next(
        (i for i in range(fin - 1, -1, -1) if isinstance(messages[i], HumanMessage)), 0
    )
    for borne in (fin, demande_precedente):
        for i in range(borne - 1, -1, -1):
            marque = _avec_point(messages[i])
            if marque is not None:
                sortie[i] = marque
                break
    return sortie


def reglages_de_cache(model_settings: Mapping[str, Any]) -> dict[str, Any]:
    """Les réglages de l'appel, plus le point automatique d'Anthropic sur le dernier bloc."""
    return {**model_settings, "cache_control": dict(POINT)}
