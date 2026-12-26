"""Edge de Genaipocs (fase 10): la única puerta pública, que decide pronto y barato.

    uv run uvicorn edge_api.app:create_app --factory --port 8200

Cada `POST /ask` pasa, en orden: identidad (token firmado o anónimo por IP) → *load shedding*
por prioridad (503) → rate limit por usuario en Redis (429) → caché semántica (10.3, cabecera
`X-Cache`) → asistente con presupuesto de tiempo (504 si se agota; 503 + `Retry-After` si el
modelo está saturado). Un acierto de caché también cuenta para el límite del usuario.

`/cases` (10.5, `cases.py`): alta idempotente con 202 y seguimiento por SSE.

`POST /ask/stream` (10.4) hace lo mismo en Server-Sent Events (protocolo en `sse.py`): el hueco
de admisión se ocupa mientras dura el stream, no solo hasta el primer trozo.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import DBAPIError

from edge_api.assistant import Answer, Assistant, RagAssistant
from edge_api.cache import CachedAssistant
from edge_api.cases import CaseBackend
from edge_api.cases import build_router as build_cases_router
from edge_api.identity import CallerResolver, UnauthenticatedError, build_resolver
from edge_api.settings import EdgeSettings
from edge_api.sse import body as sse_body
from edge_api.sse import prime, pump
from genaipocs_core.adapters.memory import (
    HashingEmbedding,
    InMemoryCaseIntakeStore,
    InMemoryCaseStore,
    InMemoryOutbox,
    InMemoryRateLimiter,
    InMemorySemanticCache,
)
from genaipocs_core.adapters.otel import instrument_fastapi, setup_observability
from genaipocs_core.application.admission import (
    AdmissionController,
    AdmissionRejectedError,
    CallerRateLimitedError,
    plan_rules,
)
from genaipocs_core.application.answer_stream import StreamingAnswerer
from genaipocs_core.application.case_intake import InvalidIdempotencyKeyError
from genaipocs_core.application.llm import time_budget
from genaipocs_core.application.online_eval import (
    EvalSample,
    LLMFaithfulnessJudge,
    OnlineEvaluator,
)
from genaipocs_core.application.retrieval import RetrievalService, RetrievalUnavailableError
from genaipocs_core.application.semantic_cache import SemanticCache
from genaipocs_core.application.telemetry import genai, get_telemetry, metrics
from genaipocs_core.config import LLMProvider, Settings
from genaipocs_core.domain.admission import Caller, ClientPlan
from genaipocs_core.domain.semantic_cache import CALIBRATED_THRESHOLDS
from genaipocs_core.domain.transparency import AI_DISCLOSURE, AI_GENERATED_HEADER
from genaipocs_core.ports import (
    ConflictError,
    EmbeddingPort,
    LLMDeadlineExceededError,
    LLMError,
    LLMTransientError,
    RateLimiterPort,
)
from genaipocs_core.ports.semantic_cache import SemanticCachePort

logger = logging.getLogger(__name__)


class AskIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    question: str = Field(min_length=1, max_length=1000)


class AskOut(BaseModel):
    answer: str
    citations: list[str]
    abstained: bool
    mode: str
    cache: str
    verified: bool
    # Plan B (10.7): el modelo estaba saturado y se respondió con citas literales.
    degraded: bool = False
    # AI Act, art. 50.1 (S.6): la respuesta es de una IA, y el aviso que el canal muestra.
    ai_generated: bool = True
    ai_disclosure: str = AI_DISCLOSURE["es"]

    @classmethod
    def from_answer(cls, answer: Answer) -> AskOut:
        return cls(
            answer=answer.text,
            citations=list(answer.citations),
            abstained=answer.abstained,
            mode=answer.mode,
            cache=answer.cache,
            verified=answer.verified,
            degraded=answer.degraded,
        )


async def current_caller(request: Request) -> Caller:
    resolve: CallerResolver = request.app.state.resolve
    return await resolve(request)


CurrentCaller = Annotated[Caller, Depends(current_caller)]


def retry_after_header(seconds: float | None, default: float) -> str:
    """`Retry-After` va en segundos enteros (RFC 9110): se redondea hacia arriba, mínimo 1."""
    return str(max(1, math.ceil(seconds if seconds else default)))


def build_controller(settings: Settings, edge: EdgeSettings) -> AdmissionController:
    limits = settings.rate_limit
    limiter: RateLimiterPort = InMemoryRateLimiter()
    if limits.backend == "redis":
        from genaipocs_core.adapters.redis_rate_limit import RedisRateLimiter

        limiter = RedisRateLimiter.from_settings(
            settings.scale_redis, key_prefix=limits.key_prefix, gcp=settings.gcp
        )
    return AdmissionController(
        limiter,
        rules=plan_rules(
            {
                ClientPlan.ANONYMOUS: limits.anonymous_per_minute,
                ClientPlan.PUBLIC: limits.public_per_minute,
                ClientPlan.INTERNAL: limits.internal_per_minute,
            }
        ),
        capacity=edge.capacity,
        # Plan B si Redis cae: límite aproximado por réplica en lugar de tirar el servicio.
        fallback=InMemoryRateLimiter(),
        overloaded_retry_after=edge.overloaded_retry_after_seconds,
    )


def _handlers(edge: EdgeSettings) -> dict[type[Exception], Callable[..., Awaitable[Response]]]:
    async def rejected(_: Request, exc: AdmissionRejectedError) -> Response:
        headers = {"Retry-After": retry_after_header(exc.retry_after, 1.0)}
        if isinstance(exc, CallerRateLimitedError):
            rule = exc.rule
            headers |= {
                "RateLimit-Limit": str(int(rule.limit)),
                "RateLimit-Remaining": "0",
                "RateLimit-Policy": (
                    f'"{rule.name}";q={int(rule.limit)};w={int(rule.period_seconds)}'
                ),
            }
        return JSONResponse(
            {"detail": str(exc), "reason": exc.reason}, status_code=exc.status, headers=headers
        )

    async def unauthenticated(_: Request, exc: UnauthenticatedError) -> Response:
        return JSONResponse(
            {"detail": str(exc)},
            status_code=401,
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        )

    async def deadline(_: Request, exc: LLMDeadlineExceededError) -> Response:
        return JSONResponse({"detail": "La respuesta ha tardado demasiado."}, status_code=504)

    async def saturated(_: Request, exc: LLMTransientError) -> Response:
        # Cuota del modelo agotada, circuito abierto o proveedor caído: vuelve en un rato.
        retry = retry_after_header(exc.retry_after, edge.overloaded_retry_after_seconds)
        return JSONResponse(
            {"detail": "El asistente está saturado.", "reason": "model_unavailable"},
            status_code=503,
            headers={"Retry-After": retry},
        )

    async def unavailable(_: Request, exc: Exception) -> Response:
        return JSONResponse({"detail": "Servicio no disponible."}, status_code=503)

    async def model_error(_: Request, exc: LLMError) -> Response:
        return JSONResponse({"detail": "Respuesta del modelo no válida."}, status_code=502)

    async def conflict(_: Request, exc: ConflictError) -> Response:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    async def bad_key(_: Request, exc: InvalidIdempotencyKeyError) -> Response:
        return JSONResponse({"detail": str(exc)}, status_code=422)

    async def database_down(_: Request, exc: Exception) -> Response:
        logger.warning("Base de datos no disponible: %s", exc)
        return JSONResponse(
            {"detail": "Servicio no disponible."}, status_code=503, headers={"Retry-After": "5"}
        )

    # Del más concreto al más general: Starlette busca por la jerarquía (MRO) de la excepción.
    return {
        AdmissionRejectedError: rejected,
        UnauthenticatedError: unauthenticated,
        LLMDeadlineExceededError: deadline,
        LLMTransientError: saturated,
        RetrievalUnavailableError: unavailable,
        LLMError: model_error,
        ConflictError: conflict,
        InvalidIdempotencyKeyError: bad_key,
        # Conexión rechazada (OSError) o error del driver: 503, no 500.
        OSError: database_down,
        DBAPIError: database_down,
    }


def build_case_backend(
    settings: Settings, edge: EdgeSettings
) -> tuple[CaseBackend | None, Callable[[], Awaitable[None]] | None]:
    """Casos en PostgreSQL (los mismos que leen y escriben los workers). Conecta al primer uso."""
    if edge.cases_backend == "disabled":
        return None, None
    if edge.cases_backend == "memory":
        outbox = InMemoryOutbox()
        return CaseBackend(InMemoryCaseIntakeStore(outbox), InMemoryCaseStore(outbox)), None
    from genaipocs_core.adapters.postgres import create_engine, create_session_factory
    from genaipocs_core.adapters.postgres.cases import PostgresCaseStore
    from genaipocs_core.adapters.postgres.outbox import PostgresCaseIntakeStore

    engine = create_engine(settings.postgres, application_name="edge-api")
    factory = create_session_factory(engine)
    return (
        CaseBackend(PostgresCaseIntakeStore(factory), PostgresCaseStore(factory)),
        engine.dispose,
    )


def build_semantic_cache(
    settings: Settings, embeddings: EmbeddingPort, *, embeddings_name: str
) -> SemanticCache | None:
    """La caché con el umbral calibrado para estos embeddings; sin calibrar, sin caché."""
    config = settings.semantic_cache
    threshold = config.threshold or CALIBRATED_THRESHOLDS.get(embeddings_name)
    if not config.enabled or threshold is None:
        if config.enabled:
            logger.warning("Sin umbral calibrado para '%s': caché desactivada.", embeddings_name)
        return None
    store: SemanticCachePort = InMemorySemanticCache()
    if config.backend == "redis":
        from genaipocs_core.adapters.redis_semantic_cache import RedisSemanticCache

        store = RedisSemanticCache.from_settings(
            settings.scale_redis,
            dimensions=embeddings.dimensions,
            key_prefix=config.key_prefix,
            gcp=settings.gcp,
        )
    return SemanticCache(
        store,
        embeddings,
        threshold=threshold,
        ttl_seconds=config.ttl_seconds,
        candidates=config.candidates,
    )


def with_cache(
    assistant: Assistant, cache: SemanticCache | None, settings: Settings, edge: EdgeSettings
) -> Assistant:
    if cache is None:
        return assistant
    return CachedAssistant(
        assistant,
        cache,
        index_version=settings.semantic_cache.index_version,
        mode=edge.answer_mode,
    )


def build_assistant(service: RetrievalService, settings: Settings, edge: EdgeSettings) -> Assistant:
    """El RAG en proceso. En modo generativo, con el gateway completo (cuota, breaker, coste)."""
    degrade = edge.degrade_on_saturation
    strategy = edge.retrieval_strategy
    if edge.answer_mode != "generative":
        return RagAssistant(
            service, mode=edge.answer_mode, degrade_on_saturation=degrade, strategy=strategy
        )
    from genaipocs_core.adapters.llm_factory import build_gateway

    answerer = StreamingAnswerer(service, build_gateway(settings))
    return RagAssistant(
        service,
        mode="generative",
        answerer=answerer,
        degrade_on_saturation=degrade,
        strategy=strategy,
    )


def create_app(
    edge: EdgeSettings | None = None,
    *,
    settings: Settings | None = None,
    assistant: Assistant | None = None,
    controller: AdmissionController | None = None,
    cases_controller: AdmissionController | None = None,
    resolver: CallerResolver | None = None,
    cache: SemanticCache | None = None,
    cases: CaseBackend | None = None,
    evaluator: OnlineEvaluator | None = None,
) -> FastAPI:
    edge = edge or EdgeSettings()
    settings = settings or Settings()
    setup_observability(settings, service_name="edge_api")
    controller = controller or build_controller(settings, edge)
    # Mismo rate limit por usuario, capacidad separada: un bulkhead por ruta (fase 10.7).
    cases_controller = cases_controller or controller.bulkhead(edge.cases_capacity, route="cases")
    resolve = resolver or build_resolver(edge)
    close_cases: Callable[[], Awaitable[None]] | None = None
    if cases is None:
        cases, close_cases = build_case_backend(settings, edge)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            if close_cases is not None:
                stack.push_async_callback(close_cases)
            if assistant is None:
                stack.push_async_callback(await _load_assistant(app))
            judge: OnlineEvaluator | None = app.state.evaluator
            if judge is not None:
                stop = asyncio.Event()
                task = asyncio.create_task(judge.run(stop))
                stack.push_async_callback(lambda: task)
                stack.callback(stop.set)
            yield

    async def _load_assistant(app: FastAPI) -> Callable[[], Awaitable[None]]:
        from retrieval.bootstrap import build_runtime
        from retrieval.settings import RetrievalSettings

        config = RetrievalSettings()
        runtime = await build_runtime(config, settings)
        embeddings: EmbeddingPort = HashingEmbedding(1024)
        if config.embeddings != "hashing":
            from retrieval.cloud import build_embeddings

            embeddings = build_embeddings(config, settings)
        semantic = build_semantic_cache(settings, embeddings, embeddings_name=config.embeddings)
        app.state.assistant = with_cache(
            build_assistant(runtime.service, settings, edge), semantic, settings, edge
        )
        if app.state.evaluator is None:
            app.state.evaluator = build_online_evaluator(runtime.service, settings, edge)
        return runtime.aclose

    app = FastAPI(title="Genaipocs edge API", version="0.1.0", lifespan=lifespan)
    instrument_fastapi(app, settings)
    app.include_router(build_cases_router(edge, cases_controller, cases))
    app.state.assistant = (
        with_cache(assistant, cache, settings, edge) if assistant is not None else None
    )
    app.state.resolve = resolve
    app.state.evaluator = evaluator
    for exc_type, handler in _handlers(edge).items():
        app.add_exception_handler(exc_type, handler)

    @app.get("/health", include_in_schema=False)
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready", include_in_schema=False)
    async def ready(response: Response) -> dict[str, object]:
        # El balanceador deja de mandar tráfico a una réplica llena (readiness, no liveness).
        saturated = controller.in_flight >= controller.capacity
        if saturated:
            response.status_code = 503
        return {
            "status": "saturated" if saturated else "ok",
            "in_flight": controller.in_flight,
            "capacity": controller.capacity,
            "outcomes": dict(controller.outcomes),
            "cases": {
                "in_flight": cases_controller.in_flight,
                "capacity": cases_controller.capacity,
                "outcomes": dict(cases_controller.outcomes),
            },
            "cache": _cache_outcomes(app.state.assistant),
            "assistant": _assistant_outcomes(app.state.assistant),
            "llm": _llm_outcomes(settings),
        }

    @app.post("/ask", response_model=AskOut, tags=["asistente"])
    async def ask(body: AskIn, request: Request, response: Response, who: CurrentCaller) -> AskOut:
        started = time.perf_counter()
        async with controller.admit(who) as admission:
            response.headers["RateLimit-Limit"] = str(int(admission.rule.limit))
            response.headers["RateLimit-Remaining"] = str(admission.remaining)
            backend: Assistant = request.app.state.assistant
            with time_budget(edge.request_budget_seconds):
                answer = await backend.answer(body.question, who)
        attributes = _annotate(answer, who, route="/ask", started=started)
        _offer(request.app.state.evaluator, body.question, answer, attributes)
        response.headers["X-Cache"] = answer.cache.upper()
        response.headers[AI_GENERATED_HEADER] = "true"
        return AskOut.from_answer(answer)

    @app.post(
        "/ask/stream",
        tags=["asistente"],
        response_class=StreamingResponse,
        responses={200: {"content": {"text/event-stream": {}}}},
    )
    async def ask_stream(body: AskIn, request: Request, who: CurrentCaller) -> StreamingResponse:
        started = time.perf_counter()
        stack = AsyncExitStack()
        # 422, 401, 429 y 503 salen aquí, antes de abrir el stream.
        admission = await stack.enter_async_context(controller.admit(who))
        backend: Assistant = request.app.state.assistant
        events = pump(
            backend.stream(body.question, who),
            budget_seconds=edge.request_budget_seconds,
            heartbeat_seconds=edge.heartbeat_seconds,
        )
        try:
            first = await prime(events)
        except BaseException:
            await events.aclose()
            await stack.aclose()
            raise
        # TTFT visto desde el edge: la distancia entre el inicio del span y este evento.
        get_telemetry().current_span().add_event(genai.EVENT_FIRST_CHUNK)
        first_chunk = time.perf_counter() - started
        headers = {
            "RateLimit-Limit": str(int(admission.rule.limit)),
            "RateLimit-Remaining": str(admission.remaining),
            "Cache-Control": "no-cache",
            # Sin búfer en proxies (nginx, algunos balanceadores): cada trozo sale al momento.
            "X-Accel-Buffering": "no",
        }

        def done(answer: Answer) -> AskOut:
            # El TTFT se registra al final porque hasta entonces no se sabe si salió de la
            # caché (8 ms) o del modelo (~0,8 s): mezclarlos haría inútil el percentil.
            attributes = _annotate(answer, who, route="/ask/stream", started=started)
            metrics.answer_first_chunk(first_chunk, attributes)
            _offer(request.app.state.evaluator, body.question, answer, attributes)
            return AskOut.from_answer(answer)

        return StreamingResponse(
            sse_body(first, events, stack, done=done),
            media_type="text/event-stream",
            headers=headers,
        )

    return app


def _annotate(answer: Answer, who: Caller, *, route: str, started: float) -> dict[str, str]:
    """Anota el span de la petición y registra la respuesta en las métricas. Devuelve los
    atributos de métrica (todos de cardinalidad baja)."""
    get_telemetry().current_span().set_attributes(
        {
            genai.GENAIPOCS_ANSWER_MODE: answer.mode,
            genai.GENAIPOCS_ABSTAINED: answer.abstained,
            genai.GENAIPOCS_DEGRADED: answer.degraded,
            genai.GENAIPOCS_CACHE: answer.cache,
        }
    )
    attributes = {
        "genaipocs.route": route,
        genai.GENAIPOCS_PLAN: who.plan.value,
        genai.GENAIPOCS_CACHE: answer.cache,
        genai.GENAIPOCS_ANSWER_MODE: answer.mode,
        # Como texto: Prometheus convierte las etiquetas a texto y así coincide en las reglas.
        genai.GENAIPOCS_DEGRADED: str(answer.degraded).lower(),
        genai.GENAIPOCS_ABSTAINED: str(answer.abstained).lower(),
    }
    metrics.answer(seconds=time.perf_counter() - started, attributes=attributes)
    return attributes


def _offer(
    evaluator: OnlineEvaluator | None, question: str, answer: Answer, attributes: dict[str, str]
) -> None:
    if evaluator is None:
        return
    evaluator.offer(
        EvalSample(
            question,
            answer.text,
            answer.citations,
            trace=get_telemetry().inject(),
            attributes={
                k: v
                for k, v in attributes.items()
                if k in (genai.GENAIPOCS_PLAN, genai.GENAIPOCS_ANSWER_MODE)
            },
        ),
        cache=answer.cache,
        mode=answer.mode,
        degraded=answer.degraded,
        abstained=answer.abstained,
    )


def build_online_evaluator(
    service: RetrievalService, settings: Settings, edge: EdgeSettings
) -> OnlineEvaluator | None:
    """Juez con el despliegue fijo de evals (fase 5), fuera del router. Coste por muestra."""
    if edge.online_eval_rate == 0:
        return None
    from genaipocs_core.adapters.llm_factory import build_judge_llm

    async def sources(ids: Sequence[str]) -> list[str]:
        # Solo fuentes públicas: el juez no necesita ver documentos internos.
        records = [await service.source(source_id) for source_id in ids]
        return [record.text for record in records if record is not None]

    from genaipocs_core.adapters.online_eval_factory import build_score_sinks

    return OnlineEvaluator(
        LLMFaithfulnessJudge(build_judge_llm(settings)),
        sources,
        sample_rate=edge.online_eval_rate,
        max_per_minute=edge.online_eval_per_minute,
        sinks=build_score_sinks(settings),
    )


def _llm_outcomes(settings: Settings) -> dict[str, int]:
    """Llamadas, 429 y fallos del proveedor simulado (pruebas de carga, fase 10.7)."""
    if settings.llm_provider is not LLMProvider.SIMULATED:
        return {}
    from genaipocs_core.adapters.simulated_llm import STATS

    return dict(STATS)


def _cache_outcomes(assistant: object) -> dict[str, object]:
    if not isinstance(assistant, CachedAssistant):
        return {}
    # `answers`: de dónde salió cada respuesta. `cache`: qué decidió la caché y por qué.
    return {"answers": dict(assistant.outcomes), "cache": dict(assistant.cache.outcomes)}


def _assistant_outcomes(assistant: object) -> dict[str, int]:
    inner = assistant.inner if isinstance(assistant, CachedAssistant) else assistant
    return dict(inner.outcomes) if isinstance(inner, RagAssistant) else {}
