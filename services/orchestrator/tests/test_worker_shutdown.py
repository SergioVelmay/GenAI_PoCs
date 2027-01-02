"""El worker se para con SIGTERM o si muere una escucha: cierra la cola, para el relay y deja vaciar
la telemetría."""

from __future__ import annotations

import asyncio
import signal
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from genaipocs_core.adapters.memory import InMemoryMessageBus, InMemoryOutbox
from genaipocs_core.ports import ListenerStoppedError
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
        try:
            yield resource
        finally:  # También con una cancelación, como los cierres de verdad.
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


async def test_the_deadline_covers_the_whole_close_not_only_its_first_step(
    started: tuple[asyncio.Event, list[str], dict[str, float]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Una cola colgada y una base de datos lenta a la vez: ni juntas pasan del plazo."""
    stop, closed, delays = started
    delays.update(bus=60, deps=2)
    monkeypatch.setattr(worker, "SHUTDOWN_SECONDS", 0.1)
    loop = asyncio.get_running_loop()

    begin = loop.time()
    await _run_until_stopped(stop)

    assert loop.time() - begin < 1
    assert closed == ["outbox"]


@pytest.fixture
def bus(
    started: tuple[asyncio.Event, list[str], dict[str, float]], monkeypatch: pytest.MonkeyPatch
) -> InMemoryMessageBus:
    """El bus del worker, a mano para simular que muere una de sus escuchas."""
    _, closed, delays = started
    memory = InMemoryMessageBus()

    @asynccontextmanager
    async def opened(*_: Any, **__: Any) -> AsyncIterator[InMemoryMessageBus]:
        yield memory
        await asyncio.sleep(delays.get("bus", 0))
        closed.append("bus")

    monkeypatch.setattr(worker, "open_message_bus", opened)
    return memory


async def test_a_dead_listener_closes_everything_and_fails(
    started: tuple[asyncio.Event, list[str], dict[str, float]], bus: InMemoryMessageBus
) -> None:
    _, closed, _ = started
    bus.listeners.fail("support.emails", PermissionError("sin permiso sobre la cola"))

    async with asyncio.timeout(5):
        with pytest.raises(ListenerStoppedError, match=r"support\.emails"):
            await worker.run(["triage", "relay"])

    assert closed == ["outbox", "bus", "deps"]


async def test_a_dead_listener_fails_even_if_the_close_hangs(
    started: tuple[asyncio.Event, list[str], dict[str, float]],
    bus: InMemoryMessageBus,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started[2]["bus"] = 60
    monkeypatch.setattr(worker, "SHUTDOWN_SECONDS", 0.05)
    bus.listeners.fail("support.emails", None)

    async with asyncio.timeout(5):
        with pytest.raises(ListenerStoppedError):
            await worker.run(["triage"])


async def test_with_both_at_once_sigterm_wins(
    started: tuple[asyncio.Event, list[str], dict[str, float]], bus: InMemoryMessageBus
) -> None:
    started[0].set()
    bus.listeners.fail("support.emails", None)

    async with asyncio.timeout(5):
        await worker.run(["triage"])


def test_the_process_ends_with_an_error_after_flushing_the_telemetry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flushed = list[bool]()

    async def run(_: list[str]) -> None:
        raise ListenerStoppedError("support.emails")

    monkeypatch.setattr("sys.argv", ["worker", "triage"])
    monkeypatch.setattr(worker, "run", run)
    monkeypatch.setattr(worker, "shutdown_telemetry", lambda: flushed.append(True))

    with pytest.raises(ListenerStoppedError):  # Sin capturar, Python sale con código 1.
        worker.main()
    assert flushed


def test_the_telemetry_is_flushed_before_waiting_for_what_is_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order, left = list[str](), set[asyncio.Task[None]]()

    async def hung_close() -> None:
        try:
            await asyncio.sleep(60)
        finally:
            order.append("pendiente cancelado")

    async def run(_: list[str]) -> None:
        left.add(asyncio.create_task(hung_close()))
        await asyncio.sleep(0)

    monkeypatch.setattr("sys.argv", ["worker", "relay"])
    monkeypatch.setattr(worker, "run", run)
    monkeypatch.setattr(worker, "shutdown_telemetry", lambda: order.append("telemetría"))

    worker.main()

    assert order == ["telemetría", "pendiente cancelado"]


def test_the_deadline_fits_in_the_shortest_grace_period() -> None:
    assert worker.SHUTDOWN_SECONDS < 10  # Cloud Run; ECS y Container Apps dan 30 s.
