"""Usuarios de `scripts/grant_aurora_iam_users.py` contra PostgreSQL real (13.7, tercera parte).

Cada servicio hace lo suyo con los adaptadores reales y el servidor rechaza lo demás.

    docker compose up -d
    uv run alembic -c packages/genaipocs_core/alembic.ini upgrade head
    uv run pytest -m integration evals/tests/test_grant_aurora_integration.py
"""

import importlib.util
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
from genaipocs_core.adapters.postgres.outbox import PostgresCaseIntakeStore, PostgresOutboxStore
from genaipocs_core.config import get_settings
from genaipocs_core.domain import CaseStatus, Specialist
from genaipocs_core.ports.approvals import ApprovalRequest, ApprovalStatus
from genaipocs_core.ports.cases import CaseRecord
from genaipocs_core.ports.intake import CaseSubmission
from genaipocs_core.ports.outbox import OutboxEvent

pytestmark = pytest.mark.integration

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "grant_aurora_iam_users.py"
NOW = datetime.now(UTC)
type AsUser = Callable[[str], Awaitable[AsyncEngine]]


@pytest.fixture
def run_id() -> str:
    return uuid.uuid4().hex[:12]


@pytest.fixture
async def as_user(run_id: str) -> AsyncIterator[AsUser]:
    """Conexiones con un rol recién creado que solo tiene los GRANT de ese usuario."""
    spec = importlib.util.spec_from_file_location("grant_aurora", SCRIPT)
    assert spec is not None and spec.loader is not None
    grant = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(grant)

    settings = get_settings().postgres
    if settings.auth != "password" or settings.host not in ("127.0.0.1", "localhost"):
        pytest.skip("Crea y borra roles: solo contra el PostgreSQL local de Docker.")
    admin = create_engine(settings, application_name="integration-tests")
    roles: list[str] = []

    async with AsyncExitStack() as stack:

        async def connect(user: str) -> AsyncEngine:
            role = f"it_{user}_{run_id}"
            async with admin.begin() as conn:
                await conn.execute(text(f"CREATE ROLE {role} NOLOGIN"))
                await conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {role}"))
                for privilege in grant.USER_GRANTS[user]:
                    await conn.execute(text(f"GRANT {privilege} TO {role}"))
            roles.append(role)
            engine = create_engine(settings, application_name="integration-tests-role")

            @event.listens_for(engine.sync_engine, "begin")
            def _set_role(connection) -> None:  # type: ignore[no-untyped-def]
                connection.exec_driver_sql(f"SET LOCAL ROLE {role}")

            stack.push_async_callback(engine.dispose)
            return engine

        yield connect

    async with admin.begin() as conn:
        for sql in (
            "DELETE FROM outbox_events WHERE topic LIKE :prefix",
            "DELETE FROM case_submissions WHERE case_id LIKE :prefix",
            "DELETE FROM support_cases WHERE id LIKE :prefix",
            "DELETE FROM approval_requests WHERE id LIKE :prefix",
        ):
            await conn.execute(text(sql), {"prefix": f"it-{run_id}%"})
        for role in roles:
            await conn.execute(text(f"DROP OWNED BY {role}"))
            await conn.execute(text(f"DROP ROLE {role}"))
    await admin.dispose()


