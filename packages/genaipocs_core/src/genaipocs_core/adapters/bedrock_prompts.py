"""Prompts publicados en Bedrock Prompt Management (12.P1), como Langfuse (12.6) y Agent Platform.

Git sigue siendo la fuente: aquí llega una copia para que un equipo que trabaje en la consola de
Bedrock vea las mismas versiones (y, si algún día se quiere, invocar el prompt por su ARN con
`Converse`). Cómo encaja con `PromptStorePort` (cliente `bedrock-agent`):

- Un prompt tiene un **borrador** (`DRAFT`) editable y versiones **inmutables** numeradas por AWS
  desde 1 (`CreatePromptVersion` congela el borrador). Publicar es `create_prompt` (la primera
  vez) o `update_prompt` (las siguientes) y después `create_prompt_version`. El número de AWS va
  por su cuenta: el plan compara con la versión de Git guardada en la versión.
- El nombre no es el identificador: el id son 10 caracteres que pone AWS, así que se busca por
  nombre en `list_prompts` (sin `promptIdentifier` lista solo los borradores, uno por prompt).
- Sin etiquetas: la versión de Git, el commit, el sha256, el formato, el paquete y las etiquetas
  van en los metadatos de la variante (pares clave-valor que se congelan con la versión;
  `git_version` es lo que lee el plan), y `git-v3-1a2b3c4`, en la descripción de la versión.
- Un prompt tiene una sola variante (`git`) de tipo `TEXT`. El modelo es el de chat de Bedrock,
  solo como referencia: en ejecución los prompts se leen del paquete. Las llaves dobles
  (`{{x}}`) son variables para Bedrock; el texto se guarda tal cual, sin declararlas.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Self

from genaipocs_core.ports.prompts import PublishedPrompt, version_name

if TYPE_CHECKING:
    from mypy_boto3_bedrock_agent import AgentsforBedrockClient

    from genaipocs_core.config import BedrockSettings

VARIANT = "git"
# Límites de la API: descripción de 200 caracteres; valor de metadato de 1.024 y solo con estos
# caracteres (botocore no valida patrones: lo destapó el AWS Emulator con la coma de las etiquetas).
_MAX_DESCRIPTION = 200
_MAX_METADATA_VALUE = 1024
_METADATA_FORBIDDEN = re.compile(r"[^a-zA-Z0-9\s._:/=+@-]")


def metadata_value(value: object) -> str:
    """Un valor de metadato válido para Bedrock: lo no admitido pasa a `_`."""
    return _METADATA_FORBIDDEN.sub("_", str(value))[:_MAX_METADATA_VALUE]


class BedrockPromptStore:
    def __init__(self, client: AgentsforBedrockClient, *, model_id: str) -> None:
        self._client = client
        self._model_id = model_id

    @classmethod
    def from_settings(cls, settings: BedrockSettings) -> Self:
        import boto3

        session = boto3.Session(profile_name=settings.profile or None, region_name=settings.region)
        return cls(session.client("bedrock-agent"), model_id=settings.chat_model_id)

    def _summaries(self, prompt_id: str | None = None) -> Iterator[Any]:
        paginator = self._client.get_paginator("list_prompts")
        pages = (
            paginator.paginate(promptIdentifier=prompt_id) if prompt_id else paginator.paginate()
        )
        for page in pages:
            yield from page["promptSummaries"]

    def _prompt_id(self, name: str) -> str | None:
        ids = [s["id"] for s in self._summaries() if s["name"] == name and s["version"] == "DRAFT"]
        if len(ids) > 1:
            raise ValueError(f"{len(ids)} prompts se llaman {name}: no se sabe cuál es")
        return ids[0] if ids else None

    def _latest_version(self, prompt_id: str) -> int:
        """La versión más alta (0 si solo hay borrador): AWS numera sin reutilizar números."""
        numbers = [int(s["version"]) for s in self._summaries(prompt_id) if s["version"].isdigit()]
        return max(numbers, default=0)

    def latest(self, name: str) -> PublishedPrompt | None:
        prompt_id = self._prompt_id(name)
        if prompt_id is None:
            return None
        version = self._latest_version(prompt_id)
        if version == 0:
            return None
        prompt = self._client.get_prompt(promptIdentifier=prompt_id, promptVersion=str(version))
        variant = prompt["variants"][0]
        text = variant["templateConfiguration"].get("text", {}).get("text", "")
        metadata = {item["key"]: item["value"] for item in variant.get("metadata", [])}
        git_version = metadata.get("git_version", "")
        return PublishedPrompt(
            name, version, text, int(git_version) if git_version.isdigit() else None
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
        metadata = [{"key": key, "value": metadata_value(value)} for key, value in config.items()]
        metadata.append({"key": "labels", "value": metadata_value(" ".join(labels))})
        variant: Any = {
            "name": VARIANT,
            "templateType": "TEXT",
            "templateConfiguration": {"text": {"text": text}},
            "modelId": self._model_id,
            "metadata": metadata,
        }
        description = commit_message[:_MAX_DESCRIPTION]
        prompt_id = self._prompt_id(name)
        if prompt_id is None:
            created = self._client.create_prompt(
                name=name, description=description, variants=[variant], defaultVariant=VARIANT
            )
            prompt_id = created["id"]
        else:
            self._client.update_prompt(
                promptIdentifier=prompt_id,
                name=name,
                description=description,
                variants=[variant],
                defaultVariant=VARIANT,
            )
        version = self._client.create_prompt_version(
            promptIdentifier=prompt_id,
            description=version_name(config.get("git_version", "?"), config.get("git_commit", "")),
        )
        return int(version["version"])
