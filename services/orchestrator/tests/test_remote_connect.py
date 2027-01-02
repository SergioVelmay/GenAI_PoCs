"""El worker con especialistas A2A conecta con todos a la vez: su arranque espera al más lento, no a
la suma de los tres. Sin red: cada conexión la controla el test."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import httpx
import pytest

from genaipocs_core.config import Settings
from genaipocs_core.domain import Specialist
from orchestrator import bootstrap
from orchestrator.remote import RemoteSpecialist, RemoteSpecialistError

REFUNDS, CREATIVE, KNOWLEDGE = Specialist.REFUNDS, Specialist.CREATIVE, Specialist.KNOWLEDGE
WANTED = [REFUNDS, CREATIVE, KNOWLEDGE]
SETTINGS = Settings(_env_file=None)

type Connect = Callable[[Specialist], Awaitable[None]]


class FakeRemote:
    def __init__(self, specialist: Specialist, closed: list[Specialist]) -> None:
        self.specialist = specialist
        self._closed = closed

    async def close(self) -> None:
        self._closed.append(self.specialist)


class World:
    """Qué se ha abierto y cerrado, con `connect` en manos de cada test."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, connect: Connect) -> None:
        self.clients: list[httpx.AsyncClient] = []
        self.closed: list[Specialist] = []

        async def fake(
            specialist: Specialist, base_url: str, http: httpx.AsyncClient
        ) -> FakeRemote:
            self.clients.append(http)
            await connect(specialist)
            return FakeRemote(specialist, self.closed)

        async def token() -> str:
            return "token"

        monkeypatch.setattr(RemoteSpecialist, "connect", fake)
        monkeypatch.setattr(bootstrap, "a2a_token_source", lambda *_: token)

    def all_clients_closed(self) -> bool:
        return len(self.clients) == len(WANTED) and all(c.is_closed for c in self.clients)


async def test_connects_to_every_specialist_at_the_same_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Nadie pasa hasta que están los tres: en serie, el primero esperaría para siempre.
    barrier = asyncio.Barrier(len(WANTED))

    async def connect(_: Specialist) -> None:
        await barrier.wait()

    World(monkeypatch, connect)
    async with asyncio.timeout(5), bootstrap.open_remote_specialists(SETTINGS, WANTED) as remotes:
        assert list(remotes) == WANTED


async def test_the_order_of_the_answers_changes_neither_the_result_nor_the_closing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answered: list[Specialist] = []
    ready = {specialist: asyncio.Event() for specialist in WANTED}
    ready[KNOWLEDGE].set()

    async def connect(specialist: Specialist) -> None:
        await ready[specialist].wait()
        answered.append(specialist)
        if (position := WANTED.index(specialist)) > 0:
            ready[WANTED[position - 1]].set()

    world = World(monkeypatch, connect)
    async with asyncio.timeout(5), bootstrap.open_remote_specialists(SETTINGS, WANTED) as remotes:
        assert answered == [KNOWLEDGE, CREATIVE, REFUNDS]
        assert [remote.specialist for remote in remotes.values()] == WANTED

    assert world.closed == [KNOWLEDGE, CREATIVE, REFUNDS]  # Al revés de como se pidieron.
    assert world.all_clients_closed()


async def test_one_failure_cancels_the_rest_closes_everything_and_names_the_specialist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cancelled: list[Specialist] = []
    waiting = asyncio.Event()

    async def connect(specialist: Specialist) -> None:
        if specialist is REFUNDS:
            return
        if specialist is CREATIVE:
            await waiting.wait()
            raise httpx.ReadTimeout("")  # httpx no siempre pone texto.
        waiting.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.append(specialist)
            raise

    world = World(monkeypatch, connect)
    with pytest.raises(RemoteSpecialistError, match=r"^creative: ReadTimeout") as caught:
        async with asyncio.timeout(5), bootstrap.open_remote_specialists(SETTINGS, WANTED):
            pytest.fail("No debe abrirse con un especialista caído.")

    assert isinstance(caught.value.__cause__, httpx.ReadTimeout)
    assert cancelled == [KNOWLEDGE]
    assert world.all_clients_closed()


async def test_simultaneous_failures_are_all_named(monkeypatch: pytest.MonkeyPatch) -> None:
    barrier = asyncio.Barrier(len(WANTED))

    async def connect(specialist: Specialist) -> None:
        await barrier.wait()
        if specialist is not CREATIVE:
            raise httpx.ConnectError("sin respuesta")

    world = World(monkeypatch, connect)
    with pytest.raises(RemoteSpecialistError) as caught:
        async with asyncio.timeout(5), bootstrap.open_remote_specialists(SETTINGS, WANTED):
            pytest.fail("No debe abrirse con especialistas caídos.")

    assert "refunds: ConnectError" in str(caught.value)
    assert "knowledge: ConnectError" in str(caught.value)
    assert world.all_clients_closed()
