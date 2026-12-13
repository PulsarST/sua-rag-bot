"""Единая фабрика клиента OpenAI."""

from __future__ import annotations

from typing import Any

from openai import AsyncOpenAI

from .config import Settings

_DEFAULT_BASE_URL = "https://api.openai.com/v1"


def create_openai_client(settings: Settings, *, max_retries: int = 2) -> AsyncOpenAI:
    """Создаёт клиент OpenAI с явным base_url.

    SDK читает OPENAI_BASE_URL из окружения и использует пустую строку как есть
    (запрос уходит без протокола), поэтому всегда передаём значение явно.
    """
    kwargs: dict[str, Any] = {
        "api_key": settings.openai_api_key,
        "base_url": settings.openai_base_url or _DEFAULT_BASE_URL,
        "timeout": settings.request_timeout,
        "max_retries": max_retries,
    }
    return AsyncOpenAI(**kwargs)
