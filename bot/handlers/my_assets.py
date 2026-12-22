from __future__ import annotations

import logging
from decimal import Decimal
from math import ceil

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from bot import keyboards as kb
from bot.formatting import format_money, format_pct, format_qty, safe_name
from bot.i18n import Lang
from bot.keyboards import button, keyboard
from bot.render import alert_description, kind_emoji, render_asset_card
from bot.ui import edit_or_send, safe_answer
from core.assets.registry import ProviderRegistry
from core.calc import calc_unrealized
from core.db.models import Position, TrackedAsset
from core.services.fx import FxService
from core.services.portfolio_service import PortfolioService, close_position
from core.services.price_service import PriceService
from core.utils import clamp_text, parse_decimal

log = logging.getLogger(__name__)
router = Router(name="my_assets")

PAGE_SIZE = 8
MAX_VALUE = Decimal("1000000000000000")


class SellAsset(StatesGroup):
    waiting_price = State()


class AssetAlert(StatesGroup):
    waiting_target = State()
    waiting_pct = State()


class AddPurchase(StatesGroup):
    waiting_price = State()
    waiting_qty = State()
    waiting_fee = State()


def _positive(value: Decimal | None) -> Decimal | None:
    if value is None or value <= 0 or value > MAX_VALUE:
        return None
    return value


def _valid_fee(value: Decimal | None) -> Decimal | None:
    if value is None or value < 0 or value > Decimal("100"):
        return None
    return value


async def _load_tracked(session, user, tracked_id: int) -> TrackedAsset | None:  # noqa: ANN001
    return await session.scalar(
        select(TrackedAsset)
        .where(
            TrackedAsset.id == tracked_id,
            TrackedAsset.user_id == user.id,
            TrackedAsset.is_deleted.is_(False),
        )
        .options(joinedload(TrackedAsset.asset))
    )


async def _load_open_position(session, tracked_id: int) -> Position | None:  # noqa: ANN001
    return await session.scalar(
        select(Position)
        .where(
            Position.tracked_asset_id == tracked_id,
            Position.status == "open",
        )
        .order_by(Position.opened_at.desc())
        .limit(1)
    )


