"""Detector de PII con Amazon Comprehend (`DetectPiiEntities`), pasada 8.P2.

Usa `boto3` del extra `aws` de `genaipocs_core` (instalado en el workspace). El cliente es
síncrono: `pii_filter` ya lo saca del bucle de eventos con `asyncio.to_thread`.

Lo mismo que los detectores de SDP (8.G2) y Azure Language (8.P1), con las diferencias de AWS:

- **Solo español e inglés**: con otro idioma el servicio no sirve y se redacta con patrones.
- **Sin tipos de España** (NIF/NIE): los aporta el suelo de patrones con checksum
  (`pii.WithPatternFloor`, que la composición pone delante de los tres detectores de nube).
- **Devuelve todos los tipos** (no se le pide una lista): se queda con los de `ENTITIES`, los
  mismos que Presidio. Sin `ADDRESS` ni `DATE_TIME` (ciudades y fechas son datos de negocio).
- **Sin el dato de vuelta**: solo tipo, puntuación y posiciones (como SDP con
  `include_quote=False`). Por eso solo se puede comprobar que la posición cae dentro del texto.
- 100 KB de UTF-8 por llamada; error de la API, *throttling* o *timeout*: `PiiUnavailableError`.

Coste (05-12-2026): 0,0001 $ por unidad de 100 caracteres, mínimo 3 unidades por llamada (un
mensaje corto paga 300 caracteres); 5 M de caracteres al mes gratis durante 12 meses.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from botocore.exceptions import BotoCoreError, ClientError

from harness.pii import PiiSpan, PiiUnavailableError

# Tipo de Comprehend → entidad de Presidio. Lo que no está aquí no se redacta.
ENTITIES = {
    "NAME": "PERSON",
    "EMAIL": "EMAIL_ADDRESS",
    "PHONE": "PHONE_NUMBER",
    "CREDIT_DEBIT_NUMBER": "CREDIT_CARD",
    "INTERNATIONAL_BANK_ACCOUNT_NUMBER": "IBAN_CODE",
    "IP_ADDRESS": "IP_ADDRESS",
}
LANGUAGES = ("es", "en")
MAX_BYTES = 100_000


class ComprehendClient(Protocol):
    # Nombres de la API de boto3 (en PascalCase): el Protocol debe coincidir con el cliente real.
    def detect_pii_entities(
        self,
        *,
        Text: str,  # noqa: N803
        LanguageCode: str,  # noqa: N803
    ) -> Mapping[str, Any]: ...


class ComprehendPiiDetector:
    def __init__(self, client: ComprehendClient, *, min_score: float = 0.8) -> None:
        self._client = client
        self._min_score = min_score

    def analyze(self, text: str, language: str) -> list[PiiSpan]:
        if not text.strip():
            return []
        if language not in LANGUAGES:
            raise PiiUnavailableError(f"Comprehend no detecta PII en «{language}».")
        if len(text.encode()) > MAX_BYTES:
            raise PiiUnavailableError(f"Comprehend: más de {MAX_BYTES} bytes.")
        try:
            response = self._client.detect_pii_entities(Text=text, LanguageCode=language)
        except (BotoCoreError, ClientError) as exc:
            raise PiiUnavailableError(f"Comprehend: {exc}") from exc
        spans: list[PiiSpan] = []
        for entity in response.get("Entities", []):
            span = _span(entity, text)
            if span is not None and span.score >= self._min_score:
                spans.append(span)
        return spans


def _span(entity: Mapping[str, Any], text: str) -> PiiSpan | None:
    try:
        kind, score = str(entity["Type"]), float(entity["Score"])
        start, end = int(entity["BeginOffset"]), int(entity["EndOffset"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PiiUnavailableError("Comprehend devolvió una entidad incompleta.") from exc
    if not 0 <= start < end <= len(text):
        # Una posición fuera del texto: redactar en otro sitio dejaría PII a la vista.
        raise PiiUnavailableError("Comprehend devolvió una posición inválida.")
    if kind not in ENTITIES:
        return None
    return PiiSpan(ENTITIES[kind], start, end, score)
