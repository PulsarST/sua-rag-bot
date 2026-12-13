"""Общая инициализация RAG-зависимостей для всех транспортов."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .config import Settings
from .rag.embeddings import Embedder
from .rag.pipeline import RAGPipeline
from .rag.reranker import LLMReranker
from .rag.store import VectorStore

logger = logging.getLogger(__name__)


def setup_logging() -> None:
    """Единый формат логов и подавление шумных HTTP-клиентов."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)


@dataclass(slots=True)
class RAGRuntime:
    """Владелец общих ресурсов: Qdrant, OpenAI-клиенты и пайплайн."""

    settings: Settings
    store: VectorStore
    embedder: Embedder
    reranker: LLMReranker
    pipeline: RAGPipeline

    @classmethod
    async def create(cls, settings: Settings) -> RAGRuntime:
        store = VectorStore(settings)
        try:
            await store.wait_until_ready()
            await store.ensure_collection()
        except Exception:
            await store.close()
            raise

        embedder = Embedder(settings)
        reranker = LLMReranker(settings)
        pipeline = RAGPipeline(settings, embedder, store, reranker)
        return cls(
            settings=settings,
            store=store,
            embedder=embedder,
            reranker=reranker,
            pipeline=pipeline,
        )

    async def close(self) -> None:
        await self.pipeline.close()
        await self.reranker.close()
        await self.embedder.close()
        await self.store.close()
