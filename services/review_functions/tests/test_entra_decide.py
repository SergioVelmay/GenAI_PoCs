"""`decide` con Entra ID delante (14 B.7): sin clave de función y quién decide sale del token."""

from __future__ import annotations

import base64
import importlib.util
import inspect
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import azure.functions as func
import pytest

from review_functions.handlers import REVIEWER_ROLE, reviewer_from_principal
from review_functions.orchestration import DECISION_EVENT

APP_DIR = Path(__file__).resolve().parents[1]
OID_CLAIM = "http://schemas.microsoft.com/identity/claims/objectidentifier"
ROLE_CLAIM = "http://schemas.microsoft.com/ws/2008/06/identity/claims/role"


def _principal(*roles: str, oid: str | None = "11111111-2222-3333-4444-555555555555") -> str:
    """La cabecera X-MS-CLIENT-PRINCIPAL que pone la autenticación de App Service."""
    claims = [{"typ": ROLE_CLAIM, "val": role} for role in roles]
    if oid:
        claims.append({"typ": OID_CLAIM, "val": oid})
    body = {"auth_typ": "aad", "claims": claims, "name_typ": "name", "role_typ": ROLE_CLAIM}
    return base64.b64encode(json.dumps(body).encode()).decode()


def test_the_reviewer_is_the_oid_of_a_token_with_the_role() -> None:
    assert reviewer_from_principal(_principal(REVIEWER_ROLE)) == (
        "entra:11111111-2222-3333-4444-555555555555"
    )


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "no-es-base64!",
        base64.b64encode(b"[]").decode(),
        _principal(),
        _principal("Otro.Rol"),
        _principal(REVIEWER_ROLE, oid=None),
    ],
)
def test_no_role_or_a_malformed_principal_is_nobody(header: str | None) -> None:
    assert reviewer_from_principal(header) is None


def _load_app(monkeypatch: pytest.MonkeyPatch, mode: str) -> ModuleType:
    monkeypatch.setenv("REVIEW_DECIDE_AUTH", mode)
    spec = importlib.util.spec_from_file_location(f"review_app_{mode}", APP_DIR / "function_app.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _decide(module: ModuleType) -> Any:
    [decide] = [f for f in module.app.get_functions() if f.get_function_name() == "decide"]
    return inspect.unwrap(decide.get_user_function()), decide


class FakeStatus:
    runtime_status = "Running"


class FakeClient:
    def __init__(self) -> None:
        self.raised: list[tuple[str, str, Any]] = []

    async def get_status(self, instance_id: str) -> FakeStatus:
        return FakeStatus()

    async def raise_event(self, instance_id: str, event_name: str, event_data: Any = None) -> None:
        self.raised.append((instance_id, event_name, event_data))


def _request(headers: dict[str, str] | None = None) -> func.HttpRequest:
    body = json.dumps({"reviewer": "ops-suplantado", "approve": True}).encode()
    return func.HttpRequest(
        "POST",
        "/api/reviews/case_eml_1",
        body=body,
        headers=headers or {},
        route_params={"case_id": "case_eml_1"},
    )


def test_with_entra_the_function_needs_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    _, function = _decide(_load_app(monkeypatch, "entra"))
    [http] = [b.get_dict_repr() for b in function.get_bindings() if b.type == "httpTrigger"]
    auth_level = http["authLevel"]
    assert str(getattr(auth_level, "value", auth_level)).lower() == "anonymous"


async def test_with_entra_the_reviewer_comes_from_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    decide, _ = _decide(_load_app(monkeypatch, "entra"))
    client = FakeClient()

    response = await decide(_request({"x-ms-client-principal": _principal(REVIEWER_ROLE)}), client)

    assert response.status_code == 202
    assert client.raised == [
        (
            "case_eml_1",
            DECISION_EVENT,
            {"reviewer": "entra:11111111-2222-3333-4444-555555555555", "approve": True},
        )
    ]


@pytest.mark.parametrize("headers", [None, {"x-ms-client-principal": _principal("Otro.Rol")}])
async def test_with_entra_no_role_means_403(
    monkeypatch: pytest.MonkeyPatch, headers: dict[str, str] | None
) -> None:
    decide, _ = _decide(_load_app(monkeypatch, "entra"))
    client = FakeClient()

    response = await decide(_request(headers), client)

    assert response.status_code == 403
    assert client.raised == []


async def test_with_the_key_the_body_says_who_decides(monkeypatch: pytest.MonkeyPatch) -> None:
    # Sin Entra delante, la cabecera del principal no es de fiar: se ignora.
    decide, _ = _decide(_load_app(monkeypatch, "key"))
    client = FakeClient()

    await decide(_request({"x-ms-client-principal": _principal(REVIEWER_ROLE)}), client)

    assert client.raised[0][2]["reviewer"] == "ops-suplantado"


def test_an_unknown_auth_mode_does_not_start(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="REVIEW_DECIDE_AUTH"):
        _load_app(monkeypatch, "none")
