"""Carril B sobre PostgreSQL sin base de datos: SQL generado, términos y validaciones (4.P1).

La búsqueda real se prueba en `integration/test_pg_retrieval_live.py`.
"""

from __future__ import annotations

from typing import Any

import pytest

from genaipocs_core.adapters.memory import HashingEmbedding
from genaipocs_core.adapters.postgres import EMBEDDING_DIMENSIONS, PgRetrieval
from genaipocs_core.adapters.postgres.retrieval import query_terms, search_sql, to_record
from genaipocs_core.application.retrieval import RetrievalUnavailableError
from genaipocs_core.domain.retrieval import AccessScope


class UnusedSessions:
    """Falla si el adaptador intenta abrir una sesión cuando debería cortar antes."""

    def __call__(self) -> Any:
        raise AssertionError("No debería consultar la base de datos")


def retrieval() -> PgRetrieval:
    return PgRetrieval(
        UnusedSessions(),  # type: ignore[arg-type]
        index_name="knowledge",
        embeddings=HashingEmbedding(EMBEDDING_DIMENSIONS),
    )


def test_query_terms_are_or_of_plain_words() -> None:
    assert query_terms("¿Política de REEMBOLSO? reembolso") == "política | de | reembolso"
    # La sintaxis de tsquery del usuario no llega a `to_tsquery`.
    assert query_terms("refund & !doors | x:* 'a' (b) <-> c_d") == (
        "refund | doors | x | a | b | c | d"
    )
    assert query_terms("¿¡ !!") == ""


def test_search_sql_per_mode() -> None:
    lexical = search_sql("bm25", ["spanish", "english"])
    vector = search_sql("vector", ["english"])
    hybrid = search_sql("hybrid", ["english"])
    assert "to_tsquery(CAST(:config_0 AS regconfig), :terms)" in lexical
    assert "|| to_tsquery(CAST(:config_1 AS regconfig), :terms)" in lexical
    assert "FROM lexical AS r" in lexical and "<=>" not in lexical
    assert "FROM semantic AS r" in vector and "to_tsquery" not in vector
    assert "MATERIALIZED" in vector and "ORDER BY c.embedding <=> :embedding" in vector
    assert "FROM fused AS r" in hybrid and ":rank_constant + position" in hybrid
    # Los diccionarios son parámetros: el texto del SQL no lleva valores.
    assert "spanish" not in lexical and "english" not in hybrid
    for sql in (lexical, vector, hybrid):
        assert sql.count("c.attributes->>'acl' = ANY(:acls)") >= 1


def test_to_record_adds_parent_and_validates_metadata() -> None:
    record = to_record("doc::0001", "texto", {"document_id": "doc", "acl": "public", "chunk": 1})
    assert record.metadata["parent_id"] == "doc::parent" and record.embedding == []
    with pytest.raises(ValueError):
        to_record("doc::0001", "texto", {"nested": {"x": 1}})


def test_rejects_incompatible_dimensions() -> None:
    with pytest.raises(ValueError, match="Dimensiones"):
        PgRetrieval(
            UnusedSessions(),  # type: ignore[arg-type]
            index_name="knowledge",
            embeddings=HashingEmbedding(256),
        )


async def test_validations_cut_before_querying() -> None:
    backend = retrieval()
    with pytest.raises(RetrievalUnavailableError):
        await backend.search("x", mode="auto-merge", top_k=5, filters={}, scope=AccessScope())
    with pytest.raises(ValueError, match="ACL"):
        await backend.search(
            "x", mode="bm25", top_k=5, filters={"acl": "internal"}, scope=AccessScope()
        )
    for query, top_k in (("  ", 5), ("x", 0), ("x", 101)):
        with pytest.raises(ValueError, match="top_k"):
            await backend.search(query, mode="bm25", top_k=top_k, filters={}, scope=AccessScope())
    empty = AccessScope(allowed_acls=())
    assert await backend.search("x", mode="hybrid", top_k=5, filters={}, scope=empty) == []
    assert await backend.get("doc::0000", scope=empty) is None
    # Sin palabras no hay búsqueda léxica posible.
    assert await backend.search("¿?", mode="bm25", top_k=5, filters={}, scope=AccessScope()) == []
