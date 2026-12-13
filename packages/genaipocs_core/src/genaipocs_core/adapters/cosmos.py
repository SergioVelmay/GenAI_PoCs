"""Cosmos DB for NoSQL como almacén y buscador del carril B (pasada 4.P4).

Como `PgRetrieval`, busca en la base de datos operacional en lugar de en un buscador aparte:
vector (`VectorDistance` con índice DiskANN), léxico (`FullTextScore`, **BM25** de verdad, a
diferencia de `ts_rank_cd`) e híbrida (`RRF` en el servidor), todo en una consulta.

- **Partición por documento** (`/document_id`, derivado del id del chunk): los chunks de un
  documento se escriben en un *batch* transaccional (todo o nada) y el padre se reconstruye con
  una consulta de una sola partición. Las búsquedas cruzan particiones.
- **Un campo de texto por idioma** (`text_es`, `text_en`): la política full-text fija el idioma
  por ruta (tokenizador y *stemming*), como los diccionarios de `search_vector` en PostgreSQL.
  El español está en preview (hay que activarlo en la cuenta). Sin filtro de idioma, `RRF` de los
  dos.
- **Score**: el vector devuelve la similitud coseno (1 = idéntico). Con `ORDER BY RANK` (léxico
  e híbrida) Cosmos no devuelve el valor del BM25 ni de la fusión, solo el orden: el score es
  `1 / (60 + posición)`, el de una sola lista en RRF. `FullTextScore` solo vale dentro de
  `ORDER BY RANK`: proyectado (`... AS score`) la cuenta real responde `400 BadRequest` (14 A.5;
  el emulador no tiene full-text y no lo detecta).
- **ACL**: `ARRAY_CONTAINS(@acls, c.metadata.acl)` en el `WHERE` (sin `acl`, no se devuelve) y
  comprobada otra vez en cada resultado. Filtros solo sobre claves conocidas y valores como
  parámetros (nunca en el texto de la consulta).
- **Emulador vNext** (perfil `cosmos`): sin autenticación (clave ficticia) y sin full-text
  (`FullTextScore` da 500): léxico e híbrida fallan de forma explícita. Su DiskANN filtra
  **después** de elegir los `TOP k` vecinos (con un filtro devuelve menos de `k`), así que en el
  emulador la distancia es exacta (`VectorDistance(..., true)`, fuerza bruta, válida con pocos
  datos). En la nube, DiskANN.
"""

from __future__ import annotations

import base64
import math
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Self

from azure.cosmos.exceptions import CosmosResourceNotFoundError
from pydantic import TypeAdapter

from genaipocs_core.application.retrieval import FILTER_KEYS, RetrievalUnavailableError
from genaipocs_core.domain.retrieval import AccessScope
from genaipocs_core.ports.retrieval import SearchMode
from genaipocs_core.ports.vector_store import (
    EmbeddingPort,
    MetadataValue,
    SearchResult,
    VectorRecord,
)

if TYPE_CHECKING:
    from azure.core.credentials_async import AsyncTokenCredential
    from azure.cosmos.aio import ContainerProxy, CosmosClient

    from genaipocs_core.config import CosmosSettings

METADATA = TypeAdapter(dict[str, MetadataValue])
PARTITION_KEY_PATH = "/document_id"
EMBEDDING_PATH = "/embedding"
# Idioma del corpus → campo con su texto y su idioma en la política full-text.
TEXT_FIELDS: dict[str, tuple[str, str]] = {"es": ("text_es", "es-ES"), "en": ("text_en", "en-US")}
PARENT_SUFFIX = "::parent"
RANK_CONSTANT = 60
MAX_TOP_K = 100
MAX_TERMS = 32
BATCH_LIMIT = 100  # Operaciones por batch transaccional.
# El emulador vNext no comprueba la clave; esta es ficticia (base64 de 64 bytes a cero).
EMULATOR_KEY = base64.b64encode(bytes(64)).decode()
# Caracteres que Cosmos no admite en el `id` de un ítem.
_FORBIDDEN_ID = re.compile(r"[/\\?#]")
_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TERM = re.compile(r"[^\W_]+")


