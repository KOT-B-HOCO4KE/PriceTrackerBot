from __future__ import annotations

import logging
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from core.calc import calc_unrealized
from core.db.models import Asset, Position, TrackedAsset
from core.services.fx import FxService
from core.services.price_service import PriceService, QuoteView
from core.timeutil import utcnow_naive

log = logging.getLogger(__name__)


@dataclass(slots=True)
class PositionView:
    position: Position
    invested: Decimal
    invested_base: Decimal | None
    current_value: Decimal | None
    current_value_base: Decimal | None
    sell_fee: Decimal | None
    net_liquidation: Decimal | None
    pnl: Decimal | None
    pnl_base: Decimal | None
    pnl_pct: Decimal | None
    fx_now: Decimal | None


@dataclass(slots=True)
class LineView:
    tracked: TrackedAsset
    asset: Asset
    quote: QuoteView
    position: PositionView | None


@dataclass(slots=True)
class PortfolioSnapshot:
    lines: list[LineView] = field(default_factory=list)
    invested_base: Decimal = Decimal("0")
    current_value_base: Decimal = Decimal("0")
    unrealized_base: Decimal = Decimal("0")
    realized_base: Decimal = Decimal("0")
    total_base: Decimal = Decimal("0")
    unrealized_pct: Decimal | None = None
    open_positions: int = 0
    watch_count: int = 0
    skipped: int = 0


