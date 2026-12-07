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
from indexer.events import UnknownEventError, is_storage_event, storage_event_command
from indexer.messages import IndexingCommand

logger = logging.getLogger(__name__)


class DocumentLoading(Protocol):
    async def load(self, uri: str) -> KnowledgeDocument: ...


class IndexingHandler:
    def __init__(self, indexer: KnowledgeIndexer, loader: DocumentLoading | None = None) -> None:
        self._indexer = indexer
        self._loader = loader

    async def __call__(self, message: Message) -> None:
        command = self._command(message)
        if command is None:
            return

        result: IndexingResult
        if command.document is not None:
            result = await self._indexer.index(command.document.to_domain())
        elif command.source_uri is not None:
            document = await self._load(command.source_uri)
            if document is not None:
                result = await self._indexer.index(document)
            elif command.action == "sync":
                # El objeto ya no está: el índice tiene que reflejarlo (borrado o sobrescritura
                # que aún no ha llegado). Si nunca se indexó, `remove` devuelve NOT_FOUND.
                result = await self._indexer.remove(command.document_id)
            else:
                # Upsert explícito de algo borrado después: su propio delete lo retirará.
                logger.info("omitido %s: el objeto ya no existe", command.source_uri)
                return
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

    @staticmethod
    def _command(message: Message) -> IndexingCommand | None:
        """El comando del mensaje: uno propio o el `sync` de un aviso de almacenamiento (3.P4)."""
        try:
            if not is_storage_event(message.payload):
                return IndexingCommand.model_validate(message.payload)
            command = storage_event_command(message.payload)
        except (ValidationError, UnknownEventError, DocumentRejectedError) as exc:
            raise PermanentMessageError(str(exc)) from exc
        if command is None:
            logger.info("ignorado: el aviso %s no es de un documento", message.id)
        return command

    async def _load(self, uri: str) -> KnowledgeDocument | None:
        """El documento, o `None` si el objeto ya no existe (no es un fallo ni un veneno)."""
        if self._loader is None:
            raise PermanentMessageError("Este worker no tiene origen de documentos (claim-check).")
        try:
            return await self._loader.load(uri)
        except DocumentRejectedError as exc:
            raise PermanentMessageError(str(exc)) from exc
        except DocumentNotFoundError:
            return None
