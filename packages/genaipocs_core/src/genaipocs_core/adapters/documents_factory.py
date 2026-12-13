"""Compone el `DocumentLoader` del *claim-check* (pasada 3.P) según `DOCUMENTS__*`.

Los parsers gestionados (3.P2) cobran por página: van envueltos en `CachingDocumentParser` con
la caché de PostgreSQL (`DOCUMENTS__PARSE_CACHE`). El parser local es gratis y no la usa.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from genaipocs_core.adapters.document_parsers import LocalDocumentParser, PlainTextFirst
from genaipocs_core.adapters.document_sources import build_document_source
from genaipocs_core.application.ingestion.documents import CachingDocumentParser, DocumentLoader
from genaipocs_core.config import Settings
from genaipocs_core.ports import DocumentParserPort


def build_document_parser(settings: Settings) -> DocumentParserPort:
    documents = settings.documents
    match documents.parser:
        case "local":
            return LocalDocumentParser()
        case "azure":
            from genaipocs_core.adapters.azure_document_intelligence import (
                DocumentIntelligenceParser,
            )

            return DocumentIntelligenceParser.from_settings(documents)
        case "aws":
            from genaipocs_core.adapters.bedrock_data_automation import (
                BedrockDataAutomationParser,
            )

            return BedrockDataAutomationParser.from_settings(documents)
        case "gcp":
            from genaipocs_core.adapters.gcp_layout_parser import LayoutParser

            return LayoutParser.from_settings(documents, settings.gcp)


@asynccontextmanager
async def open_document_loader(settings: Settings) -> AsyncIterator[DocumentLoader]:
    async with AsyncExitStack() as stack:
        source = build_document_source(settings.documents, settings.gcp)
        stack.push_async_callback(source.close)
        parser = build_document_parser(settings)
        close = getattr(parser, "close", None)
        if close is not None:
            stack.push_async_callback(close)
        if settings.documents.parser != "local" and settings.documents.parse_cache:
            from genaipocs_core.adapters.postgres import (
                PostgresParseCache,
                create_engine,
                create_session_factory,
            )

            engine = create_engine(settings.postgres, application_name="indexer-parse-cache")
            stack.push_async_callback(engine.dispose)
            parser = CachingDocumentParser(
                parser, PostgresParseCache(create_session_factory(engine))
            )
        if settings.documents.parser != "local":
            parser = PlainTextFirst(parser)  # el Markdown no se paga ni se rechaza (14 A.3)
        yield DocumentLoader(source, parser)
