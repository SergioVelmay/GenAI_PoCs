"""Perfiles de los agentes de `scripts/grant_postgres_principal.py`, contra PostgreSQL real (14 B).

Cada papel puede hacer lo suyo con los adaptadores reales y el servidor rechaza lo demás.

    docker compose up -d
    uv run alembic -c packages/genaipocs_core/alembic.ini upgrade head
    uv run pytest -m integration evals/tests/test_grant_agents_integration.py
"""

import importlib.util
import sys
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from genaipocs_core.adapters.postgres import create_engine, create_session_factory
from genaipocs_core.adapters.postgres.approvals import PostgresApprovalStore
from genaipocs_core.adapters.postgres.cases import PostgresCaseStore
from genaipocs_core.adapters.postgres.outbox import PostgresOutboxStore
from genaipocs_core.config import get_settings
from genaipocs_core.domain import CaseStatus, Specialist
from genaipocs_core.ports.approvals import ApprovalRequest, ApprovalStatus
from genaipocs_core.ports.cases import CaseRecord
from genaipocs_core.ports.outbox import OutboxEvent

pytestmark = pytest.mark.integration

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "grant_postgres_principal.py"
NOW = datetime.now(UTC)
type AsRole = Callable[[str], Awaitable[AsyncEngine]]


@pytest.fixture
def run_id() -> str:
    return uuid.uuid4().hex[:12]


@pytest.fixture
async def as_role(run_id: str) -> AsyncIterator[AsRole]:
    """Conexiones con un rol recién creado que solo tiene los GRANT de su perfil."""
    spec = importlib.util.spec_from_file_location("grant_agents", SCRIPT)
    assert spec is not None and spec.loader is not None
    grant = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = grant
    spec.loader.exec_module(grant)

    settings = get_settings().postgres
    if settings.auth != "password" or settings.host not in ("127.0.0.1", "localhost"):
        pytest.skip("Crea y borra roles: solo contra el PostgreSQL local de Docker.")
    admin = create_engine(settings, application_name="integration-tests")
    roles: list[str] = []

    async with AsyncExitStack() as stack:

        async def connect(profile: str) -> AsyncEngine:
            role = f"it-{profile}-{run_id}"
            async with admin.begin() as conn:
                await conn.execute(text(f'CREATE ROLE "{role}" NOLOGIN'))
                for statement in grant.grant_statements(role, settings.database, profile):
                    await conn.execute(text(statement))
            roles.append(role)
            engine = create_engine(settings, application_name="integration-tests-role")

            @event.listens_for(engine.sync_engine, "begin")
            def _set_role(connection) -> None:  # type: ignore[no-untyped-def]
                connection.exec_driver_sql(f'SET LOCAL ROLE "{role}"')

            stack.push_async_callback(engine.dispose)
            return engine

        yield connect

    async with admin.begin() as conn:
        for sql in (
            "DELETE FROM outbox_events WHERE topic LIKE :prefix",
            "DELETE FROM support_cases WHERE id LIKE :prefix",
            "DELETE FROM approval_requests WHERE id LIKE :prefix",
        ):
            await conn.execute(text(sql), {"prefix": f"it-{run_id}%"})
        for role in roles:
            await conn.execute(text(f'DROP OWNED BY "{role}"'))
            await conn.execute(text(f'DROP ROLE "{role}"'))
    await admin.dispose()


def _case(run_id: str) -> CaseRecord:
    return CaseRecord(
        case_id=f"it-{run_id}",
        email_id=f"it-{run_id}",
        customer_id="cus_it",
        specialist=Specialist.REFUNDS,
        status=CaseStatus.TRIAGED,
        envelope={"case_id": f"it-{run_id}"},
        created_at=NOW,
        updated_at=NOW,
    )


def _approval(run_id: str) -> ApprovalRequest:
    return ApprovalRequest(
        id=f"it-{run_id}",
        tool="request_refund",
        arguments=f'{{"order_id": "{run_id}"}}',
        customer_id="cus_it",
        summary="Reembolso de prueba",
        reason="test",
        created_at=NOW,
        expires_at=NOW + timedelta(hours=1),
    )


@pytest.mark.parametrize("profile", ["triage", "cases"])
async def test_workers_keep_their_cases_and_publish_the_outbox(
    as_role: AsRole, run_id: str, profile: str
) -> None:
    factory = create_session_factory(await as_role(profile))
    cases, outbox = PostgresCaseStore(factory), PostgresOutboxStore(factory)
    record, topic = _case(run_id), f"it-{run_id}"

    assert await cases.create(record, events=[OutboxEvent(topic, {"case_id": record.case_id})])
    closed = replace(record, status=CaseStatus.RESOLVED, outcome={"ok": True})
    assert await cases.transition(record.case_id, CaseStatus.TRIAGED, closed)
    pending = await outbox.claim(limit=10, lease_seconds=30, topic_prefix=topic)
    await outbox.release(pending[0].id, error="x", retry_in_seconds=0)
    await outbox.mark_published([pending[0].id])
    assert await outbox.backlog(topic_prefix=topic) == 0


async def test_specialists_ask_and_only_the_cases_worker_decides(
    as_role: AsRole, run_id: str
) -> None:
    request = _approval(run_id)
    specialist = PostgresApprovalStore(create_session_factory(await as_role("specialist")))
    await specialist.add(request)
    assert await specialist.find_open(request.fingerprint) is not None
    approved = replace(request, status=ApprovalStatus.APPROVED, reviewer="ops", decided_at=NOW)
    with pytest.raises(DBAPIError, match="permission denied"):
        await specialist.transition(request.id, ApprovalStatus.PENDING, approved)

    worker = PostgresApprovalStore(create_session_factory(await as_role("cases")))
    assert await worker.transition(request.id, ApprovalStatus.PENDING, approved)


@pytest.mark.parametrize(
    ("profile", "statement"),
    [
        ("specialist", "SELECT count(*) FROM support_cases"),
        ("specialist", "SELECT count(*) FROM outbox_events"),
        ("triage", "SELECT count(*) FROM approval_requests"),
        ("cases", "INSERT INTO approval_requests (id) VALUES ('x')"),
        ("cases", "UPDATE approval_requests SET arguments = '{}'"),
        ("cases", "DELETE FROM support_cases"),
        ("cases", "UPDATE outbox_events SET payload = '{}'"),
        ("cases", "SELECT count(*) FROM customers"),
        ("specialist", "SELECT count(*) FROM orders"),
    ],
)
async def test_the_server_refuses_everything_else(
    as_role: AsRole, profile: str, statement: str
) -> None:
    engine = await as_role(profile)
    with pytest.raises(DBAPIError, match="permission denied"):
        async with engine.begin() as conn:
            await conn.execute(text(statement))
