"""Composición de la memoria del agente (`AGENT_MEMORY__BACKEND`, pasada 7.P1).

Los adaptadores de memoria gestionada existían desde la fase 7 (AgentCore) y la 7.G3 (Sessions
y Memory Bank), pero el agente siempre arrancaba con la memoria en proceso. Aquí se elige uno por
configuración, como el LLM (`llm_factory`) o el retrieval:

| Backend | Hilos (`CheckpointStore`) | Preferencias (`PreferenceStore`) |
|---|---|---|
| `memory` | En proceso | En proceso |
| `agentcore` | Eventos de AgentCore Memory | Registros a largo plazo de AgentCore Memory |
| `agentplatform` | Sessions | Memory Bank |
| `foundry` | En proceso (*) | Memoria de Foundry |

(*) Azure no tiene un almacén gestionado de hilos fuera del agente: el historial gestionado es
la `conversation` del sabor `foundry`, que no compacta. Los demás sabores guardan sus hilos con
nuestro `CheckpointStore` (en producción, PostgreSQL o Cosmos DB, fase 14).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from genaipocs_core.adapters.memory import InMemoryCheckpointStore, InMemoryPreferenceStore
from genaipocs_core.config import AgentMemoryBackend, Settings
from genaipocs_core.ports.memory import CheckpointStore, PreferenceStore


@dataclass(frozen=True, slots=True)
class AgentMemory:
    backend: AgentMemoryBackend
    checkpoints: CheckpointStore
    preferences: PreferenceStore


def _agentcore_memory(settings: Settings) -> AgentMemory:
    import boto3

    from genaipocs_core.adapters.agentcore_memory import (
        AgentCoreCheckpointStore,
        AgentCorePreferenceStore,
    )

    memory_id = settings.agentcore.memory_id
    if not memory_id:
        raise ValueError("Falta AGENTCORE__MEMORY_ID (salida agentcore_memory_id de Terraform).")
    bedrock = settings.bedrock
    session = boto3.Session(profile_name=bedrock.profile or None, region_name=bedrock.region)
    client = session.client("bedrock-agentcore")
    return AgentMemory(
        "agentcore",
        AgentCoreCheckpointStore(client, memory_id),
        AgentCorePreferenceStore(client, memory_id),
    )


@asynccontextmanager
async def open_agent_memory(settings: Settings) -> AsyncIterator[AgentMemory]:
    """La memoria del backend configurado; cierra los clientes que lo necesitan al salir."""
    match settings.agent_memory.backend:
        case "memory":
            yield AgentMemory("memory", InMemoryCheckpointStore(), InMemoryPreferenceStore())
        case "agentcore":
            yield _agentcore_memory(settings)
        case "agentplatform":
            from genaipocs_core.adapters.memory_bank import build_agent_platform_memory

            checkpoints, preferences = build_agent_platform_memory(settings)
            yield AgentMemory("agentplatform", checkpoints, preferences)
        case "foundry":
            from genaipocs_core.adapters.foundry_memory import open_foundry_memory

            async with open_foundry_memory(settings) as foundry:
                yield AgentMemory("foundry", InMemoryCheckpointStore(), foundry)
