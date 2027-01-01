"""A2A con tokens de STS (13.7): `A2A__IDENTITY=aws`, sin red ni nube y con cuentas ficticias."""

from __future__ import annotations

import time
from typing import Any

import httpx
import pytest
from fastmcp.server.auth.providers.jwt import JWTVerifier
from joserfc import jwt
from joserfc.jwk import RSAKey

from genaipocs_core.config import A2ASettings, Settings
from genaipocs_core.domain import Specialist
from genaipocs_mcp.auth import StrictJWTVerifier
from genaipocs_mcp.aws import StsJWTVerifier
from orchestrator import bootstrap
from orchestrator.remote import (
    CallerPolicy,
    build_verifier,
    caller_policy,
    create_specialist_app,
)
from orchestrator.specialists import build_specialists
from orchestrator.testing import local_world

ORCHESTRATOR = "arn:aws:iam::000000000000:role/genaipocs-dev-orchestrator-task"
ISSUER = "https://11111111-aaaa-bbbb-cccc-222222222222.tokens.sts.global.api.aws"
AWS = A2ASettings(
    identity="aws",
    issuer=ISSUER,
    jwks_uri=f"{ISSUER}/.well-known/jwks.json",
    allowed_callers=[ORCHESTRATOR],
)
REFUNDS = "api://genaipocs-agents/refunds"
URL = "http://agent-refunds.genaipocs.internal:8000"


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
    payload = {"iss": ISSUER, "aud": REFUNDS, "sub": ORCHESTRATOR, "iat": now, "exp": now + 300}
    return jwt.encode({"alg": "RS256", "kid": "k1"}, {**payload, **claims}, key)


async def _call(token: str | None) -> int:
    agent = build_specialists(local_world([]).deps)[Specialist.REFUNDS]
    app = create_specialist_app(
        agent, public_url=URL, verifier=build_verifier(AWS, "refunds"), policy=caller_policy(AWS)
    )
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(transport=transport, base_url=URL, headers=headers) as http:
        return (await http.post("/a2a", json={})).status_code


async def test_only_the_orchestrator_role_is_accepted(key: RSAKey) -> None:
    # 200 con un error JSON-RPC (cuerpo vacío): la autenticación ha pasado.
    assert await _call(_token(key)) == 200
    assert await _call(None) == 401
    other = "arn:aws:iam::000000000000:role/genaipocs-dev-mcp-gateway-task"
    assert await _call(_token(key, sub=other)) == 403
    assert await _call(_token(key, sub=f"{ORCHESTRATOR}-2")) == 403


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({"aud": "api://genaipocs-agents/creative"}, id="aud de otro especialista"),
        pytest.param({"aud": [REFUNDS, "api://genaipocs-agents/creative"]}, id="varios aud"),
        pytest.param({"iss": ISSUER.replace("aaaa", "ffff")}, id="emisor de otra cuenta"),
        pytest.param({"exp": int(time.time()) - 120}, id="caducado"),
    ],
)
async def test_invalid_tokens_are_rejected(key: RSAKey, claims: dict[str, Any]) -> None:
    assert await _call(_token(key, **claims)) == 401


async def test_forged_signature_is_rejected(key: RSAKey) -> None:
    assert await _call(_token(RSAKey.generate_key(2048))) == 401


def test_aws_needs_role_arns_and_the_sts_issuer() -> None:
    assert caller_policy(AWS) == CallerPolicy(frozenset({ORCHESTRATOR}), scope=None)
    for callers in (["svc-orchestrator"], [], ["arn:aws:iam::000000000000:role/*"]):
        with pytest.raises(ValueError, match="ARN"):
            caller_policy(A2ASettings(identity="aws", allowed_callers=callers))
    with pytest.raises(ValueError, match="STS"):
        build_verifier(A2ASettings(identity="aws"), "refunds")


def test_dev_and_gcp_keep_their_verifier() -> None:
    assert type(build_verifier(AWS, "refunds")) is StsJWTVerifier
    gcp = A2ASettings(identity="gcp")
    entra = A2ASettings(jwks_uri="https://example.com/jwks")
    assert type(build_verifier(gcp, "refunds")) is StrictJWTVerifier
    assert type(build_verifier(entra, "refunds")) is StrictJWTVerifier


async def test_orchestrator_asks_sts_for_one_token_per_specialist(
    key: RSAKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[str, dict[str, str]]] = []

    def fetcher(_: object) -> Any:
        def fetch(audience: str, tags: dict[str, str]) -> str:
            asked.append((audience, tags))
            return _token(key, aud=audience)

        return fetch

    monkeypatch.setattr(bootstrap, "web_identity_token_fetcher", fetcher)
    source = bootstrap.a2a_token_source(Settings(_env_file=None, a2a=AWS), Specialist.REFUNDS)

    assert await source() == await source()  # En caché hasta un minuto antes de caducar.
    assert asked == [(REFUNDS, {})]
