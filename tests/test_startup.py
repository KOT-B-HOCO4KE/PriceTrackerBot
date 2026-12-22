import asyncio

import pytest

from bot import main as main_module
from bot.config import Settings


class FakeSession:
    def __init__(self) -> None:
        self.closed = False

    async def close(self) -> None:
        self.closed = True


class FakeBot:
    def __init__(self, proxy: str, error: Exception | None = None) -> None:
        self.proxy = proxy
        self.error = error
        self.session = FakeSession()

    async def get_me(self, request_timeout=None):
        if self.error is not None:
            raise self.error
        return object()


def make_settings(**overrides) -> Settings:
    values = {
        "bot_token": "123:TEST",
        "telegram_proxy": "",
        "telegram_proxy_fallback": True,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def install_fake_builder(monkeypatch, errors: dict[str, Exception | None]):
    built: list[FakeBot] = []

    def build(config, proxy):
        bot = FakeBot(proxy, error=errors.get(proxy))
        built.append(bot)
        return bot

    monkeypatch.setattr(main_module, "_build_bot", build)
    return built


def test_uses_working_proxy(monkeypatch):
    built = install_fake_builder(
        monkeypatch,
        {"socks5://127.0.0.1:1080": None},
    )
    config = make_settings(telegram_proxy="socks5://127.0.0.1:1080")

    bot = asyncio.run(main_module._create_bot(config))

    assert bot is built[0]
    assert bot.proxy == "socks5://127.0.0.1:1080"


def test_falls_back_to_direct_when_proxy_unavailable(monkeypatch):
    built = install_fake_builder(
        monkeypatch,
        {"socks5://127.0.0.1:1080": OSError("proxy refused")},
    )
    config = make_settings(telegram_proxy="socks5://127.0.0.1:1080")

    bot = asyncio.run(main_module._create_bot(config))

    assert built[0].session.closed is True
    assert bot is built[1]
    assert bot.proxy == ""


def test_proxy_failure_without_fallback_exits(monkeypatch):
    built = install_fake_builder(
        monkeypatch,
        {"socks5://127.0.0.1:1080": OSError("proxy refused")},
    )
    config = make_settings(
        telegram_proxy="socks5://127.0.0.1:1080",
        telegram_proxy_fallback=False,
    )

    with pytest.raises(SystemExit, match="Прокси Telegram"):
        asyncio.run(main_module._create_bot(config))

    assert built[0].session.closed is True
    assert len(built) == 1


def test_both_proxy_and_direct_failure_exit(monkeypatch):
    built = install_fake_builder(
        monkeypatch,
        {
            "socks5://127.0.0.1:1080": OSError("proxy refused"),
            "": OSError("network unreachable"),
        },
    )
    config = make_settings(telegram_proxy="socks5://127.0.0.1:1080")

    with pytest.raises(SystemExit, match="ни через прокси, ни напрямую"):
        asyncio.run(main_module._create_bot(config))

    assert all(bot.session.closed for bot in built)
