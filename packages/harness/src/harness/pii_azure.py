"""Detector de PII con Azure Language (Azure Language in Foundry Tools), pasada 8.P1.

REST `language/:analyze-text` (`PiiEntityRecognition`, API GA `2026-05-01`) con un cliente
`httpx` síncrono inyectado: `pii_filter` ya lo saca del bucle de eventos con `asyncio.to_thread`.
Usa `httpx` y `azure-identity` de los extras de `genaipocs_core` (instalados en el workspace).

Lo mismo que el detector de SDP (8.G2), con las diferencias de Azure:

- **Categorías explícitas** (`piiCategories`): las de España (`ESDNI`,
  `ESTaxIdentificationNumber`) no salen por defecto. Se traducen a los nombres de Presidio, así el
  marcador que ve el modelo (`<ES_NIF>`, `<PERSON>`) no depende del detector.
- **Posiciones en *codepoints*** (`stringIndexType=UnicodeCodePoint`): por defecto el servicio
  cuenta grafemas (`TextElements_v8`) y un emoji antes del dato desplazaría la redacción.
- **El dato vuelve** (`text` de cada entidad; no hay un `include_quote=False`): se aprovecha para
  comprobar que la posición corta justo ese texto. Si no cuadra, la respuesta no es fiable.
  `redactedText` (el texto entero otra vez) vuelve siempre: con `noMask`, sin enmascarar (14 A.6,
  medido; no hay forma de quitarlo). La API GA exige marcar una política como `isDefault`: sin
  ella responde `400 Must specify one default redaction policy`.
- **`loggingOptOut`**: que el servicio no guarde el texto para diagnóstico.
- **Umbral en el cliente** (`min_score`): `confidenceScoreThreshold` solo existe en la preview.
- Más de `MAX_CHARS` caracteres (límite síncrono por documento), error HTTP, *throttling* del F0
  (`429`) o *timeout*: `PiiUnavailableError`, y `pii_filter` redacta con patrones.

Coste (05-12-2026): F0 con 5.000 registros de texto al mes gratis (un registro = 1.000
caracteres); en S se paga por cada 1.000 registros.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

import httpx

from harness.pii import PiiSpan, PiiUnavailableError

if TYPE_CHECKING:
    from azure.core.credentials import AccessToken, TokenCredential

type AuthHeaders = Callable[[], Mapping[str, str]]

API_VERSION = "2026-05-01"
SCOPE = "https://cognitiveservices.azure.com/.default"
# Límite de un documento en la llamada síncrona (en grafemas; un `len` en *codepoints* nunca es
# menor, así que comprobarlo con `len` es conservador).
MAX_CHARS = 5_120
# Categoría de Azure → entidad de Presidio. Es también la lista que se pide: lo mismo que
# `pii_presidio.DEFAULT_ENTITIES` (sin direcciones, fechas ni organizaciones: datos de negocio).
ENTITIES = {
    "Person": "PERSON",
    "Email": "EMAIL_ADDRESS",
    "PhoneNumber": "PHONE_NUMBER",
    "CreditCardNumber": "CREDIT_CARD",
    "InternationalBankingAccountNumber": "IBAN_CODE",
    "ESDNI": "ES_NIF",
    "ESTaxIdentificationNumber": "ES_NIF",
    "IPAddress": "IP_ADDRESS",
}
_REFRESH_MARGIN_SECONDS = 300


def api_key_auth(key: str) -> AuthHeaders:
    def headers() -> Mapping[str, str]:
        return {"Ocp-Apim-Subscription-Key": key}

    return headers


def entra_id_auth(
    credential: TokenCredential, *, clock: Callable[[], float] = time.time
) -> AuthHeaders:
    """Token de Entra ID cacheado hasta 5 minutos antes de caducar (no uno por mensaje)."""
    cached: list[AccessToken] = []

    def headers() -> Mapping[str, str]:
        if not cached or cached[0].expires_on - _REFRESH_MARGIN_SECONDS <= clock():
            cached[:] = [credential.get_token(SCOPE)]
        return {"Authorization": f"Bearer {cached[0].token}"}

    return headers


class AzureLanguagePiiDetector:
    def __init__(
        self,
        client: httpx.Client,
        *,
        endpoint: str,
        auth: AuthHeaders,
        categories: Sequence[str] = tuple(ENTITIES),
        min_score: float = 0.8,
        timeout_seconds: float = 5.0,
    ) -> None:
        self._client = client
        self._url = f"{endpoint.rstrip('/')}/language/:analyze-text"
        self._auth = auth
        self._categories = list(categories)
        self._min_score = min_score
        self._timeout = timeout_seconds

    def analyze(self, text: str, language: str) -> list[PiiSpan]:
        if not text.strip():
            return []
        if len(text) > MAX_CHARS:
            raise PiiUnavailableError(f"Azure Language: más de {MAX_CHARS} caracteres.")
        document = self._post(text, language)
        spans: list[PiiSpan] = []
        for entity in document.get("entities", []):
            span = _span(entity, text)
            if span.score >= self._min_score:
                spans.append(span)
        return spans

    def _post(self, text: str, language: str) -> dict[str, Any]:
        body = {
            "kind": "PiiEntityRecognition",
            "parameters": {
                "modelVersion": "latest",
                "loggingOptOut": True,
                "piiCategories": self._categories,
                "stringIndexType": "UnicodeCodePoint",
                # Sin `isDefault`, 400 en la API GA (14 A.6).
                "redactionPolicies": [{"policyKind": "noMask", "isDefault": True}],
            },
            "analysisInput": {"documents": [{"id": "1", "language": language, "text": text}]},
        }
        try:
            response = self._client.post(
                self._url,
                params={"api-version": API_VERSION},
                headers=dict(self._auth()),
                json=body,
                timeout=self._timeout,
            )
            response.raise_for_status()
            results = response.json()["results"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise PiiUnavailableError(f"Azure Language: {exc}") from exc
        if not isinstance(results, dict):
            raise PiiUnavailableError("Azure Language devolvió una respuesta inesperada.")
        if results.get("errors"):
            # Error por documento (idioma no admitido, documento no válido...): sin hallazgos
            # no se puede afirmar que no haya PII.
            code = results["errors"][0].get("error", {}).get("code", "desconocido")
            raise PiiUnavailableError(f"Azure Language rechazó el texto: {code}.")
        documents = results.get("documents") or []
        if len(documents) != 1:
            raise PiiUnavailableError("Azure Language no devolvió el documento.")
        document: dict[str, Any] = documents[0]
        return document


def _span(entity: Mapping[str, Any], text: str) -> PiiSpan:
    try:
        start, length = int(entity["offset"]), int(entity["length"])
        category, score = str(entity["category"]), float(entity["confidenceScore"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PiiUnavailableError("Azure Language devolvió una entidad incompleta.") from exc
    end = start + length
    quote = entity.get("text")
    if not 0 <= start < end <= len(text) or (quote is not None and text[start:end] != quote):
        # Posición fuera del texto o que no corta el dato: redactar ahí dejaría PII a la vista.
        raise PiiUnavailableError("Azure Language devolvió una posición que no cuadra.")
    return PiiSpan(ENTITIES.get(category, category), start, end, score)
