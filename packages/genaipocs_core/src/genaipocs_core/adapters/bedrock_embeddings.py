"""Embeddings de Amazon Bedrock (Titan Text v2), a 1024 dimensiones y normalizados.

En un módulo propio y sin `openai`: la variante `aws-` de las imágenes no lo lleva, y el edge y el
retrieval no arrancaban con `RETRIEVAL__EMBEDDINGS=bedrock` (13.7).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import TYPE_CHECKING, Self

from genaipocs_core.config import BedrockSettings

if TYPE_CHECKING:
    from mypy_boto3_bedrock_runtime import BedrockRuntimeClient

DIMENSIONS = 1024


class BedrockTitanEmbedding:
    """Titan v2 no admite lotes en InvokeModel: una llamada por texto, en paralelo acotado."""

    def __init__(
        self,
        client: BedrockRuntimeClient,
        model_id: str,
        dimensions: int = DIMENSIONS,
        *,
        concurrency: int = 8,
    ) -> None:
        self._client = client
        self._model_id = model_id
        self._dimensions = dimensions
        self._semaphore = asyncio.Semaphore(concurrency)

    @classmethod
    def from_settings(cls, settings: BedrockSettings, dimensions: int = DIMENSIONS) -> Self:
        import boto3

        session = boto3.Session(profile_name=settings.profile or None, region_name=settings.region)
        return cls(session.client("bedrock-runtime"), settings.embedding_model_id, dimensions)

    @property
    def dimensions(self) -> int:
        return self._dimensions

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return list(await asyncio.gather(*(self._embed(text) for text in texts)))

    async def embed_query(self, text: str) -> list[float]:
        return await self._embed(text)

    async def _embed(self, text: str) -> list[float]:
        body = json.dumps({"inputText": text, "dimensions": self._dimensions, "normalize": True})
        async with self._semaphore:
            response = await asyncio.to_thread(
                self._client.invoke_model,
                modelId=self._model_id,
                body=body,
                contentType="application/json",
                accept="application/json",
            )
        payload = json.loads(response["body"].read())
        return [float(v) for v in payload["embedding"]]
