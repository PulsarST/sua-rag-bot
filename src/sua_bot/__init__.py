"""Telegram-бот с RAG-поиском по учебным материалам."""

from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)


def main() -> None:
    from .bot import run
    from .config import ConfigError

    try:
        asyncio.run(run())
    except ConfigError as exc:
        logger.error("%s", exc)
        raise SystemExit(2) from exc
    except KeyboardInterrupt:
        pass
