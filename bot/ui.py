from __future__ import annotations

import logging

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

log = logging.getLogger(__name__)


async def edit_or_send(
    callback: CallbackQuery,
    text: str,
    markup: InlineKeyboardMarkup | None = None,
) -> Message | None:
    message = callback.message
    if not isinstance(message, Message):
        return None
    try:
        return await message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        # «message is not modified» не ошибка; остальное — отправляем новым сообщением.
        if "message is not modified" in str(exc):
            return message
        try:
            return await message.answer(text, reply_markup=markup)
        except TelegramBadRequest:
            log.exception("Не удалось отправить сообщение")
            return None


async def send_pages(
    callback: CallbackQuery,
    pages: list[str],
    markup: InlineKeyboardMarkup | None = None,
) -> None:
    if not pages:
        return

    if len(pages) == 1:
        await edit_or_send(callback, pages[0], markup)
        return

    # В длинном отчёте клавиатура должна быть внизу, на последней странице.
    message = await edit_or_send(callback, pages[0])
    if not isinstance(message, Message):
        return
    for index, page in enumerate(pages[1:], start=1):
        is_last = index == len(pages) - 1
        await message.answer(
            page,
            reply_markup=markup if is_last else None,
        )


async def safe_answer(callback: CallbackQuery, text: str | None = None, alert: bool = False) -> None:
    try:
        await callback.answer(text=text, show_alert=alert)
    except TelegramBadRequest:
        pass
