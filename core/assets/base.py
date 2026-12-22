from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from time import monotonic
from typing import Any

import httpx

from core.enums import AssetKind
from core.timeutil import utcnow


class ProviderError(Exception):
    """Источник цены временно недоступен или ответил ошибкой."""


class AssetNotFound(ProviderError):
    """Актив не найден у провайдера."""


class RateLimited(ProviderError):
    """Провайдер ограничил частоту запросов."""


class UnsupportedInput(ProviderError):
    """Ввод пользователя не соответствует формату провайдера."""


@dataclass(slots=True)
class AssetRef:
    kind: AssetKind
    external_id: str
    symbol: str
    name: str
    currency: str
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class AssetInfo:
    kind: AssetKind
    external_id: str
    symbol: str
    name: str
    currency: str
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_ref(cls, ref: AssetRef) -> "AssetInfo":
        return cls(
            kind=ref.kind,
            external_id=ref.external_id,
            symbol=ref.symbol,
            name=ref.name,
            currency=ref.currency,
            meta=dict(ref.meta),
        )

    @classmethod
    def from_model(cls, asset) -> "AssetInfo":  # noqa: ANN001
        return cls(
            kind=AssetKind(asset.kind),
            external_id=asset.external_id,
            symbol=asset.symbol,
            name=asset.name,
            currency=asset.currency,
            meta=dict(asset.meta or {}),
        )


@dataclass(slots=True)
class PriceQuote:
    price: Decimal
    currency: str
    change_24h_abs: Decimal | None = None
    change_24h_pct: Decimal | None = None
    market_state: str | None = None
    source: str = ""
    name: str | None = None
    fetched_at: datetime = field(default_factory=utcnow)


def ref_to_dict(ref: AssetRef) -> dict[str, Any]:
    return {
        "kind": ref.kind.value,
        "external_id": ref.external_id,
        "symbol": ref.symbol,
        "name": ref.name,
        "currency": ref.currency,
        "meta": dict(ref.meta),
    }


def ref_from_dict(data: dict[str, Any]) -> AssetRef:
    return AssetRef(
        kind=AssetKind(data["kind"]),
        external_id=data["external_id"],
        symbol=data["symbol"],
        name=data["name"],
        currency=data["currency"],
        meta=dict(data.get("meta") or {}),
    )


class BaseProvider(ABC):
    kind: AssetKind
    ttl: timedelta = timedelta(minutes=5)
    history_interval: timedelta = timedelta(hours=1)
    source_name: str = ""
    default_sell_fee_pct: Decimal = Decimal("0")
    max_concurrency: int = 4
    # Общий минимальный интервал между запросами к одному источнику.
    # Защищает от 429/403, когда проверяется сразу много активов.
    min_request_interval: float = 0.0

    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http = http
        self._semaphore = asyncio.Semaphore(self.max_concurrency)
        self._rate_lock = asyncio.Lock()
        self._next_request_at = 0.0

    async def _throttle(self) -> None:
        if self.min_request_interval <= 0:
            return
        async with self._rate_lock:
            now = monotonic()
            if self._next_request_at > now:
                await asyncio.sleep(self._next_request_at - now)
            self._next_request_at = monotonic() + self.min_request_interval

    async def resolve(self, text: str) -> AssetRef | None:
        return None

    async def search(self, query: str, limit: int = 8) -> list[AssetRef]:
        return []

    @abstractmethod
    async def get_quote(self, asset: AssetInfo) -> PriceQuote:
        raise NotImplementedError

    async def _get(self, url: str, **kwargs) -> httpx.Response:  # noqa: ANN003
        """GET с повторами на 429/5xx/сетевые ошибки. 4xx возвращает как есть."""
        async with self._semaphore:
            delay = 0.6
            last_error: Exception | None = None

            for attempt in range(3):
                await self._throttle()
                try:
                    response = await self.http.get(url, **kwargs)
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    last_error = exc
                    if attempt == 2:
                        break
                    await asyncio.sleep(delay)
                    delay *= 2
                    continue

                if response.status_code == 429:
                    retry_after = response.headers.get("Retry-After")
                    try:
                        sleep_for = float(retry_after) if retry_after else delay
                    except ValueError:
                        sleep_for = delay
                    if attempt == 2:
                        raise RateLimited(f"{self.kind.value}: HTTP 429")
                    await asyncio.sleep(min(max(sleep_for, 0.5), 10))
                    delay *= 2
                    continue

                if response.status_code >= 500:
                    if attempt == 2:
                        raise ProviderError(
                            f"{self.kind.value}: HTTP {response.status_code}"
                        )
                    await asyncio.sleep(delay)
                    delay *= 2
                    continue

                return response

            raise ProviderError(
                f"{self.kind.value}: {last_error or 'request failed'}"
            )
