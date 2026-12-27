"""Réveil de la file des runs (spec 104, décision 0033).

`langgraph dev` dort 500 ms entre deux regards sur sa file, et ne voit pas un run arrivé pendant ce
sommeil : chaque écriture et chaque début de tour attend de 500 à 1 000 ms. `brancher` enveloppe
`Runs.put` (qui signale) et `Runs.next` (qui attend le signal, 500 ms au plus). L'ordre des runs et leur
nombre à la fois ne changent pas. Une file d'une autre forme est laissée intacte.
"""

import asyncio
import contextlib
import inspect
import sys
from collections.abc import AsyncIterator
from typing import Any

from constat import config

MODULE = "langgraph_runtime_inmem.ops"
DELAI_S = 0.5  # le regard de secours, celui de la bibliothèque


class _Reveil:
    """Signal d'une boucle asynchrone à une autre, sans verrou.

    `signaler` pose la marque, puis réveille ; `attendre` s'inscrit, puis compare la marque. Quel que
    soit l'entrelacement, un signal est vu par l'un ou par l'autre."""

    def __init__(self) -> None:
        self.marque = object()
        self._attentes: set[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = set()

    def signaler(self) -> None:
        self.marque = object()
        for boucle, evenement in tuple(self._attentes):
            with contextlib.suppress(RuntimeError):  # boucle fermée : plus personne n'attend
                boucle.call_soon_threadsafe(evenement.set)

    async def attendre(self, vue: object) -> None:
        evenement = asyncio.Event()
        inscription = (asyncio.get_running_loop(), evenement)
        self._attentes.add(inscription)
        try:
            if self.marque is vue:
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(DELAI_S):
                        await evenement.wait()
        finally:
            self._attentes.discard(inscription)


def forme_connue(runs: Any) -> bool:
    """La file a-t-elle les deux fonctions attendues, avec leurs paramètres ?"""
    suivant, deposer = getattr(runs, "next", None), getattr(runs, "put", None)
    return (
        inspect.isasyncgenfunction(suivant)
        and list(inspect.signature(suivant).parameters) == ["wait", "limit"]
        and inspect.iscoroutinefunction(deposer)
    )


def brancher(runs: Any = None) -> bool:
    """Enveloppe la file du serveur. Faux, et rien de changé : réglage coupé, autre serveur que
    `langgraph dev`, ou file d'une autre forme."""
    if runs is None:
        runs = getattr(sys.modules.get(MODULE), "Runs", None)
    if not config.FILE_REACTIVE or runs is None or not forme_connue(runs):
        return False
    suivant_d_origine, deposer_d_origine = runs.next, runs.put
    reveil = _Reveil()
    vue = reveil.marque  # la dernière marque connue au moment d'un regard

    async def deposer(*args: Any, **options: Any) -> Any:
        depose = await deposer_d_origine(*args, **options)
        reveil.signaler()
        return depose

    async def suivant(wait: bool, limit: int = 1) -> AsyncIterator[Any]:
        nonlocal vue
        if wait:
            await reveil.attendre(vue)
        vue = reveil.marque
        async for run in suivant_d_origine(False, limit):
            yield run

    runs.put, runs.next = staticmethod(deposer), staticmethod(suivant)
    return True
