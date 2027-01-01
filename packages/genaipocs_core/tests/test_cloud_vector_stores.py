"""Carril B en la nube sin red: embeddings (Azure OpenAI, Bedrock), AI Search y S3 Vectors."""

from __future__ import annotations

import io
import json
from collections.abc import Sequence
from typing import Any

import boto3
import httpx
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber
from openai import AsyncAzureOpenAI

from genaipocs_core.adapters.azure_search import (
    AzureAISearchVectorStore,
    build_index,
    document_key,
    odata_filter,
    to_document,
)
from genaipocs_core.adapters.bedrock_embeddings import BedrockTitanEmbedding
from genaipocs_core.adapters.cloud_embeddings import AzureOpenAIEmbedding
from genaipocs_core.adapters.s3_vectors import S3VectorsRetrieval, S3VectorStore, s3_filter
from genaipocs_core.application.retrieval import RetrievalUnavailableError
from genaipocs_core.domain.retrieval import AccessScope
from genaipocs_core.ports import VectorRecord

RECORD = VectorRecord(
    id="policy-candlelit-en::0000",
    text="Refundable up to 48 hours before the start.",
    embedding=[0.1, 0.2, 0.3],
    metadata={"document_id": "policy-candlelit-en", "language": "en", "chunk": 0, "title": "T"},
)


