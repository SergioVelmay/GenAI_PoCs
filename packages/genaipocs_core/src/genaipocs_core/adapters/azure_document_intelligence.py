"""Parser gestionado de Azure (3.P2): Document Intelligence `prebuilt-layout` con salida Markdown.

Equivalencias: Bedrock Data Automation (`adapters/bedrock_data_automation.py`) y Layout Parser de
Document AI (`adapters/gcp_layout_parser.py`). API v4.0 (`2024-11-30`, GA), en `swedencentral`
como el resto del módulo de Azure (cuenta `FormRecognizer` de `infra/terraform/azure`, 3.P3).
Content Understanding (`prebuilt-documentSearch`) haría lo mismo, pero no tiene nivel gratuito y
Document Intelligence F0 da 500 páginas al mes (las dos primeras de cada documento).

Document Intelligence devuelve las tablas en **HTML** dentro del Markdown y marca páginas con
comentarios: `normalize_markdown` lo deja igual que los otros dos parsers. Coste: ~10 $ por
1.000 páginas (layout); sin coste fijo.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self

from genaipocs_core.adapters.document_parsers import normalize_markdown
from genaipocs_core.ports import DocumentRejectedError, ParsedDocument, SourceObject

if TYPE_CHECKING:
    from genaipocs_core.config import DocumentsSettings

# 400 = el servicio no puede leer el fichero (formato, contraseña, corrupto): reintentar no
# lo arregla. 429 y 5xx sí son transitorios y se dejan subir (la cola reintenta).
_PERMANENT_STATUS = frozenset({400, 413, 415})


class DocumentIntelligenceParser:
    name = "azure-di-layout"

    def __init__(self, client: Any, *, model_id: str = "prebuilt-layout") -> None:
        self._client = client
        self._model_id = model_id

    @classmethod
    def from_settings(cls, settings: DocumentsSettings) -> Self:
        from azure.ai.documentintelligence.aio import DocumentIntelligenceClient
        from azure.identity.aio import DefaultAzureCredential

        if not settings.azure_endpoint:
            raise ValueError("Falta DOCUMENTS__AZURE_ENDPOINT (salida de Terraform).")
        client = DocumentIntelligenceClient(settings.azure_endpoint, DefaultAzureCredential())
        return cls(client, model_id=settings.azure_model)

    async def parse(self, source: SourceObject) -> ParsedDocument:
        from azure.ai.documentintelligence.models import (
            AnalyzeDocumentRequest,
            DocumentContentFormat,
        )
        from azure.core.exceptions import HttpResponseError

        try:
            poller = await self._client.begin_analyze_document(
                self._model_id,
                AnalyzeDocumentRequest(bytes_source=source.data),
                output_content_format=DocumentContentFormat.MARKDOWN,
            )
            result = await poller.result()
        except HttpResponseError as exc:
            if exc.status_code in _PERMANENT_STATUS:
                raise DocumentRejectedError(f"Document Intelligence: {exc.message}") from exc
            raise
        return ParsedDocument(
            normalize_markdown(result.content or ""),
            self.name,
            pages=len(result.pages or []),
            tables=len(result.tables or []),
        )

    async def close(self) -> None:
        await self._client.close()
