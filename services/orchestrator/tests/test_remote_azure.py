"""A2A con tokens de Entra ID (14 B): `A2A__IDENTITY=azure`, sin red ni nube y con IDs ficticios."""

from __future__ import annotations

import time
from typing import Any

import httpx
import pytest
from fastmcp.server.auth.providers.jwt import JWTVerifier
from joserfc import jwt
from joserfc.jwk import RSAKey

from genaipocs_core.adapters.entra_tokens import managed_identity_token_fetcher
from genaipocs_core.config import A2ASettings, Settings
from genaipocs_core.domain import Specialist
from orchestrator import bootstrap
from orchestrator.remote import (
    CallerPolicy,
    build_verifier,
    caller_policy,
    create_specialist_app,
)
from orchestrator.specialists import build_specialists
from orchestrator.testing import local_world

TENANT = "11111111-aaaa-bbbb-cccc-222222222222"
ORCHESTRATOR = "33333333-aaaa-bbbb-cccc-444444444444"
OTHER = "55555555-aaaa-bbbb-cccc-666666666666"
ISSUER = f"https://sts.windows.net/{TENANT}/"
ROLE = "cases:handle"
AZURE = A2ASettings(
    identity="azure",
    issuer=ISSUER,
    jwks_uri=f"https://login.microsoftonline.com/{TENANT}/discovery/keys",
    allowed_callers=[ORCHESTRATOR],
    managed_identity_client_id="77777777-aaaa-bbbb-cccc-888888888888",
)
REFUNDS = "api://genaipocs-agents/refunds"
URL = "https://ca-a2a-refunds.internal.genaipocs.example"


@pytest.fixture
def key(monkeypatch: pytest.MonkeyPatch) -> RSAKey:
    private = RSAKey.generate_key(2048)
    public = {**private.as_dict(private=False), "kid": "k1", "alg": "RS256", "use": "sig"}

    async def fetch(self: JWTVerifier) -> dict[str, Any]:
        return {"keys": [public]}

    monkeypatch.setattr(JWTVerifier, "_fetch_jwks", fetch)
    return private


def _token(key: RSAKey, **claims: Any) -> str:
    now = int(time.time())
    payload = {
        "iss": ISSUER,
        "aud": REFUNDS,
        "sub": ORCHESTRATOR,
        "oid": ORCHESTRATOR,
        "roles": [ROLE],
        "iat": now,
        "exp": now + 300,
    }
    merged = {name: value for name, value in {**payload, **claims}.items() if value is not None}
    return jwt.encode({"alg": "RS256", "kid": "k1"}, merged, key)


async def _call(token: str | None) -> int:
    agent = build_specialists(local_world([]).deps)[Specialist.REFUNDS]
    app = create_specialist_app(
        agent,
        public_url=URL,
        verifier=build_verifier(AZURE, "refunds"),
        policy=caller_policy(AZURE),
    )
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(transport=transport, base_url=URL, headers=headers) as http:
        return (await http.post("/a2a", json={})).status_code


async def test_the_orchestrator_identity_with_the_role_is_accepted(key: RSAKey) -> None:
    # 200 con un error JSON-RPC (cuerpo vacío): la autenticación ha pasado.
    assert await _call(_token(key)) == 200
    assert await _call(None) == 401


@pytest.mark.parametrize(
    "claims",
    [
        # Entra da token a cualquier aplicación del tenant, aunque no tenga el rol asignado.
        pytest.param({"roles": None}, id="sin rol"),
        pytest.param({"roles": ["cases:read"]}, id="otro rol"),
        pytest.param({"roles": ROLE}, id="rol que no es una lista"),
        # Un permiso delegado (token de un usuario) no vale como permiso de aplicación.
        pytest.param({"roles": None, "scp": ROLE}, id="scope delegado"),
        pytest.param({"scp": "user_impersonation"}, id="token de usuario con el rol"),
        pytest.param({"oid": OTHER}, id="otra identidad con el rol"),
        pytest.param({"oid": None}, id="sin oid"),
    ],
)
async def test_role_and_caller_are_both_required(key: RSAKey, claims: dict[str, Any]) -> None:
    assert await _call(_token(key, **claims)) == 403


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({"aud": "api://genaipocs-agents/creative"}, id="aud de otro especialista"),
        pytest.param({"iss": ISSUER.replace("aaaa", "ffff")}, id="otro tenant"),
        pytest.param({"exp": int(time.time()) - 120}, id="caducado"),
    ],
)
async def test_invalid_tokens_are_rejected(key: RSAKey, claims: dict[str, Any]) -> None:
    assert await _call(_token(key, **claims)) == 401


async def test_forged_signature_is_rejected(key: RSAKey) -> None:
    assert await _call(_token(RSAKey.generate_key(2048))) == 401


def test_azure_needs_object_ids_and_the_issuer_of_one_tenant() -> None:
    expected = CallerPolicy(frozenset({ORCHESTRATOR}), claim="oid", scope=None, role=ROLE)
    assert caller_policy(AZURE) == expected
    for callers in (["svc-orchestrator"], [], ["*"]):
        with pytest.raises(ValueError, match="object ID"):
            caller_policy(AZURE.model_copy(update={"allowed_callers": callers}))
    for issuer in ("https://sts.windows.net/common/", "https://auth.genaipocs.local"):
        with pytest.raises(ValueError, match="tenant"):
            build_verifier(AZURE.model_copy(update={"issuer": issuer}), "refunds")
    with pytest.raises(ValueError, match="A2A__JWKS_URI"):
        build_verifier(AZURE.model_copy(update={"jwks_uri": ""}), "refunds")


async def test_orchestrator_asks_entra_for_one_token_per_specialist(
    key: RSAKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[str, str]] = []

    def fetcher(client_id: str) -> Any:
        def fetch(audience: str) -> str:
            asked.append((client_id, audience))
            return _token(key, aud=audience)

        return fetch

    monkeypatch.setattr(bootstrap, "managed_identity_token_fetcher", fetcher)
    source = bootstrap.a2a_token_source(Settings(_env_file=None, a2a=AZURE), Specialist.REFUNDS)

    assert await source() == await source()  # En caché hasta un minuto antes de caducar.
    assert asked == [(AZURE.managed_identity_client_id, REFUNDS)]


def test_the_managed_identity_is_mandatory_in_the_orchestrator() -> None:
    with pytest.raises(ValueError, match="A2A__MANAGED_IDENTITY_CLIENT_ID"):
        managed_identity_token_fetcher("")


def test_the_fetcher_asks_for_the_assigned_roles(monkeypatch: pytest.MonkeyPatch) -> None:
    identity = pytest.importorskip("azure.identity")
    asked: list[tuple[str, str]] = []

    class FakeCredential:
        def __init__(self, *, client_id: str) -> None:
            self._client_id = client_id

        def get_token(self, scope: str) -> Any:
            asked.append((self._client_id, scope))
            return type("Token", (), {"token": "jwt"})()

    monkeypatch.setattr(identity, "ManagedIdentityCredential", FakeCredential)
    assert managed_identity_token_fetcher("client")(REFUNDS) == "jwt"
    assert asked == [("client", f"{REFUNDS}/.default")]
