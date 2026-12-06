"""Detector de PII con Amazon Comprehend (8.P2) y suelo de patrones de los detectores de nube.

El `Stubber` de botocore valida cada petición contra el modelo de la API instalada y devuelve la
respuesta guionizada sin red: posiciones calculadas sobre el texto enviado. Se sustituye por
respuestas capturadas en la primera validación en la nube.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber

from genaipocs_core.application.tools import ToolContext
from harness.pii import (
    PII_FALLBACK,
    PII_REDACTED,
    PiiSpan,
    PiiUnavailableError,
    WithPatternFloor,
    pii_filter,
)
from harness.pii_aws import MAX_BYTES, ComprehendPiiDetector

ANA = ToolContext(customer_id="cus_1")


@pytest.fixture
def comprehend() -> Iterator[tuple[Any, Stubber]]:
    client = boto3.client(
        "comprehend",
        region_name="eu-west-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    with Stubber(client) as stubber:
        yield client, stubber
        stubber.assert_no_pending_responses()


def _entity(text: str, quote: str, kind: str, score: float = 0.99) -> dict[str, Any]:
    start = text.index(quote)
    return {"Type": kind, "Score": score, "BeginOffset": start, "EndOffset": start + len(quote)}


def _expect(stubber: Stubber, text: str, entities: list[dict[str, Any]], lang: str = "es") -> None:
    stubber.add_response(
        "detect_pii_entities", {"Entities": entities}, {"Text": text, "LanguageCode": lang}
    )


def test_offsets_map_to_presidio_entities_and_business_types_are_ignored(
    comprehend: tuple[Any, Stubber],
) -> None:
    client, stubber = comprehend
    text = "Soy José Muñoz, vivo en Calle Mayor 1 y voy el 12 de marzo; ana@example.com"
    _expect(
        stubber,
        text,
        [
            _entity(text, "José Muñoz", "NAME"),
            _entity(text, "Calle Mayor 1", "ADDRESS"),
            _entity(text, "12 de marzo", "DATE_TIME"),
            _entity(text, "ana@example.com", "EMAIL"),
        ],
    )

    spans = ComprehendPiiDetector(client).analyze(text, "es")

    assert [(s.entity, text[s.start : s.end]) for s in spans] == [
        ("PERSON", "José Muñoz"),
        ("EMAIL_ADDRESS", "ana@example.com"),
    ]


def test_low_scores_are_dropped(comprehend: tuple[Any, Stubber]) -> None:
    client, stubber = comprehend
    text = "Vi a Rosalía; my phone is 600 123 456"
    _expect(
        stubber,
        text,
        [_entity(text, "Rosalía", "NAME", 0.55), _entity(text, "600 123 456", "PHONE", 0.9)],
        lang="en",
    )

    [span] = ComprehendPiiDetector(client, min_score=0.8).analyze(text, "en")

    assert (span.entity, span.score) == ("PHONE_NUMBER", 0.9)


def test_unsupported_language_long_text_and_blank_text_skip_the_call(
    comprehend: tuple[Any, Stubber],
) -> None:
    client, _ = comprehend
    detector = ComprehendPiiDetector(client)

    assert detector.analyze("   ", "es") == []
    with pytest.raises(PiiUnavailableError, match="«fr»"):
        detector.analyze("Je m'appelle Anne", "fr")
    # 100 KB de UTF-8, no de caracteres: las tildes cuentan doble.
    with pytest.raises(PiiUnavailableError, match="bytes"):
        detector.analyze("á" * (MAX_BYTES // 2 + 1), "es")


@pytest.mark.parametrize(
    "error",
    ["ThrottlingException", "TextSizeLimitExceededException", "InternalServerException"],
)
def test_api_errors_are_unavailable(comprehend: tuple[Any, Stubber], error: str) -> None:
    client, stubber = comprehend
    stubber.add_client_error("detect_pii_entities", service_error_code=error)

    with pytest.raises(PiiUnavailableError):
        ComprehendPiiDetector(client).analyze("Mi email es ana@example.com", "es")


def test_offsets_out_of_the_text_are_unavailable(comprehend: tuple[Any, Stubber]) -> None:
    client, stubber = comprehend
    text = "Mi email es ana@example.com"
    entity = _entity(text, "ana@example.com", "EMAIL")
    entity["EndOffset"] += 1
    _expect(stubber, text, [entity])

    with pytest.raises(PiiUnavailableError):
        ComprehendPiiDetector(client).analyze(text, "es")


async def test_pattern_floor_adds_what_the_service_does_not_know(
    comprehend: tuple[Any, Stubber],
) -> None:
    """Comprehend no tiene NIF/NIE: con la unión, se redactan igual."""
    client, stubber = comprehend
    text = "Soy José Muñoz, NIE X1234567L y DNI 12345678Z"
    _expect(stubber, text, [_entity(text, "José Muñoz", "NAME")])

    redacted, codes = await pii_filter(WithPatternFloor(ComprehendPiiDetector(client)))(text, ANA)

    assert redacted == "Soy <PERSON>, NIE <ES_NIE> y DNI <ES_NIF>"
    assert codes == (PII_REDACTED,)


async def test_overlapping_detections_are_redacted_once() -> None:
    class Service:
        def analyze(self, text: str, language: str) -> list[PiiSpan]:
            start = text.index("ana@")
            return [PiiSpan("EMAIL_ADDRESS", start, start + len("ana@example.com"), 0.9)]

    redacted, _ = await pii_filter(WithPatternFloor(Service()))("Escribe a ana@example.com", ANA)

    assert redacted == "Escribe a <EMAIL_ADDRESS>"


async def test_service_down_still_falls_back_to_patterns(comprehend: tuple[Any, Stubber]) -> None:
    client, stubber = comprehend
    stubber.add_client_error("detect_pii_entities", service_error_code="ThrottlingException")
    detector = WithPatternFloor(ComprehendPiiDetector(client))

    redacted, codes = await pii_filter(detector)("Soy José, DNI 12345678Z", ANA)

    # Sin servicio se pierde el nombre, no el DNI; y el turno lo dice (`pii_fallback`).
    assert redacted == "Soy José, DNI <ES_NIF>"
    assert codes == (PII_FALLBACK, PII_REDACTED)
