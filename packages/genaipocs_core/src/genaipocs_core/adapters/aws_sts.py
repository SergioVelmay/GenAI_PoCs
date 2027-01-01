"""Tokens de servicio en AWS sin claves: `sts:GetWebIdentityToken` (fase 13.7).

STS firma un JWT con la identidad IAM de quien lo pide (en Fargate, el rol de la tarea). Es el
equivalente del ID token de Google o del token de una identidad gestionada de Azure. Lo usan el
gateway MCP (un token por servidor) y el orquestador (un token por especialista A2A).

- `iss` es una URL propia de la cuenta, con su JWKS público. Hay que activarlo una vez
  (Terraform: `aws_iam_outbound_web_identity_federation`).
- `sub` es el ARN del rol. **El emisor es de toda la cuenta**: cualquier rol con el permiso saca
  tokens válidos, así que quien los recibe comprueba siempre qué rol los pidió.
- Las etiquetas de la petición viajan firmadas en `request_tags`. No hay claim `scope` para
  identidades de AWS: el scope también va como etiqueta.
- Solo existe en los endpoints regionales de STS.

La llamada es síncrona (boto3): quien la use la saca del bucle de eventos.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from genaipocs_core.config import StsSettings

# Claim con los datos que añade STS (también `aws_account`, `principal_id`...).
STS_CLAIMS = "https://sts.amazonaws.com/"


class WebIdentityTokenError(RuntimeError):
    """STS no dio el token: permisos, federación saliente sin activar, credenciales..."""


type WebIdentityTokenFetcher = Callable[[str, Mapping[str, str]], str]


def web_identity_token_fetcher(
    settings: StsSettings, *, ttl_s: int = 300, client: Any | None = None
) -> WebIdentityTokenFetcher:
    """(audience, etiquetas) -> JWT firmado por STS. Un cliente de boto3 para todo el proceso."""
    sts = client if client is not None else _client(settings)

    def fetch(audience: str, tags: Mapping[str, str]) -> str:
        request: dict[str, Any] = {
            "Audience": [audience],
            "DurationSeconds": ttl_s,
            # Los verificadores del repo fijan RS256; STS también ofrece ES384.
            "SigningAlgorithm": "RS256",
        }
        if tags:
            request["Tags"] = [{"Key": key, "Value": value} for key, value in tags.items()]
        try:
            return str(sts.get_web_identity_token(**request)["WebIdentityToken"])
        except Exception as exc:
            # Sin el detalle: el AccessDenied de AWS trae el ARN y el número de cuenta.
            raise WebIdentityTokenError(f"STS no firmó el token ({_reason(exc)}).") from None

    return fetch


def _reason(exc: Exception) -> str:
    """Código de error de AWS (`AccessDenied`...) o, si no lo hay, el tipo de la excepción."""
    response = getattr(exc, "response", None)
    error = response.get("Error") if isinstance(response, Mapping) else None
    code = error.get("Code") if isinstance(error, Mapping) else None
    return str(code) if code else type(exc).__name__


def _client(settings: StsSettings) -> Any:
    import boto3

    session = boto3.Session(profile_name=settings.profile or None, region_name=settings.region)
    # Explícito: con el endpoint global la operación no existe.
    return session.client("sts", endpoint_url=f"https://sts.{settings.region}.amazonaws.com")


def request_tags(claims: Mapping[str, Any]) -> dict[str, str]:
    """Etiquetas firmadas de un token de STS ya verificado; vacío si no trae."""
    extra = claims.get(STS_CLAIMS)
    tags = extra.get("request_tags") if isinstance(extra, Mapping) else None
    if not isinstance(tags, Mapping):
        return {}
    return {key: value for key, value in tags.items() if isinstance(value, str)}
