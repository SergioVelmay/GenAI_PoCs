"""Embeddings de Azure OpenAI (text-embedding-3-small).

A 1024 dimensiones, como Titan (`bedrock_embeddings.py`) y Gemini (`gemini_embeddings.py`): la misma
tabla/índice sirve para las tres nubes. Cada nube, en su módulo: este importa `openai`, que solo
lleva la imagen de Azure.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Self

import openai
from openai import AsyncOpenAI

from genaipocs_core.adapters.azure_openai import create_client, to_llm_error
from genaipocs_core.config import AzureOpenAISettings

DIMENSIONS = 1024


class AzureOpenAIEmbedding:
    # Límite de la API por petición: 2048 entradas.
    MAX_BATCH = 2048

    def __init__(self, client: AsyncOpenAI, deployment: str, dimensions: int = DIMENSIONS) -> None:
        self._client = client
        self._deployment = deployment
        self._dimensions = dimensions

    @classmethod
    def from_settings(cls, settings: AzureOpenAISettings, dimensions: int = DIMENSIONS) -> Self:
        return cls(create_client(settings), settings.embedding_deployment, dimensions)

    @property
    def dimensions(self) -> int:
        return self._dimensions

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.MAX_BATCH):
            try:
                response = await self._client.embeddings.create(
                    model=self._deployment,
                    input=list(texts[start : start + self.MAX_BATCH]),
                    # text-embedding-3-* admite recortar dimensiones (Matryoshka).
                    dimensions=self._dimensions,
                )
            except openai.OpenAIError as exc:
                raise to_llm_error(exc) from exc
            vectors.extend(item.embedding for item in sorted(response.data, key=lambda d: d.index))
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        return (await self.embed_texts([text]))[0]
