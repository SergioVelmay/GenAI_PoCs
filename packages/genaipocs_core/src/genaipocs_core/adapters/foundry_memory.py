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
- **Aprovisionamiento** (7.P2): `memory_store_definition`, `sync_memory_store` (crea si no existe
  y, si existe, lista la deriva sin recrearlo) y `forget_customer` (`delete_scope`).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol

from genaipocs_core.domain.preferences import parse_preference_fact, preference_fact

if TYPE_CHECKING:
    from genaipocs_core.config import Settings

USER_PROFILE = "user_profile"
PAGE_SIZE = 100
NOT_FOUND = 404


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


# ---------- Aprovisionamiento del almacén (7.P2, `scripts/provision_foundry_memory.py`) ----------


class MemoryStoreAdmin(Protocol):
    """Lo que el aprovisionamiento usa de `AIProjectClient.beta.memory_stores`."""

    def get(self, name: str) -> Awaitable[Any]: ...

    def create(self, body: dict[str, Any]) -> Awaitable[Any]: ...

    def delete_scope(self, name: str, *, scope: str) -> Awaitable[Any]: ...


PROFILE_DETAILS = (
    "Solo preferencias de la lista cerrada del dominio (language, home_city, favorite_category) "
    "con el formato clave=valor. Nada de datos sensibles: edad, finanzas, ubicación precisa, "
    "credenciales ni datos de pago."
)


def memory_store_definition(settings: Settings) -> dict[str, Any]:
    """Cuerpo de `POST /memory_stores`: extracción de resúmenes y procedimientos desactivada.

    `user_profile_enabled` se deja activo: es el tipo de las memorias que escribimos y la
    extracción solo se ejecuta con `update_memories` o con la tool `memory_search_preview`, que
    no se usan (si con `false` siguiera admitiendo `create_memory`, se comprueba en la nube).
    """
    memory = settings.foundry_memory
    return {
        "name": memory.store,
        "description": "Preferencias de los clientes de Genaipocs (escritura directa, 7.P).",
        "definition": {
            "kind": "default",
            "chat_model": memory.chat_model,
            "embedding_model": memory.embedding_model,
            "options": {
                "user_profile_enabled": True,
                "user_profile_details": PROFILE_DETAILS,
                "chat_summary_enabled": False,
                "procedural_memory_enabled": False,
                "default_ttl_seconds": memory.ttl_days * 24 * 3600,
            },
        },
    }


def _as_dict(value: Any) -> Any:
    as_dict = getattr(value, "as_dict", None)
    return as_dict() if callable(as_dict) else value


def _drift(wanted: Any, actual: Any, path: str) -> list[str]:
    """Diferencias en lo que fijamos nosotros (lo que el servicio añada no cuenta)."""
    if isinstance(wanted, dict):
        actual = _as_dict(actual) if actual is not None else {}
        return [
            line
            for key, value in wanted.items()
            for line in _drift(value, _as_dict(actual).get(key), f"{path}.{key}" if path else key)
        ]
    if isinstance(actual, timedelta):
        actual = int(actual.total_seconds())
    return [] if wanted == actual else [f"{path}: {actual!r} -> {wanted!r}"]


def _is_not_found(exc: Exception) -> bool:
    return getattr(exc, "status_code", None) == NOT_FOUND


async def sync_memory_store(admin: MemoryStoreAdmin, body: dict[str, Any]) -> list[str]:
    """Crea el almacén si no existe. Si existe, devuelve en qué difiere: las opciones solo se
    fijan al crearlo, así que corregirlas exige borrarlo y recrearlo (con sus memorias)."""
    try:
        existing = await admin.get(body["name"])
    except Exception as exc:
        if not _is_not_found(exc):
            raise
        await admin.create(body)
        return []
    return _drift(body["definition"], getattr(existing, "definition", None), "definition")


async def forget_customer(admin: MemoryStoreAdmin, store: str, customer_id: str) -> None:
    """Derecho de supresión: borra todas las memorias del cliente (su `scope`) de una vez."""
    await admin.delete_scope(store, scope=customer_id)


@asynccontextmanager
async def open_memory_stores(settings: Settings) -> AsyncIterator[Any]:
    """`AIProjectClient.beta.memory_stores` del proyecto de Foundry con Entra ID."""
    from azure.ai.projects.aio import AIProjectClient
    from azure.identity.aio import DefaultAzureCredential

    endpoint = settings.foundry_iq.project_endpoint
    if not (endpoint and settings.foundry_memory.store):
        raise ValueError("Faltan FOUNDRY_IQ__PROJECT_ENDPOINT y FOUNDRY_MEMORY__STORE (7.P2).")
    async with (
        DefaultAzureCredential() as credential,
        AIProjectClient(endpoint, credential) as client,
    ):
        yield client.beta.memory_stores


@asynccontextmanager
async def open_foundry_memory(settings: Settings) -> AsyncIterator[FoundryMemoryPreferenceStore]:
    """Composición con la nube real: proyecto de Foundry + Entra ID (`DefaultAzureCredential`)."""
    async with open_memory_stores(settings) as stores:
        yield FoundryMemoryPreferenceStore(stores, settings.foundry_memory.store)
