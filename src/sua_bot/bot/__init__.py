"""Запуск Telegram-бота."""

from __future__ import annotations

import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties

from ..config import ConfigError, Settings
from ..runtime import RAGRuntime, setup_logging
from .handlers import router

logger = logging.getLogger(__name__)


async def run() -> None:
    setup_logging()

    settings = Settings.from_env()
    if not settings.bot_token:
        raise ConfigError(
            "Не задана обязательная переменная окружения BOT_TOKEN. "
            "Проверьте файл .env (пример — .env.example)."
        )

    runtime = await RAGRuntime.create(settings)

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(link_preview_is_disabled=True),
    )
    dispatcher = Dispatcher()
    dispatcher["settings"] = settings
    dispatcher["pipeline"] = runtime.pipeline
    dispatcher.include_router(router)

    try:
        logger.info("Telegram-бот запущен")
        await dispatcher.start_polling(bot)
    finally:
        logger.info("Останавливаю Telegram-бота")
        await bot.session.close()
        await runtime.close()