def container_definition(dimensions: int) -> dict[str, Any]:
    """Políticas del contenedor: las mismas para el emulador y para Terraform (4.P5).

    La política vectorial es inmutable: cambiar dimensiones o distancia exige otro contenedor.
    """
    return {
        "partition_key": PARTITION_KEY_PATH,
        "vector_embedding_policy": {
            "vectorEmbeddings": [
                {
                    "path": EMBEDDING_PATH,
                    "dataType": "float32",
                    "distanceFunction": "cosine",
                    "dimensions": dimensions,
                }
            ]
        },
        "full_text_policy": {
            "defaultLanguage": "en-US",
            "fullTextPaths": [
                {"path": f"/{field}", "language": language}
                for field, language in TEXT_FIELDS.values()
            ],
        },
        "indexing_policy": {
            "indexingMode": "consistent",
            "automatic": True,
            "includedPaths": [{"path": "/*"}],
            # El vector no entra en el índice por rango (solo en el vectorial).
            "excludedPaths": [{"path": '/"_etag"/?'}, {"path": f"{EMBEDDING_PATH}/*"}],
            "vectorIndexes": [{"path": EMBEDDING_PATH, "type": "diskANN"}],
            "fullTextIndexes": [{"path": f"/{field}"} for field, _ in TEXT_FIELDS.values()],
        },
    }


def document_of(record_id: str) -> str:
    """Clave de partición: el documento del chunk (`<documento>::0003` → `<documento>`)."""
    document, separator, _ = record_id.rpartition("::")
    return document if separator else record_id


def to_item(record: VectorRecord) -> dict[str, Any]:
    if not record.id or _FORBIDDEN_ID.search(record.id):
        raise ValueError(f"Id no admitido por Cosmos DB (sin / \\ ? #): {record.id!r}")
    item: dict[str, Any] = {
        "id": record.id,
        "document_id": document_of(record.id),
        "text": record.text,
        "embedding": list(record.embedding),
        "metadata": dict(record.metadata),
    }
    language = record.metadata.get("language")
    if isinstance(language, str) and language in TEXT_FIELDS:
        title = record.metadata.get("title")
        # Con el título delante, como `search_vector` en PostgreSQL.
        item[TEXT_FIELDS[language][0]] = f"{title}\n{record.text}" if title else record.text
    return item


def to_record(item: Mapping[str, Any]) -> VectorRecord:
    record_id, text = item.get("id"), item.get("text")
    if not isinstance(record_id, str) or not record_id or not isinstance(text, str):
        raise ValueError("Ítem de Cosmos DB inválido")
    metadata = METADATA.validate_python(item.get("metadata") or {})
    document_id = metadata.get("document_id")
    if isinstance(document_id, str) and document_id:
        metadata["parent_id"] = f"{document_id}{PARENT_SUFFIX}"
    return VectorRecord(record_id, text, [], metadata)


def query_terms(query: str) -> list[str]:
    """Palabras de la consulta, sin repetir: `FullTextScore` las puntúa sueltas (OR)."""
    return list(dict.fromkeys(_TERM.findall(query.casefold())))[:MAX_TERMS]


def where_clause(
    filters: Mapping[str, MetadataValue], acls: Sequence[str] | None
) -> tuple[list[str], list[dict[str, Any]]]:
    """Condiciones y parámetros: nombres de propiedad validados y valores siempre parámetros."""
    conditions: list[str] = []
    parameters: list[dict[str, Any]] = []
    if acls is not None:
        conditions.append("ARRAY_CONTAINS(@acls, c.metadata.acl)")
        parameters.append({"name": "@acls", "value": list(acls)})
    for index, (key, value) in enumerate(sorted(filters.items())):
        if not _KEY.fullmatch(key):
            raise ValueError(f"Filtro no válido: {key!r}")
        conditions.append(f"c.metadata.{key} = @f{index}")
        parameters.append({"name": f"@f{index}", "value": value})
    return conditions, parameters


