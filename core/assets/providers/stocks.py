from __future__ import annotations

import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from core.assets.base import (
    AssetInfo,
    AssetRef,
    AssetNotFound,
    BaseProvider,
    PriceQuote,
    ProviderError,
)
from core.enums import AssetKind

log = logging.getLogger(__name__)

YAHOO_QUOTE_TYPES = {"EQUITY", "ETF"}

# Yahoo для некоторых бирж отдаёт цену в минорных единицах (пенсы, центы).
MINOR_UNITS: dict[str, tuple[str, Decimal]] = {
    "GBp": ("GBP", Decimal("0.01")),
    "GBX": ("GBP", Decimal("0.01")),
    "ZAc": ("ZAR", Decimal("0.01")),
    "ILA": ("ILS", Decimal("0.01")),
}


def normalize_currency_units(currency: str) -> tuple[str, Decimal]:
    """Возвращает (код валюты, множитель к основной единице)."""
    return MINOR_UNITS.get(currency, (currency, Decimal("1")))


def _iss_table(payload: dict, name: str) -> list[dict]:
    block = payload.get(name) or {}
    columns = block.get("columns") or []
    data = block.get("data") or []
    return [dict(zip(columns, row)) for row in data]


def _positive_decimal(value) -> Decimal | None:  # noqa: ANN001
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number > 0 else None


