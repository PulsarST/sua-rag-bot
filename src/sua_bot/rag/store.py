"""Работа с коллекцией Qdrant."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence

from qdrant_client import AsyncQdrantClient, models

from ..config import Settings

logger = logging.getLogger(__name__)

_UPSERT_BATCH_SIZE = 100


class VectorStore:
    """Асинхронный клиент Qdrant с инициализацией коллекции."""

    def __init__(self, settings: Settings) -> None:
        self._collection = settings.qdrant_collection
        self._embedding_dim = settings.embedding_dim
        self._client = AsyncQdrantClient(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key,
            timeout=settings.request_timeout,
        )

    async def wait_until_ready(self, attempts: int = 30, delay: float = 2.0) -> None:
        """Ждёт, пока Qdrant поднимется (полезно при старте в compose)."""
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                await self._client.get_collections()
                logger.info("Qdrant доступен (%s)", attempt)
                return
            except Exception as exc:  # noqa: BLE001 — сеть может быть ещё недоступна
                last_error = exc
                logger.info(
                    "Qdrant пока недоступен (попытка %d/%d), повтор через %.0f с",
                    attempt,
                    attempts,
                    delay,
                )
                await asyncio.sleep(delay)

        raise RuntimeError(f"Не удалось подключиться к Qdrant: {last_error}") from last_error

    async def ensure_collection(self, *, recreate: bool = False) -> None:
        exists = await self._client.collection_exists(self._collection)

        if exists and recreate:
            logger.warning("Удаляю коллекцию %s", self._collection)
            await self._client.delete_collection(self._collection)
            exists = False

        if not exists:
            try:
                await self._client.create_collection(
                    collection_name=self._collection,
                    vectors_config=models.VectorParams(
                        size=self._embedding_dim,
                        distance=models.Distance.COSINE,
                    ),
                )
                logger.info(
                    "Создана коллекция %s (размерность %d)",
                    self._collection,
                    self._embedding_dim,
                )
                return
            except Exception:
                # Telegram и sudosym могут стартовать одновременно и гоняться
                # за создание одной и той же коллекции.
                if not await self._client.collection_exists(self._collection):
                    raise
                logger.info(
                    "Коллекция %s уже создана другим процессом", self._collection
                )

        info = await self._client.get_collection(self._collection)
        vectors = info.config.params.vectors
        size = getattr(vectors, "size", None)
        if size is not None and size != self._embedding_dim:
            raise RuntimeError(
                f"Размерность коллекции {self._collection} ({size}) не совпадает "
                f"с EMBEDDING_DIM ({self._embedding_dim}). "
                "Перезапустите загрузку документов с флагом --recreate."
            )

    async def delete_by_source(self, source: str) -> None:
        """Удаляет старые чанки файла перед повторной загрузкой."""
        await self._client.delete(
            collection_name=self._collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="source",
                            match=models.MatchValue(value=source),
                        )
                    ]
                )
            ),
            wait=True,
        )

    async def upsert(self, points: Sequence[models.PointStruct]) -> None:
        for start in range(0, len(points), _UPSERT_BATCH_SIZE):
            batch = list(points[start : start + _UPSERT_BATCH_SIZE])
            await self._client.upsert(
                collection_name=self._collection,
                points=batch,
                wait=True,
            )

    async def search(
        self,
        vector: Sequence[float],
        limit: int,
    ) -> list[models.ScoredPoint]:
        response = await self._client.query_points(
            collection_name=self._collection,
            query=list(vector),
            limit=limit,
            with_payload=True,
            with_vectors=False,
        )
        return list(response.points)

    async def close(self) -> None:
        await self._client.close()
