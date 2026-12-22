import asyncio
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select

from bot.digest import DigestService
from bot.i18n import I18n
from bot.scheduler import SchedulerManager
from core.assets.base import BaseProvider, PriceQuote
from core.db.models import Asset, LastQuote, Position, TrackedAsset, User
from core.db.session import create_engine, create_session_factory, init_db
from core.services.portfolio_service import PortfolioService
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
    def get(self, kind):  # noqa: ANN001
        return FakeCryptoProvider(None)


class FakeFx:
    async def rub_rate(self, currency):  # noqa: ANN001
        return Decimal("1")


class FakeBot:
    def __init__(self) -> None:
        self.messages: list[tuple[int, str]] = []

    async def send_message(self, chat_id, text, reply_markup=None):  # noqa: ANN001
        self.messages.append((chat_id, text))


def test_digest_is_sent_and_price_cache_is_saved():
    async def scenario() -> None:
        engine = create_engine("sqlite+aiosqlite:///:memory:")
        await init_db(engine)
        session_factory = create_session_factory(engine)

        async with session_factory() as session:
            session.add(
                User(id=1, timezone="Europe/Moscow", digest_enabled=True)
            )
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
                    buy_fee_total=Decimal("1"),
                    sell_fee_pct=Decimal("1"),
                )
            )
            await session.commit()

        price_service = PriceService(FakeRegistry())
        portfolio_service = PortfolioService(price_service, FakeFx())
        i18n = I18n(ROOT / "locales")
        digest_service = DigestService(portfolio_service, i18n)
        bot = FakeBot()
        manager = SchedulerManager(
            bot=bot,
            session_factory=session_factory,
            price_service=price_service,
            portfolio_service=portfolio_service,
            digest_service=digest_service,
            i18n=i18n,
        )

        await manager._run_digest(1)

        assert len(bot.messages) >= 1
        chat_id, text = bot.messages[0]
        assert chat_id == 1
        assert "Дайджест" in text
        assert "Test asset" in text
        assert "36,60" in text

        async with session_factory() as session:
            count = await session.scalar(select(func.count(LastQuote.asset_id)))
            assert count == 1

        await engine.dispose()

    asyncio.run(scenario())
