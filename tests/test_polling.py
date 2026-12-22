import asyncio

from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods import GetUpdates

from bot.main import PollingBot


def test_polling_bot_waits_retry_after(monkeypatch):
    error = TelegramRetryAfter(
        method=GetUpdates(),
        message="Too Many Requests: retry after 5",
        retry_after=5,
    )

    async def failing_call(self, method, request_timeout=None):  # noqa: ANN001
        raise error

    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(Bot, "__call__", failing_call)
    monkeypatch.setattr("bot.main.asyncio.sleep", fake_sleep)

    bot = PollingBot(token="123456:ABC-DEF")
    result = asyncio.run(bot(GetUpdates()))

    assert result == []
    assert sleeps == [6]
