"""Puerto del registro externo de prompts (fase 12.6): Langfuse, Agent Platform, Bedrock...

Solo se escribe en él desde la publicación (`rag_evals.llmops.prompts publish`): en ejecución
los prompts se leen del paquete, nunca de aquí.

Cada versión del almacén guarda la versión de Git de la que sale (`git_version`). El número del
almacén va por su cuenta: un almacén nuevo empieza en 1 aunque Git vaya por la 2, y las
versiones antiguas de Git no se pueden subir (las anteriores al 15-11-2026 llevan otro nombre de
cliente). Ver `docs/fase-12-evals-llmops.md`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class PublishedPrompt:
    name: str
    version: int  # El número del almacén.
    text: str
    # La versión de Git que se publicó en ella; None si no consta (publicada antes de guardarla:
    # entonces coincidía con la del almacén).
    git_version: int | None = None

    @property
    def source_version(self) -> int:
        return self.version if self.git_version is None else self.git_version


def version_name(git_version: object, commit: object) -> str:
    """Nombre de una versión en los almacenes sin etiquetas (`git-v3-1a2b3c4`): Agent Platform,
    Bedrock Prompt Management y Foundry lo guardan como nombre o descripción de la versión."""
    return f"git-v{git_version}-{str(commit)[:7]}"


_VERSION_NAME = re.compile(r"git-v(\d+)(?:-|$)")


def git_version_of(name: object) -> int | None:
    """La versión de Git de un `version_name` (o de una etiqueta `git-vN`); None si no lo es."""
    match = _VERSION_NAME.match(str(name or ""))
    return int(match.group(1)) if match else None


class PromptStorePort(Protocol):
    def latest(self, name: str) -> PublishedPrompt | None:
        """La última versión publicada; None si el prompt no existe."""
        ...

    def create(
        self,
        name: str,
        text: str,
        *,
        labels: Sequence[str],
        config: Mapping[str, object],
        commit_message: str,
    ) -> int:
        """Crea una versión nueva (el almacén la numera) y devuelve su número."""
        ...
