"""Motores de retrieval dentro de la base de datos para la comparativa de la pasada 4.P (4.P6).

Cargan **los mismos chunks y vectores** que el motor `native` (corpus congelado, `hashing`) en
un índice temporal y aislado, y lo borran al terminar: la diferencia entre motores es solo cómo
busca cada uno, no qué tiene indexado.

- `pgvector`: `PgRetrieval` sobre el PostgreSQL de Docker (`knowledge_chunks`, índice
  `evals-<uuid>`). Solo con conexión local por contraseña: nunca contra una base gestionada.
- `cosmos`: `CosmosRetrieval` sobre el emulador vNext (base de datos `evals-<uuid>`), con la
  clave ficticia y el endpoint fijo `127.0.0.1:8081`. Solo vector: el emulador no tiene
  full-text.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Literal

from genaipocs_core.adapters.memory import HashingEmbedding
from genaipocs_core.ports.retrieval import RetrievalPort
from genaipocs_core.ports.vector_store import VectorRecord

type DatabaseEngine = Literal["pgvector", "cosmos"]
COSMOS_EMULATOR = "http://127.0.0.1:8081/"
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost"})


@asynccontextmanager
async def database_backend(
    engine: DatabaseEngine, records: Sequence[VectorRecord], embeddings: HashingEmbedding
) -> AsyncIterator[RetrievalPort]:
    """Indexa `records` en un índice temporal del motor y lo borra al salir."""
    if engine == "pgvector":
        async with _pgvector(records, embeddings) as backend:
            yield backend
    else:
        async with _cosmos(records, embeddings) as backend:
            yield backend


@asynccontextmanager
async def _pgvector(
    records: Sequence[VectorRecord], embeddings: HashingEmbedding
) -> AsyncIterator[RetrievalPort]:
    from sqlalchemy import delete

    from genaipocs_core.adapters.postgres import (
        PgRetrieval,
        PgVectorStore,
        create_engine,
        create_session_factory,
    )
    from genaipocs_core.adapters.postgres.tables import KnowledgeChunkRow
    from genaipocs_core.config import get_settings

    postgres = get_settings().postgres
    if postgres.auth != "password" or postgres.host not in LOCAL_HOSTS:
        raise ValueError("La comparativa usa el PostgreSQL de Docker (POSTGRES__HOST local)")
    engine = create_engine(postgres, application_name="rag_evals")
    factory = create_session_factory(engine)
    index_name = f"evals-{uuid.uuid4().hex[:12]}"
    try:
        await PgVectorStore(factory, index_name=index_name).upsert(records)
        yield PgRetrieval(factory, index_name=index_name, embeddings=embeddings)
    finally:
        async with factory() as session, session.begin():
            await session.execute(
                delete(KnowledgeChunkRow).where(KnowledgeChunkRow.index_name == index_name)
            )
        await engine.dispose()


@asynccontextmanager
async def _cosmos(
    records: Sequence[VectorRecord], embeddings: HashingEmbedding
) -> AsyncIterator[RetrievalPort]:
    from azure.cosmos import PartitionKey
    from azure.cosmos.aio import CosmosClient

    from genaipocs_core.adapters.cosmos import (
        EMULATOR_KEY,
        CosmosRetrieval,
        CosmosVectorStore,
        container_definition,
    )

    definition = container_definition(embeddings.dimensions)
    async with CosmosClient(COSMOS_EMULATOR, EMULATOR_KEY) as client:
        database = await client.create_database(f"evals-{uuid.uuid4().hex[:12]}")
        try:
            container = await database.create_container(
                "knowledge",
                PartitionKey(definition["partition_key"]),
                indexing_policy=definition["indexing_policy"],
                vector_embedding_policy=definition["vector_embedding_policy"],
                full_text_policy=definition["full_text_policy"],
            )
            await CosmosVectorStore(container, emulator=True).upsert(records)
            yield CosmosRetrieval(container, embeddings=embeddings, emulator=True)
        finally:
            await client.delete_database(database.id)
