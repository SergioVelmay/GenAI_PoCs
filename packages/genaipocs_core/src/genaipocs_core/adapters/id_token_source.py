"""Caché de ID tokens de Google para llamar a servicios propios en Cloud Run (A2A y MCP).

Sin importar `google-auth`: la petición del token (`gcp_auth.google_id_token`) llega inyectada, así
que lo pueden usar las imágenes de otras nubes y los tests sin SDK ni red.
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
    """ID token de Google para un audience, renovado un minuto antes de caducar (duran 1 h).

    `fetch` es síncrono (la librería `google-auth` usa `requests`): corre en un hilo.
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
