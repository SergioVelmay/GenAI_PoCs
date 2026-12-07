"""Caso de uso: de un objeto publicado (PDF, Office, HTML, Markdown) a un `KnowledgeDocument`.

Convenciones comunes a las tres nubes y al disco local (pasada 3.P):

- **Ruta** `.../<doc_type>/<document_id>.<ext>`: el id y el tipo salen de la ruta, no del
  contenido. Así un *borrado* (cuyo objeto ya no existe) también sabe qué documento retirar.
- **Metadatos** del objeto: `language` (obligatorio), `title` y el resto (`city`, `category`,
  `acl`...) pasan a `KnowledgeDocument.metadata`. Sin `acl`, la decide el dominio por el tipo
  (`classify_acl`: cerrado por defecto). S3 y Blob solo admiten ASCII en los metadatos:
  los valores viajan codificados por porcentaje (`encode_metadata`) y se decodifican aquí.
- El documento lleva `source_uri` y `parser` en sus metadatos: entran en el hash de contenido, de
  modo que cambiar de parser reindexa aunque el fichero no cambie.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urlsplit

from genaipocs_core.domain import DocumentType, KnowledgeDocument
from genaipocs_core.domain.retrieval import classify_acl
from genaipocs_core.ports import (
    DocumentParserPort,
    DocumentRejectedError,
    DocumentSourcePort,
    ParseCachePort,
    ParsedDocument,
    SourceObject,
)

# Lo que el loader rellena por su cuenta: un metadato del objeto no puede sobrescribirlo.
RESERVED_METADATA = frozenset({"document_id", "doc_type", "title", "language", "source_uri"})
_DOCUMENT_ID = re.compile(r"^[\w.-]{1,200}$")
_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class ObjectReference:
    document_id: str
    doc_type: DocumentType
    extension: str


def object_reference(uri: str) -> ObjectReference:
    """`s3://b/public/faq/faq-madrid-es.pdf` → (`faq-madrid-es`, FAQ, `.pdf`).

    Solo mira los dos últimos segmentos de la ruta: vale igual para `s3://`, `gs://`, la URL de
    Blob (con o sin la cuenta de Azurite delante) y `file://`, y admite prefijos (ACL, partner).
    """
    parts = PurePosixPath(unquote(urlsplit(uri).path)).parts
    if len(parts) < 2:
        raise DocumentRejectedError(f"Ruta sin <doc_type>/<id>.<ext>: {uri}")
    folder, filename = parts[-2], PurePosixPath(parts[-1])
    try:
        doc_type = DocumentType(folder)
    except ValueError as exc:
        raise DocumentRejectedError(f"Tipo de documento desconocido '{folder}' en {uri}") from exc
    if not filename.suffix or not _DOCUMENT_ID.fullmatch(filename.stem):
        raise DocumentRejectedError(f"Nombre de fichero inválido en {uri}")
    return ObjectReference(filename.stem, doc_type, filename.suffix.lower())


def encode_metadata(values: Mapping[str, str]) -> dict[str, str]:
    """Para publicar: ASCII seguro en S3, Blob y Cloud Storage (`Guía` → `Gu%C3%ADa`)."""
    return {key: quote(value, safe=" -_.,:;/()") for key, value in values.items()}


def decode_metadata(values: Mapping[str, str]) -> dict[str, str]:
    # S3 devuelve las claves en minúsculas: se normalizan todas para las tres nubes.
    return {key.lower(): unquote(value) for key, value in values.items()}


def first_heading(markdown: str) -> str | None:
    match = _HEADING.search(markdown)
    return match.group(1) if match else None


class CachingDocumentParser:
    """Decorador: antes de pagar un parser gestionado, mira si ese mismo fichero ya se parseó.

    La clave es el contenido (sha256), no la ruta: un PDF renombrado o subido a otro bucket
    tampoco se vuelve a pagar. Solo se guarda lo que salió bien (un fallo se reintenta).
    """

    def __init__(self, parser: DocumentParserPort, cache: ParseCachePort) -> None:
        self._parser = parser
        self._cache = cache
        self.hits = 0

    @property
    def name(self) -> str:
        return self._parser.name

    async def parse(self, source: SourceObject) -> ParsedDocument:
        digest = hashlib.sha256(source.data).hexdigest()
        cached = await self._cache.get(self._parser.name, digest)
        if cached is not None:
            self.hits += 1
            return cached
        parsed = await self._parser.parse(source)
        await self._cache.put(digest, parsed)
        return parsed


class DocumentLoader:
    """Descarga con el origen, convierte con el parser y aplica las convenciones de arriba."""

    def __init__(self, source: DocumentSourcePort, parser: DocumentParserPort) -> None:
        self._source = source
        self._parser = parser

    async def load(self, uri: str) -> KnowledgeDocument:
        reference = object_reference(uri)
        if not self._source.accepts(uri):
            raise DocumentRejectedError(f"Origen no permitido: {uri}")
        source = await self._source.fetch(uri)
        metadata = decode_metadata(source.metadata)
        language = metadata.get("language", "")
        if not 2 <= len(language) <= 5:
            raise DocumentRejectedError(f"Falta el metadato 'language' (o no es válido) en {uri}")
        parsed = await self._parser.parse(source)
        if not parsed.markdown.strip():
            raise DocumentRejectedError(f"El parser '{parsed.parser}' no extrajo texto de {uri}")
        title = metadata.get("title") or first_heading(parsed.markdown) or reference.document_id
        extra = {k: v for k, v in metadata.items() if k not in RESERVED_METADATA}
        extra.setdefault("acl", classify_acl(reference.doc_type.value))
        return KnowledgeDocument(
            id=reference.document_id,
            title=title,
            doc_type=reference.doc_type,
            language=language,
            content=parsed.markdown,
            metadata={**extra, "source_uri": uri, "parser": parsed.parser},
        )
