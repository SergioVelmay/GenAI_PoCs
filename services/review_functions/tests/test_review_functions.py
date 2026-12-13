"""Durable Functions de la espera con SLA (9.P2), sin host ni backend: orquestador, disparador,
HTTP de decisión y registro de la app."""

from __future__ import annotations

import importlib.util
import inspect
import json
import sys
import typing
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import azure.functions as func
import pytest

from review_functions.handlers import send_decision, start_review
from review_functions.orchestration import (
    CASE_OUTCOMES,
    CASE_REVIEW_REQUESTS,
    CASE_REVIEWS,
    DECISION_EVENT,
    NOTIFY_ACTIVITY,
    ORCHESTRATOR,
    PUBLISH_ACTIVITY,
    CaseToReview,
    case_to_review,
    instance_id_for,
)
from review_functions.testing import FakeReviewContext, run_case_review

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
CASE: CaseToReview = {"case_id": "case_eml_1", "specialist": "refunds", "sla_seconds": 3600}
PENDING = {**CASE, "status": "pending_approval", "reply": "Borrador con datos del cliente."}
APP_DIR = Path(__file__).resolve().parents[1]


# ---------- Orquestador ----------


def test_decision_wins_publishes_it_and_cancels_the_timer() -> None:
    context = FakeReviewContext(CASE, NOW)

    kind = run_case_review(
        context, winner="decision", decision={"reviewer": "ops-ana", "approve": True}
    )

    notify, publish = context.activities
    assert notify.name == NOTIFY_ACTIVITY and publish.name == PUBLISH_ACTIVITY
    assert notify.input == {
        "case_id": "case_eml_1",
        "specialist": "refunds",
        "sla_seconds": 3600,
        "deadline": (NOW + timedelta(hours=1)).isoformat(),
        "instance_id": "case_eml_1",
        "event_name": DECISION_EVENT,
        "correlation_id": "case_eml_1",
    }
    assert publish.input == {
        "kind": "decision",
        "case_id": "case_eml_1",
        "reviewer": "ops-ana",
        "approve": True,
        "note": "",
        "correlation_id": "case_eml_1",
    }
    [timer] = context.timers
    assert timer.fire_at == NOW + timedelta(hours=1) and timer.cancelled
    assert [event.name for event in context.events] == [DECISION_EVENT]
    assert kind == "decision"


def test_the_sla_expires_when_the_timer_wins() -> None:
    context = FakeReviewContext(CASE, NOW)

    kind = run_case_review(context, winner="timer")

    [_, publish] = context.activities
    assert publish.input == {
        "kind": "sla_expired",
        "case_id": "case_eml_1",
        "correlation_id": "case_eml_1",
    }
    assert not context.timers[0].cancelled
    assert kind == "sla_expired"


def test_a_reviewer_cannot_redirect_the_decision_or_add_fields() -> None:
    context = FakeReviewContext(CASE, NOW)
    decision = {"reviewer": "ops-ana", "approve": True, "case_id": "case_otro", "kind": "x"}

    run_case_review(context, winner="decision", decision=decision)

    message = context.activities[-1].input
    assert message["case_id"] == "case_eml_1" and message["kind"] == "decision"
    assert set(message) == {"kind", "case_id", "reviewer", "approve", "note", "correlation_id"}


def test_a_decision_that_arrives_as_json_text_keeps_its_fields() -> None:
    """Azure (14 A.7): `raise_event` codifica dos veces y el evento llega como texto JSON."""
    context = FakeReviewContext(CASE, NOW)
    decision = json.dumps({"reviewer": "ops-ana", "approve": True, "note": ""})

    run_case_review(context, winner="decision", decision=decision)

    message = context.activities[-1].input
    assert (message["reviewer"], message["approve"]) == ("ops-ana", True)


@pytest.mark.parametrize("decision", ["sí", "[1]", "{", None, 1, ["ops-ana", True]])
def test_a_malformed_decision_is_forwarded_for_the_domain_to_reject(decision: Any) -> None:
    context = FakeReviewContext(CASE, NOW)

    run_case_review(context, winner="decision", decision=decision)

    message = context.activities[-1].input
    assert message["reviewer"] is None and message["approve"] is None and message["note"] == ""


def test_the_draft_never_enters_the_orchestration() -> None:
    case = case_to_review(PENDING, sla_seconds=3600)

    assert case == CASE
    context = FakeReviewContext(CASE, NOW)
    run_case_review(context, winner="timer")
    assert "Borrador" not in json.dumps([task.input for task in context.activities])


# ---------- Datos de entrada e ids ----------


def test_only_pending_cases_wait_and_malformed_ones_fail() -> None:
    assert case_to_review({**PENDING, "status": "resolved"}, sla_seconds=3600) is None
    with pytest.raises(ValueError, match="case_id"):
        case_to_review({"status": "pending_approval", "specialist": "refunds"}, sla_seconds=3600)
    with pytest.raises(ValueError, match="60"):
        case_to_review(PENDING, sla_seconds=30)


def test_instance_id_is_the_case_id_or_a_stable_hash() -> None:
    assert instance_id_for("case_eml_1") == "case_eml_1"
    long_id = "case_" + "x" * 200  # Los Message-ID reales son largos (fase 9).
    odd_id = "case_<abc/def#1@mail.example>"
    for case_id in (long_id, odd_id):
        instance = instance_id_for(case_id)
        assert instance == instance_id_for(case_id)  # Estable: quien decide la encuentra.
        assert instance.startswith("case_") and len(instance) == 45


# ---------- Disparador y HTTP de decisión ----------


@dataclass
class Status:
    runtime_status: Any


