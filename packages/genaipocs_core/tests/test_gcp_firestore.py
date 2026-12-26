"""Firestore como base vectorial (15.3) sin red: un Firestore falso detrás de `httpx.MockTransport`.

El doble guarda los documentos de `documents:commit`, aplica el `array-contains` sobre `facets` y
ordena por distancia coseno en `runQuery`, como la REST real. Se contrasta con Firestore en la
primera validación en la nube (docs/fase-15-gcp.md).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

import httpx
import pytest

from genaipocs_core.adapters.gcp_firestore import (
    DISTANCE_FIELD,
    FirestoreClient,
    FirestoreError,
    FirestoreRetrieval,
    FirestoreVectorStore,
    doc_id,
    facet,
    facets,
    from_value,
    nearest_query,
    to_value,
    vector_value,
)
from genaipocs_core.application.retrieval import RetrievalUnavailableError
from genaipocs_core.domain.retrieval import AccessScope
from genaipocs_core.ports import VectorRecord

PROJECT = "genaipocs-test"
ROOT = f"projects/{PROJECT}/databases/(default)/documents"


def record(chunk_id: str, embedding: list[float], **metadata: Any) -> VectorRecord:
    return VectorRecord(chunk_id, f"texto de {chunk_id}", embedding, metadata)


PUBLIC_ES = record(
    "policy-a-es::0000",
    [1.0, 0.0, 0.0],
    document_id="policy-a-es",
    doc_type="policy",
    language="es",
    acl="public",
    chunk=0,
)
PUBLIC_ES_2 = record(
    "policy-a-es::0001",
    [0.8, 0.6, 0.0],
    document_id="policy-a-es",
    doc_type="policy",
    language="es",
    acl="public",
    chunk=1,
)
PUBLIC_EN = record(
    "policy-b-en::0000",
    [0.9, 0.1, 0.0],
    document_id="policy-b-en",
    doc_type="policy",
    language="en",
    acl="public",
    chunk=0,
)
INTERNAL = record(
    "runbook-c-es::0000",
    [1.0, 0.0, 0.0],
    document_id="runbook-c-es",
    doc_type="runbook",
    language="es",
    acl="internal",
    chunk=0,
)
UNCLASSIFIED = record("draft-d-es::0000", [1.0, 0.0, 0.0], document_id="draft-d-es")


class FakeFirestore:
    """Lo que el adaptador usa de la REST: commit, runQuery (findNearest) y get."""

    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}
        self.requests: list[tuple[str, str, Any]] = []
        self.fail_with: int | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        body: Any = json.loads(request.content) if request.content else None
        path = request.url.path.removeprefix("/v1/")
        self.requests.append((request.method, path, body))
        assert request.headers["Authorization"] == "Bearer token-de-prueba"
        if self.fail_with:
            return httpx.Response(self.fail_with, json={"error": {"status": "PERMISSION_DENIED"}})
        if path == f"{ROOT}:commit":
            assert len(body["writes"]) <= 500
            for write in body["writes"]:
                if "update" in write:
                    self.docs[write["update"]["name"]] = write["update"]["fields"]
                else:
                    self.docs.pop(write["delete"], None)
            return httpx.Response(200, json={"writeResults": []})
        if path == f"{ROOT}:runQuery":
            return httpx.Response(200, json=self.run_query(body["structuredQuery"]))
        if request.method == "GET" and path in self.docs:
            return httpx.Response(200, json={"name": path, "fields": self.docs[path]})
        return httpx.Response(404, json={"error": {"status": "NOT_FOUND"}})

    def run_query(self, query: Mapping[str, Any]) -> list[dict[str, Any]]:
        candidates = [
            (name, fields)
            for name, fields in self.docs.items()
            if self.matches(fields, query.get("where"))
        ]
        out: list[dict[str, Any]] = [{"readTime": "2026-12-26T10:00:00Z"}]
        nearest = query.get("findNearest")
        if nearest:
            assert nearest["distanceMeasure"] == "COSINE"
            target = from_value(nearest["queryVector"])["value"]
            scored = sorted(
                (
                    (cosine_distance(from_value(f["embedding"])["value"], target), n, f)
                    for n, f in candidates
                ),
                key=lambda item: item[0],
            )[: nearest["limit"]]
            for distance, name, fields in scored:
                selected = self.select(fields, query)
                selected[nearest["distanceResultField"]] = {"doubleValue": distance}
                out.append({"document": {"name": name, "fields": selected}})
        else:
            out.extend(
                {"document": {"name": n, "fields": self.select(f, query)}} for n, f in candidates
            )
        return out

    @staticmethod
    def matches(fields: Mapping[str, Any], where: Mapping[str, Any] | None) -> bool:
        if where is None:
            return True
        condition = where["fieldFilter"]
        expected = from_value(condition["value"])
        path = condition["field"]["fieldPath"].split(".")
        current: Any = {key: from_value(value) for key, value in fields.items()}
        for part in path:
            current = current.get(part) if isinstance(current, dict) else None
        if condition["op"] == "ARRAY_CONTAINS":
            return isinstance(current, list) and expected in current
        assert condition["op"] == "EQUAL"
        return bool(current == expected)

    @staticmethod
    def select(fields: Mapping[str, Any], query: Mapping[str, Any]) -> dict[str, Any]:
        wanted = {f["fieldPath"] for f in query["select"]["fields"]}
        return {key: value for key, value in fields.items() if key in wanted}


def cosine_distance(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return 1 - dot / (math.hypot(*a) * math.hypot(*b))


class FixedEmbedding:
    dimensions = 3

    def __init__(self, vector: list[float]) -> None:
        self.vector = vector

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return [self.vector for _ in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self.vector


async def static_token() -> str:
    return "token-de-prueba"


@pytest.fixture
def fake() -> FakeFirestore:
    return FakeFirestore()


@pytest.fixture
def client(fake: FakeFirestore) -> FirestoreClient:
    http = httpx.AsyncClient(
        base_url="https://firestore.googleapis.com/v1", transport=httpx.MockTransport(fake.handler)
    )
    return FirestoreClient(http, static_token, project=PROJECT)


@pytest.fixture
async def store(client: FirestoreClient) -> FirestoreVectorStore:
    store = FirestoreVectorStore(client, collection="knowledge")
    await store.upsert([PUBLIC_ES, PUBLIC_ES_2, PUBLIC_EN, INTERNAL, UNCLASSIFIED])
    return store


def retrieval(client: FirestoreClient, vector: list[float]) -> FirestoreRetrieval:
    return FirestoreRetrieval(client, collection="knowledge", embeddings=FixedEmbedding(vector))


# ---------- Conversión de valores y claves ----------


def test_values_keep_their_types() -> None:
    metadata = {"chunk": 3, "score": 0.5, "public": True, "title": "Título", "tags": ["a"]}
    assert from_value(to_value(metadata)) == metadata
    assert to_value(True) == {"booleanValue": True}  # bool antes que int
    assert to_value(7) == {"integerValue": "7"}


def test_vector_value_is_the_firestore_vector_map() -> None:
    value = vector_value([0.5, 1])
    assert value["mapValue"]["fields"]["__type__"] == {"stringValue": "__vector__"}
    assert from_value(value)["value"] == [0.5, 1.0]


def test_doc_id_is_deterministic_and_has_no_slashes() -> None:
    assert doc_id("a/b::0001") == doc_id("a/b::0001")
    assert "/" not in doc_id("a/b::0001") and len(doc_id("x")) == 33


def test_facets_cover_every_subset_with_the_acl() -> None:
    keys = facets(PUBLIC_ES.metadata)
    # 3 filtrables presentes (document_id, doc_type, language): 2^3 subconjuntos, todos con ACL.
    assert len(keys) == 8 and len(set(keys)) == 8
    assert facet({"acl": "public"}) in keys
    assert facet({"language": "es", "doc_type": "policy", "acl": "public"}) in keys
    assert not any('"chunk"' in key for key in keys)  # `chunk` no es filtrable


def test_unclassified_chunks_get_no_facets() -> None:
    assert facets(UNCLASSIFIED.metadata) == []


def test_facet_is_order_independent_and_unambiguous() -> None:
    assert facet({"a": "1", "b": "2"}) == facet({"b": "2", "a": "1"})
    assert facet({"a": "x=1&b=2"}) != facet({"a": "x", "b": "2"})


def test_nearest_query_asks_for_cosine_and_the_distance() -> None:
    body = nearest_query("knowledge", [1.0, 0.0], top_k=4, facet_key="k")["structuredQuery"]
    nearest = body["findNearest"]
    assert nearest["distanceMeasure"] == "COSINE" and nearest["limit"] == 4
    assert nearest["distanceResultField"] == DISTANCE_FIELD
    assert {"fieldPath": DISTANCE_FIELD} in body["select"]["fields"]
    assert {"fieldPath": "embedding"} not in body["select"]["fields"]
    assert body["where"]["fieldFilter"]["op"] == "ARRAY_CONTAINS"


# ---------- VectorStorePort ----------


async def test_upsert_writes_one_document_per_chunk(
    store: FirestoreVectorStore, fake: FakeFirestore
) -> None:
    name = f"{ROOT}/knowledge/{doc_id(PUBLIC_ES.id)}"
    assert len(fake.docs) == 5
    assert from_value(fake.docs[name]["chunk_id"]) == PUBLIC_ES.id
    assert from_value(fake.docs[name]["metadata"]) == PUBLIC_ES.metadata


async def test_upsert_is_idempotent(store: FirestoreVectorStore, fake: FakeFirestore) -> None:
    await store.upsert([PUBLIC_ES])
    assert len(fake.docs) == 5


async def test_upsert_batches_by_500(client: FirestoreClient, fake: FakeFirestore) -> None:
    records = [record(f"doc::{i:04d}", [1.0, 0.0, 0.0], acl="public") for i in range(1001)]
    await FirestoreVectorStore(client, collection="knowledge").upsert(records)
    commits = [body for _, path, body in fake.requests if path.endswith(":commit")]
    assert [len(c["writes"]) for c in commits] == [500, 500, 1]


async def test_store_search_without_filters_ranks_by_cosine(store: FirestoreVectorStore) -> None:
    results = await store.search([1.0, 0.0, 0.0], top_k=2)
    assert results[0].score == pytest.approx(1.0)
    assert all(r.score >= results[-1].score for r in results)


async def test_store_search_with_filters_needs_the_acl(store: FirestoreVectorStore) -> None:
    results = await store.search([1.0, 0.0, 0.0], filters={"language": "en", "acl": "public"})
    assert [r.record.id for r in results] == [PUBLIC_EN.id]
    with pytest.raises(ValueError, match="acl"):
        await store.search([1.0, 0.0, 0.0], filters={"language": "en"})
    with pytest.raises(ValueError, match="Solo se filtra"):
        await store.search([1.0, 0.0, 0.0], filters={"title": "x", "acl": "public"})


async def test_delete_is_idempotent(store: FirestoreVectorStore, fake: FakeFirestore) -> None:
    await store.delete([PUBLIC_ES.id, "no-existe::0000"])
    await store.delete([PUBLIC_ES.id])
    assert f"{ROOT}/knowledge/{doc_id(PUBLIC_ES.id)}" not in fake.docs
    assert len(fake.docs) == 4


# ---------- RetrievalPort ----------


@pytest.mark.usefixtures("store")
async def test_retrieval_applies_the_acl_on_the_server(client: FirestoreClient) -> None:
    results = await retrieval(client, [1.0, 0.0, 0.0]).search(
        "reembolso", mode="vector", top_k=10, filters={}, scope=AccessScope(("public",))
    )
    ids = {r.record.id for r in results}
    assert ids == {PUBLIC_ES.id, PUBLIC_ES_2.id, PUBLIC_EN.id}  # ni internal ni sin clasificar


@pytest.mark.usefixtures("store")
async def test_retrieval_merges_one_query_per_acl(
    client: FirestoreClient, fake: FakeFirestore
) -> None:
    results = await retrieval(client, [1.0, 0.0, 0.0]).search(
        "reembolso",
        mode="vector",
        top_k=2,
        filters={"language": "es"},
        scope=AccessScope(("public", "internal")),
    )
    queries = [body for _, path, body in fake.requests if path.endswith(":runQuery")]
    assert len(queries) == 2
    assert {r.record.id for r in results} == {PUBLIC_ES.id, INTERNAL.id}
    assert results[0].score == pytest.approx(1.0)


@pytest.mark.usefixtures("store")
async def test_retrieval_combines_filters_in_one_facet(client: FirestoreClient) -> None:
    results = await retrieval(client, [1.0, 0.0, 0.0]).search(
        "reembolso",
        mode="vector",
        top_k=5,
        filters={"doc_type": "policy", "language": "en"},
        scope=AccessScope(("public",)),
    )
    assert [r.record.id for r in results] == [PUBLIC_EN.id]


async def test_retrieval_rejects_lexical_modes_and_bad_input(client: FirestoreClient) -> None:
    search = retrieval(client, [1.0, 0.0, 0.0])
    scope = AccessScope(("public",))
    for mode in ("bm25", "hybrid", "auto-merge"):
        with pytest.raises(RetrievalUnavailableError, match="solo el modo vector"):
            await search.search("x", mode=mode, top_k=5, filters={}, scope=scope)
    with pytest.raises(ValueError, match="ACL pertenece al servidor"):
        await search.search("x", mode="vector", top_k=5, filters={"acl": "internal"}, scope=scope)
    with pytest.raises(ValueError, match="top_k"):
        await search.search("x", mode="vector", top_k=0, filters={}, scope=scope)
    assert await search.search("x", mode="vector", top_k=5, filters={}, scope=AccessScope(())) == []


async def test_retrieval_rejects_results_outside_the_scope(
    client: FirestoreClient, fake: FakeFirestore
) -> None:
    """Si el servidor no aplicara el filtro, el resultado fuera del alcance es un error."""
    await FirestoreVectorStore(client, collection="knowledge").upsert([INTERNAL])
    name = f"{ROOT}/knowledge/{doc_id(INTERNAL.id)}"
    fake.docs[name]["facets"] = to_value([facet({"acl": "public"})])  # facets manipuladas
    with pytest.raises(ValueError, match="fuera del filtro"):
        await retrieval(client, [1.0, 0.0, 0.0]).search(
            "x", mode="vector", top_k=5, filters={}, scope=AccessScope(("public",))
        )


@pytest.mark.usefixtures("store")
async def test_get_returns_chunks_and_parents_within_the_scope(client: FirestoreClient) -> None:
    search = retrieval(client, [1.0, 0.0, 0.0])
    public, internal = AccessScope(("public",)), AccessScope(("internal",))
    chunk = await search.get(PUBLIC_ES.id, scope=public)
    assert chunk is not None and chunk.text == PUBLIC_ES.text
    assert await search.get(PUBLIC_ES.id, scope=internal) is None
    assert await search.get("no-existe::0000", scope=public) is None
    parent = await search.get("policy-a-es::parent", scope=public)
    assert parent is not None
    assert parent.text == f"{PUBLIC_ES.text}\n\n{PUBLIC_ES_2.text}"
    assert "chunk" not in parent.metadata
    assert await search.get("policy-a-es::parent", scope=internal) is None


async def test_http_errors_are_explicit(client: FirestoreClient, fake: FakeFirestore) -> None:
    fake.fail_with = 403
    with pytest.raises(FirestoreError, match="403"):
        await FirestoreVectorStore(client, collection="knowledge").upsert([PUBLIC_ES])


async def test_quota_project_header_is_sent_when_known(fake: FakeFirestore) -> None:
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("x-goog-user-project"))
        return fake.handler(request)

    http = httpx.AsyncClient(
        base_url="https://firestore.googleapis.com/v1", transport=httpx.MockTransport(handler)
    )
    client = FirestoreClient(http, static_token, project=PROJECT, quota_project="cuota")
    await FirestoreVectorStore(client, collection="knowledge").delete(["x"])
    assert seen == ["cuota"]


# ---------- Derecho al olvido (RGPD, art. 17) ----------


async def test_removing_a_document_erases_its_chunks_in_firestore(
    client: FirestoreClient, fake: FakeFirestore
) -> None:
    """El borrado de un documento (`DocumentIndexer.remove`, el que usan el worker y el producer
    con `--delete`) borra sus chunks de Firestore con los ids del ledger: no quedan copias."""
    from genaipocs_core.adapters.memory import HashingEmbedding, InMemoryIngestionLedger
    from genaipocs_core.application.ingestion import (
        DocumentIndexer,
        FixedSizeChunker,
        IndexingOutcome,
    )
    from genaipocs_core.domain import DocumentType, KnowledgeDocument

    store = FirestoreVectorStore(client, collection="knowledge")
    indexer = DocumentIndexer(
        index_name="knowledge@gcp_firestore",
        chunker=FixedSizeChunker(max_words=10, overlap_words=0),
        embeddings=HashingEmbedding(dimensions=8),
        store=store,
        ledger=InMemoryIngestionLedger(),
        pipeline_version="test",
    )
    document = KnowledgeDocument(
        id="customer-note-es",
        title="Nota de cliente",
        doc_type=DocumentType.POLICY,
        language="es",
        content=" ".join(f"palabra{i}" for i in range(25)),
        metadata={"acl": "internal"},
    )
    indexed = await indexer.index(document)
    assert indexed.chunks_upserted == 3 and len(fake.docs) == 3

    removed = await indexer.remove(document.id)

    assert removed.outcome is IndexingOutcome.DELETED and removed.chunks_deleted == 3
    assert fake.docs == {}
    parent = await retrieval(client, [1.0, 0.0, 0.0]).get(
        "customer-note-es::parent", scope=AccessScope(("internal",))
    )
    assert parent is None
