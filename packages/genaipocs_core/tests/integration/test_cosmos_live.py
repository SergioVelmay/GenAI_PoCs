"""Cosmos DB for NoSQL contra el emulador vNext (pasada 4.P4).

`COSMOS_ACCEPT_EULA=Y docker compose --profile cosmos up -d` (sin el emulador, se salta). Escribe
con `CosmosVectorStore`, como la ingesta, y busca con `CosmosRetrieval`: vector con DiskANN, ACL,
filtros y padres. El emulador no tiene full-text: léxico e híbrida fallan de forma explícita.
"""

from __future__ import annotations

import urllib.request
import uuid
from collections.abc import AsyncIterator, Sequence

import pytest
from azure.cosmos import PartitionKey
from azure.cosmos.aio import ContainerProxy, CosmosClient

from genaipocs_core.adapters.cosmos import (
    EMULATOR_KEY,
    CosmosRetrieval,
    CosmosVectorStore,
    container_definition,
)
from genaipocs_core.adapters.memory import HashingEmbedding
from genaipocs_core.adapters.postgres import EMBEDDING_DIMENSIONS
from genaipocs_core.application.retrieval import (
    RetrievalRequest,
    RetrievalService,
    RetrievalUnavailableError,
)
from genaipocs_core.domain.retrieval import AccessScope
from genaipocs_core.ports import MetadataValue, SearchResult, VectorRecord

pytestmark = pytest.mark.integration

ENDPOINT = "http://127.0.0.1:8081/"
READY = "http://127.0.0.1:8082/ready"  # sonda del emulador (8080 del contenedor)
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
        {"document_id": "refund-es", "title": "Reembolsos", "language": "es", "chunk": 0},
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


def emulator_ready() -> bool:
    try:
        with urllib.request.urlopen(READY, timeout=2) as response:
            return bool(response.status == 200)
    except OSError:
        return False


@pytest.fixture
async def container() -> AsyncIterator[ContainerProxy]:
    if not emulator_ready():
        pytest.skip(f"El emulador de Cosmos DB no está arrancado ({READY})")
    definition = container_definition(EMBEDDING_DIMENSIONS)
    async with CosmosClient(ENDPOINT, EMULATOR_KEY) as client:
        database = await client.create_database(f"it-{uuid.uuid4().hex[:12]}")
        try:
            yield await database.create_container(
                "knowledge",
                PartitionKey(definition["partition_key"]),
                indexing_policy=definition["indexing_policy"],
                vector_embedding_policy=definition["vector_embedding_policy"],
                full_text_policy=definition["full_text_policy"],
            )
        finally:
            await client.delete_database(database.id)


@pytest.fixture
async def backend(container: ContainerProxy) -> CosmosRetrieval:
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
    await CosmosVectorStore(container).upsert(records)
    return CosmosRetrieval(container, embeddings=embeddings, emulator=True)


def ids(results: Sequence[SearchResult]) -> list[str]:
    return [result.record.id for result in results]


async def test_vector_search_with_diskann(backend: CosmosRetrieval) -> None:
    results = await backend.search(
        "doors open before the show", mode="vector", top_k=2, filters={}, scope=AccessScope()
    )
    assert ids(results)[0] == "doors-en::0000"
    # Coseno: Cosmos devuelve la similitud (1 = idéntico) y ordena de mayor a menor.
    assert 0 < results[1].score <= results[0].score <= 1


async def test_acl_is_enforced_and_missing_acl_is_denied(backend: CosmosRetrieval) -> None:
    public = await backend.search(
        "refund", mode="vector", top_k=10, filters={}, scope=AccessScope()
    )
    internal = await backend.search("refund", mode="vector", top_k=10, filters={}, scope=INTERNAL)
    assert "partner-en::0000" not in ids(public) and "partner-en::0000" in ids(internal)
    assert "legacy-en::0000" not in ids(public) + ids(internal)
    assert len(internal) == 5
    assert await backend.get("partner-en::0000", scope=AccessScope()) is None
    assert await backend.get("legacy-en::0000", scope=INTERNAL) is None


async def test_filters_fill_top_k(backend: CosmosRetrieval) -> None:
    # El DiskANN del emulador filtra después del TOP k (aquí daría 1 de 2): con la distancia
    # exacta el filtro llena `top_k`. En la nube se comprueba con DiskANN (pendientes).
    by_document = await backend.search(
        "concert", mode="vector", top_k=3, filters={"document_id": "refund-en"}, scope=INTERNAL
    )
    spanish = await backend.search(
        "concierto", mode="vector", top_k=3, filters={"language": "es"}, scope=INTERNAL
    )
    assert set(ids(by_document)) == {"refund-en::0000", "refund-en::0001"}
    assert ids(spanish) == ["refund-es::0000"]


async def test_full_text_modes_fail_explicitly(backend: CosmosRetrieval) -> None:
    for mode in ("bm25", "hybrid"):
        with pytest.raises(RetrievalUnavailableError):
            await backend.search("refund", mode=mode, top_k=2, filters={}, scope=AccessScope())


async def test_get_chunk_and_rebuilt_parent(backend: CosmosRetrieval) -> None:
    chunk = await backend.get("refund-en::0001", scope=AccessScope())
    parent = await backend.get("refund-en::parent", scope=AccessScope())
    assert chunk is not None and chunk.metadata["parent_id"] == "refund-en::parent"
    assert parent is not None and parent.text.startswith("Tickets are refundable")
    assert parent.text.endswith("five working days.") and "chunk" not in parent.metadata
    assert await backend.get("missing::parent", scope=AccessScope()) is None
    assert await backend.get("missing::0000", scope=AccessScope()) is None


async def test_vector_strategy_through_the_service(backend: CosmosRetrieval) -> None:
    # `parent-child` busca en híbrida: en el emulador falla y se prueba en la nube.
    service = RetrievalService(backend)
    response = await service.retrieve(
        RetrievalRequest(query="doors open before the show", strategy="vector", top_k=1)
    )
    assert [result.record.id for result in response.results] == ["doors-en::0000"]
    with pytest.raises(RetrievalUnavailableError):
        await service.retrieve(RetrievalRequest(query="refund", strategy="parent-child"))


async def test_upsert_replaces_and_delete_is_idempotent(
    container: ContainerProxy, backend: CosmosRetrieval
) -> None:
    store = CosmosVectorStore(container, emulator=True)
    embedding = await HashingEmbedding(EMBEDDING_DIMENSIONS).embed_query("doors")
    await store.upsert(
        [
            VectorRecord(
                "doors-en::0000",
                "Doors open one hour before the show.",
                embedding,
                {"document_id": "doors-en", "language": "en", "chunk": 0, "acl": "public"},
            )
        ]
    )
    replaced = await backend.get("doors-en::0000", scope=AccessScope())
    assert replaced is not None and replaced.text == "Doors open one hour before the show."
    await store.delete(["doors-en::0000", "doors-en::0000", "never-existed::0000"])
    assert await backend.get("doors-en::0000", scope=AccessScope()) is None
    hits = await store.search(embedding, top_k=10, filters={"document_id": "doors-en"})
    assert hits == []
