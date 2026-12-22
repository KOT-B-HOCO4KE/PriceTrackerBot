from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from bot.config import Settings
from bot.i18n import I18n, Lang
from bot.rate_limit import SlidingWindowLimiter
from core.assets.registry import ProviderRegistry
from core.assets.resolver import Resolver
from core.db.models import User
from core.services.fx import FxService
from core.services.portfolio_service import PortfolioService
from core.services.price_service import PriceService

log = logging.getLogger(__name__)


def get_event_chat(event: TelegramObject, data: dict[str, Any]):
    chat = data.get("event_chat")
    if chat is None:
        chat = getattr(event, "chat", None)
    if chat is None:
        message = getattr(event, "message", None)
        chat = getattr(message, "chat", None)
    return chat


def is_private_chat(chat) -> bool:  # noqa: ANN001
    if chat is None:
        return True
    chat_type = getattr(chat, "type", None)
    return getattr(chat_type, "value", chat_type) == "private"


class AntiFloodMiddleware(BaseMiddleware):
    """Ограничивает число апдейтов от одного пользователя."""

    def __init__(
        self,
        *,
        limit_per_minute: int,
        i18n: I18n,
        language: str,
    ) -> None:
        self.limiter = SlidingWindowLimiter(
            limit=limit_per_minute, window_seconds=60.0
        )
        self.i18n = i18n
        self.language = language

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user is None or self.limiter.allow(user.id):
            return await handler(event, data)

        text = self.i18n.t(self.language, "error.rate_limited")
        try:
            if isinstance(event, CallbackQuery):
                await event.answer(text, show_alert=True)
            elif isinstance(event, Message):
                await event.answer(text)
        except Exception:
            log.exception("Не удалось отправить ответ антифлуда")
        return None


class AppMiddleware(BaseMiddleware):
    def __init__(
        self,
        session_factory,
        i18n: I18n,
        scheduler,
        registry: ProviderRegistry,
        price_service: PriceService,
        portfolio_service: PortfolioService,
        fx: FxService,
        config: Settings,
    ) -> None:
        self.session_factory = session_factory
        self.i18n = i18n
        self.scheduler = scheduler
        self.registry = registry
        self.resolver = Resolver(registry)
        self.price_service = price_service
        self.portfolio_service = portfolio_service
        self.fx = fx
        self.config = config

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not self.config.allow_group_chats:
            chat = get_event_chat(event, data)
            if not is_private_chat(chat):
                text = self.i18n.t(
                    self.config.default_language, "error.private_only"
                )
                try:
                    if isinstance(event, CallbackQuery):
                        await event.answer(text, show_alert=True)
                    elif isinstance(event, Message):
                        await event.answer(text)
                except Exception:
                    log.exception("Не удалось ответить в групповом чате")
                return None

        tg_user = data.get("event_from_user") or getattr(event, "from_user", None)
        if tg_user is None or tg_user.is_bot:
            return await handler(event, data)

        async with self.session_factory() as session:
            user = await session.get(User, tg_user.id)
            is_new = user is None
            if user is None:
                user = User(
                    id=tg_user.id,
                    language=self.config.default_language,
                    timezone=self.config.default_timezone,
                    digest_enabled=True,
                    digest_hour=self.config.digest_default_hour,
                    digest_minute=self.config.digest_default_minute,
                )
                session.add(user)
                await session.flush()

            language: Lang = self.i18n.lang(user.language)
            data.update(
                session=session,
                user=user,
                _=language,
                t=language,
                i18n=self.i18n,
                scheduler=self.scheduler,
                registry=self.registry,
                resolver=self.resolver,
                price_service=self.price_service,
                portfolio_service=self.portfolio_service,
                fx=self.fx,
                config=self.config,
            )

            try:
                result = await handler(event, data)
            except Exception:
                await session.rollback()
                raise

            await session.commit()

            if is_new:
                try:
                    await self.scheduler.reschedule_digest(user)
                except Exception:
                    log.exception("Не удалось запланировать дайджест для нового пользователя")

            return result
