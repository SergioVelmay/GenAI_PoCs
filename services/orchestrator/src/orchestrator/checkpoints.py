"""Estado de los motores en PostgreSQL: los casos pausados sobreviven a reinicios y réplicas.

- LangGraph: checkpointer `AsyncPostgresSaver`. Crea y migra sus tablas (`checkpoints`,
  `checkpoint_writes`, `checkpoint_blobs`, `checkpoint_migrations`) con `setup()`.
- ADK (9.G2): `DatabaseSessionService`. Crea sus tablas (`sessions`, `events`, `app_states`,
  `user_states`, `adk_internal_metadata`) al primer uso con `create_all`.

Cada librería en su esquema (`langgraph`, `adk`): son suyas, no de Alembic, y en `public`
`alembic check` las vería como tablas sobrantes (y `sessions` chocaría con nombres genéricos).

- LangGraph en DynamoDB (13.4): `DynamoDBSaver` de `langgraph-checkpoint-aws`, solo con el extra
  `aws` del orquestador (la imagen de AWS). La tabla (PK/SK y TTL en `ttl`) la crea Terraform.

Equivalentes gestionados: Aurora PostgreSQL / DynamoDB (`langgraph-checkpoint-aws`) en AWS,
Azure Database for PostgreSQL / Cosmos DB en Azure, y Cloud SQL / AlloyDB o las **Sessions de
Agent Platform** (`VertexAiSessionService`, sin tablas propias) en GCP.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import psycopg
from google.adk.sessions import DatabaseSessionService
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from genaipocs_core.config import DynamoDbSettings, PostgresSettings

if TYPE_CHECKING:
    from langgraph_checkpoint_aws import DynamoDBSaver

SCHEMA = "langgraph"
ADK_SCHEMA = "adk"


@asynccontextmanager
async def postgres_checkpointer(settings: PostgresSettings) -> AsyncIterator[AsyncPostgresSaver]:
    """psycopg 3 asíncrono en Windows necesita el bucle Selector (no el Proactor)."""
    dsn = settings.dsn(driver="postgresql")
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
        await conn.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
    conninfo = f"{dsn}?options=-csearch_path%3D{SCHEMA}"
    async with AsyncPostgresSaver.from_conn_string(conninfo) as saver:
        await saver.setup()
        yield saver


@asynccontextmanager
async def dynamodb_checkpointer(settings: DynamoDbSettings) -> AsyncIterator[DynamoDBSaver]:
    """El estado de LangGraph en DynamoDB: sin conexión que abrir ni cerrar, ni `setup()`."""
    try:
        from langgraph_checkpoint_aws import DynamoDBSaver
    except ImportError as exc:
        raise RuntimeError(
            "El checkpointer de DynamoDB necesita el extra `aws` del orquestador "
            "(uv sync --all-packages --extra aws)"
        ) from exc
    import boto3

    session = boto3.Session(profile_name=settings.profile or None, region_name=settings.region)
    yield DynamoDBSaver(
        table_name=settings.table_name,
        session=session,
        region_name=settings.region,
        endpoint_url=settings.endpoint_url or None,
        ttl_seconds=settings.ttl_seconds,
    )


@asynccontextmanager
async def postgres_session_service(
    settings: PostgresSettings, *, application_name: str = "orchestrator-adk"
) -> AsyncIterator[DatabaseSessionService]:
    """Sesiones de ADK en PostgreSQL (asyncpg), con `search_path` en el esquema `adk`."""
    engine = create_async_engine(
        settings.dsn(),
        pool_pre_ping=True,
        connect_args={
            "server_settings": {"search_path": ADK_SCHEMA, "application_name": application_name}
        },
    )
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {ADK_SCHEMA}"))
        # Con `db_engine` el servicio no es dueño del engine: lo cierra este gestor.
        yield DatabaseSessionService(db_engine=engine)
    finally:
        await engine.dispose()
