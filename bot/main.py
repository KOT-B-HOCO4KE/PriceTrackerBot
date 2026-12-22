from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import httpx
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.dispatcher.dispatcher import BackoffConfig
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramRetryAfter, TelegramUnauthorizedError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import GetUpdates
from aiogram.types.error_event import ErrorEvent

from bot.asyncio_utils import install_asyncio_exception_handler
from bot.config import Settings, get_settings
from bot.digest import DigestService
from bot.handlers import (
    add_asset,
    common,
    fallback,
    my_assets,
    portfolio,
    privacy,
)
from bot.handlers import settings as settings_handlers
from bot.i18n import I18n
from bot.logging_utils import (
    RedactingFormatter,
    SecretRedactionFilter,
    configure_third_party_logging,
)
from bot.middleware import AntiFloodMiddleware, AppMiddleware
from bot.scheduler import SchedulerManager
from core.assets.registry import ProviderRegistry
from core.db.session import create_engine, create_session_factory, init_db
from core.enums import AssetKind
from core.services.fx import FxService
from core.services.portfolio_service import PortfolioService
from core.services.price_service import PriceService

log = logging.getLogger(__name__)

POLLING_TIMEOUT_SECONDS = 30
POLLING_BACKOFF = BackoffConfig(
    min_delay=5.0,
    max_delay=60.0,
    factor=2.0,
    jitter=0.5,
)


class PollingBot(Bot):
    """Bot, который уважает Retry-After Telegram при getUpdates."""

    async def __call__(self, method, request_timeout=None):  # noqa: ANN001
        try:
            return await super().__call__(
                method, request_timeout=request_timeout
            )
        except TelegramRetryAfter as exc:
            if isinstance(method, GetUpdates):
                delay = max(1, int(exc.retry_after)) + 1
                log.warning(
                    "Telegram flood control на getUpdates: жду %s с",
                    delay,
                )
                await asyncio.sleep(delay)
                # Пустой ответ не даёт aiogram писать ERROR и сразу повторять
                # запрос раньше, чем истечёт Retry-After.
                return []
            raise


def _build_bot(config: Settings, proxy: str) -> PollingBot:
    session = AiohttpSession(proxy=proxy) if proxy else None
    return PollingBot(
        token=config.bot_token,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )


async def _create_bot(config: Settings) -> Bot:
    """Проверяет Bot API при старте и при необходимости уходит с мёртвого прокси.

    На Windows без запущенного Xray TELEGRAM_PROXY часто остаётся в .env.
    Вместо падения с трейсбеком пробуем прямое подключение, если разрешено
    настройкой TELEGRAM_PROXY_FALLBACK.
    """
    proxy = config.telegram_proxy.strip()
    request_timeout = max(1, int(config.request_timeout))

    try:
        bot = _build_bot(config, proxy)
    except Exception as exc:
        if not proxy or not config.telegram_proxy_fallback:
            log.error("Некорректный прокси Telegram %s: %s", proxy, exc)
            raise SystemExit(
                "Некорректный TELEGRAM_PROXY. Используйте socks5://host:port "
                "или http://host:port; схема socks5h:// не поддерживается."
            ) from exc
        log.warning(
            "Не удалось создать сессию с прокси %s (%s). "
            "Пробую прямое подключение.",
            proxy,
            exc,
        )
        proxy = ""
        bot = _build_bot(config, "")

    try:
        await bot.get_me(request_timeout=request_timeout)
        if proxy:
            log.info("Telegram Bot API доступен через прокси %s", proxy)
        return bot
    except TelegramUnauthorizedError:
        await bot.session.close()
        raise SystemExit(
            "Telegram отклонил BOT_TOKEN. Проверьте BOT_TOKEN в .env."
        ) from None
    except Exception as exc:
        await bot.session.close()
        if not proxy:
            log.error("Не удалось подключиться к Telegram: %s", exc)
            raise SystemExit(
                "Не удалось подключиться к Telegram. Проверьте интернет и BOT_TOKEN."
            ) from exc
        if not config.telegram_proxy_fallback:
            log.error("Прокси Telegram %s недоступен: %s", proxy, exc)
            raise SystemExit(
                f"Прокси Telegram {proxy} недоступен. Запустите Xray или очистите "
                "TELEGRAM_PROXY в .env. Чтобы разрешить прямое подключение, "
                "установите TELEGRAM_PROXY_FALLBACK=true."
            ) from exc
        log.warning(
            "Telegram недоступен через прокси %s (%s). Пробую прямое подключение.",
            proxy,
            exc,
        )

    bot = _build_bot(config, "")
    try:
        await bot.get_me(request_timeout=request_timeout)
    except TelegramUnauthorizedError:
        await bot.session.close()
        raise SystemExit(
            "Telegram отклонил BOT_TOKEN. Проверьте BOT_TOKEN в .env."
        ) from None
    except Exception as exc:
        await bot.session.close()
        raise SystemExit(
            "Не удалось подключиться к Telegram ни через прокси, ни напрямую. "
            "Проверьте интернет, BOT_TOKEN и настройки Xray."
        ) from exc

    log.info("Telegram Bot API доступен напрямую, без прокси.")
    return bot


