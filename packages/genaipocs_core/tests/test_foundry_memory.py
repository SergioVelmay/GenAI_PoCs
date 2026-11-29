"""Memoria de Foundry (7.P1) con un doble de `AIProjectClient.beta.memory_stores`.

El doble imita lo leído en `azure-ai-projects` 2.4: `list_memories` no es corrutina y devuelve
un paginador asíncrono (`AsyncItemPaged`), cada memoria trae `memory_id`, `updated_at`, `scope`,
`content` y `kind`, y el filtro por `kind` lo aplica el servicio. Se sustituye por respuestas
reales capturadas en la primera validación en la nube (`pendientes-cloud.md`, fase 7).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from genaipocs_core.adapters.foundry_memory import (
    USER_PROFILE,
    FoundryMemoryPreferenceStore,
    MemoryStoresClient,
    open_foundry_memory,
)
from genaipocs_core.config import Settings
from genaipocs_core.domain.preferences import parse_preference_fact, preference_fact

if TYPE_CHECKING:
    from azure.ai.projects.aio import AIProjectClient

STORE = "genaipocs-preferences"
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


def _sdk_client_fits_the_port(client: AIProjectClient) -> MemoryStoresClient:
    """mypy comprueba que el `Protocol` del adaptador encaja con el SDK instalado."""
    return client.beta.memory_stores


async def _pager(items: list[Any]) -> AsyncIterator[Any]:
    for item in items:
        yield item


class FakeMemoryStores:
    def __init__(self) -> None:
        self.items: dict[str, Any] = {}
        self.calls: list[str] = []
        self._next = 0

    def _touch(self) -> datetime:
        self._next += 1
        return NOW + timedelta(seconds=self._next)

    def list_memories(
        self, name: str, *, scope: str, kind: str | None = None, limit: int | None = None
    ) -> AsyncIterator[Any]:
        assert name == STORE
        self.calls.append("list")
        found = [m for m in self.items.values() if m.scope == scope and kind in (None, m.kind)]
        return _pager(found)

    async def create_memory(self, name: str, *, scope: str, content: str, kind: str) -> Any:
        self.calls.append("create")
        memory_id = f"mem_{len(self.items) + 1}_{self._next}"
        item = SimpleNamespace(
            memory_id=memory_id, updated_at=self._touch(), scope=scope, content=content, kind=kind
        )
        self.items[memory_id] = item
        return item

    async def update_memory(self, name: str, memory_id: str, *, content: str) -> Any:
        self.calls.append("update")
        item = self.items[memory_id]
        item.content, item.updated_at = content, self._touch()
        return item

    async def delete_memory(self, name: str, memory_id: str) -> Any:
        self.calls.append("delete")
        del self.items[memory_id]
        return SimpleNamespace(memory_id=memory_id, deleted=True)


def _contents(stores: FakeMemoryStores, scope: str) -> list[str]:
    return sorted(m.content for m in stores.items.values() if m.scope == scope)


async def test_preferences_are_direct_user_profile_memories_scoped_by_customer() -> None:
    stores = FakeMemoryStores()
    store = FoundryMemoryPreferenceStore(stores, STORE)

    await store.put("cus_1", "language", "es")
    await store.put("cus_1", "home_city", "Madrid")
    await store.put("cus_2", "language", "en")

    assert await store.get("cus_1") == {"language": "es", "home_city": "Madrid"}
    assert await store.get("cus_2") == {"language": "en"}
    assert await store.get("cus_3") == {}
    assert {m.kind for m in stores.items.values()} == {USER_PROFILE}


async def test_changing_a_preference_updates_the_memory_in_place() -> None:
    stores = FakeMemoryStores()
    store = FoundryMemoryPreferenceStore(stores, STORE)
    await store.put("cus_1", "language", "es")
    first_id = next(iter(stores.items))
    stores.calls.clear()

    await store.put("cus_1", "language", "en")

    # Misma memoria (no se acumulan versiones) y sin crear otra.
    assert list(stores.items) == [first_id]
    assert stores.calls == ["list", "update"]
    assert await store.get("cus_1") == {"language": "en"}


async def test_same_value_does_not_write() -> None:
    stores = FakeMemoryStores()
    store = FoundryMemoryPreferenceStore(stores, STORE)
    await store.put("cus_1", "language", "es")
    stores.calls.clear()

    await store.put("cus_1", "language", "es")

    assert stores.calls == ["list"]


async def test_duplicates_collapse_to_the_latest() -> None:
    stores = FakeMemoryStores()
    store = FoundryMemoryPreferenceStore(stores, STORE)
    # Dos escrituras concurrentes (o una consola) pueden dejar dos memorias de la misma clave.
    await stores.create_memory(STORE, scope="cus_1", content="language=es", kind=USER_PROFILE)
    await stores.create_memory(STORE, scope="cus_1", content="language=en", kind=USER_PROFILE)

    assert await store.get("cus_1") == {"language": "en"}

    await store.put("cus_1", "language", "es")

    assert _contents(stores, "cus_1") == ["language=es"]


async def test_free_text_and_other_kinds_are_not_preferences() -> None:
    stores = FakeMemoryStores()
    store = FoundryMemoryPreferenceStore(stores, STORE)
    # Lo que escribiría la extracción automática (si se activara) o un resumen de chat.
    await stores.create_memory(
        STORE, scope="cus_1", content="Viaja a Lisboa en noviembre", kind=USER_PROFILE
    )
    await stores.create_memory(STORE, scope="cus_1", content="language=fr", kind="chat_summary")
    await stores.create_memory(STORE, scope="cus_1", content="password=x", kind=USER_PROFILE)

    assert await store.get("cus_1") == {}

    await store.put("cus_1", "language", "es")

    # Las memorias ajenas no se tocan.
    assert _contents(stores, "cus_1") == [
        "Viaja a Lisboa en noviembre",
        "language=es",
        "language=fr",
        "password=x",
    ]


def test_fact_format_is_shared_with_memory_bank() -> None:
    assert preference_fact("home_city", "San Sebastián") == "home_city=San Sebastián"
    assert parse_preference_fact("home_city=San Sebastián") == ("home_city", "San Sebastián")
    assert parse_preference_fact("language=a=b") == ("language", "a=b")
    for fact in (None, "", "language", "unknown=x", "Lisboa"):
        assert parse_preference_fact(fact) is None


async def test_cloud_composition_needs_the_project() -> None:
    with pytest.raises(ValueError, match="FOUNDRY_IQ__PROJECT_ENDPOINT"):
        async with open_foundry_memory(
            Settings(_env_file=None, foundry_iq={"project_endpoint": ""})
        ):
            pass
