"""El perfil `ticketing` de `scripts/grant_postgres_principal.py`, contra PostgreSQL real (14 B.8b).

Lo que hace ticketing_api funciona con ese rol y lo demás lo rechaza el servidor: un permiso que
falta se ve aquí y no en la nube, y uno que sobra también.

    docker compose up -d
    uv run alembic -c packages/genaipocs_core/alembic.ini upgrade head
    uv run pytest -m integration evals/tests/test_grant_ticketing_integration.py
"""

import importlib.util
import sys
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from genaipocs_core.adapters.postgres import (
    SqlAlchemyUnitOfWork,
    create_engine,
    create_session_factory,
)
from genaipocs_core.application import PurchaseService, RefundService
from genaipocs_core.config import get_settings

pytestmark = pytest.mark.integration

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "grant_postgres_principal.py"


@dataclass(frozen=True)
class World:
    as_role: AsyncEngine
    ids: dict[str, str]


@pytest.fixture
async def world() -> AsyncIterator[World]:
    """Un rol sin permisos previos con los GRANT del script, y un catálogo aislado (ids it_*)."""
    spec = importlib.util.spec_from_file_location("grant_ticketing", SCRIPT)
    assert spec is not None and spec.loader is not None
    grant = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = grant
    spec.loader.exec_module(grant)

    settings = get_settings().postgres
    if settings.auth != "password" or settings.host not in ("127.0.0.1", "localhost"):
        pytest.skip("Crea y borra un rol: solo contra el PostgreSQL local de Docker.")
    suffix = uuid.uuid4().hex[:12]
    role = f"it-tkt-{suffix}"
    ids = {key: f"{key}_it{suffix}" for key in ("ven", "evt", "ses", "cus")}
    admin = create_engine(settings, application_name="integration-tests")
    as_role = create_engine(settings, application_name="integration-tests-role")

    @event.listens_for(as_role.sync_engine, "begin")
    def _set_role(connection) -> None:  # type: ignore[no-untyped-def]
        connection.exec_driver_sql(f'SET LOCAL ROLE "{role}"')

    async with admin.begin() as conn:
        for sql in (
            "INSERT INTO venues VALUES (:ven, 'Test Hall', 'Madrid', 'ES', 'Calle 1', 100)",
            "INSERT INTO events VALUES (:evt, 'Test', 'candlelit', 'Madrid', :ven, 'x', 30.00,"
            " 'EUR', true, 48)",
            "INSERT INTO customers VALUES (:cus, 'Test User', :cus || '@example.com', 'ES', 'es')",
        ):
            await conn.execute(text(sql), ids)
        await conn.execute(
            text("INSERT INTO sessions VALUES (:ses, :evt, :starts_at, 100, 5)"),
            {**ids, "starts_at": datetime.now(UTC) + timedelta(days=10)},
        )
        await conn.execute(text(f'CREATE ROLE "{role}" NOLOGIN'))
        for statement in grant.grant_statements(role, settings.database, "ticketing"):
            await conn.execute(text(statement))
    try:
        yield World(as_role, ids)
    finally:
        await as_role.dispose()
        async with admin.begin() as conn:
            for sql in (
                "DELETE FROM refunds WHERE order_id IN"
                " (SELECT id FROM orders WHERE session_id = :ses)",
                "DELETE FROM orders WHERE session_id = :ses",
                "DELETE FROM sessions WHERE id = :ses",
                "DELETE FROM events WHERE id = :evt",
                "DELETE FROM venues WHERE id = :ven",
                "DELETE FROM customers WHERE id = :cus",
            ):
                await conn.execute(text(sql), ids)
            await conn.execute(text(f'DROP OWNED BY "{role}"'))
            await conn.execute(text(f'DROP ROLE "{role}"'))
        await admin.dispose()


async def test_the_role_can_do_what_ticketing_api_does(world: World) -> None:
    factory = create_session_factory(world.as_role)
    order = await PurchaseService(SqlAlchemyUnitOfWork(factory)).purchase(
        customer_id=world.ids["cus"], session_id=world.ids["ses"], quantity=2
    )
    async with SqlAlchemyUnitOfWork(factory) as uow:
        assert [o.id for o in await uow.orders.list_for_customer(world.ids["cus"])] == [order.id]

    await RefundService(SqlAlchemyUnitOfWork(factory)).request_refund(
        order_id=order.id, reason="no puedo ir"
    )
    async with world.as_role.connect() as conn:
        refunds = await conn.scalar(
            text("SELECT count(*) FROM refunds WHERE order_id = :id"), {"id": order.id}
        )
        available = await conn.scalar(
            text("SELECT available FROM sessions WHERE id = :ses"), world.ids
        )
    assert (refunds, available) == (1, 5)


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM orders WHERE session_id = :ses",
        "UPDATE orders SET total_amount = 0 WHERE session_id = :ses",
        "UPDATE customers SET email = 'x' WHERE id = :cus",
        "UPDATE events SET refundable = false WHERE id = :evt",
        "SELECT count(*) FROM support_cases",
        "SELECT count(*) FROM approval_requests",
    ],
)
async def test_the_server_refuses_everything_else(world: World, statement: str) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        async with world.as_role.begin() as conn:
            await conn.execute(text(statement), world.ids)
