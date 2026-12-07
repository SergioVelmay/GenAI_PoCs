"""Handler de la cola: traduce un mensaje en una llamada al caso de uso de indexación."""

from __future__ import annotations

import logging
from typing import Protocol

from pydantic import ValidationError

from genaipocs_core.application.ingestion import IndexingResult, KnowledgeIndexer
from genaipocs_core.domain import KnowledgeDocument
from genaipocs_core.ports import (
    DocumentNotFoundError,
    DocumentRejectedError,
    Message,
    PermanentMessageError,
)
from indexer.messages import IndexingCommand

logger = logging.getLogger(__name__)


class DocumentLoading(Protocol):
    async def load(self, uri: str) -> KnowledgeDocument: ...


class IndexingHandler:
    def __init__(self, indexer: KnowledgeIndexer, loader: DocumentLoading | None = None) -> None:
        self._indexer = indexer
        self._loader = loader

    async def __call__(self, message: Message) -> None:
        try:
            command = IndexingCommand.model_validate(message.payload)
        except ValidationError as exc:
            raise PermanentMessageError(str(exc)) from exc

        result: IndexingResult
        if command.document is not None:
            result = await self._indexer.index(command.document.to_domain())
        elif command.source_uri is not None:
            document = await self._load(command.source_uri)
            if document is None:
                return
            result = await self._indexer.index(document)
        else:
            result = await self._indexer.remove(command.document_id)
        logger.info(
            "%s %s (+%d/-%d chunks, entrega %d)",
            result.outcome,
            result.document_id,
            result.chunks_upserted,
            result.chunks_deleted,
            message.delivery_count,
        )

    async def _load(self, uri: str) -> KnowledgeDocument | None:
        if self._loader is None:
            raise PermanentMessageError("Este worker no tiene origen de documentos (claim-check).")
        try:
            return await self._loader.load(uri)
        except DocumentRejectedError as exc:
            raise PermanentMessageError(str(exc)) from exc
        except DocumentNotFoundError:
            # Borrado después de publicarse el alta: su propio evento de borrado lo retirará. No
            # es un fallo (reintentar no lo hará aparecer) ni un veneno (no va a la DLQ).
            logger.info("omitido %s: el objeto ya no existe", uri)
            return None
