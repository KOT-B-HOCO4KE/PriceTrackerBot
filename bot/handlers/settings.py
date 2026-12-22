from __future__ import annotations

import re
from decimal import Decimal
from urllib.parse import unquote

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import keyboards as kb
from bot.i18n import I18n, Lang
from bot.keyboards import button, keyboard
from bot.ui import edit_or_send, safe_answer
from core.timeutil import normalize_timezone
from core.utils import parse_decimal

router = Router(name="settings")

TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class SettingsState(StatesGroup):
    waiting_time = State()
    waiting_tz = State()
    waiting_fee = State()


def _settings_text(t: Lang) -> str:
    return t("settings.title") + "\n\n" + t("settings.subtitle")


async def _save_and_show(
    event: Message | CallbackQuery,
    session,
    user,
    scheduler,
    t: Lang,
    toast: str | None = None,
) -> None:  # noqa: ANN001
    await session.commit()
    await scheduler.reschedule_digest(user)
    if isinstance(event, CallbackQuery):
        await safe_answer(event, toast or t("settings.set"))
        await edit_or_send(event, _settings_text(t), kb.settings(t, user))
    else:
        await event.answer(
            (toast or t("settings.saved"))
            + "\n\n"
            + _settings_text(t),
            reply_markup=kb.settings(t, user),
        )


@router.callback_query(F.data.in_({"menu:settings", "settings:open"}))
async def show_settings(
    callback: CallbackQuery,
    state: FSMContext,
    user,
    t: Lang,
) -> None:
    await safe_answer(callback)
    await state.clear()
    await edit_or_send(callback, _settings_text(t), kb.settings(t, user))


@router.callback_query(F.data == "settings:toggle")
async def toggle_digest(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    scheduler,
    t: Lang,
) -> None:
    await state.clear()
    user.digest_enabled = not user.digest_enabled
    await _save_and_show(callback, session, user, scheduler, t)


@router.callback_query(F.data == "settings:time")
async def choose_time(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    await state.clear()
    await edit_or_send(callback, t("settings.choose_time"), kb.time_choices(t))


@router.callback_query(F.data.startswith("settings:settime:"))
async def set_time(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    scheduler,
    t: Lang,
) -> None:
    raw = callback.data.rsplit(":", 1)[1]
    if len(raw) != 4 or not raw.isdigit():
        await safe_answer(callback, t("settings.invalid_time"), alert=True)
        return
    hour, minute = int(raw[:2]), int(raw[2:])
    if hour > 23 or minute > 59:
        await safe_answer(callback, t("settings.invalid_time"), alert=True)
        return

    await state.clear()
    user.digest_hour = hour
    user.digest_minute = minute
    await _save_and_show(callback, session, user, scheduler, t)


@router.callback_query(F.data == "settings:time:custom")
async def custom_time(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    await state.set_state(SettingsState.waiting_time)
    await edit_or_send(
        callback, t("settings.prompt_time"), kb.settings_back(t)
    )


@router.message(SettingsState.waiting_time, F.text)
async def custom_time_text(
    message: Message,
    state: FSMContext,
    session,
    user,
    scheduler,
    t: Lang,
) -> None:
    match = TIME_RE.match((message.text or "").strip())
    if not match:
        await message.answer(
            t("settings.invalid_time"), reply_markup=kb.settings_back(t)
        )
        return
    user.digest_hour = int(match.group(1))
    user.digest_minute = int(match.group(2))
    await state.clear()
    await _save_and_show(message, session, user, scheduler, t)


@router.callback_query(F.data == "settings:tz")
async def choose_tz(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    await state.clear()
    await edit_or_send(callback, t("settings.choose_tz"), kb.timezone_choices(t))


@router.callback_query(F.data.startswith("settings:settz:"))
async def set_tz(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    scheduler,
    t: Lang,
) -> None:
    zone = unquote(callback.data.rsplit(":", 1)[1])
    if zone not in kb.TIMEZONE_CHOICES:
        await safe_answer(callback, t("settings.invalid_tz"), alert=True)
        return

    await state.clear()
    user.timezone = zone
    await _save_and_show(callback, session, user, scheduler, t)


@router.callback_query(F.data == "settings:tz:custom")
async def custom_tz(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    await state.set_state(SettingsState.waiting_tz)
    await edit_or_send(
        callback, t("settings.prompt_tz"), kb.settings_back(t)
    )


@router.message(SettingsState.waiting_tz, F.text)
async def custom_tz_text(
    message: Message,
    state: FSMContext,
    session,
    user,
    scheduler,
    t: Lang,
) -> None:
    zone = normalize_timezone(message.text)
    if zone is None:
        await message.answer(
            t("settings.invalid_tz"), reply_markup=kb.settings_back(t)
        )
        return
    user.timezone = zone
    await state.clear()
    await _save_and_show(message, session, user, scheduler, t)


@router.callback_query(F.data == "settings:fee")
async def choose_fee(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    await state.clear()
    await edit_or_send(callback, t("settings.choose_fee"), kb.fee_choices(t))


@router.callback_query(F.data.startswith("settings:setfee:"))
async def set_fee(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    scheduler,
    t: Lang,
) -> None:
    raw = callback.data.rsplit(":", 1)[1]
    value = parse_decimal(raw)
    if value is None or value < 0 or value > Decimal("100"):
        await safe_answer(callback, t("settings.invalid_fee"), alert=True)
        return

    await state.clear()
    user.default_fee_pct = value
    await _save_and_show(callback, session, user, scheduler, t)


@router.callback_query(F.data == "settings:fee:custom")
async def custom_fee(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    await state.set_state(SettingsState.waiting_fee)
    await edit_or_send(
        callback, t("settings.prompt_fee"), kb.settings_back(t)
    )


@router.message(SettingsState.waiting_fee, F.text)
async def custom_fee_text(
    message: Message,
    state: FSMContext,
    session,
    user,
    scheduler,
    t: Lang,
) -> None:
    value = parse_decimal(message.text)
    if value is None or value < 0 or value > Decimal("100"):
        await message.answer(
            t("settings.invalid_fee"), reply_markup=kb.settings_back(t)
        )
        return
    user.default_fee_pct = value
    await state.clear()
    await _save_and_show(message, session, user, scheduler, t)


@router.callback_query(F.data == "settings:lang")
async def choose_language(
    callback: CallbackQuery,
    state: FSMContext,
    i18n: I18n,
    t: Lang,
) -> None:
    await safe_answer(callback)
    await state.clear()
    rows = [
        [
            button(
                t(f"language.{code}"),
                f"settings:setlang:{code}",
            )
        ]
        for code in i18n.languages()
    ]
    rows.append([button(t("common.back"), "settings:open")])
    await edit_or_send(
        callback, t("settings.choose_lang"), keyboard(rows)
    )


@router.callback_query(F.data.startswith("settings:setlang:"))
async def set_language(
    callback: CallbackQuery,
    session,
    user,
    i18n: I18n,
    t: Lang,
) -> None:
    code = callback.data.rsplit(":", 1)[1]
    if code not in i18n.languages():
        await safe_answer(callback, t("common.expired"), alert=True)
        return

    user.language = code
    await session.commit()
    new_t = i18n.lang(code)
    await safe_answer(callback, new_t("settings.set"))
    await edit_or_send(
        callback,
        new_t("settings.title") + "\n\n" + new_t("settings.subtitle"),
        kb.settings(new_t, user),
    )
