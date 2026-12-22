from __future__ import annotations

import asyncio
import logging
from datetime import timedelta, timezone as fixed_timezone

import pytz
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from bot.digest import DigestService
from bot.i18n import I18n
from bot.keyboards import button, keyboard
from bot.render import render_alert_notification
from core.calc import evaluate_alert
from core.db.models import TrackedAsset, User
from core.services.portfolio_service import PortfolioService
from core.services.price_service import PriceService
from core.timeutil import (
    format_utc_offset,
    parse_utc_offset,
    utcnow,
    utcnow_naive,
)

log = logging.getLogger(__name__)


def to_scheduler_timezone(value: str | None):
    """UTC+3 -> fixed datetime.timezone, IANA-имя -> pytz.timezone."""
    offset = parse_utc_offset(value)
    if offset is not None:
        return fixed_timezone(offset, name=format_utc_offset(offset))
    try:
        return pytz.timezone(value or "UTC")
    except Exception:
        return pytz.UTC


class SchedulerManager:
    def __init__(
        self,
        *,
        bot,
        session_factory,
        price_service: PriceService,
        portfolio_service: PortfolioService,
        digest_service: DigestService,
        i18n: I18n,
        alert_check_interval_minutes: int = 30,
    ) -> None:
        self.bot = bot
        self.session_factory = session_factory
        self.price_service = price_service
        self.portfolio_service = portfolio_service
        self.digest_service = digest_service
        self.i18n = i18n
        self.alert_check_interval_minutes = max(
            1, int(alert_check_interval_minutes)
        )
        self.scheduler = AsyncIOScheduler(timezone=pytz.UTC)

    async def start(self) -> None:
        self.scheduler.start()
        self.scheduler.add_job(
            self._check_alerts,
            IntervalTrigger(minutes=self.alert_check_interval_minutes),
            id="alerts",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            next_run_time=utcnow() + timedelta(seconds=30),
        )

        async with self.session_factory() as session:
            users = (
                await session.scalars(
                    select(User).where(User.digest_enabled.is_(True))
                )
            ).all()
            for user in users:
                self._schedule_digest(user)

        log.info("Планировщик запущен, дайджестов: %s", len(users))

    async def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    async def reschedule_digest(self, user: User) -> None:
        job_id = f"digest:{user.id}"
        if self.scheduler.get_job(job_id) is not None:
            self.scheduler.remove_job(job_id)
        if user.digest_enabled:
            self._schedule_digest(user)

    def _schedule_digest(self, user: User) -> None:
        tz = to_scheduler_timezone(user.timezone)

        self.scheduler.add_job(
            self._run_digest,
            CronTrigger(
                hour=user.digest_hour,
                minute=user.digest_minute,
                timezone=tz,
            ),
            id=f"digest:{user.id}",
            replace_existing=True,
            args=(user.id,),
            misfire_grace_time=3600,
            coalesce=True,
            max_instances=1,
        )

    async def _run_digest(self, user_id: int) -> None:
        async with self.session_factory() as session:
            user = await session.get(User, user_id)
            if user is None or not user.digest_enabled:
                return

            messages = await self.digest_service.build_messages(session, user)
            # Сохраняем обновлённый кэш цен и историю, даже если отправка упадёт.
            await session.commit()
            for text in messages:
                try:
                    await self._send(user_id, text)
                except TelegramForbiddenError:
                    log.warning("Пользователь %s заблокировал бота", user_id)
                    user.digest_enabled = False
                    await session.commit()
                    return
                except Exception:
                    log.exception("Ошибка отправки дайджеста %s", user_id)
                    return

    async def _check_alerts(self) -> None:
        async with self.session_factory() as session:
            tracked_rows = (
                await session.scalars(
                    select(TrackedAsset)
                    .where(
                        TrackedAsset.alerts_enabled.is_(True),
                        TrackedAsset.is_deleted.is_(False),
                    )
                    .options(
                        joinedload(TrackedAsset.asset),
                        joinedload(TrackedAsset.user),
                    )
                )
            ).unique().all()

            if not tracked_rows:
                return

            assets = [row.asset for row in tracked_rows]
            views = await self.price_service.get_quotes(session, assets)

            for tracked in tracked_rows:
                quote = views.get(tracked.asset_id)
                if quote is None or quote.price is None or quote.stale:
                    continue

                triggered = evaluate_alert(
                    direction=tracked.alert_direction,
                    price=quote.price,
                    target_price=tracked.target_price,
                    target_change_pct=tracked.target_change_pct,
                    reference_price=tracked.alert_reference_price,
                )

                if triggered and tracked.alert_armed:
                    t = self.i18n.lang(tracked.user.language)
                    text = render_alert_notification(
                        tracked, quote, t, tracked.user.timezone
                    )
                    markup = keyboard(
                        [
                            [
                                button(
                                    t("alerts.open_card"),
                                    f"asset:card:{tracked.id}",
                                )
                            ]
                        ]
                    )
                    try:
                        await self._send(tracked.user_id, text, markup)
                    except TelegramForbiddenError:
                        tracked.alerts_enabled = False
                        continue
                    except Exception:
                        log.exception(
                            "Ошибка отправки алерта %s", tracked.id
                        )
                        continue

                    tracked.alert_armed = False
                    tracked.last_alert_at = utcnow_naive()
                elif not triggered and not tracked.alert_armed:
                    tracked.alert_armed = True

            # Коммитим и обновлённые цены, и состояние алертов.
            await session.commit()

    async def _send(self, chat_id: int, text: str, markup=None) -> None:  # noqa: ANN001
        try:
            await self.bot.send_message(
                chat_id, text, reply_markup=markup
            )
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 1)
            await self.bot.send_message(
                chat_id, text, reply_markup=markup
            )
