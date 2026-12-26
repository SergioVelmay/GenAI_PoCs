"""`scripts/grant_postgres_principal.py`: rol de solo lectura de una identidad (14 B.8a)."""

import importlib.util
import sys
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


@pytest.mark.parametrize(
    ("role", "object_id", "database"),
    [
        ("ca-rtvpg'; DROP TABLE knowledge_chunks; --", OID, "genaipocs"),
        ("Ca-Mayúsculas", OID, "genaipocs"),
        ("ca-rtvpg-x", "no-es-un-guid", "genaipocs"),
        ("ca-rtvpg-x", OID.upper(), "genaipocs"),
        ("ca-rtvpg-x", OID, 'genaipocs"; --'),
    ],
)
def test_names_that_could_break_the_sql_are_rejected(
    role: str, object_id: str, database: str
) -> None:
    with pytest.raises(ValueError):
        grant.validate(role, object_id, database)


def test_valid_names_pass() -> None:
    grant.validate("ca-rtvpg-genaipocs-dev-swc-002", OID, "genaipocs")
