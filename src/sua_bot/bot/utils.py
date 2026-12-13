"""Вспомогательные функции для отправки сообщений."""

from __future__ import annotations

TELEGRAM_MESSAGE_LIMIT = 4096


def split_message(text: str, limit: int = TELEGRAM_MESSAGE_LIMIT) -> list[str]:
    """Делит текст на части, не разрывая слова и по возможности строки."""
    text = text.strip()
    if not text:
        return []

    parts: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit

        part = text[:cut].rstrip()
        if part:
            parts.append(part)
        text = text[cut:].lstrip()

    if text:
        parts.append(text)

    return parts
