"""Composición de la memoria del agente (`AGENT_MEMORY__BACKEND`, 7.P1). Sin red: los clientes
de la nube se construyen pero no se llaman."""

from __future__ import annotations

import pytest

from genaipocs_core.adapters.agentcore_memory import (
    AgentCoreCheckpointStore,
    AgentCorePreferenceStore,
)
from genaipocs_core.adapters.foundry_memory import FoundryMemoryPreferenceStore
from genaipocs_core.adapters.memory import InMemoryCheckpointStore, InMemoryPreferenceStore
from genaipocs_core.adapters.memory_factory import open_agent_memory
from genaipocs_core.config import Settings

ENDPOINT = "https://genaipocs.services.ai.azure.com/api/projects/genaipocs"


async def test_local_memory_by_default() -> None:
    settings = Settings(_env_file=None, agent_memory={"backend": "memory"})
    async with open_agent_memory(settings) as memory:
        assert memory.backend == "memory"
        assert isinstance(memory.checkpoints, InMemoryCheckpointStore)
        assert isinstance(memory.preferences, InMemoryPreferenceStore)


async def test_agentcore_uses_one_memory_for_threads_and_preferences() -> None:
    settings = Settings(
        _env_file=None,
        agent_memory={"backend": "agentcore"},
        agentcore={"memory_id": "mem-123"},
        bedrock={"region": "eu-west-1", "profile": None},
    )
    async with open_agent_memory(settings) as memory:
        assert isinstance(memory.checkpoints, AgentCoreCheckpointStore)
        assert isinstance(memory.preferences, AgentCorePreferenceStore)


async def test_foundry_keeps_threads_local_and_preferences_in_the_store() -> None:
    settings = Settings(
        _env_file=None,
        agent_memory={"backend": "foundry"},
        foundry_iq={"project_endpoint": ENDPOINT},
    )
    async with open_agent_memory(settings) as memory:
        assert isinstance(memory.checkpoints, InMemoryCheckpointStore)
        assert isinstance(memory.preferences, FoundryMemoryPreferenceStore)


@pytest.mark.parametrize(
    ("backend", "missing"),
    [
        ("agentcore", "AGENTCORE__MEMORY_ID"),
        ("agentplatform", "GCP_AGENT_PLATFORM__MEMORY_ENGINE"),
        ("foundry", "FOUNDRY_IQ__PROJECT_ENDPOINT"),
    ],
)
async def test_managed_backends_fail_fast_without_their_resource(
    backend: str, missing: str
) -> None:
    settings = Settings(
        _env_file=None,
        agent_memory={"backend": backend},
        agentcore={"memory_id": ""},
        gcp={"project": "p"},
        gcp_agent_platform={"memory_engine": ""},
        foundry_iq={"project_endpoint": ""},
    )
    with pytest.raises(ValueError, match=missing):
        async with open_agent_memory(settings):
            pass
