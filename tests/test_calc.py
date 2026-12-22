from decimal import Decimal

from core.calc import calc_realized, calc_unrealized, evaluate_alert


def test_unrealized_counts_buy_and_sell_fees():
    trade = calc_unrealized(
        buy_price=Decimal("100"),
        quantity=Decimal("10"),
        buy_fee_total=Decimal("5"),
        sell_fee_pct=Decimal("1"),
        current_price=Decimal("120"),
    )

    assert trade.invested == Decimal("1005")
    assert trade.gross_value == Decimal("1200")
    assert trade.sell_fee == Decimal("12")
    assert trade.net_value == Decimal("1188")
    assert trade.pnl == Decimal("183")
    assert trade.pnl_pct.quantize(Decimal("0.01")) == Decimal("18.21")


def test_realized_profit_is_fixed_at_sale_price():
    trade = calc_realized(
        buy_price=Decimal("100"),
        quantity=Decimal("2"),
        buy_fee_total=Decimal("0"),
        sell_price=Decimal("150"),
        sell_fee_pct=Decimal("1"),
    )

    assert trade.invested == Decimal("200")
    assert trade.net_value == Decimal("297")
    assert trade.pnl == Decimal("97")
    assert trade.pnl_pct == Decimal("48.5")


def test_zero_invested_does_not_divide_by_zero():
    trade = calc_unrealized(
        buy_price=Decimal("0"),
        quantity=Decimal("1"),
        buy_fee_total=Decimal("0"),
        sell_fee_pct=Decimal("0"),
        current_price=Decimal("10"),
    )
    assert trade.pnl_pct == Decimal("0")


def test_alert_target_above_and_below():
    assert evaluate_alert(
        direction="above",
        price=Decimal("101"),
        target_price=Decimal("100"),
    )
    assert not evaluate_alert(
        direction="above",
        price=Decimal("99"),
        target_price=Decimal("100"),
    )
    assert evaluate_alert(
        direction="below",
        price=Decimal("99"),
        target_price=Decimal("100"),
    )


def test_alert_percent_uses_reference_price():
    assert evaluate_alert(
        direction="pct_up",
        price=Decimal("110"),
        target_change_pct=Decimal("10"),
        reference_price=Decimal("100"),
    )
    assert not evaluate_alert(
        direction="pct_up",
        price=Decimal("105"),
        target_change_pct=Decimal("10"),
        reference_price=Decimal("100"),
    )
    assert evaluate_alert(
        direction="pct_down",
        price=Decimal("90"),
        target_change_pct=Decimal("10"),
        reference_price=Decimal("100"),
    )
    assert not evaluate_alert(
        direction="pct_down",
        price=Decimal("100"),
        target_change_pct=Decimal("10"),
        reference_price=None,
    )


def test_alert_without_price_never_triggers():
    assert not evaluate_alert(
        direction="above",
        price=None,
        target_price=Decimal("1"),
    )
