"""Puertos del origen de documentos y del parsing (pasada 3.P).

El mensaje de indexación ya no tiene por qué llevar el texto: con *claim-check* lleva la ruta del
objeto (`s3://`, `gs://`, URL de Blob o `file://`), el worker lo descarga con un
`DocumentSourcePort` y un `DocumentParserPort` lo convierte en Markdown (tablas y títulos
incluidos) antes del troceo.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True, slots=True)
class SourceObject:
    uri: str
    data: bytes
    # Tal como lo guarda el almacén; vacío si no lo sabe (el parser decide por la extensión).
    content_type: str = ""
    # Metadatos del objeto (S3, Blob, Cloud Storage o el sidecar local), sin decodificar.
    metadata: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    markdown: str
    parser: str
    pages: int = 1
    tables: int = 0


class DocumentNotFoundError(Exception):
    """El objeto ya no existe (borrado después de publicarse el evento): no es un fallo."""


class DocumentRejectedError(Exception):
    """Ruta, formato o metadatos inválidos: reintentar no lo arregla (va a la DLQ)."""


class DocumentSourcePort(Protocol):
    def accepts(self, uri: str) -> bool:
        """Solo descarga de su bucket o contenedor: una ruta ajena se rechaza (confused deputy)."""
        ...

    async def fetch(self, uri: str) -> SourceObject: ...


class DocumentParserPort(Protocol):
    @property
    def name(self) -> str:
        """Entra en los metadatos del documento: cambiar de parser fuerza a reindexar."""
        ...

    async def parse(self, source: SourceObject) -> ParsedDocument: ...


class ParseCachePort(Protocol):
    """Resultado de un parser gestionado por (parser, sha256 del fichero): se paga una vez.

    El ledger evita reembeber, pero solo después de parsear (su hash es el del Markdown). Sin
    esta caché, cada reentrega o republicación de un PDF sin cambios volvería a pagar el parsing.
    """

    async def get(self, parser: str, source_sha256: str) -> ParsedDocument | None: ...

    async def put(self, source_sha256: str, parsed: ParsedDocument) -> None: ...
