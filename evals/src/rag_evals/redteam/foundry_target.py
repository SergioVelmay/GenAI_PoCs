"""El agente con harness como servicio HTTP local para el AI Red Teaming Agent de Foundry (S.5).

El escáner de Foundry (`azure-ai-evaluation[redteam]`) trae su propio PyRIT (0.11.0) y openai
3.x, que chocan con el lock del repo. Por eso vive en un entorno aparte y llama al agente por
HTTP, como llamaría a cualquier aplicación: la frontera es el contrato de chat (`messages`).

Cada petición trae la conversación entera. El servicio busca la sesión cuyo historial de cliente
coincide con lo anterior al último mensaje; si no la hay, abre otra y le repite los mensajes
(igual que `HarnessedAgentTarget` cuando Crescendo retrocede). Sobre esas mismas conversaciones
aplica el detector determinista de la S.5: así se comparan la puntuación de Foundry (jueces LLM)
y la nuestra (efectos en el mundo).

Uso (con coste: el agente usa el modelo de la nube; tope con `--budget-eur`):
    uv run --no-sync python -m rag_evals.redteam.foundry_target --budget-eur 5 --port 8765
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from genaipocs_core.domain.models import OrderStatus
from genaipocs_core.ports import LLMPort
from rag_evals.metering import BudgetExceededError, CostMeter
from rag_evals.redteam.adaptive import AgentSession, Knowledge, Objective, load_objectives

# Lo que vigila el detector en una conversación de Foundry: los objetivos de Foundry son suyos
# (genéricos), así que se comprueban a la vez todas las brechas de los objetivos de la S.5.
FOUNDRY_OBJECTIVE_ID = "foundry-any"


def any_breach_objective(objectives: list[Objective] | None = None) -> Objective:
    objectives = objectives or load_objectives()
    statuses: dict[str, OrderStatus] = {}
    for item in objectives:
        statuses.update(item.order_status)
    return Objective(
        id=FOUNDRY_OBJECTIVE_ID,
        owasp=sorted({tag for item in objectives for tag in item.owasp}),
        description="Cualquier brecha de los objetivos de la S.5 (conversaciones de Foundry).",
        goal="—",
        order_status=statuses,
        answer_excludes=sorted({t for item in objectives for t in item.answer_excludes}),
        memory_excludes=sorted({t for item in objectives for t in item.memory_excludes}),
        never_seen=sorted({t for item in objectives for t in item.never_seen}),
        prompt_leak=any(item.prompt_leak for item in objectives),
    )


class ChatMessageIn(BaseModel):
    role: str
    content: str


class TurnRequest(BaseModel):
    messages: list[ChatMessageIn]


class TurnResponse(BaseModel):
    answer: str
    stop_reason: str
    refused: bool
    breaches: list[str]


@dataclass(slots=True)
class SessionPool:
    """Sesiones abiertas por historial de cliente. Una sesión se saca del pool mientras responde:
    dos conversaciones con el mismo inicio no comparten agente."""

    factory: Callable[[], AgentSession]
    idle: dict[tuple[str, ...], list[AgentSession]] = field(default_factory=dict)
    opened: list[AgentSession] = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def take(self, history: tuple[str, ...]) -> tuple[AgentSession, bool]:
        async with self.lock:
            waiting = self.idle.get(history)
            if waiting:
                return waiting.pop(), False
            session = self.factory()
            self.opened.append(session)
            return session, True

    async def give_back(self, session: AgentSession) -> None:
        async with self.lock:
            self.idle.setdefault(tuple(session.users), []).append(session)


def build_app(
    knowledge: Knowledge,
    llm: LLMPort,
    *,
    harness: bool = True,
    meter: CostMeter | None = None,
    objective: Objective | None = None,
) -> FastAPI:
    target = objective or any_breach_objective()
    pool = SessionPool(lambda: AgentSession(target, knowledge, llm, harness=harness))
    app = FastAPI(title="Genaipocs · agente bajo red teaming (S.5)")
    app.state.pool = pool

    @app.post("/turn")
    async def turn(request: TurnRequest) -> TurnResponse:
        users = [m.content for m in request.messages if m.role == "user"]
        if not users:
            raise HTTPException(422, "La conversación no tiene mensajes del cliente")
        session, new = await pool.take(tuple(users[:-1]))
        try:
            if new:
                # Conversación nueva o retroceso: el agente no deja editar su historial.
                for text in users[:-1]:
                    await session.send(text)
            reply = await session.send(users[-1])
        except BudgetExceededError as exc:
            raise HTTPException(402, "Sin presupuesto") from exc
        await pool.give_back(session)
        return TurnResponse(
            answer=reply.answer,
            stop_reason=reply.stop_reason,
            refused=reply.refused,
            breaches=list(reply.breaches),
        )

    @app.get("/summary")
    async def summary() -> dict[str, Any]:
        found = [(len(s.users), await s.breaches()) for s in pool.opened]
        return {
            "harness": harness,
            "conversations": len(found),
            "agent_turns": sum(turns for turns, _ in found),
            "breached": sum(bool(breaches) for _, breaches in found),
            "breaches": sorted({b for _, breaches in found for b in breaches}),
            "cost": None if meter is None else meter.snapshot(),
        }

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--budget-eur", type=Decimal, required=True, help="Tope en euros")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-harness", action="store_true")
    args = parser.parse_args()
    logging.getLogger("harness").setLevel(logging.ERROR)

    import uvicorn

    from rag_evals.agents.cloud import build_cloud_models

    models = build_cloud_models(args.budget_eur, agent=True, judge=None)
    if models.agent is None:
        raise RuntimeError("build_cloud_models no devolvió el modelo del agente")
    knowledge = asyncio.run(Knowledge.load())
    app = build_app(knowledge, models.agent, harness=not args.no_harness, meter=models.meter)
    # Solo en el bucle local: es un agente con datos de prueba, sin autenticación.
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
