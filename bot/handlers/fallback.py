from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot import keyboards as kb
from bot.i18n import Lang
from bot.ui import edit_or_send, safe_answer

router = Router(name="fallback")


@router.callback_query()
async def unknown_callback(
    callback: CallbackQuery, state: FSMContext, _: Lang
) -> None:
    await safe_answer(callback, _("common.expired"), alert=True)
    await state.clear()
    await edit_or_send(callback, _("start.greeting"), kb.main_menu(_))


@router.message(F.text)
async def unknown_message(
    message: Message, state: FSMContext, _: Lang
) -> None:
    await state.clear()
    await message.answer(
        _("common.unknown") + "\n\n" + _("start.greeting"),
        reply_markup=kb.main_menu(_),
    )
