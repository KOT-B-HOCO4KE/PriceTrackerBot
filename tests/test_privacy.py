import asyncio
from decimal import Decimal

from sqlalchemy import func, select

from bot.handlers.privacy import DELETE_WORD, is_delete_confirmation
from core.db.models import Asset, Position, TrackedAsset, User
from core.db.session import create_engine, create_session_factory, init_db
from core.services.account_service import delete_user_data


def test_delete_confirmation_requires_exact_phrase():
    assert is_delete_confirmation(DELETE_WORD)
    assert is_delete_confirmation(f"  {DELETE_WORD}\n")
    assert not is_delete_confirmation("УДАЛИТЬ")
    assert not is_delete_confirmation("удалить всё")
    assert not is_delete_confirmation("")
    assert not is_delete_confirmation(None)


def test_delete_user_data_keeps_other_users():
    async def scenario() -> None:
        engine = create_engine("sqlite+aiosqlite:///:memory:")
        await init_db(engine)
        session_factory = create_session_factory(engine)

        async with session_factory() as session:
            session.add_all([User(id=1), User(id=2)])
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

            tracked_1 = TrackedAsset(user_id=1, asset_id=asset.id)
            tracked_2 = TrackedAsset(user_id=2, asset_id=asset.id)
            session.add_all([tracked_1, tracked_2])
            await session.flush()

            session.add_all(
                [
                    Position(
                        user_id=1,
                        tracked_asset_id=tracked_1.id,
                        buy_price=Decimal("100"),
                        quantity=Decimal("1"),
                        buy_fee_total=Decimal("0"),
                        sell_fee_pct=Decimal("0"),
                    ),
                    Position(
                        user_id=2,
                        tracked_asset_id=tracked_2.id,
                        buy_price=Decimal("200"),
                        quantity=Decimal("1"),
                        buy_fee_total=Decimal("0"),
                        sell_fee_pct=Decimal("0"),
                    ),
                ]
            )
            await session.commit()

            user = await session.get(User, 1)
            assert user is not None
            await delete_user_data(session, user)
            await session.commit()

        async with session_factory() as session:
            assert await session.get(User, 1) is None
            assert await session.get(User, 2) is not None

            count_1 = await session.scalar(
                select(func.count(TrackedAsset.id)).where(
                    TrackedAsset.user_id == 1
                )
            )
            count_2 = await session.scalar(
                select(func.count(TrackedAsset.id)).where(
                    TrackedAsset.user_id == 2
                )
            )
            positions_1 = await session.scalar(
                select(func.count(Position.id)).where(Position.user_id == 1)
            )
            positions_2 = await session.scalar(
                select(func.count(Position.id)).where(Position.user_id == 2)
            )
            asset_count = await session.scalar(
                select(func.count(Asset.id))
            )

            assert count_1 == 0
            assert count_2 == 1
            assert positions_1 == 0
            assert positions_2 == 1
            assert asset_count == 1

        await engine.dispose()

    asyncio.run(scenario())
