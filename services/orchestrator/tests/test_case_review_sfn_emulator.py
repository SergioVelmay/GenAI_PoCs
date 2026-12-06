"""Espera humana con SLA en Step Functions (9.P1), de punta a punta en el AWS Emulator.

    docker compose --profile aws up -d
    uv run pytest -m integration services/orchestrator/tests/test_case_review_sfn_emulator.py

La misma definición (`infra/stepfunctions/case_review.asl.json`) y la misma configuración del Pipe
que despliega Terraform: el resultado del caso llega a `case-outcomes`, el Pipe arranca la máquina
solo si está pendiente, operaciones recibe el aviso con el token y decide con `SendTaskSuccess` (o
vence el plazo), y `ReviewHandler` aplica `case-reviews` con el adaptador SQS real. El emulador
aplica IAM: los roles llevan las mismas acciones que `case_review.tf`.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from genaipocs_core.adapters.memory import InMemoryCaseStore, InMemoryMessageBus, InMemoryOutbox
from genaipocs_core.adapters.sqs import SqsMessageBus, queue_name
from genaipocs_core.application.orchestration import TriageAgent, email_to_payload
from genaipocs_core.domain import CaseStatus, OrderStatus
from genaipocs_core.ports import ToolCall
from genaipocs_core.ports.approvals import ApprovalStatus
from orchestrator.async_flow import (
    CASE_OUTCOMES,
    SLA_EXPIRED_CODE,
    SUPPORT_EMAILS,
    CaseReviewService,
    CaseTopics,
    ReviewHandler,
    subscribe_workers,
)
from orchestrator.cases import deliver_decision
from orchestrator.review import ReviewDecision
from orchestrator.review_callbacks import (
    Delivery,
    ReviewNotice,
    StepFunctionsCallback,
    notice_from_payload,
)
from orchestrator.specialists import build_approval_service, build_specialists
from orchestrator.testing import ORDER, LocalWorld, local_world, support_email

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[3]
DEFINITION = ROOT / "infra" / "stepfunctions" / "case_review.asl.json"
PIPE = json.loads((ROOT / "infra" / "stepfunctions" / "case_review.pipe.json").read_text("utf-8"))
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
CASE = "case_eml_1"
TIMEOUT_S = 30.0

type Client = Callable[[str], Any]


def _trust(service: str) -> str:
    return json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"Service": f"{service}.amazonaws.com"},
                    "Action": "sts:AssumeRole",
                }
            ],
        }
    )


def _role(iam: Any, name: str, service: str, actions: list[str], resources: list[str]) -> str:
    arn: str = iam.create_role(RoleName=name, AssumeRolePolicyDocument=_trust(service))["Role"][
        "Arn"
    ]
    statement = {"Effect": "Allow", "Action": actions, "Resource": resources}
    iam.put_role_policy(
        RoleName=name,
        PolicyName="least-privilege",
        PolicyDocument=json.dumps({"Version": "2012-10-17", "Statement": [statement]}),
    )
    return arn


@dataclass
class ReviewStack:
    """Lo que crea `case_review.tf`, con un prefijo propio por test (el emulador es compartido)."""

    sqs: Any
    sfn: Any
    topics: CaseTopics
    urls: dict[str, str]
    state_machine_arn: str

    def executions(self) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = self.sfn.list_executions(
            stateMachineArn=self.state_machine_arn
        )["executions"]
        return found


def _deploy(client: Client, *, sla_seconds: int) -> ReviewStack:
    sqs, sfn, iam, pipes = (client(name) for name in ("sqs", "stepfunctions", "iam", "pipes"))
    run = uuid.uuid4().hex[:8]
    topics = CaseTopics(prefix=f"t{run}.")
    urls: dict[str, str] = {}
    arns: dict[str, str] = {}
    for key, topic in {
        "outcomes": topics.outcomes,
        "review_requests": topics.review_requests,
        "reviews": topics.reviews,
    }.items():
        name = queue_name(topic)
        dlq = sqs.create_queue(QueueName=f"{name}-dlq")["QueueUrl"]
        dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq, AttributeNames=["QueueArn"])
        redrive = {"deadLetterTargetArn": dlq_arn["Attributes"]["QueueArn"], "maxReceiveCount": 5}
        urls[key] = sqs.create_queue(
            QueueName=name,
            Attributes={"RedrivePolicy": json.dumps(redrive), "VisibilityTimeout": "60"},
        )["QueueUrl"]
        attributes = sqs.get_queue_attributes(QueueUrl=urls[key], AttributeNames=["QueueArn"])
        arns[key] = attributes["Attributes"]["QueueArn"]

    # Misma sustitución que templatefile() de Terraform.
    variables = {
        "requests_queue_url": urls["review_requests"],
        "reviews_queue_url": urls["reviews"],
        "sla_seconds": str(sla_seconds),
    }
    definition = re.sub(
        r"\$\{(\w+)\}", lambda m: variables[m[1]], DEFINITION.read_text(encoding="utf-8")
    )
    targets = [arns["review_requests"], arns["reviews"]]
    sfn_role = _role(iam, f"t{run}-sfn", "states", ["sqs:SendMessage"], targets)
    machine = sfn.create_state_machine(
        name=f"t{run}-case-review", definition=definition, roleArn=sfn_role, type="STANDARD"
    )["stateMachineArn"]
    pipe_role = _role(
        iam,
        f"t{run}-pipe",
        "pipes",
        ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"],
        [arns["outcomes"]],
    )
    iam.put_role_policy(
        RoleName=f"t{run}-pipe",
        PolicyName="start",
        PolicyDocument=json.dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {"Effect": "Allow", "Action": "states:StartExecution", "Resource": machine}
                ],
            }
        ),
    )
    pipes.create_pipe(
        Name=f"t{run}-case-outcomes",
        RoleArn=pipe_role,
        Source=arns["outcomes"],
        Target=machine,
        SourceParameters={
            "SqsQueueParameters": {"BatchSize": 1},
            "FilterCriteria": {"Filters": [{"Pattern": json.dumps(PIPE["filter"])}]},
        },
        TargetParameters={
            "InputTemplate": PIPE["input_template"],
            "StepFunctionStateMachineParameters": {"InvocationType": "FIRE_AND_FORGET"},
        },
    )
    return ReviewStack(sqs, sfn, topics, urls, machine)


@dataclass
class World:
    local: LocalWorld
    cases: InMemoryCaseStore
    internal: InMemoryMessageBus
    sqs_bus: SqsMessageBus


async def _pending_case(stack: ReviewStack) -> World:
    """Un reembolso pendiente de aprobación (como en `test_review_events.py`); el rol `review`
    escucha `case-reviews` en el emulador con el adaptador SQS de producción."""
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
    internal = InMemoryMessageBus(max_deliveries=2)
    cases = InMemoryCaseStore(InMemoryOutbox(deliver_to=internal))
    review = CaseReviewService(cases, build_approval_service(world.deps), clock=lambda: NOW)
    await subscribe_workers(
        internal,
        cases,
        triage=TriageAgent(world.llm),
        specialists=build_specialists(world.deps),
        clock=lambda: NOW,
    )
    await internal.publish(SUPPORT_EMAILS, email_to_payload(support_email("Devolvedme el dinero.")))
    sqs_bus = SqsMessageBus(stack.sqs, wait_time_s=1)
    await sqs_bus.subscribe(stack.topics.reviews, ReviewHandler(review))
    return World(world, cases, internal, sqs_bus)


async def _publish_outcome(world: World, stack: ReviewStack) -> dict[str, Any]:
    """Lo que haría el relay del outbox en AWS: el resultado del caso, a `case-outcomes`."""
    [outcome] = [m.payload for m in world.internal.published if m.topic == CASE_OUTCOMES]
    assert outcome["status"] == CaseStatus.PENDING_APPROVAL.value
    await world.sqs_bus.publish(stack.topics.outcomes, outcome)
    return dict(outcome)


async def _wait_for(condition: Callable[[], Any], what: str) -> Any:
    deadline = asyncio.get_running_loop().time() + TIMEOUT_S
    while asyncio.get_running_loop().time() < deadline:
        if result := await condition():
            return result
        await asyncio.sleep(0.5)
    pytest.fail(f"Sin {what} en {TIMEOUT_S} s")


async def _status(world: World) -> CaseStatus | None:
    case = await world.cases.get(CASE)
    return case.status if case else None


@pytest.fixture
def stack_factory(aws_emulator: Client) -> Iterator[Callable[[int], ReviewStack]]:
    yield lambda sla_seconds: _deploy(aws_emulator, sla_seconds=sla_seconds)


async def test_emulator_decision_with_task_token_resolves_the_case(
    stack_factory: Callable[[int], ReviewStack],
) -> None:
    stack = stack_factory(300)
    world = await _pending_case(stack)
    try:
        outcome = await _publish_outcome(world, stack)

        async def review_request() -> dict[str, Any] | None:
            response = await asyncio.to_thread(
                stack.sqs.receive_message,
                QueueUrl=stack.urls["review_requests"],
                WaitTimeSeconds=1,
            )
            messages = response.get("Messages", [])
            return json.loads(messages[0]["Body"]) if messages else None

        request = await _wait_for(review_request, "aviso a operaciones")
        assert request["case_id"] == CASE and request["sla_seconds"] == 300
        assert outcome["reply"] not in json.dumps(request)  # El borrador no sale de la cola.
        # Operaciones aprueba; intentar redirigir la decisión a otro caso no tiene efecto.
        decision = {"reviewer": "ops-ana", "approve": True, "case_id": "case_otro"}
        stack.sfn.send_task_success(taskToken=request["task_token"], output=json.dumps(decision))

        async def resolved() -> bool:
            return await _status(world) is CaseStatus.RESOLVED

        await _wait_for(resolved, "caso resuelto")
        [approval] = await world.local.approvals.list_requests()
        assert approval.status is ApprovalStatus.EXECUTED and approval.reviewer == "ops-ana"
        order = await world.local.deps.ticketing.get_order(ORDER)
        assert order.status is OrderStatus.REFUNDED
        [execution] = stack.executions()
        assert execution["status"] in {"RUNNING", "SUCCEEDED"}
    finally:
        await world.sqs_bus.close()


async def test_emulator_console_decides_once_and_a_late_decision_finds_no_wait(
    stack_factory: Callable[[int], ReviewStack],
) -> None:
    """9.P4: la consola de operaciones (`orchestrator.cases decide`) con el aviso real."""
    stack = stack_factory(300)
    world = await _pending_case(stack)
    try:
        await _publish_outcome(world, stack)

        async def notice() -> ReviewNotice | None:
            response = await asyncio.to_thread(
                stack.sqs.receive_message, QueueUrl=stack.urls["review_requests"], WaitTimeSeconds=1
            )
            messages = response.get("Messages", [])
            return notice_from_payload(json.loads(messages[0]["Body"])) if messages else None

        aviso = await _wait_for(notice, "aviso a operaciones")
        assert aviso.cloud == "aws" and aviso.case_id == CASE
        console = StepFunctionsCallback(stack.sfn)
        reject = ReviewDecision("ops-ana", approve=False, note="Fuera de la política.")

        message = await deliver_decision(aviso, reject, console)

        assert message == f"{CASE}: rechazo entregado a la espera de aws."

        async def escalated() -> bool:
            return await _status(world) is CaseStatus.ESCALATED

        await _wait_for(escalated, "caso escalado por el rechazo")
        [approval] = await world.local.approvals.list_requests()
        assert approval.status is ApprovalStatus.REJECTED and approval.reviewer == "ops-ana"

        async def finished() -> bool:
            [execution] = stack.executions()
            return bool(execution["status"] != "RUNNING")

        await _wait_for(finished, "fin de la ejecución")
        # Otra persona decide tarde con el mismo aviso: la espera ya no existe.
        late = ReviewDecision("ops-luis", approve=True)
        assert await console.deliver(aviso, late) is Delivery.NOT_WAITING
        with pytest.raises(SystemExit, match="ya no está abierta"):
            await deliver_decision(aviso, late, console)
    finally:
        await world.sqs_bus.close()


async def test_emulator_malformed_decision_goes_to_the_dlq_without_breaking_the_execution(
    stack_factory: Callable[[int], ReviewStack],
) -> None:
    stack = stack_factory(300)
    world = await _pending_case(stack)
    try:
        await _publish_outcome(world, stack)

        async def token() -> str | None:
            response = await asyncio.to_thread(
                stack.sqs.receive_message, QueueUrl=stack.urls["review_requests"], WaitTimeSeconds=1
            )
            messages = response.get("Messages", [])
            return str(json.loads(messages[0]["Body"])["task_token"]) if messages else None

        stack.sfn.send_task_success(taskToken=await _wait_for(token, "aviso"), output='"sí"')

        async def dead_letter() -> bool:
            dlq = stack.sqs.get_queue_url(QueueName=f"{queue_name(stack.topics.reviews)}-dlq")
            response = await asyncio.to_thread(
                stack.sqs.receive_message, QueueUrl=dlq["QueueUrl"], WaitTimeSeconds=1
            )
            return bool(response.get("Messages"))

        await _wait_for(dead_letter, "decisión en la DLQ")
        assert await _status(world) is CaseStatus.PENDING_APPROVAL

        async def finished() -> str | None:
            [execution] = stack.executions()
            return None if execution["status"] == "RUNNING" else str(execution["status"])

        # El reenvío no valida (valida el dominio): la ejecución termina bien.
        assert await _wait_for(finished, "fin de la ejecución") == "SUCCEEDED"
    finally:
        await world.sqs_bus.close()


async def test_emulator_expired_sla_escalates_and_other_outcomes_do_not_start_a_wait(
    stack_factory: Callable[[int], ReviewStack],
) -> None:
    stack = stack_factory(2)
    world = await _pending_case(stack)
    try:
        # Un caso ya resuelto no abre una espera: lo descarta el filtro del Pipe.
        resolved = {"case_id": "case_eml_9", "specialist": "knowledge", "status": "resolved"}
        await world.sqs_bus.publish(stack.topics.outcomes, {**resolved, "reply": "Hecho."})
        await _publish_outcome(world, stack)

        async def escalated() -> bool:
            return await _status(world) is CaseStatus.ESCALATED

        await _wait_for(escalated, "caso escalado por SLA")
        case = await world.cases.get(CASE)
        assert case is not None and SLA_EXPIRED_CODE in case.guardrails
        [approval] = await world.local.approvals.list_requests()
        assert approval.status is ApprovalStatus.EXPIRED
        order = await world.local.deps.ticketing.get_order(ORDER)
        assert order.status is not OrderStatus.REFUNDED
        [execution] = stack.executions()  # Solo el caso pendiente.
        history = stack.sfn.get_execution_history(executionArn=execution["executionArn"])
        assert "TaskTimedOut" in {event["type"] for event in history["events"]}
    finally:
        await world.sqs_bus.close()
