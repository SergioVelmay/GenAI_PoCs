"""OAuth 2.1 en MCP: cada servidor es un *resource server* que valida bearer tokens (JWT).

- El authorization server es externo: Entra ID (Azure) o Cognito (AWS). En GCP, el gateway firma
  el token de cada servidor con su cuenta de servicio (`genaipocs_mcp.gcp`, fase 6.G2). En local,
  `DevTokenIssuer` firma tokens con una clave RSA de desarrollo (nunca en la nube).
  En AWS los firma STS con el rol del gateway (`genaipocs_mcp.aws`, fase 13.7).
- Se valida firma, `iss`, `exp`, `aud` (uno por servidor: sin *token passthrough*) y scopes, con
  `StrictJWTVerifier`: `exp` obligatorio y `nbf` respetado (fase S.3).
- La identidad del cliente sale de un claim del token, nunca de los argumentos de la tool.
- Los metadatos RFC 9728 (`/.well-known/oauth-protected-resource/mcp`) dicen a los clientes
  qué authorization server y qué scopes necesitan.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from fastmcp.server.auth import AccessToken, AuthProvider, RemoteAuthProvider
from fastmcp.server.auth.providers.jwt import JWTVerifier, RSAKeyPair
from fastmcp.server.dependencies import get_access_token
from pydantic import AnyHttpUrl, SecretStr

from genaipocs_core.application.tools import ToolContext, ToolError
from genaipocs_core.config import McpSettings, get_settings
from genaipocs_mcp.adapter import IdentityResolver

SERVER_SCOPES: dict[str, list[str]] = {
    "catalog": ["catalog:read"],
    "ticketing": ["orders:read"],
    "refunds": ["refunds:write"],
}
# El gateway agrupa a los tres: exige la unión y entrega a cada servidor solo su scope.
GATEWAY_SCOPES: list[str] = sorted({s for scopes in SERVER_SCOPES.values() for s in scopes})


def token_identity(claim: str = "sub", links: Mapping[str, str] | None = None) -> IdentityResolver:
    """El cliente sale del token. Con `links` (Entra, S.6), el claim es el usuario del IdP
    (`oid`) y el cliente se busca en el mapeo: un usuario sin cliente no llega a ninguna tool."""

    def resolve() -> ToolContext:
        token = get_access_token()
        subject = token.claims.get(claim) if token is not None else None
        if not isinstance(subject, str) or not subject:
            raise ToolError("Petición no autenticada.", kind="unauthenticated")
        if not links:
            return ToolContext(customer_id=subject)
        customer = links.get(subject)
        if customer is None:
            raise ToolError("Usuario sin cliente de Genaipocs asociado.", kind="forbidden")
        return ToolContext(customer_id=customer)

    return resolve


# Margen para relojes desincronizados al comprobar `nbf` (RFC 7519 lo permite: "some small leeway").
NBF_LEEWAY_S = 60


class StrictJWTVerifier(JWTVerifier):
    """`JWTVerifier` que además exige `exp` y respeta `nbf` (fase S.3).

    FastMCP 4.1 solo comprueba `exp` si el token lo trae y no mira `nbf`: un token del emisor
    correcto sin `exp` valdría para siempre. Entra ID, Cognito y `signJwt` siempre ponen `exp`;
    aquí pasa a ser una invariante de todos los verificadores del repo (MCP, gateway, A2A y la
    puerta pública), no una suposición sobre el emisor. El algoritmo ya va fijado por instancia
    (`algorithm="RS256"`): un token con `alg` HS256 o `none` no se acepta.
    """

    async def load_access_token(self, token: str) -> AccessToken | None:
        access = await super().load_access_token(token)
        if access is None:
            return None
        if access.expires_at is None:
            self.logger.warning("Bearer token rechazado: sin `exp`")
            return None
        nbf = access.claims.get("nbf")
        if isinstance(nbf, int | float) and nbf > time.time() + NBF_LEEWAY_S:
            self.logger.warning("Bearer token rechazado: `nbf` en el futuro")
            return None
        return access


def jwt_auth(
    settings: McpSettings, server: str, *, public_url: str, scopes: list[str] | None = None
) -> AuthProvider:
    if bool(settings.jwks_uri) == bool(settings.public_key_file):
        raise ValueError("Configura MCP__JWKS_URI (nube) o MCP__PUBLIC_KEY_FILE (local), no ambos.")
    public_key = (
        Path(settings.public_key_file).read_text(encoding="utf-8")
        if settings.public_key_file
        else None
    )
    options: dict[str, Any] = {
        "public_key": public_key,
        "jwks_uri": settings.jwks_uri or None,
        "issuer": settings.issuer,
        "audience": settings.audience(server),
        "algorithm": "RS256",
        "required_scopes": scopes if scopes is not None else SERVER_SCOPES[server],
    }
    verifier: StrictJWTVerifier
    if settings.gateway_role_arn:
        from genaipocs_mcp.aws import StsGatewayVerifier

        verifier = StsGatewayVerifier(gateway_role_arn=settings.gateway_role_arn, **options)
    else:
        verifier = StrictJWTVerifier(**options)
    return RemoteAuthProvider(
        verifier,
        authorization_servers=[AnyHttpUrl(settings.authorization_server or settings.issuer)],
        base_url=public_url,
        resource_name=f"genaipocs-{server}",
    )


def gateway_auth(settings: McpSettings, *, public_url: str) -> AuthProvider:
    """Valida el token del usuario en el gateway. Sin `MCP__GATEWAY_AUTH__*`, con el mismo IdP
    que los servidores (Entra ID, Cognito, emisor local); en GCP, con Identity Platform."""
    inbound = settings.gateway_auth
    overridden = bool(inbound.issuer or inbound.jwks_uri)
    if overridden and not (inbound.issuer and inbound.jwks_uri):
        raise ValueError("MCP__GATEWAY_AUTH__ISSUER y MCP__GATEWAY_AUTH__JWKS_URI van juntos.")
    scopes = GATEWAY_SCOPES if inbound.require_scopes else []
    if not overridden:
        if inbound.audience:
            raise ValueError("MCP__GATEWAY_AUTH__AUDIENCE solo con un IdP de entrada propio.")
        return jwt_auth(settings, "gateway", public_url=public_url, scopes=scopes)
    verifier = StrictJWTVerifier(
        jwks_uri=inbound.jwks_uri,
        issuer=inbound.issuer,
        audience=inbound.audience or settings.audience("gateway"),
        algorithm="RS256",
        required_scopes=scopes,
    )
    return RemoteAuthProvider(
        verifier,
        authorization_servers=[AnyHttpUrl(inbound.issuer)],
        base_url=public_url,
        resource_name="genaipocs-gateway",
    )


class DevTokenIssuer:
    """Authorization server de juguete para desarrollo local: firma tokens con una clave RSA."""

    def __init__(self, keys: RSAKeyPair, *, issuer: str) -> None:
        self._keys = keys
        self.issuer = issuer

    @property
    def public_key(self) -> str:
        return self._keys.public_key

    @classmethod
    def load_or_create(cls, private_key_file: Path, *, issuer: str) -> DevTokenIssuer:
        public_file = private_key_file.with_suffix(".pub")
        if private_key_file.exists():
            keys = RSAKeyPair(
                private_key=SecretStr(private_key_file.read_text(encoding="utf-8")),
                public_key=public_file.read_text(encoding="utf-8"),
            )
        else:
            keys = RSAKeyPair.generate()
            private_key_file.parent.mkdir(parents=True, exist_ok=True)
            private_key_file.write_text(keys.private_key.get_secret_value(), encoding="utf-8")
            public_file.write_text(keys.public_key, encoding="utf-8")
        return cls(keys, issuer=issuer)

    def mint(
        self,
        *,
        subject: str,
        audience: str,
        scopes: list[str] | None = None,
        expires_in_seconds: int = 900,
        claims: dict[str, str] | None = None,
    ) -> str:
        return self._keys.create_token(
            subject=subject,
            issuer=self.issuer,
            audience=audience,
            scopes=scopes,
            expires_in_seconds=expires_in_seconds,
            additional_claims=claims,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Emisor de tokens de desarrollo (solo local)")
    parser.add_argument("--customer", required=True)
    parser.add_argument("--server", choices=[*sorted(SERVER_SCOPES), "gateway"], required=True)
    args = parser.parse_args()

    settings = get_settings()
    if settings.environment != "local":
        raise SystemExit("El emisor de desarrollo solo existe en local.")
    issuer = DevTokenIssuer.load_or_create(
        Path(settings.mcp.dev_private_key_file), issuer=settings.mcp.issuer
    )
    print(
        issuer.mint(
            subject=args.customer,
            audience=settings.mcp.audience(args.server),
            scopes=GATEWAY_SCOPES if args.server == "gateway" else SERVER_SCOPES[args.server],
        )
    )


if __name__ == "__main__":
    main()
