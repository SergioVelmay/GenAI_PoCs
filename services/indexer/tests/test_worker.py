"""El worker del indexer termina con error si muere su escucha (14 B.6c)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from genaipocs_core.adapters.memory import InMemoryMessageBus
from genaipocs_core.ports import ListenerStoppedError
from indexer import worker


async def test_a_dead_listener_ends_the_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    bus = InMemoryMessageBus()

    def opened(resource: Any) -> Any:
        @asynccontextmanager
        async def open_resource(*_: Any) -> AsyncIterator[Any]:
            yield resource

        return open_resource

    monkeypatch.setattr(worker, "open_pipeline", opened(SimpleNamespace(indexer=None)))
    monkeypatch.setattr(worker, "open_document_loader", opened(None))
    monkeypatch.setattr(worker, "open_bus", opened(bus))
    running = asyncio.create_task(worker.run())
    done, _ = await asyncio.wait({running}, timeout=0.05)
    assert not done

    bus.listeners.fail("knowledge.documents", PermissionError("sin permiso"))

    async with asyncio.timeout(5):
        with pytest.raises(ListenerStoppedError, match=r"knowledge\.documents"):
            await running