@dataclass
class FakeClient:
    statuses: dict[str, str] = field(default_factory=dict)
    started: list[tuple[str, str | None, Any]] = field(default_factory=list)
    raised: list[tuple[str, str, Any]] = field(default_factory=list)

    async def start_new(
        self,
        orchestration_function_name: str,
        instance_id: str | None = None,
        client_input: Any = None,
    ) -> str:
        self.started.append((orchestration_function_name, instance_id, client_input))
        return instance_id or ""

    async def get_status(self, instance_id: str) -> Status:
        return Status(self.statuses.get(instance_id))

    async def raise_event(self, instance_id: str, event_name: str, event_data: Any = None) -> None:
        self.raised.append((instance_id, event_name, event_data))


async def test_trigger_starts_one_wait_per_pending_case() -> None:
    client = FakeClient()

    assert await start_review(PENDING, client, sla_seconds=3600) == "case_eml_1"
    assert client.started == [(ORCHESTRATOR, "case_eml_1", CASE)]


@pytest.mark.parametrize("existing", ["Running", "Completed", "Failed", "Terminated"])
async def test_a_copy_of_the_outcome_does_not_restart_the_wait(existing: str) -> None:
    # Con un id ya terminado, start_new reiniciaría la instancia: se comprueba antes.
    client = FakeClient({"case_eml_1": existing})

    assert await start_review(PENDING, client, sla_seconds=3600) is None
    assert client.started == []


async def test_outcomes_that_need_no_review_start_nothing() -> None:
    client = FakeClient()

    assert await start_review({**PENDING, "status": "resolved"}, client, sla_seconds=60) is None
    assert client.started == []


@pytest.mark.parametrize(
    ("status", "code"), [(None, 404), ("Completed", 409), ("Terminated", 409), ("Running", 202)]
)
async def test_decision_reaches_only_an_open_wait(status: str | None, code: int) -> None:
    client = FakeClient({"case_eml_1": status} if status else {})
    decision = {"reviewer": "ops-ana", "approve": False, "note": "Fuera de plazo de devolución."}

    result = await send_decision("case_eml_1", decision, client)

    assert result.status_code == code
    expected = [("case_eml_1", DECISION_EVENT, decision)] if code == 202 else []
    assert client.raised == expected


# ---------- Registro de la app (function_app.py) ----------


def _function_app() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "review_function_app", APP_DIR / "function_app.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _decide(module: ModuleType) -> Any:
    """La función `decide` tal cual: el middleware de Durable que la envuelve espera el cliente
    como JSON del host (`functools.wraps` deja la original en `__wrapped__`)."""
    [decide] = [f for f in module.app.get_functions() if f.get_function_name() == "decide"]
    return inspect.unwrap(decide.get_user_function())


def _bindings(module: ModuleType) -> dict[str, dict[str, dict[str, Any]]]:
    return {
        function.get_function_name(): {
            binding.type: binding.get_dict_repr() for binding in function.get_bindings()
        }
        for function in module.app.get_functions()
    }


def test_the_app_wires_the_names_the_orchestrator_calls() -> None:
    functions = _bindings(_function_app())

    assert set(functions) == {
        "start_case_review",
        ORCHESTRATOR,
        NOTIFY_ACTIVITY,
        PUBLISH_ACTIVITY,
        "decide",
    }
    assert "orchestrationTrigger" in functions[ORCHESTRATOR]
    assert functions["start_case_review"]["serviceBusTrigger"]["queueName"] == CASE_OUTCOMES
    assert functions[NOTIFY_ACTIVITY]["serviceBus"]["queueName"] == CASE_REVIEW_REQUESTS
    assert functions[PUBLISH_ACTIVITY]["serviceBus"]["queueName"] == CASE_REVIEWS
    # Conexión con identidad gestionada (SERVICEBUS__fullyQualifiedNamespace), sin claves.
    assert {f["serviceBusTrigger"]["connection"] for f in [functions["start_case_review"]]} == {
        "SERVICEBUS"
    }
    http = functions["decide"]["httpTrigger"]
    assert http["route"] == "reviews/{case_id}"
    assert [getattr(m, "value", m) for m in http["methods"]] == ["POST"]
    assert str(http["authLevel"]).lower().endswith("function")


def test_every_binding_parameter_has_an_annotation_the_azure_worker_accepts() -> None:
    """El worker de Python de Azure exige una clase o `func.Out[...]` en cada parámetro: con
    `dict[str, Any]` no indexa ninguna función de la app (14 A.7) y el import local no falla."""
    for function in _function_app().app.get_functions():
        user_function = inspect.unwrap(function.get_user_function())
        hints = typing.get_type_hints(user_function)
        for name in inspect.signature(user_function).parameters:
            annotation = hints[name]
            accepted = isinstance(annotation, type) or typing.get_origin(annotation) is func.Out
            assert accepted, (function.get_function_name(), name, annotation)


async def test_decide_http_rejects_a_body_that_is_not_json() -> None:
    request = func.HttpRequest(
        "POST", "/api/reviews/case_eml_1", body=b"aprobado", route_params={"case_id": "case_eml_1"}
    )

    response = await _decide(_function_app())(request, FakeClient())

    assert response.status_code == 400


async def test_decide_http_delivers_the_decision() -> None:
    client = FakeClient({"case_eml_1": "Running"})
    body = json.dumps({"reviewer": "ops-ana", "approve": True}).encode()
    request = func.HttpRequest(
        "POST", "/api/reviews/case_eml_1", body=body, route_params={"case_id": "case_eml_1"}
    )

    response = await _decide(_function_app())(request, client)

    assert response.status_code == 202
    assert client.raised == [
        ("case_eml_1", DECISION_EVENT, {"reviewer": "ops-ana", "approve": True})
    ]