class PortfolioService:
    def __init__(self, price_service: PriceService, fx: FxService) -> None:
        self.price_service = price_service
        self.fx = fx

    async def build_snapshot(
        self, session: AsyncSession, user_id: int
    ) -> PortfolioSnapshot:
        tracked_rows = (
            await session.scalars(
                select(TrackedAsset)
                .where(
                    TrackedAsset.user_id == user_id,
                    TrackedAsset.is_deleted.is_(False),
                )
                .options(joinedload(TrackedAsset.asset))
                .order_by(TrackedAsset.created_at.asc())
            )
        ).all()

        snapshot = PortfolioSnapshot()
        if not tracked_rows:
            return snapshot

        tracked_ids = [row.id for row in tracked_rows]
        assets = [row.asset for row in tracked_rows]
        quotes = await self.price_service.get_quotes(session, assets)

        positions = (
            await session.scalars(
                select(Position).where(
                    Position.user_id == user_id,
                    Position.status == "open",
                    Position.tracked_asset_id.in_(tracked_ids),
                )
            )
        ).all()
        position_by_tracked = {pos.tracked_asset_id: pos for pos in positions}

        fx_cache: dict[str, Decimal | None] = {}
        for tracked in tracked_rows:
            asset = tracked.asset
            quote = quotes.get(asset.id) or QuoteView(unavailable=True)
            position = position_by_tracked.get(tracked.id)
            fx_now = None
            position_view = None
            if position is not None:
                fx_now = await self._rate(asset.currency, fx_cache)
                position_view = self._build_position_view(
                    position, asset, quote, fx_now
                )
            snapshot.lines.append(
                LineView(
                    tracked=tracked,
                    asset=asset,
                    quote=quote,
                    position=position_view,
                )
            )

        self._aggregate(snapshot)
        snapshot.realized_base = await self._realized_base(session, user_id)
        snapshot.total_base = snapshot.unrealized_base + snapshot.realized_base
        return snapshot

    async def build_line(
        self, session: AsyncSession, tracked: TrackedAsset
    ) -> LineView:
        quote = await self.price_service.get_quote(session, tracked.asset)
        position = await session.scalar(
            select(Position)
            .where(
                Position.tracked_asset_id == tracked.id,
                Position.status == "open",
            )
            .order_by(Position.opened_at.desc())
            .limit(1)
        )
        position_view = None
        if position is not None:
            fx_now = await self.fx.rub_rate(tracked.asset.currency)
            position_view = self._build_position_view(
                position, tracked.asset, quote, fx_now
            )
        return LineView(
            tracked=tracked,
            asset=tracked.asset,
            quote=quote,
            position=position_view,
        )

    async def get_sold_positions(
        self, session: AsyncSession, user_id: int
    ) -> list[Position]:
        return list(
            (
                await session.scalars(
                    select(Position)
                    .where(
                        Position.user_id == user_id,
                        Position.status == "closed",
                    )
                    .options(
                        joinedload(Position.tracked_asset).joinedload(
                            TrackedAsset.asset
                        )
                    )
                    .order_by(Position.closed_at.desc())
                )
            ).all()
        )

    async def _realized_base(
        self, session: AsyncSession, user_id: int
    ) -> Decimal:
        positions = (
            await session.scalars(
                select(Position).where(
                    Position.user_id == user_id,
                    Position.status == "closed",
                )
            )
        ).all()
        return sum(
            (
                position.realized_pnl_base
                for position in positions
                if position.realized_pnl_base is not None
            ),
            Decimal("0"),
        )

    def _aggregate(self, snapshot: PortfolioSnapshot) -> None:
        for line in snapshot.lines:
            if line.position is None:
                snapshot.watch_count += 1
                continue

            snapshot.open_positions += 1
            view = line.position
            missing = (
                view.invested_base is None or view.current_value_base is None
            )
            if missing:
                snapshot.skipped += 1

            if view.invested_base is not None:
                snapshot.invested_base += view.invested_base
            if view.current_value_base is not None:
                snapshot.current_value_base += view.current_value_base
            if view.pnl_base is not None:
                snapshot.unrealized_base += view.pnl_base

        if snapshot.invested_base:
            snapshot.unrealized_pct = (
                snapshot.unrealized_base
                / snapshot.invested_base
                * Decimal("100")
            )

    def _build_position_view(
        self,
        position: Position,
        asset: Asset,
        quote: QuoteView,
        fx_now: Decimal | None,
    ) -> PositionView:
        invested = position.buy_price * position.quantity + position.buy_fee_total
        buy_rate = position.buy_fx_rate
        rate_for_invested = buy_rate if buy_rate is not None else fx_now
        invested_base = (
            invested * rate_for_invested
            if rate_for_invested is not None
            else None
        )

        if quote.price is None:
            return PositionView(
                position=position,
                invested=invested,
                invested_base=invested_base,
                current_value=None,
                current_value_base=None,
                sell_fee=None,
                net_liquidation=None,
                pnl=None,
                pnl_base=None,
                pnl_pct=None,
                fx_now=fx_now,
            )

        trade = calc_unrealized(
            buy_price=position.buy_price,
            quantity=position.quantity,
            buy_fee_total=position.buy_fee_total,
            sell_fee_pct=position.sell_fee_pct,
            current_price=quote.price,
        )

        current_value_base = (
            trade.gross_value * fx_now if fx_now is not None else None
        )
        net_base = (
            trade.net_value * fx_now if fx_now is not None else None
        )
        pnl_base = (
            net_base - invested_base
            if net_base is not None and invested_base is not None
            else None
        )

        return PositionView(
            position=position,
            invested=trade.invested,
            invested_base=invested_base,
            current_value=trade.gross_value,
            current_value_base=current_value_base,
            sell_fee=trade.sell_fee,
            net_liquidation=trade.net_value,
            pnl=trade.pnl,
            pnl_base=pnl_base,
            pnl_pct=trade.pnl_pct,
            fx_now=fx_now,
        )

    async def _rate(
        self, currency: str, cache: dict[str, Decimal | None]
    ) -> Decimal | None:
        key = (currency or "").upper()
        if key not in cache:
            cache[key] = await self.fx.rub_rate(currency)
        return cache[key]


def close_position(
    position: Position, sell_price: Decimal, fx_now: Decimal | None
) -> Decimal:
    """Закрывает позицию и возвращает зафиксированную прибыль в валюте актива."""
    trade = calc_unrealized(
        buy_price=position.buy_price,
        quantity=position.quantity,
        buy_fee_total=position.buy_fee_total,
        sell_fee_pct=position.sell_fee_pct,
        current_price=sell_price,
    )
    position.status = "closed"
    position.sell_price = sell_price
    position.sell_fee_abs = trade.sell_fee
    position.realized_pnl = trade.pnl
    position.closed_at = utcnow_naive()

    rate = position.buy_fx_rate if position.buy_fx_rate is not None else fx_now
    if rate is not None and fx_now is not None:
        invested_base = trade.invested * rate
        proceeds_base = trade.net_value * fx_now
        position.realized_pnl_base = proceeds_base - invested_base
    else:
        position.realized_pnl_base = None
    return trade.pnl
