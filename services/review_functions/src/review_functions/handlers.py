"""Las dos puertas de la espera (9.P2), sin el host de Functions: arrancarla y devolver la decisión.

`function_app.py` solo las conecta a sus disparadores. El cliente real es
`DurableOrchestrationClient`; los tests usan uno en memoria con la misma forma.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from review_functions.orchestration import (
    DECISION_EVENT,
    ORCHESTRATOR,
    case_to_review,
    instance_id_for,
)

# Estados de Durable en los que la espera sigue abierta (OrchestrationRuntimeStatus).
_WAITING = {"Pending", "Running"}


class InstanceStatus(Protocol):
    @property
    def runtime_status(self) -> Any: ...


class DurableClient(Protocol):
    """Lo que se usa de `DurableOrchestrationClient`."""

    async def start_new(
        self,
        orchestration_function_name: str,
        instance_id: str | None = None,
        client_input: Any = None,
    ) -> str: ...

    async def get_status(self, instance_id: str) -> InstanceStatus: ...

    async def raise_event(
        self, instance_id: str, event_name: str, event_data: Any = None
    ) -> None: ...


def _status_name(status: InstanceStatus) -> str | None:
    # `runtime_status` es un enum de Durable o None si la instancia no existe (404).
    value = status.runtime_status
    return None if value is None else str(getattr(value, "value", value))


async def start_review(
    outcome: Mapping[str, Any], client: DurableClient, *, sla_seconds: int
) -> str | None:
    """Disparador de `case.outcomes`: abre la espera solo para los casos pendientes y una sola
    vez por caso (el id de la instancia es el del caso). Devuelve la instancia creada o `None`.

    Una copia del mismo resultado (Service Bus entrega al menos una vez) encuentra la instancia y
    no hace nada: `start_new` con un id que ya terminó la **reiniciaría** (por defecto, Durable
    solo protege las instancias en marcha)."""
    case = case_to_review(outcome, sla_seconds=sla_seconds)
    if case is None:
        return None
    instance_id = instance_id_for(case["case_id"])
    if _status_name(await client.get_status(instance_id)) is not None:
        return None
    await client.start_new(ORCHESTRATOR, instance_id=instance_id, client_input=case)
    return instance_id


@dataclass(frozen=True, slots=True)
class DecisionResult:
    status_code: int
    detail: str


async def send_decision(case_id: str, decision: Any, client: DurableClient) -> DecisionResult:
    """HTTP de operaciones: entrega la decisión a la espera del caso, sin validarla (valida el
    dominio). 404 si no hay espera; 409 si ya terminó (decidida o vencida): una decisión tardía
    no reabre nada, como en Workflows y Step Functions."""
    instance_id = instance_id_for(case_id)
    status = _status_name(await client.get_status(instance_id))
    if status is None:
        return DecisionResult(404, f"No hay espera de revisión para {case_id}.")
    if status not in _WAITING:
        return DecisionResult(409, f"La espera de {case_id} ya terminó ({status}).")
    await client.raise_event(instance_id, DECISION_EVENT, decision)
    return DecisionResult(202, f"Decisión entregada a {case_id}.")
