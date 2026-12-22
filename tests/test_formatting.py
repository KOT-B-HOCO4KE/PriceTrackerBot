from decimal import Decimal

from bot.formatting import (
    format_change,
    format_money,
    format_number,
    format_pct,
    format_qty,
)


def test_format_number_ru_style():
    assert format_number(Decimal("1234.5")) == "1 234,50"
    assert format_number(Decimal("-1234.5"), signed=True) == "-1 234,50"
    assert format_number(Decimal("2.345"), 2, signed=True) == "+2,35"


def test_format_money():
    assert format_money(Decimal("1234.5"), "RUB") == "1 234,50 ₽"
    assert format_money(Decimal("0.0123"), "USD") == "0,0123 $"
    assert format_money(Decimal("1234.5"), "GBp") == "1 234,50 p."
    assert format_money(Decimal("0"), "RUB") == "0 ₽"
    assert format_money(Decimal("0.00000000"), "RUB") == "0 ₽"
    assert format_money(Decimal("100.00"), "RUB") == "100 ₽"
    assert format_money(None, "RUB") == "—"


def test_format_pct_and_qty():
    assert format_pct(Decimal("2.345")) == "+2,35%"
    assert format_pct(Decimal("-2.345")) == "-2,35%"
    assert format_pct(Decimal("5"), signed=False) == "5%"
    assert format_pct(Decimal("0")) == "0%"
    assert format_qty(Decimal("1.5000")) == "1,5"
    assert format_qty(Decimal("10")) == "10"


def test_format_change():
    text = format_change(Decimal("29.10"), Decimal("2.34"), "RUB")
    assert text == "▲ +29,10 ₽ +2,34%"
    assert format_change(None, None, "RUB") == "—"
