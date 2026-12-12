"""Parsers gestionados (3.P2) con dobles: Document Intelligence, Bedrock Data Automation y Layout
Parser de Document AI, sin red ni coste.

Cada doble devuelve la **forma documentada** de su servicio para la misma guía de recinto
(`data/documents/venue_guide/venue-guide-ribera-es.pdf`): Markdown con tablas en HTML y
comentarios de página (Azure), JSON de salida estándar (AWS) y árbol de bloques (GCP). El test de
paridad exige que, normalizado, salga el mismo Markdown de tabla en las tres nubes. Las respuestas
reales se capturan en la nube (`docs/pendientes-cloud.md`, 3.P).
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from azure.core.exceptions import HttpResponseError
from botocore.exceptions import ClientError
from google.api_core.exceptions import InvalidArgument
from google.cloud import documentai_v1 as documentai

from genaipocs_core.adapters.azure_document_intelligence import DocumentIntelligenceParser
from genaipocs_core.adapters.bedrock_data_automation import BedrockDataAutomationParser
from genaipocs_core.adapters.document_parsers import PlainTextFirst, mime_type, normalize_markdown
from genaipocs_core.adapters.documents_factory import build_document_parser
from genaipocs_core.adapters.gcp_layout_parser import LayoutParser
from genaipocs_core.adapters.memory import InMemoryParseCache
from genaipocs_core.application.ingestion import CachingDocumentParser, SentenceChunker
from genaipocs_core.config import DocumentsSettings, Settings
from genaipocs_core.ports import (
    DocumentParserPort,
    DocumentRejectedError,
    ParsedDocument,
    SourceObject,
)

PDF = SourceObject("s3://docs/venue_guide/venue-guide-ribera-es.pdf", b"%PDF-1.4 ...")
ZONES = [
    ["Zona", "Aforo", "Precio", "Accesible"],
    ["Platea", "420", "38 €", "Sí (filas 1-3)"],
    ["Anfiteatro", "180", "29 €", "No"],
]
EXPECTED_TABLE = (
    "| Zona | Aforo | Precio | Accesible |\n|---|---|---|---|\n"
    "| Platea | 420 | 38 € | Sí (filas 1-3) |\n| Anfiteatro | 180 | 29 € | No |"
)

# --- Azure: Markdown con tablas en HTML (formato de salida `markdown` de la API v4.0) ---------

AZURE_CONTENT = (
    '<!-- PageHeader="Genaipocs · partners" -->\n\n'
    "# Guía del recinto: Teatro de la Ribera (Sevilla)\n\n"
    "Ficha técnica que el partner entrega a Genaipocs.\n\n"
    "## Zonas, aforo y precio de referencia\n\n"
    "<table>\n<tr>\n<th>Zona</th>\n<th>Aforo</th>\n<th>Precio</th>\n<th>Accesible</th>\n</tr>\n"
    "<tr>\n<td>Platea</td>\n<td>420</td>\n<td>38 €</td>\n<td>Sí (filas 1-3)</td>\n</tr>\n"
    "<tr>\n<td>Anfiteatro</td>\n<td>180</td>\n<td>29 €</td>\n<td>No</td>\n</tr>\n</table>\n\n"
    '<!-- PageNumber="1" -->\n<!-- PageBreak -->\n\n'
    "## Accesos y horarios\n\nNo se permite el acceso una vez iniciada la función."
)


class FakePoller:
    def __init__(self, result: Any) -> None:
        self._result = result

    async def result(self) -> Any:
        return self._result


class FakeDocumentIntelligence:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, Any, Any]] = []

    async def begin_analyze_document(
        self, model_id: str, body: Any, *, output_content_format: Any
    ) -> FakePoller:
        self.calls.append((model_id, body, output_content_format))
        if self.error:
            raise self.error
        return FakePoller(
            SimpleNamespace(
                content=AZURE_CONTENT,
                content_format="markdown",
                pages=[object(), object()],
                tables=[object()],
            )
        )


def _http_error(status: int) -> HttpResponseError:
    error = HttpResponseError(message=f"HTTP {status}")
    error.status_code = status
    return error


# --- AWS: salida estándar de BDA (InvokeDataAutomation, síncrona) ------------------------------

BDA_STANDARD_OUTPUT = {
    "metadata": {
        "logical_subdocument_id": "1",
        "semantic_modality": "DOCUMENT",
        "number_of_pages": 2,
        "file_type": "PDF",
    },
    "document": {
        "representation": {
            "markdown": (
                "# Guía del recinto: Teatro de la Ribera (Sevilla)\n\n"
                "Ficha técnica que el partner entrega a Genaipocs.\n\n"
                "## Zonas, aforo y precio de referencia\n\n"
                "| Zona | Aforo | Precio | Accesible |\n|---|---|---|---|\n"
                "| Platea | 420 | 38 € | Sí (filas 1-3) |\n| Anfiteatro | 180 | 29 € | No |\n\n"
                "## Accesos y horarios\n\nNo se permite el acceso una vez iniciada la función."
            ),
        },
        "statistics": {"element_count": 6, "table_count": 1, "figure_count": 0},
    },
    "pages": [{"page_index": 0}, {"page_index": 1}],
}


class FakeBda:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def invoke_data_automation(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return {
            "semanticModality": "DOCUMENT",
            "outputSegments": [{"standardOutput": json.dumps(BDA_STANDARD_OUTPUT)}],
        }


# --- GCP: árbol de bloques del Layout Parser ---------------------------------------------------

Block = documentai.Document.DocumentLayout.DocumentLayoutBlock


def _text(text: str, kind: str = "paragraph", *children: Any, page: int = 1) -> Any:
    return Block(
        text_block=Block.LayoutTextBlock(text=text, type_=kind, blocks=list(children)),
        page_span=Block.LayoutPageSpan(page_start=page, page_end=page),
    )


def _row(cells: list[str]) -> Any:
    return Block.LayoutTableRow(cells=[Block.LayoutTableCell(blocks=[_text(c)]) for c in cells])


def layout_document() -> Any:
    table = Block(
        table_block=Block.LayoutTableBlock(
            header_rows=[_row(ZONES[0])], body_rows=[_row(r) for r in ZONES[1:]]
        ),
        page_span=Block.LayoutPageSpan(page_start=1, page_end=1),
    )
    rules = Block(
        list_block=Block.LayoutListBlock(
            type_="unordered",
            list_entries=[
                Block.LayoutListEntry(blocks=[_text("Sin acceso iniciada la función.", page=2)]),
                Block.LayoutListEntry(blocks=[_text("Guardarropa hasta 15 min después.", page=2)]),
            ],
        ),
        page_span=Block.LayoutPageSpan(page_start=2, page_end=2),
    )
    return documentai.Document(
        document_layout=documentai.Document.DocumentLayout(
            blocks=[
                _text("Genaipocs · partners", "header"),
                _text(
                    "Guía del recinto: Teatro de la Ribera (Sevilla)",
                    "heading-1",
                    _text("Ficha técnica que el partner entrega a Genaipocs."),
                    _text("Zonas, aforo y precio de referencia", "heading-2", table),
                ),
                _text("Accesos y horarios", "heading-2", rules, page=2),
                _text("Página 2", "footer", page=2),
            ]
        )
    )


class FakeDocumentAi:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.requests: list[Any] = []

    async def process_document(self, *, request: Any) -> Any:
        self.requests.append(request)
        if self.error:
            raise self.error
        return documentai.ProcessResponse(document=layout_document())


# --- Tests -------------------------------------------------------------------------------------


async def test_azure_asks_for_markdown_and_normalizes_html_tables_and_page_comments() -> None:
    client = FakeDocumentIntelligence()

    parsed = await DocumentIntelligenceParser(client).parse(PDF)

    model_id, body, content_format = client.calls[0]
    assert (model_id, body.bytes_source, content_format) == (
        "prebuilt-layout",
        PDF.data,
        "markdown",
    )
    assert (parsed.parser, parsed.pages, parsed.tables) == ("azure-di-layout", 2, 1)
    assert EXPECTED_TABLE in parsed.markdown
    assert "<!--" not in parsed.markdown and "<table" not in parsed.markdown


@pytest.mark.parametrize(
    ("status", "permanent"), [(400, True), (415, True), (429, False), (503, False)]
)
async def test_azure_rejects_unreadable_files_and_lets_transient_errors_retry(
    status: int, permanent: bool
) -> None:
    parser = DocumentIntelligenceParser(FakeDocumentIntelligence(_http_error(status)))

    expected = DocumentRejectedError if permanent else HttpResponseError
    with pytest.raises(expected):
        await parser.parse(PDF)


async def test_bda_sends_bytes_inline_with_the_project_and_the_eu_profile() -> None:
    client = FakeBda()
    parser = BedrockDataAutomationParser(
        client,
        project_arn="arn:aws:bedrock:eu-west-1:123:data-automation-project/p",
        profile_arn="arn:aws:bedrock:eu-west-1:123:data-automation-profile/eu.data-automation-v1",
    )

    parsed = await parser.parse(PDF)

    call = client.calls[0]
    assert call["inputConfiguration"] == {"bytes": PDF.data}
    assert call["dataAutomationConfiguration"]["stage"] == "LIVE"
    assert call["dataAutomationProfileArn"].endswith("/eu.data-automation-v1")
    assert (parsed.parser, parsed.pages, parsed.tables) == ("aws-bda", 2, 1)
    assert EXPECTED_TABLE in parsed.markdown


@pytest.mark.parametrize(
    ("code", "permanent"), [("ValidationException", True), ("ThrottlingException", False)]
)
async def test_bda_maps_validation_to_rejection(code: str, permanent: bool) -> None:
    error = ClientError({"Error": {"Code": code, "Message": "x"}}, "InvokeDataAutomation")
    parser = BedrockDataAutomationParser(FakeBda(error), project_arn="p", profile_arn="q")

    with pytest.raises(DocumentRejectedError if permanent else ClientError):
        await parser.parse(PDF)


async def test_layout_parser_turns_the_block_tree_into_markdown_without_headers_or_footers() -> (
    None
):
    client = FakeDocumentAi()
    parser = LayoutParser(client, processor="projects/p/locations/eu/processors/x")

    parsed = await parser.parse(PDF)

    request = client.requests[0]
    assert request.name == "projects/p/locations/eu/processors/x"
    assert request.raw_document.mime_type == "application/pdf"
    assert (parsed.parser, parsed.pages, parsed.tables) == ("gcp-layout-parser", 2, 1)
    assert parsed.markdown.startswith("# Guía del recinto: Teatro de la Ribera (Sevilla)\n\n")
    assert EXPECTED_TABLE in parsed.markdown
    assert "- Sin acceso iniciada la función.\n- Guardarropa" in parsed.markdown
    assert "Genaipocs · partners" not in parsed.markdown and "Página 2" not in parsed.markdown


async def test_layout_parser_rejects_what_document_ai_cannot_process() -> None:
    error = InvalidArgument("más de 15 páginas")  # type: ignore[no-untyped-call]
    parser = LayoutParser(FakeDocumentAi(error), processor="p")

    with pytest.raises(DocumentRejectedError, match="15 páginas"):
        await parser.parse(PDF)


async def test_the_three_clouds_give_the_same_table_and_the_chunker_keeps_its_header() -> None:
    parsers: list[DocumentParserPort] = [
        DocumentIntelligenceParser(FakeDocumentIntelligence()),
        BedrockDataAutomationParser(FakeBda(), project_arn="p", profile_arn="q"),
        LayoutParser(FakeDocumentAi(), processor="p"),
    ]

    results = [await p.parse(PDF) for p in parsers]

    chunker = SentenceChunker(max_words=12, overlap_words=0)
    for parsed in results:
        assert EXPECTED_TABLE in parsed.markdown
        rows = [
            c for c in chunker.split(parsed.markdown) if "| Platea |" in c or "| Anfiteatro |" in c
        ]
        # Cada fila viaja con la cabecera: el fragmento dice qué es "420" y qué es "38 €".
        assert rows and all("| Zona | Aforo | Precio | Accesible |" in c for c in rows)


# --- Normalización, caché y fábrica -----------------------------------------------------------


def test_normalize_markdown_is_idempotent_and_keeps_markdown_tables() -> None:
    once = normalize_markdown(AZURE_CONTENT)

    assert normalize_markdown(once) == once
    assert "\n\n\n" not in once


def test_mime_type_prefers_the_store_and_falls_back_to_the_extension() -> None:
    assert mime_type(SourceObject("s3://d/faq/a.pdf", b"", "application/octet-stream")) == (
        "application/pdf"
    )
    assert mime_type(SourceObject("s3://d/faq/a.bin", b"", "text/html; charset=utf-8")) == (
        "text/html"
    )
    with pytest.raises(DocumentRejectedError):
        mime_type(SourceObject("s3://d/faq/a.zzz", b""))


class CountingParser:
    name = "counting"

    def __init__(self, fail_first: bool = False) -> None:
        self.calls = 0
        self.fail_first = fail_first

    async def parse(self, source: SourceObject) -> ParsedDocument:
        self.calls += 1
        if self.fail_first and self.calls == 1:
            raise TimeoutError("servicio lento")
        return ParsedDocument(f"# {source.uri}", self.name)


async def test_cache_pays_once_per_file_content_not_per_path() -> None:
    inner = CountingParser()
    parser = CachingDocumentParser(inner, InMemoryParseCache())

    first = await parser.parse(SourceObject("s3://d/faq/a-es.pdf", b"mismo"))
    again = await parser.parse(SourceObject("s3://d/faq/a-es.pdf", b"mismo"))
    moved = await parser.parse(SourceObject("gs://d/faq/a-es.pdf", b"mismo"))
    changed = await parser.parse(SourceObject("s3://d/faq/a-es.pdf", b"otro"))

    assert inner.calls == 2 and parser.hits == 2
    assert first == again == moved
    assert changed.markdown == "# s3://d/faq/a-es.pdf"
    assert parser.name == "counting"


async def test_plain_text_skips_the_managed_parser() -> None:
    # 14 A.3: Document Intelligence devuelve 400 InvalidContent con Markdown.
    inner = CountingParser()
    parser = PlainTextFirst(inner)

    markdown = await parser.parse(SourceObject("blob://d/faq/a-en.md", b"# FAQ\n\nHola"))
    plain = await parser.parse(SourceObject("s3://d/faq/b.txt", b"texto"))
    pdf = await parser.parse(PDF)

    assert (markdown.markdown, markdown.parser) == ("# FAQ\n\nHola", "local")
    assert plain.parser == "local"
    assert pdf.parser == "counting" and inner.calls == 1
    assert parser.name == "counting"


async def test_cache_never_stores_a_failure() -> None:
    inner = CountingParser(fail_first=True)
    parser = CachingDocumentParser(inner, InMemoryParseCache())

    with pytest.raises(TimeoutError):
        await parser.parse(SourceObject("s3://d/faq/a-es.pdf", b"x"))
    await parser.parse(SourceObject("s3://d/faq/a-es.pdf", b"x"))

    assert inner.calls == 2 and parser.hits == 0


@pytest.mark.parametrize(
    ("parser", "fields", "error"),
    [
        ("azure", {}, "DOCUMENTS__AZURE_ENDPOINT"),
        ("aws", {"bda_project_arn": "p"}, "DOCUMENTS__BDA_PROFILE_ARN"),
        ("gcp", {"gcp_processor": "eu/x"}, "projects/<p>/locations/<l>/processors/<id>"),
    ],
)
def test_factory_refuses_cloud_parsers_without_their_terraform_outputs(
    parser: str, fields: dict[str, str], error: str
) -> None:
    documents = DocumentsSettings.model_validate({"parser": parser, **fields})
    settings = Settings(_env_file=None, documents=documents)

    with pytest.raises(ValueError, match=error):
        build_document_parser(settings)