async def test_azure_embeddings_request_1024_dimensions_and_keep_order() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        # La API puede devolver los vectores desordenados: manda `index`.
        data = [
            {"object": "embedding", "index": 1, "embedding": [2.0]},
            {"object": "embedding", "index": 0, "embedding": [1.0]},
        ]
        usage = {"prompt_tokens": 4, "total_tokens": 4}
        return httpx.Response(
            200, json={"object": "list", "data": data, "model": "m", "usage": usage}
        )

    client = AsyncAzureOpenAI(
        azure_endpoint="https://genaipocs-test.openai.azure.com",
        api_key="test",
        api_version="2024-10-21",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    embedding = AzureOpenAIEmbedding(client, "text-embedding-3-small")

    vectors = await embedding.embed_texts(["a", "b"])

    assert vectors == [[1.0], [2.0]]
    assert seen["dimensions"] == 1024
    assert seen["model"] == "text-embedding-3-small"


async def test_bedrock_titan_sends_dimensions_and_normalize() -> None:
    client = boto3.client(
        "bedrock-runtime", region_name="eu-west-1", aws_access_key_id="x", aws_secret_access_key="x"
    )
    payload = json.dumps({"embedding": [0.5, 0.5], "inputTextTokenCount": 3}).encode()
    stubber = Stubber(client)
    stubber.add_response(
        "invoke_model",
        {
            "body": StreamingBody(io.BytesIO(payload), len(payload)),
            "contentType": "application/json",
        },
        {
            "modelId": "amazon.titan-embed-text-v2:0",
            "body": json.dumps({"inputText": "hola", "dimensions": 1024, "normalize": True}),
            "contentType": "application/json",
            "accept": "application/json",
        },
    )
    with stubber:
        vector = await BedrockTitanEmbedding(client, "amazon.titan-embed-text-v2:0").embed_query(
            "hola"
        )

    assert vector == [0.5, 0.5]
    stubber.assert_no_pending_responses()


def test_ai_search_document_uses_safe_key_and_flattens_filterable_fields() -> None:
    document = to_document(RECORD)

    assert document["id"] == document_key(RECORD.id)
    assert ":" not in document["id"]
    assert document["chunk_id"] == RECORD.id
    assert document["language"] == "en"
    assert document["chunk"] == 0
    assert document["title"] == "T"
    assert json.loads(document["metadata_json"])["title"] == "T"


def test_ai_search_odata_filter_escapes_and_rejects_undeclared_fields() -> None:
    assert odata_filter({"city": "L'Hospitalet", "chunk": 0}) == (
        "city eq 'L''Hospitalet' and chunk eq 0"
    )
    with pytest.raises(ValueError, match="no es filtrable"):
        odata_filter({"title": "x"})


def test_ai_search_index_declares_vector_field_and_filters() -> None:
    index = build_index("knowledge", 1024).as_dict()
    fields = {f["name"]: f for f in index["fields"]}

    assert fields["id"]["key"] is True
    assert fields["embedding"]["dimensions"] == 1024
    assert fields["language"]["filterable"] is True
    assert fields["acl"]["filterable"] is True
    assert fields["title"]["searchable"] is True
    assert index["semantic"]["configurations"][0]["prioritizedFields"]["titleField"] == {
        "fieldName": "title",
    }
    assert index["vectorSearch"]["algorithms"][0]["hnswParameters"]["metric"] == "cosine"


class FakeSearchClient:
    def __init__(self) -> None:
        self.uploaded: list[dict[str, Any]] = []
        self.search_kwargs: dict[str, Any] = {}

    async def merge_or_upload_documents(self, documents: list[dict[str, Any]]) -> list[Any]:
        self.uploaded.extend(documents)
        return [type("R", (), {"key": d["id"], "succeeded": True})() for d in documents]

    async def search(self, **kwargs: Any) -> Any:
        self.search_kwargs = kwargs
        doc = {
            "chunk_id": RECORD.id,
            "text": RECORD.text,
            "metadata_json": json.dumps(RECORD.metadata),
            "@search.score": 0.9,
        }

        async def results() -> Any:
            yield doc

        return results()


async def test_ai_search_store_prefilters_and_maps_results() -> None:
    client = FakeSearchClient()
    store = AzureAISearchVectorStore(client)  # type: ignore[arg-type]

    await store.upsert([RECORD])
    hits = await store.search([0.1, 0.2, 0.3], top_k=3, filters={"language": "en"})

    assert len(client.uploaded) == 1
    assert client.search_kwargs["filter"] == "language eq 'en'"
    assert client.search_kwargs["vector_filter_mode"] == "preFilter"
    assert hits[0].record.id == RECORD.id
    assert hits[0].record.metadata["document_id"] == "policy-candlelit-en"


def test_s3_filter_uses_eq_and_and() -> None:
    assert s3_filter({"language": "en"}) == {"language": {"$eq": "en"}}
    assert s3_filter({"language": "en", "chunk": 0}) == {
        "$and": [{"language": {"$eq": "en"}}, {"chunk": {"$eq": 0}}]
    }


async def test_s3_vectors_store_puts_text_as_metadata_and_converts_distance() -> None:
    client = boto3.client(
        "s3vectors", region_name="eu-west-1", aws_access_key_id="x", aws_secret_access_key="x"
    )
    stubber = Stubber(client)
    stubber.add_response(
        "put_vectors",
        {},
        {
            "vectorBucketName": "bucket",
            "indexName": "knowledge",
            "vectors": [
                {
                    "key": RECORD.id,
                    "data": {"float32": RECORD.embedding},
                    "metadata": {**RECORD.metadata, "text": RECORD.text},
                }
            ],
        },
    )
    stubber.add_response(
        "query_vectors",
        {
            "vectors": [
                {
                    "key": RECORD.id,
                    "distance": 0.25,
                    "metadata": {**RECORD.metadata, "text": RECORD.text},
                }
            ],
            "distanceMetric": "cosine",
        },
        {
            "vectorBucketName": "bucket",
            "indexName": "knowledge",
            "queryVector": {"float32": [0.1, 0.2, 0.3]},
            "topK": 2,
            "returnMetadata": True,
            "returnDistance": True,
            "filter": {"language": {"$eq": "en"}},
        },
    )
    store = S3VectorStore(client, bucket="bucket", index="knowledge")

    with stubber:
        await store.upsert([RECORD])
        hits = await store.search([0.1, 0.2, 0.3], top_k=2, filters={"language": "en"})

    assert hits[0].score == pytest.approx(0.75)
    assert hits[0].record.text == RECORD.text
    assert "text" not in hits[0].record.metadata
    stubber.assert_no_pending_responses()


class _FixedEmbedding:
    dimensions = 3

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return [[0.1, 0.2, 0.3] for _ in texts]

    async def embed_query(self, text: str) -> list[float]:
        return [0.1, 0.2, 0.3]


def _s3vectors_client() -> Any:
    return boto3.client(
        "s3vectors", region_name="eu-north-1", aws_access_key_id="x", aws_secret_access_key="x"
    )


def _retrieval(client: Any) -> S3VectorsRetrieval:
    return S3VectorsRetrieval(
        client, bucket="bucket", index="knowledge", embeddings=_FixedEmbedding()
    )


def _hit(key: str, acl: str) -> dict[str, Any]:
    return {"key": key, "distance": 0.2, "metadata": {"acl": acl, "text": f"texto {key}"}}


async def test_s3_vectors_retrieval_puts_the_acl_in_the_query_filter() -> None:
    """13.4: la ACL viaja en el filtro de QueryVectors; un usuario solo `public` no puede recibir
    chunks de `partners` ni de `internal`, porque S3 Vectors ni siquiera los considera."""
    client = _s3vectors_client()
    stubber = Stubber(client)
    stubber.add_response(
        "query_vectors",
        {"vectors": [_hit("c1", "public")], "distanceMetric": "cosine"},
        {
            "vectorBucketName": "bucket",
            "indexName": "knowledge",
            "queryVector": {"float32": [0.1, 0.2, 0.3]},
            "topK": 5,
            "filter": {"$and": [{"language": {"$eq": "en"}}, {"acl": {"$in": ["public"]}}]},
            "returnMetadata": True,
            "returnDistance": True,
        },
    )

    with stubber:
        hits = await _retrieval(client).search(
            "refund",
            mode="vector",
            top_k=5,
            filters={"language": "en"},
            scope=AccessScope(allowed_acls=("public",)),
        )

    assert [(h.record.id, h.record.metadata["acl"]) for h in hits] == [("c1", "public")]
    assert hits[0].score == pytest.approx(0.8)
    stubber.assert_no_pending_responses()


async def test_s3_vectors_retrieval_without_filters_still_scopes_by_acl() -> None:
    client = _s3vectors_client()
    stubber = Stubber(client)
    stubber.add_response(
        "query_vectors",
        {"vectors": [], "distanceMetric": "cosine"},
        {
            "vectorBucketName": "bucket",
            "indexName": "knowledge",
            "queryVector": {"float32": [0.1, 0.2, 0.3]},
            "topK": 3,
            "filter": {"acl": {"$in": ["partners", "public"]}},
            "returnMetadata": True,
            "returnDistance": True,
        },
    )

    with stubber:
        hits = await _retrieval(client).search(
            "refund",
            mode="vector",
            top_k=3,
            filters={},
            scope=AccessScope(allowed_acls=("public", "partners", "public")),
        )

    assert hits == []
    stubber.assert_no_pending_responses()


async def test_s3_vectors_retrieval_rejects_what_it_cannot_do_without_calling() -> None:
    retrieval = _retrieval(_s3vectors_client())  # sin respuestas: cualquier llamada fallaría
    scope = AccessScope(allowed_acls=("public",))

    with pytest.raises(RetrievalUnavailableError, match="solo vector"):
        await retrieval.search("refund", mode="bm25", top_k=5, filters={}, scope=scope)
    with pytest.raises(ValueError, match="la ACL pertenece al servidor"):
        await retrieval.search("refund", mode="vector", top_k=5, filters={"acl": "x"}, scope=scope)
    with pytest.raises(ValueError, match="top_k"):
        await retrieval.search("refund", mode="vector", top_k=101, filters={}, scope=scope)
    assert (
        await retrieval.search(
            "refund", mode="vector", top_k=5, filters={}, scope=AccessScope(allowed_acls=())
        )
        == []
    )


async def test_s3_vectors_retrieval_get_hides_chunks_outside_the_scope() -> None:
    client = _s3vectors_client()
    stubber = Stubber(client)
    expected = {
        "vectorBucketName": "bucket",
        "indexName": "knowledge",
        "keys": ["c9"],
        "returnMetadata": True,
    }
    response = {"vectors": [{"key": "c9", "metadata": {"acl": "internal", "text": "secreto"}}]}
    stubber.add_response("get_vectors", response, expected)
    stubber.add_response("get_vectors", response, expected)

    with stubber:
        hidden = await _retrieval(client).get("c9", scope=AccessScope(allowed_acls=("public",)))
        seen = await _retrieval(client).get("c9", scope=AccessScope(allowed_acls=("internal",)))

    assert hidden is None
    assert seen is not None and seen.text == "secreto"
