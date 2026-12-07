"""Fase 12.P2: prompts publicados en Foundry como *prompt agents* versionados (doble).

El doble imita `AIProjectClient.agents` de `azure-ai-projects` 2.4 con sus modelos reales
(`AgentDetails`, `AgentVersionDetails`, `PromptAgentDefinition`): `get` falla con
`ResourceNotFoundError` si el agente no existe y `create_version` lo crea o le añade una versión
numerada por el servicio. mypy comprueba que el `Protocol` del adaptador encaja con el SDK
instalado. Se sustituye por respuestas reales en la primera validación en la nube.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest
from azure.ai.projects.models import (
    AgentDefinition,
    AgentDetails,
    AgentObjectType,
    AgentObjectVersions,
    AgentVersionDetails,
    PromptAgentDefinition,
    WorkflowAgentDefinition,
)
from azure.core.exceptions import ResourceNotFoundError

from genaipocs_core.adapters.foundry_prompts import AgentsClient, FoundryPromptStore, agent_name
from genaipocs_core.application.prompts import Prompt
from genaipocs_core.config import FoundryIQSettings, Settings
from rag_evals.llmops.prompts import Entry, apply_publish, plan_publish

if TYPE_CHECKING:
    from azure.ai.projects import AIProjectClient

MODEL = "gpt-4.1-mini"
NOW = datetime(2026, 12, 6, tzinfo=UTC)


def _sdk_client_fits_the_port(client: AIProjectClient) -> AgentsClient:
    """mypy comprueba que el `Protocol` del adaptador encaja con el SDK instalado."""
    return client.agents


class FakeAgents:
    def __init__(self) -> None:
        self.agents: dict[str, list[AgentVersionDetails]] = {}
        self.calls: list[str] = []

    def get(self, agent_name: str, **kwargs: Any) -> AgentDetails:
        if agent_name not in self.agents:
            raise ResourceNotFoundError(f"Agent {agent_name} not found")
        versions = self.agents[agent_name]
        return AgentDetails(
            object=AgentObjectType.AGENT,
            id=agent_name,
            name=agent_name,
            versions=AgentObjectVersions(latest=versions[-1]),
        )

    def create_version(
        self,
        agent_name: str,
        *,
        definition: AgentDefinition,
        metadata: dict[str, str] | None = None,
        description: str | None = None,
        **kwargs: Any,
    ) -> AgentVersionDetails:
        versions = self.agents.setdefault(agent_name, [])
        version = AgentVersionDetails(
            metadata=metadata or {},
            object=AgentObjectType.AGENT_VERSION,
            id=f"{agent_name}:{len(versions) + 1}",
            name=agent_name,
            version=str(len(versions) + 1),
            description=description,
            created_at=NOW,
            definition=definition,
        )
        versions.append(version)
        self.calls.append(f"create_version {agent_name} {metadata and metadata['version_name']}")
        return version


def test_a_new_project_starts_at_the_current_git_version_and_adds_versions() -> None:
    fake = FakeAgents()
    store = FoundryPromptStore(fake, model=MODEL)
    # Como los prompts reales: Git ya va por la v2 al estrenar el proyecto.
    v2 = Prompt("demo-agent", 2, "Demo.", "Eres el agente de demo de Genaipocs.\n")
    v3 = Prompt("demo-agent", 3, "Demo.", "Eres el agente de demo de Genaipocs, v3.\n")

    for prompt in (v2, v3):
        entries = [Entry("demo", prompt)]
        steps = plan_publish(entries, store)
        assert [s.action for s in steps] == ["create"]
        assert apply_publish(entries, steps, store, "abc1234def") == 1

    assert fake.calls == [
        "create_version prompt-demo-agent git-v2-abc1234",
        "create_version prompt-demo-agent git-v3-abc1234",
    ]
    latest = store.latest("demo-agent")
    assert latest is not None
    assert (latest.version, latest.git_version, latest.text) == (2, 3, v3.text)
    stored = fake.agents["prompt-demo-agent"][-1]
    assert isinstance(stored.definition, PromptAgentDefinition)
    assert (stored.definition.kind, stored.definition.model) == ("prompt", MODEL)
    assert stored.metadata["sha256"] == v3.sha256
    assert stored.metadata["labels"] == "production git-v3"
    # Volver a publicar no hace nada; otro texto con la misma versión es un conflicto.
    assert [s.action for s in plan_publish([Entry("demo", v3)], store)] == ["up_to_date"]
    changed = Prompt("demo-agent", 3, "Demo.", "Otro texto.\n")
    assert [s.action for s in plan_publish([Entry("demo", changed)], store)] == ["conflict"]


def test_an_unpublished_prompt_has_no_latest_version() -> None:
    assert FoundryPromptStore(FakeAgents(), model=MODEL).latest("nuevo") is None


def test_an_agent_of_another_kind_with_the_same_name_is_an_error() -> None:
    fake = FakeAgents()
    fake.create_version("prompt-demo-agent", definition=WorkflowAgentDefinition(workflow="x"))

    with pytest.raises(ValueError, match="no es un prompt agent"):
        FoundryPromptStore(fake, model=MODEL).latest("demo-agent")


def test_agent_names_are_prefixed_and_must_be_valid_for_foundry() -> None:
    assert agent_name("booking-agent") == "prompt-booking-agent"
    for invalid in ("case_rules", "demo-", "x" * 57):
        with pytest.raises(ValueError, match="no es un nombre de agente válido"):
            agent_name(invalid)


def test_the_repo_prompts_publish_within_foundry_limits() -> None:
    # Los 22 prompts reales en un proyecto vacío: nombres válidos y únicos, metadatos dentro de
    # los límites (16 pares, claves de 64 y valores de 512) y una segunda pasada sin cambios.
    from rag_evals.llmops.prompts import discover

    entries = discover()
    fake = FakeAgents()
    store = FoundryPromptStore(fake, model=MODEL)
    steps = plan_publish(entries, store)
    assert [s.action for s in steps] == ["create"] * 22
    apply_publish(entries, steps, store, "0123456789abcdef")

    assert len(fake.agents) == 22
    for [version] in fake.agents.values():
        assert len(version.metadata) <= 16
        assert all(len(k) <= 64 and len(v) <= 512 for k, v in version.metadata.items())
    assert {s.action for s in plan_publish(entries, store)} == {"up_to_date"}


def test_from_settings_needs_the_project_endpoint() -> None:
    with pytest.raises(ValueError, match="FOUNDRY_IQ__PROJECT_ENDPOINT"):
        # Explícito: no depende de FOUNDRY_IQ__* del shell de quien ejecuta.
        FoundryPromptStore.from_settings(Settings(foundry_iq=FoundryIQSettings()))


def test_a_rest_response_deserializes_into_a_prompt_agent() -> None:
    # Como llegaría del servicio (JSON): el discriminador `kind` da `PromptAgentDefinition`.
    payload = {
        "object": "agent",
        "id": "prompt-demo-agent",
        "name": "prompt-demo-agent",
        "versions": {
            "latest": {
                "object": "agent.version",
                "id": "prompt-demo-agent:1",
                "name": "prompt-demo-agent",
                "version": "1",
                "created_at": 1765000000,
                "metadata": {"git_version": "2"},
                "definition": {"kind": "prompt", "model": MODEL, "instructions": "Hola.\n"},
            }
        },
    }

    class RestAgents(FakeAgents):
        def get(self, agent_name: str, **kwargs: Any) -> AgentDetails:
            return AgentDetails(payload)

    latest = FoundryPromptStore(RestAgents(), model=MODEL).latest("demo-agent")

    assert latest is not None
    assert (latest.version, latest.git_version, latest.text) == (1, 2, "Hola.\n")
