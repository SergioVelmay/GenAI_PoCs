"""Contrato de los mensajes de indexación. Se valida al entrar: lo inválido va a la DLQ."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from genaipocs_core.application.ingestion import object_reference
from genaipocs_core.domain import DocumentType, KnowledgeDocument
from genaipocs_core.ports import DocumentRejectedError


class DocumentPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1, max_length=200, pattern=r"^[\w.-]+$")
    title: str = Field(min_length=1, max_length=500)
    doc_type: DocumentType
    language: str = Field(min_length=2, max_length=5)
    # Documentos grandes no viajan en el mensaje (SQS y Service Bus Standard: 256 KB): para eso
    # está el claim-check de `IndexingCommand.source_uri` (3.P1).
    content: str = Field(max_length=100_000)
    metadata: dict[str, str] = Field(default_factory=dict)

    def to_domain(self) -> KnowledgeDocument:
        return KnowledgeDocument(
            id=self.id,
            title=self.title,
            doc_type=self.doc_type,
            language=self.language,
            content=self.content,
            metadata=dict(self.metadata),
        )


class IndexingCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # `sync` (3.P4): "mira esta ruta y deja el índice como esté el objeto" (si existe, se indexa;
    # si no, se retira). Es lo que producen los eventos de almacenamiento (`indexer/events.py`).
    action: Literal["upsert", "delete", "sync"]
    document_id: str = Field(min_length=1, max_length=200)
    document: DocumentPayload | None = None
    # Claim-check (3.P1): la ruta del objeto (`s3://`, `gs://`, URL de Blob o `file://`) en vez
    # del texto. El worker lo descarga, lo convierte a Markdown y lo indexa.
    source_uri: str | None = Field(default=None, min_length=1, max_length=2048)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.action == "delete":
            if self.document is not None or self.source_uri is not None:
                raise ValueError("Un delete no lleva documento ni ruta.")
            return self
        if self.action == "sync" and (self.document is not None or self.source_uri is None):
            raise ValueError("Un sync lleva solo la ruta (source_uri), nunca el documento.")
        if (self.document is None) == (self.source_uri is None):
            raise ValueError("Un upsert lleva el documento o su ruta (source_uri), no ambos.")
        if self.document is not None and self.document.id != self.document_id:
            raise ValueError("Un upsert debe incluir el documento con el mismo id.")
        if self.source_uri is not None:
            try:
                reference = object_reference(self.source_uri)
            except DocumentRejectedError as exc:
                raise ValueError(str(exc)) from exc
            if reference.document_id != self.document_id:
                raise ValueError("El id no coincide con el de la ruta (<doc_type>/<id>.<ext>).")
        return self

    @classmethod
    def upsert(cls, document: DocumentPayload) -> Self:
        return cls(action="upsert", document_id=document.id, document=document)

    @classmethod
    def upsert_from(cls, source_uri: str) -> Self:
        return cls(
            action="upsert",
            document_id=object_reference(source_uri).document_id,
            source_uri=source_uri,
        )

    @classmethod
    def sync_from(cls, source_uri: str) -> Self:
        return cls(
            action="sync",
            document_id=object_reference(source_uri).document_id,
            source_uri=source_uri,
        )

    @classmethod
    def delete(cls, document_id: str) -> Self:
        return cls(action="delete", document_id=document_id)
