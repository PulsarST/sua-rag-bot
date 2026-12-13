"""Запуск бота для мессенджера sudosym."""

from __future__ import annotations

import asyncio
import logging

from ..config import ConfigError, Settings
from ..runtime import RAGRuntime, setup_logging
from .client import SudosymBot

logger = logging.getLogger(__name__)


async def run() -> None:
    setup_logging()

    settings = Settings.from_env(for_sudosym=True)
    if not settings.sudosym_bot_token:
        raise ConfigError(
            "Не задана переменная окружения SUDOSYM_BOT_TOKEN. "
            "Создайте бота через API sudosym и укажите его токен в .env."
        )

    runtime = await RAGRuntime.create(settings)
    try:
        bot = SudosymBot(settings, runtime.pipeline)
        logger.info("sudosym-бот запущен")
        await bot.run()
    finally:
        logger.info("Останавливаю sudosym-бота")
        await runtime.close()


def main() -> None:
    try:
        asyncio.run(run())
    except ConfigError as exc:
        logger.error("%s", exc)
        raise SystemExit(2) from exc
    except KeyboardInterrupt:
        pass
