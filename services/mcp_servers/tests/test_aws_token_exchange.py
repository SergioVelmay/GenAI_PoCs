"""Fase 13.7: token por servidor en AWS con STS `GetWebIdentityToken` y Cognito de entrada.

Sin red: una clave RSA local hace de STS (mismos claims que documenta AWS) y el JWKS se sirve desde
memoria. Los servidores validan con el verificador de verdad. Cuentas ficticias.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from typing import Any

import pytest
from botocore.exceptions import ClientError
from fastmcp.server.auth.providers.jwt import JWTVerifier
from joserfc import jwt
from joserfc.jwk import RSAKey
from pydantic import ValidationError

from genaipocs_core.adapters.aws_sts import (
    STS_CLAIMS,
    WebIdentityTokenError,
    web_identity_token_fetcher,
)
from genaipocs_core.config import McpSettings, Settings, StsSettings
from genaipocs_mcp.auth import SERVER_SCOPES, StrictJWTVerifier, jwt_auth
from genaipocs_mcp.aws import StsGatewayVerifier, StsTokenExchanger

ACCOUNT = "000000000000"
GATEWAY_ROLE = f"arn:aws:iam::{ACCOUNT}:role/genaipocs-dev-mcp-gateway-task"
ISSUER = "https://11111111-aaaa-bbbb-cccc-222222222222.tokens.sts.global.api.aws"
JWKS_URI = f"{ISSUER}/.well-known/jwks.json"
REFUNDS = "api://genaipocs-mcp/refunds"
TAGS = {"customer_id": "cus_1", "scope": "refunds:write"}


class FakeSts:
    """`get_web_identity_token` con la forma de token que documenta AWS."""

    def __init__(self) -> None:
        self.key = RSAKey.generate_key(2048)
        self.requests: list[dict[str, Any]] = []

    def get_web_identity_token(self, **request: Any) -> dict[str, str]:
        self.requests.append(request)
        tags = {tag["Key"]: tag["Value"] for tag in request.get("Tags", [])}
        [audience] = request["Audience"]
        return {"WebIdentityToken": self.sign(aud=audience, tags=tags)}

    def sign(
        self, *, tags: Mapping[str, str] = TAGS, key: RSAKey | None = None, **claims: Any
    ) -> str:
        now = int(time.time())
        payload = {
            "iss": ISSUER,
            "aud": REFUNDS,
            "sub": GATEWAY_ROLE,
            "iat": now,
            "exp": now + 300,
            "jti": "11111111-2222-3333-4444-555555555555",
            STS_CLAIMS: {
                "aws_account": ACCOUNT,
                "source_region": "eu-north-1",
                "principal_id": GATEWAY_ROLE,
                "request_tags": dict(tags),
            },
            **claims,
        }
        header = {"alg": "RS256", "kid": "sts-key-1", "typ": "JWT"}
        return jwt.encode(header, payload, key or self.key)

    def jwks(self) -> dict[str, Any]:
        public = self.key.as_dict(private=False)
        return {"keys": [{**public, "kid": "sts-key-1", "alg": "RS256", "use": "sig"}]}


@pytest.fixture
def sts() -> FakeSts:
    return FakeSts()


@pytest.fixture(autouse=True)
def sts_jwks(monkeypatch: pytest.MonkeyPatch, sts: FakeSts) -> None:
    async def fetch(self: JWTVerifier) -> dict[str, Any]:
        assert self.jwks_uri == JWKS_URI
        return sts.jwks()

    monkeypatch.setattr(JWTVerifier, "_fetch_jwks", fetch)


def _settings(**values: Any) -> McpSettings:
    return McpSettings(
        **{
            "auth": "jwt",
            "issuer": ISSUER,
            "jwks_uri": JWKS_URI,
            "customer_claim": "customer_id",
            "gateway_role_arn": GATEWAY_ROLE,
            **values,
        }
    )


async def _verify(token: str, server: str = "refunds") -> Any:
    return await jwt_auth(_settings(), server, public_url="http://127.0.0.1").verify_token(token)


# ---------- Intercambio ----------


async def test_exchanged_token_carries_customer_and_scope_signed_by_sts(sts: FakeSts) -> None:
    exchanger = StsTokenExchanger(web_identity_token_fetcher(StsSettings(), ttl_s=300, client=sts))

    token = await exchanger.exchange(
        subject="cus_1",
        assertion="id-token-de-cognito",
        audience=REFUNDS,
        scopes=SERVER_SCOPES["refunds"],
    )

    [request] = sts.requests
    assert request == {
        "Audience": [REFUNDS],
        "DurationSeconds": 300,
        "SigningAlgorithm": "RS256",
        "Tags": [
            {"Key": "customer_id", "Value": "cus_1"},
            {"Key": "scope", "Value": "refunds:write"},
        ],
    }
    assert "id-token-de-cognito" not in str(request)  # Sin passthrough del token de entrada.
    access = await _verify(token)
    assert access is not None
    assert (access.claims["customer_id"], access.scopes) == ("cus_1", ["refunds:write"])


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"subject": "", "scopes": ["orders:read"]}, "cliente"),
        ({"subject": "cus_1", "scopes": []}, "scope"),
    ],
)
async def test_exchange_refuses_tokens_without_customer_or_scope(
    sts: FakeSts, kwargs: dict[str, Any], message: str
) -> None:
    exchanger = StsTokenExchanger(web_identity_token_fetcher(StsSettings(), client=sts))

    with pytest.raises(ValueError, match=message):
        await exchanger.exchange(assertion="t", audience="a", **kwargs)
    assert sts.requests == []


async def test_sts_errors_do_not_leak_the_account() -> None:
    class DeniedSts:
        def get_web_identity_token(self, **_: Any) -> dict[str, str]:
            message = f"User: {GATEWAY_ROLE} is not authorized"
            error = {"Error": {"Code": "AccessDenied", "Message": message}}
            raise ClientError(error, "GetWebIdentityToken")  # type: ignore[arg-type]

    exchanger = StsTokenExchanger(web_identity_token_fetcher(StsSettings(), client=DeniedSts()))

    with pytest.raises(WebIdentityTokenError) as error:
        await exchanger.exchange(subject="cus_1", assertion="t", audience="a", scopes=["s"])
    assert "AccessDenied" in str(error.value)
    assert ACCOUNT not in str(error.value)
    assert error.value.__suppress_context__


# ---------- Cada servidor: una condición, un rechazo ----------


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({"sub": f"arn:aws:iam::{ACCOUNT}:role/otro-rol"}, id="otro rol de la cuenta"),
        pytest.param({"sub": f"{GATEWAY_ROLE}-2"}, id="rol con el mismo prefijo"),
        pytest.param({"sub": None}, id="sin sub"),
        pytest.param({"aud": "api://genaipocs-mcp/ticketing"}, id="aud de otro servidor"),
        pytest.param({"aud": [REFUNDS, "api://genaipocs-mcp/ticketing"]}, id="varios aud"),
        pytest.param({"iss": ISSUER.replace("aaaa", "ffff")}, id="emisor de otra cuenta"),
        pytest.param({"exp": int(time.time()) - 120}, id="caducado"),
        pytest.param({"exp": None}, id="sin exp"),
        pytest.param({"tags": {"scope": "refunds:write"}}, id="sin cliente"),
        pytest.param({"tags": {**TAGS, "customer_id": ""}}, id="cliente vacío"),
        pytest.param({"tags": {"customer_id": "cus_1"}}, id="sin scope"),
        pytest.param({"tags": {**TAGS, "scope": "orders:read"}}, id="scope de otro servidor"),
        pytest.param(
            {"tags": {}, "customer_id": "cus_1", "scope": "refunds:write"}, id="fuera de las tags"
        ),
    ],
)
async def test_server_rejects(
    sts: FakeSts, claims: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    assert await _verify(sts.sign()) is not None  # El mismo token, sin tocar, vale.

    with caplog.at_level(logging.DEBUG):
        assert await _verify(sts.sign(**claims)) is None
    assert ACCOUNT not in caplog.text


async def test_server_rejects_a_forged_signature(sts: FakeSts) -> None:
    assert await _verify(sts.sign(key=RSAKey.generate_key(2048))) is None


async def test_customer_comes_from_the_signed_tag_even_with_a_claim_of_that_name(
    sts: FakeSts,
) -> None:
    access = await _verify(sts.sign(customer_id="cus_2"))

    assert access.claims["customer_id"] == "cus_1"


async def test_rejections_hide_the_role_in_the_log(sts: FakeSts) -> None:
    records: list[str] = []

    class Sink(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record.getMessage())

    provider = jwt_auth(_settings(), "refunds", public_url="http://127.0.0.1")
    logger = provider.token_verifier.logger  # type: ignore[attr-defined]
    sink = Sink()
    logger.addHandler(sink)
    try:
        assert await provider.verify_token(sts.sign(aud="api://otro")) is None
    finally:
        logger.removeHandler(sink)
    assert any("<arn>" in message for message in records)
    assert ACCOUNT not in "".join(records)


# ---------- Configuración ----------


def test_sts_servers_do_not_start_without_the_exact_gateway_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValidationError, match="MCP__GATEWAY_ROLE_ARN"):
        _settings(gateway_role_arn="")
    for invalid in ("arn:aws:iam::000000000000:role/*", "genaipocs-dev-mcp-gateway-task"):
        with pytest.raises(ValidationError, match="ARN"):
            _settings(gateway_role_arn=invalid)
    with pytest.raises(ValidationError, match="MCP__CUSTOMER_CLAIM"):
        _settings(customer_claim="sub")

    # El error de arranque va a los logs: sin el ARN.
    monkeypatch.setenv("MCP__AUTH", "jwt")
    monkeypatch.setenv("MCP__GATEWAY_ROLE_ARN", GATEWAY_ROLE)
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)
    assert ACCOUNT not in str(error.value)


def test_azure_and_gcp_keep_their_verifier() -> None:
    gcp_account = "gw@genaipocs-dev.iam.gserviceaccount.com"
    for issuer in ("https://sts.windows.net/tenant/", gcp_account):
        settings = McpSettings(
            auth="jwt",
            issuer=issuer,
            jwks_uri="https://example.com/jwks",
            authorization_server="https://example.com",
        )
        provider = jwt_auth(settings, "refunds", public_url="http://127.0.0.1")
        assert type(provider.token_verifier) is StrictJWTVerifier  # type: ignore[attr-defined]

    aws = jwt_auth(_settings(), "refunds", public_url="http://127.0.0.1")
    assert type(aws.token_verifier) is StsGatewayVerifier  # type: ignore[attr-defined]