def search_query(
    mode: SearchMode,
    *,
    top_k: int,
    conditions: Sequence[str],
    fields: Sequence[str],
    exact: bool = False,
) -> str:
    """SQL de Cosmos de cada modo. Términos (`@t<n>`) y vector (`@embedding`) van parametrizados."""
    if mode not in ("bm25", "vector", "hybrid"):
        raise ValueError(f"Modo no soportado: {mode}")
    where = list(conditions)
    full_text = [f"FullTextScore(c.{field}, @terms)" for field in fields]
    brute_force = ", true" if exact else ""
    distance = f"VectorDistance(c{EMBEDDING_PATH.replace('/', '.')}, @embedding{brute_force})"
    projection = "c.id, c.text, c.metadata"
    if mode == "vector":
        projection += f", {distance} AS score"
        order = f"ORDER BY {distance}"
    elif mode == "bm25":
        # Solo chunks con algún término: FullTextScore también ordena los que no casan.
        where.append(
            "(" + " OR ".join(f"FullTextContainsAny(c.{field}, @terms)" for field in fields) + ")"
        )
        if len(full_text) == 1:
            order = f"ORDER BY RANK {full_text[0]}"
        else:
            order = f"ORDER BY RANK RRF({', '.join(full_text)})"
    else:
        order = f"ORDER BY RANK RRF({', '.join([*full_text, distance])})"
    sql = f"SELECT TOP {top_k} {projection} FROM c"
    if where:
        sql += " WHERE " + " AND ".join(where)
    return f"{sql} {order}"


def expand_terms(sql: str, terms: Sequence[str]) -> tuple[str, list[dict[str, Any]]]:
    """`@terms` → `@t0, @t1...`: las funciones full-text reciben cada término como argumento."""
    names = [f"@t{index}" for index in range(len(terms))]
    parameters = [{"name": name, "value": term} for name, term in zip(names, terms, strict=True)]
    return sql.replace("@terms", ", ".join(names)), parameters


def cosmos_client(settings: CosmosSettings) -> tuple[CosmosClient, AsyncTokenCredential | None]:
    """Cliente con Entra ID (rol de datos de Cosmos DB) o, en el emulador, la clave ficticia."""
    from azure.cosmos.aio import CosmosClient

    if not settings.endpoint:
        raise ValueError("Falta COSMOS__ENDPOINT.")
    if settings.emulator:
        return CosmosClient(settings.endpoint, EMULATOR_KEY), None
    from azure.identity.aio import DefaultAzureCredential

    credential = DefaultAzureCredential()
    return CosmosClient(settings.endpoint, credential), credential


class _Owned:
    """Cierra el cliente y la credencial que el adaptador ha creado."""

    def __init__(self, client: CosmosClient | None, credential: AsyncTokenCredential | None):
        self._client = client
        self._credential = credential

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()
        if self._credential is not None:
            await self._credential.close()


class CosmosVectorStore(_Owned):
    """`VectorStorePort` sobre un contenedor de Cosmos DB (lo crea Terraform o el script)."""

    def __init__(
        self,
        container: ContainerProxy,
        *,
        emulator: bool = False,
        client: CosmosClient | None = None,
        credential: AsyncTokenCredential | None = None,
    ) -> None:
        super().__init__(client, credential)
        self._container = container
        self._exact = emulator

    @classmethod
    def from_settings(cls, settings: CosmosSettings) -> Self:
        client, credential = cosmos_client(settings)
        container = client.get_database_client(settings.database).get_container_client(
            settings.container
        )
        return cls(container, emulator=settings.emulator, client=client, credential=credential)

    async def upsert(self, records: Sequence[VectorRecord]) -> None:
        by_document: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for record in records:
            item = to_item(record)
            by_document[item["document_id"]].append(item)
        for document_id, items in by_document.items():
            # Un batch por documento: sus chunks se escriben todos o ninguno.
            for start in range(0, len(items), BATCH_LIMIT):
                operations = [("upsert", (item,)) for item in items[start : start + BATCH_LIMIT]]
                await self._container.execute_item_batch(operations, partition_key=document_id)

    async def search(
        self,
        query_embedding: Sequence[float],
        *,
        top_k: int = 5,
        filters: Mapping[str, MetadataValue] | None = None,
    ) -> list[SearchResult]:
        if not 1 <= top_k <= MAX_TOP_K:
            raise ValueError("top_k inválido")
        conditions, parameters = where_clause(filters or {}, None)
        sql = search_query(
            "vector", top_k=top_k, conditions=conditions, fields=(), exact=self._exact
        )
        parameters.append({"name": "@embedding", "value": list(query_embedding)})
        return [
            SearchResult(to_record(item), float(item["score"]))
            async for item in self._container.query_items(sql, parameters=parameters)
        ]

    async def delete(self, ids: Sequence[str]) -> None:
        for record_id in ids:
            try:
                await self._container.delete_item(record_id, partition_key=document_of(record_id))
            except CosmosResourceNotFoundError:
                continue  # Borrar es idempotente: ya no estaba.


