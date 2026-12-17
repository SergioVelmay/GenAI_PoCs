"""Identidad gestionada emulada en local (14 A.8): `scripts/local_identity_endpoint.py`, sin red."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "local_identity_endpoint.py"
SECRET = "s3cr3t-de-prueba-0123"  # gitleaks:allow (valor de prueba, no es un secreto)
MONITOR = "https://monitor.azure.com"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("local_identity_endpoint", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _call(url: str, header: str | None = SECRET) -> tuple[int, dict[str, str], list[str]]:
    script = _script()
    asked: list[str] = []

    def get_token(audience: str) -> tuple[str, int]:
        asked.append(audience)
        return "tok", 1_900_000_000

    headers = {} if header is None else {"x-identity-header": header}
    status, body = script.token_response(
        url, headers, secret=SECRET, allowed=frozenset({MONITOR}), get_token=get_token
    )
    return status, body, asked


@pytest.mark.parametrize("resource", [MONITOR, f"{MONITOR}/", f"{MONITOR}/.default"])
def test_gives_a_monitor_token_in_the_app_service_format(resource: str) -> None:
    status, body, asked = _call(f"/msi/token?api-version=2019-08-01&resource={resource}")

    assert status == 200 and asked == [MONITOR]
    assert body == {
        "access_token": "tok",
        "expires_on": "1900000000",
        "resource": resource,
        "token_type": "Bearer",
    }


@pytest.mark.parametrize("header", [None, "", "otro-secreto-cualquiera"])
def test_without_the_secret_header_there_is_no_token(header: str | None) -> None:
    status, _, asked = _call(f"/msi/token?resource={MONITOR}", header)

    assert status == 401 and asked == []


@pytest.mark.parametrize(
    "resource", ["https://management.azure.com", "https://vault.azure.net", ""]
)
def test_only_the_allowed_audiences(resource: str) -> None:
    status, _, asked = _call(f"/msi/token?resource={resource}")

    assert status == 403 and asked == []


def test_other_paths_are_not_served() -> None:
    status, _, asked = _call(f"/metadata/identity/oauth2/token?resource={MONITOR}")

    assert status == 404 and asked == []
