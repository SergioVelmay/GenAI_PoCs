"""Caché del parsing gestionado contra PostgreSQL real (requiere la migración 0009)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from genaipocs_core.adapters.postgres import (
    PostgresParseCache,
    create_engine,
    create_session_factory,
)
from genaipocs_core.adapters.postgres.tables import ParsedDocumentRow
from genaipocs_core.config import get_settings
from genaipocs_core.ports import ParsedDocument

pytestmark = pytest.mark.integration


@pytest.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_engine(get_settings().postgres, application_name="integration-tests")
    yield create_session_factory(engine)
    await engine.dispose()


@pytest.fixture
async def parser_name(factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[str]:
    name = f"it-{uuid.uuid4().hex[:12]}"
    yield name
    async with factory() as session, session.begin():
        await session.execute(delete(ParsedDocumentRow).where(ParsedDocumentRow.parser == name))


async def test_cache_round_trips_and_concurrent_writers_do_not_conflict(
    factory: async_sessionmaker[AsyncSession], parser_name: str
) -> None:
    cache = PostgresParseCache(factory)
    parsed = ParsedDocument(
        "# Guía\n\n| Zona | Precio |\n|---|---|\n| Platea | 38 € |", parser_name, 2, 1
    )
    digest = "a" * 64

    assert await cache.get(parser_name, digest) is None
    # Dos workers que parsean el mismo fichero a la vez: gana uno y ninguno falla.
    await asyncio.gather(cache.put(digest, parsed), cache.put(digest, parsed))

    assert await cache.get(parser_name, digest) == parsed
    assert await cache.get("otro-parser", digest) is None
