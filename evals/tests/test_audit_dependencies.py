"""`scripts/audit_dependencies.py`: la política de vulnerabilidades aceptadas (S.6)."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "audit_dependencies.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("audit_dependencies", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # las dataclasses del script buscan su módulo aquí
    spec.loader.exec_module(module)
    return module


audit = _load()


def _vuln(package: str, *, fix: list[str]) -> dict[str, Any]:
    return {
        "dependency": {"name": package, "version": "1.0"},
        "id": f"GHSA-{package}",
        "summary": "x",
        "fix_versions": fix,
    }


def test_an_unknown_package_blocks() -> None:
    items = audit.findings({"vulnerabilities": [_vuln("leftpad", fix=[])]})
    assert [f.package for f in audit.blocking(items)] == ["leftpad"]


def test_until_fixed_blocks_once_a_fix_exists() -> None:
    items = audit.findings(
        {"vulnerabilities": [_vuln("orjson", fix=[]), _vuln("orjson", fix=["9.9.9"])]}
    )
    assert [f.fixed for f in audit.blocking(items)] == [True]


def test_accepted_packages_do_not_block_even_with_a_fix() -> None:
    items = audit.findings({"vulnerabilities": [_vuln("filelock", fix=["4.3.0"])]})
    assert audit.blocking(items) == []


def test_every_accepted_package_has_a_reason() -> None:
    reasons = {**audit.UNTIL_FIXED, **audit.ACCEPTED}
    assert reasons and all(len(reason) > 20 for reason in reasons.values())
