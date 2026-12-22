import asyncio
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select

from core.assets.base import BaseProvider, PriceQuote, ProviderError
from core.db.models import Asset, LastQuote, User
from core.db.session import create_engine, create_session_factory, init_db
from core.services.price_service import PriceService
from core.timeutil import utcnow_naive


class SequenceProvider(BaseProvider):
    kind = "crypto"  # type: ignore[assignment]
    ttl = timedelta(minutes=5)
    history_interval = timedelta(hours=1)

    def __init__(self) -> None:
        super().__init__(None)
        self.fail = False
        self.price = Decimal("100")
        self.calls = 0

    async def get_quote(self, asset):  # noqa: ANN001
        self.calls += 1
        if self.fail:
            raise ProviderError("source is down")
        return PriceQuote(
            price=self.price,
            currency="RUB",
            source="test",
        )


class FakeRegistry:
    def __init__(self, provider) -> None:
        self.provider = provider

    def get(self, kind):  # noqa: ANN001
        return self.provider


def test_stale_fallback_and_unavailable():
    async def scenario() -> None:
        engine = create_engine("sqlite+aiosqlite:///:memory:")
        await init_db(engine)
        session_factory = create_session_factory(engine)

        async with session_factory() as session:
            session.add(User(id=1))
            asset = Asset(
                kind="crypto",
                external_id="TEST/RUB",
                symbol="TEST",
                name="Test",
                currency="RUB",
                meta={},
            )
            session.add(asset)
            await session.commit()

            provider = SequenceProvider()
            service = PriceService(FakeRegistry(provider))

            views = await service.get_quotes(session, [asset])
            fresh = views[asset.id]
            assert fresh.price == Decimal("100")
            assert fresh.stale is False
            assert fresh.unavailable is False

            # Делаем кэш просроченным и ломаем источник.
            last_quote = await session.scalar(select(LastQuote))
            assert last_quote is not None
            last_quote.fetched_at = utcnow_naive() - timedelta(days=1)
            await session.commit()

            provider.fail = True
            views = await service.get_quotes(session, [asset])
            stale = views[asset.id]
            assert stale.price == Decimal("100")
            assert stale.stale is True
            assert stale.unavailable is False

            # Актив, у которого никогда не было цены.
            unknown = Asset(
                kind="crypto",
                external_id="NONE/RUB",
                symbol="NONE",
                name="None",
                currency="RUB",
                meta={},
            )
            session.add(unknown)
            await session.commit()

            views = await service.get_quotes(session, [unknown])
            unavailable = views[unknown.id]
            assert unavailable.unavailable is True
            assert unavailable.price is None

        await engine.dispose()

    asyncio.run(scenario())
