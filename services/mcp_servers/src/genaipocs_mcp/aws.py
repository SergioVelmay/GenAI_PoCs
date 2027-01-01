"""Token por servidor en AWS para el MCP Gateway propio (fase 13.7): `GetWebIdentityToken` de STS.

Como en GCP, no hay un On-Behalf-Of para servidores propios fuera de AgentCore, así que el gateway
pide el token con su identidad, sin claves:

1. Valida el ID token del usuario (Cognito; el cliente, en un atributo que solo cambia el
   administrador).
2. Por cada servidor pide a STS un JWT con el `aud` de ese servidor. El cliente y el scope van como
   etiquetas firmadas (`request_tags`): `sub` es el rol del gateway, no el cliente.
3. El servidor valida firma, `iss`, `exp` y `aud` con el JWKS de la cuenta y **exige que `sub` sea
   el rol del gateway** (`MCP__GATEWAY_ROLE_ARN`). Sin eso, cualquier rol de la cuenta con el
   permiso podría presentarse como el gateway y elegir cliente.

Nunca se reenvía el token de entrada. IAM: `sts:GetWebIdentityToken` y
`sts:TagGetWebIdentityToken`, limitados a los `aud` de los servidores.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Sequence
from typing import Any

from fastmcp.server.auth import AccessToken

from genaipocs_core.adapters.aws_sts import (
    WebIdentityTokenFetcher,
    request_tags,
    web_identity_token_fetcher,
)
from genaipocs_core.config import STS_CUSTOMER_CLAIM, McpSettings, StsSettings
from genaipocs_mcp.auth import StrictJWTVerifier

CUSTOMER_TAG = "customer_id"
SCOPE_TAG = "scope"


class StsTokenExchanger:
    """`TokenExchanger` de AWS: un JWT nuevo por servidor, firmado por STS."""

    def __init__(self, fetch: WebIdentityTokenFetcher) -> None:
        self._fetch = fetch

    @classmethod
    def from_settings(cls, mcp: McpSettings, sts: StsSettings) -> StsTokenExchanger:
        return cls(web_identity_token_fetcher(sts, ttl_s=mcp.exchange_ttl_s))

    async def exchange(
        self, *, subject: str, assertion: str, audience: str, scopes: Sequence[str]
    ) -> str:
        # `assertion` ya la validó el gateway (Cognito): aquí solo se usa el sujeto.
        if not subject:
            raise ValueError("El token de entrada no trae cliente.")
        if not scopes:
            raise ValueError("El token de un servidor necesita al menos un scope.")
        tags = {CUSTOMER_TAG: subject, SCOPE_TAG: " ".join(scopes)}
        return await asyncio.to_thread(self._fetch, audience, tags)


_ARN = re.compile(r"arn:aws:[^\s'\",)]+")


def _hide_arns(record: logging.LogRecord) -> bool:
    """FastMCP escribe el `sub` al rechazar un token: aquí es un ARN con el número de cuenta."""
    message = record.getMessage()
    if "arn:aws:" in message:
        record.msg, record.args = _ARN.sub("<arn>", message), None
    return True


class StsJWTVerifier(StrictJWTVerifier):
    """Tokens de STS: un solo `aud` (STS admite hasta 10) y sin ARN en los logs."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.logger.addFilter(_hide_arns)  # No se duplica: `addFilter` ignora los repetidos.

    async def load_access_token(self, token: str) -> AccessToken | None:
        access = await super().load_access_token(token)
        if access is None:
            return None
        if access.claims.get("aud") not in (self.audience, [self.audience]):
            self.logger.warning("Bearer token rechazado: vale para más de un audience")
            return None
        return access


class StsGatewayVerifier(StsJWTVerifier):
    """Acepta solo los tokens que pidió el rol del gateway, con cliente y scope firmados por STS.

    Los dos salen de las etiquetas del token (STS no emite `scope` para identidades de AWS), nunca
    de una cabecera ni de un argumento. El cliente se publica en el claim `customer_id`, que es el
    que lee `token_identity`.
    """

    def __init__(self, *, gateway_role_arn: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._gateway_role_arn = gateway_role_arn

    def _extract_scopes(self, claims: dict[str, Any]) -> list[str]:
        return request_tags(claims).get(SCOPE_TAG, "").split()

    async def load_access_token(self, token: str) -> AccessToken | None:
        access = await super().load_access_token(token)
        if access is None:
            return None
        if access.claims.get("sub") != self._gateway_role_arn:
            self.logger.warning("Bearer token rechazado: no lo pidió el rol del gateway")
            return None
        customer = request_tags(access.claims).get(CUSTOMER_TAG)
        if not customer:
            self.logger.warning("Bearer token rechazado: sin cliente")
            return None
        # Siempre el de la etiqueta, aunque el token trajera un claim con ese nombre.
        claims = {**access.claims, STS_CUSTOMER_CLAIM: customer}
        return access.model_copy(update={"claims": claims})
