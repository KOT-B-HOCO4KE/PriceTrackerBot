from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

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

WB_LINK_RE = re.compile(
    r"(?:wildberries\.ru|wb\.ru)/catalog/(\d+)", re.IGNORECASE
)
DIGITS_RE = re.compile(r"^\d{5,12}$")

# Диапазоны vol -> номер basket-хоста для старых томов.
# Для vol >= 2190 работает формула: 15 + (vol - 2190) // 216.
BASKET_RANGES: tuple[tuple[int, int, int], ...] = (
    (0, 143, 1),
    (144, 287, 2),
    (288, 431, 3),
    (432, 719, 4),
    (720, 1007, 5),
    (1008, 1061, 6),
    (1062, 1115, 7),
    (1116, 1169, 8),
    (1170, 1313, 9),
    (1314, 1601, 10),
    (1602, 1655, 11),
    (1656, 1919, 12),
    (1920, 2045, 13),
    (2046, 2189, 14),
)

BASKET_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
}


class WildberriesProvider(BaseProvider):
    """Товары Wildberries через card.wb.ru и резервный CDN basket-*.wbbasket.ru."""

    kind = AssetKind.WB
    ttl = timedelta(minutes=30)
    # Для маркетплейса историю пишем реже, чем для биржевых активов.
    history_interval = timedelta(hours=6)
    source_name = "Wildberries"
    max_concurrency = 2
    min_request_interval = 2.0

    V4_URL = "https://card.wb.ru/cards/v4/detail"
    V2_URL = "https://card.wb.ru/cards/v2/detail"
    V1_URL = "https://card.wb.ru/cards/detail"
    CARD_CDN_PATH = "ru/card.json"
    PRICE_HISTORY_PATH = "price-history.json"
    CARD_API_BLOCK = timedelta(minutes=15)
    BASKET_BLOCK = timedelta(minutes=15)

    def __init__(self, http) -> None:  # noqa: ANN001
        super().__init__(http)
        self._card_api_blocked_until: datetime | None = None
        self._basket_blocked_until: datetime | None = None
        # vol -> номер basket-хоста, который уже отдал корректный ответ.
        self._basket_hosts: dict[int, int] = {}

    async def resolve(self, text: str) -> AssetRef | None:
        value = text.strip()
        match = WB_LINK_RE.search(value)
        if match:
            nm_id = match.group(1)
        elif DIGITS_RE.fullmatch(value):
            nm_id = value
        else:
            return None

        return AssetRef(
            kind=AssetKind.WB,
            external_id=nm_id,
            symbol=f"WB {nm_id}",
            name=f"WB товар {nm_id}",
            currency="RUB",
            meta={"nm_id": nm_id},
        )

    async def get_quote(self, asset: AssetInfo) -> PriceQuote:
        nm_id = str((asset.meta or {}).get("nm_id") or asset.external_id)
        params = {
            "app_type": 1,
            "curr": "rub",
            "dest": -1257786,
            "nm": nm_id,
        }
        headers = {
            "Origin": "https://www.wildberries.ru",
            "Referer": "https://www.wildberries.ru/",
            "Accept-Language": "ru-RU,ru;q=0.9",
        }

        blocked = (
            self._card_api_blocked_until is not None
            and utcnow() < self._card_api_blocked_until
        )
        card_api_ok = False

        if not blocked:
            for url in (self.V4_URL, self.V2_URL, self.V1_URL):
                try:
                    response = await self._get(
                        url, params=params, headers=headers
                    )
                except ProviderError:
                    continue
                if response.status_code != 200:
                    continue
                card_api_ok = True
                try:
                    payload = response.json()
                except ValueError:
                    continue

                products = self._extract_products(payload)
                product = next(
                    (
                        item
                        for item in products
                        if str(item.get("id")) == str(nm_id)
                    ),
                    products[0] if products else None,
                )
                if not product:
                    continue

                price = self._extract_price(product)
                if price is None or price <= 0:
                    continue

                brand = str(product.get("brand") or "").strip()
                title = str(product.get("name") or "").strip()
                name = " / ".join(
                    part for part in (brand, title) if part
                )

                self._card_api_blocked_until = None
                return PriceQuote(
                    price=price,
                    currency="RUB",
                    source="Wildberries",
                    name=name or asset.name,
                )

            if not card_api_ok:
                self._card_api_blocked_until = (
                    utcnow() + self.CARD_API_BLOCK
                )

        # card.wb.ru часто отдаёт 403 с серверных/VPN-адресов.
        # CDN-каталог доступен шире и содержит название и историю цены.
        try:
            nm_id_int = int(nm_id)
        except ValueError as exc:
            raise AssetNotFound(f"Wildberries: неверный артикул {nm_id}") from exc
        return await self._basket_quote(asset, nm_id_int)

    async def _basket_quote(
        self, asset: AssetInfo, nm_id: int
    ) -> PriceQuote:
        if (
            self._basket_blocked_until is not None
            and utcnow() < self._basket_blocked_until
        ):
            raise ProviderError("Wildberries CDN временно недоступен")

        saw_200 = False
        saw_404 = False
        last_error: Exception | None = None
        candidates = self._basket_host_candidates(nm_id)
        cached_host = self._basket_hosts.get(nm_id // 100000)
        if cached_host in candidates:
            candidates.remove(cached_host)
            candidates.insert(0, cached_host)

        for host in candidates:
            card_url = self._basket_url(host, nm_id, self.CARD_CDN_PATH)
            history_url = self._basket_url(
                host, nm_id, self.PRICE_HISTORY_PATH
            )

            card_response, history_response = await asyncio.gather(
                self._get(card_url, headers=BASKET_HEADERS),
                self._get(history_url, headers=BASKET_HEADERS),
                return_exceptions=True,
            )

            card_status = getattr(card_response, "status_code", None)
            history_status = getattr(history_response, "status_code", None)
            if (
                card_status in (404, 410)
                and history_status in (404, 410)
            ):
                saw_404 = True
            if card_status == 200 or history_status == 200:
                saw_200 = True
            if isinstance(card_response, BaseException):
                last_error = card_response
            if isinstance(history_response, BaseException):
                last_error = history_response

            if history_status != 200:
                continue

            try:
                history_payload = history_response.json()
            except ValueError:
                continue

            parsed = self._parse_price_history(history_payload)
            if parsed is None:
                continue

            price, change_abs, change_pct = parsed
            name = asset.name
            if card_status == 200:
                try:
                    card_payload = card_response.json()
                    fetched_name = card_payload.get("imt_name")
                    if fetched_name:
                        name = str(fetched_name)
                except (ValueError, AttributeError):
                    pass

            self._basket_hosts[nm_id // 100000] = host
            return PriceQuote(
                price=price,
                currency="RUB",
                change_24h_abs=change_abs,
                change_24h_pct=change_pct,
                source="Wildberries CDN",
                name=name,
            )

        if saw_200:
            raise ProviderError("Wildberries: нет цены в CDN-каталоге")
        if saw_404:
            raise AssetNotFound(f"Wildberries: товар {nm_id} не найден")
        # Не повторяем перебор всех CDN-хостов на каждый актив каждые 5 минут.
        self._basket_blocked_until = utcnow() + self.BASKET_BLOCK
        raise ProviderError(
            f"Wildberries CDN недоступен: {last_error or 'unknown error'}"
        )

    @staticmethod
    def _parse_price_history(
        payload: Any,
    ) -> tuple[Decimal, Decimal | None, Decimal | None] | None:
        if not isinstance(payload, list):
            return None

        entries: list[tuple[int, Decimal]] = []
        for item in payload:
            try:
                timestamp = int(item["dt"])
                price = Decimal(str(item["price"]["RUB"])) / Decimal("100")
            except (KeyError, TypeError, ValueError, InvalidOperation):
                continue
            if price > 0:
                entries.append((timestamp, price))

        if not entries:
            return None

        entries.sort(key=lambda entry: entry[0])
        latest_ts, latest_price = entries[-1]
        target = int(utcnow().timestamp()) - 86400

        if latest_ts <= target:
            # Последнее изменение было более суток назад — цена не менялась.
            return latest_price, Decimal("0"), Decimal("0")

        old_price: Decimal | None = None
        for timestamp, price in entries:
            if timestamp <= target:
                old_price = price
            else:
                break

        if old_price is None:
            return latest_price, None, None

        change_abs = latest_price - old_price
        change_pct = change_abs / old_price * Decimal("100")
        return latest_price, change_abs, change_pct

    @staticmethod
    def _basket_host_for_vol(vol: int) -> int:
        for start, end, host in BASKET_RANGES:
            if start <= vol <= end:
                return host
        if vol >= 2190:
            return 15 + (vol - 2190) // 216
        return 1

    @classmethod
    def _basket_host_candidates(cls, nm_id: int) -> list[int]:
        vol = nm_id // 100000
        base = cls._basket_host_for_vol(vol)
        candidates: list[int] = []
        for delta in (0, -1, 1, -2, 2, 3, -3):
            host = base + delta
            if 1 <= host <= 99 and host not in candidates:
                candidates.append(host)
        return candidates

    @staticmethod
    def _basket_url(host: int, nm_id: int, filename: str) -> str:
        vol = nm_id // 100000
        part = nm_id // 1000
        return (
            f"https://basket-{host:02d}.wbbasket.ru/"
            f"vol{vol}/part{part}/{nm_id}/info/{filename}"
        )

    def _extract_products(self, payload: dict) -> list[dict]:
        data = payload.get("data")
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict):
            products = data.get("products")
            if isinstance(products, list):
                return products
        products = payload.get("products")
        return products if isinstance(products, list) else []

    def _extract_price(self, product: dict) -> Decimal | None:
        # В WB цены в копейках: salePriceU/priceU и sizes[].price.*.
        kopecks: list[Decimal] = []
        for field in ("salePriceU", "priceU"):
            value = self._to_decimal(product.get(field))
            if value is not None and value > 0:
                kopecks.append(value)

        for size in product.get("sizes") or []:
            price_block = (size or {}).get("price") or {}
            for field in ("total", "basic", "product"):
                value = self._to_decimal(price_block.get(field))
                if value is not None and value > 0:
                    kopecks.append(value)

        if kopecks:
            return min(kopecks) / Decimal("100")

        # Старое поле salePrice/price — уже в рублях.
        for field in ("salePrice", "price"):
            value = self._to_decimal(product.get(field))
            if value is not None and value > 0:
                return value
        return None

    def _to_decimal(self, value) -> Decimal | None:  # noqa: ANN001
        if value is None or isinstance(value, bool):
            return None
        try:
            return Decimal(str(value))
        except (InvalidOperation, ValueError):
            return None
