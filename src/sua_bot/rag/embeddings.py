"""Обёртка над эмбеддингами OpenAI."""

from __future__ import annotations

from collections.abc import Sequence

from openai import AsyncOpenAI

from ..config import Settings
from ..openai_client import create_openai_client

_BATCH_SIZE = 64


class Embedder:
    """Считает эмбеддинги батчами и сохраняет порядок текстов."""

    def __init__(self, settings: Settings) -> None:
        self._model = settings.embedding_model
        self._client: AsyncOpenAI = create_openai_client(settings, max_retries=3)

    async def embed_query(self, text: str) -> list[float]:
        vectors = await self.embed_documents([text])
        if not vectors:
            raise RuntimeError("OpenAI не вернул эмбеддинг для запроса")
        return vectors[0]

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _BATCH_SIZE):
            batch = list(texts[start : start + _BATCH_SIZE])
            response = await self._client.embeddings.create(
                model=self._model,
                input=batch,
            )
            ordered = sorted(response.data, key=lambda item: item.index)
            vectors.extend(list(item.embedding) for item in ordered)
        return vectors

    async def close(self) -> None:
        await self._client.close()
