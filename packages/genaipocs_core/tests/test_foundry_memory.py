"""Memoria de Foundry (7.P1) con un doble de `AIProjectClient.beta.memory_stores`.

El doble imita lo leído en `azure-ai-projects` 2.4: `list_memories` no es corrutina y devuelve
un paginador asíncrono (`AsyncItemPaged`), cada memoria trae `memory_id`, `updated_at`, `scope`,
`content` y `kind`, y el filtro por `kind` lo aplica el servicio. Se sustituye por respuestas
reales capturadas en la primera validación en la nube (`pendientes-cloud.md`, fase 7).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from genaipocs_core.adapters.foundry_memory import (
    USER_PROFILE,
    FoundryMemoryPreferenceStore,
    MemoryStoreAdmin,
    MemoryStoresClient,
    forget_customer,
    memory_store_definition,
    open_foundry_memory,
    sync_memory_store,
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


def _sdk_client_fits_the_admin_port(client: AIProjectClient) -> MemoryStoreAdmin:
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


# ---------- Aprovisionamiento del almacén (7.P2) ----------


class NotFoundError(Exception):
    """Como `ResourceNotFoundError` de azure-core: lleva `status_code`."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


class FakeAdmin:
    def __init__(self, existing: Any = None, error: int | None = None) -> None:
        self.existing = existing
        self.error = error
        self.created: list[dict[str, Any]] = []
        self.forgotten: list[tuple[str, str]] = []

    async def get(self, name: str) -> Any:
        if self.error is not None:
            raise NotFoundError(self.error)
        if self.existing is None:
            raise NotFoundError(404)
        return self.existing

    async def create(self, body: dict[str, Any]) -> Any:
        self.created.append(body)
        return SimpleNamespace(**body)

    async def delete_scope(self, name: str, *, scope: str) -> Any:
        self.forgotten.append((name, scope))
        return SimpleNamespace(name=name, scope=scope, deleted=True)


def _settings(**memory: Any) -> Settings:
    return Settings(_env_file=None, foundry_memory={"store": STORE, **memory})


def _as_service_returns(body: dict[str, Any]) -> Any:
    """El SDK devuelve el TTL como `timedelta` y añade campos propios (id, fechas...)."""
    definition = json.loads(json.dumps(body["definition"]))
    options = definition["options"]
    options["default_ttl_seconds"] = timedelta(seconds=options["default_ttl_seconds"])
    return SimpleNamespace(id="ms_1", name=body["name"], definition=definition)


def test_store_definition_disables_extraction_and_sets_ttl() -> None:
    body = memory_store_definition(_settings(ttl_days=30))
    options = body["definition"]["options"]

    assert body["name"] == STORE
    assert body["definition"]["kind"] == "default"
    assert (body["definition"]["chat_model"], body["definition"]["embedding_model"]) == (
        "gpt-4.1-nano",
        "text-embedding-3-small",
    )
    assert options["chat_summary_enabled"] is False
    assert options["procedural_memory_enabled"] is False
    assert options["user_profile_enabled"] is True
    assert options["default_ttl_seconds"] == 30 * 24 * 3600
    assert "credenciales" in options["user_profile_details"]


def test_ttl_cannot_be_negative() -> None:
    with pytest.raises(ValueError, match="ttl_days"):
        _settings(ttl_days=-1)


async def test_sync_creates_a_missing_store() -> None:
    admin = FakeAdmin()
    body = memory_store_definition(_settings())

    assert await sync_memory_store(admin, body) == []
    assert admin.created == [body]


async def test_sync_leaves_an_equal_store_alone() -> None:
    body = memory_store_definition(_settings())
    admin = FakeAdmin(existing=_as_service_returns(body))

    assert await sync_memory_store(admin, body) == []
    assert admin.created == []


async def test_sync_reports_what_differs_without_touching_it() -> None:
    old = memory_store_definition(_settings(ttl_days=0, chat_model="gpt-4.1-mini"))
    admin = FakeAdmin(existing=_as_service_returns(old))

    drift = await sync_memory_store(admin, memory_store_definition(_settings()))

    assert drift == [
        "definition.chat_model: 'gpt-4.1-mini' -> 'gpt-4.1-nano'",
        "definition.options.default_ttl_seconds: 0 -> 31536000",
    ]
    assert admin.created == []


async def test_sync_only_creates_on_not_found() -> None:
    admin = FakeAdmin(error=403)

    # Sin permisos no se intenta crear: el error llega tal cual.
    with pytest.raises(NotFoundError):
        await sync_memory_store(admin, memory_store_definition(_settings()))
    assert admin.created == []


async def test_forget_deletes_the_customer_scope() -> None:
    admin = FakeAdmin()

    await forget_customer(admin, STORE, "cus_1")

    assert admin.forgotten == [(STORE, "cus_1")]