async def _expired(
    event: Message | CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await state.clear()
    text = t("common.expired")
    markup = kb.back_to_assets(t)
    if isinstance(event, CallbackQuery):
        await edit_or_send(event, text, markup)
    else:
        await event.answer(text, reply_markup=markup)


@router.callback_query(F.data == "menu:assets")
@router.callback_query(F.data.startswith("assets:page:"))
async def list_assets(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    price_service: PriceService,
    t: Lang,
) -> None:
    await safe_answer(callback)
    await state.clear()
    if callback.data == "menu:assets":
        page = 0
    else:
        try:
            page = int(callback.data.rsplit(":", 1)[1])
        except ValueError:
            page = 0

    total = await session.scalar(
        select(func.count(TrackedAsset.id)).where(
            TrackedAsset.user_id == user.id,
            TrackedAsset.is_deleted.is_(False),
        )
    )
    total = int(total or 0)
    pages = max(1, ceil(total / PAGE_SIZE))
    page = min(max(page, 0), pages - 1)

    rows = (
        await session.scalars(
            select(TrackedAsset)
            .where(
                TrackedAsset.user_id == user.id,
                TrackedAsset.is_deleted.is_(False),
            )
            .options(joinedload(TrackedAsset.asset))
            .order_by(TrackedAsset.created_at.desc())
            .offset(page * PAGE_SIZE)
            .limit(PAGE_SIZE)
        )
    ).all()

    quotes = await price_service.get_quotes(
        session, [row.asset for row in rows]
    )

    entries: list[tuple[int, str]] = []
    for tracked in rows:
        asset = tracked.asset
        quote = quotes.get(asset.id)
        label = f"{kind_emoji(asset.kind)} {clamp_text(asset.name, 28)}"
        if quote is not None and quote.price is not None:
            label += f" · {format_money(quote.price, quote.currency or asset.currency)}"
        entries.append((tracked.id, label))

    text = t("assets.title")
    if total == 0:
        text += "\n\n" + t("assets.empty")
    elif pages > 1:
        text += "\n\n" + t("assets.page", page=page + 1, pages=pages)
    else:
        text += "\n\n" + t("assets.choose")

    await edit_or_send(callback, text, kb.assets_page(t, entries, page, pages))


@router.callback_query(F.data.startswith("asset:card:"))
async def asset_card(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    portfolio_service: PortfolioService,
    t: Lang,
) -> None:
    await safe_answer(callback)
    await state.clear()
    try:
        tracked_id = int(callback.data.rsplit(":", 1)[1])
    except ValueError:
        await edit_or_send(callback, t("common.expired"), kb.main_menu(t))
        return

    tracked = await _load_tracked(session, user, tracked_id)
    if tracked is None:
        await edit_or_send(callback, t("common.expired"), kb.back_to_assets(t))
        return

    line = await portfolio_service.build_line(session, tracked)
    text = render_asset_card(line, t, user.timezone)
    await edit_or_send(
        callback,
        text,
        kb.asset_card(t, tracked.id, line.position is not None),
    )


@router.callback_query(F.data.startswith("asset:addpos:"))
async def add_purchase_start(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    price_service: PriceService,
    t: Lang,
) -> None:
    await safe_answer(callback)
    await state.clear()
    tracked_id = _callback_id(callback)
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    if tracked is None:
        await edit_or_send(callback, t("common.expired"), kb.back_to_assets(t))
        return

    quote = await price_service.get_quote(session, tracked.asset)
    market_price = (
        format_money(
            quote.price, quote.currency or tracked.asset.currency
        )
        if quote.price is not None
        else None
    )
    await state.set_state(AddPurchase.waiting_price)
    await state.set_data(
        {
            "tracked_id": tracked.id,
            "quote_price": str(quote.price) if quote.price is not None else None,
            "quote_currency": quote.currency or tracked.asset.currency,
        }
    )
    text = (
        t("assets.addpos.title")
        + "\n\n"
        + t(
            "assets.addpos.ask_price",
            currency=tracked.asset.currency,
        )
    )
    await edit_or_send(
        callback,
        text,
        _addpos_price_keyboard(t, tracked.id, market_price),
    )


@router.callback_query(F.data == "addpos:price:market")
async def add_purchase_market(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    data = await state.get_data()
    if not data.get("tracked_id") or not data.get("quote_price"):
        await _expired(callback, state, t)
        return
    data["buy_price"] = data["quote_price"]
    await state.set_data(data)
    await state.set_state(AddPurchase.waiting_qty)
    await edit_or_send(
        callback,
        t("add.ask_qty"),
        _addpos_qty_keyboard(t, data["tracked_id"]),
    )


@router.callback_query(F.data.startswith("addpos:qty:"))
async def add_purchase_qty(
    callback: CallbackQuery, state: FSMContext, user, t: Lang
) -> None:
    await safe_answer(callback)
    raw = callback.data.split(":", 2)[2]
    data = await state.get_data()
    tracked_id = data.get("tracked_id")
    if not tracked_id:
        await _expired(callback, state, t)
        return

    if raw == "custom":
        await state.set_state(AddPurchase.waiting_qty)
        await edit_or_send(
            callback, t("add.ask_qty"), _addpos_back_keyboard(t, tracked_id)
        )
        return

    value = _positive(parse_decimal(raw))
    if value is None:
        await edit_or_send(
            callback, t("add.invalid_qty"), _addpos_back_keyboard(t, tracked_id)
        )
        return

    data["buy_quantity"] = str(value)
    await state.set_data(data)
    await state.set_state(AddPurchase.waiting_fee)
    await edit_or_send(
        callback,
        t("add.ask_fee"),
        _addpos_fee_keyboard(t, tracked_id, user.default_fee_pct),
    )


@router.message(AddPurchase.waiting_price, F.text)
async def add_purchase_price_text(
    message: Message,
    state: FSMContext,
    t: Lang,
) -> None:
    data = await state.get_data()
    tracked_id = data.get("tracked_id")
    if not tracked_id:
        await _expired(message, state, t)
        return

    value = _positive(parse_decimal(message.text))
    if value is None:
        await message.answer(
            t("add.invalid_price"),
            reply_markup=_addpos_back_keyboard(t, tracked_id),
        )
        return

    data["buy_price"] = str(value)
    await state.set_data(data)
    await state.set_state(AddPurchase.waiting_qty)
    await message.answer(
        t("add.ask_qty"),
        reply_markup=_addpos_qty_keyboard(t, tracked_id),
    )


@router.message(AddPurchase.waiting_qty, F.text)
async def add_purchase_qty_text(
    message: Message,
    state: FSMContext,
    user,
    t: Lang,
) -> None:
    data = await state.get_data()
    tracked_id = data.get("tracked_id")
    if not tracked_id:
        await _expired(message, state, t)
        return

    value = _positive(parse_decimal(message.text))
    if value is None:
        await message.answer(
            t("add.invalid_qty"),
            reply_markup=_addpos_back_keyboard(t, tracked_id),
        )
        return

    data["buy_quantity"] = str(value)
    await state.set_data(data)
    await state.set_state(AddPurchase.waiting_fee)
    await message.answer(
        t("add.ask_fee"),
        reply_markup=_addpos_fee_keyboard(
            t, tracked_id, user.default_fee_pct
        ),
    )


@router.callback_query(F.data.startswith("addpos:fee:"))
async def add_purchase_fee(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    registry: ProviderRegistry,
    fx: FxService,
    t: Lang,
) -> None:
    await safe_answer(callback)
    raw = callback.data.split(":", 2)[2]
    data = await state.get_data()
    tracked_id = data.get("tracked_id")
    if not tracked_id:
        await _expired(callback, state, t)
        return

    if raw == "custom":
        await state.set_state(AddPurchase.waiting_fee)
        await edit_or_send(
            callback, t("add.ask_fee"), _addpos_back_keyboard(t, tracked_id)
        )
        return

    value = (
        _valid_fee(user.default_fee_pct)
        if raw == "default"
        else _valid_fee(parse_decimal(raw))
    )
    if value is None:
        await edit_or_send(
            callback, t("add.invalid_fee"), _addpos_back_keyboard(t, tracked_id)
        )
        return

    data["buy_fee_pct"] = str(value)
    await state.set_data(data)
    await _finalize_purchase(
        callback, state, session, user, registry, fx, t
    )


@router.message(AddPurchase.waiting_fee, F.text)
async def add_purchase_fee_text(
    message: Message,
    state: FSMContext,
    session,
    user,
    registry: ProviderRegistry,
    fx: FxService,
    t: Lang,
) -> None:
    data = await state.get_data()
    tracked_id = data.get("tracked_id")
    if not tracked_id:
        await _expired(message, state, t)
        return

    value = _valid_fee(parse_decimal(message.text))
    if value is None:
        await message.answer(
            t("add.invalid_fee"),
            reply_markup=_addpos_back_keyboard(t, tracked_id),
        )
        return

    data["buy_fee_pct"] = str(value)
    await state.set_data(data)
    await _finalize_purchase(
        message, state, session, user, registry, fx, t
    )


async def _finalize_purchase(
    event: Message | CallbackQuery,
    state: FSMContext,
    session,
    user,
    registry: ProviderRegistry,
    fx: FxService,
    t: Lang,
) -> None:
    data = await state.get_data()
    tracked_id = data.get("tracked_id")
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    if tracked is None:
        await _expired(event, state, t)
        return

    try:
        price = Decimal(data["buy_price"])
        quantity = Decimal(data["buy_quantity"])
        fee_pct = Decimal(data.get("buy_fee_pct") or "0")
    except (KeyError, ArithmeticError):
        await _expired(event, state, t)
        return

    fee_total = price * quantity * fee_pct / Decimal("100")
    fx_rate = await fx.rub_rate(tracked.asset.currency)
    position = await _load_open_position(session, tracked.id)

    if position is None:
        provider = registry.get(tracked.asset.kind)
        sell_fee_pct = (
            provider.default_sell_fee_pct
            if provider.default_sell_fee_pct > 0
            else fee_pct
        )
        session.add(
            Position(
                user_id=user.id,
                tracked_asset_id=tracked.id,
                buy_price=price,
                quantity=quantity,
                buy_fee_pct=fee_pct,
                buy_fee_total=fee_total,
                sell_fee_pct=sell_fee_pct,
                buy_fx_rate=fx_rate,
            )
        )
        total_quantity = quantity
        average_price = price
    else:
        old_quantity = position.quantity
        old_notional = position.buy_price * old_quantity
        new_notional = price * quantity
        total_notional = old_notional + new_notional
        total_quantity = old_quantity + quantity

        position.buy_price = total_notional / total_quantity
        position.quantity = total_quantity
        position.buy_fee_total = position.buy_fee_total + fee_total
        if total_notional > 0:
            position.buy_fee_pct = (
                position.buy_fee_pct * old_notional
                + fee_pct * new_notional
            ) / total_notional
        if position.buy_fx_rate is not None and fx_rate is not None:
            position.buy_fx_rate = (
                position.buy_fx_rate * old_quantity + fx_rate * quantity
            ) / total_quantity
        elif position.buy_fx_rate is None:
            position.buy_fx_rate = fx_rate
        average_price = position.buy_price

    await session.commit()
    await state.clear()

    text = "\n".join(
        [
            t("assets.addpos.done_title"),
            f"{kind_emoji(tracked.asset.kind)} "
            f"<b>{safe_name(tracked.asset.name)}</b>",
            "",
            t(
                "assets.addpos.done",
                qty=format_qty(quantity),
                price=format_money(price, tracked.asset.currency),
                total_qty=format_qty(total_quantity),
                avg_price=format_money(
                    average_price, tracked.asset.currency
                ),
            ),
        ]
    )
    markup = keyboard(
        [
            [button(t("assets.btn.open_card"), f"asset:card:{tracked.id}")],
            [button(t("menu.main"), "menu:main")],
        ]
    )
    if isinstance(event, CallbackQuery):
        await edit_or_send(event, text, markup)
    else:
        await event.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("asset:delete:"))
async def confirm_delete_asset(
    callback: CallbackQuery, session, user, t: Lang
) -> None:
    await safe_answer(callback)
    tracked_id = _callback_id(callback)
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    if tracked is None:
        await edit_or_send(callback, t("common.expired"), kb.back_to_assets(t))
        return

    open_count = await session.scalar(
        select(func.count(Position.id)).where(
            Position.tracked_asset_id == tracked.id,
            Position.status == "open",
        )
    )
    key = (
        "assets.delete_asset.confirm_pos"
        if open_count
        else "assets.delete_asset.confirm"
    )
    await edit_or_send(
        callback,
        t(key, name=safe_name(tracked.asset.name)),
        kb.delete_asset_confirm(t, tracked.id),
    )


@router.callback_query(F.data.startswith("asset:delasset:"))
async def delete_asset(
    callback: CallbackQuery,
    session,
    user,
    portfolio_service: PortfolioService,
    t: Lang,
) -> None:
    await safe_answer(callback)
    tracked_id = _callback_id(callback)
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    if tracked is None:
        await edit_or_send(callback, t("common.expired"), kb.back_to_assets(t))
        return

    open_positions = (
        await session.scalars(
            select(Position).where(
                Position.tracked_asset_id == tracked.id,
                Position.status == "open",
            )
        )
    ).all()
    for position in open_positions:
        await session.delete(position)

    tracked.is_deleted = True
    await session.commit()
    await edit_or_send(
        callback,
        t("assets.delete_asset.done"),
        kb.back_to_assets(t),
    )


@router.callback_query(F.data.startswith("asset:delpos:"))
async def confirm_delete_position(
    callback: CallbackQuery, session, user, t: Lang
) -> None:
    await safe_answer(callback)
    tracked_id = _callback_id(callback)
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    position = (
        await _load_open_position(session, tracked.id) if tracked else None
    )
    if tracked is None or position is None:
        await edit_or_send(callback, t("common.expired"), kb.back_to_assets(t))
        return

    await edit_or_send(
        callback,
        t("assets.delete_pos.confirm", name=safe_name(tracked.asset.name)),
        kb.delete_position_confirm(t, tracked.id),
    )


@router.callback_query(F.data.startswith("asset:delposok:"))
async def delete_position(
    callback: CallbackQuery,
    session,
    user,
    portfolio_service: PortfolioService,
    t: Lang,
) -> None:
    await safe_answer(callback)
    tracked_id = _callback_id(callback)
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    if tracked is None:
        await edit_or_send(callback, t("common.expired"), kb.back_to_assets(t))
        return

    positions = (
        await session.scalars(
            select(Position).where(
                Position.tracked_asset_id == tracked.id,
                Position.status == "open",
            )
        )
    ).all()
    for position in positions:
        await session.delete(position)
    await session.commit()

    line = await portfolio_service.build_line(session, tracked)
    text = t("assets.delete_pos.done") + "\n\n" + render_asset_card(
        line, t, user.timezone
    )
    await edit_or_send(callback, text, kb.asset_card(t, tracked.id, False))


@router.callback_query(F.data.startswith("asset:sell:"))
async def sell_preview(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    price_service: PriceService,
    t: Lang,
) -> None:
    await safe_answer(callback)
    tracked_id = _callback_id(callback)
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    if tracked is None:
        await edit_or_send(callback, t("common.expired"), kb.back_to_assets(t))
        return

    position = await _load_open_position(session, tracked.id)
    if position is None:
        await edit_or_send(
            callback,
            t("assets.sell.no_position"),
            kb.asset_card(t, tracked.id, False),
        )
        return

    quote = await price_service.get_quote(session, tracked.asset)
    if quote.price is None:
        await state.set_state(SellAsset.waiting_price)
        await state.set_data({"tracked_id": tracked.id})
        await edit_or_send(
            callback,
            t("assets.sell.no_quote")
            + "\n\n"
            + t(
                "assets.sell.prompt_price",
                currency=tracked.asset.currency,
            ),
            _sell_prompt_keyboard(tracked.id, t),
        )
        return

    text = _sell_preview_text(tracked, position, quote.price, t)
    await edit_or_send(callback, text, kb.sell_confirm(t, tracked.id))


@router.callback_query(F.data.startswith("sell:confirm:"))
async def sell_confirm(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    price_service: PriceService,
    fx: FxService,
    t: Lang,
) -> None:
    await safe_answer(callback)
    tracked_id = _callback_id(callback)
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    position = (
        await _load_open_position(session, tracked.id) if tracked else None
    )
    if tracked is None or position is None:
        await edit_or_send(callback, t("common.expired"), kb.back_to_assets(t))
        return

    quote = await price_service.get_quote(session, tracked.asset)
    if quote.price is None:
        await state.set_state(SellAsset.waiting_price)
        await state.set_data({"tracked_id": tracked.id})
        await edit_or_send(
            callback,
            t("assets.sell.no_quote")
            + "\n\n"
            + t("assets.sell.prompt_price", currency=tracked.asset.currency),
            _sell_prompt_keyboard(tracked.id, t),
        )
        return

    await _perform_sell(
        callback, state, session, tracked, position, quote.price, fx, t
    )


@router.callback_query(F.data.startswith("sell:custom:"))
async def sell_custom(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    t: Lang,
) -> None:
    await safe_answer(callback)
    tracked_id = _callback_id(callback)
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    position = (
        await _load_open_position(session, tracked.id) if tracked else None
    )
    if tracked is None or position is None:
        await edit_or_send(callback, t("common.expired"), kb.back_to_assets(t))
        return

    await state.set_state(SellAsset.waiting_price)
    await state.set_data({"tracked_id": tracked.id})
    await edit_or_send(
        callback,
        t("assets.sell.prompt_price", currency=tracked.asset.currency),
        _sell_prompt_keyboard(tracked.id, t),
    )


@router.message(SellAsset.waiting_price, F.text)
async def sell_price_text(
    message: Message,
    state: FSMContext,
    session,
    user,
    fx: FxService,
    t: Lang,
) -> None:
    value = _positive(parse_decimal(message.text))
    if value is None:
        await message.answer(
            t("add.invalid_price"),
            reply_markup=_sell_prompt_keyboard(None, t),
        )
        return

    data = await state.get_data()
    tracked_id = data.get("tracked_id")
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    position = (
        await _load_open_position(session, tracked.id) if tracked else None
    )
    if tracked is None or position is None:
        await _expired(message, state, t)
        return

    await _perform_sell(
        message, state, session, tracked, position, value, fx, t
    )


@router.callback_query(F.data.startswith("asset:alert:"))
async def alert_menu(
    callback: CallbackQuery, session, user, t: Lang
) -> None:
    await safe_answer(callback)
    tracked_id = _callback_id(callback)
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    if tracked is None:
        await edit_or_send(callback, t("common.expired"), kb.back_to_assets(t))
        return

    text = _alert_menu_text(tracked, t)
    await edit_or_send(callback, text, kb.alert_config(t, tracked.id))


@router.callback_query(F.data.startswith("alertcfg:target:"))
async def alert_set_target(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    t: Lang,
) -> None:
    await safe_answer(callback)
    tracked_id = _callback_id(callback)
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    if tracked is None:
        await edit_or_send(callback, t("common.expired"), kb.back_to_assets(t))
        return

    await state.set_state(AssetAlert.waiting_target)
    await state.set_data({"tracked_id": tracked.id})
    await edit_or_send(
        callback,
        t("assets.alert.prompt_target", currency=tracked.asset.currency),
        _alert_prompt_keyboard(tracked.id, t),
    )


@router.callback_query(F.data.startswith("alertcfg:pct:"))
async def alert_set_pct(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    t: Lang,
) -> None:
    await safe_answer(callback)
    tracked_id = _callback_id(callback)
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    if tracked is None:
        await edit_or_send(callback, t("common.expired"), kb.back_to_assets(t))
        return

    await state.set_state(AssetAlert.waiting_pct)
    await state.set_data({"tracked_id": tracked.id})
    await edit_or_send(
        callback,
        t("assets.alert.prompt_pct"),
        _alert_prompt_keyboard(tracked.id, t),
    )


@router.callback_query(F.data.startswith("alertcfg:off:"))
async def alert_off(
    callback: CallbackQuery, session, user, t: Lang
) -> None:
    await safe_answer(callback)
    tracked_id = _callback_id(callback)
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    if tracked is None:
        await edit_or_send(callback, t("common.expired"), kb.back_to_assets(t))
        return

    tracked.alerts_enabled = False
    tracked.alert_direction = None
    tracked.target_price = None
    tracked.target_change_pct = None
    tracked.alert_reference_price = None
    tracked.alert_armed = True
    await session.commit()

    text = t("assets.alert.off_done") + "\n\n" + _alert_menu_text(tracked, t)
    await edit_or_send(callback, text, kb.alert_config(t, tracked.id))


@router.message(AssetAlert.waiting_target, F.text)
async def alert_target_text(
    message: Message,
    state: FSMContext,
    session,
    user,
    price_service: PriceService,
    t: Lang,
) -> None:
    value = _positive(parse_decimal(message.text))
    if value is None:
        await message.answer(
            t("add.invalid_price"),
            reply_markup=_alert_prompt_keyboard(None, t),
        )
        return

    data = await state.get_data()
    tracked_id = data.get("tracked_id")
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    if tracked is None:
        await _expired(message, state, t)
        return

    quote = await price_service.get_quote(session, tracked.asset)
    if quote.price is None:
        await message.answer(
            t("add.price_failed"),
            reply_markup=_alert_prompt_keyboard(tracked.id, t),
        )
        return

    tracked.alerts_enabled = True
    tracked.alert_direction = "above" if value >= quote.price else "below"
    tracked.target_price = value
    tracked.target_change_pct = None
    tracked.alert_reference_price = None
    tracked.alert_armed = True
    await session.commit()
    await state.clear()

    text = t("assets.alert.set") + "\n\n" + _alert_menu_text(tracked, t)
    await message.answer(
        text, reply_markup=kb.alert_config(t, tracked.id)
    )


@router.message(AssetAlert.waiting_pct, F.text)
async def alert_pct_text(
    message: Message,
    state: FSMContext,
    session,
    user,
    price_service: PriceService,
    t: Lang,
) -> None:
    raw = parse_decimal(message.text)
    if raw is None or raw == 0 or abs(raw) > Decimal("1000"):
        await message.answer(
            t("add.invalid_pct"),
            reply_markup=_alert_prompt_keyboard(None, t),
        )
        return

    data = await state.get_data()
    tracked_id = data.get("tracked_id")
    tracked = await _load_tracked(session, user, tracked_id) if tracked_id else None
    if tracked is None:
        await _expired(message, state, t)
        return

    quote = await price_service.get_quote(session, tracked.asset)
    if quote.price is None:
        await message.answer(
            t("add.price_failed"),
            reply_markup=_alert_prompt_keyboard(tracked.id, t),
        )
        return

    tracked.alerts_enabled = True
    tracked.alert_direction = "pct_up" if raw > 0 else "pct_down"
    tracked.target_change_pct = abs(raw)
    tracked.alert_reference_price = quote.price
    tracked.target_price = None
    tracked.alert_armed = True
    await session.commit()
    await state.clear()

    text = t("assets.alert.set") + "\n\n" + _alert_menu_text(tracked, t)
    await message.answer(
        text, reply_markup=kb.alert_config(t, tracked.id)
    )


async def _perform_sell(
    event: Message | CallbackQuery,
    state: FSMContext,
    session,
    tracked: TrackedAsset,
    position: Position,
    sell_price: Decimal,
    fx: FxService,
    t: Lang,
) -> None:
    trade = calc_unrealized(
        buy_price=position.buy_price,
        quantity=position.quantity,
        buy_fee_total=position.buy_fee_total,
        sell_fee_pct=position.sell_fee_pct,
        current_price=sell_price,
    )
    fx_now = await fx.rub_rate(tracked.asset.currency)
    close_position(position, sell_price, fx_now)
    await session.commit()
    await state.clear()

    pnl_text = format_money(trade.pnl, tracked.asset.currency, signed=True)
    text = (
        t("assets.sell.done_title")
        + "\n\n"
        + t(
            "assets.sell.done",
            pnl=pnl_text,
            pct=format_pct(trade.pnl_pct),
            proceeds=format_money(
                trade.net_value, tracked.asset.currency
            ),
        )
    )
    markup = keyboard(
        [
            [button(t("assets.btn.open_card"), f"asset:card:{tracked.id}")],
            [button(t("menu.main"), "menu:main")],
        ]
    )
    if isinstance(event, CallbackQuery):
        await edit_or_send(event, text, markup)
    else:
        await event.answer(text, reply_markup=markup)


def _sell_preview_text(
    tracked: TrackedAsset,
    position: Position,
    sell_price: Decimal,
    t: Lang,
) -> str:
    currency = tracked.asset.currency
    trade = calc_unrealized(
        buy_price=position.buy_price,
        quantity=position.quantity,
        buy_fee_total=position.buy_fee_total,
        sell_fee_pct=position.sell_fee_pct,
        current_price=sell_price,
    )
    pnl_text = (
        f"{format_money(trade.pnl, currency, signed=True)} "
        f"({format_pct(trade.pnl_pct)})"
    )
    return "\n".join(
        [
            t("assets.sell.confirm_title"),
            f"{kind_emoji(tracked.asset.kind)} <b>{safe_name(tracked.asset.name)}</b>",
            "",
            t(
                "assets.sell.line_qty",
                qty=format_qty(position.quantity),
                price=format_money(sell_price, currency),
            ),
            t(
                "assets.sell.fee",
                pct=format_pct(position.sell_fee_pct, signed=False),
                fee=format_money(trade.sell_fee, currency),
            ),
            t(
                "assets.sell.proceeds",
                value=format_money(trade.net_value, currency),
            ),
            t(
                "assets.sell.invested",
                value=format_money(trade.invested, currency),
            ),
            t("assets.sell.pnl", pnl=pnl_text),
        ]
    )


def _alert_menu_text(tracked: TrackedAsset, t: Lang) -> str:
    return "\n\n".join(
        [
            t("assets.alert.title"),
            t(
                "assets.alert.current",
                text=alert_description(
                    tracked, t, tracked.asset.currency
                ),
            ),
        ]
    )


def _callback_id(callback: CallbackQuery) -> int | None:
    try:
        return int(callback.data.rsplit(":", 1)[1])
    except (ValueError, AttributeError):
        return None


def _addpos_back_keyboard(t: Lang, tracked_id: int):
    return keyboard(
        [
            [button(t("common.back"), f"asset:card:{tracked_id}")],
            [button(t("menu.main"), "menu:main")],
        ]
    )


def _addpos_price_keyboard(
    t: Lang, tracked_id: int, market_price: str | None
):
    rows = []
    if market_price:
        rows.append(
            [
                button(
                    t("assets.addpos.market", price=market_price),
                    "addpos:price:market",
                )
            ]
        )
    rows.append([button(t("common.back"), f"asset:card:{tracked_id}")])
    rows.append([button(t("menu.main"), "menu:main")])
    return keyboard(rows)


def _addpos_qty_keyboard(t: Lang, tracked_id: int):
    rows = [
        [
            button(value, f"addpos:qty:{value}")
            for value in kb.QUANTITY_PRESETS
        ],
        [button(t("common.custom"), "addpos:qty:custom")],
        [button(t("common.back"), f"asset:card:{tracked_id}")],
        [button(t("menu.main"), "menu:main")],
    ]
    return keyboard(rows)


def _addpos_fee_keyboard(
    t: Lang, tracked_id: int, default_fee: Decimal
):
    rows = [
        [
            button(
                t(
                    "add.fee_default",
                    pct=format_pct(default_fee, signed=False),
                ),
                "addpos:fee:default",
            )
        ],
        [
            button(f"{value}%", f"addpos:fee:{value}")
            for value in kb.FEE_PRESETS
        ],
        [button(t("common.custom"), "addpos:fee:custom")],
        [button(t("common.back"), f"asset:card:{tracked_id}")],
        [button(t("menu.main"), "menu:main")],
    ]
    return keyboard(rows)


def _sell_prompt_keyboard(tracked_id: int | None, t: Lang):
    rows = []
    if tracked_id is not None:
        rows.append([button(t("common.back"), f"asset:card:{tracked_id}")])
    rows.append([button(t("menu.main"), "menu:main")])
    return keyboard(rows)


def _alert_prompt_keyboard(tracked_id: int | None, t: Lang):
    rows = []
    if tracked_id is not None:
        rows.append([button(t("common.back"), f"asset:alert:{tracked_id}")])
    rows.append([button(t("menu.main"), "menu:main")])
    return keyboard(rows)
