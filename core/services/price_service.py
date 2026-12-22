from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.assets.base import AssetInfo, PriceQuote, ProviderError
from core.assets.registry import ProviderRegistry
from core.db.models import Asset, LastQuote, PriceHistory
from core.timeutil import as_utc, to_naive_utc, utcnow, utcnow_naive

log = logging.getLogger(__name__)


@dataclass(slots=True)
class QuoteView:
    price: Decimal | None = None
    currency: str | None = None
    change_24h_abs: Decimal | None = None
    change_24h_pct: Decimal | None = None
    fetched_at: datetime | None = None
    stale: bool = False
    unavailable: bool = False
    market_state: str | None = None
    source: str | None = None
    age_seconds: int | None = None


class PriceService:
    def __init__(self, registry: ProviderRegistry) -> None:
        self.registry = registry

    async def get_quote(self, session: AsyncSession, asset: Asset) -> QuoteView:
        views = await self.get_quotes(session, [asset])
        return views.get(asset.id, QuoteView(unavailable=True))

    async def get_quotes(
        self, session: AsyncSession, assets: list[Asset]
    ) -> dict[int, QuoteView]:
        unique = {asset.id: asset for asset in assets if asset.id is not None}
        if not unique:
            return {}

        rows = (
            await session.scalars(
                select(LastQuote).where(LastQuote.asset_id.in_(unique.keys()))
            )
        ).all()
        cached = {row.asset_id: row for row in rows}

        now = utcnow()
        views: dict[int, QuoteView] = {}
        to_refresh: list[Asset] = []

        for asset_id, asset in unique.items():
            provider = self.registry.get(asset.kind)
            row = cached.get(asset_id)
            if row is not None and now - as_utc(row.fetched_at) <= provider.ttl:
                views[asset_id] = self._from_row(row, stale=False, now=now)
            else:
                to_refresh.append(asset)

        results = await asyncio.gather(
            *(self._fetch(asset) for asset in to_refresh),
            return_exceptions=True,
        )

        for asset, result in zip(to_refresh, results):
            provider = self.registry.get(asset.kind)

            if isinstance(result, PriceQuote):
                if result.change_24h_pct is None:
                    await self._fill_change_from_history(
                        session, asset, provider, result
                    )

                row = cached.get(asset.id)
                if row is None:
                    row = LastQuote(
                        asset_id=asset.id,
                        price=result.price,
                        currency=result.currency,
                    )
                    session.add(row)
                    cached[asset.id] = row

                row.price = result.price
                row.currency = result.currency
                row.change_24h_abs = result.change_24h_abs
                row.change_24h_pct = result.change_24h_pct
                row.market_state = result.market_state
                row.source = result.source
                row.fetched_at = to_naive_utc(result.fetched_at)

                if result.currency and result.currency != asset.currency:
                    asset.currency = result.currency
                if result.name and result.name != asset.name:
                    previous_name = asset.name
                    asset.name = result.name
                    if asset.kind == "steam" and asset.symbol == previous_name:
                        asset.symbol = result.name

                await self._maybe_add_history(session, asset, provider, result)
                views[asset.id] = self._from_quote(result)
                continue

            if isinstance(result, ProviderError):
                log.warning(
                    "Не удалось получить цену %s (%s): %s",
                    asset.symbol,
                    asset.kind,
                    result,
                )
            elif isinstance(result, BaseException):
                log.warning(
                    "Ошибка провайдера %s (%s)",
                    asset.symbol,
                    asset.kind,
                    exc_info=(type(result), result, result.__traceback__),
                )

            row = cached.get(asset.id)
            if row is not None:
                views[asset.id] = self._from_row(row, stale=True, now=now)
            else:
                views[asset.id] = QuoteView(unavailable=True)

        await session.flush()
        return views

    async def _fetch(self, asset: Asset) -> PriceQuote:
        try:
            provider = self.registry.get(asset.kind)
            return await provider.get_quote(AssetInfo.from_model(asset))
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"{asset.kind}: {exc}") from exc

    async def _fill_change_from_history(
        self, session: AsyncSession, asset: Asset, provider, quote: PriceQuote
    ) -> None:
        target = utcnow_naive() - timedelta(hours=24)
        history = await session.scalar(
            select(PriceHistory)
            .where(
                PriceHistory.asset_id == asset.id,
                PriceHistory.ts <= target,
            )
            .order_by(PriceHistory.ts.desc())
            .limit(1)
        )
        if history is None:
            return

        tolerance = max(provider.history_interval, timedelta(hours=2))
        if target - history.ts > tolerance or history.price == 0:
            return

        change_abs = quote.price - history.price
        quote.change_24h_abs = change_abs
        quote.change_24h_pct = change_abs / history.price * Decimal("100")

    async def _maybe_add_history(
        self, session: AsyncSession, asset: Asset, provider, quote: PriceQuote
    ) -> None:
        latest = await session.scalar(
            select(func.max(PriceHistory.ts)).where(
                PriceHistory.asset_id == asset.id
            )
        )
        now = utcnow_naive()
        if latest is not None and now - latest < provider.history_interval:
            return
        session.add(
            PriceHistory(
                asset_id=asset.id,
                price=quote.price,
                currency=quote.currency,
                ts=to_naive_utc(quote.fetched_at),
            )
        )

    def _from_row(
        self, row: LastQuote, *, stale: bool, now: datetime
    ) -> QuoteView:
        fetched = as_utc(row.fetched_at)
        age = max(0, int((now - fetched).total_seconds()))
        return QuoteView(
            price=row.price,
            currency=row.currency,
            change_24h_abs=row.change_24h_abs,
            change_24h_pct=row.change_24h_pct,
            fetched_at=row.fetched_at,
            stale=stale,
            unavailable=False,
            market_state=row.market_state,
            source=row.source,
            age_seconds=age,
        )

    def _from_quote(self, quote: PriceQuote) -> QuoteView:
        return QuoteView(
            price=quote.price,
            currency=quote.currency,
            change_24h_abs=quote.change_24h_abs,
            change_24h_pct=quote.change_24h_pct,
            fetched_at=to_naive_utc(quote.fetched_at),
            stale=False,
            unavailable=False,
            market_state=quote.market_state,
            source=quote.source,
            age_seconds=0,
        )
