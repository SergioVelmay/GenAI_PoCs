"""Configuracion del servicio: por defecto todo local; la nube solo se activa de forma explicita."""

from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from genaipocs_core.ports.retrieval import RetrievalStrategy

# Buscadores de nube del carril B; `pgvector` puede ser local (Docker) o gestionado.
CLOUD_SEARCH = frozenset({"azure_search", "gcp_vector_search", "gcp_firestore", "s3_vectors"})
# Sin búsqueda de texto: rechazan BM25 y la híbrida.
VECTOR_ONLY = frozenset({"gcp_firestore", "s3_vectors"})
# Búsqueda dentro de la base de datos operacional (4.P): local (Docker, emulador) o gestionada.
DATABASES = frozenset({"pgvector", "cosmos"})


class RetrievalSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RETRIEVAL__",
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )
    engine: Literal["native", "llamaindex"] = "native"
    merge_ratio: float = Field(default=0.5, gt=0, lt=1)
    source: Literal["synthetic", "postgres"] = "synthetic"
    documents_path: Path = Path("data/synthetic/knowledge/documents.jsonl")
    max_documents: int = Field(default=500, ge=1, le=100_000)
    index_name: str = "knowledge"
    chunk_max_words: int = Field(default=80, ge=10, le=1000)
    chunk_overlap_words: int = Field(default=15, ge=0)
    # Composicion cloud (carril B/A). Cada opcion distinta del valor por defecto tiene coste,
    # salvo `pgvector` con hashing (busca en vivo en el PostgreSQL de Docker, 4.P1) y `cosmos`
    # con hashing contra su emulador (4.P4).
    # `gcp_firestore` (15.3): Firestore con índice vectorial, solo modo vector.
    # `s3_vectors` (13.4): índice del carril B de AWS, solo modo vector y ACL en el filtro.
    backend: Literal[
        "local",
        "pgvector",
        "cosmos",
        "azure_search",
        "gcp_vector_search",
        "gcp_firestore",
        "s3_vectors",
    ] = "local"
    embeddings: Literal["hashing", "azure", "bedrock", "gcp"] = "hashing"
    # Ranker integrado en el backend: Semantic Ranker (AI Search) o VertexRanker (Agent Retrieval).
    semantic_ranker: bool = False
    reranker: Literal["token-coverage", "bedrock", "gcp"] = "token-coverage"
    llm: Literal["none", "gateway"] = "none"
    managed: Literal["none", "bedrock_kb", "foundry_iq", "rag_engine", "agent_search"] = "none"

    @model_validator(mode="after")
    def validate_composition(self) -> Self:
        if self.backend == "local" and (self.embeddings != "hashing" or self.semantic_ranker):
            raise ValueError("El backend local solo usa hashing y no tiene ranker integrado")
        if self.backend in DATABASES and self.semantic_ranker:
            raise ValueError("La base de datos no tiene ranker integrado: usa RETRIEVAL__RERANKER")
        if self.backend == "gcp_firestore" and self.semantic_ranker:
            raise ValueError("Firestore no tiene ranker integrado: usa RETRIEVAL__RERANKER")
        if self.backend == "s3_vectors" and self.semantic_ranker:
            raise ValueError("S3 Vectors no tiene ranker integrado: usa RETRIEVAL__RERANKER")
        if self.backend in CLOUD_SEARCH and self.embeddings == "hashing":
            raise ValueError("El backend cloud necesita el mismo encoder cloud que la ingesta")
        return self

    @property
    def uses_cloud(self) -> bool:
        """Alguna pieza llama a un servicio de nube (con coste)."""
        return (
            self.backend in CLOUD_SEARCH
            or self.embeddings != "hashing"
            or self.reranker != "token-coverage"
            or self.llm != "none"
            or self.managed != "none"
        )

    @property
    def agent_strategy(self) -> RetrievalStrategy:
        """Estrategia de la tool `search_knowledge`: la híbrida, salvo si el backend solo tiene
        vector. Sale del backend y no de una variable: así no se pueden contradecir."""
        return "vector" if self.backend in VECTOR_ONLY else "hybrid"

    @property
    def composed(self) -> bool:
        """El backend no es el corpus en memoria: hay piezas que construir y cerrar."""
        return self.uses_cloud or self.backend in DATABASES
