"""App de Durable Functions de la espera humana con SLA (pasada 9.P2; Terraform en la 9.P3).

Raíz de la app para el host de Functions (modelo de programación v2 de Python). Solo conecta
disparadores y enlaces: la lógica está en `review_functions` y se prueba sin host.

- `start_case_review` (cola `case.outcomes`): abre la espera de los casos pendientes, una vez.
- `case_review` (orquestación): avisa, espera la decisión o el SLA y reenvía.
- `notify_reviewers` (actividad → `case.review_requests`): aviso con la instancia y el evento.
- `publish_review` (actividad → `case.reviews`): decisión o `sla_expired` para el rol `review`.
- `decide` (HTTP POST `/api/reviews/{case_id}`): operaciones entrega la decisión (`raise_event`).

Configuración (app settings): `SERVICEBUS__fullyQualifiedNamespace` (conexión con identidad
gestionada, sin cadenas con clave) y `REVIEW_SLA_SECONDS`. El HTTP exige clave de función; en la
fase 14, Entra ID delante (Easy Auth) para saber quién decide.
"""

from __future__ import annotations

import json
import os
from collections.abc import Generator
from typing import Any

import azure.durable_functions as df
import azure.functions as func

from review_functions.handlers import send_decision, start_review
from review_functions.orchestration import (
    CASE_OUTCOMES,
    CASE_REVIEW_REQUESTS,
    CASE_REVIEWS,
    NOTIFY_ACTIVITY,
    ORCHESTRATOR,
    PUBLISH_ACTIVITY,
    DurableTask,
    case_review,
)

SERVICEBUS = (
    "SERVICEBUS"  # Prefijo de la conexión con identidad: SERVICEBUS__fullyQualifiedNamespace.
)

app = df.DFApp(http_auth_level=func.AuthLevel.FUNCTION)


@app.service_bus_queue_trigger(arg_name="message", connection=SERVICEBUS, queue_name=CASE_OUTCOMES)
@app.durable_client_input(client_name="client")
async def start_case_review(message: func.ServiceBusMessage, client: Any) -> None:
    # Un resultado mal formado lanza: Service Bus lo reintenta y acaba en su DLQ.
    outcome = json.loads(message.get_body())
    await start_review(outcome, client, sla_seconds=int(os.environ["REVIEW_SLA_SECONDS"]))


@app.function_name(ORCHESTRATOR)
@app.orchestration_trigger(context_name="context")
def case_review_orchestrator(context: Any) -> Generator[DurableTask, Any, str]:
    return (yield from case_review(context))


@app.function_name(NOTIFY_ACTIVITY)
@app.activity_trigger(input_name="request")
@app.service_bus_queue_output(
    arg_name="out", connection=SERVICEBUS, queue_name=CASE_REVIEW_REQUESTS
)
# `dict` y no `dict[str, Any]`: el worker de Python de Azure rechaza un genérico en un parámetro
# de enlace ("binding request has invalid non-type annotation") y no indexa ninguna función
# de la app (14 A.7). El import local no lo comprueba: lo cubre un test del registro.
def notify_reviewers_activity(request: dict, out: func.Out[str]) -> None:  # type: ignore[type-arg]
    out.set(json.dumps(request, ensure_ascii=False))


@app.function_name(PUBLISH_ACTIVITY)
@app.activity_trigger(input_name="message")
@app.service_bus_queue_output(arg_name="out", connection=SERVICEBUS, queue_name=CASE_REVIEWS)
def publish_review_activity(message: dict, out: func.Out[str]) -> None:  # type: ignore[type-arg]
    out.set(json.dumps(message, ensure_ascii=False))


@app.route(route="reviews/{case_id}", methods=["POST"])
@app.durable_client_input(client_name="client")
async def decide(req: func.HttpRequest, client: Any) -> func.HttpResponse:
    try:
        decision = req.get_json()
    except ValueError:
        return _json(400, "El cuerpo debe ser JSON: {reviewer, approve, note}.")
    result = await send_decision(req.route_params["case_id"], decision, client)
    return _json(result.status_code, result.detail)


def _json(status_code: int, detail: str) -> func.HttpResponse:
    return func.HttpResponse(
        json.dumps({"detail": detail}, ensure_ascii=False),
        status_code=status_code,
        mimetype="application/json",
    )
