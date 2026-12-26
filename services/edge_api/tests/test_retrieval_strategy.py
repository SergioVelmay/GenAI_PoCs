"""Estrategia de búsqueda del asistente (`EDGE__RETRIEVAL_STRATEGY`, 15.4).

Firestore Standard solo hace vector: con la estrategia por defecto (hybrid), cada pregunta al
edge daba 503 en Cloud Run.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Sequence
from typing import Any

import pytest
from pydantic import ValidationError

from edge_api.assistant import RagAssistant, final_answer
from edge_api.settings import EdgeSettings
from genaipocs_core.adapters.local_retrieval import LocalRetrieval
from genaipocs_core.adapters.memory import HashingEmbedding
from genaipocs_core.application.answer_stream import StreamingAnswerer
from genaipocs_core.application.retrieval import (
    RetrievalRequest,
    RetrievalResponse,
    RetrievalService,
)
from genaipocs_core.domain.admission import Caller, ClientPlan
from genaipocs_core.ports import ChatMessage, LLMResponse, LLMStreamEvent, TextDelta, VectorRecord

ANA = Caller("user:ana", ClientPlan.PUBLIC)
QUESTION = "¿Cuándo abren las puertas en Barcelona?"


class SpyService(RetrievalService):
    """Apunta la estrategia de cada búsqueda."""

    strategies: list[str]

    async def retrieve(self, request: RetrievalRequest) -> RetrievalResponse:
        self.strategies.append(request.strategy)
        return await super().retrieve(request)


class EchoLLM:
    async def complete(self, messages: Sequence[ChatMessage], **_: Any) -> LLMResponse:
        raise AssertionError("El modo generativo usa stream.")

    async def stream(
        self, messages: Sequence[ChatMessage], **_: Any
    ) -> AsyncGenerator[LLMStreamEvent, None]:
        yield TextDelta("Abren 15 minutos antes [1].")


async def _service() -> SpyService:
    embeddings = HashingEmbedding(64)
    text = "Las puertas abren 15 minutos antes del inicio en Barcelona."
    [vector] = await embeddings.embed_texts([text])
    record = VectorRecord(
        "faq-barcelona-es::chunk-0",
        text,
        vector,
        {"document_id": "faq-barcelona-es", "title": "FAQ", "acl": "public", "language": "es"},
    )
    service = SpyService(LocalRetrieval([record], embeddings=embeddings))
    service.strategies = []
    return service


def test_default_strategy_is_still_hybrid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EDGE__RETRIEVAL_STRATEGY", raising=False)
    assert EdgeSettings(_env_file=None).retrieval_strategy == "hybrid"


async def test_default_assistant_searches_hybrid() -> None:
    service = await _service()
    await RagAssistant(service).answer(QUESTION, ANA)
    assert service.strategies == ["hybrid"]


async def test_vector_reaches_the_extractive_request() -> None:
    service = await _service()
    answer = await RagAssistant(service, strategy="vector").answer(QUESTION, ANA)
    assert service.strategies == ["vector"]
    assert answer.citations


async def test_vector_reaches_the_streamed_request() -> None:
    service = await _service()
    assistant = RagAssistant(
        service,
        mode="generative",
        answerer=StreamingAnswerer(service, EchoLLM()),
        strategy="vector",
    )
    await final_answer(assistant.stream(QUESTION, ANA))
    assert service.strategies == ["vector"]


def test_settings_read_the_strategy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EDGE__RETRIEVAL_STRATEGY", "vector")
    assert EdgeSettings(_env_file=None).retrieval_strategy == "vector"


def test_unknown_strategy_does_not_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EDGE__RETRIEVAL_STRATEGY", "semantica-magica")
    with pytest.raises(ValidationError):
        EdgeSettings(_env_file=None)
