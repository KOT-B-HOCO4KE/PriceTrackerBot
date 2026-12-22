from __future__ import annotations

from decimal import Decimal

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from bot import keyboards as kb
from bot.i18n import Lang
from bot.render import render_portfolio, render_sold
from bot.ui import safe_answer, send_pages
from core.services.portfolio_service import PortfolioService

router = Router(name="portfolio")


@router.callback_query(F.data.in_({"menu:portfolio", "portfolio:refresh"}))
async def show_portfolio(
    callback: CallbackQuery,
    state: FSMContext,
    session,
    user,
    portfolio_service: PortfolioService,
    t: Lang,
) -> None:
    await safe_answer(callback)
    await state.clear()
    snapshot = await portfolio_service.build_snapshot(session, user.id)
    pages = render_portfolio(
        snapshot,
        t,
        user.timezone,
        title=t("portfolio.title"),
    )
    await send_pages(callback, pages, kb.portfolio(t))


@router.callback_query(F.data == "portfolio:sold")
async def show_sold(
    callback: CallbackQuery,
    session,
    user,
    portfolio_service: PortfolioService,
    t: Lang,
) -> None:
    await safe_answer(callback)
    positions = await portfolio_service.get_sold_positions(session, user.id)
    realized = sum(
        (
            position.realized_pnl_base
            for position in positions
            if position.realized_pnl_base is not None
        ),
        Decimal("0"),
    )
    pages = render_sold(positions, realized, t, user.timezone)
    await send_pages(callback, pages, kb.sold_back(t))