class StockProvider(BaseProvider):
    """Акции: Мосбиржа (ISS) и Yahoo Finance для остальных рынков."""

    kind = AssetKind.STOCK
    ttl = timedelta(minutes=5)
    history_interval = timedelta(hours=1)
    source_name = "MOEX / Yahoo Finance"
    min_request_interval = 0.25

    MOEX_SEARCH = "https://iss.moex.com/iss/securities.json"
    MOEX_QUOTE = (
        "https://iss.moex.com/iss/engines/stock/markets/shares/securities/{ticker}.json"
    )
    YAHOO_SEARCH = "https://query1.finance.yahoo.com/v1/finance/search"
    YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"

    async def resolve(self, text: str) -> AssetRef | None:
        query = text.strip()
        if not query:
            return None
        results = await self.search(query, limit=1)
        return results[0] if results else None

    async def search(self, query: str, limit: int = 8) -> list[AssetRef]:
        query = query.strip()
        if not query:
            return []

        results: list[AssetRef] = []
        try:
            response = await self._get(
                self.MOEX_SEARCH,
                params={"q": query, "iss.meta": "off", "limit": 20},
            )
            if response.status_code == 200:
                for row in _iss_table(response.json(), "securities"):
                    if row.get("is_traded") not in (1, "1"):
                        continue
                    group = str(row.get("group") or "").lower()
                    type_name = str(row.get("type") or "").lower()
                    if group:
                        if group != "stock_shares":
                            continue
                    elif "акци" not in type_name and "share" not in type_name:
                        continue
                    secid = str(row.get("secid") or "").strip().upper()
                    if not secid:
                        continue
                    results.append(
                        AssetRef(
                            kind=AssetKind.STOCK,
                            external_id=f"MOEX:{secid}",
                            symbol=secid,
                            name=str(row.get("shortname") or secid),
                            currency="RUB",
                            meta={"source": "MOEX"},
                        )
                    )
        except (ProviderError, ValueError) as exc:
            log.warning("MOEX search failed: %s", exc)

        try:
            response = await self._get(
                self.YAHOO_SEARCH,
                params={"q": query, "quotesCount": 10, "newsCount": 0},
            )
            if response.status_code == 200:
                payload = response.json()
                for item in payload.get("quotes", []):
                    if item.get("quoteType") not in YAHOO_QUOTE_TYPES:
                        continue
                    symbol = str(item.get("symbol") or "").strip()
                    if not symbol:
                        continue
                    results.append(
                        AssetRef(
                            kind=AssetKind.STOCK,
                            external_id=f"YAHOO:{symbol}",
                            symbol=symbol,
                            name=str(
                                item.get("longname")
                                or item.get("shortname")
                                or symbol
                            ),
                            currency="USD",
                            meta={
                                "source": "YAHOO",
                                "exchange": item.get("exchDisp")
                                or item.get("exchange"),
                            },
                        )
                    )
        except (ProviderError, ValueError) as exc:
            log.warning("Yahoo search failed: %s", exc)

        unique: dict[str, AssetRef] = {}
        for ref in results:
            unique.setdefault(ref.symbol.upper(), ref)

        needle = query.upper()
        ordered = sorted(
            unique.values(),
            key=lambda ref: 0 if ref.symbol.upper() == needle else 1,
        )
        return ordered[:limit]

    async def get_quote(self, asset: AssetInfo) -> PriceQuote:
        source, _, ticker = asset.external_id.partition(":")
        ticker = ticker or asset.symbol
        if source == "MOEX":
            return await self._moex_quote(ticker, asset)
        if source == "YAHOO":
            return await self._yahoo_quote(ticker, asset)
        raise ProviderError(f"Неизвестный источник акции: {source}")

    async def _moex_quote(self, ticker: str, asset: AssetInfo) -> PriceQuote:
        url = self.MOEX_QUOTE.format(ticker=quote(ticker, safe=""))
        response = await self._get(
            url, params={"iss.meta": "off", "iss.only": "securities,marketdata"}
        )
        if response.status_code != 200:
            raise ProviderError(f"MOEX HTTP {response.status_code}")

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("MOEX вернул не JSON") from exc

        securities = _iss_table(payload, "securities")
        market_rows = _iss_table(payload, "marketdata")
        if not securities:
            raise AssetNotFound(f"MOEX: {ticker} не найден")

        ticker_upper = ticker.upper()
        security = next(
            (
                row
                for row in securities
                if str(row.get("SECID") or "").upper() == ticker_upper
            ),
            securities[0],
        )
        name = str(security.get("SHORTNAME") or asset.name or ticker)
        previous = _positive_decimal(security.get("PREVPRICE"))

        candidates = [
            row
            for row in market_rows
            if str(row.get("SECID") or "").upper() == ticker_upper
        ]
        candidates.sort(key=lambda row: 0 if row.get("BOARDID") == "TQBR" else 1)

        price: Decimal | None = None
        price_field = ""
        for row in candidates:
            for field in (
                "LAST",
                "LCURRENTPRICE",
                "MARKETPRICE",
                "MARKETPRICETODAY",
                "WAPRICE",
            ):
                value = _positive_decimal(row.get(field))
                if value is not None:
                    price = value
                    price_field = field
                    break
            if price is not None:
                break

        market_state = "closed"
        if price is None:
            price = previous
        elif price_field in ("LAST", "LCURRENTPRICE"):
            market_state = "open"

        if price is None:
            raise AssetNotFound(f"MOEX: нет цены для {ticker}")

        change_abs = price - previous if previous is not None else None
        change_pct = (
            change_abs / previous * Decimal("100")
            if change_abs is not None and previous
            else None
        )

        return PriceQuote(
            price=price,
            currency="RUB",
            change_24h_abs=change_abs,
            change_24h_pct=change_pct,
            market_state=market_state,
            source="MOEX",
            name=name,
        )

    async def _yahoo_quote(self, ticker: str, asset: AssetInfo) -> PriceQuote:
        url = self.YAHOO_CHART.format(ticker=quote(ticker, safe=""))
        response = await self._get(url, params={"interval": "1d", "range": "5d"})
        if response.status_code == 404:
            raise AssetNotFound(f"Yahoo: {ticker} не найден")
        if response.status_code != 200:
            raise ProviderError(f"Yahoo HTTP {response.status_code}")

        try:
            payload = response.json()
            result = payload["chart"]["result"][0]
            meta = result["meta"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AssetNotFound(f"Yahoo: {ticker} не найден") from exc

        price = _positive_decimal(meta.get("regularMarketPrice"))
        if price is None:
            closes = (
                ((result.get("indicators") or {}).get("quote") or [{}])[0].get(
                    "close"
                )
                or []
            )
            price = next(
                (
                    value
                    for value in reversed(closes)
                    if _positive_decimal(value) is not None
                ),
                None,
            )
            price = _positive_decimal(price)
        if price is None:
            raise AssetNotFound(f"Yahoo: нет цены для {ticker}")

        previous = _positive_decimal(meta.get("chartPreviousClose")) or (
            _positive_decimal(meta.get("previousClose"))
        )

        currency, factor = normalize_currency_units(
            str(meta.get("currency") or asset.currency or "USD")
        )
        if factor != Decimal("1"):
            price *= factor
            if previous is not None:
                previous *= factor

        change_abs = price - previous if previous is not None else None
        change_pct = (
            change_abs / previous * Decimal("100")
            if change_abs is not None and previous
            else None
        )

        return PriceQuote(
            price=price,
            currency=currency,
            change_24h_abs=change_abs,
            change_24h_pct=change_pct,
            market_state=meta.get("marketState"),
            source="Yahoo Finance",
            name=str(meta.get("longName") or meta.get("shortName") or asset.name),
        )
