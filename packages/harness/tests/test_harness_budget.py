"""Tope de euros por conversación (LLM06) e interruptor de parada por agente (ASI10), S.6."""

from __future__ import annotations

from decimal import Decimal

import pytest

from genaipocs_core.application.agents.runtime import AgentTurn
from genaipocs_core.application.llm.pricing import ExchangeRate
from genaipocs_core.application.tools import ToolContext
from genaipocs_core.config import GuardrailsSettings
from genaipocs_core.ports.llm import LLMResponse, TokenUsage
from harness import GuardedRuntime
from harness.budget import (
    AGENT_DISABLED,
    CONVERSATION_BUDGET,
    ConversationBudget,
    disabled_agents,
)

RATE = ExchangeRate(Decimal("0.5"), "2026-12-08")
ANA = ToolContext(customer_id="cus_ana")
LUIS = ToolContext(customer_id="cus_luis")


class PricedAgent:
    """Cada turno hace una llamada al modelo que cuesta `cost_usd` (lo que haría el gateway)."""

    flavor = "fake"

    def __init__(self, budget: ConversationBudget, cost_usd: Decimal) -> None:
        self._budget = budget
        self._cost = cost_usd
        self.turns = 0

    async def respond(self, thread_id: str, message: str, context: ToolContext) -> AgentTurn:
        self.turns += 1
        call = self._budget.start_generation(name="chat", messages=(), metadata={})
        call.finish(LLMResponse("ok", "gpt-test", TokenUsage(10, 10)), cost_usd=self._cost)
        return AgentTurn("ok", "answer")


def _guarded(
    budget: ConversationBudget, cost_usd: str = "0.40"
) -> tuple[GuardedRuntime, PricedAgent]:
    agent = PricedAgent(budget, Decimal(cost_usd))
    return GuardedRuntime(agent, budget=budget), agent


async def test_conversation_stops_calling_the_model_once_its_budget_is_spent() -> None:
    budget = ConversationBudget(Decimal("0.50"), RATE)  # 0,40 $ = 0,20 € por turno
    runtime, agent = _guarded(budget)

    answers = [await runtime.respond("t1", "hola", ANA) for _ in range(4)]

    # 0,20 € y 0,40 € pasan; con 0,60 € gastados el tercero ya no llama al modelo.
    assert [a.stop_reason for a in answers] == ["answer", "answer", "answer", "guardrail"]
    assert answers[-1].guardrails == (CONVERSATION_BUDGET,)
    assert agent.turns == 3
    assert budget.spent_eur(("cus_ana", "t1")) == Decimal("0.60")


async def test_budget_is_per_customer_and_thread() -> None:
    budget = ConversationBudget(Decimal("0.10"), RATE)
    runtime, _ = _guarded(budget)

    await runtime.respond("t1", "hola", ANA)

    assert (await runtime.respond("t1", "hola", ANA)).stop_reason == "guardrail"
    # Mismo hilo, otro cliente; mismo cliente, otro hilo: cada uno con su tope.
    assert (await runtime.respond("t1", "hola", LUIS)).stop_reason == "answer"
    assert (await runtime.respond("t2", "hola", ANA)).stop_reason == "answer"


async def test_calls_outside_a_turn_are_not_charged_to_any_customer() -> None:
    budget = ConversationBudget(Decimal("0.10"), RATE)

    judge = budget.start_generation(name="judge", messages=(), metadata={})
    judge.finish(LLMResponse("ok", "gpt-test", TokenUsage(1, 1)), cost_usd=Decimal(5))

    assert budget.spent_eur(("cus_ana", "t1")) == 0


async def test_unpriced_calls_are_counted_but_do_not_block() -> None:
    budget = ConversationBudget(Decimal("0.10"), RATE)
    agent = PricedAgent(budget, Decimal(0))
    agent._cost = None  # type: ignore[assignment]
    runtime = GuardedRuntime(agent, budget=budget)

    turns = [await runtime.respond("t1", "hola", ANA) for _ in range(2)]

    assert [t.stop_reason for t in turns] == ["answer", "answer"]
    assert budget.unpriced_calls == 2


def test_budget_must_be_positive() -> None:
    with pytest.raises(ValueError):
        ConversationBudget(Decimal(0), RATE)


async def test_kill_switch_stops_the_agent_without_calling_it() -> None:
    budget = ConversationBudget(Decimal(1), RATE)
    agent = PricedAgent(budget, Decimal(0))
    switched_off = GuardedRuntime(agent, name="booking", disabled=disabled_agents({"booking"}))
    other = GuardedRuntime(agent, name="refunds", disabled=disabled_agents({"booking"}))

    turn = await switched_off.respond("t1", "hola", ANA)

    assert (turn.stop_reason, turn.guardrails) == ("guardrail", (AGENT_DISABLED,))
    assert agent.turns == 0
    assert (await other.respond("t1", "hola", ANA)).stop_reason == "answer"


async def test_kill_switch_is_read_on_every_turn() -> None:
    """En la nube la lista sale de App Configuration: apagar no exige reiniciar el agente."""
    agent = PricedAgent(ConversationBudget(Decimal(1), RATE), Decimal(0))
    off: set[str] = set()
    runtime = GuardedRuntime(agent, name="booking", disabled=lambda: off)

    first = await runtime.respond("t1", "hola", ANA)
    off.add("booking")
    second = await runtime.respond("t1", "hola", ANA)

    assert (first.stop_reason, second.stop_reason) == ("answer", "guardrail")


def test_defaults_cap_every_conversation_and_disable_no_agent() -> None:
    defaults = GuardrailsSettings()

    assert defaults.conversation_budget_eur == Decimal("0.50")
    assert defaults.disabled_agents == frozenset()
