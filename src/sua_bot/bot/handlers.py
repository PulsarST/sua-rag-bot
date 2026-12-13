"""Обработчики команд Telegram-бота."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message

from ..config import Settings
from ..rag.pipeline import RAGPipeline
from .utils import split_message

logger = logging.getLogger(__name__)

router = Router()

_ACCESS_DENIED = "У вас нет доступа к этому боту."
_USAGE = (
    "Использование: <code>/ask ваш вопрос</code>\n"
    "Например: <code>/ask что такое производная?</code>"
)

_WELCOME = (
    "Привет! Я ИИ-ассистент по учебным материалам.\n\n"
    "Задайте вопрос по документам:\n"
    "/ask <вопрос> — найти ответ в базе знаний\n"
    "/help — помощь\n\n"
    "Отвечаю только по загруженным документам и показываю источники."
)


@router.message(CommandStart())
async def handle_start(message: Message, settings: Settings) -> None:
    if not settings.is_allowed(_user_id(message)):
        await message.answer(_ACCESS_DENIED)
        return
    await message.answer(_WELCOME, parse_mode="HTML")


@router.message(Command("help"))
async def handle_help(message: Message, settings: Settings) -> None:
    if not settings.is_allowed(_user_id(message)):
        await message.answer(_ACCESS_DENIED)
        return
    await message.answer(
        "Как пользоваться ботом:\n\n"
        "1. Отправьте /ask и вопрос одной строкой.\n"
        "2. Бот найдёт подходящие фрагменты в загруженных PDF.\n"
        "3. В ответе будет краткое объяснение и список источников "
        "(файл и страница).\n\n"
        "Если ответ не найден, попробуйте переформулировать вопрос или "
        "использовать ключевые термины из учебного материала.\n\n" + _USAGE,
        parse_mode="HTML",
    )


@router.message(Command("ask"))
async def handle_ask(
    message: Message,
    command: CommandObject,
    settings: Settings,
    pipeline: RAGPipeline,
) -> None:
    if not settings.is_allowed(_user_id(message)):
        await message.answer(_ACCESS_DENIED)
        return

    question = (command.args or "").strip()
    if not question:
        await message.answer(_USAGE, parse_mode="HTML")
        return

    if len(question) > settings.max_question_len:
        await message.answer(
            f"Вопрос слишком длинный: {len(question)} символов, "
            f"максимум — {settings.max_question_len}."
        )
        return

    logger.info("Вопрос от пользователя %s: %s", _user_id(message), question[:300])

    try:
        async with _typing(message.bot, message.chat.id):
            answer = await pipeline.ask(question)
    except Exception:
        logger.exception("Ошибка при обработке вопроса")
        await message.answer(
            "Не удалось обработать запрос. Попробуйте ещё раз через минуту."
        )
        return

    for part in split_message(answer.format_text()):
        await message.answer(part)


@asynccontextmanager
async def _typing(bot: Bot, chat_id: int) -> AsyncIterator[None]:
    """Держит статус «печатает», пока выполняется долгий запрос."""

    async def keep_typing() -> None:
        try:
            while True:
                await bot.send_chat_action(chat_id, "typing")
                await asyncio.sleep(4)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.debug("Не удалось отправить статус typing", exc_info=True)

    task = asyncio.create_task(keep_typing())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


def _user_id(message: Message) -> int | None:
    return message.from_user.id if message.from_user else None
