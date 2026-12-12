"""Parser local y sin coste (pasada 3.P1): Markdown y texto tal cual, HTML a Markdown.

Lo que no sabe leer (PDF, Office, imágenes) lo rechaza: eso es trabajo de los parsers gestionados
(Document Intelligence, Bedrock Data Automation, Layout Parser de Document AI; 3.P2). El HTML se
convierte con la librería estándar: títulos, párrafos, listas y **tablas** (que es lo que un
troceo ingenuo destroza).
"""

from __future__ import annotations

import mimetypes
import re
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from genaipocs_core.ports import (
    DocumentParserPort,
    DocumentRejectedError,
    ParsedDocument,
    SourceObject,
)

MARKDOWN_TYPES = frozenset({".md", ".markdown", ".txt"})
HTML_TYPES = frozenset({".html", ".htm"})
_BLOCKS = frozenset({"p", "div", "section", "article", "header", "footer", "main", "li"})
_SKIP = frozenset({"script", "style", "head", "nav"})
# Fila separadora de una tabla Markdown (`|---|`, `| :--- | ---: |`).
_TABLE_RULE = re.compile(r"^\|\s*:?-{3,}", re.MULTILINE)


_HTML_TABLE = re.compile(r"<table\b.*?</table>", re.IGNORECASE | re.DOTALL)
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_FIGURE_TAGS = re.compile(r"</?(figure|figcaption)\b[^>]*>", re.IGNORECASE)
_BLANK_LINES = re.compile(r"\n{3,}")


def extension(source: SourceObject) -> str:
    return PurePosixPath(urlsplit(source.uri).path).suffix.lower()


def mime_type(source: SourceObject) -> str:
    """El tipo que guarda el almacén o, si no lo hay, el de la extensión (Document AI lo exige)."""
    if source.content_type and source.content_type != "application/octet-stream":
        return source.content_type.split(";")[0].strip()
    guessed = mimetypes.guess_type(f"x{extension(source)}")[0]
    if guessed is None:
        raise DocumentRejectedError(f"Tipo de fichero desconocido: {source.uri}")
    return guessed


def normalize_markdown(text: str) -> str:
    """El mismo Markdown venga del parser que venga (3.P2).

    Document Intelligence escribe las tablas en HTML dentro del Markdown y marca páginas y
    cabeceras con comentarios (`<!-- PageBreak -->`, `<!-- PageHeader="..." -->`): las tablas
    pasan a Markdown (así el troceo las reconoce y repite la cabecera) y los comentarios se van.
    """
    text = _HTML_TABLE.sub(lambda m: "\n\n" + html_to_markdown(m.group(0))[0] + "\n\n", text)
    text = _FIGURE_TAGS.sub("", _HTML_COMMENT.sub("", text))
    lines = [line.rstrip() for line in text.splitlines()]
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()


def decode_text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DocumentRejectedError("El texto no es UTF-8") from exc


def markdown_table(rows: list[list[str]]) -> str:
    """Primera fila = cabecera. Las barras del contenido se escapan para no romper columnas."""
    width = max(len(row) for row in rows)
    cells = [[c.replace("|", "\\|") for c in row] + [""] * (width - len(row)) for row in rows]
    lines = ["| " + " | ".join(cells[0]) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(row) + " |" for row in cells[1:]]
    return "\n".join(lines)


class _HtmlToMarkdown(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self.tables = 0
        self._text: list[str] = []
        self._prefix = ""
        self._skip = 0
        self._rows: list[list[str]] | None = None
        self._cell: list[str] | None = None

    def _flush(self) -> None:
        text = " ".join("".join(self._text).split())
        if text:
            self.blocks.append(self._prefix + text)
        self._text, self._prefix = [], ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP:
            self._skip += 1
        elif tag == "table":
            self._flush()
            self._rows = []
        elif tag == "tr" and self._rows is not None:
            self._rows.append([])
        elif tag in ("td", "th") and self._rows is not None:
            self._cell = []
        elif tag == "br":
            self._text.append(" ")
        elif tag in _BLOCKS or (len(tag) == 2 and tag[0] == "h" and tag[1] in "123456"):
            self._flush()
            if tag[0] == "h" and tag[1:].isdigit():
                self._prefix = "#" * int(tag[1]) + " "
            elif tag == "li":
                self._prefix = "- "

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in ("td", "th") and self._cell is not None and self._rows:
            self._rows[-1].append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "table" and self._rows is not None:
            rows = [row for row in self._rows if row]
            if rows:
                self.blocks.append(markdown_table(rows))
                self.tables += 1
            self._rows = None
        elif tag in _BLOCKS or (len(tag) == 2 and tag[0] == "h"):
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._cell is not None:
            self._cell.append(data)
        elif self._rows is None:
            self._text.append(data)

    def markdown(self) -> str:
        self._flush()
        return "\n\n".join(self.blocks)


def html_to_markdown(html: str) -> tuple[str, int]:
    parser = _HtmlToMarkdown()
    parser.feed(html)
    parser.close()
    return parser.markdown(), parser.tables


class LocalDocumentParser:
    """`DOCUMENTS__PARSER=local`: sin red ni coste."""

    name = "local"

    async def parse(self, source: SourceObject) -> ParsedDocument:
        ext = extension(source)
        if ext in MARKDOWN_TYPES:
            text = decode_text(source.data)
            return ParsedDocument(text.strip(), self.name, tables=text.count("\n|---"))
        if ext in HTML_TYPES or source.content_type.startswith("text/html"):
            markdown, tables = html_to_markdown(decode_text(source.data))
            return ParsedDocument(markdown, self.name, tables=tables)
        raise DocumentRejectedError(
            f"El parser local no lee '{ext or source.content_type}': usa un parser gestionado "
            "(DOCUMENTS__PARSER)."
        )


class PlainTextFirst:
    """Decorador de un parser gestionado: el texto plano (Markdown, `.txt`) va al parser local.

    Document Intelligence rechaza el Markdown con `400 InvalidContent` ("format is unsupported",
    medido en la 14 A.3) y no aporta nada a un fichero que ya es texto: el local lo lee exacto y
    gratis. El resto (PDF, HTML, Office) sigue en el gestionado.
    """

    def __init__(self, parser: DocumentParserPort) -> None:
        self._parser = parser
        self._local = LocalDocumentParser()

    @property
    def name(self) -> str:
        return self._parser.name

    async def parse(self, source: SourceObject) -> ParsedDocument:
        is_text = extension(source) in MARKDOWN_TYPES  # el mismo criterio que el parser local
        return await (self._local if is_text else self._parser).parse(source)
