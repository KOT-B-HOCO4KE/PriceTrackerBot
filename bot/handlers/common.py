from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot import keyboards as kb
from bot.i18n import Lang
from bot.ui import edit_or_send, safe_answer

router = Router(name="common")


@router.message(CommandStart())
async def cmd_start(
    message: Message, state: FSMContext, _: Lang
) -> None:
    await state.clear()
    await message.answer(_("start.greeting"), reply_markup=kb.main_menu(_))


@router.message(Command("help"))
async def cmd_help(
    message: Message, state: FSMContext, _: Lang
) -> None:
    await state.clear()
    await message.answer(_("help.text"), reply_markup=kb.help_back(_))


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext, _: Lang) -> None:
    await state.clear()
    await message.answer(
        _("common.cancelled") + "\n\n" + _("start.greeting"),
        reply_markup=kb.main_menu(_),
    )


@router.callback_query(F.data == "menu:main")
async def callback_main(
    callback: CallbackQuery, state: FSMContext, _: Lang
) -> None:
    await safe_answer(callback)
    await state.clear()
    await edit_or_send(callback, _("start.greeting"), kb.main_menu(_))


@router.callback_query(F.data == "menu:help")
async def callback_help(
    callback: CallbackQuery, state: FSMContext, _: Lang
) -> None:
    await safe_answer(callback)
    await state.clear()
    await edit_or_send(callback, _("help.text"), kb.help_back(_))
