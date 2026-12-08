"""Carril B sobre PostgreSQL: léxico, vector e híbrida dentro de la base de datos (pasada 4.P1).

El mismo adaptador sirve para pgvector en Docker, Aurora PostgreSQL, Azure Database for
PostgreSQL (Flexible Server) y AlloyDB: lee la tabla `knowledge_chunks` que escribe la ingesta
nativa (`PgVectorStore`) y no carga nada en memoria.

- **Léxico**: `search_vector` (columna generada, diccionario por idioma, índice GIN) y
  `ts_rank_cd`. No es BM25: no usa IDF ni satura la frecuencia; ParadeDB o `pg_textsearch` lo
  añaden como extensión. La consulta se convierte en un OR de sus palabras (BM25 también suma
  términos sueltos; `plainto_tsquery` exigiría todas) y se normaliza con el diccionario del
  idioma filtrado o, sin filtro, con los dos.
- **Vector**: distancia coseno con el índice ANN (HNSW aquí; DiskANN o ScaNN en la nube, con sus
  parámetros de sesión en `vector_index.py`) para que el filtro no deje menos de `top_k`.
- **Híbrida**: las dos listas y la fusión RRF en una sola consulta SQL.
- **ACL**: filtro en el `WHERE` (sin `acl` explícita, el chunk no se devuelve) y comprobación de
  nuevo en cada resultado, como en los adaptadores de AI Search y Agent Retrieval.
- **Padres**: `<document_id>::parent` se reconstruye uniendo los chunks del documento en orden.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from pgvector.sqlalchemy import Vector
from pydantic import TypeAdapter
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from genaipocs_core.adapters.postgres.tables import EMBEDDING_DIMENSIONS
from genaipocs_core.adapters.postgres.vector_index import VectorIndex, session_settings
from genaipocs_core.application.retrieval import FILTER_KEYS, RetrievalUnavailableError
from genaipocs_core.domain.retrieval import AccessScope
from genaipocs_core.ports.retrieval import SearchMode
from genaipocs_core.ports.vector_store import (
    EmbeddingPort,
    MetadataValue,
    SearchResult,
    VectorRecord,
)

METADATA = TypeAdapter(dict[str, MetadataValue])
PARENT_SUFFIX = "::parent"
# Diccionarios de `search_vector` (migración 0010). Sin filtro de idioma se prueban los dos.
TEXT_SEARCH_CONFIGS: dict[str, str] = {"es": "spanish", "en": "english"}
RANK_CONSTANT = 60
MAX_TOP_K = 100
# Palabras sin guion bajo: `to_tsquery` trata `_` como separador y crearía frases.
_TERM = re.compile(r"[^\W_]+")

_BASE = (
    "c.index_name = :index_name"
    " AND c.attributes->>'acl' = ANY(:acls)"
    " AND c.attributes @> CAST(:filters AS jsonb)"
)

_LEXICAL = f"""
lexical AS (
    SELECT id, score, row_number() OVER (ORDER BY score DESC, id) AS position
    FROM (
        SELECT c.id, ts_rank_cd(c.search_vector, q.query, 1) AS score
        FROM knowledge_chunks AS c, q
        WHERE {_BASE} AND c.search_vector @@ q.query
        ORDER BY score DESC, c.id
        LIMIT :top_k
    ) AS ranked
)"""

# MATERIALIZED + reordenar fuera: con `iterative_scan = relaxed_order` el índice puede devolver
# los vecinos ligeramente desordenados.
_SEMANTIC = f"""
nearest AS MATERIALIZED (
    SELECT c.id, c.embedding <=> :embedding AS distance
    FROM knowledge_chunks AS c
    WHERE {_BASE}
    ORDER BY c.embedding <=> :embedding
    LIMIT :top_k
),
semantic AS (
    SELECT id, 1 - distance AS score, row_number() OVER (ORDER BY distance, id) AS position
    FROM nearest
)"""

_HYBRID = """
fused AS (
    SELECT id, sum(1.0 / (:rank_constant + position)) AS score
    FROM (
        SELECT id, position FROM lexical
        UNION ALL
        SELECT id, position FROM semantic
    ) AS rankings
    GROUP BY id
)"""


def query_terms(query: str) -> str:
    """Las palabras de la consulta unidas por OR, sin sintaxis de `tsquery` del usuario."""
    return " | ".join(dict.fromkeys(_TERM.findall(query.casefold())))


def search_sql(mode: SearchMode, configs: Sequence[str]) -> str:
    """SQL de cada modo. Los diccionarios van como parámetros (`:config_N`), nunca en el texto."""
    tsquery = " || ".join(
        f"to_tsquery(CAST(:config_{index} AS regconfig), :terms)" for index in range(len(configs))
    )
    ctes: list[str] = []
    if mode in ("bm25", "hybrid"):
        ctes += [f"\nq AS (SELECT {tsquery} AS query)", _LEXICAL]
    if mode in ("vector", "hybrid"):
        ctes.append(_SEMANTIC)
    ranking = {"bm25": "lexical", "vector": "semantic", "hybrid": "fused"}[mode]
    if mode == "hybrid":
        ctes.append(_HYBRID)
    return (
        "WITH"
        + ",".join(ctes)
        + f"""