class CosmosRetrieval(_Owned):
    """`RetrievalPort` con vector, BM25 e híbrida (RRF) dentro de Cosmos DB."""

    def __init__(
        self,
        container: ContainerProxy,
        *,
        embeddings: EmbeddingPort,
        emulator: bool = False,
        client: CosmosClient | None = None,
        credential: AsyncTokenCredential | None = None,
    ) -> None:
        super().__init__(client, credential)
        self._container = container
        self._embeddings = embeddings
        # El emulador: sin full-text y con distancia exacta (su DiskANN filtra después).
        self._full_text = not emulator
        self._exact = emulator

    @classmethod
    def from_settings(cls, settings: CosmosSettings, embeddings: EmbeddingPort) -> Self:
        client, credential = cosmos_client(settings)
        container = client.get_database_client(settings.database).get_container_client(
            settings.container
        )
        return cls(
            container,
            embeddings=embeddings,
            emulator=settings.emulator,
            client=client,
            credential=credential,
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
        if mode == "auto-merge":
            raise RetrievalUnavailableError("Cosmos DB no implementa el auto-merging local")
        if not query.strip() or not 1 <= top_k <= MAX_TOP_K:
            raise ValueError("Consulta o top_k invalido")
        if filters.keys() - FILTER_KEYS:
            raise ValueError("Filtros no permitidos: la ACL pertenece al servidor")
        if mode in ("bm25", "hybrid") and not self._full_text:
            raise RetrievalUnavailableError(
                "El emulador de Cosmos DB no tiene full-text: solo el modo vector"
            )
        if not scope.allowed_acls:
            return []
        terms = query_terms(query)
        if mode == "bm25" and not terms:
            return []
        if mode == "hybrid" and not terms:
            mode = "vector"
        language = filters.get("language")
        fields = (
            [TEXT_FIELDS[language][0]]
            if isinstance(language, str) and language in TEXT_FIELDS
            else [field for field, _ in TEXT_FIELDS.values()]
        )
        conditions, parameters = where_clause(filters, sorted(scope.allowed_acls))
        sql = search_query(
            mode, top_k=top_k, conditions=conditions, fields=fields, exact=self._exact
        )
        if mode in ("bm25", "hybrid"):
            sql, term_parameters = expand_terms(sql, terms)
            parameters += term_parameters
        if mode in ("vector", "hybrid"):
            embedding = await self._embeddings.embed_query(query)
            if len(embedding) != self._embeddings.dimensions:
                raise ValueError("Dimensiones de consulta incompatibles")
            parameters.append({"name": "@embedding", "value": embedding})
        results: list[SearchResult] = []
        position = 0
        async for item in self._container.query_items(sql, parameters=parameters):
            position += 1
            record = to_record(item)
            if not scope.permits(record.metadata) or any(
                record.metadata.get(key) != value for key, value in filters.items()
            ):
                raise ValueError("Cosmos DB devolvio una fuente fuera del alcance autorizado")
            score = float(item["score"]) if "score" in item else 1 / (RANK_CONSTANT + position)
            if not math.isfinite(score):
                raise ValueError("Cosmos DB devolvio un score no finito")
            results.append(SearchResult(record, score))
        return results

    async def get(self, record_id: str, *, scope: AccessScope) -> VectorRecord | None:
        if not scope.allowed_acls:
            return None
        if record_id.endswith(PARENT_SUFFIX):
            return await self._parent(record_id, scope)
        try:
            item = await self._container.read_item(record_id, partition_key=document_of(record_id))
        except CosmosResourceNotFoundError:
            return None
        record = to_record(item)
        return record if scope.permits(record.metadata) else None

    async def _parent(self, parent_id: str, scope: AccessScope) -> VectorRecord | None:
        document_id = parent_id.removesuffix(PARENT_SUFFIX)
        items = [
            item
            async for item in self._container.query_items(
                "SELECT c.id, c.text, c.metadata FROM c", partition_key=document_id
            )
        ]
        if not items:
            return None
        # Orden en Python: el emulador aún no tiene índices de rango para el ORDER BY.
        children = sorted(
            (to_record(item) for item in items),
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
            parent_id, "\n\n".join(child.text for child in children), [], metadata
        )
        return parent if scope.permits(parent.metadata) else None
