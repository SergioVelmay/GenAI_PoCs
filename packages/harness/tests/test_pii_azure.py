"""Detector de PII con Azure Language (8.P1) y caída a patrones de `pii_filter`.

El doble (`httpx.MockTransport`) responde como el servicio con `stringIndexType=UnicodeCodePoint`:
posiciones en *codepoints* sobre el texto recibido y el dato en `text`. Se sustituye por
respuestas capturadas en la primera validación en la nube.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from azure.core.credentials import AccessToken

from genaipocs_core.application.tools import ToolContext
from harness.pii import PII_FALLBACK, PII_REDACTED, PiiUnavailableError, pii_filter
from harness.pii_azure import (
    API_VERSION,
    ENTITIES,
    MAX_CHARS,
    SCOPE,
    AzureLanguagePiiDetector,
    api_key_auth,
    entra_id_auth,
)

ENDPOINT = "https://lang-genaipocs.cognitiveservices.azure.com/"
ANA = ToolContext(customer_id="cus_1")


def _entity(text: str, quote: str, category: str, score: float = 0.9) -> dict[str, Any]:
    start = text.index(quote)
    return {
        "text": quote,
        "category": category,
        "offset": start,
        "length": len(quote),
        "confidenceScore": score,
    }


class FakeLanguage:
    """Responde a `analyze-text` como el servicio; `shift`, `status` y `body` lo estropean."""

    def __init__(
        self,
        found: dict[str, tuple[str, float]] | None = None,
        *,
        status: int = 200,
        shift: int = 0,
        body: Any = None,
    ) -> None:
        self.requests: list[httpx.Request] = []
        self._found = found or {}
        self._status = status
        self._shift = shift
        self._body = body

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self._status != 200:
            return httpx.Response(self._status, json={"error": {"code": "TooManyRequests"}})
        if self._body is not None:
            return httpx.Response(200, json=self._body)
        [document] = json.loads(request.content)["analysisInput"]["documents"]
        text = document["text"]
        entities = [_entity(text, q, c, s) for q, (c, s) in self._found.items() if q in text]
        for entity in entities:
            entity["offset"] += self._shift
        return httpx.Response(
            200,
            json={
                "kind": "PiiEntityRecognitionResults",
                "results": {
                    "documents": [{"id": "1", "entities": entities, "warnings": []}],
                    "errors": [],
                    "modelVersion": "2026-05-01",
                },
            },
        )

    @property
    def body(self) -> dict[str, Any]:
        payload: dict[str, Any] = json.loads(self.requests[-1].content)
        return payload


def _detector(fake: FakeLanguage, **kwargs: Any) -> AzureLanguagePiiDetector:
    return AzureLanguagePiiDetector(
        httpx.Client(transport=httpx.MockTransport(fake)),
        endpoint=ENDPOINT,
        auth=api_key_auth("clave-de-prueba"),
        **kwargs,
    )


def test_codepoint_offsets_map_to_presidio_entities_even_after_accents_and_emoji() -> None:
    text = "Soy José Muñoz 🎟️, DNI 12345678Z, tarjeta 4111 1111 1111 1111"
    fake = FakeLanguage(
        {
            "José Muñoz": ("Person", 0.95),
            "12345678Z": ("ESDNI", 0.85),
            "4111 1111 1111 1111": ("CreditCardNumber", 0.8),
        }
    )

    spans = _detector(fake).analyze(text, "es")

    assert [(s.entity, text[s.start : s.end], s.score) for s in spans] == [
        ("PERSON", "José Muñoz", 0.95),
        ("ES_NIF", "12345678Z", 0.85),
        ("CREDIT_CARD", "4111 1111 1111 1111", 0.8),
    ]


def test_request_asks_for_codepoints_explicit_categories_and_no_redacted_copy() -> None:
    fake = FakeLanguage()

    _detector(fake, timeout_seconds=2.0).analyze("hola, una consulta", "en")

    [request] = fake.requests
    assert str(request.url) == (
        f"{ENDPOINT.rstrip('/')}/language/:analyze-text?api-version={API_VERSION}"
    )
    assert request.headers["Ocp-Apim-Subscription-Key"] == "clave-de-prueba"
    assert request.extensions["timeout"]["read"] == 2.0
    parameters = fake.body["parameters"]
    assert parameters["stringIndexType"] == "UnicodeCodePoint"
    assert parameters["piiCategories"] == list(ENTITIES)
    assert parameters["loggingOptOut"] is True
    # La API GA da 400 sin una política por defecto (14 A.6).
    assert parameters["redactionPolicies"] == [{"policyKind": "noMask", "isDefault": True}]
    assert fake.body["analysisInput"]["documents"] == [
        {"id": "1", "language": "en", "text": "hola, una consulta"}
    ]


def test_low_confidence_entities_are_dropped_and_unknown_categories_keep_their_name() -> None:
    text = "Vi a Rosalía en el concierto; mi NSS es 28 12345678 40"
    fake = FakeLanguage(
        {"Rosalía": ("Person", 0.6), "28 12345678 40": ("ESSocialSecurityNumber", 0.9)}
    )

    [span] = _detector(fake).analyze(text, "es")

    # Un nombre de artista por debajo del umbral no se redacta (se calibra en la nube).
    assert span.entity == "ESSocialSecurityNumber"
    assert text[span.start : span.end] == "28 12345678 40"


def test_blank_text_skips_the_call_and_long_text_is_unavailable() -> None:
    fake = FakeLanguage()
    detector = _detector(fake)

    assert detector.analyze("   ", "es") == []
    with pytest.raises(PiiUnavailableError, match="caracteres"):
        detector.analyze("a" * (MAX_CHARS + 1), "es")
    assert not fake.requests


@pytest.mark.parametrize(
    "fake",
    [
        FakeLanguage(status=429),
        FakeLanguage(status=500),
        FakeLanguage({"ana@example.com": ("Email", 0.9)}, shift=500),
        FakeLanguage({"ana@example.com": ("Email", 0.9)}, shift=1),
        FakeLanguage(body={"results": {"documents": [], "errors": []}}),
        FakeLanguage(
            body={
                "results": {
                    "documents": [],
                    "errors": [{"id": "1", "error": {"code": "InvalidDocument"}}],
                }
            }
        ),
        FakeLanguage(body={"results": {"documents": [{"id": "1", "entities": [{}]}]}}),
        FakeLanguage(body={"unexpected": True}),
    ],
    ids=[
        "throttled",
        "server-error",
        "offset-out-of-text",
        "offset-not-on-the-quote",
        "no-document",
        "document-error",
        "incomplete-entity",
        "unexpected-body",
    ],
)
def test_untrustworthy_answers_are_unavailable(fake: FakeLanguage) -> None:
    with pytest.raises(PiiUnavailableError):
        _detector(fake).analyze("Mi email es ana@example.com", "es")


def test_timeout_is_unavailable() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("lento", request=request)

    detector = AzureLanguagePiiDetector(
        httpx.Client(transport=httpx.MockTransport(slow)),
        endpoint=ENDPOINT,
        auth=api_key_auth("k"),
    )

    with pytest.raises(PiiUnavailableError):
        detector.analyze("Mi email es ana@example.com", "es")


class FakeCredential:
    def __init__(self) -> None:
        self.calls = 0

    def get_token(self, *scopes: str, **_: Any) -> AccessToken:
        assert scopes == (SCOPE,)
        self.calls += 1
        return AccessToken(f"token-{self.calls}", 10_000)


def test_entra_id_token_is_cached_until_five_minutes_before_expiry() -> None:
    credential = FakeCredential()
    now = [1_000.0]
    headers = entra_id_auth(credential, clock=lambda: now[0])

    assert headers() == {"Authorization": "Bearer token-1"}
    now[0] = 9_699.0
    assert headers() == {"Authorization": "Bearer token-1"}
    now[0] = 9_700.0
    assert headers() == {"Authorization": "Bearer token-2"}
    assert credential.calls == 2


async def test_filter_redacts_with_the_service_markers() -> None:
    detector = _detector(FakeLanguage({"José Muñoz": ("Person", 0.95)}))

    text, codes = await pii_filter(detector)("Me llamo José Muñoz", ANA)

    assert text == "Me llamo <PERSON>"
    assert codes == (PII_REDACTED,)


async def test_filter_falls_back_to_patterns_when_the_service_throttles() -> None:
    text, codes = await pii_filter(_detector(FakeLanguage(status=429)))(
        "Me llamo José, mi email es ana@example.com", ANA
    )

    assert text == "Me llamo José, mi email es <EMAIL_ADDRESS>"
    assert codes == (PII_FALLBACK, PII_REDACTED)
