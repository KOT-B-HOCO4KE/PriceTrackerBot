from __future__ import annotations

import html
import re
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import quote, unquote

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
from core.utils import parse_decimal

LISTING_RE = re.compile(
    r"steamcommunity\.com/market/listings/(\d+)/([^/?#]+)", re.IGNORECASE
)
NAME_CACHE_TTL = timedelta(hours=6)


class SteamProvider(BaseProvider):
    """Предметы Steam Market через неофициальный market API."""

    kind = AssetKind.STEAM
    ttl = timedelta(minutes=10)
    history_interval = timedelta(hours=1)
    source_name = "Steam Market"
    default_sell_fee_pct = Decimal("13")
    max_concurrency = 2
    min_request_interval = 2.0

    PRICE_URL = "https://steamcommunity.com/market/priceoverview/"
    SEARCH_URL = "https://steamcommunity.com/market/search/render/"
    LISTING_URL = "https://steamcommunity.com/market/listings/{appid}/{name}"

    def __init__(self, http) -> None:  # noqa: ANN001
        super().__init__(http)
        self._name_cache: dict[str, tuple[datetime, str | None]] = {}

    async def resolve(self, text: str) -> AssetRef | None:
        match = LISTING_RE.search(text)
        if not match:
            return None
        appid = match.group(1)
        hash_name = unquote(match.group(2))
        display_name = await self._fetch_display_name(appid, hash_name)
        return self._make_ref(
            appid=appid,
            hash_name=hash_name,
            name=display_name or hash_name,
        )

    async def search(self, query: str, limit: int = 8) -> list[AssetRef]:
        response = await self._get(
            self.SEARCH_URL,
            params={
                "query": query,
                "start": 0,
                "count": limit,
                "search_descriptions": 0,
                "sort_column": "popular",
                "sort_dir": "desc",
                "appid": 730,
                "norender": 1,
                "currency": 5,
            },
            headers={"Accept-Language": "ru-RU,ru;q=0.9,en;q=0.5"},
        )
        if response.status_code != 200:
            raise ProviderError(f"Steam search HTTP {response.status_code}")

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("Steam search вернул не JSON") from exc

        results: list[AssetRef] = []
        for item in payload.get("results") or []:
            hash_name = item.get("hash_name")
            if not hash_name:
                continue
            appid = (item.get("asset_description") or {}).get("app_id") or 730
            results.append(
                self._make_ref(
                    appid=str(appid),
                    hash_name=str(hash_name),
                    name=str(item.get("name") or hash_name),
                )
            )
        return results

    async def get_quote(self, asset: AssetInfo) -> PriceQuote:
        meta = asset.meta or {}
        appid = str(meta.get("appid") or "730")
        hash_name = meta.get("market_hash_name")
        if not hash_name:
            _, _, hash_name = asset.external_id.partition(":")
        if not hash_name:
            raise AssetNotFound("Steam: не указано название предмета")
        hash_name = str(hash_name)

        response = await self._get(
            self.PRICE_URL,
            params={
                "appid": appid,
                "currency": 5,
                "market_hash_name": hash_name,
            },
            headers={"Accept-Language": "ru-RU,ru;q=0.9,en;q=0.5"},
        )
        if response.status_code != 200:
            raise ProviderError(f"Steam HTTP {response.status_code}")

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("Steam вернул не JSON") from exc

        if not payload.get("success"):
            raise AssetNotFound(f"Steam: нет данных для {hash_name}")

        price = parse_decimal(payload.get("lowest_price")) or parse_decimal(
            payload.get("median_price")
        )
        if price is None or price <= 0:
            raise AssetNotFound(f"Steam: нет цены для {hash_name}")

        display_name = asset.name
        if not display_name or display_name == hash_name:
            fetched_name = await self._fetch_display_name(appid, hash_name)
            if fetched_name:
                display_name = fetched_name

        return PriceQuote(
            price=price,
            currency="RUB",
            source="Steam Market",
            name=display_name or hash_name,
        )

    async def _fetch_display_name(
        self, appid: str, hash_name: str
    ) -> str | None:
        key = f"{appid}:{hash_name}"
        cached = self._name_cache.get(key)
        if cached is not None and utcnow() - cached[0] < NAME_CACHE_TTL:
            return cached[1]

        display_name: str | None = None
        try:
            response = await self._get(
                self.LISTING_URL.format(
                    appid=appid, name=quote(hash_name, safe="")
                ),
                headers={"Accept-Language": "ru-RU,ru;q=0.9,en;q=0.5"},
            )
            if response.status_code == 200:
                display_name = self._extract_name_from_html(
                    response.text[:200_000]
                )
        except ProviderError:
            display_name = None

        self._name_cache[key] = (utcnow(), display_name)
        return display_name

    @staticmethod
    def _extract_name_from_html(head: str) -> str | None:
        match = re.search(
            r"<title>(.*?)</title>", head, re.IGNORECASE | re.DOTALL
        )
        if not match:
            match = re.search(
                r'<meta[^>]+property=["\']og:title["\'][^>]+'
                r'content=["\']([^"\']+)',
                head,
                re.IGNORECASE,
            )
        if not match:
            return None

        name = html.unescape(match.group(1)).strip()
        prefix = "Steam Community Market :: Listings for "
        if name.startswith(prefix):
            name = name[len(prefix) :]

        for separator in (" — ", " – ", " - "):
            head_part, _, tail = name.rpartition(separator)
            if head_part and "steam" in tail.lower():
                name = head_part
                break
        return name.strip() or None

    def _make_ref(self, *, appid: str, hash_name: str, name: str) -> AssetRef:
        return AssetRef(
            kind=AssetKind.STEAM,
            external_id=f"{appid}:{hash_name}",
            symbol=name,
            name=name,
            currency="RUB",
            meta={"appid": appid, "market_hash_name": hash_name},
        )
