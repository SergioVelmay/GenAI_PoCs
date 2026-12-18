"""Tope de euros por conversación (LLM06, S.6) e interruptor de parada por agente (ASI10, S.6).

`ConversationBudget` es un `LLMTracer` más del gateway: suma el coste de cada llamada a la
conversación del turno en curso (la marca `GuardedRuntime` con `charging`). Antes de cada turno,
`GuardedRuntime` pregunta si la conversación ya agotó su tope y, si es así, no llama al agente.

Corta entre turnos, no a mitad: cortar dentro del bucle de tools dejaría efectos a medias. El
exceso máximo es el coste de un turno, acotado por el límite de iteraciones del agente.

El gasto vive en memoria, por réplica: con varias réplicas, cada una cuenta lo suyo (igual que
el bulkhead local). Un almacén compartido (Redis, como el rate limiting) queda para los
despliegues (13, 14 B y 15).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal

from genaipocs_core.application.llm.pricing import ExchangeRate
from genaipocs_core.ports import ChatMessage
from genaipocs_core.ports.llm import LLMResponse

logger = logging.getLogger(__name__)

CONVERSATION_BUDGET = "conversation_budget"
AGENT_DISABLED = "agent_disabled"

BUDGET_EXHAUSTED_ANSWER = (
    "Esta conversación ha llegado a su límite. Si necesitas algo más, abre una conversación "
    "nueva o escribe a soporte de Genaipocs y te atenderá una persona."
)
AGENT_DISABLED_ANSWER = (
    "El asistente de Genaipocs no está disponible en este momento. Escribe a soporte y te "
    "atenderá una persona."
)

type ConversationKey = tuple[str, str]  # (cliente, hilo): el hilo solo no es único

_CURRENT: ContextVar[ConversationKey | None] = ContextVar("harness_conversation", default=None)


class ConversationBudget:
    """Tope en euros por conversación. Los precios llegan en dólares y el tope se mide en euros."""

    def __init__(self, budget_eur: Decimal, rate: ExchangeRate) -> None:
        if budget_eur <= 0:
            raise ValueError("El tope por conversación debe ser positivo")
        self.budget_eur = budget_eur
        self._rate = rate
        self._spent_usd: dict[ConversationKey, Decimal] = {}
        self.unpriced_calls = 0

    def spent_eur(self, key: ConversationKey) -> Decimal:
        return self._rate.to_eur(self._spent_usd.get(key, Decimal(0)))

    def exhausted(self, key: ConversationKey) -> bool:
        return self.spent_eur(key) >= self.budget_eur

    @contextmanager
    def charging(self, key: ConversationKey) -> Iterator[None]:
        token = _CURRENT.set(key)
        try:
            yield
        finally:
            _CURRENT.reset(token)

    def start_generation(
        self,
        *,
        name: str,
        messages: Sequence[ChatMessage],
        metadata: Mapping[str, str],
    ) -> _Charge:
        return _Charge(self, _CURRENT.get())

    def _add(self, key: ConversationKey, cost_usd: Decimal) -> None:
        self._spent_usd[key] = self._spent_usd.get(key, Decimal(0)) + cost_usd


class _Charge:
    def __init__(self, budget: ConversationBudget, key: ConversationKey | None) -> None:
        self._budget = budget
        self._key = key

    def first_token(self) -> None:
        return None

    def finish(self, response: LLMResponse, *, cost_usd: Decimal | None) -> None:
        if self._key is None:
            return  # llamada fuera de un turno de agente (juez, clasificador): no es del cliente
        if cost_usd is None:
            # Sin precio no se puede acotar. No se bloquea (sería tumbar el servicio por un
            # modelo nuevo sin precio en `PriceTable`), pero se cuenta y se avisa.
            self._budget.unpriced_calls += 1
            logger.warning("Modelo sin precio en el tope por conversación: %s", response.model)
            return
        self._budget._add(self._key, cost_usd)

    def fail(self, error: BaseException) -> None:
        return None


def disabled_agents(names: Collection[str]) -> Callable[[], Collection[str]]:
    """Lista fija (de Settings). En la nube se lee de App Configuration sin redesplegar."""
    frozen = frozenset(names)
    return lambda: frozen
