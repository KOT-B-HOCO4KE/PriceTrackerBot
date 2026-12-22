import asyncio
from decimal import Decimal

from core.assets.providers.currency import CurrencyPairProvider
from core.assets.providers.steam import SteamProvider
from core.assets.providers.stocks import normalize_currency_units
from core.assets.providers.wb import WildberriesProvider
from core.services.fx import FxService
from core.utils import parse_decimal


def run(coro):
    return asyncio.run(coro)


def test_parse_decimal_formats():
    assert parse_decimal("1 234,56") == Decimal("1234.56")
    assert parse_decimal("$1,234.56") == Decimal("1234.56")
    assert parse_decimal("0.5") == Decimal("0.5")
    assert parse_decimal("-5") == Decimal("-5")
    assert parse_decimal("5%") == Decimal("5")
    assert parse_decimal("1.234.567") == Decimal("1234567")
    assert parse_decimal("abc") is None
    assert parse_decimal("") is None


def test_steam_ruble_price_strings():
    # Именно так Steam отвечает при currency=5.
    assert parse_decimal("2576,84 руб.") == Decimal("2576.84")
    assert parse_decimal("2 576,84 руб.") == Decimal("2576.84")
    assert parse_decimal("2576,84 ₽") == Decimal("2576.84")
    assert parse_decimal("3 099,91 руб.") == Decimal("3099.91")


def test_currency_nominal_from_cbr():
    provider = CurrencyPairProvider(None)
    xml = (
        "<ValCurs>"
        "<Valute><CharCode>USD</CharCode><Nominal>1</Nominal>"
        "<Value>90,5000</Value></Valute>"
        "<Valute><CharCode>JPY</CharCode><Nominal>100</Nominal>"
        "<Value>60,0000</Value></Valute>"
        "</ValCurs>"
    )

    rates = provider._parse_cbr(xml)

    assert rates["RUB"] == Decimal("1")
    assert rates["USD"] == Decimal("90.5")
    # 60 рублей за 100 иен = 0.6 рубля за 1 иену.
    assert rates["JPY"] == Decimal("0.6")


def test_wb_prices_are_kopecks_and_legacy_fields_are_rubles():
    provider = WildberriesProvider(None)

    assert provider._extract_price({"salePriceU": 257684}) == Decimal("2576.84")
    assert provider._extract_price(
        {"sizes": [{"price": {"total": 9900}}]}
    ) == Decimal("99")
    assert provider._extract_price({"salePrice": 1500}) == Decimal("1500")


def test_yahoo_minor_currency_units():
    assert normalize_currency_units("GBp") == ("GBP", Decimal("0.01"))
    assert normalize_currency_units("ZAc") == ("ZAR", Decimal("0.01"))
    assert normalize_currency_units("USD") == ("USD", Decimal("1"))


def test_fx_converts_minor_units():
    class FakeCurrencyProvider:
        async def get_rub_rate(self, code):  # noqa: ANN001
            assert code in ("GBP", "ILS")
            return Decimal("100")

    fx = FxService(FakeCurrencyProvider())

    assert run(fx.rub_rate("GBp")) == Decimal("1.00")
    assert run(fx.rub_rate("GBX")) == Decimal("1.00")
    assert run(fx.rub_rate("ILA")) == Decimal("1.00")
    assert run(fx.rub_rate("GBP")) == Decimal("100")


def test_currency_pair_resolve():
    provider = CurrencyPairProvider(None)

    ref = run(provider.resolve("USD/RUB"))
    assert ref is not None
    assert ref.external_id == "USD/RUB"
    assert ref.currency == "RUB"

    ref = run(provider.resolve("EUR-USD"))
    assert ref is not None
    assert ref.external_id == "EUR/USD"

    assert run(provider.resolve("BTC/USDT")) is None

    ref = run(provider.resolve("USDRUB"))
    assert ref is not None
    assert ref.external_id == "USD/RUB"


def test_wb_resolve_url_and_article():
    provider = WildberriesProvider(None)

    ref = run(
        provider.resolve(
            "https://www.wildberries.ru/catalog/12345678/detail.aspx?targetUrl=GP"
        )
    )
    assert ref is not None
    assert ref.external_id == "12345678"

    ref = run(provider.resolve("98765432"))
    assert ref is not None
    assert ref.external_id == "98765432"

    assert run(provider.resolve("not an article")) is None


def test_steam_resolve_link(monkeypatch):
    provider = SteamProvider(None)

    async def fake_name(appid, hash_name):  # noqa: ANN001
        return "AK-47 | Красная линия"

    monkeypatch.setattr(provider, "_fetch_display_name", fake_name)

    ref = run(
        provider.resolve(
            "https://steamcommunity.com/market/listings/730/"
            "AK-47%20%7C%20Redline%20%28Field-Tested%29"
        )
    )
    assert ref is not None
    assert ref.meta["appid"] == "730"
    assert ref.meta["market_hash_name"].startswith("AK-47")
    assert ref.name == "AK-47 | Красная линия"
    assert ref.symbol == "AK-47 | Красная линия"
    assert run(provider.resolve("AK-47 | Redline")) is None


def test_steam_display_name_extraction():
    provider = SteamProvider(None)

    assert (
        provider._extract_name_from_html(
            "<title>AK-47 | Красная линия — торговая площадка Steam</title>"
        )
        == "AK-47 | Красная линия"
    )
    assert (
        provider._extract_name_from_html(
            "<title>AK-47 | Redline - Steam Community Market</title>"
        )
        == "AK-47 | Redline"
    )
    assert (
        provider._extract_name_from_html(
            '<meta property="og:title" '
            'content="AWP | Asiimov - Steam Community Market">'
        )
        == "AWP | Asiimov"
    )

    ref = provider._make_ref(
        appid="730",
        hash_name="AK-47 | Redline (Field-Tested)",
        name="AK-47 | Красная линия",
    )
    assert ref.name == "AK-47 | Красная линия"
    assert ref.symbol == "AK-47 | Красная линия"
    assert ref.meta["market_hash_name"] == "AK-47 | Redline (Field-Tested)"
