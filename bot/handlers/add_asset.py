from __future__ import annotations

import logging
from decimal import Decimal

from aiogram import F, Router
from aiogram.enums import ChatAction
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy import func, select

from bot import keyboards as kb
from bot.formatting import format_money, format_qty, safe_name
from bot.i18n import Lang
from bot.keyboards import button, keyboard
from bot.render import alert_description, kind_emoji, render_preview
from bot.ui import edit_or_send, safe_answer
from core.assets.base import (
    AssetInfo,
    AssetNotFound,
    ProviderError,
    UnsupportedInput,
    ref_from_dict,
    ref_to_dict,
)
from core.assets.registry import ProviderRegistry
from core.assets.resolver import Resolver
from core.db.models import Asset, Position, TrackedAsset
from core.enums import AssetKind
from core.services.fx import FxService
from core.utils import clamp_text, parse_decimal

log = logging.getLogger(__name__)
router = Router(name="add_asset")

MAX_VALUE = Decimal("1000000000000000")


class AddAsset(StatesGroup):
    waiting_query = State()
    results = State()
    preview = State()
    buy_price = State()
    buy_qty = State()
    buy_fee = State()
    alert = State()
    alert_target = State()
    alert_pct = State()


async def _typing(event: Message | CallbackQuery) -> None:
    try:
        chat_id = (
            event.message.chat.id
            if isinstance(event, CallbackQuery) and isinstance(event.message, Message)
            else event.chat.id
            if isinstance(event, Message)
            else None
        )
        if chat_id is not None:
            await event.bot.send_chat_action(chat_id, ChatAction.TYPING)
    except Exception:
        pass


async def _reply(
    event: Message | CallbackQuery, text: str, markup=None  # noqa: ANN001
) -> None:
    if isinstance(event, CallbackQuery):
        await edit_or_send(event, text, markup)
    else:
        await event.answer(text, reply_markup=markup)


