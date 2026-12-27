"""Réflexion d'un modèle d'Anthropic en direct (spec 58, décision 0017).

Depuis Haiku 5.5, Sonnet 5.5 et Opus 5.5, un bloc de réflexion n'est valide que si tout ce qui
le précède (prompt système, outils, messages) est ce que le modèle a reçu en le produisant. La
queue du tour (décision 0008) change ce préfixe à chaque tour : les blocs des tours passés sont
donc refusés (400). Deux réponses, toutes deux sur la requête envoyée, jamais sur le fil gardé :

- `sans_reflexion_passee` : les blocs des tours passés ne sont pas renvoyés ;
- `reglages_de_liaison` : l'API écarte elle-même un bloc devenu invalide pendant un tour.

Sans effet de bord : ni fichier, ni réglage, ni modèle. L'appelant (`ContexteProjet`) décide
quand les appliquer.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

TYPES_REFLEXION = frozenset({"thinking", "redacted_thinking"})
# Spec 107 : blocs qui ne répondent rien à l'utilisateur (un bloc de texte se juge à son texte).
# `reasoning` : la réflexion dans le format commun de LangChain.
TYPES_SANS_REPONSE = TYPES_REFLEXION | {"reasoning", "text"}
FOURNISSEUR = "anthropic:"
BETA_LIAISON = "thinking-binding-controls-2026-08-01"
LIAISON = {"prefix_mismatch_behavior": "drop_block"}


def concerne(modele: object) -> bool:
    """Vrai pour un modèle d'Anthropic appelé en direct, seul fournisseur concerné."""
    return isinstance(modele, str) and modele.startswith(FOURNISSEUR)


def _est_reflexion(bloc: object) -> bool:
    return isinstance(bloc, dict) and bloc.get("type") in TYPES_REFLEXION


def sans_reflexion_passee(messages: Sequence[AnyMessage]) -> list[AnyMessage]:
    """Les mêmes messages, sans les blocs de réflexion des réponses placées avant le dernier
    message de l'utilisateur. Les réponses du tour en cours gardent les leurs (l'API les exige
    pendant une suite d'appels d'outils). Une réponse touchée est une copie : les messages
    reçus ne sont jamais modifiés. Une réponse faite seulement de réflexion reste, vide."""
    dernier = next(
        (i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], HumanMessage)),
        None,
    )
    if dernier is None:
        return list(messages)
    sortie: list[AnyMessage] = []
    for rang, message in enumerate(messages):
        if (
            rang < dernier
            and isinstance(message, AIMessage)
            and isinstance(message.content, list)
            and any(_est_reflexion(bloc) for bloc in message.content)
        ):
            contenu = [bloc for bloc in message.content if not _est_reflexion(bloc)]
            sortie.append(message.model_copy(update={"content": contenu}))
        else:
            sortie.append(message)
    return sortie


def reglages_de_liaison(model_settings: Mapping[str, Any]) -> dict[str, Any]:
    """Les réglages de l'appel, plus la liaison (`drop_block`) et son en-tête bêta, une seule
    fois et après les en-têtes déjà demandés. Les autres réglages sont gardés."""
    betas = [b for b in model_settings.get("betas") or [] if b != BETA_LIAISON]
    return {
        **model_settings,
        "thinking": {"type": "adaptive", "block_binding": dict(LIAISON)},
        "betas": [*betas, BETA_LIAISON],
    }