SELECT c.id, c.text, c.attributes, r.score
FROM {ranking} AS r
JOIN knowledge_chunks AS c ON c.index_name = :index_name AND c.id = r.id
ORDER BY r.score DESC, c.id
LIMIT :top_k"""
    )


def to_record(record_id: str, text_value: str, attributes: Mapping[str, Any]) -> VectorRecord:
    metadata = METADATA.validate_python(dict(attributes))
    document_id = metadata.get("document_id")
    if isinstance(document_id, str) and document_id:
        metadata["parent_id"] = f"{document_id}{PARENT_SUFFIX}"
    return VectorRecord(record_id, text_value, [], metadata)


class PgRetrieval:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        index_name: str,
        embeddings: EmbeddingPort,
        vector_index: VectorIndex = "hnsw",
    ) -> None:
        if embeddings.dimensions != EMBEDDING_DIMENSIONS:
            raise ValueError("Dimensiones incompatibles con knowledge_chunks")
        self._session_factory = session_factory
        self._index_name = index_name
        self._embeddings = embeddings
        self._vector_index = vector_index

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
            raise RetrievalUnavailableError("PostgreSQL no implementa el auto-merging local")
        if not query.strip() or not 1 <= top_k <= MAX_TOP_K:
            raise ValueError("Consulta o top_k invalido")
        if filters.keys() - FILTER_KEYS:
            raise ValueError("Filtros no permitidos: la ACL pertenece al servidor")
        if not scope.allowed_acls:
            return []
        terms = query_terms(query)
        if mode == "bm25" and not terms:
            return []
        if mode == "hybrid" and not terms:
            mode = "vector"
        language = filters.get("language")
        configs = (
            [TEXT_SEARCH_CONFIGS[language]]
            if isinstance(language, str) and language in TEXT_SEARCH_CONFIGS
            else list(TEXT_SEARCH_CONFIGS.values())
        )
        params: dict[str, Any] = {
            "index_name": self._index_name,
            "acls": list(scope.allowed_acls),
            "filters": json.dumps(dict(filters), ensure_ascii=False),
            "top_k": top_k,
            "terms": terms,
            "rank_constant": RANK_CONSTANT,
            **{f"config_{index}": config for index, config in enumerate(configs)},
        }
        statement = text(search_sql(mode, configs))
        if mode in ("vector", "hybrid"):
            embedding = await self._embeddings.embed_query(query)
            if len(embedding) != self._embeddings.dimensions:
                raise ValueError("Dimensiones de consulta incompatibles")
            params["embedding"] = embedding
            statement = statement.bindparams(
                bindparam("embedding", type_=Vector(EMBEDDING_DIMENSIONS))
            )
        else:
            statement = statement.bindparams()
        async with self._session_factory() as session, session.begin():
            if mode in ("vector", "hybrid"):
                # Parámetros del índice ANN (HNSW, DiskANN o ScaNN), solo en esta transacción:
                # con filtros, HNSW y DiskANN siguen buscando hasta llenar `top_k`.
                for name, value in session_settings(self._vector_index, top_k).items():
                    await session.execute(
                        text("SELECT set_config(:name, :value, true)"),
                        {"name": name, "value": value},
                    )
            rows = (await session.execute(statement, params)).all()
        results: list[SearchResult] = []
        for row in rows:
            record = to_record(row.id, row.text, row.attributes)
            if not scope.permits(record.metadata) or any(
                record.metadata.get(key) != value for key, value in filters.items()
            ):
                raise ValueError("PostgreSQL devolvio una fuente fuera del alcance autorizado")
            score = float(row.score)
            if not math.isfinite(score):
                raise ValueError("PostgreSQL devolvio un score no finito")
            results.append(SearchResult(record, score))
        return results

    async def get(self, record_id: str, *, scope: AccessScope) -> VectorRecord | None:
        if not scope.allowed_acls:
            return None
        if record_id.endswith(PARENT_SUFFIX):
            return await self._parent(record_id, scope)
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT id, text, attributes FROM knowledge_chunks"
                        " WHERE index_name = :index_name AND id = :id"
                    ),
                    {"index_name": self._index_name, "id": record_id},
                )
            ).one_or_none()
        if row is None:
            return None
        record = to_record(row.id, row.text, row.attributes)
        return record if scope.permits(record.metadata) else None

    async def _parent(self, parent_id: str, scope: AccessScope) -> VectorRecord | None:
        document_id = parent_id.removesuffix(PARENT_SUFFIX)
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT id, text, attributes FROM knowledge_chunks"
                        " WHERE index_name = :index_name"
                        " AND attributes @> CAST(:document AS jsonb)"
                        " ORDER BY (attributes->>'chunk')::int, id"
                    ),
                    {
                        "index_name": self._index_name,
                        "document": json.dumps({"document_id": document_id}),
                    },
                )
            ).all()
        if not rows:
            return None
        children = [to_record(row.id, row.text, row.attributes) for row in rows]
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
