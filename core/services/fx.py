from __future__ import annotations

from decimal import Decimal

from core.assets.base import ProviderError
from core.assets.providers.currency import CurrencyPairProvider

BASE_CURRENCY = "RUB"


class FxService:
    """Пересчёт в рубли. Базовая валюта портфеля — RUB."""

    def __init__(self, currency_provider: CurrencyPairProvider) -> None:
        self.currency_provider = currency_provider

    async def rub_rate(self, currency: str) -> Decimal | None:
        code, factor = self._normalize(currency)
        if code == BASE_CURRENCY:
            return Decimal("1") * factor
        try:
            rate = await self.currency_provider.get_rub_rate(code)
        except ProviderError:
            return None
        return rate * factor

    def _normalize(self, currency: str | None) -> tuple[str, Decimal]:
        raw = (currency or "").strip()
        if raw in ("GBp", "GBX"):
            return "GBP", Decimal("0.01")
        if raw == "ZAc":
            return "ZAR", Decimal("0.01")
        if raw == "ILA":
            return "ILS", Decimal("0.01")
        code = raw.upper().replace("RUR", "RUB")
        if code == "USDT":
            code = "USD"
        return code or BASE_CURRENCY, Decimal("1")