async def _expired(
    event: Message | CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await state.clear()
    await _reply(event, t("common.expired"), kb.main_menu(t))


def _positive(value: Decimal | None) -> Decimal | None:
    if value is None or value <= 0 or value > MAX_VALUE:
        return None
    return value


def _valid_fee(value: Decimal | None) -> Decimal | None:
    if value is None or value < 0 or value > Decimal("100"):
        return None
    return value


async def _show_preview(
    event: Message | CallbackQuery,
    state: FSMContext,
    ref,
    registry: ProviderRegistry,
    user,
    t: Lang,
) -> None:  # noqa: ANN001
    await _typing(event)
    try:
        provider = registry.get(ref.kind)
        quote = await provider.get_quote(AssetInfo.from_ref(ref))
    except AssetNotFound as exc:
        log.info("Актив не найден у провайдера %s: %s", ref.symbol, exc)
        await _reply(event, t("add.not_found"), kb.prompt_keyboard(t))
        return
    except ProviderError as exc:
        log.info("Не удалось получить цену для превью %s: %s", ref.symbol, exc)
        await _reply(event, t("add.price_failed"), kb.prompt_keyboard(t))
        return

    if quote.currency:
        ref.currency = quote.currency
    if quote.name:
        ref.name = quote.name

    await state.set_state(AddAsset.preview)
    await state.set_data(
        {
            "ref": ref_to_dict(ref),
            "quote_price": str(quote.price),
            "quote_currency": quote.currency,
        }
    )
    text = render_preview(
        name=ref.name,
        symbol=ref.symbol,
        quote=quote,
        t=t,
        timezone_name=user.timezone,
    )
    await _reply(event, text, kb.preview_keyboard(t))


async def _finalize_add(
    event: Message | CallbackQuery,
    state: FSMContext,
    session,
    user,
    registry: ProviderRegistry,
    fx: FxService,
    config,
    t: Lang,
) -> None:  # noqa: ANN001
    data = await state.get_data()
    ref_data = data.get("ref")
    if not ref_data:
        await _expired(event, state, t)
        return

    ref = ref_from_dict(ref_data)

    buy_price: Decimal | None = None
    buy_quantity: Decimal | None = None
    buy_fee_pct: Decimal | None = None
    if data.get("mode") == "buy":
        try:
            buy_price = Decimal(data["buy_price"])
            buy_quantity = Decimal(data["buy_quantity"])
            buy_fee_pct = Decimal(data.get("buy_fee_pct") or "0")
        except (KeyError, ArithmeticError):
            await state.clear()
            await _reply(event, t("common.expired"), kb.main_menu(t))
            return

    existing = await session.scalar(
        select(TrackedAsset)
        .join(Asset, TrackedAsset.asset_id == Asset.id)
        .where(
            TrackedAsset.user_id == user.id,
            Asset.kind == ref.kind.value,
            Asset.external_id == ref.external_id,
            TrackedAsset.is_deleted.is_(False),
        )
    )
    if existing is not None:
        has_position = bool(
            await session.scalar(
                select(func.count(Position.id)).where(
                    Position.tracked_asset_id == existing.id,
                    Position.status == "open",
                )
            )
        )
        await state.clear()
        await _reply(
            event,
            t("add.already"),
            kb.asset_card(t, existing.id, has_position),
        )
        return

    active_count = await session.scalar(
        select(func.count(TrackedAsset.id)).where(
            TrackedAsset.user_id == user.id,
            TrackedAsset.is_deleted.is_(False),
        )
    )
    if active_count is not None and active_count >= config.max_assets_per_user:
        await state.clear()
        await _reply(
            event,
            t("add.limit", limit=config.max_assets_per_user),
            kb.main_menu(t),
        )
        return

    asset = await session.scalar(
        select(Asset).where(
            Asset.kind == ref.kind.value,
            Asset.external_id == ref.external_id,
        )
    )
    if asset is None:
        asset = Asset(
            kind=ref.kind.value,
            external_id=ref.external_id,
            symbol=ref.symbol,
            name=ref.name,
            currency=ref.currency,
            meta=dict(ref.meta),
        )
        session.add(asset)
        await session.flush()
    else:
        asset.symbol = ref.symbol or asset.symbol
        asset.name = ref.name or asset.name
        asset.currency = ref.currency or asset.currency
        if ref.meta:
            asset.meta = {**(asset.meta or {}), **ref.meta}

    tracked = TrackedAsset(user_id=user.id, asset_id=asset.id, is_deleted=False)

    alert = data.get("alert") or {}
    if alert.get("type") == "target" and alert.get("target_price"):
        tracked.alerts_enabled = True
        tracked.alert_direction = alert.get("direction")
        tracked.target_price = Decimal(alert["target_price"])
    elif alert.get("type") == "pct" and alert.get("pct"):
        tracked.alerts_enabled = True
        tracked.alert_direction = alert.get("direction")
        tracked.target_change_pct = Decimal(alert["pct"])
        tracked.alert_reference_price = Decimal(alert["reference"])

    session.add(tracked)
    await session.flush()

    position_line = None
    if (
        data.get("mode") == "buy"
        and buy_price is not None
        and buy_quantity is not None
        and buy_fee_pct is not None
    ):
        fee_total = buy_price * buy_quantity * buy_fee_pct / Decimal("100")
        provider = registry.get(asset.kind)
        sell_fee_pct = (
            provider.default_sell_fee_pct
            if provider.default_sell_fee_pct > 0
            else buy_fee_pct
        )
        fx_rate = await fx.rub_rate(asset.currency)
        session.add(
            Position(
                user_id=user.id,
                tracked_asset_id=tracked.id,
                buy_price=buy_price,
                quantity=buy_quantity,
                buy_fee_pct=buy_fee_pct,
                buy_fee_total=fee_total,
                sell_fee_pct=sell_fee_pct,
                buy_fx_rate=fx_rate,
            )
        )
        position_line = t(
            "add.saved.position",
            qty=format_qty(buy_quantity),
            price=format_money(buy_price, asset.currency),
            invested=format_money(
                buy_price * buy_quantity + fee_total, asset.currency
            ),
        )

    await session.commit()
    await state.clear()

    lines = [
        t("add.saved"),
        "",
        f"{kind_emoji(asset.kind)} <b>{safe_name(asset.name)}</b>",
        position_line or t("add.saved.watch"),
    ]
    if tracked.alerts_enabled:
        lines.append(
            t(
                "add.saved.alert",
                alert=alert_description(tracked, t, asset.currency),
            )
        )
    else:
        lines.append(t("add.saved.no_alert"))

    markup = keyboard(
        [
            [button(t("assets.btn.open_card"), f"asset:card:{tracked.id}")],
            [
                button(t("menu.add"), "menu:add"),
                button(t("menu.main"), "menu:main"),
            ],
        ]
    )
    await _reply(event, "\n".join(lines), markup)


async def _ask_alert(
    event: Message | CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await state.set_state(AddAsset.alert)
    if isinstance(event, CallbackQuery):
        await edit_or_send(event, t("add.alert.title"), kb.alerts(t))
    else:
        await event.answer(t("add.alert.title"), reply_markup=kb.alerts(t))


async def _ask_quantity(
    event: Message | CallbackQuery, t: Lang
) -> None:
    if isinstance(event, CallbackQuery):
        await edit_or_send(event, t("add.ask_qty"), kb.quantities(t))
    else:
        await event.answer(t("add.ask_qty"), reply_markup=kb.quantities(t))


async def _ask_fee(
    event: Message | CallbackQuery, t: Lang, user
) -> None:  # noqa: ANN001
    markup = kb.fees(t, user.default_fee_pct)
    if isinstance(event, CallbackQuery):
        await edit_or_send(event, t("add.ask_fee"), markup)
    else:
        await event.answer(t("add.ask_fee"), reply_markup=markup)


@router.callback_query(F.data == "menu:add")
async def add_start(callback: CallbackQuery, state: FSMContext, t: Lang) -> None:
    await safe_answer(callback)
    await state.clear()
    await edit_or_send(callback, t("add.choose_kind.title"), kb.add_kinds(t))


@router.callback_query(F.data.startswith("addkind:"))
async def choose_kind(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    kind = callback.data.split(":", 1)[1]
    await state.clear()

    if kind == "currency":
        await edit_or_send(callback, t("add.choose_pair.title"), kb.popular_pairs(t))
        return

    if kind not in {item.value for item in AssetKind} and kind != "auto":
        await edit_or_send(callback, t("common.expired"), kb.main_menu(t))
        return

    await state.set_state(AddAsset.waiting_query)
    await state.update_data(kind=kind)

    if kind == "crypto":
        await edit_or_send(
            callback, t("add.prompt.crypto"), kb.popular_crypto(t)
        )
    elif kind == "stock":
        await edit_or_send(
            callback, t("add.prompt.stock"), kb.popular_stocks(t)
        )
    elif kind == "steam":
        await edit_or_send(
            callback, t("add.prompt.steam"), kb.prompt_keyboard(t)
        )
    elif kind == "wb":
        await edit_or_send(
            callback, t("add.prompt.wb"), kb.prompt_keyboard(t)
        )
    else:
        await edit_or_send(
            callback, t("add.prompt.auto"), kb.prompt_keyboard(t)
        )


@router.callback_query(F.data.startswith("addcustom:"))
async def custom_kind(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    kind = callback.data.split(":", 1)[1]
    await state.clear()
    await state.set_state(AddAsset.waiting_query)
    await state.update_data(kind=kind)

    prompts = {
        "currency": "add.prompt.currency",
        "crypto": "add.prompt.crypto",
        "stock": "add.prompt.stock",
    }
    prompt_key = prompts.get(kind, "add.prompt.auto")
    await edit_or_send(callback, t(prompt_key), kb.prompt_keyboard(t))


@router.callback_query(F.data.startswith("addpair:"))
async def add_pair(
    callback: CallbackQuery,
    state: FSMContext,
    registry: ProviderRegistry,
    user,
    t: Lang,
) -> None:
    await safe_answer(callback)
    pair = callback.data.split(":", 1)[1]
    ref = await registry.get(AssetKind.CURRENCY).resolve(pair)
    if ref is None:
        await edit_or_send(callback, t("add.invalid_pair"), kb.prompt_keyboard(t))
        return
    await _show_preview(callback, state, ref, registry, user, t)


@router.callback_query(F.data.startswith("addsym:"))
async def add_symbol(
    callback: CallbackQuery,
    state: FSMContext,
    registry: ProviderRegistry,
    user,
    t: Lang,
) -> None:
    await safe_answer(callback)
    parts = callback.data.split(":", 2)
    if len(parts) != 3:
        await _expired(callback, state, t)
        return
    kind, raw = parts[1], parts[2]
    try:
        provider = registry.get(kind)
        ref = await provider.resolve(raw)
    except (ProviderError, ValueError) as exc:
        log.info("Не удалось распознать %s: %s", raw, exc)
        ref = None
    if ref is None:
        await edit_or_send(callback, t("add.not_found"), kb.prompt_keyboard(t))
        return
    await _show_preview(callback, state, ref, registry, user, t)


async def _show_search_results(
    message: Message,
    state: FSMContext,
    results: list,
    t: Lang,
) -> None:
    await state.set_state(AddAsset.results)
    await state.update_data(
        results=[ref_to_dict(item) for item in results]
    )
    labels = [
        clamp_text(
            f"{item.name} · {item.symbol}"
            if item.symbol and item.symbol != item.name
            else item.name,
            55,
        )
        for item in results
    ]
    await message.answer(
        t("add.search_results"),
        reply_markup=kb.search_results(t, labels),
    )


@router.message(AddAsset.waiting_query, F.text)
async def handle_query(
    message: Message,
    state: FSMContext,
    registry: ProviderRegistry,
    resolver: Resolver,
    user,
    t: Lang,
) -> None:
    data = await state.get_data()
    kind = data.get("kind")
    if not kind:
        await _expired(message, state, t)
        return

    text = (message.text or "").strip()
    if not text:
        return

    await _typing(message)

    try:
        if kind == "auto":
            ref = await resolver.resolve_auto(text)
            if ref is None:
                await message.answer(
                    t("add.auto_not_recognized"),
                    reply_markup=kb.prompt_keyboard(t),
                )
                return
        else:
            provider = registry.get(kind)

            if kind == "stock":
                results = await provider.search(text, limit=8)
                if not results:
                    await message.answer(
                        t("add.not_found"),
                        reply_markup=kb.prompt_keyboard(t),
                    )
                    return
                if len(results) == 1:
                    ref = results[0]
                else:
                    await _show_search_results(
                        message, state, results, t
                    )
                    return
            else:
                ref = await provider.resolve(text)

                # В разделе «Валюта» разрешаем и криптопары вроде BTC/USDT.
                if ref is None and kind == "currency":
                    ref = await registry.get(AssetKind.CRYPTO).resolve(text)

                if ref is None:
                    if kind == "currency":
                        await message.answer(
                            t("add.invalid_pair"),
                            reply_markup=kb.prompt_keyboard(t),
                        )
                        return
                    if kind == "wb":
                        await message.answer(
                            t("add.wb_not_found"),
                            reply_markup=kb.prompt_keyboard(t),
                        )
                        return

                    results = await provider.search(text, limit=8)
                    if not results:
                        await message.answer(
                            t("add.not_found"),
                            reply_markup=kb.prompt_keyboard(t),
                        )
                        return
                    await _show_search_results(
                        message, state, results, t
                    )
                    return
    except UnsupportedInput:
        await message.answer(
            t("add.unsupported_link"), reply_markup=kb.prompt_keyboard(t)
        )
        return
    except ProviderError as exc:
        log.info("Ошибка поиска %s: %s", text, exc)
        await message.answer(
            t("error.provider"), reply_markup=kb.prompt_keyboard(t)
        )
        return

    await _show_preview(message, state, ref, registry, user, t)


@router.callback_query(F.data.startswith("addres:"))
async def choose_result(
    callback: CallbackQuery,
    state: FSMContext,
    registry: ProviderRegistry,
    user,
    t: Lang,
) -> None:
    await safe_answer(callback)
    try:
        index = int(callback.data.rsplit(":", 1)[1])
    except ValueError:
        await _expired(callback, state, t)
        return

    data = await state.get_data()
    results = data.get("results") or []
    if index < 0 or index >= len(results):
        await _expired(callback, state, t)
        return

    ref = ref_from_dict(results[index])
    await _show_preview(callback, state, ref, registry, user, t)


@router.callback_query(F.data == "add:other")
async def other_result(callback: CallbackQuery, state: FSMContext, t: Lang) -> None:
    await safe_answer(callback)
    await state.clear()
    await edit_or_send(callback, t("add.choose_kind.title"), kb.add_kinds(t))


@router.callback_query(F.data == "add:cancel")
async def cancel_add(callback: CallbackQuery, state: FSMContext, t: Lang) -> None:
    await safe_answer(callback)
    await state.clear()
    await edit_or_send(
        callback,
        t("common.cancelled") + "\n\n" + t("start.greeting"),
        kb.main_menu(t),
    )


@router.callback_query(F.data == "add:mode:watch")
async def mode_watch(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    data = await state.get_data()
    if not data.get("ref"):
        await _expired(callback, state, t)
        return
    data["mode"] = "watch"
    await state.set_data(data)
    await _ask_alert(callback, state, t)


@router.callback_query(F.data == "add:mode:buy")
async def mode_buy(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    data = await state.get_data()
    if not data.get("ref") or not data.get("quote_price"):
        await _expired(callback, state, t)
        return
    data["mode"] = "buy"
    await state.set_data(data)
    await state.set_state(AddAsset.buy_price)

    price = Decimal(data["quote_price"])
    currency = data.get("quote_currency") or ""
    await edit_or_send(
        callback,
        t("add.ask_price", currency=currency),
        kb.market_price(t, format_money(price, currency)),
    )


@router.callback_query(F.data == "add:price:market")
async def market_price(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    data = await state.get_data()
    if not data.get("quote_price"):
        await _expired(callback, state, t)
        return
    data["buy_price"] = data["quote_price"]
    await state.set_data(data)
    await state.set_state(AddAsset.buy_qty)
    await _ask_quantity(callback, t)


@router.message(AddAsset.buy_price, F.text)
async def buy_price_text(
    message: Message, state: FSMContext, t: Lang
) -> None:
    value = _positive(parse_decimal(message.text))
    if value is None:
        await message.answer(
            t("add.invalid_price"), reply_markup=kb.cancel_only(t)
        )
        return

    data = await state.get_data()
    data["buy_price"] = str(value)
    await state.set_data(data)
    await state.set_state(AddAsset.buy_qty)
    await _ask_quantity(message, t)


@router.callback_query(F.data.startswith("add:qty:"))
async def quantity_preset(
    callback: CallbackQuery, state: FSMContext, user, t: Lang
) -> None:
    await safe_answer(callback)
    raw = callback.data.split(":", 2)[2]
    if raw == "custom":
        await state.set_state(AddAsset.buy_qty)
        await edit_or_send(callback, t("add.ask_qty"), kb.cancel_only(t))
        return

    value = _positive(parse_decimal(raw))
    if value is None:
        await edit_or_send(callback, t("add.invalid_qty"), kb.cancel_only(t))
        return

    data = await state.get_data()
    data["buy_quantity"] = str(value)
    await state.set_data(data)
    await state.set_state(AddAsset.buy_fee)
    await _ask_fee(callback, t, user)


@router.message(AddAsset.buy_qty, F.text)
async def buy_qty_text(
    message: Message, state: FSMContext, user, t: Lang
) -> None:
    value = _positive(parse_decimal(message.text))
    if value is None:
        await message.answer(
            t("add.invalid_qty"), reply_markup=kb.cancel_only(t)
        )
        return

    data = await state.get_data()
    data["buy_quantity"] = str(value)
    await state.set_data(data)
    await state.set_state(AddAsset.buy_fee)
    await _ask_fee(message, t, user)


@router.callback_query(F.data.startswith("add:fee:"))
async def fee_preset(
    callback: CallbackQuery, state: FSMContext, user, t: Lang
) -> None:
    await safe_answer(callback)
    raw = callback.data.split(":", 2)[2]
    if raw == "custom":
        await state.set_state(AddAsset.buy_fee)
        await edit_or_send(callback, t("add.ask_fee"), kb.cancel_only(t))
        return

    value = (
        _valid_fee(user.default_fee_pct)
        if raw == "default"
        else _valid_fee(parse_decimal(raw))
    )
    if value is None:
        await edit_or_send(callback, t("add.invalid_fee"), kb.cancel_only(t))
        return

    data = await state.get_data()
    data["buy_fee_pct"] = str(value)
    await state.set_data(data)
    await _ask_alert(callback, state, t)


@router.message(AddAsset.buy_fee, F.text)
async def buy_fee_text(
    message: Message, state: FSMContext, t: Lang
) -> None:
    value = _valid_fee(parse_decimal(message.text))
    if value is None:
        await message.answer(
            t("add.invalid_fee"), reply_markup=kb.cancel_only(t)
        )
        return

    data = await state.get_data()
    data["buy_fee_pct"] = str(value)
    await state.set_data(data)
    await _ask_alert(message, state, t)


@router.callback_query(F.data == "add:alert:target")
async def alert_target(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    data = await state.get_data()
    if not data.get("ref"):
        await _expired(callback, state, t)
        return
    await state.set_state(AddAsset.alert_target)
    await edit_or_send(
        callback,
        t("add.alert.prompt_target", currency=data.get("quote_currency") or ""),
        kb.cancel_only(t),
    )


@router.callback_query(F.data == "add:alert:pct:custom")
async def alert_pct_custom(
    callback: CallbackQuery, state: FSMContext, t: Lang
) -> None:
    await safe_answer(callback)
    data = await state.get_data()
    if not data.get("ref"):
        await _expired(callback, state, t)
        return
    await state.set_state(AddAsset.alert_pct)
    await edit_or_send(
        callback, t("add.alert.prompt_pct"), kb.cancel_only(t)
    )


@router.callback_query(F.data == "add:alert:skip")
async def alert_skip(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    registry: ProviderRegistry,
    fx: FxService,
    config,
    t: Lang,
) -> None:
    await safe_answer(callback)
    data = await state.get_data()
    data["alert"] = None
    await state.set_data(data)
    await _finalize_add(
        callback, state, session, user, registry, fx, config, t
    )


@router.callback_query(F.data.startswith("add:alert:pct:"))
async def alert_pct_preset(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    registry: ProviderRegistry,
    fx: FxService,
    config,
    t: Lang,
) -> None:
    await safe_answer(callback)
    parts = callback.data.split(":")
    if len(parts) != 5:
        await _expired(callback, state, t)
        return
    direction, raw_pct = parts[3], parts[4]
    value = _positive(parse_decimal(raw_pct))
    data = await state.get_data()
    reference = data.get("quote_price")
    if value is None or not reference:
        await _expired(callback, state, t)
        return

    data["alert"] = {
        "type": "pct",
        "direction": f"pct_{direction}",
        "pct": str(value),
        "reference": str(Decimal(reference)),
    }
    await state.set_data(data)
    await _finalize_add(
        callback, state, session, user, registry, fx, config, t
    )


@router.message(AddAsset.alert_target, F.text)
async def alert_target_text(
    message: Message,
    state: FSMContext,
    session,
    user,
    registry: ProviderRegistry,
    fx: FxService,
    config,
    t: Lang,
) -> None:
    value = _positive(parse_decimal(message.text))
    if value is None:
        await message.answer(
            t("add.invalid_price"), reply_markup=kb.cancel_only(t)
        )
        return

    data = await state.get_data()
    reference = data.get("quote_price")
    if not reference:
        await _expired(message, state, t)
        return
    current = Decimal(reference)
    data["alert"] = {
        "type": "target",
        "direction": "above" if value >= current else "below",
        "target_price": str(value),
    }
    await state.set_data(data)
    await _finalize_add(
        message, state, session, user, registry, fx, config, t
    )


@router.message(AddAsset.alert_pct, F.text)
async def alert_pct_text(
    message: Message,
    state: FSMContext,
    session,
    user,
    registry: ProviderRegistry,
    fx: FxService,
    config,
    t: Lang,
) -> None:
    raw = parse_decimal(message.text)
    if raw is None or raw == 0 or abs(raw) > Decimal("1000"):
        await message.answer(
            t("add.invalid_pct"), reply_markup=kb.cancel_only(t)
        )
        return

    data = await state.get_data()
    reference = data.get("quote_price")
    if not reference:
        await _expired(message, state, t)
        return

    data["alert"] = {
        "type": "pct",
        "direction": "pct_up" if raw > 0 else "pct_down",
        "pct": str(abs(raw)),
        "reference": str(Decimal(reference)),
    }
    await state.set_data(data)
    await _finalize_add(
        message, state, session, user, registry, fx, config, t
    )
