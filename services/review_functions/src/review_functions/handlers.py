"""Las dos puertas de la espera (9.P2), sin el host de Functions: arrancarla y devolver la decisión.

`function_app.py` solo las conecta a sus disparadores. El cliente real es
`DurableOrchestrationClient`; los tests usan uno en memoria con la misma forma.
"""

from __future__ import annotations

import base64
import binascii
import json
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


# ---------- Quién decide, con Entra ID delante (14 B.7) ----------

# Rol de la aplicación `genaipocs-case-review` (infra/terraform/azure-identity/case_review.tf).
REVIEWER_ROLE = "Reviews.Decide"
_OID_CLAIMS = ("http://schemas.microsoft.com/identity/claims/objectidentifier", "oid")


def reviewer_from_principal(encoded: str | None) -> str | None:
    """Quién decide según la autenticación de App Service (cabecera `X-MS-CLIENT-PRINCIPAL`:
    JSON en base64 con los claims del token ya validado). `entra:<oid>` si el token trae el rol
    `Reviews.Decide`; `None` si falta la cabecera, está mal formada o no trae el rol.

    Solo es de fiar con la autenticación de App Service activa: es ella la que pone la cabecera y
    quita la que mande el cliente. Por eso `REVIEW_DECIDE_AUTH=entra` y la autenticación van
    juntas en Terraform (`case_review_entra_client_id`). El `oid` y no el nombre: el mismo en
    todas las aplicaciones y sin datos personales en `case.reviews`."""
    if not encoded:
        return None
    try:
        principal = json.loads(base64.b64decode(encoded, validate=True))
        claims = [(str(c["typ"]), str(c["val"])) for c in principal["claims"]]
        role_type = str(principal.get("role_typ") or "roles")
    except (binascii.Error, ValueError, KeyError, TypeError):
        return None
    roles = {value for typ, value in claims if typ in {role_type, "roles"}}
    oid = next((value for typ, value in claims if typ in _OID_CLAIMS), None)
    if REVIEWER_ROLE not in roles or not oid:
        return None
    return f"entra:{oid}"