async def test_a_web_case_crosses_every_service_with_its_own_user(
    as_user: AsUser, run_id: str
) -> None:
    """edge da de alta el caso, el triaje lo crea, worker-cases lo cierra y el relay publica."""
    case_id = topic = f"it-{run_id}"
    edge = create_session_factory(await as_user("edge"))
    triage = PostgresCaseStore(create_session_factory(await as_user("worker_triage")))
    worker = PostgresCaseStore(create_session_factory(await as_user("worker_cases")))
    relay = PostgresOutboxStore(create_session_factory(await as_user("worker_relay")))

    intake = PostgresCaseIntakeStore(edge)
    submission = CaseSubmission(
        customer_id=f"cus_{run_id}",
        idempotency_key="web-form-0001",
        request_hash="h",
        case_id=case_id,
        email_id=case_id,
        created_at=NOW,
    )
    _, created = await intake.submit(submission, OutboxEvent(topic, {"step": "edge"}))
    _, repeated = await intake.submit(submission, OutboxEvent(topic, {"step": "edge"}))
    assert (created, repeated) == (True, False)

    received = CaseRecord(
        case_id=case_id,
        email_id=case_id,
        customer_id=submission.customer_id,
        specialist=None,
        status=CaseStatus.RECEIVED,
        envelope=None,
        created_at=NOW,
        updated_at=NOW,
    )
    assert await triage.create(received)
    triaged = replace(received, specialist=Specialist.REFUNDS, status=CaseStatus.TRIAGED)
    assert await triage.transition(
        case_id, CaseStatus.RECEIVED, triaged, events=[OutboxEvent(topic, {"step": "triage"})]
    )
    closed = replace(triaged, status=CaseStatus.RESOLVED, outcome={"ok": True})
    assert await worker.transition(
        case_id, CaseStatus.TRIAGED, closed, events=[OutboxEvent(topic, {"step": "cases"})]
    )

    pending = await relay.claim(limit=10, lease_seconds=30, topic_prefix=topic)
    assert [e.payload["step"] for e in pending] == ["edge", "triage", "cases"]
    await relay.release(pending[0].id, error="x", retry_in_seconds=0)
    await relay.mark_published([e.id for e in pending])
    assert await relay.backlog(topic_prefix=topic) == 0

    seen = await PostgresCaseStore(edge).get(case_id)
    assert seen is not None and seen.status is CaseStatus.RESOLVED


async def test_specialists_ask_for_the_approval_but_do_not_decide(
    as_user: AsUser, run_id: str
) -> None:
    store = PostgresApprovalStore(create_session_factory(await as_user("agent_refunds")))
    request = ApprovalRequest(
        id=f"it-{run_id}",
        tool="request_refund",
        arguments=f'{{"order_id": "{run_id}"}}',
        customer_id="cus_it",
        summary="Reembolso de prueba",
        reason="test",
        created_at=NOW,
        expires_at=NOW + timedelta(hours=1),
    )
    await store.add(request)
    assert await store.find_open(request.fingerprint) is not None
    approved = replace(request, status=ApprovalStatus.APPROVED, reviewer="ops", decided_at=NOW)
    with pytest.raises(DBAPIError, match="permission denied"):
        await store.transition(request.id, ApprovalStatus.PENDING, approved)


@pytest.mark.parametrize(
    ("user", "statement"),
    [
        ("edge", "SELECT payload FROM outbox_events"),
        ("edge", "UPDATE support_cases SET status = 'resolved'"),
        ("edge", "SELECT count(*) FROM customers"),
        ("worker_triage", "SELECT payload FROM outbox_events"),
        ("worker_triage", "SELECT count(*) FROM approval_requests"),
        ("worker_cases", "INSERT INTO support_cases (id) VALUES ('x')"),
        ("worker_cases", "SELECT count(*) FROM approval_requests"),
        ("worker_cases", "DELETE FROM support_cases"),
        ("worker_relay", "SELECT count(*) FROM support_cases"),
        ("worker_relay", "INSERT INTO outbox_events (topic, payload) VALUES ('x', '{}')"),
        ("worker_relay", "UPDATE outbox_events SET payload = '{}'"),
        ("agent_refunds", "SELECT count(*) FROM support_cases"),
    ],
)
async def test_the_server_refuses_everything_else(
    as_user: AsUser, user: str, statement: str
) -> None:
    engine = await as_user(user)
    with pytest.raises(DBAPIError, match="permission denied"):
        async with engine.begin() as conn:
            await conn.execute(text(statement))
