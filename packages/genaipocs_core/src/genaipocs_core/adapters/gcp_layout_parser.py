"""Parser gestionado de GCP (3.P2): Layout Parser de Document AI (`LAYOUT_PARSER_PROCESSOR`).

Equivalencias: Document Intelligence (`adapters/azure_document_intelligence.py`) y Bedrock Data
Automation (`adapters/bedrock_data_automation.py`). A diferencia de los otros dos, **no devuelve
Markdown**: devuelve un árbol (`document_layout.blocks`) de bloques de texto (`paragraph`,
`subtitle`, `heading-1`...`heading-5`, `header`, `footer`), tablas y listas, que aquí se
convierte a Markdown. Las cabeceras y pies de página se descartan (ruido en cada página).

Versión: la por defecto del procesador (v1.0, estable, en `eu`). La v1.6 solo existe en `global`
(sin residencia de datos) y la v3.5 (Gemini 3.5 Flash) no documenta su región: se elige con
`DOCUMENTS__GCP_PROCESSOR_VERSION` cuando se haya comprobado. Online: hasta 15 páginas y 20 MB
por fichero. Coste: 10 $ por 1.000 páginas, troceo incluido.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Self

from genaipocs_core.adapters.document_parsers import markdown_table, mime_type, normalize_markdown
from genaipocs_core.ports import DocumentRejectedError, ParsedDocument, SourceObject

if TYPE_CHECKING:
    from genaipocs_core.config import DocumentsSettings, GcpSettings

_HEADING = re.compile(r"^heading-([1-6])$")
_NOISE = frozenset({"header", "footer"})
_LOCATION = re.compile(r"^projects/[^/]+/locations/([^/]+)/processors/[^/]+$")


def _which(block: Any) -> str | None:
    for kind in ("text_block", "table_block", "list_block"):
        if kind in block:
            return kind
    return None


def _cell_text(cell: Any) -> str:
    return " ".join(" ".join(part for b in cell.blocks for part in _render(b)).split())


def _render(block: Any) -> list[str]:
    """Un bloque (y sus hijos) en párrafos de Markdown."""
    kind = _which(block)
    if kind == "text_block":
        text_block = block.text_block
        if text_block.type_ in _NOISE:
            return []
        own: list[str] = []
        text = " ".join(text_block.text.split())
        if text:
            heading = _HEADING.match(text_block.type_)
            own.append(f"{'#' * int(heading.group(1))} {text}" if heading else text)
        return own + [part for child in text_block.blocks for part in _render(child)]
    if kind == "table_block":
        table = block.table_block
        rows = [
            [_cell_text(c) for c in row.cells] for row in [*table.header_rows, *table.body_rows]
        ]
        rows = [row for row in rows if any(row)]
        parts = [table.caption] if table.caption else []
        return parts + ([markdown_table(rows)] if rows else [])
    if kind == "list_block":
        ordered = block.list_block.type_ == "ordered"
        items = []
        for index, entry in enumerate(block.list_block.list_entries, start=1):
            text = " ".join(" ".join(_render(b)) for b in entry.blocks).strip()
            if text:
                items.append(f"{index}. {text}" if ordered else f"- {text}")
        return ["\n".join(items)] if items else []
    return []  # image_block u otros: sin texto que indexar.


def layout_to_markdown(document: Any) -> tuple[str, int]:
    """(Markdown, tablas) del `document_layout` de la respuesta."""
    blocks = list(document.document_layout.blocks)
    tables = 0
    stack = list(blocks)
    while stack:  # Las tablas pueden ir anidadas dentro de un título.
        block = stack.pop()
        kind = _which(block)
        if kind == "table_block":
            tables += 1
        elif kind == "text_block":
            stack.extend(block.text_block.blocks)
    return "\n\n".join(part for b in blocks for part in _render(b)), tables


def _pages(document: Any) -> int:
    ends = [b.page_span.page_end for b in document.document_layout.blocks if "page_span" in b]
    return max(ends, default=1)


class LayoutParser:
    name = "gcp-layout-parser"

    def __init__(self, client: Any, *, processor: str) -> None:
        self._client = client
        self._processor = processor

    @classmethod
    def from_settings(cls, settings: DocumentsSettings, gcp: GcpSettings) -> Self:
        from google.api_core.client_options import ClientOptions
        from google.cloud import documentai_v1

        from genaipocs_core.adapters.gcp_auth import gcp_credentials

        match = _LOCATION.match(settings.gcp_processor)
        if match is None:
            raise ValueError(
                "DOCUMENTS__GCP_PROCESSOR debe ser projects/<p>/locations/<l>/processors/<id>."
            )
        # Endpoint regional (`eu-documentai.googleapis.com`): el documento no sale de la UE.
        client = documentai_v1.DocumentProcessorServiceAsyncClient(
            credentials=gcp_credentials(gcp),
            client_options=ClientOptions(
                api_endpoint=f"{match.group(1)}-documentai.googleapis.com"
            ),
        )
        processor = settings.gcp_processor
        if settings.gcp_processor_version:
            processor = f"{processor}/processorVersions/{settings.gcp_processor_version}"
        return cls(client, processor=processor)

    async def parse(self, source: SourceObject) -> ParsedDocument:
        from google.api_core.exceptions import InvalidArgument
        from google.cloud import documentai_v1

        request = documentai_v1.ProcessRequest(
            name=self._processor,
            raw_document=documentai_v1.RawDocument(
                content=source.data, mime_type=mime_type(source)
            ),
        )
        try:
            response = await self._client.process_document(request=request)
        except InvalidArgument as exc:  # Formato no admitido, más de 15 páginas, > 20 MB...
            raise DocumentRejectedError(f"Layout Parser: {exc.message}") from exc
        markdown, tables = layout_to_markdown(response.document)
        return ParsedDocument(
            normalize_markdown(markdown),
            self.name,
            pages=_pages(response.document),
            tables=tables,
        )
