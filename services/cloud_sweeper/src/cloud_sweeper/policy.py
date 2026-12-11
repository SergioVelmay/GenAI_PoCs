"""Regla del barrido de la red de seguridad de costes (fase 14 A.9): Python puro, sin nube.

Cada recurso lleva dos etiquetas que pone Terraform:

- `layer`: `base` (coste 0 en reposo; nunca se borra) o `ephemeral` (cobra solo por existir).
- `expires_on`: hasta cuándo puede vivir un recurso efímero (`2026-12-11` = medianoche UTC de ese
  día, o con hora: `2026-12-11T18:00:00Z`).

La decisión es determinista y conservadora con lo que no entiende: un recurso sin `layer` (creado
a mano o por el propio servicio) no se toca, solo se informa. Un efímero sin caducidad legible sí
se borra: por definición no debe sobrevivir a la sesión que lo creó.

Es la misma regla para Azure, AWS y GCP: solo cambia el adaptador que lista y borra.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum

LAYER_TAG = "layer"
EXPIRES_TAG = "expires_on"


class Layer(StrEnum):
    BASE = "base"
    EPHEMERAL = "ephemeral"


class Reason(StrEnum):
    BASE = "base"  # coste 0: se queda
    NOT_EXPIRED = "vigente"  # efímero dentro de su plazo
    EXPIRED = "caducado"
    NO_EXPIRY = "sin_caducidad"  # efímero sin fecha legible
    BUDGET = "presupuesto"  # gasto por encima del umbral: cae toda la capa efímera
    UNTAGGED = "sin_etiqueta"  # no lo gestiona la política: revisar a mano
    UNKNOWN_LAYER = "capa_desconocida"


@dataclass(frozen=True, slots=True)
class CloudResource:
    id: str
    name: str
    type: str
    tags: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Decision:
    resource: CloudResource
    delete: bool
    reason: Reason
    expires_at: datetime | None = None


def parse_expiry(value: str | None) -> datetime | None:
    """Fecha (`AAAA-MM-DD`, medianoche UTC) o instante ISO 8601; `None` si no se entiende."""
    if not value:
        return None
    text = value.strip()
    try:
        if len(text) == 10:
            return datetime.combine(date.fromisoformat(text), datetime.min.time(), tzinfo=UTC)
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    # Sin zona horaria no se adivina: la etiqueta la escribe Terraform y debe ser explícita.
    return moment.astimezone(UTC) if moment.tzinfo else None


def classify(resource: CloudResource, *, now: datetime, budget_exceeded: bool) -> Decision:
    """Decide si el barrido borra el recurso y por qué."""
    tags = {key.lower(): value for key, value in resource.tags.items()}
    layer = tags.get(LAYER_TAG)
    if layer is None:
        return Decision(resource, delete=False, reason=Reason.UNTAGGED)
    if layer == Layer.BASE:
        return Decision(resource, delete=False, reason=Reason.BASE)
    if layer != Layer.EPHEMERAL:
        return Decision(resource, delete=False, reason=Reason.UNKNOWN_LAYER)

    expires_at = parse_expiry(tags.get(EXPIRES_TAG))
    if budget_exceeded:
        return Decision(resource, delete=True, reason=Reason.BUDGET, expires_at=expires_at)
    if expires_at is None:
        return Decision(resource, delete=True, reason=Reason.NO_EXPIRY)
    if now >= expires_at:
        return Decision(resource, delete=True, reason=Reason.EXPIRED, expires_at=expires_at)
    return Decision(resource, delete=False, reason=Reason.NOT_EXPIRED, expires_at=expires_at)


def budget_exceeded(spend_ratio: float | None, *, kill_ratio: float) -> bool:
    """Gasto / presupuesto por encima del umbral. Sin dato (presupuesto ausente), no se actúa."""
    return spend_ratio is not None and spend_ratio >= kill_ratio
