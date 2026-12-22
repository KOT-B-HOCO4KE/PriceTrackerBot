from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from core.assets.base import (
    AssetInfo,
    AssetRef,
    AssetNotFound,
    BaseProvider,
    PriceQuote,
    ProviderError,
)
from core.enums import AssetKind
from core.timeutil import utcnow

log = logging.getLogger(__name__)

PREFERRED_QUOTES = ("USDT", "USDC", "FDUSD", "BTC", "ETH", "BNB", "EUR", "TRY")
POPULAR = ("BTC", "ETH", "SOL", "TON", "XRP", "DOGE", "ADA", "BNB")


class CryptoProvider(BaseProvider):
    """Криптовалютные пары через публичный API Binance."""

    kind = AssetKind.CRYPTO
    ttl = timedelta(minutes=2)
    history_interval = timedelta(hours=1)
    source_name = "Binance"
    max_concurrency = 5
    min_request_interval = 0.1
    API = "https://api.binance.com"

    def __init__(self, http) -> None:  # noqa: ANN001
        super().__init__(http)
        self._symbols: list[dict] | None = None
        self._symbols_at: datetime | None = None
        self._lock = asyncio.Lock()

    async def resolve(self, text: str) -> AssetRef | None:
        pair = self._split_pair(text)
        if pair is None:
            return None
        base, quote = pair

        display_quote = "USD" if quote == "USD" else quote
        market_quote = "USDT" if quote == "USD" else quote
        symbol = f"{base}{market_quote}"
        symbols = await self._load_symbols()
        if symbols and not any(item.get("symbol") == symbol for item in symbols):
            return None

        return AssetRef(
            kind=AssetKind.CRYPTO,
            external_id=f"{base}/{display_quote}",
            symbol=symbol,
            name=f"{base}/{display_quote}",
            currency=display_quote,
            meta={
                "binance_symbol": symbol,
                "base": base,
                "quote": display_quote,
            },
        )

    async def search(self, query: str, limit: int = 8) -> list[AssetRef]:
        needle = query.strip().upper()
        symbols = await self._load_symbols()
        if not symbols:
            refs = [
                await self.resolve(base)
                for base in POPULAR
                if base.startswith(needle)
            ]
            return [ref for ref in refs if ref][:limit]

        candidates: list[tuple[int, str, str]] = []
        for item in symbols:
            base = (item.get("baseAsset") or "").upper()
            quote = (item.get("quoteAsset") or "").upper()
            if quote not in PREFERRED_QUOTES:
                continue
            if not base:
                continue
            if base == needle:
                score = 0
            elif base.startswith(needle):
                score = 1
            elif needle in base:
                score = 2
            else:
                continue
            quote_score = PREFERRED_QUOTES.index(quote)
            candidates.append((score * 10 + quote_score, base, quote))

        candidates.sort()
        results: list[AssetRef] = []
        seen: set[str] = set()
        for _, base, quote in candidates:
            if base in seen:
                continue
            seen.add(base)
            display_quote = "USD" if quote == "USD" else quote
            results.append(
                AssetRef(
                    kind=AssetKind.CRYPTO,
                    external_id=f"{base}/{display_quote}",
                    symbol=f"{base}{quote}",
                    name=f"{base}/{display_quote}",
                    currency=display_quote,
                    meta={
                        "binance_symbol": f"{base}{quote}",
                        "base": base,
                        "quote": display_quote,
                    },
                )
            )
            if len(results) >= limit:
                break
        return results

    async def get_quote(self, asset: AssetInfo) -> PriceQuote:
        symbol = (asset.meta or {}).get("binance_symbol")
        if not symbol:
            symbol = asset.external_id.replace("/", "")

        response = await self._get(
            f"{self.API}/api/v3/ticker/24hr", params={"symbol": symbol}
        )
        if response.status_code == 400:
            raise AssetNotFound(f"Binance: {symbol} не найден")
        if response.status_code != 200:
            raise ProviderError(f"Binance HTTP {response.status_code}")

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("Binance вернул не JSON") from exc

        try:
            price = Decimal(str(payload["lastPrice"]))
            change_abs = Decimal(str(payload.get("priceChange", "0")))
            change_pct = Decimal(str(payload.get("priceChangePercent", "0")))
        except (KeyError, InvalidOperation) as exc:
            raise AssetNotFound(f"Binance: нет цены для {symbol}") from exc

        if price <= 0:
            raise AssetNotFound(f"Binance: нет торгов по {symbol}")

        return PriceQuote(
            price=price,
            currency=asset.currency,
            change_24h_abs=change_abs,
            change_24h_pct=change_pct,
            market_state="24/7",
            source="Binance",
            name=asset.name,
        )

    def _split_pair(self, text: str) -> tuple[str, str] | None:
        normalized = re.sub(r"\s+", "", text.upper()).replace("-", "/").replace("_", "/")
        if not normalized:
            return None
        if "/" in normalized:
            parts = normalized.split("/")
            if len(parts) != 2 or not parts[0] or not parts[1]:
                return None
            return parts[0], parts[1]

        for quote in PREFERRED_QUOTES:
            if normalized.endswith(quote) and len(normalized) > len(quote):
                return normalized[: -len(quote)], quote
        return normalized, "USDT"

    async def _load_symbols(self) -> list[dict]:
        if (
            self._symbols is not None
            and self._symbols_at is not None
            and utcnow() - self._symbols_at < timedelta(hours=12)
        ):
            return self._symbols

        async with self._lock:
            if (
                self._symbols is not None
                and self._symbols_at is not None
                and utcnow() - self._symbols_at < timedelta(hours=12)
            ):
                return self._symbols

            try:
                response = await self._get(f"{self.API}/api/v3/exchangeInfo")
                payload = response.json()
                symbols = [
                    item
                    for item in payload.get("symbols", [])
                    if item.get("status") == "TRADING"
                ]
            except (ProviderError, ValueError) as exc:
                log.warning("Не удалось загрузить список пар Binance: %s", exc)
                symbols = []

            self._symbols = symbols
            self._symbols_at = utcnow()
            return symbols
