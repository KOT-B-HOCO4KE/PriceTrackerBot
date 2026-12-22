from dataclasses import dataclass
from decimal import Decimal

HUNDRED = Decimal("100")


def _percent(part: Decimal, base: Decimal) -> Decimal:
    if base == 0:
        return Decimal("0")
    return part / base * HUNDRED


@dataclass(frozen=True, slots=True)
class TradePnl:
    """Результат расчёта позиции. Все суммы — в валюте актива."""

    invested: Decimal
    gross_value: Decimal
    sell_fee: Decimal
    net_value: Decimal
    pnl: Decimal
    pnl_pct: Decimal


def calc_unrealized(
    *,
    buy_price: Decimal,
    quantity: Decimal,
    buy_fee_total: Decimal,
    sell_fee_pct: Decimal,
    current_price: Decimal,
) -> TradePnl:
    invested = buy_price * quantity + buy_fee_total
    gross_value = current_price * quantity
    sell_fee = gross_value * sell_fee_pct / HUNDRED
    net_value = gross_value - sell_fee
    pnl = net_value - invested
    return TradePnl(
        invested=invested,
        gross_value=gross_value,
        sell_fee=sell_fee,
        net_value=net_value,
        pnl=pnl,
        pnl_pct=_percent(pnl, invested),
    )


def calc_realized(
    *,
    buy_price: Decimal,
    quantity: Decimal,
    buy_fee_total: Decimal,
    sell_price: Decimal,
    sell_fee_pct: Decimal,
) -> TradePnl:
    return calc_unrealized(
        buy_price=buy_price,
        quantity=quantity,
        buy_fee_total=buy_fee_total,
        sell_fee_pct=sell_fee_pct,
        current_price=sell_price,
    )


def evaluate_alert(
    *,
    direction: str | None,
    price: Decimal | None,
    target_price: Decimal | None = None,
    target_change_pct: Decimal | None = None,
    reference_price: Decimal | None = None,
) -> bool:
    """Проверяет, выполнено ли условие алерта.

    direction: above | below | pct_up | pct_down.
    Для pct_* reference_price — цена на момент настройки алерта.
    """
    if price is None or not direction:
        return False

    if direction == "above":
        return target_price is not None and price >= target_price
    if direction == "below":
        return target_price is not None and price <= target_price
    if direction in ("pct_up", "pct_down"):
        if target_change_pct is None or reference_price is None or reference_price == 0:
            return False
        change_pct = (price - reference_price) / reference_price * HUNDRED
        if direction == "pct_up":
            return change_pct >= target_change_pct
        return change_pct <= -target_change_pct
    return False
