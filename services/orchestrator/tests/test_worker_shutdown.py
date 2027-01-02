"""El worker se para con SIGTERM: cierra la cola, para el relay y deja vaciar la telemetría."""

from __future__ import annotations

import asyncio
import signal
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from genaipocs_core.adapters.memory import InMemoryMessageBus, InMemoryOutbox
from orchestrator import worker


class FakeLoop:
    def __init__(self, *, supported: bool = True) -> None:
        self.supported = supported
        self.handlers: dict[int, Callable[[], None]] = {}

    def add_signal_handler(self, sig: int, callback: Callable[[], None]) -> None:
        if not self.supported:
            raise NotImplementedError
        self.handlers[sig] = callback


async def test_sigterm_sets_the_stop_event() -> None:
    loop = FakeLoop()

    stop = worker.stop_on_sigterm(loop)  # type: ignore[arg-type]

    assert not stop.is_set()
    loop.handlers[signal.SIGTERM]()
    assert stop.is_set()


async def test_without_signal_support_it_still_runs() -> None:
    stop = worker.stop_on_sigterm(FakeLoop(supported=False))  # type: ignore[arg-type]

    assert not stop.is_set()


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> tuple[asyncio.Event, list[str], dict[str, float]]:
    """Worker con piezas falsas: la señal de parada, en qué orden se cierran y cuánto tardan."""
    stop, closed, delays = asyncio.Event(), list[str](), dict[str, float]()

    @asynccontextmanager
    async def opened(name: str, resource: Any) -> AsyncIterator[Any]:
        yield resource
        await asyncio.sleep(delays.get(name, 0))
        closed.append(name)

    async def subscribe(*_: Any, **__: Any) -> list[str]:
        return ["support.emails"]

    deps = (SimpleNamespace(llm=None), None)
    monkeypatch.setattr(worker, "stop_on_sigterm", lambda _: stop)
    monkeypatch.setattr(worker, "setup_observability", lambda *_, **__: None)
    monkeypatch.setattr(worker, "subscribe_workers", subscribe)
    monkeypatch.setattr(worker, "open_specialist_deps", lambda *_, **__: opened("deps", deps))
    monkeypatch.setattr(worker, "open_outbox", lambda *_: opened("outbox", InMemoryOutbox()))
    monkeypatch.setattr(
        worker, "open_message_bus", lambda *_, **__: opened("bus", InMemoryMessageBus())
    )
    return stop, closed, delays


async def _run_until_stopped(stop: asyncio.Event) -> None:
    running = asyncio.create_task(worker.run(["triage", "relay"]))
    done, _ = await asyncio.wait({running}, timeout=0.05)
    assert not done
    stop.set()
    async with asyncio.timeout(5):
        await running


async def test_the_queue_closes_before_what_the_cases_use(
    started: tuple[asyncio.Event, list[str], dict[str, float]],
) -> None:
    stop, closed, _ = started

    await _run_until_stopped(stop)

    # El relay, la cola y, al final, la base de datos y el modelo de los casos en curso.
    assert closed == ["outbox", "bus", "deps"]


async def test_a_slow_close_does_not_eat_the_time_to_flush_the_telemetry(
    started: tuple[asyncio.Event, list[str], dict[str, float]], monkeypatch: pytest.MonkeyPatch
) -> None:
    stop, closed, delays = started
    delays["bus"] = 60
    monkeypatch.setattr(worker, "SHUTDOWN_SECONDS", 0.05)

    await _run_until_stopped(stop)

    assert "bus" not in closed


def test_the_deadline_fits_in_the_shortest_grace_period() -> None:
    assert worker.SHUTDOWN_SECONDS < 10  # Cloud Run; ECS y Container Apps dan 30 s.
