"""`scripts/grant_alloydb_users.py`: permisos de mínimo privilegio en AlloyDB (15.6)."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "grant_alloydb_users.py"
USER = "genaipocs-dev-ticketing@genaipocs-test.iam"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("grant_alloydb_users", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


grant = _load()


def test_ticketing_writes_only_what_its_repositories_change() -> None:
    sql = grant.statements("ticketing", USER, "postgres")
    assert sql == [
        f'GRANT CONNECT ON DATABASE "postgres" TO "{USER}"',
        f'GRANT USAGE ON SCHEMA public TO "{USER}"',
        f'GRANT SELECT ON venues, events, sessions, customers, orders, refunds TO "{USER}"',
        f'GRANT INSERT ON orders, refunds TO "{USER}"',
        f'GRANT UPDATE (status) ON orders TO "{USER}"',
        f'GRANT UPDATE (available) ON sessions TO "{USER}"',
    ]


def test_no_service_can_delete_or_take_everything() -> None:
    for service in grant.SERVICE_GRANTS:
        joined = " ".join(grant.statements(service, USER, "postgres")).upper()
        for forbidden in ("DELETE", "TRUNCATE", "ALL TABLES", "ALL PRIVILEGES", "CREATE", "ALTER"):
            assert forbidden not in joined


@pytest.mark.parametrize(
    ("user", "database"),
    [
        ('x"; DROP TABLE orders; --@genaipocs-test.iam', "postgres"),
        ("genaipocs-dev-ticketing@genaipocs-test.iam.gserviceaccount.com", "postgres"),
        ("sergio@genaipocs.example", "postgres"),  # una persona entra como administradora, no aquí
        (USER, 'postgres"; --'),
    ],
)
def test_names_that_could_break_the_sql_are_rejected(user: str, database: str) -> None:
    with pytest.raises(ValueError):
        grant.statements("ticketing", user, database)


def test_dry_run_by_default(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise AssertionError("sin --apply no se conecta")

    monkeypatch.setattr(grant, "create_engine", fail)
    grant.main(["--service", "ticketing", "--user", USER])
    assert "Dry-run" in capsys.readouterr().out
