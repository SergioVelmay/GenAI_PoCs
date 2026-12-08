"""Cosmos DB for NoSQL (4.P4) con un doble del contenedor: SQL, parámetros, ACL y scores.

El full-text y la híbrida no existen en el emulador: su SQL se comprueba aquí y su ejecución, en
la nube (pendientes de la 4.P5).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Any

import pytest
from azure.cosmos.exceptions import CosmosResourceNotFoundError
from pydantic import ValidationError

from genaipocs_core.adapters.cosmos import (
    EMULATOR_KEY,
    CosmosRetrieval,
    CosmosVectorStore,
    container_definition,
    document_of,
    query_terms,
    search_query,
    to_item,
    where_clause,
)
from genaipocs_core.adapters.memory import HashingEmbedding
from genaipocs_core.application.retrieval import RetrievalUnavailableError
from genaipocs_core.config import CosmosSettings
from genaipocs_core.domain.retrieval import AccessScope
from genaipocs_core.ports import VectorRecord

INTERNAL = AccessScope(allowed_acls=("public", "internal"))


def item(record_id: str, acl: str = "public", **metadata: Any) -> dict[str, Any]:
    document_id = document_of(record_id)
    return {
        "id": record_id,
        "text": f"text of {record_id}",
        "metadata": {"document_id": document_id, "acl": acl, "language": "en", **metadata},
    }


def not_found() -> CosmosResourceNotFoundError:
    return CosmosResourceNotFoundError(status_code=404, message="Not Found")  # type: ignore[no-untyped-call]


class FakeContainer:
    def __init__(self, items: Sequence[Mapping[str, Any]] = ()) -> None:
        self.items = [dict(i) for i in items]
        self.queries: list[tuple[str, list[dict[str, Any]], Any]] = []
        self.batches: list[tuple[str, list[Any]]] = []
        self.deleted: list[tuple[str, str]] = []

    def query_items(
        self, query: str, *, parameters: list[dict[str, Any]] | None = None, **kwargs: Any
    ) -> AsyncIterator[dict[str, Any]]:
        self.queries.append((query, list(parameters or []), kwargs.get("partition_key")))

        async def results() -> AsyncIterator[dict[str, Any]]:
            for value in self.items:
                yield value

        return results()

    async def read_item(self, item: str, partition_key: str) -> dict[str, Any]:
        for value in self.items:
            if value["id"] == item and document_of(item) == partition_key:
                return value
        raise not_found()

    async def execute_item_batch(self, operations: list[Any], partition_key: str) -> list[Any]:
        self.batches.append((partition_key, operations))
        return []

    async def delete_item(self, item: str, partition_key: str) -> None:
        if item == "missing::0000":
            raise not_found()
        self.deleted.append((item, partition_key))


def retrieval(container: FakeContainer, *, emulator: bool = False) -> CosmosRetrieval:
    return CosmosRetrieval(
        container,  # type: ignore[arg-type]
        embeddings=HashingEmbedding(8),
        emulator=emulator,
    )


def test_container_definition_matches_the_ingestion() -> None:
    definition = container_definition(1024)
    vector = definition["vector_embedding_policy"]["vectorEmbeddings"][0]
    indexing = definition["indexing_policy"]
    assert definition["partition_key"] == "/document_id"
    assert (vector["dimensions"], vector["distanceFunction"]) == (1024, "cosine")
    assert indexing["vectorIndexes"] == [{"path": "/embedding", "type": "diskANN"}]
    assert {"path": "/embedding/*"} in indexing["excludedPaths"]
    assert definition["full_text_policy"]["fullTextPaths"] == [
        {"path": "/text_es", "language": "es-ES"},
        {"path": "/text_en", "language": "en-US"},
    ]


def test_items_carry_the_partition_and_the_text_of_their_language() -> None:
    spanish = to_item(
        VectorRecord("refund-es::0003", "Se reembolsa.", [0.1], {"language": "es", "title": "T"})
    )
    other = to_item(VectorRecord("doc-fr", "Bonjour", [0.1], {"language": "fr"}))
    assert spanish["document_id"] == "refund-es" and spanish["text_es"] == "T\nSe reembolsa."
    assert "text_en" not in spanish
    assert other["document_id"] == "doc-fr" and "text_es" not in other and "text_en" not in other
    with pytest.raises(ValueError, match="Id no admitido"):
        to_item(VectorRecord("a/b::0000", "x", [0.1], {}))


def test_filters_are_parameters_and_keys_are_validated() -> None:
    conditions, parameters = where_clause({"city": "x' OR 1=1 --"}, ["public"])
    assert conditions == ["ARRAY_CONTAINS(@acls, c.metadata.acl)", "c.metadata.city = @f0"]
    assert parameters[1] == {"name": "@f0", "value": "x' OR 1=1 --"}
    with pytest.raises(ValueError, match="Filtro no válido"):
        where_clause({"city = 1 OR c.metadata.acl": "x"}, None)


def test_sql_of_each_mode() -> None:
    vector = search_query("vector", top_k=5, conditions=["A"], fields=())
    one_language = search_query("bm25", top_k=5, conditions=["A"], fields=["text_en"])
    two_languages = search_query("bm25", top_k=5, conditions=[], fields=["text_es", "text_en"])
    hybrid = search_query("hybrid", top_k=5, conditions=[], fields=["text_en"])
    assert vector == (
        "SELECT TOP 5 c.id, c.text, c.metadata, VectorDistance(c.embedding, @embedding) AS score"
        " FROM c WHERE A ORDER BY VectorDistance(c.embedding, @embedding)"
    )
    # FullTextScore solo en ORDER BY RANK: proyectado, Cosmos da 400 (14 A.5).
    assert "AS score" not in one_language
    assert one_language.endswith("ORDER BY RANK FullTextScore(c.text_en, @terms)")
    assert "WHERE A AND (FullTextContainsAny(c.text_en, @terms))" in one_language
    assert two_languages.endswith(
        "ORDER BY RANK RRF(FullTextScore(c.text_es, @terms), FullTextScore(c.text_en, @terms))"
    )
    assert "AS score" not in two_languages
    assert hybrid.endswith(
        "ORDER BY RANK RRF(FullTextScore(c.text_en, @terms),"
        " VectorDistance(c.embedding, @embedding))"
    )


def test_query_terms_drop_syntax_and_repetitions() -> None:
    assert query_terms("Refund REFUND & !QR:* | (open) foo_bar") == [
        "refund",
        "qr",
        "open",
        "foo",
        "bar",
    ]


async def test_bm25_by_language_ranks_by_bm25_without_projecting_it() -> None:
    container = FakeContainer([item("refund-en::0000"), item("refund-en::0001")])
    results = await retrieval(container).search(
        "refund policy", mode="bm25", top_k=3, filters={"language": "en"}, scope=AccessScope()
    )
    sql, parameters, _ = container.queries[0]
    assert sql.endswith("ORDER BY RANK FullTextScore(c.text_en, @t0, @t1)")
    assert "AS score" not in sql
    assert {"name": "@t1", "value": "policy"} in parameters
    assert {"name": "@acls", "value": ["public"]} in parameters
    assert [r.score for r in results] == pytest.approx([1 / 61, 1 / 62])


async def test_ranked_modes_without_score_use_the_position() -> None:
    container = FakeContainer([item("a::0000"), item("b::0000")])
    results = await retrieval(container).search(
        "refund", mode="hybrid", top_k=2, filters={}, scope=AccessScope()
    )
    sql, parameters, _ = container.queries[0]
    assert "RRF(FullTextScore(c.text_es, @t0), FullTextScore(c.text_en, @t0)," in sql
    assert any(p["name"] == "@embedding" for p in parameters)
    assert [r.score for r in results] == pytest.approx([1 / 61, 1 / 62])
    assert results[0].record.metadata["parent_id"] == "a::parent"


async def test_hybrid_without_words_falls_back_to_vector() -> None:
    container = FakeContainer([item("a::0000") | {"score": 0.9}])
    await retrieval(container).search("¿?", mode="hybrid", top_k=2, filters={}, scope=INTERNAL)
    assert "RRF" not in container.queries[0][0] and "VectorDistance" in container.queries[0][0]
    assert (
        await retrieval(container).search("¿?", mode="bm25", top_k=2, filters={}, scope=INTERNAL)
        == []
    )


async def test_emulator_rejects_full_text_and_searches_exactly() -> None:
    container = FakeContainer([item("a::0000") | {"score": 0.5}])
    backend = retrieval(container, emulator=True)
    for mode in ("bm25", "hybrid"):
        with pytest.raises(RetrievalUnavailableError, match="full-text"):
            await backend.search("refund", mode=mode, top_k=2, filters={}, scope=AccessScope())
    assert await backend.search("refund", mode="vector", top_k=2, filters={}, scope=AccessScope())
    # Su DiskANN filtra después del TOP k: en el emulador, distancia exacta (fuerza bruta).
    assert "VectorDistance(c.embedding, @embedding, true)" in container.queries[-1][0]


async def test_acl_and_filters_are_checked_again_on_each_result() -> None:
    leaked = FakeContainer([item("partner::0000", acl="internal") | {"score": 0.5}])
    with pytest.raises(ValueError, match="fuera del alcance"):
        await retrieval(leaked).search(
            "refund", mode="vector", top_k=2, filters={}, scope=AccessScope()
        )
    with pytest.raises(ValueError, match="Filtros no permitidos"):
        await retrieval(leaked).search(
            "refund", mode="vector", top_k=2, filters={"acl": "internal"}, scope=INTERNAL
        )
    assert (
        await retrieval(leaked).search(
            "refund", mode="vector", top_k=2, filters={}, scope=AccessScope(allowed_acls=())
        )
        == []
    )


async def test_get_chunk_parent_and_missing() -> None:
    container = FakeContainer(
        [item("doc::0001", chunk=1), item("doc::0000", chunk=0), item("doc::0010", chunk=10)]
    )
    backend = retrieval(container)
    chunk = await backend.get("doc::0001", scope=AccessScope())
    parent = await backend.get("doc::parent", scope=AccessScope())
    assert chunk is not None and chunk.id == "doc::0001"
    assert await backend.get("nope::0000", scope=AccessScope()) is None
    assert parent is not None and parent.text.split("\n\n") == [
        "text of doc::0000",
        "text of doc::0001",
        "text of doc::0010",
    ]
    assert container.queries[-1][2] == "doc"  # una sola partición
    assert "chunk" not in parent.metadata


async def test_parent_with_mixed_acl_is_an_error() -> None:
    container = FakeContainer([item("doc::0000", chunk=0), item("doc::0001", "internal", chunk=1)])
    with pytest.raises(ValueError, match="ACL inconsistente"):
        await retrieval(container).get("doc::parent", scope=INTERNAL)


async def test_store_batches_by_document_and_deletes_idempotently() -> None:
    container = FakeContainer()
    store = CosmosVectorStore(container)  # type: ignore[arg-type]
    records = [VectorRecord(f"a::{n:04d}", "x", [0.1], {"language": "en"}) for n in range(150)]
    await store.upsert([*records, VectorRecord("b::0000", "y", [0.2], {})])
    assert [(pk, len(ops)) for pk, ops in container.batches] == [("a", 100), ("a", 50), ("b", 1)]
    assert container.batches[0][1][0][0] == "upsert"
    await store.delete(["a::0001", "missing::0000"])
    assert container.deleted == [("a::0001", "a")]


async def test_store_search_is_vector_with_filters() -> None:
    container = FakeContainer([item("a::0000") | {"score": 0.8}])
    results = await CosmosVectorStore(container).search(  # type: ignore[arg-type]
        [0.1, 0.2], top_k=3, filters={"language": "en"}
    )
    sql, parameters, _ = container.queries[0]
    assert sql.startswith("SELECT TOP 3") and "c.metadata.language = @f0" in sql
    assert "ARRAY_CONTAINS" not in sql
    assert parameters[-1] == {"name": "@embedding", "value": [0.1, 0.2]}
    assert results[0].score == 0.8


def test_emulator_settings_are_local_only() -> None:
    assert CosmosSettings(endpoint="http://127.0.0.1:8081/", emulator=True).emulator
    with pytest.raises(ValidationError, match="endpoint local"):
        CosmosSettings(endpoint="https://genaipocs.documents.azure.com:443/", emulator=True)
    # Clave ficticia: no es la clave pública del emulador ni ninguna real.
    assert set(EMULATOR_KEY.rstrip("=")) == {"A"}


def test_terraform_container_json_matches_container_definition() -> None:
    """4.P5: el `azapi_resource` del contenedor lee estas políticas. Si cambian en Python:
    `uv run python scripts/provision_cosmos_container.py --write`."""
    import json
    from pathlib import Path

    from genaipocs_core.adapters.postgres import EMBEDDING_DIMENSIONS

    path = Path(__file__).resolve().parents[3] / "infra/terraform/azure/cosmos_container.json"
    assert json.loads(path.read_text(encoding="utf-8")) == container_definition(
        EMBEDDING_DIMENSIONS
    )
