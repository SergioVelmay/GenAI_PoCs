"""Firestore como base vectorial sin coste (fase 15.3): `VectorStorePort` y `RetrievalPort`.

La base `(default)` de Firestore tiene capa gratuita diaria (1 GiB, 50 000 lecturas, 20 000
escrituras) y búsqueda KNN con `findNearest` sobre un índice vectorial *flat* (exacto). Para el
corpus de la PoC (~130 chunks) es la base vectorial de la capa base de GCP, sin coste en reposo:
Agent Retrieval, Vector Search y RAG Engine quedan en la capa efímera.

    AI Search            S3 Vectors              Firestore
    índice               bucket + índice         colección + índice vectorial compuesto
    documento            vector (+ metadatos)    documento (texto, metadatos, vector)
    filtro OData         filtro `$eq`/`$and`     `where` + `findNearest`, con índice por filtro

Lo que el adaptador absorbe:

- **REST con `httpx`**, sin `google-cloud-firestore` (no está en `uv.lock`): `documents:commit`
  para escribir y borrar (500 escrituras por petición) y `runQuery` con `findNearest`.
- **Un índice para todas las combinaciones de filtros.** `findNearest` con `where` exige un índice
  vectorial compuesto con los campos del filtro, y los filtros admiten cualquier subconjunto de
  `FILTER_KEYS` (64 combinaciones). Cada documento guarda en `facets` una clave por subconjunto de
  sus valores filtrables (siempre con su `acl`) y la consulta pide una sola con `array-contains`:
  un único índice (`facets` + `embedding`) en `firestore.tf`.
- **IDs**: hash determinista del id del chunk (los ids admiten casi todo, pero no `/`); el id
  original viaja en `chunk_id`.
- **Tipos**: los metadatos van en un mapa (`metadata`) con sus tipos de Firestore, sin JSON aparte.
- **Distancia coseno** (0 = idéntico, 2 = opuesto): score = 1 - distancia, como Agent Retrieval.
- **Solo vector**: la edición Standard no tiene búsqueda de texto. BM25, híbrida y auto-merging
  dan `RetrievalUnavailableError` (503), como el emulador de Cosmos DB.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from itertools import combinations
from typing import Any, Self

import httpx

from genaipocs_core.application.retrieval import FILTER_KEYS, RetrievalUnavailableError
from genaipocs_core.config import GcpFirestoreSettings, GcpSettings
from genaipocs_core.domain.retrieval import AccessScope
from genaipocs_core.ports.retrieval import SearchMode
from genaipocs_core.ports.vector_store import (
    EmbeddingPort,
    MetadataValue,
    SearchResult,
    VectorRecord,
)

API = "https://firestore.googleapis.com/v1"
VECTOR_FIELD = "embedding"
FACETS_FIELD = "facets"
DISTANCE_FIELD = "_distance"
# Campos que devuelve la búsqueda: el vector no (ahorra ~8 KB por resultado).
RESULT_FIELDS = ("chunk_id", "text", "metadata", DISTANCE_FIELD)
BATCH = 500  # Escrituras por `documents:commit`.
MAX_TOP_K = 100  # Firestore admite 1000; el puerto, como Cosmos DB, 100.
PARENT_SUFFIX = "::parent"
# Claves que entran en `facets`: los filtros de la API y la ACL, que va siempre.
FACET_KEYS = (*sorted(FILTER_KEYS), "acl")

type TokenSource = Callable[[], Awaitable[str]]


class FirestoreError(RetrievalUnavailableError):
    """Respuesta de error de la REST (salvo 404): 503 en el retrieval, reintento en el indexer."""


def doc_id(chunk_id: str) -> str:
    """Id determinista: 'c' + 32 hex (128 bits) del SHA-256 del id del chunk."""
    return "c" + hashlib.sha256(chunk_id.encode()).hexdigest()[:32]


def facet(pairs: Mapping[str, MetadataValue]) -> str:
    """Clave canónica de un filtro: pares ordenados en JSON (sin ambigüedad con `=` o `&`)."""
    return json.dumps(sorted((key, str(value)) for key, value in pairs.items()), ensure_ascii=False)


def facets(metadata: Mapping[str, MetadataValue]) -> list[str]:
    """Una clave por subconjunto de los valores filtrables del chunk, siempre con su ACL.

    Sin `acl` no hay claves: el chunk no aparece en ninguna búsqueda (los adaptadores cloud
    deniegan lo que no está clasificado).
    """
    if "acl" not in metadata:
        return []
    present = [key for key in sorted(FILTER_KEYS) if key in metadata]
    keys: list[str] = []
    for size in range(len(present) + 1):
        for subset in combinations(present, size):
            keys.append(facet({key: metadata[key] for key in (*subset, "acl")}))
    return keys


# ---------- Valores de la REST de Firestore ----------


def to_value(value: object) -> dict[str, Any]:
    if isinstance(value, bool):  # Antes que int: bool es un int en Python.
        return {"booleanValue": value}
    if isinstance(value, int):
        return {"integerValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    if isinstance(value, str):
        return {"stringValue": value}
    if isinstance(value, Mapping):
        return {"mapValue": {"fields": {str(k): to_value(v) for k, v in value.items()}}}
    if isinstance(value, list | tuple):
        return {"arrayValue": {"values": [to_value(v) for v in value]}}
    raise TypeError(f"Tipo no admitido en Firestore: {type(value).__name__}")


def vector_value(vector: Sequence[float]) -> dict[str, Any]:
    """Un vector es un mapa con `__type__ = __vector__` y los números en `value`."""
    return {
        "mapValue": {
            "fields": {
                "__type__": {"stringValue": "__vector__"},
                "value": {"arrayValue": {"values": [{"doubleValue": float(v)} for v in vector]}},
            }
        }
    }


def from_value(value: Mapping[str, Any]) -> Any:
    if "stringValue" in value:
        return value["stringValue"]
    if "booleanValue" in value:
        return bool(value["booleanValue"])
    if "integerValue" in value:
        return int(value["integerValue"])
    if "doubleValue" in value:
        return float(value["doubleValue"])
    if "mapValue" in value:
        fields = value["mapValue"].get("fields", {})
        return {key: from_value(item) for key, item in fields.items()}
    if "arrayValue" in value:
        return [from_value(item) for item in value["arrayValue"].get("values", [])]
    if "nullValue" in value:
        return None
    raise ValueError(f"Valor de Firestore no admitido: {sorted(value)}")


def to_fields(record: VectorRecord) -> dict[str, Any]:
    return {
        "chunk_id": to_value(record.id),
        "text": to_value(record.text),
        "metadata": to_value(dict(record.metadata)),
        FACETS_FIELD: to_value(facets(record.metadata)),
        VECTOR_FIELD: vector_value(record.embedding),
    }


def to_record(fields: Mapping[str, Any]) -> VectorRecord:
    metadata = from_value(fields["metadata"]) if "metadata" in fields else {}
    return VectorRecord(
        id=str(from_value(fields.get("chunk_id", {"stringValue": ""}))),
        text=str(from_value(fields.get("text", {"stringValue": ""}))),
        embedding=[],
        metadata=dict(metadata),
    )


def nearest_query(
    collection: str, vector: Sequence[float], *, top_k: int, facet_key: str | None
) -> dict[str, Any]:
    """`runQuery` con `findNearest` (coseno) y, si hay filtro, `facets array-contains`."""
    query: dict[str, Any] = {
        "from": [{"collectionId": collection}],
        "select": {"fields": [{"fieldPath": field} for field in RESULT_FIELDS]},
        "findNearest": {
            "vectorField": {"fieldPath": VECTOR_FIELD},
            "queryVector": vector_value(vector),
            "distanceMeasure": "COSINE",
            "limit": top_k,
            "distanceResultField": DISTANCE_FIELD,
        },
    }
    if facet_key is not None:
        query["where"] = {
            "fieldFilter": {
                "field": {"fieldPath": FACETS_FIELD},
                "op": "ARRAY_CONTAINS",
                "value": {"stringValue": facet_key},
            }
        }
    return {"structuredQuery": query}


# ---------- Cliente ----------


def google_token(gcp: GcpSettings) -> tuple[TokenSource, str | None]:
    """Token de ADC (o de la cuenta suplantada) y el proyecto de cuota del usuario, si lo hay."""
    import google.auth
    from google.auth.transport.requests import Request

    from genaipocs_core.adapters.gcp_auth import CLOUD_PLATFORM_SCOPE, gcp_credentials

    credentials = gcp_credentials(gcp)
    if credentials is None:
        credentials, _ = google.auth.default(scopes=[CLOUD_PLATFORM_SCOPE])
    lock = asyncio.Lock()

    async def token() -> str:
        async with lock:
            if not credentials.valid:
                await asyncio.to_thread(credentials.refresh, Request())
            return str(credentials.token)

    quota = getattr(credentials, "quota_project_id", None)
    return token, quota if isinstance(quota, str) and quota else None


class FirestoreClient:
    """Lo mínimo de la REST de Firestore: commit, runQuery y get, con el token en cada petición."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        token: TokenSource,
        *,
        project: str,
        database: str = "(default)",
        quota_project: str | None = None,
    ) -> None:
        self._http = http
        self._token = token
        self._quota_project = quota_project
        self.root = f"projects/{project}/databases/{database}/documents"

    @classmethod
    def from_settings(cls, settings: GcpFirestoreSettings, gcp: GcpSettings) -> Self:
        if not gcp.project:
            raise ValueError("Firestore necesita GCP__PROJECT")
        token, quota = google_token(gcp)
        http = httpx.AsyncClient(base_url=API, timeout=30.0)
        return cls(
            http, token, project=gcp.project, database=settings.database, quota_project=quota
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    def name(self, collection: str, document: str) -> str:
        return f"{self.root}/{collection}/{document}"

    async def _request(self, method: str, path: str, body: object | None = None) -> httpx.Response:
        headers = {"Authorization": f"Bearer {await self._token()}"}
        if self._quota_project:
            headers["x-goog-user-project"] = self._quota_project
        response = await self._http.request(method, f"/{path}", json=body, headers=headers)
        if response.status_code >= 400 and response.status_code != 404:
            raise FirestoreError(
                f"Firestore {method} {response.status_code}: {response.text[:300]}"
            )
        return response

    async def commit(self, writes: Sequence[Mapping[str, Any]]) -> None:
        for start in range(0, len(writes), BATCH):
            await self._request(
                "POST", f"{self.root}:commit", {"writes": list(writes[start : start + BATCH])}
            )

    async def run_query(self, body: Mapping[str, Any]) -> list[dict[str, Any]]:
        response = await self._request("POST", f"{self.root}:runQuery", body)
        # Una entrada por documento; la primera puede traer solo `readTime`.
        return [item["document"] for item in response.json() if "document" in item]

    async def get(self, collection: str, document: str) -> dict[str, Any] | None:
        response = await self._request("GET", self.name(collection, document))
        return None if response.status_code == 404 else dict(response.json())


def _results(
    documents: Iterable[Mapping[str, Any]],
    *,
    filters: Mapping[str, MetadataValue],
    scope: AccessScope | None,
) -> list[SearchResult]:
    results: list[SearchResult] = []
    for document in documents:
        fields = document.get("fields", {})
        record = to_record(fields)
        if (scope is not None and not scope.permits(record.metadata)) or any(
            str(record.metadata.get(key)) != str(value) for key, value in filters.items()
        ):
            raise ValueError("Firestore devolvio una fuente fuera del filtro pedido")
        if DISTANCE_FIELD not in fields:
            raise ValueError("Firestore no devolvio la distancia")
        score = 1.0 - float(from_value(fields[DISTANCE_FIELD]))
        if not math.isfinite(score):
            raise ValueError("Firestore devolvio una distancia no finita")
        results.append(SearchResult(record, score))
    return results


class FirestoreVectorStore:
    """`VectorStorePort` del indexer (carril B): upsert, búsqueda y borrado idempotentes."""

    def __init__(self, client: FirestoreClient, *, collection: str) -> None:
        self._client = client
        self._collection = collection

    @classmethod
    def from_settings(cls, settings: GcpFirestoreSettings, gcp: GcpSettings) -> Self:
        return cls(FirestoreClient.from_settings(settings, gcp), collection=settings.collection)

    async def close(self) -> None:
        await self._client.aclose()

    async def upsert(self, records: Sequence[VectorRecord]) -> None:
        # `update` sin máscara reemplaza el documento entero: es un upsert idempotente.
        await self._client.commit(
            [
                {
                    "update": {
                        "name": self._client.name(self._collection, doc_id(r.id)),
                        "fields": to_fields(r),
                    }
                }
                for r in records
            ]
        )

    async def search(
        self,
        query_embedding: Sequence[float],
        *,
        top_k: int = 5,
        filters: Mapping[str, MetadataValue] | None = None,
    ) -> list[SearchResult]:
        """Sin ACL (la usa la CLI del indexer): con filtros, exige `acl` entre ellos."""
        filters = dict(filters or {})
        if filters.keys() - set(FACET_KEYS):
            raise ValueError(f"Solo se filtra por {', '.join(FACET_KEYS)}")
        if filters and "acl" not in filters:
            raise ValueError("Con filtros, Firestore necesita también `acl` (clave de `facets`)")
        body = nearest_query(
            self._collection,
            query_embedding,
            top_k=top_k,
            facet_key=facet(filters) if filters else None,
        )
        return _results(await self._client.run_query(body), filters=filters, scope=None)

    async def delete(self, ids: Sequence[str]) -> None:
        # Borrar un documento que no existe no es un error (reintentos del worker).
        await self._client.commit(
            [{"delete": self._client.name(self._collection, doc_id(i))} for i in ids]
        )


class FirestoreRetrieval:
    """`RetrievalPort` del servicio de retrieval: búsqueda vectorial con la ACL en el servidor."""

    def __init__(
        self, client: FirestoreClient, *, collection: str, embeddings: EmbeddingPort
    ) -> None:
        self._client = client
        self._collection = collection
        self._embeddings = embeddings

    @classmethod
    def from_settings(
        cls, settings: GcpFirestoreSettings, gcp: GcpSettings, embeddings: EmbeddingPort
    ) -> Self:
        return cls(
            FirestoreClient.from_settings(settings, gcp),
            collection=settings.collection,
            embeddings=embeddings,
        )

    async def close(self) -> None:
        await self._client.aclose()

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
            raise RetrievalUnavailableError(
                "Firestore Standard no tiene búsqueda de texto: solo el modo vector"
            )
        if not query.strip() or not 1 <= top_k <= MAX_TOP_K:
            raise ValueError("Consulta o top_k invalido")
        if filters.keys() - FILTER_KEYS:
            raise ValueError("Filtros no permitidos: la ACL pertenece al servidor")
        if not scope.allowed_acls:
            return []
        vector = await self._embeddings.embed_query(query)
        if len(vector) != self._embeddings.dimensions:
            raise ValueError("Dimensiones de consulta incompatibles")
        # Una consulta por ACL (`array-contains` admite un valor) y se mezclan por score.
        bodies = [
            nearest_query(
                self._collection, vector, top_k=top_k, facet_key=facet({**filters, "acl": acl})
            )
            for acl in sorted(set(scope.allowed_acls))
        ]
        pages = await asyncio.gather(*(self._client.run_query(body) for body in bodies))
        results = [
            result for page in pages for result in _results(page, filters=filters, scope=scope)
        ]
        return sorted(results, key=lambda r: r.score, reverse=True)[:top_k]

    async def get(self, record_id: str, *, scope: AccessScope) -> VectorRecord | None:
        if not scope.allowed_acls:
            return None
        if record_id.endswith(PARENT_SUFFIX):
            return await self._parent(record_id.removesuffix(PARENT_SUFFIX), scope)
        document = await self._client.get(self._collection, doc_id(record_id))
        if document is None:
            return None
        record = to_record(document.get("fields", {}))
        return record if scope.permits(record.metadata) else None

    async def _parent(self, document_id: str, scope: AccessScope) -> VectorRecord | None:
        """El documento padre une sus chunks en orden (como pgvector y Cosmos DB)."""
        body = {
            "structuredQuery": {
                "from": [{"collectionId": self._collection}],
                "select": {"fields": [{"fieldPath": f} for f in ("chunk_id", "text", "metadata")]},
                "where": {
                    "fieldFilter": {
                        "field": {"fieldPath": "metadata.document_id"},
                        "op": "EQUAL",
                        "value": {"stringValue": document_id},
                    }
                },
            }
        }
        documents = await self._client.run_query(body)
        if not documents:
            return None
        children = sorted(
            (to_record(d.get("fields", {})) for d in documents),
            key=lambda child: (int(child.metadata.get("chunk", 0)), child.id),
        )
        if len({child.metadata.get("acl") for child in children}) != 1:
            raise ValueError("ACL inconsistente entre chunks del mismo documento")
        metadata = {
            key: value
            for key, value in children[0].metadata.items()
            if key not in ("chunk", "parent_id")
        }
        parent = VectorRecord(
            f"{document_id}{PARENT_SUFFIX}",
            "\n\n".join(child.text for child in children),
            [],
            metadata,
        )
        return parent if scope.permits(parent.metadata) else None
