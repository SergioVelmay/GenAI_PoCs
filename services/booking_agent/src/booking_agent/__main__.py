"""Knowledge & Booking Agent por consola. TIENE COSTE (llama al LLM).

Requiere la API de ticketing y los servidores MCP levantados (como `python -m support_agent`).
El conocimiento sale del servicio de retrieval en proceso (local por defecto, RETRIEVAL__*).

    uv run python -m booking_agent --flavor native --customer cus_0121338 "¿Qué hay en Madrid?"
    uv run python -m booking_agent --customer cus_0121338          # modo interactivo (hilo)

La memoria (hilos y preferencias) vive en el proceso por defecto: en modo interactivo se ve el
recorte, el resumen y las preferencias entre turnos. `AGENT_MEMORY__BACKEND` la lleva a AgentCore
Memory, Sessions + Memory Bank o la memoria de Foundry (7.P1). Los reembolsos quedan pendientes de
aprobación humana: `/pendientes`, `/aprobar <id>` y `/rechazar <id>` hacen de revisor en la misma
consola.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from decimal import Decimal

from booking_agent.flavors import FLAVORS, create_agent
from booking_agent.guardrails import (
    build_budget,
    build_pii_detector,
    build_shield,
    guarded_agent,
    guarded_executor,
)
from booking_agent.runtime import AgentDeps
from booking_agent.spec import build_booking_spec
from genaipocs_core.adapters.llm_factory import build_gateway, build_tracer
from genaipocs_core.adapters.memory import InMemoryApprovalStore, RecordingTracer
from genaipocs_core.adapters.memory_factory import open_agent_memory
from genaipocs_core.adapters.otel import setup_observability, shutdown_telemetry
from genaipocs_core.application.agents.runtime import AgentRuntime
from genaipocs_core.application.agents.tracing import TracedAgent
from genaipocs_core.application.llm import CompositeTracer
from genaipocs_core.application.tools import ToolContext
from genaipocs_core.config import Settings, get_settings
from genaipocs_core.domain.transparency import AI_DISCLOSURE
from harness import ApprovalError, ApprovalService
from harness.budget import disabled_agents
from retrieval.bootstrap import build_runtime
from retrieval.settings import RetrievalSettings
from support_agent.toolset import McpToolset, mcp_clients

REVIEWER = "ops-cli"


async def main() -> None:
    parser = argparse.ArgumentParser(description="Knowledge & Booking Agent")
    parser.add_argument("question", nargs="?", help="Sin pregunta: modo interactivo")
    parser.add_argument("--customer", required=True, help="Cliente autenticado")
    parser.add_argument("--flavor", choices=sorted(FLAVORS), default="native")
    parser.add_argument("--thread", default="cli")
    parser.add_argument("--gateway", action="store_true", help="Tools por el MCP Gateway")
    parser.add_argument(
        "--foundry-service",
        action="store_true",
        help="Con --flavor foundry: Foundry Agent Service real (si no, el emulador local)",
    )
    parser.add_argument(
        "--agentcore-harness-service",
        action="store_true",
        help="Con --flavor agentcore_harness: AgentCore harness real (AGENTCORE__HARNESS_ARN)",
    )
    args = parser.parse_args()
    if args.foundry_service and args.flavor != "foundry":
        parser.error("--foundry-service solo tiene sentido con --flavor foundry")
    if args.agentcore_harness_service and args.flavor != "agentcore_harness":
        parser.error(
            "--agentcore-harness-service solo tiene sentido con --flavor agentcore_harness"
        )

    settings = get_settings()
    setup_observability(settings, service_name="booking_agent")
    ledger = RecordingTracer()
    tracer = build_tracer(settings)
    budget = build_budget(settings)
    tracers = [tracer, ledger, *([budget] if budget is not None else [])]
    llm = build_gateway(settings, tracer=CompositeTracer(tracers))
    retrieval = RetrievalSettings()
    knowledge = await build_runtime(retrieval, settings)
    context = ToolContext(customer_id=args.customer)
    try:
        clients = mcp_clients(settings, args.customer, gateway=args.gateway)
        fail_open = settings.guardrails.fail_open
        async with (
            McpToolset(clients) as ticketing,
            build_shield(settings) as shield,
            open_agent_memory(settings) as memory,
            AsyncExitStack() as stack,
        ):
            spec = build_booking_spec(
                ticketing_tools=ticketing,
                retrieval=knowledge.service,
                preferences=memory.preferences,
                knowledge_strategy=retrieval.agent_strategy,
            )
            approvals = InMemoryApprovalStore()
            reviewer = ApprovalService(approvals, spec.tools)
            executor = guarded_executor(spec, approvals, shield, fail_open=fail_open)
            deps = AgentDeps(spec, llm, executor, memory.checkpoints, memory.preferences)
            if args.foundry_service:
                inner = await stack.enter_async_context(_foundry_cloud(deps, settings))
            elif args.agentcore_harness_service:
                inner = _harness_cloud(deps, settings)
            else:
                inner = create_agent(args.flavor, deps)
            agent = TracedAgent(
                guarded_agent(
                    inner,
                    system_prompt=spec.system_prompt,
                    shield=shield,
                    pii=build_pii_detector(settings),
                    fail_open=fail_open,
                    name=spec.name,
                    disabled=disabled_agents(settings.guardrails.disabled_agents),
                    budget=budget,
                ),
                name=spec.name,
            )
            questions = [args.question] if args.question else None
            print(AI_DISCLOSURE["es"])  # AI Act, art. 50.1 (S.6): antes de la primera pregunta
            while True:
                if questions:
                    question = questions.pop()
                else:
                    question = (await asyncio.to_thread(input, "\ncliente> ")).strip()
                if not question or question in ("salir", "exit"):
                    break
                if question.startswith("/"):
                    await review(reviewer, question)
                    continue
                seen = len(executor.journal)
                turn = await agent.respond(args.thread, question, context)
                for execution in executor.journal[seen:]:
                    call = execution.call
                    print(f"  {call.name}({call.arguments}) -> {execution.error or 'ok'}")
                note = " [memoria compactada]" if turn.compacted else ""
                if turn.guardrails:
                    note += f" [harness: {', '.join(turn.guardrails)}]"
                print(f"\n{agent.flavor} ({turn.stop_reason}){note}:\n{turn.answer}")
                if questions is not None:
                    break
    finally:
        await knowledge.aclose()
    cost = settings.costs.exchange_rate().to_eur(
        sum((r.cost_usd or Decimal(0) for r in ledger.records), Decimal(0))
    )
    print(f"\nLlamadas al modelo: {len(ledger.records)}  coste: {cost:.6f} €")
    flush = getattr(tracer, "flush", None)
    if callable(flush):
        flush()
    shutdown_telemetry()


@asynccontextmanager
async def _foundry_cloud(deps: AgentDeps, settings: Settings) -> AsyncIterator[AgentRuntime]:
    """Sabor foundry contra Foundry Agent Service real (agente publicado con --apply)."""
    from azure.identity.aio import DefaultAzureCredential

    from booking_agent.flavors.foundry import create_cloud
    from booking_agent.managed.foundry import FoundryAgentService

    endpoint = settings.foundry_iq.project_endpoint
    if not endpoint:
        raise SystemExit("Falta FOUNDRY_IQ__PROJECT_ENDPOINT.")
    async with DefaultAzureCredential() as credential:
        service = FoundryAgentService.from_project(endpoint, credential)
        try:
            yield create_cloud(deps, service)
        finally:
            await service.close()


def _harness_cloud(deps: AgentDeps, settings: Settings) -> AgentRuntime:
    """Sabor agentcore_harness contra el AgentCore harness real (`agentcore_harness.tf`, 7.P4)."""
    import boto3

    from booking_agent.flavors.agentcore_harness import create_cloud
    from booking_agent.managed.agentcore_harness import BotoHarnessClient

    arn = settings.agentcore.harness_arn
    if not arn:
        raise SystemExit("Falta AGENTCORE__HARNESS_ARN (salida agentcore_harness_arn).")
    bedrock = settings.bedrock
    session = boto3.Session(profile_name=bedrock.profile or None, region_name=bedrock.region)
    client = BotoHarnessClient(session.client("bedrock-agentcore"), arn, deps.spec.tools.names)
    return create_cloud(deps, client)


async def review(service: ApprovalService, command: str) -> None:
    """Consola del revisor (simula al equipo de operaciones en el mismo proceso)."""
    name, *rest = command.split(maxsplit=2)
    if name == "/pendientes":
        for request in await service.pending():
            expires = f"{request.expires_at:%Y-%m-%d %H:%M}"
            print(f"  {request.id} [{request.tool}] {request.summary} (caduca {expires} UTC)")
        return
    if name in ("/aprobar", "/rechazar") and rest:
        note = rest[1] if len(rest) > 1 else ""
        try:
            decided = await service.decide(
                rest[0], reviewer=REVIEWER, approve=name == "/aprobar", note=note
            )
        except ApprovalError as exc:
            print(f"  {exc}")
            return
        print(
            f"  {decided.id}: {decided.status}"
            + (f" -> {decided.result}" if decided.result else "")
        )
        return
    print("  Comandos: /pendientes | /aprobar <id> [nota] | /rechazar <id> [nota]")


if __name__ == "__main__":
    asyncio.run(main())
