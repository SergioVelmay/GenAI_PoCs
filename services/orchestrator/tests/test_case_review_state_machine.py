"""Contrato entre la máquina de estados de revisión (9.P1) y el dominio, sin nube.

Como `test_case_review_workflow.py` para Workflows: la definición versionada (ASL con JSONata) y
la configuración del Pipe hablan el idioma de `ReviewHandler` (tipos, campos, estado pendiente,
colas) y la espera tiene SLA. La ejecución real está en `test_case_review_sfn_emulator.py`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from genaipocs_core.adapters.sqs import queue_name
from genaipocs_core.domain import CaseStatus
from orchestrator.async_flow import (
    CASE_OUTCOMES,
    CASE_REVIEW_REQUESTS,
    CASE_REVIEWS,
    REVIEW_DECISION,
    REVIEW_SLA_EXPIRED,
)

ROOT = Path(__file__).resolve().parents[3]
STATE_MACHINE = ROOT / "infra" / "stepfunctions" / "case_review.asl.json"
PIPE = ROOT / "infra" / "stepfunctions" / "case_review.pipe.json"
TERRAFORM = ROOT / "infra" / "terraform" / "aws" / "case_review.tf"


def _states() -> dict[str, Any]:
    definition = json.loads(STATE_MACHINE.read_text(encoding="utf-8"))
    assert definition["QueryLanguage"] == "JSONata"
    states: dict[str, Any] = definition["States"]
    return states


def test_only_pending_cases_wait_for_a_person() -> None:
    states = _states()
    [choice] = states["OnlyPendingCases"]["Choices"]
    pipe = json.loads(PIPE.read_text(encoding="utf-8"))

    assert f"'{CaseStatus.PENDING_APPROVAL.value}'" in choice["Condition"]
    assert choice["Next"] == "WaitForDecision"
    assert states[states["OnlyPendingCases"]["Default"]]["Type"] == "Succeed"
    assert pipe["filter"] == {"body": {"status": [CaseStatus.PENDING_APPROVAL.value]}}


def test_the_wait_has_an_sla_and_only_the_timeout_becomes_sla_expired() -> None:
    wait = _states()["WaitForDecision"]

    assert wait["Resource"] == "arn:aws:states:::sqs:sendMessage.waitForTaskToken"
    assert wait["TimeoutSeconds"] == "{% ${sla_seconds} %}"
    assert "$states.context.Task.Token" in wait["Arguments"]["MessageBody"]["task_token"]
    # Cualquier otro error no se disfraza de SLA vencido: la ejecución falla.
    [catch] = wait["Catch"]
    assert catch["ErrorEquals"] == ["States.Timeout"] and catch["Next"] == "SlaExpired"


def test_messages_speak_the_review_handler_language() -> None:
    states = _states()
    decision = states["PublishDecision"]["Arguments"]["MessageBody"]
    expired = states["SlaExpired"]["Arguments"]["MessageBody"]

    # De la decisión solo se reenvían sus campos; kind y case_id los pone la máquina: un revisor
    # no puede redirigir su decisión a otro caso.
    case_id = "{% $states.input.outcome.case_id %}"
    assert decision["kind"] == REVIEW_DECISION and decision["case_id"] == case_id
    for field in ("reviewer", "approve", "note"):
        assert f"$states.input.decision.{field}" in decision[field]
    assert expired == {"kind": REVIEW_SLA_EXPIRED, "case_id": case_id, "correlation_id": case_id}
    for state in ("PublishDecision", "SlaExpired"):
        assert states[state]["Arguments"]["QueueUrl"] == "${reviews_queue_url}"
    assert states["WaitForDecision"]["Arguments"]["QueueUrl"] == "${requests_queue_url}"


def test_the_draft_never_reaches_the_execution_history() -> None:
    template = json.loads(PIPE.read_text(encoding="utf-8"))["input_template"]

    assert set(re.findall(r"<\$\.body\.(\w+)>", template)) == {"case_id", "specialist", "status"}


def test_queues_and_template_variables_come_from_terraform() -> None:
    text = STATE_MACHINE.read_text(encoding="utf-8")
    terraform = TERRAFORM.read_text(encoding="utf-8")
    variables = set(re.findall(r"\$\{(\w+)\}", text))
    [rendered] = re.findall(r"templatefile\(.*?\", \{(.*?)\}\)", terraform, flags=re.DOTALL)

    assert variables == {"requests_queue_url", "reviews_queue_url", "sla_seconds"}
    assert variables == set(re.findall(r"^\s+(\w+)\s+=", rendered, flags=re.MULTILINE))
    for topic in (CASE_OUTCOMES, CASE_REVIEW_REQUESTS, CASE_REVIEWS):
        assert f'"{queue_name(topic)}"' in terraform
