"""Ritmo de las evals con coste: reloj inyectado, sin esperas reales."""

from __future__ import annotations

import asyncio
import heapq
import itertools
from decimal import Decimal

import pytest

from genaipocs_core.adapters import llm_factory
from genaipocs_core.adapters.memory import FakeLLM
from genaipocs_core.application.llm.gateway import FallbackLLM, NullTracer, SharedQuotaLLM
from genaipocs_core.config import LLMGatewaySettings, Settings
from genaipocs_core.ports import ChatMessage, LLMResponse, LLMTransientError, Role
from rag_evals import multiagent
from rag_evals.pacing import EvenRateLimiter, paced_settings

QUESTION = [ChatMessage(Role.USER, "¿Hay aparcamiento?")]


class VirtualTime:
    """Reloj que solo avanza cuando todas las tareas duermen: salta a la que antes despierta."""

    def __init__(self) -> None:
        self.now = 0.0
        self._sleepers: list[tuple[float, int, asyncio.Future[None]]] = []
        self._ids = itertools.count()

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        heapq.heappush(self._sleepers, (self.now + seconds, next(self._ids), future))
        await future

    async def run(self, *tasks: asyncio.Task[LLMResponse]) -> None:
        while not all(task.done() for task in tasks):
            for _ in range(20):
                await asyncio.sleep(0)
            if self._sleepers:
                self.now, _, future = heapq.heappop(self._sleepers)
                future.set_result(None)


class TimedLLM(FakeLLM):
    def __init__(self, script: list[str | Exception], time: VirtualTime) -> None:
        super().__init__(list(script))
        self.times: list[float] = []
        self._time = time

    async def complete(self, *args: object, **kwargs: object) -> LLMResponse:
        self.times.append(self._time.now)
        return await super().complete(*args, **kwargs)  # type: ignore[arg-type]


def paced(llm: TimedLLM, time: VirtualTime, limiter: EvenRateLimiter, key: str) -> SharedQuotaLLM:
    return SharedQuotaLLM(
        llm,
        limiter,
        key=key,
        requests_per_minute=20,
        tokens_per_minute=50_000,
        clock=time.clock,
        sleep=time.sleep,
    )


def gaps(times: list[float]) -> list[float]:
    return [later - earlier for earlier, later in itertools.pairwise(times)]


async def test_concurrent_calls_to_two_deployments_share_the_same_pace() -> None:
    time = VirtualTime()
    limiter = EvenRateLimiter(20, clock=time.clock)
    llm = TimedLLM(["ok"] * 30, time)
    strong, cheap = (paced(llm, time, limiter, key) for key in ("aws:strong", "aws:cheap"))

    calls = [asyncio.create_task(m.complete(QUESTION)) for _ in range(15) for m in (strong, cheap)]
    await time.run(*calls)

    assert len(llm.times) == 30
    assert min(gaps(llm.times)) >= 3.0 - 1e-6
    # Sin ráfaga inicial: ninguna ventana de un minuto pasa de la cuota.
    assert max(sum(t <= s < t + 60 - 1e-6 for s in llm.times) for t in llm.times) <= 20


async def test_the_retries_of_the_gateway_wait_their_turn() -> None:
    time = VirtualTime()
    llm = TimedLLM([LLMTransientError("503"), LLMTransientError("503"), "ok"], time)
    model = paced(llm, time, EvenRateLimiter(20, clock=time.clock), "aws:strong")

    call = asyncio.create_task(FallbackLLM([model], sleep=time.sleep).complete(QUESTION))
    await time.run(call)

    assert call.result().content == "ok"
    assert len(llm.times) == 3
    assert min(gaps(llm.times)) >= 3.0 - 1e-6


def test_a_paced_gateway_waits_instead_of_rejecting() -> None:
    settings = Settings(_env_file=None, llm_gateway=LLMGatewaySettings())

    result = paced_settings(settings, 20).llm_gateway

    assert (result.requests_per_minute, result.max_queue_seconds) == (20, None)
    assert settings.llm_gateway.max_queue_seconds == 10.0


def test_pace_needs_the_native_gateway_and_a_positive_rate() -> None:
    litellm = LLMGatewaySettings(engine="litellm")
    with pytest.raises(ValueError, match="native"):
        paced_settings(Settings(_env_file=None, llm_gateway=litellm), 20)
    with pytest.raises(ValueError, match="positivas"):
        EvenRateLimiter(0)


@pytest.mark.parametrize("pace", [None, 20])
def test_the_shared_gateway_is_only_paced_on_request(
    monkeypatch: pytest.MonkeyPatch, pace: int | None
) -> None:
    built: list[tuple[Settings, object]] = []

    def fake_build(settings: Settings, *, tracer: object, limiter: object = None) -> FakeLLM:
        built.append((settings, limiter))
        return FakeLLM([])

    monkeypatch.setattr(llm_factory, "build_gateway", fake_build)
    monkeypatch.setattr(llm_factory, "build_tracer", lambda _: NullTracer())
    monkeypatch.setenv("LLM_GATEWAY__ENGINE", "native")
    monkeypatch.setenv("LLM_GATEWAY__MAX_QUEUE_SECONDS", "10")

    multiagent.gateway(Decimal(1), requests_per_minute=pace)

    ((settings, limiter),) = built
    assert isinstance(limiter, EvenRateLimiter) is (pace is not None)
    assert settings.llm_gateway.max_queue_seconds == (10 if pace is None else None)
