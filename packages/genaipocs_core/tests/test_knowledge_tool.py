from __future__ import annotations

import json
from collections.abc import Mapping

import pytest

from genaipocs_core.adapters.local_retrieval import LocalRetrieval
from genaipocs_core.adapters.memory import HashingEmbedding
from genaipocs_core.application.retrieval import (
    RetrievalService,
    RetrievalUnavailableError,
    prefer_language,
)
from genaipocs_core.application.tools import ToolContext, ToolExecutor, ToolRegistry
from genaipocs_core.application.tools.knowledge import build_knowledge_tools
from genaipocs_core.domain.retrieval import AccessScope
from genaipocs_core.ports import ToolCall, VectorRecord
from genaipocs_core.ports.retrieval import SearchMode
from genaipocs_core.ports.vector_store import MetadataValue, SearchResult

DOCS = [
    ("policy-candlelit-es", "public", "policy", "Reembolsos: hasta 48 horas antes del inicio."),
    ("handbook-es", "internal", "handbook", "Reembolsos manuales: procedimiento interno."),
]


async def _records() -> tuple[list[VectorRecord], HashingEmbedding]:
    embeddings = HashingEmbedding(64)
    vectors = await embeddings.embed_texts([text for *_, text in DOCS])
    records = [
        VectorRecord(
            f"{doc_id}::chunk-0",
            text,
            vector,
            {
                "document_id": doc_id,
                "title": doc_id,
                "acl": acl,
                "doc_type": doc_type,
                "language": "es",
            },
        )
        for (doc_id, acl, doc_type, text), vector in zip(DOCS, vectors, strict=True)
    ]
    return records, embeddings


async def _registry() -> ToolRegistry:
    records, embeddings = await _records()
    service = RetrievalService(LocalRetrieval(records, embeddings=embeddings))
    return ToolRegistry(build_knowledge_tools(service))


async def test_knowledge_tool_only_returns_public_documents() -> None:
    executor = ToolExecutor(await _registry())

    execution = await executor.execute(
        ToolCall("a", "search_knowledge", '{"query": "reembolsos manuales internos"}'),
        ToolContext(customer_id="cus_1"),
    )

    hits = json.loads(execution.output)["items"]
    assert [h["document_id"] for h in hits] == ["policy-candlelit-es"]
    assert set(hits[0]) == {"source_id", "document_id", "title", "text"}


async def test_knowledge_tool_rejects_acl_as_an_argument() -> None:
    executor = ToolExecutor(await _registry())

    execution = await executor.execute(
        ToolCall("a", "search_knowledge", '{"query": "reembolsos", "acl": "internal"}'),
        ToolContext(customer_id="cus_1"),
    )

    assert execution.error == "invalid_arguments"


class VectorOnlyRetrieval(LocalRetrieval):
    """Como Firestore y S3 Vectors: sin búsqueda de texto."""

    async def search(
        self,
        query: str,
        *,
        mode: SearchMode,
        top_k: int,
        filters: Mapping[str, MetadataValue],
        scope: AccessScope,
    ) -> list[SearchResult]:
        if mode != "vector":
            raise RetrievalUnavailableError("Solo el modo vector")
        return await super().search(query, mode=mode, top_k=top_k, filters=filters, scope=scope)


async def test_knowledge_tool_works_on_a_vector_only_backend() -> None:
    records, embeddings = await _records()
    service = RetrievalService(VectorOnlyRetrieval(records, embeddings=embeddings))
    call = ToolCall("a", "search_knowledge", '{"query": "reembolsos 48 horas"}')
    context = ToolContext(customer_id="cus_1")

    vector = ToolExecutor(ToolRegistry(build_knowledge_tools(service, strategy="vector")))
    execution = await vector.execute(call, context)
    hits = json.loads(execution.output)["items"]
    assert [h["document_id"] for h in hits] == ["policy-candlelit-es"]

    # Con la híbrida de siempre, la búsqueda falla: es lo que evita `agent_strategy`.
    [tool] = build_knowledge_tools(service)
    with pytest.raises(RetrievalUnavailableError):
        await tool.handler(tool.args_model(query="reembolsos 48 horas"), context)


def _hit(document_id: str, language: str, score: float, *, chunk: int = 0) -> SearchResult:
    metadata: dict[str, MetadataValue] = {
        "document_id": document_id,
        "language": language,
        "acl": "public",
    }
    return SearchResult(VectorRecord(f"{document_id}::{chunk}", "texto", [], metadata), score)


def _ids(results: list[SearchResult]) -> list[str]:
    return [result.record.id for result in results]


def test_a_document_that_only_exists_in_another_language_is_kept() -> None:
    results = [_hit("venue-ven_00004", "en", 0.9), _hit("faq-madrid-es", "es", 0.5)]

    assert _ids(prefer_language(results, "es", top_k=3)) == [
        "venue-ven_00004::0",
        "faq-madrid-es::0",
    ]


def test_the_customer_language_takes_the_place_of_its_translation() -> None:
    results = [
        _hit("faq-madrid-en", "en", 0.9),
        _hit("venue-ven_00004", "en", 0.8),
        _hit("faq-madrid-es", "es", 0.1),
    ]

    assert _ids(prefer_language(results, "es", top_k=2)) == [
        "faq-madrid-es::0",
        "venue-ven_00004::0",
    ]
    # A un cliente en inglés, lo contrario.
    assert _ids(prefer_language(results, "en", top_k=3)) == [
        "faq-madrid-en::0",
        "venue-ven_00004::0",
    ]


def test_every_chunk_in_the_customer_language_appears_once() -> None:
    results = [
        _hit("handbook-en", "en", 0.9),
        _hit("handbook-es", "es", 0.8, chunk=1),
        _hit("handbook-es", "es", 0.7, chunk=2),
        _hit("handbook-en", "en", 0.6, chunk=3),
    ]

    assert _ids(prefer_language(results, "es", top_k=5)) == ["handbook-es::1", "handbook-es::2"]


async def test_knowledge_tool_finds_an_english_guide_for_a_spanish_customer() -> None:
    """Medido el 01-01-2027: el guardarropa de un recinto no aparecía en español."""
    embeddings = HashingEmbedding(64)
    docs = [
        ("venue-ven_00004", "en", "public", "Lobo Palace (Barcelona). Cloakroom available."),
        ("venue-ven_00009", "en", "internal", "Lobo Palace (Barcelona). Staff cloakroom code."),
    ]
    vectors = await embeddings.embed_texts([text for *_, text in docs])
    records = [
        VectorRecord(
            f"{document}::0",
            text,
            vector,
            {"document_id": document, "title": document, "acl": acl, "language": language},
        )
        for (document, language, acl, text), vector in zip(docs, vectors, strict=True)
    ]
    service = RetrievalService(LocalRetrieval(records, embeddings=embeddings))
    executor = ToolExecutor(ToolRegistry(build_knowledge_tools(service)))

    execution = await executor.execute(
        ToolCall(
            "a", "search_knowledge", '{"query": "guardarropa en Lobo Palace", "language": "es"}'
        ),
        ToolContext(customer_id="cus_1"),
    )

    # La ACL no cambia: lo interno sigue fuera.
    hits = json.loads(execution.output)["items"]
    assert [h["document_id"] for h in hits] == ["venue-ven_00004"]
