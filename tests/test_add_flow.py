import asyncio
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import select

from bot.handlers.add_asset import _finalize_add
from bot.handlers.my_assets import _finalize_purchase
from bot.i18n import I18n
from core.assets.base import AssetRef, ref_to_dict
from core.db.models import Asset, Position, TrackedAsset, User
from core.db.session import create_engine, create_session_factory, init_db
from core.enums import AssetKind
from core.services.fx import FxService

ROOT = Path(__file__).resolve().parents[1]


class FakeProvider:
    default_sell_fee_pct = Decimal("0")


class FakeRegistry:
    def get(self, kind):  # noqa: ANN001
        return FakeProvider()


class FakeState:
    def __init__(self, data):  # noqa: ANN001
        self.data = dict(data)
        self.state = None

    async def get_data(self):
        return dict(self.data)

    async def set_data(self, data):  # noqa: ANN001
        self.data = dict(data)

    async def update_data(self, **kwargs):
        self.data.update(kwargs)

    async def set_state(self, state):  # noqa: ANN001
        self.state = state

    async def clear(self):
        self.data = {}


class FakeEvent:
    def __init__(self):
        self.text = None
        self.markup = None

    async def answer(self, text, reply_markup=None):  # noqa: ANN001
        self.text = text
        self.markup = reply_markup


def test_finalize_add_with_position_and_alert():
    async def scenario() -> None:
        engine = create_engine("sqlite+aiosqlite:///:memory:")
        await init_db(engine)
        session_factory = create_session_factory(engine)

        async with session_factory() as session:
            user = User(id=1, timezone="Europe/Moscow")
            session.add(user)
            await session.commit()

            ref = AssetRef(
                kind=AssetKind.CURRENCY,
                external_id="USD/RUB",
                symbol="USD/RUB",
                name="USD/RUB",
                currency="RUB",
            )
            state = FakeState(
                {
                    "ref": ref_to_dict(ref),
                    "quote_price": "80.5",
                    "quote_currency": "RUB",
                    "mode": "buy",
                    "buy_price": "80.5",
                    "buy_quantity": "10",
                    "buy_fee_pct": "0.1",
                    "alert": {
                        "type": "target",
                        "direction": "above",
                        "target_price": "90",
                    },
                }
            )
            event = FakeEvent()
            i18n = I18n(ROOT / "locales")
            config = SimpleNamespace(max_assets_per_user=100)

            await _finalize_add(
                event,
                state,
                session,
                user,
                FakeRegistry(),
                FxService(None),
                config,
                i18n.lang("ru"),
            )

            assert event.text is not None
            assert "Актив добавлен" in event.text
            assert event.markup is not None
            assert state.data == {}

            tracked = await session.scalar(select(TrackedAsset))
            assert tracked is not None
            assert tracked.alerts_enabled is True
            assert tracked.alert_direction == "above"
            assert tracked.target_price == Decimal("90")

            position = await session.scalar(select(Position))
            assert position is not None
            assert position.status == "open"
            assert position.quantity == Decimal("10")
            assert position.buy_price == Decimal("80.5")
            assert position.buy_fee_total == Decimal("0.805")
            assert position.sell_fee_pct == Decimal("0.1")
            assert position.buy_fx_rate == Decimal("1")

            asset = await session.scalar(select(Asset))
            assert asset is not None
            assert asset.external_id == "USD/RUB"

        await engine.dispose()

    asyncio.run(scenario())


def test_finalize_purchase_merges_with_open_position():
    async def scenario() -> None:
        engine = create_engine("sqlite+aiosqlite:///:memory:")
        await init_db(engine)
        session_factory = create_session_factory(engine)

        async with session_factory() as session:
            user = User(id=1, timezone="Europe/Moscow")
            session.add(user)
            asset = Asset(
                kind="crypto",
                external_id="TEST/RUB",
                symbol="TEST",
                name="Test",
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
                    buy_fee_pct=Decimal("1"),
                    buy_fee_total=Decimal("2"),
                    sell_fee_pct=Decimal("1"),
                    buy_fx_rate=Decimal("1"),
                )
            )
            await session.commit()

            state = FakeState(
                {
                    "tracked_id": tracked.id,
                    "buy_price": "120",
                    "buy_quantity": "3",
                    "buy_fee_pct": "0.5",
                }
            )
            event = FakeEvent()
            i18n = I18n(ROOT / "locales")

            await _finalize_purchase(
                event,
                state,
                session,
                user,
                FakeRegistry(),
                FxService(None),
                i18n.lang("ru"),
            )

            assert event.text is not None
            assert "Покупка учтена" in event.text
            assert state.data == {}

            position = await session.scalar(select(Position))
            assert position is not None
            assert position.quantity == Decimal("5")
            assert position.buy_price == Decimal("112")
            assert position.buy_fee_total == Decimal("3.8")
            assert position.buy_fee_pct.quantize(Decimal("0.0001")) == Decimal(
                "0.6786"
            )
            assert position.buy_fx_rate == Decimal("1")
            assert position.sell_fee_pct == Decimal("1")

        await engine.dispose()

    asyncio.run(scenario())
