from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from bot.i18n import I18n
from bot.render import render_portfolio
from core.db.models import User
from core.services.portfolio_service import PortfolioService
from core.timeutil import local_now


class DigestService:
    def __init__(self, portfolio_service: PortfolioService, i18n: I18n) -> None:
        self.portfolio_service = portfolio_service
        self.i18n = i18n

    async def build_messages(
        self, session: AsyncSession, user: User
    ) -> list[str]:
        snapshot = await self.portfolio_service.build_snapshot(session, user.id)
        if not snapshot.lines:
            return []

        t = self.i18n.lang(user.language)
        today = local_now(user.timezone).strftime("%d.%m.%Y")
        title = t("digest.title", date=today)
        return render_portfolio(
            snapshot, t, user.timezone, title=title
        )
