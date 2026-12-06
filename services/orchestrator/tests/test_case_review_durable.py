"""Contrato entre la espera de Durable Functions (9.P2) y el dominio, sin nube ni host.

`review_functions` no depende del monorepo (su paquete de despliegue es pequeño) y duplica los
nombres del contrato: aquí se comprueba que coinciden y que lo que publica el orquestador, con el
resultado real de un caso pendiente, lo aplica `ReviewHandler` como espera el dominio.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal

from genaipocs_core.adapters.memory import InMemoryCaseStore, InMemoryMessageBus, InMemoryOutbox
from genaipocs_core.application.orchestration import TriageAgent, email_to_payload
from genaipocs_core.domain import CaseStatus, OrderStatus
from genaipocs_core.ports import ToolCall
from genaipocs_core.ports.approvals import ApprovalStatus
from orchestrator import async_flow
from orchestrator.async_flow import (
    CASE_OUTCOMES,
    CASE_REVIEWS,
    SLA_EXPIRED_CODE,
    SUPPORT_EMAILS,
    CaseReviewService,
    subscribe_workers,
)
from orchestrator.specialists import build_approval_service, build_specialists
from orchestrator.testing import ORDER, LocalWorld, local_world, support_email
from review_functions import orchestration
from review_functions.orchestration import case_to_review
from review_functions.testing import FakeReviewContext, run_case_review

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
CASE = "case_eml_1"


def test_the_duplicated_names_match_the_domain() -> None:
    assert orchestration.CASE_OUTCOMES == async_flow.CASE_OUTCOMES
    assert orchestration.CASE_REVIEW_REQUESTS == async_flow.CASE_REVIEW_REQUESTS
    assert orchestration.CASE_REVIEWS == async_flow.CASE_REVIEWS
    assert orchestration.REVIEW_DECISION == async_flow.REVIEW_DECISION
    assert orchestration.REVIEW_SLA_EXPIRED == async_flow.REVIEW_SLA_EXPIRED
    assert CaseStatus.PENDING_APPROVAL.value == orchestration.PENDING_APPROVAL


async def _pending_case() -> tuple[LocalWorld, InMemoryMessageBus, InMemoryCaseStore]:
    triage = {
        "intent": "refund_request",
        "language": "es",
        "order_id": ORDER,
        "urgency": "normal",
        "summary": "Pide el reembolso.",
    }
    refund = json.dumps({"order_id": ORDER, "reason": "No puede asistir."})
    pending = "Tu solicitud queda pendiente de revisión por un agente de Genaipocs."
    world = local_world([json.dumps(triage), [ToolCall("c1", "request_refund", refund)], pending])
    bus = InMemoryMessageBus(max_deliveries=2)
    cases = InMemoryCaseStore(InMemoryOutbox(deliver_to=bus))
    review = CaseReviewService(cases, build_approval_service(world.deps), clock=lambda: NOW)
    await subscribe_workers(
        bus,
        cases,
        triage=TriageAgent(world.llm),
        specialists=build_specialists(world.deps),
        review=review,
        clock=lambda: NOW,
    )
    await bus.publish(SUPPORT_EMAILS, email_to_payload(support_email("Devolvedme el dinero.")))
    return world, bus, cases


async def _durable_review(
    bus: InMemoryMessageBus, winner: Literal["decision", "timer"], decision: Any = None
) -> None:
    """El disparador con el resultado real, el orquestador y la actividad que publica."""
    [outcome] = [m.payload for m in bus.published if m.topic == CASE_OUTCOMES]
    case = case_to_review(outcome, sla_seconds=3600)
    assert case is not None and case["case_id"] == CASE
    context = FakeReviewContext(case, NOW)
    run_case_review(context, winner=winner, decision=decision)
    await bus.publish(CASE_REVIEWS, context.activities[-1].input)


async def test_a_durable_decision_resolves_the_case() -> None:
    world, bus, cases = await _pending_case()

    await _durable_review(bus, "decision", {"reviewer": "ops-ana", "approve": True})

    case = await cases.get(CASE)
    assert case is not None and case.status is CaseStatus.RESOLVED
    order = await world.deps.ticketing.get_order(ORDER)
    assert order.status is OrderStatus.REFUNDED


async def test_a_durable_timeout_escalates_without_refunding() -> None:
    world, bus, cases = await _pending_case()

    await _durable_review(bus, "timer")

    case = await cases.get(CASE)
    assert case is not None and case.status is CaseStatus.ESCALATED
    assert SLA_EXPIRED_CODE in case.guardrails
    [request] = await world.approvals.list_requests()
    assert request.status is ApprovalStatus.EXPIRED


async def test_a_malformed_durable_decision_goes_to_the_dlq() -> None:
    _, bus, cases = await _pending_case()

    await _durable_review(bus, "decision", "aprobado")

    assert len(bus.dead_letters) == 1
    case = await cases.get(CASE)
    assert case is not None and case.status is CaseStatus.PENDING_APPROVAL
