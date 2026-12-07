"""Prompts publicados en Foundry como *prompt agents* versionados (12.P2).

El Foundry nuevo no tiene un registro de prompts (Prompt flow se retira el 20-04-2027): lo que
versiona es el **agente**, cuya definición (`PromptAgentDefinition`) lleva el modelo y las
instrucciones. Cada prompt de Git se publica como un *prompt agent* cuyas instrucciones son el
texto (decisión de Sergio, 06-12-2026), igual que en Agent Platform, donde un prompt también exige
un modelo. Git sigue siendo la fuente; en ejecución los prompts se leen del paquete y estos
agentes no se invocan.

Cómo encaja con `PromptStorePort` (`AIProjectClient.agents` de `azure-ai-projects` 2.4):

- Nombre: `prompt-<nombre>`. El prefijo evita chocar con los agentes reales del proyecto
  (`genaipocs-booking-agent`, `genaipocs-public-agent`) y los distingue en la consola. Foundry
  exige alfanuméricos y guiones, empezar y acabar en alfanumérico y 63 caracteres como máximo.
- Versiones inmutables numeradas por Foundry (`version`, texto con un entero): `create_version`
  crea el agente la primera vez y le añade versiones después. `get(name).versions.latest` es la
  última (excluye borradores, que aquí no se crean).
- La versión de Git y el resto del `config`, en `metadata` (16 pares como máximo; claves de 64
  caracteres y valores de 512). El modelo es el despliegue de chat de Azure OpenAI del proyecto,
  solo como referencia.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Protocol, Self

from genaipocs_core.ports.prompts import PublishedPrompt, version_name

if TYPE_CHECKING:
    from azure.ai.projects.models import AgentDefinition, AgentDetails, AgentVersionDetails

    from genaipocs_core.config import Settings

PREFIX = "prompt-"
_AGENT_NAME = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")
_MAX_METADATA_VALUE = 512
_MAX_DESCRIPTION = 512


class AgentsClient(Protocol):
    """Lo que se usa de `AIProjectClient.agents` (síncrono): la primera sobrecarga de
    `create_version`. El doble de los tests lo imita y mypy comprueba que encaja con el SDK."""

    def get(self, agent_name: str, **kwargs: Any) -> AgentDetails: ...

    def create_version(
        self,
        agent_name: str,
        *,
        definition: AgentDefinition,
        metadata: dict[str, str] | None = None,
        description: str | None = None,
        **kwargs: Any,
    ) -> AgentVersionDetails: ...


def agent_name(prompt: str) -> str:
    """El nombre del *prompt agent* de un prompt; error si Foundry no lo admitiría."""
    name = f"{PREFIX}{prompt}"
    if not _AGENT_NAME.fullmatch(name):
        raise ValueError(f"{prompt}: {name!r} no es un nombre de agente válido en Foundry")
    return name


class FoundryPromptStore:
    def __init__(self, agents: AgentsClient, *, model: str) -> None:
        self._agents = agents
        self._model = model

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        from azure.ai.projects import AIProjectClient
        from azure.identity import DefaultAzureCredential

        endpoint = settings.foundry_iq.project_endpoint
        if not endpoint:
            raise ValueError("Falta FOUNDRY_IQ__PROJECT_ENDPOINT (el proyecto de Foundry)")
        client = AIProjectClient(endpoint, DefaultAzureCredential())
        return cls(client.agents, model=settings.azure_openai.chat_deployment)

    def latest(self, name: str) -> PublishedPrompt | None:
        from azure.core.exceptions import ResourceNotFoundError

        try:
            agent = self._agents.get(agent_name(name))
        except ResourceNotFoundError:
            return None
        latest = agent.versions.latest
        if latest is None:
            return None
        from azure.ai.projects.models import PromptAgentDefinition

        definition = latest.definition
        if not isinstance(definition, PromptAgentDefinition):
            # Un agente de otro tipo con este nombre: no es nuestro, no se adivina.
            raise ValueError(f"{agent_name(name)} existe y no es un prompt agent")
        git_version = (latest.metadata or {}).get("git_version", "")
        return PublishedPrompt(
            name,
            int(latest.version),
            definition.instructions or "",
            int(git_version) if git_version.isdigit() else None,
        )

    def create(
        self,
        name: str,
        text: str,
        *,
        labels: Sequence[str],
        config: Mapping[str, object],
        commit_message: str,
    ) -> int:
        from azure.ai.projects.models import PromptAgentDefinition

        metadata = {key: str(value)[:_MAX_METADATA_VALUE] for key, value in config.items()}
        metadata["labels"] = " ".join(labels)[:_MAX_METADATA_VALUE]
        metadata["version_name"] = version_name(
            config.get("git_version", "?"), config.get("git_commit", "")
        )
        created = self._agents.create_version(
            agent_name(name),
            definition=PromptAgentDefinition(model=self._model, instructions=text),
            metadata=metadata,
            description=commit_message[:_MAX_DESCRIPTION],
        )
        return int(created.version)
