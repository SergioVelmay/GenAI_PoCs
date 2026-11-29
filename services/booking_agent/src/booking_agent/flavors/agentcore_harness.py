"""Sabor carril A (AWS): AgentCore harness con *inline functions* ejecutadas en el cliente.

El equivalente de `foundry` en AWS (pasada 7.P3). El bucle es del harness, pero cada llamada a
una tool vuelve al cliente: aquí se cuentan las iteraciones y se ejecutan las tools con el
`JournaledExecutor`. Sin nube, `create` usa `LocalHarness` con la misma definición.

Límite de iteraciones: el harness no admite añadir un mensaje del asistente a la sesión y,
con una llamada inline pendiente, solo se reanuda con su resultado. Al cortar en
`max_iterations` el hilo **rota de sesión** (la siguiente pregunta empieza en una limpia): el
turno fallido no se arrastra, a cambio de perder el historial anterior de ese hilo.
"""

from __future__ import annotations

import asyncio

from booking_agent.managed.agentcore import runtime_session_id
from booking_agent.managed.agentcore_harness import (
    HarnessClient,
    LocalHarness,
    harness_definition,
    tool_results,
    user_text,
)
from booking_agent.runtime import AgentDeps, AgentTurn
from genaipocs_core.application.agents import render_session_context
from genaipocs_core.application.tools import ToolContext
from genaipocs_core.ports.memory import ThreadAccessError

LOCAL_MODEL = "local-emulator"


class AgentCoreHarnessAgent:
    flavor = "agentcore_harness"

    def __init__(self, deps: AgentDeps, client: HarnessClient) -> None:
        self._deps = deps
        self._client = client
        # hilo -> (dueño, sesión). En producción, tabla propia: el harness no sabe de dueños.
        self._threads: dict[str, tuple[str, str]] = {}
        self._rotations: dict[str, int] = {}

    def _session(self, thread_id: str, customer_id: str) -> str:
        if (known := self._threads.get(thread_id)) is not None:
            if known[0] != customer_id:
                raise ThreadAccessError(f"Hilo {thread_id} no encontrado.")
            return known[1]
        session = runtime_session_id(customer_id, thread_id)
        self._threads[thread_id] = (customer_id, session)
        return session

    def _rotate(self, thread_id: str, customer_id: str) -> None:
        generation = self._rotations.get(thread_id, 0) + 1
        self._rotations[thread_id] = generation
        session = runtime_session_id(customer_id, f"{thread_id}#{generation}")
        self._threads[thread_id] = (customer_id, session)

    async def respond(self, thread_id: str, message_text: str, context: ToolContext) -> AgentTurn:
        deps = self._deps
        customer = context.customer_id
        session = self._session(thread_id, customer)
        system = [deps.spec.system_prompt]
        if extra := render_session_context(await deps.preferences.get(customer), ""):
            system.append(extra)
        messages = [user_text(message_text)]
        for _ in range(deps.spec.max_iterations):
            reply = await self._client.invoke(
                session_id=session, actor_id=customer, messages=messages, system=system
            )
            if not reply.calls:
                return AgentTurn(reply.text, "answer")
            executions = await asyncio.gather(
                *(deps.executor.execute(call, context) for call in reply.calls)
            )
            messages = [tool_results(executions)]
        self._rotate(thread_id, customer)
        return AgentTurn(deps.spec.fallback_answer, "max_iterations")


def create(deps: AgentDeps) -> AgentCoreHarnessAgent:
    """Por defecto, el emulador local (sin nube): mismo bucle y misma definición del harness."""
    definition = harness_definition(
        deps.spec.system_prompt,
        deps.spec.tools,
        model_id=LOCAL_MODEL,
        max_iterations=deps.spec.max_iterations,
    )
    return AgentCoreHarnessAgent(deps, LocalHarness(deps.llm, definition))


def create_cloud(deps: AgentDeps, client: HarnessClient) -> AgentCoreHarnessAgent:
    """Contra el harness real (`BotoHarnessClient`), creado con Terraform
    (`agentcore_harness.tf`, 7.P4) desde la misma definición."""
    return AgentCoreHarnessAgent(deps, client)
