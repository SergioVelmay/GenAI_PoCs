"""`scripts/grant_aurora_iam_users.py`: un usuario de Aurora por servicio, con lo justo (13.7)."""

import importlib.util
import re
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "grant_aurora_iam_users.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("grant_aurora_iam_users", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load()


def test_every_user_gets_iam_and_no_password() -> None:
    for user in script.USER_GRANTS:
        sql = script.statements(user, "genaipocs")
        assert f"GRANT rds_iam TO {user}" in sql
        assert not re.search(r"PASSWORD|SUPERUSER|CREATEDB|CREATEROLE", " ".join(sql))


def test_nobody_can_delete_or_take_all_tables() -> None:
    for user in script.USER_GRANTS:
        sql = " ".join(script.statements(user, "genaipocs"))
        assert not re.search(r"DELETE|TRUNCATE|ALL TABLES|ALL PRIVILEGES", sql)


def test_agents_only_touch_the_approvals() -> None:
    for user in ("agent_refunds", "agent_creative", "agent_knowledge"):
        # Sin UPDATE: piden la aprobación, no la deciden.
        assert script.USER_GRANTS[user] == ("SELECT, INSERT ON approval_requests",)


def test_only_the_relay_reads_and_publishes_the_outbox() -> None:
    readers = {
        user
        for user, grants in script.USER_GRANTS.items()
        if any("outbox_events" in grant and grant != script._ADD_EVENT for grant in grants)
    }
    assert readers == {"worker_relay"}


def test_users_match_the_ones_terraform_allows_to_connect() -> None:
    def keys(file: str, local: str) -> list[str]:
        terraform = (ROOT / "infra/terraform/aws" / file).read_text(encoding="utf-8")
        block = re.search(local + r"\s*=\s*\{([^}]*)\}", terraform)
        assert block is not None
        return [name.replace("-", "_") for name in re.findall(r"([\w-]+)\s*=", block.group(1))]

    agents = [f"agent_{name}" for name in keys("services_agents.tf", "a2a_agents")]
    workers = keys("queue_workers.tf", "worker_commands")
    assert len(workers) == 3
    assert set(script.USER_GRANTS) == {"ticketing_api", "edge", *agents, *workers}


@pytest.mark.parametrize("name", ["x; DROP TABLE orders", "Mayus", "con-guion", ""])
def test_rejects_names_that_could_inject_sql(name: str) -> None:
    with pytest.raises(ValueError, match="no válido"):
        script.statements("ticketing_api", name)


def test_without_apply_it_only_prints(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fail(*args: object) -> None:
        raise AssertionError("no debe conectarse")

    monkeypatch.setattr(script, "apply", fail)
    script.main([])
    assert "Dry-run" in capsys.readouterr().out
