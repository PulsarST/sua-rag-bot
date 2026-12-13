"""WebSocket-клиент sudosym."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import signal
from collections import deque
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import (
    ConnectionClosed,
    InvalidHandshake,
    InvalidMessage,
    InvalidStatus,
    InvalidURI,
)

from ..config import ConfigError, Settings
from ..rag.pipeline import RAGPipeline
from .handlers import handle_message

logger = logging.getLogger(__name__)

_INITIAL_BACKOFF = 1.0
_MAX_BACKOFF = 30.0
_DEDUP_LIMIT = 512
_FALLBACK_ERROR = "Не удалось обработать запрос. Попробуйте позже."


class SudosymBot:
    """Слушает глобальный сокет бота и отвечает на команду /ask."""

    def __init__(self, settings: Settings, pipeline: RAGPipeline) -> None:
        if not settings.sudosym_bot_token:
            raise ConfigError("Не задан SUDOSYM_BOT_TOKEN")

        self._settings = settings
        self._pipeline = pipeline
        self._uri = _build_uri(settings.sudosym_ws_url, settings.sudosym_bot_token)
        self._semaphore = asyncio.Semaphore(settings.sudosym_max_concurrency)
        self._send_lock = asyncio.Lock()
        self._chat_locks: dict[str, asyncio.Lock] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._seen: deque[str] = deque()
        self._seen_set: set[str] = set()
        self._stop_event = asyncio.Event()
        self._closing = False
        self._current_ws: ClientConnection | None = None
        self._signal_handlers: list[tuple[asyncio.AbstractEventLoop, int]] = []

    async def run(self) -> None:
        self._install_signal_handlers()
        backoff = _INITIAL_BACKOFF

        try:
            while not self._closing:
                try:
                    async with connect(
                        self._uri,
                        ping_interval=20,
                        ping_timeout=20,
                        open_timeout=10,
                        close_timeout=5,
                    ) as websocket:
                        self._current_ws = websocket
                        backoff = _INITIAL_BACKOFF
                        logger.info("Подключён к sudosym WebSocket")
                        await self._receive_loop(websocket)
                except InvalidStatus as exc:
                    status = getattr(exc.response, "status_code", None)
                    if status in (401, 403):
                        raise ConfigError(
                            f"sudosym отклонил подключение (HTTP {status}). "
                            "Проверьте адрес сервера и SUDOSYM_BOT_TOKEN: "
                            "токен должен принадлежать боту на этом сервере."
                        ) from None
                    if status in (500, 502, 503, 504):
                        logger.warning(
                            "sudosym: handshake HTTP %s, повторяю попытку", status
                        )
                    else:
                        raise ConfigError(
                            f"sudosym отклонил подключение (HTTP {status}): "
                            "проверьте адрес сервера sudosym."
                        ) from None
                except InvalidURI:
                    raise ConfigError(
                        "Некорректный WebSocket-адрес sudosym."
                    ) from None
                except InvalidMessage:
                    if self._closing:
                        break
                    logger.warning("sudosym: сервер оборвал handshake, переподключаюсь")
                except InvalidHandshake:
                    if self._closing:
                        break
                    logger.warning("sudosym: ошибка handshake, переподключаюсь")
                except ConnectionClosed as exc:
                    if self._closing:
                        break
                    code = exc.rcvd.code if exc.rcvd is not None else None
                    if code == 1008:
                        raise ConfigError(
                            "sudosym закрыл соединение (1008): неверный токен бота."
                        ) from None
                    logger.warning("sudosym закрыл соединение (код %s)", code)
                except OSError as exc:
                    if self._closing:
                        break
                    logger.warning("sudosym недоступен: %s", exc)
                finally:
                    self._current_ws = None

                if self._closing:
                    break

                delay = _backoff_delay(backoff)
                logger.info("Переподключение к sudosym через %.1f с", delay)
                await self._sleep_or_stop(delay)
                backoff = min(backoff * 2, _MAX_BACKOFF)
        finally:
            await self._cancel_tasks()
            self._remove_signal_handlers()

    def request_stop(self) -> None:
        """Останавливает клиент (вызывается по SIGTERM/SIGINT)."""
        self._closing = True
        self._stop_event.set()
        websocket = self._current_ws
        if websocket is not None:
            asyncio.create_task(websocket.close())

    async def _receive_loop(self, websocket: ClientConnection) -> None:
        async for raw in websocket:
            self._dispatch(raw, websocket)

    def _dispatch(self, raw: str | bytes, websocket: ClientConnection) -> None:
        try:
            event: Any = json.loads(raw)
        except json.JSONDecodeError, UnicodeDecodeError:
            logger.warning("sudosym: некорректный JSON-кадр")
            return

        if not isinstance(event, dict):
            return

        action = event.get("action")
        if action == "error":
            logger.warning("sudosym отклонил операцию с сообщением")
            return
        if action != "created":
            return

        data = event.get("data")
        if not isinstance(data, dict):
            return

        # Собственные сообщения бота тоже приходят в broadcast — иначе цикл.
        if data.get("is_bot") is not False:
            return

        chat_id = data.get("chat_id")
        content = data.get("content")
        message_id = data.get("id")
        if not isinstance(chat_id, str) or not chat_id:
            return
        if not isinstance(content, str) or not content.strip():
            return

        message_id = message_id if isinstance(message_id, str) else ""
        if message_id and self._remember(message_id):
            logger.debug("Пропускаю дубль сообщения %s", message_id)
            return

        task = asyncio.create_task(
            self._process(websocket, chat_id, message_id, content)
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _process(
        self,
        websocket: ClientConnection,
        chat_id: str,
        message_id: str,
        content: str,
    ) -> None:
        lock = self._chat_locks.setdefault(chat_id, asyncio.Lock())
        async with self._semaphore, lock:
            logger.info("Сообщение из чата %s (id %s)", chat_id, message_id or "?")
            try:
                answer = await handle_message(content, self._pipeline, self._settings)
            except Exception:
                logger.exception("Ошибка RAG-пайплайна (чат %s)", chat_id)
                answer = _FALLBACK_ERROR

            if not answer:
                return

            payload = json.dumps(
                {"action": "create", "chat_id": chat_id, "content": answer},
                ensure_ascii=False,
            )
            try:
                async with self._send_lock:
                    await websocket.send(payload)
            except ConnectionClosed:
                logger.warning(
                    "Не удалось отправить ответ в чат %s: соединение закрыто",
                    chat_id,
                )

    def _remember(self, message_id: str) -> bool:
        """Возвращает True, если сообщение уже обрабатывалось."""
        if message_id in self._seen_set:
            return True
        if len(self._seen) >= _DEDUP_LIMIT:
            self._seen_set.discard(self._seen.popleft())
        self._seen.append(message_id)
        self._seen_set.add(message_id)
        return False

    async def _sleep_or_stop(self, delay: float) -> None:
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
        except TimeoutError:
            pass

    async def _cancel_tasks(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _install_signal_handlers(self) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self.request_stop)
            except NotImplementedError, RuntimeError:
                continue
            self._signal_handlers.append((loop, sig))

    def _remove_signal_handlers(self) -> None:
        for loop, sig in self._signal_handlers:
            loop.remove_signal_handler(sig)
        self._signal_handlers.clear()


def _build_uri(base: str, token: str) -> str:
    parts = urlsplit(base)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query["token"] = token
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
    )


def _backoff_delay(backoff: float) -> float:
    """Экспоненциальная задержка с джиттером."""
    return min(backoff, _MAX_BACKOFF) * (0.75 + random.random() / 2)
