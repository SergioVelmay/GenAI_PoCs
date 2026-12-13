"""Tokens que una librería por defecto aceptaría y el repo no (fase S.3).

`StrictJWTVerifier` es el verificador de todos los resource servers del repo (servidores MCP,
gateway, especialistas A2A y puerta pública). Aquí se fija su contrato con tokens fabricados a
mano: sin `exp`, con `nbf` futuro, con `alg` cambiado (confusión de algoritmo) o sin firma.
"""

import base64
import hashlib
import hmac
import json
import time
from pathlib import Path

import pytest
from fastmcp.server.auth import RemoteAuthProvider
from fastmcp.server.auth.providers.jwt import JWTVerifier, RSAKeyPair
from joserfc import jwt
from joserfc.jwk import RSAKey

from genaipocs_core.config import McpSettings
from genaipocs_mcp.auth import NBF_LEEWAY_S, StrictJWTVerifier, jwt_auth

ISSUER = "https://auth.genaipocs.local"
AUDIENCE = "api://genaipocs-mcp/refunds"
SCOPES = ["refunds:write"]


@pytest.fixture(scope="module")
def keys() -> RSAKeyPair:
    return RSAKeyPair.generate()


@pytest.fixture
def verifier(keys: RSAKeyPair, tmp_path: Path) -> StrictJWTVerifier:
    """El verificador real del servidor `refunds`, construido como en producción."""
    public_key = tmp_path / "mcp.pub"
    public_key.write_text(keys.public_key, encoding="utf-8")
    settings = McpSettings(issuer=ISSUER, public_key_file=str(public_key))
    provider = jwt_auth(settings, "refunds", public_url="http://127.0.0.1:9000")
    assert isinstance(provider, RemoteAuthProvider)
    token_verifier = provider.token_verifier
    assert isinstance(token_verifier, StrictJWTVerifier)
    return token_verifier


def _claims(**overrides: object) -> dict[str, object]:
    now = int(time.time())
    claims: dict[str, object] = {
        "sub": "cus_1",
        "iss": ISSUER,
        "aud": AUDIENCE,
        "scope": " ".join(SCOPES),
        "iat": now,
        "exp": now + 300,
    }
    claims.update(overrides)
    return {key: value for key, value in claims.items() if value is not None}


def _signed(keys: RSAKeyPair, claims: dict[str, object]) -> str:
    key = RSAKey.import_key(keys.private_key.get_secret_value())
    return jwt.encode({"alg": "RS256"}, claims, key, algorithms=["RS256"])


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _forged(header: dict[str, str], claims: dict[str, object], secret: bytes | None) -> str:
    """Token montado a mano, como lo haría un atacante (sin pasar por una librería que lo frene)."""
    signing_input = f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(claims).encode())}"
    signature = (
        b"" if secret is None else hmac.new(secret, signing_input.encode(), hashlib.sha256).digest()
    )
    return f"{signing_input}.{_b64(signature)}"


async def test_a_well_formed_token_passes(keys: RSAKeyPair, verifier: StrictJWTVerifier) -> None:
    access = await verifier.load_access_token(_signed(keys, _claims()))
    assert access is not None
    assert access.subject == "cus_1"


async def test_a_token_without_exp_never_passes(
    keys: RSAKeyPair, verifier: StrictJWTVerifier
) -> None:
    # FastMCP solo comprueba `exp` si viene: con su verificador, este token valdría para siempre.
    token = _signed(keys, _claims(exp=None))
    assert await JWTVerifier.load_access_token(verifier, token) is not None
    assert await verifier.load_access_token(token) is None


async def test_a_token_not_valid_yet_is_rejected(
    keys: RSAKeyPair, verifier: StrictJWTVerifier
) -> None:
    soon = int(time.time()) + NBF_LEEWAY_S + 600
    assert await verifier.load_access_token(_signed(keys, _claims(nbf=soon))) is None
    # Dentro del margen por relojes desincronizados, sí.
    almost = int(time.time()) + NBF_LEEWAY_S // 2
    assert await verifier.load_access_token(_signed(keys, _claims(nbf=almost))) is not None


async def test_hs256_signed_with_the_public_key_is_rejected(
    keys: RSAKeyPair, verifier: StrictJWTVerifier
) -> None:
    # Confusión de algoritmo: firmar con HMAC usando la clave PÚBLICA como secreto.
    token = _forged({"alg": "HS256", "typ": "JWT"}, _claims(), keys.public_key.encode())
    assert await verifier.load_access_token(token) is None


async def test_an_unsigned_token_is_rejected(verifier: StrictJWTVerifier) -> None:
    token = _forged({"alg": "none", "typ": "JWT"}, _claims(), None)
    assert await verifier.load_access_token(token) is None


async def test_a_token_without_audience_is_rejected(
    keys: RSAKeyPair, verifier: StrictJWTVerifier
) -> None:
    assert await verifier.load_access_token(_signed(keys, _claims(aud=None))) is None
