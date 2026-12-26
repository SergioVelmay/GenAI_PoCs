"""Amazon S3 Vectors como `VectorStorePort` (carril B: SDK nativo boto3).

Elegido en lugar de OpenSearch Serverless por coste: se paga por almacenamiento y consulta,
sin capacidad mínima reservada (OpenSearch Serverless cobra OCUs por hora aunque no se use).

A tener en cuenta:
- El bucket y el índice (dimensión, métrica y claves no filtrables) los crea Terraform.
- Metadatos filtrables: máx. 2 KB por vector. El texto del chunk va como metadato
  NO filtrable (`text`), declarado al crear el índice.
- Filtros estilo MongoDB (`$eq`, `$and`...). Los índices ENHANCED filtran antes de buscar.
- La API devuelve distancia (coseno): score = 1 - distancia.
- `S3VectorsRetrieval` (13.4) es el `RetrievalPort` del servicio de retrieval: solo modo vector
  (S3 Vectors no tiene búsqueda de texto) y la ACL va en el filtro de la consulta (`$in`), no
  después en Python: un chunk restringido nunca sale del servicio.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Self

from genaipocs_core.application.retrieval import FILTER_KEYS, RetrievalUnavailableError
from genaipocs_core.config import S3VectorsSettings
from genaipocs_core.domain.retrieval import AccessScope
from genaipocs_core.ports import EmbeddingPort, MetadataValue, SearchResult, VectorRecord
from genaipocs_core.ports.retrieval import SearchMode

if TYPE_CHECKING:
    from mypy_boto3_s3vectors import S3VectorsClient
    from mypy_boto3_s3vectors.type_defs import PutInputVectorTypeDef

TEXT_KEY = "text"
BATCH = 500  # Máximo de vectores por PutVectors / DeleteVectors.
MAX_TOP_K = 100  # Máximo de `topK` en QueryVectors (como el puerto en Cosmos DB y Firestore).


def s3_filter(filters: Mapping[str, MetadataValue]) -> dict[str, Any]:
    clauses: list[dict[str, Any]] = [{key: {"$eq": value}} for key, value in filters.items()]
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


class S3VectorStore:
    def __init__(self, client: S3VectorsClient, *, bucket: str, index: str) -> None:
        self._client = client
        self._bucket = bucket
        self._index = index

    @classmethod
    def from_settings(cls, settings: S3VectorsSettings) -> Self:
        import boto3

        session = boto3.Session(profile_name=settings.profile or None, region_name=settings.region)
        return cls(
            session.client("s3vectors"), bucket=settings.bucket_name, index=settings.index_name
        )

    async def upsert(self, records: Sequence[VectorRecord]) -> None:
        vectors: list[PutInputVectorTypeDef] = [
            {
                "key": r.id,
                "data": {"float32": [float(v) for v in r.embedding]},
                "metadata": {**r.metadata, TEXT_KEY: r.text},
            }
            for r in records
        ]
        for start in range(0, len(vectors), BATCH):
            # PutVectors sobrescribe por clave: es un upsert idempotente.
            await asyncio.to_thread(
                self._client.put_vectors,
                vectorBucketName=self._bucket,
                indexName=self._index,
                vectors=vectors[start : start + BATCH],
            )

    async def search(
        self,
        query_embedding: Sequence[float],
        *,
        top_k: int = 5,
        filters: Mapping[str, MetadataValue] | None = None,
    ) -> list[SearchResult]:
        request: dict[str, Any] = {
            "vectorBucketName": self._bucket,
            "indexName": self._index,
            "queryVector": {"float32": [float(v) for v in query_embedding]},
            "topK": top_k,
            "returnMetadata": True,
            "returnDistance": True,
        }
        if filters:
            request["filter"] = s3_filter(filters)
        response = await asyncio.to_thread(lambda: self._client.query_vectors(**request))
        results = []
        for vector in response["vectors"]:
            metadata = dict(vector.get("metadata", {}))
            text = str(metadata.pop(TEXT_KEY, ""))
            results.append(
                SearchResult(
                    VectorRecord(id=vector["key"], text=text, embedding=[], metadata=metadata),
                    score=1.0 - float(vector.get("distance", 1.0)),
                )
            )
        return results

    async def delete(self, ids: Sequence[str]) -> None:
        keys = list(ids)
        for start in range(0, len(keys), BATCH):
            await asyncio.to_thread(
                self._client.delete_vectors,
                vectorBucketName=self._bucket,
                indexName=self._index,
                keys=keys[start : start + BATCH],
            )


def scoped_filter(filters: Mapping[str, MetadataValue], scope: AccessScope) -> dict[str, Any]:
    """Los filtros del usuario más la ACL del servidor, en el filtro de QueryVectors."""
    acl = {"acl": {"$in": sorted(set(scope.allowed_acls))}}
    clauses = [*([s3_filter(filters)] if filters else []), acl]
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


def _to_result(vector: Mapping[str, Any]) -> SearchResult:
    metadata = dict(vector.get("metadata", {}))
    text = str(metadata.pop(TEXT_KEY, ""))
    return SearchResult(
        VectorRecord(id=vector["key"], text=text, embedding=[], metadata=metadata),
        score=1.0 - float(vector.get("distance", 1.0)),
    )


class S3VectorsRetrieval:
    """`RetrievalPort` sobre el índice del carril B (13.4): búsqueda vectorial con ACL en S3."""

    def __init__(
        self, client: S3VectorsClient, *, bucket: str, index: str, embeddings: EmbeddingPort
    ) -> None:
        self._client = client
        self._bucket = bucket
        self._index = index
        self._embeddings = embeddings

    @classmethod
    def from_settings(cls, settings: S3VectorsSettings, embeddings: EmbeddingPort) -> Self:
        import boto3

        session = boto3.Session(profile_name=settings.profile or None, region_name=settings.region)
        return cls(
            session.client("s3vectors"),
            bucket=settings.bucket_name,
            index=settings.index_name,
            embeddings=embeddings,
        )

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
            raise RetrievalUnavailableError("S3 Vectors no tiene búsqueda de texto: solo vector")
        if not query.strip() or not 1 <= top_k <= MAX_TOP_K:
            raise ValueError("Consulta o top_k invalido")
        if filters.keys() - FILTER_KEYS:
            raise ValueError("Filtros no permitidos: la ACL pertenece al servidor")
        if not scope.allowed_acls:
            return []
        vector = await self._embeddings.embed_query(query)
        if len(vector) != self._embeddings.dimensions:
            raise ValueError("Dimensiones de consulta incompatibles")
        request: dict[str, Any] = {
            "vectorBucketName": self._bucket,
            "indexName": self._index,
            "queryVector": {"float32": [float(v) for v in vector]},
            "topK": top_k,
            "filter": scoped_filter(filters, scope),
            "returnMetadata": True,
            "returnDistance": True,
        }
        response = await asyncio.to_thread(lambda: self._client.query_vectors(**request))
        return [_to_result(v) for v in response["vectors"]]

    async def get(self, record_id: str, *, scope: AccessScope) -> VectorRecord | None:
        """Un chunk por su clave. Sin padres: S3 Vectors no lista por metadato sin vector."""
        if not scope.allowed_acls:
            return None
        response = await asyncio.to_thread(
            lambda: self._client.get_vectors(
                vectorBucketName=self._bucket,
                indexName=self._index,
                keys=[record_id],
                returnMetadata=True,
            )
        )
        for vector in response["vectors"]:
            record = _to_result(vector).record
            if scope.permits(record.metadata):
                return record
        return None
