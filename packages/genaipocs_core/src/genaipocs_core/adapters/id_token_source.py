"""Caché de JWT de servicio para llamar a servicios propios (A2A y MCP): Google y STS de AWS.

Sin importar ningún SDK: la petición del token (`gcp_auth.google_id_token`,
`aws_sts.web_identity_token_fetcher`) llega inyectada, así que lo pueden usar las imágenes de otras
nubes y los tests sin SDK ni red.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

type TokenSource = Callable[[], Awaitable[str]]


def google_id_token_source(audience: str, fetch: Callable[[str], str]) -> TokenSource:
    """ID token de Google para un audience (duran 1 h)."""
    source = cached_token_source(audience, fetch)

    async def token() -> str:
        return await source()

    return token


def cached_token_source(audience: str, fetch: Callable[[str], str]) -> TokenSource:
    """JWT para un audience, renovado un minuto antes de caducar.

    `fetch` es síncrono (`google-auth` y boto3 lo son): corre en un hilo.
    """
    cache: dict[str, Any] = {}

    async def token() -> str:
        if cache.get("expires", 0.0) - 60 < time.time():
            value = await asyncio.to_thread(fetch, audience)
            cache["token"] = value
            cache["expires"] = _expiry(value)
        return str(cache["token"])

    return token


def _expiry(token: str) -> float:
    """`exp` del JWT sin verificar (lo verifica quien lo recibe); sin él, no se cachea."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return float(claims["exp"])
    except (IndexError, KeyError, TypeError, ValueError):
        return 0.0
