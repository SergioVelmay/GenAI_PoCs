"""Piezas de prueba del edge (sin red ni coste): asistente falso, tokens y cliente HTTP."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastmcp.server.auth.providers.jwt import RSAKeyPair
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.trace import TracerProvider

from edge_api.app import create_app
from edge_api.assistant import (
    Answer,
    AnswerChunk,
    AnswerMode,
    AssistantEvent,
    final_answer,
    replay,
)
from edge_api.cases import CaseBackend
from edge_api.identity import jwt_resolver
from edge_api.settings import EdgeSettings
from genaipocs_core.adapters.memory import (
    InMemoryCaseIntakeStore,
    InMemoryCaseStore,
    InMemoryOutbox,
    InMemoryRateLimiter,
)
from genaipocs_core.adapters.otel import QUIET_SPANS
from genaipocs_core.application.admission import AdmissionController, plan_rules
from genaipocs_core.application.online_eval import OnlineEvaluator
from genaipocs_core.application.semantic_cache import SemanticCache
from genaipocs_core.domain.admission import Caller, ClientPlan
from genaipocs_mcp.auth import StrictJWTVerifier

ISSUER, AUDIENCE = "https://auth.genaipocs.local", "api://genaipocs-edge"
KEYS = RSAKeyPair.generate()


class FakeAssistant:
    """Responde "Respuesta a: <pregunta>". En streaming, palabra a palabra; `fail_after` hace
    que falle tras ese número de trozos y `verified` marca la respuesta final."""

    def __init__(self) -> None:
        self.callers: list[Caller] = []
        self.arrivals: asyncio.Queue[None] = asyncio.Queue()
        self.gate: asyncio.Event | None = None
        self.error: Exception | None = None
        self.fail_after: int | None = None
        self.verified = True
        self.mode: AnswerMode = "extractive"

    async def answer(self, question: str, caller: Caller) -> Answer:
        return await final_answer(self.stream(question, caller))

    async def stream(self, question: str, caller: Caller) -> AsyncIterator[AssistantEvent]:
        self.callers.append(caller)
        self.arrivals.put_nowait(None)
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None and self.fail_after is None:
            raise self.error
        answer = Answer(
            f"Respuesta a: {question}",
            ("doc_1#0",),
            False,
            self.mode,
            verified=self.verified,
        )
        sent = 0
        async for event in replay(answer):
            if isinstance(event, AnswerChunk) and sent == self.fail_after:
                raise self.error or RuntimeError("corte")
            sent += 1
            yield event


def token(
    subject: str,
    *,
    plan: str | None = None,
    audience: str = AUDIENCE,
    claims: dict[str, str] | None = None,
) -> str:
    return KEYS.create_token(
        subject=subject,
        issuer=ISSUER,
        audience=audience,
        additional_claims={**(claims or {}), **({"plan": plan} if plan else {})} or None,
    )


def memory_cases(outbox: InMemoryOutbox | None = None) -> CaseBackend:
    """Altas y casos en memoria sobre el mismo outbox (como dos tablas de una base de datos)."""
    outbox = outbox or InMemoryOutbox()
    return CaseBackend(InMemoryCaseIntakeStore(outbox), InMemoryCaseStore(outbox))


def client(
    assistant: FakeAssistant | None = None,
    *,
    capacity: int = 10,
    cache: SemanticCache | None = None,
    cases: CaseBackend | None = None,
    tracer_provider: TracerProvider | None = None,
    evaluator: OnlineEvaluator | None = None,
    **edge: Any,
) -> httpx.AsyncClient:
    controller = AdmissionController(
        InMemoryRateLimiter(),
        rules=plan_rules({ClientPlan.ANONYMOUS: 2, ClientPlan.PUBLIC: 3, ClientPlan.INTERNAL: 50}),
        capacity=capacity,
    )
    verifier = StrictJWTVerifier(
        public_key=KEYS.public_key, issuer=ISSUER, audience=AUDIENCE, algorithm="RS256"
    )
    settings = EdgeSettings(_env_file=None, request_budget_seconds=5, **edge)
    app = create_app(
        settings,
        assistant=assistant or FakeAssistant(),
        controller=controller,
        resolver=jwt_resolver(
            verifier,
            customer_claim=settings.customer_claim,
            identity_links=settings.identity_links,
        ),
        cache=cache,
        cases=cases or memory_cases(),
        evaluator=evaluator,
    )
    if tracer_provider is not None:
        # Como `instrument_fastapi`, pero con un proveedor en memoria en vez del global.
        FastAPIInstrumentor.instrument_app(
            app, tracer_provider=tracer_provider, exclude_spans=QUIET_SPANS
        )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://edge")


def bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


ASK = {"question": "¿Hasta cuándo puedo pedir un reembolso?"}
