from decimal import Decimal

from core.assets.providers.wb import WildberriesProvider
from core.timeutil import utcnow


def test_basket_host_mapping():
    assert WildberriesProvider._basket_host_for_vol(92) == 1
    assert WildberriesProvider._basket_host_for_vol(1829) == 12
    assert WildberriesProvider._basket_host_for_vol(3957) == 23
    assert WildberriesProvider._basket_host_for_vol(4779) == 26
    assert WildberriesProvider._basket_host_for_vol(5430) == 30

    candidates = WildberriesProvider._basket_host_candidates(182985406)
    assert candidates[0] == 12
    assert 12 in candidates

    assert (
        WildberriesProvider._basket_url(
            12, 182985406, "price-history.json"
        )
        == "https://basket-12.wbbasket.ru/vol1829/part182985/"
        "182985406/info/price-history.json"
    )


def test_parse_price_history_with_24h_change():
    now = int(utcnow().timestamp())
    payload = [
        {"dt": now - 2 * 86400, "price": {"RUB": 10000}},
        {"dt": now - 3600, "price": {"RUB": 15000}},
    ]

    price, change_abs, change_pct = WildberriesProvider._parse_price_history(
        payload
    )

    assert price == Decimal("150")
    assert change_abs == Decimal("50")
    assert change_pct == Decimal("50")


def test_parse_price_history_when_price_is_stable():
    now = int(utcnow().timestamp())
    payload = [{"dt": now - 3 * 86400, "price": {"RUB": 15000}}]

    price, change_abs, change_pct = WildberriesProvider._parse_price_history(
        payload
    )

    assert price == Decimal("150")
    assert change_abs == Decimal("0")
    assert change_pct == Decimal("0")


def test_parse_price_history_without_older_point():
    now = int(utcnow().timestamp())
    payload = [{"dt": now - 3600, "price": {"RUB": 15000}}]

    price, change_abs, change_pct = WildberriesProvider._parse_price_history(
        payload
    )

    assert price == Decimal("150")
    assert change_abs is None
    assert change_pct is None


def test_parse_price_history_invalid_payload():
    assert WildberriesProvider._parse_price_history({}) is None
    assert WildberriesProvider._parse_price_history([]) is None
    assert (
        WildberriesProvider._parse_price_history(
            [{"dt": "bad", "price": {"RUB": 100}}]
        )
        is None
    )
