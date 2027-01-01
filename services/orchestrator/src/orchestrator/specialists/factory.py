"""Composición de los tres especialistas con los guardrails de la fase 8."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

from booking_agent.flavors import create_agent
from booking_agent.guardrails import guarded_agent, guarded_executor
from booking_agent.runtime import AgentDeps
from booking_agent.spec import AgentSpec
from genaipocs_core.application.agent_online_eval import (
    AgentOnlineEvaluator,
    EvaluatedAgent,
    Redactor,
)
from genaipocs_core.application.agents import SkillCatalog
from genaipocs_core.application.agents.runtime import AgentRuntime
from genaipocs_core.application.agents.tracing import TracedAgent
from genaipocs_core.application.orchestration import SpecialistAgent
from genaipocs_core.application.retrieval import RetrievalService
from genaipocs_core.application.tools import ToolContext, ToolRegistry, build_ticketing_tools
from genaipocs_core.domain import Specialist
from genaipocs_core.ports import LLMPort, TicketingPort
from genaipocs_core.ports.approvals import ApprovalStore
from genaipocs_core.ports.guardrails import ContentShieldPort
from genaipocs_core.ports.memory import CheckpointStore, PreferenceStore
from genaipocs_core.ports.retrieval import RetrievalStrategy
from harness.approvals import ApprovalService
from harness.budget import ConversationBudget, disabled_agents
from harness.pii import PiiDetector, RegexPiiDetector, pii_filter
from harness.rules.case_reply import ReplySender, build_case_reply_tools
from harness.security import HeuristicShield
from orchestrator.specialists.agent import AgentSpecialist
from orchestrator.specialists.creative import CreativeSpecialist
from orchestrator.specialists.specs import build_knowledge_spec, build_refunds_spec


@dataclass(frozen=True, slots=True)
class SpecialistDeps:
    llm: LLMPort
    ticketing: TicketingPort
    # None solo donde no hace falta (el contenedor del Creativo no carga el conocimiento).
    retrieval: RetrievalService | None
    # Memoria compartida: los tres leen las preferencias del cliente; solo Conocimiento escribe.
    preferences: PreferenceStore
    checkpoints: CheckpointStore
    approvals: ApprovalStore
    send_reply: ReplySender
    shield: ContentShieldPort | None = None
    pii: PiiDetector | None = None
    flavor: str = "native"
    skills: SkillCatalog | None = None
    fail_open: bool = False
    # Juez online de los turnos de Reembolsos y Conocimiento (fase 12.3); None = apagado.
    evaluator: AgentOnlineEvaluator | None = None
    # Interruptor de parada y tope por conversación (S.6). El tope también va en el tracer del
    # gateway (`llm`), que es quien le suma el coste.
    disabled_agents: frozenset[str] = frozenset()
    budget: ConversationBudget | None = None
    # Búsqueda de `search_knowledge`: vector si el backend no tiene híbrida (15.4).
    knowledge_strategy: RetrievalStrategy = "hybrid"


def approval_registry_for(ticketing: TicketingPort, send_reply: ReplySender) -> ToolRegistry:
    """Tools que solo ejecuta `ApprovalService` tras la aprobación de una persona."""
    return ToolRegistry([*build_ticketing_tools(ticketing), *build_case_reply_tools(send_reply)])


def approval_registry(deps: SpecialistDeps) -> ToolRegistry:
    return approval_registry_for(deps.ticketing, deps.send_reply)


def build_approval_service(deps: SpecialistDeps) -> ApprovalService:
    return ApprovalService(deps.approvals, approval_registry(deps))


def _agent_factory(spec: AgentSpec, deps: SpecialistDeps) -> Callable[[], AgentRuntime]:
    shield = deps.shield or HeuristicShield()

    def create() -> AgentRuntime:
        executor = guarded_executor(spec, deps.approvals, shield, fail_open=deps.fail_open)
        agent_deps = AgentDeps(spec, deps.llm, executor, deps.checkpoints, deps.preferences)
        agent = create_agent(deps.flavor, agent_deps)
        guarded: AgentRuntime = guarded_agent(
            agent,
            system_prompt=spec.system_prompt,
            shield=shield,
            pii=deps.pii,
            fail_open=deps.fail_open,
            name=spec.name,
            disabled=disabled_agents(deps.disabled_agents),
            budget=deps.budget,
        )
        if deps.evaluator is not None:
            # Dentro de TracedAgent: el span del juez cuelga del `invoke_agent` del turno.
            guarded = EvaluatedAgent(
                guarded,
                name=spec.name,
                evaluator=deps.evaluator,
                journal=executor.journal,
                redact=pii_redactor(deps.pii),
            )
        return TracedAgent(guarded, name=spec.name)

    return create


def pii_redactor(detector: PiiDetector | None) -> Redactor:
    """El mismo redactor de entrada que el harness: el juez nunca ve más que el agente."""
    apply = pii_filter(detector or RegexPiiDetector())

    async def redact(text: str) -> str:
        redacted, _ = await apply(text, ToolContext(customer_id="online-eval"))
        return redacted

    return redact


def build_specialist(
    specialist: Specialist, deps: SpecialistDeps, *, instructions: str | None = None
) -> SpecialistAgent:
    """Un solo especialista: cada contenedor A2A construye (y carga) solo lo que necesita.

    `instructions` sustituye al prompt versionado de un especialista con tools: solo para comparar
    versiones en las evals.
    """
    if specialist is Specialist.CREATIVE:
        return CreativeSpecialist(
            deps.llm,
            build_approval_service(deps),
            deps.shield or HeuristicShield(),
            ticketing=deps.ticketing,
            fail_open=deps.fail_open,
        )
    if deps.retrieval is None:
        raise ValueError(f"El especialista {specialist} necesita la base de conocimiento.")
    ticketing_tools = build_ticketing_tools(deps.ticketing)
    if specialist is Specialist.REFUNDS:
        spec = build_refunds_spec(
            ticketing_tools=ticketing_tools,
            retrieval=deps.retrieval,
            skills=deps.skills,
            knowledge_strategy=deps.knowledge_strategy,
        )
    else:
        spec = build_knowledge_spec(
            ticketing_tools=ticketing_tools,
            retrieval=deps.retrieval,
            preferences=deps.preferences,
            skills=deps.skills,
            knowledge_strategy=deps.knowledge_strategy,
        )
    if instructions is not None:
        spec = replace(spec, instructions=instructions)
    return AgentSpecialist(specialist, _agent_factory(spec, deps))


def build_specialists(deps: SpecialistDeps) -> Mapping[Specialist, SpecialistAgent]:
    return {specialist: build_specialist(specialist, deps) for specialist in Specialist}
