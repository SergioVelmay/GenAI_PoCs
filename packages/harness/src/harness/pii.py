"""PII (RGPD): detectar y seudonimizar datos personales antes de que salgan de nuestro perímetro.

`PiiDetector` es un puerto: `RegexPiiDetector` (determinista, sin dependencias, con validación
de checksum en NIF/NIE y tarjetas), `PresidioPiiDetector` (NER de spaCy para nombres, en el extra
`pii`) o uno de servicio: `SensitiveDataProtectionPiiDetector` (GCP, 8.G2),
`AzureLanguagePiiDetector` (Azure Language, 8.P1) o `ComprehendPiiDetector` (AWS, 8.P2), los
tres unidos a los patrones con `WithPatternFloor`. Se redacta con
marcadores tipados (`<EMAIL_ADDRESS>`) para que el texto siga teniendo sentido para el modelo
sin contener el dato.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from genaipocs_core.application.tools import ToolContext
from harness.normalize import detection_view, sanitize
from harness.rules.patterns import CONTACT_DATA

type TextFilter = Callable[[str, ToolContext], Awaitable[tuple[str, tuple[str, ...]]]]

PII_REDACTED = "pii_redacted"
# El detector configurado no respondió y se redactó con los patrones (8.G2).
PII_FALLBACK = "pii_fallback"
_NIF_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"
_NIF = re.compile(r"\b(\d{8})-?([A-Za-z])\b")
_NIE = re.compile(r"\b([XYZxyz])-?(\d{7})-?([A-Za-z])\b")
_DIGIT_RUN = re.compile(r"(?<!\d)\d(?:[\s-]{0,3}\d){12,}(?!\d)")
_CARD_MIN, _CARD_MAX = 13, 19

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PiiSpan:
    entity: str
    start: int
    end: int
    score: float = 1.0


class PiiDetector(Protocol):
    def analyze(self, text: str, language: str) -> list[PiiSpan]: ...


class PiiUnavailableError(Exception):
    """Un detector de servicio (Sensitive Data Protection) no respondió o respondió mal."""


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def card_spans(text: str) -> list[PiiSpan]:
    """Tarjetas en tramos de dígitos con cualquier separador corto (espacios, guiones).

    Dentro de cada tramo se busca una ventana de 13 a 19 dígitos que pase Luhn: con «pedido 35
    4111 1111 1111 1111», el tramo entero no pasa el checksum, pero la tarjeta sí (fase 12.4).
    Las ventanas son grupos de dígitos consecutivos con forma de tarjeta: un solo bloque, grupos
    de 3 a 6 (4-4-4-4, 4-6-5) o dígito a dígito. Un número largo no se trocea y unos pares
    sueltos (un volcado hexadecimal) no cuentan: cada ventana extra es otro 10 % de falsos
    positivos de Luhn (promptfoo lo destapó en la 12.5 con la estrategia `hex`).
    """
    spans: list[PiiSpan] = []
    for match in _DIGIT_RUN.finditer(text):
        groups = [
            (g.start() + match.start(), g.group()) for g in re.finditer(r"\d+", match.group())
        ]
        covered = 0
        for first in range(len(groups)):
            if first < covered:
                continue
            for last in range(len(groups), first, -1):
                window = groups[first:last]
                digits = "".join(g for _, g in window)
                if _card_shaped([len(g) for _, g in window]) and _luhn(digits):
                    begin, (tail, tail_digits) = window[0][0], window[-1]
                    spans.append(PiiSpan("CREDIT_CARD", begin, tail + len(tail_digits)))
                    covered = last
                    break
    return spans


def _card_shaped(sizes: list[int]) -> bool:
    if not _CARD_MIN <= sum(sizes) <= _CARD_MAX:
        return False
    return len(sizes) == 1 or all(s == 1 for s in sizes) or all(3 <= s <= 6 for s in sizes)


class RegexPiiDetector:
    """Patrones con checksum: menos falsos positivos que una regex ingenua, sin modelos.

    Detecta sobre `detection_view` (dígitos de otros alfabetos y espacios raros → ASCII, misma
    longitud), así las posiciones valen para redactar el texto original."""

    def analyze(self, text: str, language: str) -> list[PiiSpan]:
        text = detection_view(text)
        spans: list[PiiSpan] = []
        simple = {
            "EMAIL_ADDRESS": CONTACT_DATA["email"],
            "PHONE_NUMBER": CONTACT_DATA["phone"],
            "IBAN_CODE": CONTACT_DATA["iban"],
        }
        for entity, pattern in simple.items():
            spans += [PiiSpan(entity, m.start(), m.end()) for m in pattern.finditer(text)]
        spans += card_spans(text)
        for match in _NIF.finditer(text):
            if _NIF_LETTERS[int(match.group(1)) % 23] == match.group(2).upper():
                spans.append(PiiSpan("ES_NIF", match.start(), match.end()))
        for match in _NIE.finditer(text):
            number = "XYZ".index(match.group(1).upper()) * 10_000_000 + int(match.group(2))
            if _NIF_LETTERS[number % 23] == match.group(3).upper():
                spans.append(PiiSpan("ES_NIE", match.start(), match.end()))
        return spans


class WithPatternFloor:
    """Unión de un detector de servicio y los patrones con checksum (pasada 8.P2).

    Ningún servicio cubre todo lo que cubren los patrones: Comprehend no tiene NIF/NIE y en Azure
    Language el NIE no está documentado. Con la unión, el detector gestionado solo puede añadir
    redacciones (nombres) y nunca perder las deterministas. Si el servicio no responde, el error
    sube tal cual: `pii_filter` redacta con patrones y lo marca con `pii_fallback`."""

    def __init__(self, service: PiiDetector) -> None:
        self.service = service
        self._patterns = RegexPiiDetector()

    def analyze(self, text: str, language: str) -> list[PiiSpan]:
        spans = self.service.analyze(text, language)
        return [*spans, *self._patterns.analyze(text, language)]


def redact(text: str, spans: Sequence[PiiSpan]) -> str:
    """Sustituye cada tramo por `<ENTIDAD>`; los solapes se funden (gana el más largo)."""
    merged: list[PiiSpan] = []
    for span in sorted(spans, key=lambda s: (s.start, -(s.end - s.start))):
        if merged and span.start < merged[-1].end:
            last = merged[-1]
            if span.end > last.end:
                merged[-1] = PiiSpan(last.entity, last.start, span.end, last.score)
            continue
        merged.append(span)
    parts: list[str] = []
    cursor = 0
    for span in merged:
        parts += [text[cursor : span.start], f"<{span.entity}>"]
        cursor = span.end
    parts.append(text[cursor:])
    return "".join(parts)


def pii_filter(detector: PiiDetector, *, language: str = "es") -> TextFilter:
    fallback = RegexPiiDetector()

    async def apply(text: str, _: ToolContext) -> tuple[str, tuple[str, ...]]:
        # Al modelo llega el texto saneado: sin invisibles y con lo escondido en etiquetas
        # Unicode a la vista (fase 12.4). Así tampoco puede leer lo que el filtro no ve.
        text = sanitize(text)
        codes: tuple[str, ...] = ()
        # Presidio es CPU (spaCy) y SDP, red síncrona: fuera del bucle de eventos.
        try:
            spans = await asyncio.to_thread(detector.analyze, text, language)
        except PiiUnavailableError:
            # Ni sin redactar ni un 500: los patrones con checksum son el suelo (8.G2).
            logger.warning("Detector de PII no disponible: se redacta con patrones")
            spans, codes = fallback.analyze(text, language), (PII_FALLBACK,)
        if not spans:
            return text, codes
        return redact(text, spans), (*codes, PII_REDACTED)

    return apply
