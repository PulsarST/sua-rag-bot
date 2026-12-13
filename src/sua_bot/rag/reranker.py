"""LLM-реранкер найденных фрагментов."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from openai import AsyncOpenAI

from ..config import Settings
from ..openai_client import create_openai_client

logger = logging.getLogger(__name__)

_MAX_CANDIDATE_CHARS = 1200

_SYSTEM_PROMPT = (
    "Ты — реранкер поисковой системы по учебным материалам. "
    "Оцени, насколько каждый фрагмент помогает ответить на вопрос пользователя. "
    "Шкала: 0 — фрагмент совсем не относится к вопросу, 10 — содержит прямой ответ. "
    'Верни строго JSON вида {"scores": [{"index": 1, "score": 7}]} '
    "с оценками для всех фрагментов, без пояснений."
)


@dataclass(frozen=True, slots=True)
class Candidate:
    """Фрагмент, найденный векторным поиском."""

    text: str
    source: str
    page: int


@dataclass(frozen=True, slots=True)
class RankedCandidate:
    """Фрагмент с оценкой релевантности от 0 до 10."""

    candidate: Candidate
    score: int


class LLMReranker:
    """Оценивает релевантность кандидатов через chat-модель."""

    def __init__(self, settings: Settings) -> None:
        self._client: AsyncOpenAI = create_openai_client(settings, max_retries=2)
        self._model = settings.chat_model

    async def rerank(
        self,
        question: str,
        candidates: list[Candidate],
    ) -> list[RankedCandidate] | None:
        """Возвращает кандидатов по убыванию релевантности.

        None означает, что реранкер не смог отработать — вызывающий код
        должен использовать исходный порядок векторного поиска.
        """
        if not candidates:
            return []

        fragments = "\n\n".join(
            f"[{index}] {candidate.text[:_MAX_CANDIDATE_CHARS]}"
            for index, candidate in enumerate(candidates, start=1)
        )
        user_prompt = f"Вопрос:\n{question}\n\nФрагменты:\n{fragments}"

        try:
            response = await self._client.chat.completions.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content or ""
            scores = self._parse_scores(content, len(candidates))
        except Exception:
            logger.exception("Реранкер недоступен, использую порядок векторного поиска")
            return None

        if not scores:
            logger.warning("Реранкер вернул пустой или невалидный ответ")
            return None

        ranked = [
            RankedCandidate(candidate=candidates[index - 1], score=score)
            for index, score in scores.items()
        ]
        ranked.sort(key=lambda item: item.score, reverse=True)
        return ranked

    @staticmethod
    def _parse_scores(content: str, candidates_count: int) -> dict[int, int]:
        start = content.find("{")
        end = content.rfind("}")
        if start == -1 or end <= start:
            return {}

        try:
            data = json.loads(content[start : end + 1])
        except (json.JSONDecodeError, TypeError):
            return {}

        raw_scores = data.get("scores") or data.get("ranking") or []
        if not isinstance(raw_scores, list):
            return {}

        result: dict[int, int] = {}
        for item in raw_scores:
            if not isinstance(item, dict):
                continue

            try:
                index = int(item["index"])
                raw_score = item.get("score", item.get("relevance"))
                score = round(float(raw_score))
            except (KeyError, TypeError, ValueError):
                continue

            if 1 <= index <= candidates_count:
                result[index] = max(0, min(10, score))

        return result

    async def close(self) -> None:
        await self._client.close()
