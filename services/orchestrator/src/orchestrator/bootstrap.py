"""Composición con adaptadores reales: la comparten el servidor A2A y los workers de la cola."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

import httpx

from booking_agent.guardrails import build_budget, build_pii_detector, build_shield
from genaipocs_core.adapters.aws_sts import web_identity_token_fetcher
from genaipocs_core.adapters.entra_tokens import managed_identity_token_fetcher
from genaipocs_core.adapters.gcp_auth import google_id_token
from genaipocs_core.adapters.id_token_source import cached_token_source
from genaipocs_core.adapters.llm_factory import build_gateway, build_tracer
from genaipocs_core.adapters.memory import InMemoryCheckpointStore, InMemoryPreferenceStore
from genaipocs_core.adapters.online_eval_factory import build_agent_evaluator
from genaipocs_core.adapters.postgres import create_engine, create_session_factory
from genaipocs_core.adapters.postgres.approvals import PostgresApprovalStore
from genaipocs_core.adapters.postgres.cases import PostgresCaseStore
from genaipocs_core.adapters.postgres.outbox import PostgresOutboxStore
from genaipocs_core.adapters.ticketing_http import HttpTicketingClient
from genaipocs_core.application.agent_online_eval import AgentOnlineEvaluator
from genaipocs_core.application.llm import CompositeTracer
from genaipocs_core.application.orchestration import SpecialistAgent
from genaipocs_core.application.tools import ToolContext
from genaipocs_core.config import Settings
from genaipocs_core.domain import Specialist
from genaipocs_core.ports.cases import CaseStore
from genaipocs_core.ports.retrieval import RetrievalStrategy
from genaipocs_mcp.auth import DevTokenIssuer
from harness.rules.case_reply import SendCaseReplyArgs
from orchestrator.remote import (
    BearerAuth,
    RemoteSpecialist,
    RemoteSpecialistError,
    TokenSource,
    dev_token_source,
    google_id_token_source,
)
from orchestrator.settings import OrchestratorSettings
from orchestrator.specialists import SpecialistDeps
from retrieval.bootstrap import build_runtime
from retrieval.settings import RetrievalSettings

logger = logging.getLogger(__name__)


async def log_outbox(args: SendCaseReplyArgs, context: ToolContext) -> str:
    """Envío simulado en local: el email aprobado se registra, no se manda."""
    logger.info("Email aprobado para %s: %s", context.customer_id, args.subject)
    return f"local-{args.reference}"


@asynccontextmanager
async def open_postgres_stores(
    settings: Settings, name: str
) -> AsyncIterator[tuple[PostgresApprovalStore, PostgresCaseStore]]:
    engine = create_engine(settings.postgres, application_name=name)
    try:
        factory = create_session_factory(engine)
        yield PostgresApprovalStore(factory), PostgresCaseStore(factory)
    finally:
        await engine.dispose()


@asynccontextmanager
async def open_outbox(settings: Settings, name: str) -> AsyncIterator[PostgresOutboxStore]:
    engine = create_engine(settings.postgres, application_name=name)
    try:
        yield PostgresOutboxStore(create_session_factory(engine))
    finally:
        await engine.dispose()


@asynccontextmanager
async def open_specialist_deps(
    settings: Settings, *, knowledge: bool, name: str
) -> AsyncIterator[tuple[SpecialistDeps, CaseStore]]:
    """LLM por el gateway, ticketing por HTTP, aprobaciones y casos en PostgreSQL.

    `knowledge=False` no carga la base de conocimiento (el Creativo no la usa).
    """
    async with AsyncExitStack() as stack:
        approvals, cases = await stack.enter_async_context(open_postgres_stores(settings, name))
        ticketing = await stack.enter_async_context(
            HttpTicketingClient.from_settings(settings.ticketing_api)
        )
        retrieval = None
        strategy: RetrievalStrategy = "hybrid"
        if knowledge:
            config = RetrievalSettings()
            strategy = config.agent_strategy
            runtime = await build_runtime(config, settings)
            stack.push_async_callback(runtime.aclose)
            retrieval = runtime.service
        shield = await stack.enter_async_context(build_shield(settings))
        evaluator = await stack.enter_async_context(running_agent_evaluator(settings))
        budget = build_budget(settings)
        tracers = [build_tracer(settings), *([budget] if budget is not None else [])]
        deps = SpecialistDeps(
            llm=build_gateway(settings, tracer=CompositeTracer(tracers)),
            ticketing=ticketing,
            retrieval=retrieval,
            # Cada caso es un hilo nuevo. Las preferencias, en memoria del proceso
            # (en la nube: AgentCore Memory / Cosmos DB, fases 13-14).
            preferences=InMemoryPreferenceStore(),
            checkpoints=InMemoryCheckpointStore(),
            approvals=approvals,
            send_reply=log_outbox,
            shield=shield,
            pii=build_pii_detector(settings),
            fail_open=settings.guardrails.fail_open,
            evaluator=evaluator,
            disabled_agents=settings.guardrails.disabled_agents,
            budget=budget,
            knowledge_strategy=strategy,
        )
        yield deps, cases


@asynccontextmanager
async def running_agent_evaluator(
    settings: Settings, orchestrator: OrchestratorSettings | None = None
) -> AsyncIterator[AgentOnlineEvaluator | None]:
    """Juez online con su worker en segundo plano mientras viva el proceso. Al parar, lo que
    quede en la cola se descarta: es una muestra, no un trabajo pendiente."""
    config = orchestrator or OrchestratorSettings()
    evaluator = build_agent_evaluator(
        settings,
        sample_rate=config.online_eval_rate,
        max_per_minute=config.online_eval_per_minute,
    )
    if evaluator is None:
        yield None
        return
    stop = asyncio.Event()
    task = asyncio.create_task(evaluator.run(stop))
    try:
        yield evaluator
    finally:
        stop.set()
        await task


def a2a_token_source(settings: Settings, specialist: Specialist) -> TokenSource:
    """Token del orquestador para un especialista: emisor local, Google, STS o Entra ID."""
    config = settings.a2a
    audience = config.audience(specialist.value)
    if config.identity == "gcp":
        gcp = settings.gcp
        return google_id_token_source(audience, lambda aud: google_id_token(gcp, aud))
    if config.identity == "aws":
        fetch = web_identity_token_fetcher(settings.sts)
        return cached_token_source(audience, lambda aud: fetch(aud, {}))
    if config.identity == "azure":
        return cached_token_source(
            audience, managed_identity_token_fetcher(config.managed_identity_client_id)
        )
    issuer = DevTokenIssuer.load_or_create(Path(config.dev_private_key_file), issuer=config.issuer)
    return dev_token_source(issuer, config, specialist.value)


async def _connect_all(
    clients: Mapping[Specialist, httpx.AsyncClient], urls: Mapping[str, str]
) -> dict[Specialist, RemoteSpecialist]:
    """Las Agent Cards, a la vez: con los especialistas a cero réplicas, se espera al más lento y no
    a la suma. Si uno falla, se cancela el resto y el error dice cuál (no un `ExceptionGroup`)."""
    failures: dict[Specialist, Exception] = {}

    async def connect(specialist: Specialist, http: httpx.AsyncClient) -> RemoteSpecialist:
        try:
            return await RemoteSpecialist.connect(specialist, urls[specialist.value], http)
        except Exception as exc:
            failures[specialist] = exc
            raise

    try:
        async with asyncio.TaskGroup() as group:
            tasks = {s: group.create_task(connect(s, http)) for s, http in clients.items()}
    except ExceptionGroup:
        detail = "; ".join(f"{s.value}: {type(exc).__name__} {exc}" for s, exc in failures.items())
        raise RemoteSpecialistError(detail) from next(iter(failures.values()))
    return {specialist: task.result() for specialist, task in tasks.items()}


@asynccontextmanager
async def open_remote_specialists(
    settings: Settings, specialists: Iterable[Specialist]
) -> AsyncIterator[dict[Specialist, SpecialistAgent]]:
    """Clientes A2A con el token de servicio del orquestador (emisor de desarrollo en local, ID
    token de Google con `A2A__IDENTITY=gcp`, JWT de STS con `aws`, token de Entra con `azure`).

    Solo la conexión va en paralelo: los clientes se abren y cierran desde aquí, en orden fijo."""
    config = settings.a2a
    async with AsyncExitStack() as stack:
        clients: dict[Specialist, httpx.AsyncClient] = {}
        for specialist in specialists:
            auth = BearerAuth(a2a_token_source(settings, specialist))
            url = config.urls[specialist.value]
            clients[specialist] = await stack.enter_async_context(
                httpx.AsyncClient(base_url=url, auth=auth, timeout=config.timeout_s)
            )
        remotes = await _connect_all(clients, config.urls)
        for remote in remotes.values():
            stack.push_async_callback(remote.close)
        yield dict(remotes)
