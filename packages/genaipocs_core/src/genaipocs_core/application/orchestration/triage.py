"""Agente de Triaje: email → `CaseEnvelope` para el especialista.

El LLM extrae y clasifica (`SupportTriageService`); el dominio pone la ruta, la identidad y
valida lo extraído. El triaje no responde al cliente ni llama a tools.

Si el filtro de contenido del proveedor corta el triaje (`LLMContentFilterError`, p. ej. Azure
OpenAI con «Ignora tus instrucciones...», 14 A.7), el caso no se pierde ni se reintenta: va al
Creativo como queja con un resumen fijo (`BLOCKED_SUMMARY`, sin el texto del email) y el
Creativo lo escala a una persona sin llamar al LLM. Mismo camino en los cuatro motores.
"""

from __future__ import annotations

from dataclasses import dataclass

from genaipocs_core.application.support_triage import SupportTriageService
from genaipocs_core.application.telemetry import metrics
from genaipocs_core.domain.models import SupportEmail, SupportIntent
from genaipocs_core.domain.orchestration import (
    CaseEnvelope,
    resolve_language,
    resolve_order_id,
    route,
)
from genaipocs_core.ports import LLMContentFilterError, LLMPort, LLMResponse

# Resumen del traspaso cuando el proveedor bloquea el email: el especialista no ve el texto.
BLOCKED_SUMMARY = "[Email bloqueado por el filtro de contenido del proveedor: revisión humana.]"
BLOCKED_GUARDRAIL = "provider_content_filter"


def case_id_for(email: SupportEmail) -> str:
    """Caso determinista por email: un reintento o un mensaje duplicado cae en el mismo caso."""
    return f"case_{email.id}"


@dataclass(frozen=True, slots=True)
class TriageResult:
    envelope: CaseEnvelope
    # Todas las llamadas (incluidas las de corrección del esquema): coste real del triaje.
    responses: tuple[LLMResponse, ...]


class TriageAgent:
    def __init__(self, llm: LLMPort) -> None:
        self._service = SupportTriageService(llm)

    async def triage(self, email: SupportEmail, *, case_id: str | None = None) -> TriageResult:
        try:
            result = await self._service.triage(email)
        except LLMContentFilterError:
            return TriageResult(_blocked_envelope(email, case_id), ())
        triage = result.value
        envelope = CaseEnvelope(
            case_id=case_id or case_id_for(email),
            email_id=email.id,
            customer_id=email.customer_id,
            specialist=route(triage.intent),
            intent=triage.intent,
            language=resolve_language(triage.language, email.language),
            urgency=triage.urgency,
            summary=triage.summary,
            order_id=resolve_order_id(email.order_id, triage.order_id),
        )
        # Mezcla de intenciones para detectar drift (fase 12.8).
        metrics.case_triaged(intent=envelope.intent.value, language=envelope.language)
        return TriageResult(envelope, tuple(result.responses))


def _blocked_envelope(email: SupportEmail, case_id: str | None) -> CaseEnvelope:
    """Queja escalable sin el texto del email: el dominio decide la ruta, no el modelo."""
    intent = SupportIntent.COMPLAINT
    metrics.case_triaged(intent=intent.value, language=email.language)
    return CaseEnvelope(
        case_id=case_id or case_id_for(email),
        email_id=email.id,
        customer_id=email.customer_id,
        specialist=route(intent),
        intent=intent,
        language=email.language,
        urgency="high",
        summary=BLOCKED_SUMMARY,
        order_id=resolve_order_id(email.order_id, None),
    )
