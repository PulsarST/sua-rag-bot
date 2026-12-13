"""Пайплайн ответа на вопрос: эмбеддинг → поиск → реранк → генерация."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from openai import AsyncOpenAI

from ..config import Settings
from ..openai_client import create_openai_client
from .embeddings import Embedder
from .reranker import Candidate, LLMReranker
from .store import VectorStore

logger = logging.getLogger(__name__)

NO_ANSWER = (
    "К сожалению, в загруженных документах не нашлось информации по этому вопросу. "
    "Попробуйте переформулировать запрос или уточнить тему."
)

_SYSTEM_PROMPT = (
    "Ты — ИИ-ассистент для студентов. Отвечай на вопрос, опираясь ТОЛЬКО на "
    "предоставленные фрагменты документов. Если во фрагментах нет ответа, "
    "честно скажи, что информация не найдена, и не придумывай факты. "
    "Не добавляй ссылки на источники в текст — они будут добавлены отдельно. "
    "Отвечай на языке вопроса, кратко и по делу."
)


@dataclass(frozen=True, slots=True)
class Source:
    """Источник, на который опирался ответ."""

    file: str
    page: int


@dataclass(frozen=True, slots=True)
class Answer:
    text: str
    sources: tuple[Source, ...]

    def format_text(self) -> str:
        if not self.sources:
            return self.text
        sources = "\n".join(
            f"• {source.file}, стр. {source.page}" for source in self.sources
        )
        return f"{self.text}\n\n📚 Источники:\n{sources}"


class RAGPipeline:
    """Связывает поиск по Qdrant, реранкер и генерацию ответа."""

    def __init__(
        self,
        settings: Settings,
        embedder: Embedder,
        store: VectorStore,
        reranker: LLMReranker,
    ) -> None:
        self._settings = settings
        self._embedder = embedder
        self._store = store
        self._reranker = reranker
        self._client: AsyncOpenAI = create_openai_client(settings, max_retries=2)

    async def ask(self, question: str) -> Answer:
        vector = await self._embedder.embed_query(question)
        hits = await self._store.search(vector, self._settings.retrieve_top_k)

        candidates: list[Candidate] = []
        for hit in hits:
            payload = hit.payload or {}
            text = str(payload.get("text") or "").strip()
            if not text:
                continue
            candidates.append(
                Candidate(
                    text=text,
                    source=str(payload.get("source") or "неизвестный документ"),
                    page=int(payload.get("page") or 0),
                )
            )

        if not candidates:
            return Answer(text=NO_ANSWER, sources=())

        ranked = await self._reranker.rerank(question, candidates)

        if ranked is None:
            # Реранкер упал — показываем лучшие результаты векторного поиска.
            selected = candidates[: self._settings.rerank_top_k]
        else:
            if not ranked or ranked[0].score < self._settings.rerank_min_score:
                return Answer(text=NO_ANSWER, sources=())
            selected = [
                item.candidate for item in ranked[: self._settings.rerank_top_k]
            ]

        text = await self._generate(question, selected)
        return Answer(text=text, sources=_unique_sources(selected))

    async def _generate(self, question: str, candidates: list[Candidate]) -> str:
        context_parts = [
            f"[{index}] Файл: {candidate.source}, страница {candidate.page}\n{candidate.text}"
            for index, candidate in enumerate(candidates, start=1)
        ]
        user_prompt = (
            f"Вопрос студента:\n{question}\n\n"
            "Найденные фрагменты документов:\n" + "\n\n".join(context_parts)
        )

        response = await self._client.chat.completions.create(
            model=self._settings.chat_model,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
        )
        text = (response.choices[0].message.content or "").strip()
        return text or NO_ANSWER

    async def close(self) -> None:
        await self._client.close()


def _unique_sources(candidates: list[Candidate]) -> tuple[Source, ...]:
    seen: set[tuple[str, int]] = set()
    sources: list[Source] = []
    for candidate in candidates:
        key = (candidate.source, candidate.page)
        if key in seen:
            continue
        seen.add(key)
        sources.append(Source(file=candidate.source, page=candidate.page))
    return tuple(sources)
