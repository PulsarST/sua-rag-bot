"""Обработка текстовых сообщений из sudosym."""

from __future__ import annotations

import re

from ..config import Settings
from ..rag.pipeline import RAGPipeline

_COMMAND_RE = re.compile(
    r"^/(?P<command>ask|start|help)(?:@\S+)?(?:\s+(?P<args>.*))?$",
    re.IGNORECASE | re.DOTALL,
)

_WELCOME = (
    "Привет! Я ИИ-ассистент по учебным материалам.\n\n"
    "Задайте вопрос по документам:\n"
    "/ask <вопрос> — найти ответ в базе знаний\n"
    "/help — помощь\n\n"
    "Отвечаю только по загруженным документам и показываю источники."
)

_HELP = (
    "Как пользоваться ботом:\n\n"
    "1. Отправьте /ask и вопрос одной строкой.\n"
    "2. Бот найдёт подходящие фрагменты в загруженных PDF.\n"
    "3. В ответе будет объяснение и список источников (файл и страница).\n\n"
    "Если ответ не найден, попробуйте переформулировать вопрос или "
    "использовать ключевые термины из учебного материала."
)

_USAGE = "Использование: /ask ваш вопрос\nНапример: /ask что такое производная?"


async def handle_message(
    content: str,
    pipeline: RAGPipeline,
    settings: Settings,
) -> str | None:
    """Возвращает текст ответа или None, если сообщение нужно игнорировать."""
    match = _COMMAND_RE.match(content.strip())
    if match is None:
        return None

    command = match.group("command").lower()
    args = (match.group("args") or "").strip()

    if command == "start":
        return _WELCOME
    if command == "help":
        return _HELP
    if not args:
        return _USAGE

    if len(args) > settings.max_question_len:
        return (
            f"Вопрос слишком длинный: {len(args)} символов, "
            f"максимум — {settings.max_question_len}."
        )

    answer = await pipeline.ask(args)
    return answer.format_text()
