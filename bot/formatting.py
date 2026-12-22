from __future__ import annotations

import html
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from bot.i18n import Lang
from core.timeutil import in_timezone
from core.utils import clamp_text

CURRENCY_SYMBOLS = {
    "RUB": "₽",
    "RUR": "₽",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "CNY": "¥",
    "JPY": "¥",
    "KZT": "₸",
    "BYN": "Br",
    "UAH": "₴",
    "TRY": "₺",
    "CHF": "Fr",
    "USDT": "USDT",
    "USDC": "USDC",
    "BTC": "BTC",
    "ETH": "ETH",
}


def currency_symbol(currency: str | None) -> str:
    raw = currency or ""
    minor = {"GBp": "p.", "GBX": "p.", "ZAc": "c", "ILA": "ag."}
    if raw in minor:
        return minor[raw]
    code = raw.upper()
    return CURRENCY_SYMBOLS.get(code, code)


def format_number(value: Decimal, places: int = 2, signed: bool = False) -> str:
    quantizer = Decimal(1).scaleb(-places)
    rounded = value.copy_abs().quantize(quantizer, rounding=ROUND_HALF_UP)
    text = f"{rounded:,.{places}f}".replace(",", " ").replace(".", ",")

    # 0,00000000 -> 0; 100,00 -> 100.
    whole, separator, fraction = text.rpartition(",")
    if separator and fraction and set(fraction) == {"0"}:
        text = whole

    if rounded == 0:
        return text
    if signed:
        return f"{'+' if value >= 0 else '-'}{text}"
    return f"{'-' if value < 0 else ''}{text}"


def price_places(value: Decimal | None) -> int:
    if value is None:
        return 2
    absolute = abs(value)
    if absolute >= Decimal("1"):
        return 2
    if absolute >= Decimal("0.01"):
        return 4
    if absolute >= Decimal("0.0001"):
        return 6
    return 8


def format_money(
    value: Decimal | None,
    currency: str | None,
    *,
    signed: bool = False,
    places: int | None = None,
) -> str:
    if value is None:
        return "—"
    digits = price_places(value) if places is None else places
    symbol = currency_symbol(currency)
    number = format_number(value, digits, signed=signed)
    return f"{number} {symbol}".strip()


def format_pct(value: Decimal | None, *, signed: bool = True) -> str:
    if value is None:
        return "—"
    return f"{format_number(value, 2, signed=signed)}%"


def format_qty(value: Decimal | None) -> str:
    if value is None:
        return "—"
    text = f"{value:,.8f}".replace(",", " ").replace(".", ",")
    text = text.rstrip("0").rstrip(",")
    return text or "0"


def format_change(
    change_abs: Decimal | None,
    change_pct: Decimal | None,
    currency: str | None,
) -> str:
    if change_abs is None and change_pct is None:
        return "—"
    if change_pct is None:
        return format_money(change_abs, currency, signed=True)
    if change_pct > 0:
        arrow = "▲"
    elif change_pct < 0:
        arrow = "▼"
    else:
        arrow = "➖"
    parts = []
    if change_abs is not None:
        parts.append(format_money(change_abs, currency, signed=True))
    parts.append(format_pct(change_pct))
    return f"{arrow} {' '.join(parts)}"


def format_time(value: datetime | None, timezone_name: str) -> str:
    if value is None:
        return "—"
    return in_timezone(value, timezone_name).strftime("%H:%M")


def safe_name(value: str | None, limit: int = 80) -> str:
    return html.escape(clamp_text(value or "", limit))


def quote_marker(quote, t: Lang, timezone_name: str) -> str:  # noqa: ANN001
    if quote.unavailable:
        return f" · {t('common.unavailable')}"
    notes: list[str] = []
    if quote.stale and quote.fetched_at is not None:
        notes.append(
            "⚠️ " + t("common.stale", time=format_time(quote.fetched_at, timezone_name))
        )
    if quote.market_state == "closed":
        notes.append(t("common.market_closed"))
    return (" · " + " · ".join(notes)) if notes else ""


def dual_money(
    asset_value: Decimal | None,
    base_value: Decimal | None,
    currency: str | None,
) -> str:
    if asset_value is None:
        return "—"
    if base_value is None or (currency or "").upper() == "RUB":
        return format_money(asset_value, currency)
    return (
        f"{format_money(asset_value, currency)} "
        f"({format_money(base_value, 'RUB')})"
    )
