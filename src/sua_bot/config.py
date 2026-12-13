"""Настройки приложения, загружаемые из переменных окружения."""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from dotenv import load_dotenv

load_dotenv()


class ConfigError(RuntimeError):
    """Некорректная или неполная конфигурация."""


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigError(
            f"Не задана обязательная переменная окружения {name}. "
            "Проверьте файл .env (пример — .env.example)."
        )
    return value


def _optional(name: str) -> str | None:
    value = os.getenv(name, "").strip()
    return value or None


def _base_url() -> str | None:
    value = _optional("OPENAI_BASE_URL")
    if value is None:
        return None
    if not value.startswith(("http://", "https://")):
        raise ConfigError(
            "OPENAI_BASE_URL должен начинаться с http:// или https:// "
            f"(получено: {value!r}). Оставьте переменную пустой, чтобы "
            "использовать api.openai.com."
        )
    return value.rstrip("/")


def _sudosym_ws_url() -> str:
    api_url = _optional("SUDOSYM_API_URL")
    ws_url = _optional("SUDOSYM_WS_URL")
    if api_url is not None:
        name, value = "SUDOSYM_API_URL", api_url
    elif ws_url is not None:
        name, value = "SUDOSYM_WS_URL", ws_url
    else:
        name = "URL"
        value = _optional(name) or "http://localhost:8000"

    is_ws = name == "SUDOSYM_WS_URL"
    schemes = ("ws", "wss") if is_ws else ("http", "https")
    try:
        parts = urlsplit(value)
        if (
            parts.scheme not in schemes
            or not parts.hostname
            or parts.username is not None
            or parts.fragment
            or (not is_ws and parts.query)
        ):
            raise ValueError
    except ValueError:
        raise ConfigError(f"Укажите корректный адрес sudosym в {name}.") from None

    if is_ws:
        if parts.path in ("", "/"):
            return urlunsplit(
                (parts.scheme, parts.netloc, "/ws/bots", parts.query, "")
            )
        return value
    scheme = "wss" if parts.scheme == "https" else "ws"
    path = parts.path.rstrip("/") + "/ws/bots"
    return urlunsplit((scheme, parts.netloc, path, "", ""))


def _int(name: str, default: int, *, minimum: int = 0) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} должна быть целым числом, получено: {raw!r}") from exc
    if value < minimum:
        raise ConfigError(f"{name} должна быть не меньше {minimum}, получено: {value}")
    return value


def _user_ids(name: str) -> frozenset[int]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return frozenset()

    result: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            result.add(int(part))
        except ValueError as exc:
            raise ConfigError(
                f"{name} должна содержать Telegram ID через запятую, получено: {part!r}"
            ) from exc
    return frozenset(result)


@dataclass(frozen=True, slots=True)
class Settings:
    """Все настройки бота и RAG-пайплайна."""

    bot_token: str | None
    openai_api_key: str
    openai_base_url: str | None
    embedding_model: str
    chat_model: str
    qdrant_url: str
    qdrant_api_key: str | None
    qdrant_collection: str
    embedding_dim: int
    retrieve_top_k: int
    rerank_top_k: int
    rerank_min_score: int
    chunk_size: int
    chunk_overlap: int
    max_question_len: int
    request_timeout: int
    allowed_user_ids: frozenset[int]
    sudosym_ws_url: str
    sudosym_bot_token: str | None
    sudosym_max_concurrency: int

    @classmethod
    def from_env(cls, *, for_sudosym: bool = False) -> Settings:
        chunk_size = _int("CHUNK_SIZE", 1000, minimum=100)
        chunk_overlap = _int("CHUNK_OVERLAP", 200, minimum=0)
        if chunk_overlap >= chunk_size:
            raise ConfigError("CHUNK_OVERLAP должен быть меньше CHUNK_SIZE")

        retrieve_top_k = _int("RETRIEVE_TOP_K", 20, minimum=1)
        rerank_top_k = _int("RERANK_TOP_K", 3, minimum=1)
        if rerank_top_k > retrieve_top_k:
            raise ConfigError("RERANK_TOP_K не может быть больше RETRIEVE_TOP_K")

        rerank_min_score = _int("RERANK_MIN_SCORE", 4, minimum=0)
        if rerank_min_score > 10:
            raise ConfigError("RERANK_MIN_SCORE должен быть в диапазоне 0..10")

        return cls(
            bot_token=_optional("BOT_TOKEN"),
            openai_api_key=_required("OPENAI_API_KEY"),
            openai_base_url=_base_url(),
            embedding_model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small").strip()
            or "text-embedding-3-small",
            chat_model=os.getenv("CHAT_MODEL", "gpt-6-luna").strip() or "gpt-6-luna",
            qdrant_url=os.getenv("QDRANT_URL", "http://localhost:6333").strip()
            or "http://localhost:6333",
            qdrant_api_key=_optional("QDRANT_API_KEY"),
            qdrant_collection=os.getenv("QDRANT_COLLECTION", "student_knowledge").strip()
            or "student_knowledge",
            embedding_dim=_int("EMBEDDING_DIM", 1536, minimum=1),
            retrieve_top_k=retrieve_top_k,
            rerank_top_k=rerank_top_k,
            rerank_min_score=rerank_min_score,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            max_question_len=_int("MAX_QUESTION_LEN", 2000, minimum=1),
            request_timeout=_int("REQUEST_TIMEOUT", 60, minimum=1),
            allowed_user_ids=_user_ids("ALLOWED_USER_IDS"),
            sudosym_ws_url=_sudosym_ws_url() if for_sudosym else "",
            sudosym_bot_token=_optional("SUDOSYM_BOT_TOKEN"),
            sudosym_max_concurrency=_int(
                "SUDOSYM_MAX_CONCURRENCY", 2, minimum=1
            ),
        )

    def is_allowed(self, user_id: int | None) -> bool:
        """Пустой ALLOWED_USER_IDS означает доступ для всех."""
        if not self.allowed_user_ids:
            return True
        return user_id is not None and user_id in self.allowed_user_ids
