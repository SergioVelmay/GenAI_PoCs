"""Espera humana con SLA en Durable Functions (pasada 9.P2): el orquestador y sus mensajes.

    case.outcomes ─disparador─▶ case_review(instance_id = case_id)
        notify_reviewers ─▶ case.review_requests (instancia y nombre del evento)
        task_any(evento ReviewDecision, temporizador del SLA)
            ├─ decisión ─▶ cancela el temporizador ─▶ case.reviews {kind: decision, ...}
            └─ plazo ────▶ case.reviews {kind: sla_expired}

Equivale a `infra/workflows/case_review.yaml` (Workflows) y a
`infra/stepfunctions/case_review.asl.json` (Step Functions) y habla el mismo idioma que
`ReviewHandler` (lo comprueba `test_review_functions_contract.py`). No decide nada (regla 6):
reenvía la decisión sin validarla y el dominio decide qué significa que venza el plazo.

Python puro y tipado con `Protocol`: el contexto real (`DurableOrchestrationContext`) cumple
`ReviewContext` y los tests lo sustituyen por uno simulado, sin el host de Functions.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Generator, Mapping
from datetime import datetime, timedelta
from typing import Any, Protocol, TypedDict

# Nombres de las funciones de la app (function_app.py): el orquestador las llama por nombre.
ORCHESTRATOR = "case_review"
NOTIFY_ACTIVITY = "notify_reviewers"
PUBLISH_ACTIVITY = "publish_review"
DECISION_EVENT = "ReviewDecision"

# Contrato con el orquestador del dominio (orchestrator.async_flow), duplicado a propósito para
# que la app no dependa del monorepo; el test de contrato comprueba que coinciden.
CASE_OUTCOMES = "case.outcomes"
CASE_REVIEW_REQUESTS = "case.review_requests"
CASE_REVIEWS = "case.reviews"
PENDING_APPROVAL = "pending_approval"
REVIEW_DECISION = "decision"
REVIEW_SLA_EXPIRED = "sla_expired"

# Durable admite ids de instancia de 1 a 100 caracteres, sin `/ \ # ?` ni de control.
_SAFE_INSTANCE_ID = re.compile(r"[A-Za-z0-9_.:@+=-]{1,100}")


class DurableTask(Protocol):
    result: Any


class DurableTimer(DurableTask, Protocol):
    def cancel(self) -> None: ...


class ReviewContext(Protocol):
    """Lo que usa el orquestador de `DurableOrchestrationContext`."""

    @property
    def current_utc_datetime(self) -> datetime: ...

    def get_input(self) -> Any: ...

    def call_activity(self, name: str, input_: Any = None) -> DurableTask: ...

    def wait_for_external_event(self, name: str) -> DurableTask: ...

    def create_timer(self, fire_at: datetime) -> DurableTimer: ...

    def task_any(self, activities: list[DurableTask]) -> DurableTask: ...


class CaseToReview(TypedDict):
    case_id: str
    specialist: str
    sla_seconds: int


def instance_id_for(case_id: str) -> str:
    """Id de la instancia: el propio `case_id` (idempotencia y trazabilidad) si cabe; si no, un
    hash estable. El que decide usa la misma función para encontrar la espera."""
    if _SAFE_INSTANCE_ID.fullmatch(case_id):
        return case_id
    return f"case_{hashlib.sha256(case_id.encode()).hexdigest()[:40]}"


def case_to_review(outcome: Mapping[str, Any], *, sla_seconds: int) -> CaseToReview | None:
    """Lo que entra en la orquestación: solo ids y el plazo (el borrador no entra en el historial).
    `None` si el caso no espera a una persona; `ValueError` si el resultado está mal formado."""
    if outcome.get("status") != PENDING_APPROVAL:
        return None
    case_id, specialist = outcome.get("case_id"), outcome.get("specialist")
    if not isinstance(case_id, str) or not case_id or not isinstance(specialist, str):
        raise ValueError("Resultado pendiente sin case_id o especialista.")
    if sla_seconds < 60:
        raise ValueError("El SLA de revisión es de al menos 60 s.")
    return {"case_id": case_id, "specialist": specialist, "sla_seconds": sla_seconds}


def review_request(case: CaseToReview, deadline: datetime) -> dict[str, Any]:
    """Aviso a operaciones: qué caso, hasta cuándo y cómo devolver la decisión (instancia y
    evento; en GCP, la URL del callback; en AWS, el token). Sin claves: el que decide se
    autentica al enviarla."""
    return {
        "case_id": case["case_id"],
        "specialist": case["specialist"],
        "sla_seconds": case["sla_seconds"],
        "deadline": deadline.isoformat(),
        "instance_id": instance_id_for(case["case_id"]),
        "event_name": DECISION_EVENT,
        "correlation_id": case["case_id"],
    }


def decision_message(case_id: str, decision: Any) -> dict[str, Any]:
    """Solo `reviewer`, `approve` y `note`, sin validar (lo que falte llega como `None` y el
    dominio lo manda a la DLQ). `kind` y `case_id` los pone la orquestación: un revisor no puede
    redirigir su decisión a otro caso.

    En Azure la decisión llega como texto JSON y no como objeto (14 A.7): `raise_event` de
    `azure-functions-durable` 1.7 hace `json.dumps` y la envía otra vez como JSON, y el
    orquestador solo deshace una codificación. Se decodifica aquí; lo que no sea un objeto
    sigue sin campos."""
    if isinstance(decision, str):
        try:
            decision = json.loads(decision)
        except ValueError:
            decision = None
    fields: Mapping[str, Any] = decision if isinstance(decision, Mapping) else {}
    return {
        "kind": REVIEW_DECISION,
        "case_id": case_id,
        "reviewer": fields.get("reviewer"),
        "approve": fields.get("approve"),
        "note": fields.get("note", ""),
        "correlation_id": case_id,
    }


def sla_expired_message(case_id: str) -> dict[str, Any]:
    return {"kind": REVIEW_SLA_EXPIRED, "case_id": case_id, "correlation_id": case_id}


def case_review(context: ReviewContext) -> Generator[DurableTask, Any, str]:
    """Orquestador determinista: la hora sale del contexto (se repite igual en cada *replay*) y
    todo efecto va en una actividad."""
    case: CaseToReview = context.get_input()
    deadline = context.current_utc_datetime + timedelta(seconds=case["sla_seconds"])
    yield context.call_activity(NOTIFY_ACTIVITY, review_request(case, deadline))

    decision = context.wait_for_external_event(DECISION_EVENT)
    timer = context.create_timer(deadline)
    winner = yield context.task_any([decision, timer])
    if winner is decision:
        # Sin cancelarlo, la instancia no termina hasta que vence el temporizador.
        timer.cancel()
        message = decision_message(case["case_id"], decision.result)
    else:
        message = sla_expired_message(case["case_id"])
    yield context.call_activity(PUBLISH_ACTIVITY, message)
    return str(message["kind"])
