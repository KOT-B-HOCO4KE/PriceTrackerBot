from __future__ import annotations

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.db.models import Position, TrackedAsset, User


async def delete_user_data(session: AsyncSession, user: User) -> None:
    """Удаляет все пользовательские строки. Общая рыночная история остаётся."""
    tracked_ids = select(TrackedAsset.id).where(
        TrackedAsset.user_id == user.id
    )
    await session.execute(
        delete(Position)
        .where(
            or_(
                Position.user_id == user.id,
                Position.tracked_asset_id.in_(tracked_ids),
            )
        )
        .execution_options(synchronize_session=False)
    )
    await session.execute(
        delete(TrackedAsset)
        .where(TrackedAsset.user_id == user.id)
        .execution_options(synchronize_session=False)
    )
    await session.delete(user)
