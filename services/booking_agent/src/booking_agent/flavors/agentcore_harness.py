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

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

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


# ---------- Contrato publicado (7.P4) ----------
# `agentcore_harness.tf` crea el harness desde este fichero, generado con el mismo `AgentSpec`
# (prompt, tools, `allowedTools`, `maxIterations`): la definición desplegada y la del emulador no
# pueden divergir. El modelo lo fija Terraform (`agentcore_harness_model_id`). Regenerar:
#     uv run python -m booking_agent.flavors.agentcore_harness --update
CONTRACT_PATH = Path(__file__).resolve().parents[3] / "contracts" / "agentcore_harness.json"


def contract() -> dict[str, Any]:
    from booking_agent.spec import build_booking_spec
    from genaipocs_core.adapters.local_retrieval import LocalRetrieval
    from genaipocs_core.adapters.memory import (
        HashingEmbedding,
        InMemoryPreferenceStore,
        InMemoryUnitOfWork,
    )
    from genaipocs_core.adapters.ticketing_local import UnitOfWorkTicketing
    from genaipocs_core.application.retrieval import RetrievalService
    from genaipocs_core.application.tools import build_ticketing_tools

    # Solo se necesitan el prompt y los esquemas: las tools no se ejecutan al generar.
    uow = InMemoryUnitOfWork()
    spec = build_booking_spec(
        ticketing_tools=build_ticketing_tools(UnitOfWorkTicketing(lambda: uow)),
        retrieval=RetrievalService(LocalRetrieval([], embeddings=HashingEmbedding(64))),
        preferences=InMemoryPreferenceStore(),
    )
    definition = harness_definition(
        spec.system_prompt, spec.tools, model_id="", max_iterations=spec.max_iterations
    )
    del definition["model"]
    return definition


def render_contract() -> str:
    return json.dumps(contract(), ensure_ascii=False, indent=2) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Definición del AgentCore harness (Terraform).")
    parser.add_argument("--update", action="store_true", help="Reescribe el fichero")
    args = parser.parse_args(argv)
    rendered = render_contract()
    if args.update:
        CONTRACT_PATH.write_text(rendered, encoding="utf-8")
        print(f"actualizado {CONTRACT_PATH.name}")
        return 0
    if not CONTRACT_PATH.exists() or CONTRACT_PATH.read_text(encoding="utf-8") != rendered:
        print(f"{CONTRACT_PATH.name} desactualizado: ejecuta con --update")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
