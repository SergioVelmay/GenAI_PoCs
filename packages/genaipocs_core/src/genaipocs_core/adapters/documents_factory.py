"""Compone el `DocumentLoader` del *claim-check* (pasada 3.P) según `DOCUMENTS__*`."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from genaipocs_core.adapters.document_parsers import LocalDocumentParser
from genaipocs_core.adapters.document_sources import build_document_source
from genaipocs_core.application.ingestion.documents import DocumentLoader
from genaipocs_core.config import Settings
from genaipocs_core.ports import DocumentParserPort


def build_document_parser(settings: Settings) -> DocumentParserPort:
    match settings.documents.parser:
        case "local":
            return LocalDocumentParser()


@asynccontextmanager
async def open_document_loader(settings: Settings) -> AsyncIterator[DocumentLoader]:
    source = build_document_source(settings.documents, settings.gcp)
    try:
        yield DocumentLoader(source, build_document_parser(settings))
    finally:
        await source.close()