async def main() -> None:
    config = get_settings()

    log_handler = logging.StreamHandler()
    log_handler.setFormatter(
        RedactingFormatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s",
            secret=config.bot_token,
        )
    )
    log_handler.addFilter(SecretRedactionFilter(config.bot_token))
    logging.basicConfig(
        level=getattr(logging, config.log_level.upper(), logging.INFO),
        handlers=[log_handler],
        force=True,
    )
    configure_third_party_logging()
    install_asyncio_exception_handler()

    if not config.bot_token:
        raise SystemExit(
            "Не задан BOT_TOKEN. Скопируйте .env.example в .env и укажите токен "
            "от @BotFather."
        )

    bot = await _create_bot(config)

    engine = None
    try:
        engine = create_engine(config.database_url)
        session_factory = create_session_factory(engine)
        await init_db(engine)
    except Exception:
        if engine is not None:
            await engine.dispose()
        await bot.session.close()
        raise

    http = httpx.AsyncClient(
        timeout=config.request_timeout,
        headers={
            "User-Agent": "PriceTrackerBot/0.1 (+https://t.me)",
            "Accept": "application/json, text/plain, */*",
        },
        follow_redirects=True,
    )

    i18n = I18n(
        Path(__file__).resolve().parent.parent / "locales",
        config.default_language,
    )
    registry = ProviderRegistry(http)
    fx = FxService(registry.get(AssetKind.CURRENCY))  # type: ignore[arg-type]
    price_service = PriceService(registry)
    portfolio_service = PortfolioService(price_service, fx)
    digest_service = DigestService(portfolio_service, i18n)

    dp = Dispatcher(storage=MemoryStorage())

    scheduler = SchedulerManager(
        bot=bot,
        session_factory=session_factory,
        price_service=price_service,
        portfolio_service=portfolio_service,
        digest_service=digest_service,
        i18n=i18n,
        alert_check_interval_minutes=config.alert_check_interval_minutes,
    )
    anti_flood = AntiFloodMiddleware(
        limit_per_minute=config.rate_limit_per_minute,
        i18n=i18n,
        language=config.default_language,
    )
    dp.message.outer_middleware(anti_flood)
    dp.callback_query.outer_middleware(anti_flood)

    middleware = AppMiddleware(
        session_factory=session_factory,
        i18n=i18n,
        scheduler=scheduler,
        registry=registry,
        price_service=price_service,
        portfolio_service=portfolio_service,
        fx=fx,
        config=config,
    )
    dp.message.middleware(middleware)
    dp.callback_query.middleware(middleware)

    dp.include_router(common.router)
    dp.include_router(add_asset.router)
    dp.include_router(my_assets.router)
    dp.include_router(portfolio.router)
    dp.include_router(settings_handlers.router)
    dp.include_router(privacy.router)
    dp.include_router(fallback.router)

    async def on_error(event: ErrorEvent) -> bool:
        log.exception("Ошибка обработки апдейта", exc_info=event.exception)
        text = i18n.t(config.default_language, "error.generic")
        update = event.update
        try:
            if update.callback_query is not None:
                await update.callback_query.answer(text=text, show_alert=True)
            elif update.message is not None:
                await update.message.answer(text)
        except Exception:
            log.exception("Не удалось сообщить об ошибке пользователю")
        return True

    dp.errors.register(on_error)

    if config.scheduler_enabled:
        await scheduler.start()

    try:
        try:
            await bot.delete_webhook(drop_pending_updates=True)
        except Exception:
            log.warning(
                "Не удалось удалить webhook; продолжаю long polling.",
                exc_info=True,
            )
        await dp.start_polling(
            bot,
            polling_timeout=POLLING_TIMEOUT_SECONDS,
            backoff_config=POLLING_BACKOFF,
        )
    finally:
        if config.scheduler_enabled:
            await scheduler.shutdown()
        await http.aclose()
        await bot.session.close()
        await engine.dispose()
