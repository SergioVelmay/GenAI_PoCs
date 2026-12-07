"""Parser gestionado de AWS (3.P2): Bedrock Data Automation, salida estándar en Markdown.

Equivalencias: Document Intelligence (`adapters/azure_document_intelligence.py`) y Layout Parser
de Document AI (`adapters/gcp_layout_parser.py`). Se usa la API **síncrona**
`InvokeDataAutomation`: el fichero viaja en la petición y el JSON vuelve en la respuesta
(`outputSegments[].standardOutput`), sin bucket intermedio. No admite DOCX ni documentos
grandes: para eso está `InvokeDataAutomationAsync` (S3 → S3), que queda para cuando haga falta.

El proyecto (`bda_project_arn`, Terraform 3.P3) fija la salida: granularidad DOCUMENT y ELEMENT,
texto en MARKDOWN y sin campos generativos (cobran aparte). En la UE se invoca con el perfil
`eu.data-automation-v1` (CRIS dentro de la UE). Textract (`AnalyzeDocument` con LAYOUT y TABLES)
es la alternativa de bajo nivel: devuelve bloques y el Markdown habría que montarlo a mano.
Coste: 0,010 $ por página (salida estándar).
"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any, Self

from genaipocs_core.adapters.document_parsers import normalize_markdown
from genaipocs_core.ports import DocumentRejectedError, ParsedDocument, SourceObject

if TYPE_CHECKING:
    from genaipocs_core.config import DocumentsSettings


def parse_standard_output(segments: list[dict[str, Any]]) -> tuple[str, int, int]:
    """(Markdown, páginas, tablas) de los segmentos de la salida estándar (uno por documento
    lógico; con la API síncrona, siempre uno)."""
    parts: list[str] = []
    pages = tables = 0
    for segment in segments:
        raw = segment.get("standardOutput")
        if not raw:
            continue
        output = json.loads(raw)
        document = output.get("document", {})
        markdown = document.get("representation", {}).get("markdown", "")
        parts.append(markdown)
        metadata = output.get("metadata", {})
        pages += int(metadata.get("number_of_pages") or len(output.get("pages", [])))
        tables += int(document.get("statistics", {}).get("table_count", 0))
    return "\n\n".join(p for p in parts if p), pages, tables


class BedrockDataAutomationParser:
    name = "aws-bda"

    def __init__(self, client: Any, *, project_arn: str, profile_arn: str) -> None:
        self._client = client
        self._project_arn = project_arn
        self._profile_arn = profile_arn

    @classmethod
    def from_settings(cls, settings: DocumentsSettings) -> Self:
        import boto3

        if not (settings.bda_project_arn and settings.bda_profile_arn):
            raise ValueError(
                "Faltan DOCUMENTS__BDA_PROJECT_ARN y DOCUMENTS__BDA_PROFILE_ARN (Terraform)."
            )
        session = boto3.Session(
            profile_name=settings.aws_profile or None, region_name=settings.aws_region
        )
        return cls(
            session.client("bedrock-data-automation-runtime"),
            project_arn=settings.bda_project_arn,
            profile_arn=settings.bda_profile_arn,
        )

    async def parse(self, source: SourceObject) -> ParsedDocument:
        from botocore.exceptions import ClientError

        try:
            response = await asyncio.to_thread(
                self._client.invoke_data_automation,
                inputConfiguration={"bytes": source.data},
                dataAutomationConfiguration={
                    "dataAutomationProjectArn": self._project_arn,
                    "stage": "LIVE",
                },
                dataAutomationProfileArn=self._profile_arn,
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ValidationException":
                raise DocumentRejectedError(f"Bedrock Data Automation: {exc}") from exc
            raise
        markdown, pages, tables = parse_standard_output(response.get("outputSegments", []))
        return ParsedDocument(normalize_markdown(markdown), self.name, pages=pages, tables=tables)
