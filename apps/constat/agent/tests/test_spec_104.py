"""Spec 104 (décision 0033) : la file des runs est réveillée par l'arrivée d'un run."""

import asyncio
import threading
import time
from collections.abc import AsyncIterator
from typing import Any, ClassVar

import pytest

from constat import config, file_reactive

SOMMEIL_S = 0.5


def _file() -> Any:
    """Une file de la forme de `langgraph_runtime_inmem.ops.Runs` : elle dort avant de regarder, et
    ne voit pas un run arrivé pendant ce sommeil."""

    class Runs:
        en_attente: ClassVar[list[tuple[float, str]]] = []

        @staticmethod
        async def put(nom: str) -> str:
            Runs.en_attente.append((time.monotonic(), nom))
            return nom

        @staticmethod
        async def next(wait: bool, limit: int = 1) -> AsyncIterator[str]:
            maintenant = time.monotonic()
            await asyncio.sleep(SOMMEIL_S if wait else 0)
            for depose, nom in list(Runs.en_attente)[:limit]:
                if depose < maintenant:
                    Runs.en_attente.remove((depose, nom))
                    yield nom

    return Runs


async def _prochain(runs: Any) -> tuple[list[str], float]:
    debut = time.monotonic()
    return [nom async for nom in runs.next(wait=True)], time.monotonic() - debut


def test_un_run_depose_pendant_l_attente_est_pris_sans_attendre_le_prochain_regard() -> None:
    runs = _file()
    assert file_reactive.brancher(runs)

    async def scenario() -> tuple[list[str], float]:
        attente = asyncio.create_task(_prochain(runs))
        await asyncio.sleep(0.05)
        await runs.put("tour")
        return await attente

    pris, duree = asyncio.run(scenario())
    assert pris == ["tour"]
    assert duree < SOMMEIL_S / 2


def test_un_run_depose_depuis_une_autre_boucle_reveille_la_file() -> None:
    """Le serveur dépose dans sa boucle principale ; la file peut tourner dans un autre fil."""
    runs = _file()
    file_reactive.brancher(runs)
    rendu: list[tuple[list[str], float]] = []
    fil = threading.Thread(target=lambda: rendu.append(asyncio.run(_prochain(runs))))
    fil.start()
    time.sleep(0.1)
    asyncio.run(runs.put("tour"))
    fil.join(timeout=5)
    assert rendu[0][0] == ["tour"]
    assert rendu[0][1] < SOMMEIL_S * 0.8


def test_un_run_depose_entre_deux_regards_n_attend_pas() -> None:
    runs = _file()
    file_reactive.brancher(runs)

    async def scenario() -> tuple[list[str], float]:
        assert [nom async for nom in runs.next(wait=False)] == []
        await runs.put("tour")
        await asyncio.sleep(0.001)
        return await _prochain(runs)

    pris, duree = asyncio.run(scenario())
    assert pris == ["tour"]
    assert duree < SOMMEIL_S / 2


def test_sans_nouveau_run_la_file_regarde_encore_au_bout_du_delai() -> None:
    """Un run remis en attente sans passer par `put` (une reprise) est vu comme avant."""
    runs = _file()
    file_reactive.brancher(runs)

    async def scenario() -> tuple[list[str], float]:
        attente = asyncio.create_task(_prochain(runs))
        await asyncio.sleep(0.05)
        runs.en_attente.append((time.monotonic(), "reprise"))
        return await attente

    pris, duree = asyncio.run(scenario())
    assert pris == ["reprise"]
    assert duree >= SOMMEIL_S * 0.9


def test_les_runs_gardent_leur_ordre_et_le_plafond_demande() -> None:
    runs = _file()
    file_reactive.brancher(runs)

    async def scenario() -> list[list[str]]:
        for nom in ("a", "b", "c"):
            await runs.put(nom)
        await asyncio.sleep(0.001)
        return [[nom async for nom in runs.next(wait=True, limit=2)] for _ in range(2)]

    assert asyncio.run(scenario()) == [["a", "b"], ["c"]]


def test_une_file_d_une_autre_forme_reste_intacte() -> None:
    class Autre:
        @staticmethod
        async def put(nom: str) -> str:
            return nom

        @staticmethod
        async def next(attente: float) -> AsyncIterator[str]:
            yield str(attente)

    avant = Autre.next
    assert not file_reactive.brancher(Autre)
    assert Autre.next is avant


def test_le_reglage_coupe_le_reveil(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "FILE_REACTIVE", False)
    runs = _file()
    avant = runs.next
    assert not file_reactive.brancher(runs)
    assert runs.next is avant


def test_la_file_installee_a_encore_la_forme_attendue() -> None:
    """Rouge après une mise à jour de `langgraph-runtime-inmem` : relire la décision 0033."""
    ops = pytest.importorskip("langgraph_runtime_inmem.ops")
    assert file_reactive.forme_connue(ops.Runs)
