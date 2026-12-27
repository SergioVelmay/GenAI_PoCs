"""`scripts/grant_postgres_principal.py`: rol de mínimo privilegio de una identidad (14 B.8)."""

import importlib.util
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "grant_postgres_principal.py"
OID = "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("grant_postgres_principal", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


grant = _load()


def test_the_principal_is_created_only_once() -> None:
    statement = grant.principal_statement("ca-rtvpg-genaipocs-dev-swc-002", OID)
    assert "pgaadauth_create_principal_with_oid('ca-rtvpg-genaipocs-dev-swc-002'" in statement
    assert f"'{OID}', 'service', false, false" in statement  # ni admin ni MFA
    assert "WHERE NOT EXISTS (SELECT 1 FROM pg_roles" in statement


def test_grants_are_read_only() -> None:
    statements = grant.grant_statements("ca-rtvpg-x", "genaipocs")
    assert statements == [
        'GRANT CONNECT ON DATABASE "genaipocs" TO "ca-rtvpg-x"',
        'GRANT USAGE ON SCHEMA public TO "ca-rtvpg-x"',
        'GRANT SELECT ON ALL TABLES IN SCHEMA public TO "ca-rtvpg-x"',
    ]
    joined = " ".join(statements).upper()
    for verb in ("INSERT", "UPDATE", "DELETE", "CREATE", "ALL PRIVILEGES"):
        assert verb not in joined


def test_ticketing_writes_only_what_its_repositories_change() -> None:
    statements = grant.grant_statements("ca-tkt-x", "genaipocs", "ticketing")
    assert statements[2:] == [
        'GRANT SELECT ON venues, events, sessions, customers, orders, refunds TO "ca-tkt-x"',
        'GRANT INSERT ON orders, refunds TO "ca-tkt-x"',
        'GRANT UPDATE (status) ON orders TO "ca-tkt-x"',
        'GRANT UPDATE (available) ON sessions TO "ca-tkt-x"',
    ]
    joined = " ".join(statements)
    for forbidden in ("ALL TABLES", "DELETE", "support_cases", "approval_requests", "TRUNCATE"):
        assert forbidden not in joined


@pytest.mark.parametrize(
    ("role", "resource_group", "database"),
    [
        ("ca-rtvpg'; DROP TABLE knowledge_chunks; --", "rg-x", "genaipocs"),
        ("Ca-Mayúsculas", "rg-x", "genaipocs"),
        ("ca-rtvpg-x", "rg-x & calc", "genaipocs"),
        ("ca-rtvpg-x", "rg-x", 'genaipocs"; --'),
    ],
)
def test_names_that_could_break_the_sql_or_the_cli_are_rejected(
    role: str, resource_group: str, database: str
) -> None:
    with pytest.raises(ValueError):
        grant.validate_names(role, resource_group, database)


def test_valid_names_and_object_id_pass() -> None:
    grant.validate_names("ca-rtvpg-genaipocs-dev-swc-002", "rg-genaipocs-dev", "genaipocs")
    grant.validate_object_id(OID)
    for wrong in ("", "no-es-un-guid", OID.upper()):
        with pytest.raises(ValueError):
            grant.validate_object_id(wrong)


@pytest.mark.parametrize("directory", ["", "C:\\Users\\x\\.azure", "/home/x/.azure"])
def test_the_default_azure_profile_is_refused_without_calling_az(directory: str) -> None:
    def cli(args: Sequence[str]) -> str:
        raise AssertionError("no debe llamar a az")

    with pytest.raises(RuntimeError, match="AZURE_CONFIG_DIR"):
        grant.check_profile({"AZURE_CONFIG_DIR": directory}, cli)


def test_the_isolated_profile_needs_an_active_subscription() -> None:
    environ = {"AZURE_CONFIG_DIR": "C:\\Users\\x\\.azure-genaipocs"}
    grant.check_profile(environ, lambda _: "Enabled")
    with pytest.raises(RuntimeError, match="no está activa"):
        grant.check_profile(environ, lambda _: "Disabled")


def test_the_object_id_comes_from_the_app_name() -> None:
    calls: list[Sequence[str]] = []

    def cli(args: Sequence[str]) -> str:
        calls.append(args)
        return OID

    assert grant.identity_of("ca-rtvpg-x", "rg-x", cli) == OID
    assert list(calls[0][:6]) == ["containerapp", "show", "-n", "ca-rtvpg-x", "-g", "rg-x"]


def test_dry_run_prints_the_sql_without_the_object_id(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(grant, "check_profile", lambda environ: None)
    monkeypatch.setattr(grant, "identity_of", lambda app, resource_group: OID)
    grant.main(["--app", "ca-rtvpg-x", "--resource-group", "rg-x"])
    out = capsys.readouterr().out
    assert "pgaadauth_create_principal_with_oid('ca-rtvpg-x', '<object-id>'" in out
    assert OID not in out
