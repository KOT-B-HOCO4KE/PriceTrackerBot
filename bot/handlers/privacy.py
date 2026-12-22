from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import keyboards as kb
from bot.i18n import Lang
from bot.keyboards import button, keyboard
from bot.ui import edit_or_send, safe_answer
from core.services.account_service import delete_user_data

log = logging.getLogger(__name__)
router = Router(name="privacy")

DELETE_WORD = "УДАЛИТЬ ВСЁ"


class DeleteAccount(StatesGroup):
    waiting_confirmation = State()


def is_delete_confirmation(text: str | None) -> bool:
    return (text or "").strip() == DELETE_WORD


def _warning_keyboard(t: Lang):
    return keyboard(
        [
            [button(t("privacy.delete.continue"), "privacy:delete:start")],
            [button(t("privacy.delete.cancel"), "privacy:delete:cancel")],
        ]
    )


def _confirm_keyboard(t: Lang):
    return keyboard(
        [[button(t("privacy.delete.cancel"), "privacy:delete:cancel")]]
    )


@router.message(Command("delete_me"))
async def delete_me_command(
    message: Message, state: FSMContext, t: Lang
) -> None:
    await state.clear()
    await message.answer(
        t("privacy.delete.warning"), reply_markup=_warning_keyboard(t)
    )


@router.callback_query(F.data == "privacy:delete:start")
async def delete_start(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    await state.set_state(DeleteAccount.waiting_confirmation)
    await edit_or_send(
        callback, t("privacy.delete.prompt"), _confirm_keyboard(t)
    )


@router.callback_query(F.data == "privacy:delete:cancel")
async def delete_cancel(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    await state.clear()
    await edit_or_send(
        callback, t("privacy.delete.cancelled"), kb.main_menu(t)
    )


@router.message(DeleteAccount.waiting_confirmation, F.text)
async def delete_confirm(
    message: Message,
    state: FSMContext,
    session,
    user,
    scheduler,
    t: Lang,
) -> None:
    if not is_delete_confirmation(message.text):
        await state.clear()
        await message.answer(
            t("privacy.delete.cancelled"), reply_markup=kb.main_menu(t)
        )
        return

    # Снимаем ежедневный дайджест до удаления пользователя.
    user.digest_enabled = False
    try:
        await scheduler.reschedule_digest(user)
    except Exception:
        log.exception("Не удалось снять дайджест при удалении данных")

    await delete_user_data(session, user)
    await session.commit()
    await state.clear()
    await message.answer(t("privacy.delete.done"))
