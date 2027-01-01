"""Tool de conocimiento (RAG): el agente consulta políticas, FAQ y guías con citas.

La ACL no es un argumento del modelo: el canal de cliente siempre busca con el ámbito público.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from genaipocs_core.application.retrieval import (
    RetrievalRequest,
    RetrievalService,
    prefer_language,
)
from genaipocs_core.application.tools.registry import Tool, ToolContext
from genaipocs_core.domain.retrieval import AccessScope
from genaipocs_core.ports.retrieval import RetrievalStrategy
from genaipocs_core.ports.vector_store import MetadataValue

CUSTOMER_SCOPE = AccessScope(("public",))
LANGUAGE_CANDIDATES = 20


class SearchKnowledgeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=3, max_length=300, description="Pregunta autocontenida.")
    language: Literal["es", "en"] | None = Field(
        default=None,
        description="Idioma del cliente: se prefiere, pero también salen documentos en otro.",
    )
    city: str | None = Field(
        default=None, max_length=60, description="Ciudad en inglés si la pregunta es local."
    )
    doc_type: Literal["policy", "faq", "venue_guide", "event_sheet"] | None = Field(
        default=None, description="policy = reembolsos por categoría; faq = dudas por ciudad."
    )


class KnowledgeHit(BaseModel):
    source_id: str
    document_id: str
    title: str
    text: str


def build_knowledge_tools(
    service: RetrievalService,
    *,
    top_k: int = 3,
    max_chars: int = 500,
    strategy: RetrievalStrategy = "hybrid",
) -> list[Tool[SearchKnowledgeArgs]]:
    """`strategy` la fija quien compone el agente (`RetrievalSettings.agent_strategy`), no el
    modelo: Firestore y S3 Vectors solo tienen búsqueda vectorial y rechazan la híbrida."""

    async def search_knowledge(args: SearchKnowledgeArgs, _: ToolContext) -> list[KnowledgeHit]:
        filters: dict[str, MetadataValue] = {
            key: value
            for key, value in (
                ("city", args.city),
                ("doc_type", args.doc_type),
            )
            if value is not None
        }
        # Con idioma, se piden más candidatos: las traducciones ocupan puestos y luego se quitan.
        request = RetrievalRequest(
            args.query,
            strategy=strategy,
            top_k=top_k if args.language is None else max(top_k, LANGUAGE_CANDIDATES),
            filters=filters,
            scope=CUSTOMER_SCOPE,
        )
        response = await service.retrieve(request)
        results = response.results
        if args.language is not None:
            results = prefer_language(results, args.language, top_k=top_k)
        return [
            KnowledgeHit(
                source_id=r.record.id,
                document_id=str(r.record.metadata.get("document_id", r.record.id)),
                title=str(r.record.metadata.get("title", "")),
                text=r.record.text[:max_chars],
            )
            for r in results
            # Defensa en profundidad: el servicio ya filtra, la tool lo vuelve a comprobar.
            if CUSTOMER_SCOPE.permits(r.record.metadata)
        ]

    return [
        Tool(
            "search_knowledge",
            "Busca en la base de conocimiento de Genaipocs (políticas de reembolso por categoría, "
            "FAQ por ciudad, guías de recintos, fichas de eventos). Cita el source_id de lo que "
            "uses. Si no hay resultados relevantes, dilo: no inventes.",
            SearchKnowledgeArgs,
            search_knowledge,
        )
    ]
