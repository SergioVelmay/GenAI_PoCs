"""Carril B en vivo sobre PostgreSQL real (requiere la migración 0010, pasada 4.P1).

Escribe con `PgVectorStore`, como la ingesta nativa, y busca con `PgRetrieval`: léxico con
`tsvector`, vector con HNSW, híbrida con RRF en SQL, ACL y padres.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Sequence

import pytest
from pydantic import SecretStr
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from genaipocs_core.adapters.memory import HashingEmbedding
from genaipocs_core.adapters.postgres import (
    EMBEDDING_DIMENSIONS,
    PgRetrieval,
    PgVectorStore,
    create_engine,
    create_session_factory,
)
from genaipocs_core.adapters.postgres.tables import KnowledgeChunkRow
from genaipocs_core.application.retrieval import RetrievalRequest, RetrievalService
from genaipocs_core.config import get_settings
from genaipocs_core.domain.retrieval import AccessScope
from genaipocs_core.ports import MetadataValue, SearchResult, VectorRecord

pytestmark = pytest.mark.integration

INTERNAL = AccessScope(allowed_acls=("public", "internal"))
CHUNKS: dict[str, tuple[str, dict[str, MetadataValue]]] = {
    "refund-en::0000": (
        "Tickets are refundable up to 48 hours before the concert starts.",
        {"document_id": "refund-en", "title": "Refund policy", "language": "en", "chunk": 0},
    ),
    "refund-en::0001": (
        "Refunds are paid to the original card within five working days.",
        {"document_id": "refund-en", "title": "Refund policy", "language": "en", "chunk": 1},
    ),
    "refund-es::0000": (
        "Las entradas se reembolsan hasta 48 horas antes del concierto.",
        {
            "document_id": "refund-es",
            "title": "Política de reembolsos",
            "language": "es",
            "chunk": 0,
        },
    ),
    "doors-en::0000": (
        "Doors open thirty minutes before the show; bring your QR code.",
        {"document_id": "doors-en", "title": "Venue access", "language": "en", "chunk": 0},
    ),
    "partner-en::0000": (
        "Partner payouts for refunded tickets are settled monthly.",
        {
            "document_id": "partner-en",
            "title": "Partner refunds",
            "language": "en",
            "chunk": 0,
            "acl": "internal",
        },
    ),
    "legacy-en::0000": (
        "Legacy refund note without an explicit ACL.",
        {"document_id": "legacy-en", "title": "Legacy", "language": "en", "chunk": 0},
    ),
}


@pytest.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_engine(get_settings().postgres, application_name="integration-tests")
    yield create_session_factory(engine)
    await engine.dispose()


@pytest.fixture
async def backend(factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[PgRetrieval]:
    name = f"it-{uuid.uuid4().hex[:12]}"
    embeddings = HashingEmbedding(EMBEDDING_DIMENSIONS)
    vectors = await embeddings.embed_texts(
        [f"{meta['title']}\n\n{body}" for body, meta in CHUNKS.values()]
    )
    records = []
    for (record_id, (body, meta)), vector in zip(CHUNKS.items(), vectors, strict=True):
        metadata = dict(meta)
        if record_id != "legacy-en::0000":
            metadata.setdefault("acl", "public")
        records.append(VectorRecord(record_id, body, vector, metadata))
    await PgVectorStore(factory, index_name=name).upsert(records)
    yield PgRetrieval(factory, index_name=name, embeddings=embeddings)
    async with factory() as session, session.begin():
        await session.execute(delete(KnowledgeChunkRow).where(KnowledgeChunkRow.index_name == name))


def ids(results: Sequence[SearchResult]) -> list[str]:
    return [result.record.id for result in results]


async def test_lexical_uses_language_dictionary(backend: PgRetrieval) -> None:
    # "reembolsos" y "reembolsan" comparten raíz en el diccionario `spanish`.
    spanish = await backend.search(
        "reembolsos", mode="bm25", top_k=5, filters={"language": "es"}, scope=AccessScope()
    )
    english = await backend.search(
        "refunded", mode="bm25", top_k=5, filters={"language": "en"}, scope=AccessScope()
    )
    assert ids(spanish) == ["refund-es::0000"]
    assert set(ids(english)) == {"refund-en::0000", "refund-en::0001"}
    assert all(result.score > 0 for result in english)


async def test_lexical_is_or_of_words_and_ignores_syntax(backend: PgRetrieval) -> None:
    results = await backend.search(
        "doors & !QR:* | (open)", mode="bm25", top_k=5, filters={}, scope=AccessScope()
    )
    assert ids(results) == ["doors-en::0000"]


async def test_vector_and_hybrid(backend: PgRetrieval) -> None:
    vector = await backend.search(
        "doors open before the show", mode="vector", top_k=2, filters={}, scope=AccessScope()
    )
    hybrid = await backend.search(
        "refund tickets 48 hours", mode="hybrid", top_k=3, filters={}, scope=AccessScope()
    )
    assert ids(vector)[0] == "doors-en::0000" and 0 < vector[0].score <= 1
    assert ids(hybrid)[0] == "refund-en::0000"
    # RRF: la suma de 1/(60 + posición) de las dos listas.
    assert hybrid[0].score == pytest.approx(2 / 61)


async def test_acl_is_enforced_and_missing_acl_is_denied(backend: PgRetrieval) -> None:
    public = await backend.search(
        "refund", mode="hybrid", top_k=10, filters={}, scope=AccessScope()
    )
    internal = await backend.search("refund", mode="hybrid", top_k=10, filters={}, scope=INTERNAL)
    assert "partner-en::0000" not in ids(public) and "partner-en::0000" in ids(internal)
    assert "legacy-en::0000" not in ids(public) + ids(internal)
    assert await backend.get("partner-en::0000", scope=AccessScope()) is None
    assert await backend.get("legacy-en::0000", scope=INTERNAL) is None


async def test_filters_with_iterative_scan_fill_top_k(backend: PgRetrieval) -> None:
    results = await backend.search(
        "concert", mode="vector", top_k=3, filters={"document_id": "refund-en"}, scope=INTERNAL
    )
    # Un solo documento pasa el filtro: devuelve sus dos chunks, no menos.
    assert set(ids(results)) == {"refund-en::0000", "refund-en::0001"}


async def test_get_chunk_and_rebuilt_parent(backend: PgRetrieval) -> None:
    chunk = await backend.get("refund-en::0001", scope=AccessScope())
    parent = await backend.get("refund-en::parent", scope=AccessScope())
    assert chunk is not None and chunk.metadata["parent_id"] == "refund-en::parent"
    assert parent is not None and parent.text.startswith("Tickets are refundable")
    assert parent.text.endswith("five working days.") and "chunk" not in parent.metadata
    assert await backend.get("missing::parent", scope=AccessScope()) is None


async def test_parent_child_strategy_through_the_service(backend: PgRetrieval) -> None:
    service = RetrievalService(backend)
    response = await service.retrieve(
        RetrievalRequest(query="refund card working days", strategy="parent-child", top_k=2)
    )
    assert response.results[0].record.id == "refund-en::parent"


async def test_search_vector_is_generated_by_postgres(
    factory: async_sessionmaker[AsyncSession], backend: PgRetrieval
) -> None:
    async with factory() as session:
        lexemes = await session.scalar(
            text(
                "SELECT search_vector::text FROM knowledge_chunks"
                " WHERE id = 'refund-es::0000' ORDER BY updated_at DESC LIMIT 1"
            )
        )
    assert lexemes is not None and "'reembols'" in lexemes and "'polit'" in lexemes


async def test_other_index_settings_do_not_break_the_query(
    factory: async_sessionmaker[AsyncSession], backend: PgRetrieval
) -> None:
    # Con `POSTGRES__VECTOR_INDEX=diskann` en un servidor sin pg_diskann, `set_config` crea un
    # parámetro de marcador y la consulta sigue usando el índice que haya (4.P2).
    diskann = PgRetrieval(
        factory,
        index_name=backend._index_name,
        embeddings=HashingEmbedding(EMBEDDING_DIMENSIONS),
        vector_index="diskann",
    )
    results = await diskann.search(
        "doors open before the show", mode="vector", top_k=2, filters={}, scope=AccessScope()
    )
    assert ids(results)[0] == "doors-en::0000"


async def test_password_as_async_callable_reaches_asyncpg() -> None:
    # El mecanismo de los tokens de nube (4.P2), con la contraseña local servida por una función.
    real = get_settings().postgres
    calls: list[str] = []

    async def password() -> str:
        calls.append("token")
        return real.password.get_secret_value()

    engine = create_async_engine(
        real.model_copy(update={"password": SecretStr("")}).dsn(),
        connect_args={"password": password},
    )
    try:
        async with engine.connect() as connection:
            assert await connection.scalar(text("SELECT 1")) == 1
    finally:
        await engine.dispose()
    assert calls == ["token"]
