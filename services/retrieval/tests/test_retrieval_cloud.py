"""Composicion cloud explicita: se construye sin red y por defecto todo sigue local."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, get_args

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from genaipocs_core.adapters.azure_retrieval import AzureSearchRetrieval
from genaipocs_core.adapters.bedrock_retrieval import BedrockKnowledgeBase, BedrockReranker
from genaipocs_core.adapters.cosmos import CosmosRetrieval
from genaipocs_core.adapters.foundry_iq import FoundryIQKnowledge
from genaipocs_core.adapters.gcp_agent_search import AgentSearchKnowledge
from genaipocs_core.adapters.gcp_rag_retrieval import RagEngineKnowledge
from genaipocs_core.adapters.gcp_retrieval import AgentRetrievalSearch, VertexRankingReranker
from genaipocs_core.adapters.local_retrieval import LocalRetrieval
from genaipocs_core.adapters.memory import HashingEmbedding
from genaipocs_core.adapters.postgres import PgRetrieval
from genaipocs_core.application.retrieval import RetrievalService
from genaipocs_core.config import Settings
from genaipocs_core.domain.retrieval import AccessScope
from genaipocs_core.ports.retrieval import (
    ManagedCitation,
    ManagedRagResponse,
    ManagedReference,
    ManagedSearchMode,
)
from genaipocs_core.ports.vector_store import MetadataValue
from retrieval import cloud
from retrieval.app import create_app
from retrieval.bootstrap import build_runtime
from retrieval.cloud import CloudParts, build_cloud_parts
from retrieval.settings import RetrievalSettings


def cloud_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "llm_provider": "azure",
        "azure_openai": {"endpoint": "https://genaipocs.openai.azure.com"},
        "azure_search": {"endpoint": "https://genaipocs.search.windows.net"},
        "bedrock": {
            "region": "eu-west-1",
            "rerank_model_arn": "arn:aws:bedrock:eu-west-1::foundation-model/cohere.rerank-v3-5:0",
        },
        "bedrock_kb": {"region": "eu-west-1", "knowledge_base_id": "KB12345678"},
        "foundry_iq": {
            "project_endpoint": "https://genaipocs.services.ai.azure.com/api/projects/poc"
        },
        "langfuse": {"public_key": ""},
    }
    return Settings(_env_file=None, **(values | overrides))


def config(**values: Any) -> RetrievalSettings:
    return RetrievalSettings(_env_file=None, **values)


@pytest.fixture(autouse=True)
def no_aws_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
        monkeypatch.delenv(variable, raising=False)


def test_defaults_are_local_only() -> None:
    settings = config()
    assert not settings.uses_cloud
    assert (settings.backend, settings.reranker, settings.llm, settings.managed) == (
        "local",
        "token-coverage",
        "none",
        "none",
    )


@pytest.mark.parametrize(
    "values",
    [
        {"embeddings": "azure"},
        {"semantic_ranker": True},
        {"backend": "azure_search"},
        {"backend": "gcp_vector_search"},
        {"backend": "gcp_firestore"},
        {"backend": "gcp_firestore", "embeddings": "gcp", "semantic_ranker": True},
        {"embeddings": "gcp"},
        {"backend": "bogus"},
        {"backend": "pgvector", "semantic_ranker": True},
        {"backend": "cosmos", "semantic_ranker": True},
        {"backend": "s3_vectors"},
        {"backend": "s3_vectors", "embeddings": "bedrock", "semantic_ranker": True},
    ],
)
def test_incoherent_compositions_fail_at_startup(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        config(**values)


def test_pgvector_with_hashing_is_composed_but_free() -> None:
    local = config(backend="pgvector")
    managed = config(backend="pgvector", embeddings="bedrock")
    assert local.composed and not local.uses_cloud
    assert managed.composed and managed.uses_cloud


@pytest.mark.parametrize(
    ("embeddings", "encoder"),
    [("hashing", "HashingEmbedding"), ("bedrock", "BedrockTitanEmbedding")],
)
async def test_pgvector_composition_builds_without_network(embeddings: str, encoder: str) -> None:
    runtime = await build_runtime(
        config(backend="pgvector", embeddings=embeddings, index_name="knowledge"),
        cloud_settings(),
    )
    try:
        backend = runtime.service._backend
        assert isinstance(backend, PgRetrieval)
        assert type(backend._embeddings).__name__ == encoder
        assert runtime.components == {"backend": f"pgvector:{embeddings}:hnsw"}
        assert (runtime.source, runtime.cloud_calls) == ("pgvector", embeddings != "hashing")
    finally:
        await runtime.aclose()


@pytest.mark.parametrize(
    ("cosmos", "component", "full_text"),
    [
        ({"endpoint": "http://127.0.0.1:8081/", "emulator": True}, "emulator", False),
        ({"endpoint": "https://genaipocs.documents.azure.com:443/"}, "account", True),
    ],
)
async def test_cosmos_composition_builds_without_network(
    cosmos: dict[str, Any], component: str, full_text: bool
) -> None:
    runtime = await build_runtime(config(backend="cosmos"), cloud_settings(cosmos=cosmos))
    try:
        backend = runtime.service._backend
        assert isinstance(backend, CosmosRetrieval)
        # El emulador no tiene full-text: léxico e híbrida fallan de forma explícita.
        assert backend._full_text is full_text
        assert runtime.components == {"backend": f"cosmos:hashing:{component}"}
        assert (runtime.source, runtime.cloud_calls) == ("cosmos", False)
    finally:
        await runtime.aclose()


async def test_cosmos_composition_needs_an_endpoint() -> None:
    with pytest.raises(ValueError, match="COSMOS__ENDPOINT"):
        await build_runtime(config(backend="cosmos"), cloud_settings())


async def test_full_cloud_composition_builds_without_network() -> None:
    parts = await build_cloud_parts(
        config(
            backend="azure_search",
            embeddings="azure",
            semantic_ranker=True,
            reranker="bedrock",
            llm="gateway",
            managed="bedrock_kb",
        ),
        cloud_settings(),
    )
    try:
        assert isinstance(parts.backend, AzureSearchRetrieval)
        assert isinstance(parts.reranker, BedrockReranker)
        assert isinstance(parts.managed, BedrockKnowledgeBase)
        assert parts.llm is not None
        assert parts.components == {
            "backend": "azure_search:azure+semantic-ranker",
            "reranker": "bedrock-rerank",
            "llm": "gateway:native:azure",
            "managed": "bedrock_kb",
        }
    finally:
        await parts.aclose()


@pytest.fixture
def anonymous_gcp(monkeypatch: pytest.MonkeyPatch) -> None:
    """Los clientes gRPC de GCP resuelven ADC al construirse: en la CI no hay credenciales."""
    from google.auth.credentials import AnonymousCredentials

    from genaipocs_core.adapters import gcp_auth

    # `google.auth` no anota el constructor.
    anonymous = AnonymousCredentials()  # type: ignore[no-untyped-call]
    monkeypatch.setattr(gcp_auth, "gcp_credentials", lambda _: anonymous)


@pytest.mark.usefixtures("anonymous_gcp")
@pytest.mark.parametrize("semantic", [False, True])
async def test_gcp_composition_builds_without_network(semantic: bool) -> None:
    """4.G1: Agent Retrieval + embeddings de Gemini + Ranking API, sin llamar a la red."""
    settings = cloud_settings(gcp={"project": "genaipocs-dev"})
    parts = await build_cloud_parts(
        config(
            backend="gcp_vector_search", embeddings="gcp", semantic_ranker=semantic, reranker="gcp"
        ),
        settings,
    )
    try:
        assert isinstance(parts.backend, AgentRetrievalSearch)
        assert isinstance(parts.reranker, VertexRankingReranker)
        ranker = "+vertex-ranker" if semantic else ""
        assert parts.components == {
            "backend": f"gcp_vector_search:gcp{ranker}",
            "reranker": "gcp-ranking:semantic-ranker-default-004",
        }
        assert len(parts.closers) == 2
    finally:
        await parts.aclose()


@pytest.mark.usefixtures("anonymous_gcp")
@pytest.mark.parametrize(
    "values",
    [{"backend": "gcp_vector_search", "embeddings": "gcp"}, {"reranker": "gcp"}],
)
async def test_gcp_without_project_fails_fast(values: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="GCP__PROJECT"):
        await build_cloud_parts(config(**values), cloud_settings())


RAG_ENGINE = {
    "bucket": "genaipocs-dev-rag-docs",
    "public_corpus": "projects/p/locations/europe-west4/ragCorpora/1",
    "internal_corpus": "projects/p/locations/europe-west4/ragCorpora/2",
}


@pytest.mark.usefixtures("anonymous_gcp")
@pytest.mark.parametrize("model", ["", "gemini-3.5-flash-lite"])
async def test_rag_engine_composition(model: str) -> None:
    """4.G2: sin modelo de generación, solo `retrieve` (como Bedrock KB sin model ARN)."""
    settings = cloud_settings(
        gcp={"project": "genaipocs-dev"},
        gcp_rag_engine=RAG_ENGINE | {"generation_model": model},
    )
    parts = await build_cloud_parts(config(managed="rag_engine"), settings)
    try:
        assert isinstance(parts.managed, RagEngineKnowledge)
        assert parts.components == {"managed": f"rag_engine:{model}" if model else "rag_engine"}
        if not model:
            with pytest.raises(Exception, match="GENERATION_MODEL"):
                await parts.managed.answer("refund", top_k=5, filters={}, scope=AccessScope())
    finally:
        await parts.aclose()


@pytest.mark.usefixtures("anonymous_gcp")
@pytest.mark.parametrize(
    ("overrides", "variable"),
    [
        ({"gcp_rag_engine": RAG_ENGINE}, "GCP__PROJECT"),
        ({"gcp": {"project": "p"}, "gcp_rag_engine": RAG_ENGINE | {"bucket": ""}}, "BUCKET"),
        (
            {"gcp": {"project": "p"}, "gcp_rag_engine": RAG_ENGINE | {"internal_corpus": ""}},
            "INTERNAL_CORPUS",
        ),
    ],
)
async def test_rag_engine_without_configuration_fails_fast(
    overrides: dict[str, Any], variable: str
) -> None:
    with pytest.raises(ValueError, match=variable):
        await build_cloud_parts(config(managed="rag_engine"), cloud_settings(**overrides))


@pytest.mark.usefixtures("anonymous_gcp")
@pytest.mark.parametrize(
    "bucket", [{"gcp_rag_engine": RAG_ENGINE}, {"gcp_agent_search": {"bucket": "b"}}]
)
async def test_agent_search_composition(bucket: dict[str, Any]) -> None:
    """4.G3: el bucket es el suyo o, si no se fija, el de RAG Engine (mismo bucket del carril A)."""
    settings = cloud_settings(gcp={"project": "genaipocs-dev"}, **bucket)
    parts = await build_cloud_parts(config(managed="agent_search"), settings)
    try:
        assert isinstance(parts.managed, AgentSearchKnowledge)
        assert parts.components == {"managed": "agent_search:stable"}
        assert len(parts.closers) == 2
    finally:
        await parts.aclose()


@pytest.mark.usefixtures("anonymous_gcp")
@pytest.mark.parametrize(
    ("overrides", "variable"),
    [
        ({"gcp_agent_search": {"bucket": "b"}}, "GCP__PROJECT"),
        ({"gcp": {"project": "p"}}, "BUCKET"),
    ],
)
async def test_agent_search_without_configuration_fails_fast(
    overrides: dict[str, Any], variable: str
) -> None:
    with pytest.raises(ValueError, match=variable):
        await build_cloud_parts(config(managed="agent_search"), cloud_settings(**overrides))


@pytest.mark.parametrize("project_endpoint", ["", "https://h.services.ai.azure.com/api/projects/p"])
async def test_foundry_iq_composition(project_endpoint: str) -> None:
    settings = cloud_settings(foundry_iq={"project_endpoint": project_endpoint})
    parts = await build_cloud_parts(config(managed="foundry_iq"), settings)
    try:
        assert isinstance(parts.managed, FoundryIQKnowledge)
        assert parts.components == {"managed": "foundry_iq"}
        if not project_endpoint:
            with pytest.raises(Exception, match="Agent Service"):
                await parts.managed.answer("refund", top_k=5, filters={}, scope=AccessScope())
    finally:
        await parts.aclose()


@pytest.mark.parametrize(
    ("values", "overrides", "variable"),
    [
        ({"backend": "azure_search", "embeddings": "azure"}, {"azure_search": {}}, "AZURE_SEARCH"),
        ({"reranker": "bedrock"}, {"bedrock": {"rerank_model_arn": ""}}, "RERANK_MODEL_ARN"),
        ({"managed": "bedrock_kb"}, {"bedrock_kb": {}}, "KNOWLEDGE_BASE_ID"),
        ({"managed": "foundry_iq"}, {"azure_search": {}}, "AZURE_SEARCH"),
    ],
)
async def test_missing_configuration_fails_fast(
    values: dict[str, Any], overrides: dict[str, Any], variable: str
) -> None:
    with pytest.raises(ValueError, match=variable):
        await build_cloud_parts(config(**values), cloud_settings(**overrides))


async def test_partial_composition_is_closed_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[bool] = []

    async def record_close(self: CloudParts) -> None:
        closed.append(bool(self.closers))

    monkeypatch.setattr(cloud.CloudParts, "aclose", record_close)
    with pytest.raises(ValueError, match="RERANK_MODEL_ARN"):
        await build_cloud_parts(
            config(backend="azure_search", embeddings="azure", reranker="bedrock"),
            cloud_settings(bedrock={"rerank_model_arn": ""}),
        )
    assert closed == [True]


def corpus(tmp_path: Path) -> Path:
    source = tmp_path / "documents.jsonl"
    document = {
        "id": "policy",
        "title": "Refunds",
        "doc_type": "policy",
        "language": "en",
        "content": "Refund within 48 hours.",
        "metadata": {},
    }
    source.write_text(json.dumps(document) + "\n", encoding="utf-8")
    return source


async def test_local_runtime_has_no_cloud_parts(tmp_path: Path) -> None:
    runtime = await build_runtime(config(documents_path=corpus(tmp_path)), cloud_settings())
    assert runtime.managed is None and runtime.components == {} and runtime.close is None
    await runtime.aclose()


async def test_local_corpus_with_cloud_reranker_keeps_local_backend(tmp_path: Path) -> None:
    runtime = await build_runtime(
        config(documents_path=corpus(tmp_path), reranker="bedrock"), cloud_settings()
    )
    try:
        assert runtime.documents == 1 and runtime.source == "synthetic"
        assert runtime.components == {"reranker": "bedrock-rerank"}
    finally:
        await runtime.aclose()


class ManagedDouble:
    def __init__(self) -> None:
        self.scopes: list[AccessScope] = []
        self.reference = ManagedReference("policy::0000", "policy", "Policy", "Refund.", "uri")

    async def retrieve(
        self,
        query: str,
        *,
        top_k: int,
        filters: Mapping[str, MetadataValue],
        scope: AccessScope,
        mode: ManagedSearchMode = "SEMANTIC",
    ) -> list[ManagedReference]:
        self.scopes.append(scope)
        return [self.reference]

    async def answer(
        self,
        query: str,
        *,
        top_k: int,
        filters: Mapping[str, MetadataValue],
        scope: AccessScope,
        mode: ManagedSearchMode = "SEMANTIC",
    ) -> ManagedRagResponse:
        self.scopes.append(scope)
        citation = ManagedCitation("You can get a refund.", 0, 21, (self.reference,))
        return ManagedRagResponse("You can get a refund.", (citation,), False)


async def managed_client(managed: ManagedDouble | None) -> AsyncClient:
    embeddings = HashingEmbedding(16)
    service = RetrievalService(LocalRetrieval([], embeddings=embeddings))
    app = create_app(service, config(), managed=managed)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_managed_routes_use_public_scope_only() -> None:
    managed = ManagedDouble()
    async with await managed_client(managed) as client:
        retrieved = await client.post("/managed/retrieve", json={"query": "refund"})
        answered = await client.post("/managed/answer", json={"query": "refund"})
        rejected = await client.post("/managed/answer", json={"query": "x", "scope": "internal"})
    assert retrieved.status_code == 200 and retrieved.json()[0]["source_id"] == "policy::0000"
    body = answered.json()
    assert body["citations"][0]["references"][0]["uri"] == "uri" and not body["abstained"]
    assert rejected.status_code == 422
    assert managed.scopes == [AccessScope(), AccessScope()]


async def test_managed_routes_are_unavailable_by_default() -> None:
    async with await managed_client(None) as client:
        for route in ("/managed/retrieve", "/managed/answer"):
            assert (await client.post(route, json={"query": "refund"})).status_code == 503
        health = (await client.get("/health")).json()
    assert health["cloud_calls"] is False and health["managed"] == "none"


@pytest.mark.usefixtures("anonymous_gcp")
async def test_firestore_composition_builds_without_network() -> None:
    """15.3: Firestore + embeddings de Gemini, sin llamar a la red; solo modo vector."""
    from genaipocs_core.adapters.gcp_firestore import FirestoreRetrieval

    retrieval_config = config(backend="gcp_firestore", embeddings="gcp")
    assert retrieval_config.uses_cloud
    parts = await build_cloud_parts(retrieval_config, cloud_settings(gcp={"project": "p"}))
    try:
        assert isinstance(parts.backend, FirestoreRetrieval)
        assert parts.components["backend"] == "gcp_firestore:gcp"
    finally:
        await parts.aclose()


@pytest.mark.usefixtures("anonymous_gcp")
async def test_firestore_without_project_fails_fast() -> None:
    with pytest.raises(ValueError, match="GCP__PROJECT"):
        await build_cloud_parts(config(backend="gcp_firestore", embeddings="gcp"), cloud_settings())


async def test_s3_vectors_composition_builds_without_network() -> None:
    """13.4: S3 Vectors + Titan (carril B de AWS), sin llamar a la red; solo modo vector."""
    from genaipocs_core.adapters.s3_vectors import S3VectorsRetrieval

    retrieval_config = config(backend="s3_vectors", embeddings="bedrock")
    assert retrieval_config.uses_cloud
    parts = await build_cloud_parts(retrieval_config, cloud_settings())
    try:
        assert isinstance(parts.backend, S3VectorsRetrieval)
        assert parts.components["backend"] == "s3_vectors:bedrock"
    finally:
        await parts.aclose()


# Cada backend declara cómo busca la tool del agente: uno nuevo obliga a decidirlo aquí.
AGENT_STRATEGIES = {
    "local": "hybrid",
    "pgvector": "hybrid",
    "cosmos": "hybrid",
    "azure_search": "hybrid",
    "gcp_vector_search": "hybrid",
    "gcp_firestore": "vector",
    "s3_vectors": "vector",
}


def test_every_backend_declares_the_strategy_of_the_agent_tool() -> None:
    backends = get_args(RetrievalSettings.model_fields["backend"].annotation)

    assert set(backends) == set(AGENT_STRATEGIES)
    for backend in backends:
        config = RetrievalSettings(
            _env_file=None, backend=backend, embeddings="hashing" if backend == "local" else "gcp"
        )
        assert config.agent_strategy == AGENT_STRATEGIES[backend], backend
