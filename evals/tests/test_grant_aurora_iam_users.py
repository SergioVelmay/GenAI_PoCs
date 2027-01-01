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
        assert script.USER_GRANTS[user] == ("SELECT, INSERT, UPDATE ON approval_requests",)


def test_users_match_the_ones_terraform_allows_to_connect() -> None:
    terraform = (ROOT / "infra/terraform/aws/services_agents.tf").read_text(encoding="utf-8")
    agents = re.search(r"a2a_agents\s*=\s*\{([^}]*)\}", terraform)
    assert agents is not None
    names = re.findall(r"(\w+)\s*=", agents.group(1))
    assert set(script.USER_GRANTS) == {"ticketing_api", *(f"agent_{name}" for name in names)}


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
