"""Entorno de Alembic en modo asíncrono (asyncpg)."""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from genaipocs_core.adapters.postgres.auth import connect_args
from genaipocs_core.adapters.postgres.tables import Base
from genaipocs_core.config import get_settings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
POSTGRES = get_settings().postgres
DSN = POSTGRES.dsn()


def run_migrations_offline() -> None:
    context.configure(
        url=DSN,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def _run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    # Con token (4.P2), la misma conexión sin contraseña que los servicios.
    engine = create_async_engine(DSN, poolclass=pool.NullPool, connect_args=connect_args(POSTGRES))
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
