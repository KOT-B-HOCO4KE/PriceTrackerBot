import asyncio
from pathlib import Path
from types import SimpleNamespace

from bot.i18n import I18n
from bot.middleware import AntiFloodMiddleware, get_event_chat, is_private_chat
from bot.rate_limit import SlidingWindowLimiter

ROOT = Path(__file__).resolve().parents[1]


def test_sliding_window_limits_per_user():
    now = [0.0]
    limiter = SlidingWindowLimiter(
        limit=3, window_seconds=60, clock=lambda: now[0]
    )

    assert limiter.allow(1)
    assert limiter.allow(1)
    assert limiter.allow(1)
    assert not limiter.allow(1)
    assert limiter.allow(2)

    now[0] = 61.0
    assert limiter.allow(1)


def test_zero_limit_disables_throttling():
    limiter = SlidingWindowLimiter(limit=0, clock=lambda: 0.0)
    assert all(limiter.allow(1) for _ in range(100))


def test_private_chat_detection():
    assert is_private_chat(SimpleNamespace(type="private"))
    assert is_private_chat(
        SimpleNamespace(type=SimpleNamespace(value="private"))
    )
    assert not is_private_chat(SimpleNamespace(type="group"))
    assert not is_private_chat(SimpleNamespace(type="supergroup"))
    assert is_private_chat(None)


def test_event_chat_fallbacks():
    chat = SimpleNamespace(type="private")
    assert get_event_chat(
        SimpleNamespace(message=SimpleNamespace(chat=chat)), {}
    ) is chat
    assert get_event_chat(SimpleNamespace(chat=chat), {}) is chat
    assert get_event_chat(
        SimpleNamespace(), {"event_chat": chat}
    ) is chat
    assert get_event_chat(SimpleNamespace(), {}) is None


def test_anti_flood_middleware_stops_handler():
    async def scenario() -> None:
        i18n = I18n(ROOT / "locales")
        middleware = AntiFloodMiddleware(
            limit_per_minute=1,
            i18n=i18n,
            language="ru",
        )
        calls = []

        async def handler(event, data):  # noqa: ANN001
            calls.append(event)
            return "ok"

        event = SimpleNamespace(from_user=SimpleNamespace(id=1))

        assert await middleware(handler, event, {}) == "ok"
        assert await middleware(handler, event, {}) is None
        assert len(calls) == 1

    asyncio.run(scenario())
