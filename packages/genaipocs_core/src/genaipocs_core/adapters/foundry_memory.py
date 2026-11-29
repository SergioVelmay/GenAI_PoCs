"""Memoria de Foundry (preview) como `PreferenceStore` (pasada 7.P1).

El hueco de paridad de Azure frente a AgentCore Memory (AWS) y Memory Bank (GCP). Un almacén de
memoria (`memory_stores/<nombre>`) del proyecto de Foundry, creado con la extracción automática
desactivada por `scripts/provision_foundry_memory.py`. Cliente:
`AIProjectClient(...).beta.memory_stores` de `azure-ai-projects` (las operaciones `beta` llevan
la cabecera de preview sin `allow_preview`).

- **Escritura directa** con las operaciones por memoria (`create_memory`, `update_memory`,
  `delete_memory`), sin `update_memories`: este último manda la conversación a un modelo que
  extrae lo que le parece (coste y texto libre). Lo explícito es la tool `remember_preference`.
- **Scope = cliente**: cada `scope` es una colección aislada. La tool `memory_search_preview`
  lo resolvería con `{{$userId}}` y la cabecera `x-memory-user-id`; aquí lo fija el backend.
- **Una memoria `user_profile` por clave**, con el texto `clave=valor` de la lista cerrada (el
  mismo formato que Memory Bank, `domain/preferences.py`). Cambiar una preferencia actualiza la
  memoria existente (`update_memory`) y borra los duplicados; lo que no encaje (memorias que
  creara la extracción automática si se activara) se ignora al leer.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol

from genaipocs_core.domain.preferences import parse_preference_fact, preference_fact

if TYPE_CHECKING:
    from genaipocs_core.config import Settings

USER_PROFILE = "user_profile"
PAGE_SIZE = 100


class MemoryStoresClient(Protocol):
    """Lo que el adaptador usa de `AIProjectClient.beta.memory_stores` (cliente asíncrono).

    Se declaran como `Awaitable` y no como `async def`: en el SDK `delete_memory` lleva un
    decorador que lo tipa así (mypy lo comprueba en `test_foundry_memory.py`)."""

    def list_memories(
        self, name: str, *, scope: str, kind: str | None = None, limit: int | None = None
    ) -> AsyncIterator[Any]: ...

    def create_memory(
        self, name: str, *, scope: str, content: str, kind: str
    ) -> Awaitable[Any]: ...

    def update_memory(self, name: str, memory_id: str, *, content: str) -> Awaitable[Any]: ...

    def delete_memory(self, name: str, memory_id: str) -> Awaitable[Any]: ...


def _updated(item: Any) -> datetime:
    return item.updated_at or datetime.min.replace(tzinfo=UTC)


class FoundryMemoryPreferenceStore:
    def __init__(self, stores: MemoryStoresClient, store: str) -> None:
        self._stores = stores
        self._store = store

    async def _preferences_of(self, customer_id: str) -> list[tuple[Any, str, str]]:
        """Memorias del cliente que son preferencias nuestras, de la más antigua a la última."""
        found: list[tuple[Any, str, str]] = []
        async for item in self._stores.list_memories(
            self._store, scope=customer_id, kind=USER_PROFILE, limit=PAGE_SIZE
        ):
            if (parsed := parse_preference_fact(item.content)) is not None:
                found.append((item, *parsed))
        return sorted(found, key=lambda f: _updated(f[0]))

    async def get(self, customer_id: str) -> dict[str, str]:
        # Si quedara más de una de la misma clave, gana la más reciente.
        return {key: value for _, key, value in await self._preferences_of(customer_id)}

    async def put(self, customer_id: str, key: str, value: str) -> None:
        content = preference_fact(key, value)
        same_key = [item for item, k, _ in await self._preferences_of(customer_id) if k == key]
        if not same_key:
            await self._stores.create_memory(
                self._store, scope=customer_id, content=content, kind=USER_PROFILE
            )
            return
        *duplicates, latest = same_key
        for item in duplicates:
            await self._stores.delete_memory(self._store, item.memory_id)
        if latest.content != content:
            await self._stores.update_memory(self._store, latest.memory_id, content=content)


@asynccontextmanager
async def open_foundry_memory(settings: Settings) -> AsyncIterator[FoundryMemoryPreferenceStore]:
    """Composición con la nube real: proyecto de Foundry + Entra ID (`DefaultAzureCredential`)."""
    from azure.ai.projects.aio import AIProjectClient
    from azure.identity.aio import DefaultAzureCredential

    endpoint = settings.foundry_iq.project_endpoint
    if not (endpoint and settings.foundry_memory.store):
        raise ValueError("Faltan FOUNDRY_IQ__PROJECT_ENDPOINT y FOUNDRY_MEMORY__STORE (7.P2).")
    async with (
        DefaultAzureCredential() as credential,
        AIProjectClient(endpoint, credential) as client,
    ):
        yield FoundryMemoryPreferenceStore(client.beta.memory_stores, settings.foundry_memory.store)
