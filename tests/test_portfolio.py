import asyncio
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from bot.i18n import I18n
from bot.render import render_portfolio
from core.assets.base import BaseProvider, PriceQuote
from core.db.models import Asset, Position, TrackedAsset, User
from core.db.session import create_engine, create_session_factory, init_db
from core.services.portfolio_service import PortfolioService, close_position
from core.services.price_service import PriceService

ROOT = Path(__file__).resolve().parents[1]


class FakeCryptoProvider(BaseProvider):
    kind = "crypto"  # type: ignore[assignment]
    ttl = timedelta(minutes=5)
    history_interval = timedelta(hours=1)

    async def get_quote(self, asset):  # noqa: ANN001
        return PriceQuote(
            price=Decimal("120"),
            currency="RUB",
            change_24h_abs=Decimal("5"),
            change_24h_pct=Decimal("4.35"),
            source="test",
        )


class FakeRegistry:
    def __init__(self, provider) -> None:
        self.provider = provider

    def get(self, kind):  # noqa: ANN001
        return self.provider


class FakeFx:
    async def rub_rate(self, currency):  # noqa: ANN001
        return Decimal("1")


def test_portfolio_snapshot_and_render():
    async def scenario() -> None:
        engine = create_engine("sqlite+aiosqlite:///:memory:")
        await init_db(engine)
        session_factory = create_session_factory(engine)

        async with session_factory() as session:
            session.add(User(id=1, timezone="Europe/Moscow"))
            asset = Asset(
                kind="crypto",
                external_id="TEST/RUB",
                symbol="TEST",
                name="Test asset",
                currency="RUB",
                meta={},
            )
            session.add(asset)
            await session.flush()

            tracked = TrackedAsset(user_id=1, asset_id=asset.id)
            session.add(tracked)
            await session.flush()

            session.add(
                Position(
                    user_id=1,
                    tracked_asset_id=tracked.id,
                    buy_price=Decimal("100"),
                    quantity=Decimal("2"),
                    buy_fee_pct=Decimal("0.5"),
                    buy_fee_total=Decimal("1"),
                    sell_fee_pct=Decimal("1"),
                )
            )
            await session.commit()

            price_service = PriceService(
                FakeRegistry(FakeCryptoProvider(None))
            )
            portfolio_service = PortfolioService(price_service, FakeFx())

            snapshot = await portfolio_service.build_snapshot(session, 1)
            assert snapshot.invested_base == Decimal("201")
            assert snapshot.current_value_base == Decimal("240")
            # 240 − 1% комиссии продажи − 201 = 36.60
            assert snapshot.unrealized_base == Decimal("36.60")
            assert snapshot.realized_base == Decimal("0")
            assert snapshot.total_base == Decimal("36.60")

            t = I18n(ROOT / "locales").lang("ru")
            pages = render_portfolio(
                snapshot,
                t,
                "Europe/Moscow",
                title=t("portfolio.title"),
            )
            text = "\n".join(pages)
            assert "Портфель" in text
            assert "36,60" in text
            assert "Test asset" in text
            assert "Цена за 1 шт.: 120 ₽" in text
            assert "Разница за 1 шт.: +20 ₽ (+20%)" in text

        await engine.dispose()

    asyncio.run(scenario())


def test_close_position_fixes_realized_profit():
    position = Position(
        user_id=1,
        tracked_asset_id=1,
        buy_price=Decimal("100"),
        quantity=Decimal("2"),
        buy_fee_total=Decimal("1"),
        sell_fee_pct=Decimal("1"),
        buy_fx_rate=Decimal("1"),
    )

    realized = close_position(position, Decimal("120"), Decimal("1"))

    assert realized == Decimal("36.60")
    assert position.status == "closed"
    assert position.sell_price == Decimal("120")
    assert position.sell_fee_abs == Decimal("2.40")
    assert position.realized_pnl == Decimal("36.60")
    assert position.realized_pnl_base == Decimal("36.60")
    assert position.closed_at is not None
