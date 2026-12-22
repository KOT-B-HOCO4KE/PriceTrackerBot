from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from core.assets.base import (
    AssetInfo,
    AssetRef,
    BaseProvider,
    PriceQuote,
    ProviderError,
)
from core.enums import CRYPTO_CODES, AssetKind
from core.timeutil import utcnow

log = logging.getLogger(__name__)

MOSCOW_TZ = ZoneInfo("Europe/Moscow")


class CurrencyPairProvider(BaseProvider):
    """Фиатные пары через курсы ЦБ РФ, с запасным источником open.er-api.com."""

    kind = AssetKind.CURRENCY
    ttl = timedelta(hours=1)
    history_interval = timedelta(hours=1)
    source_name = "CBR"
    max_concurrency = 2
    min_request_interval = 0.5

    CBR_URL = "https://www.cbr.ru/scripts/XML_daily.asp"
    ER_API_URL = "https://open.er-api.com/v6/latest/USD"
    PAIR_RE = re.compile(r"^([A-Za-z]{3})\s*[/\-]?\s*([A-Za-z]{3})$")
    ALIASES = {"RUR": "RUB", "RUB": "RUB"}

    def __init__(self, http) -> None:  # noqa: ANN001
        super().__init__(http)
        self._cbr_cache: dict[str, tuple[datetime, dict[str, Decimal]]] = {}
        self._er_cache: tuple[datetime, dict[str, Decimal]] | None = None
        self._lock = asyncio.Lock()

    async def resolve(self, text: str) -> AssetRef | None:
        normalized = text.strip().upper().replace(" ", "")
        match = self.PAIR_RE.fullmatch(normalized)
        if not match:
            return None

        base = self.ALIASES.get(match.group(1), match.group(1))
        quote = self.ALIASES.get(match.group(2), match.group(2))
        if base == quote:
            return None
        if base in CRYPTO_CODES or quote in CRYPTO_CODES:
            return None

        symbol = f"{base}/{quote}"
        return AssetRef(
            kind=AssetKind.CURRENCY,
            external_id=symbol,
            symbol=symbol,
            name=symbol,
            currency=quote,
        )

    async def get_rub_rate(self, currency: str) -> Decimal:
        """Сколько рублей стоит одна единица валюты."""
        code = self.ALIASES.get(currency.strip().upper(), currency.strip().upper())
        if code == "RUB":
            return Decimal("1")

        today = datetime.now(MOSCOW_TZ).date()
        try:
            rates = await self._cbr_rates(today)
            if code in rates:
                return rates[code]
        except ProviderError:
            pass

        rates = await self._er_rates()
        if code in rates:
            return rates[code]
        raise ProviderError(f"Курс {code} недоступен")

    async def _pair_rate(self, base: str, quote: str) -> Decimal:
        rub_base = await self.get_rub_rate(base)
        rub_quote = await self.get_rub_rate(quote)
        if rub_quote == 0:
            raise ProviderError("Нулевой курс")
        return rub_base / rub_quote

    async def get_quote(self, asset: AssetInfo) -> PriceQuote:
        try:
            base, quote = asset.external_id.split("/", 1)
        except ValueError as exc:
            raise ProviderError("Некорректная валютная пара") from exc

        price = await self._pair_rate(base, quote)

        change_abs: Decimal | None = None
        change_pct: Decimal | None = None
        previous_day = datetime.now(MOSCOW_TZ).date() - timedelta(days=1)
        try:
            previous_rates = await self._cbr_rates(previous_day)
            if base in previous_rates and quote in previous_rates:
                old_price = previous_rates[base] / previous_rates[quote]
                change_abs = price - old_price
                if old_price != 0:
                    change_pct = change_abs / old_price * Decimal("100")
        except (ProviderError, ZeroDivisionError):
            pass

        return PriceQuote(
            price=price,
            currency=quote,
            change_24h_abs=change_abs,
            change_24h_pct=change_pct,
            source="CBR",
            name=f"{base}/{quote}",
        )

    async def _cbr_rates(self, day: date) -> dict[str, Decimal]:
        key = day.isoformat()
        cached = self._cbr_cache.get(key)
        is_today = day == datetime.now(MOSCOW_TZ).date()
        if cached and (not is_today or utcnow() - cached[0] < timedelta(hours=3)):
            return cached[1]

        async with self._lock:
            cached = self._cbr_cache.get(key)
            if cached and (not is_today or utcnow() - cached[0] < timedelta(hours=3)):
                return cached[1]

            response = await self._get(
                self.CBR_URL, params={"date_req": day.strftime("%d/%m/%Y")}
            )
            if response.status_code != 200:
                raise ProviderError(f"CBR HTTP {response.status_code}")

            text = response.content.decode("windows-1251", errors="replace")
            rates = self._parse_cbr(text)
            if not rates:
                raise ProviderError("CBR вернул пустой ответ")
            self._cbr_cache[key] = (utcnow(), rates)
            return rates

    def _parse_cbr(self, text: str) -> dict[str, Decimal]:
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            return {}

        rates: dict[str, Decimal] = {"RUB": Decimal("1")}
        for node in root.findall("Valute"):
            code = (node.findtext("CharCode") or "").strip().upper()
            nominal_text = node.findtext("Nominal") or "1"
            value_text = node.findtext("Value") or ""
            try:
                nominal = Decimal(
                    nominal_text.replace("\xa0", "").replace(" ", "").replace(",", ".")
                )
                value = Decimal(
                    value_text.replace("\xa0", "").replace(" ", "").replace(",", ".")
                )
            except InvalidOperation:
                continue
            if not code or nominal <= 0:
                continue
            rates[code] = value / nominal
        return rates

    async def _er_rates(self) -> dict[str, Decimal]:
        if self._er_cache and utcnow() - self._er_cache[0] < timedelta(hours=3):
            return self._er_cache[1]

        async with self._lock:
            if self._er_cache and utcnow() - self._er_cache[0] < timedelta(hours=3):
                return self._er_cache[1]

            response = await self._get(self.ER_API_URL)
            if response.status_code != 200:
                raise ProviderError(f"ER-API HTTP {response.status_code}")
            payload = response.json()
            raw_rates = payload.get("rates") or {}
            try:
                rub_per_usd = Decimal(str(raw_rates["RUB"]))
            except (KeyError, InvalidOperation) as exc:
                raise ProviderError("ER-API: нет курса RUB") from exc

            rates: dict[str, Decimal] = {"RUB": Decimal("1"), "USD": rub_per_usd}
            for code, raw in raw_rates.items():
                try:
                    per_usd = Decimal(str(raw))
                except InvalidOperation:
                    continue
                if per_usd > 0:
                    rates[code.upper()] = rub_per_usd / per_usd

            self._er_cache = (utcnow(), rates)
            return rates
