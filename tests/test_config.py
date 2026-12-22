from bot.config import Settings


def test_single_env_file_contains_bot_and_network_settings(
    tmp_path, monkeypatch
):
    for name in (
        "BOT_TOKEN",
        "TELEGRAM_PROXY",
        "TELEGRAM_PROXY_FALLBACK",
        "DATABASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)

    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "BOT_TOKEN=123:TEST",
                "TELEGRAM_PROXY=socks5://127.0.0.1:1080",
                "TELEGRAM_PROXY_FALLBACK=false",
                "DATABASE_URL=sqlite+aiosqlite:///data/pricetracker.db",
                "LOG_LEVEL=INFO",
            ]
        ),
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file)

    assert settings.bot_token == "123:TEST"
    assert settings.telegram_proxy == "socks5://127.0.0.1:1080"
    assert settings.telegram_proxy_fallback is False
    assert settings.database_url == "sqlite+aiosqlite:///data/pricetracker.db"
    assert settings.alert_check_interval_minutes == 30


def test_socks5h_proxy_is_normalized(tmp_path, monkeypatch):
    monkeypatch.delenv("TELEGRAM_PROXY", raising=False)

    env_file = tmp_path / ".env"
    env_file.write_text(
        "BOT_TOKEN=123:TEST\n"
        "TELEGRAM_PROXY=socks5h://127.0.0.1:1080\n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file)

    assert settings.telegram_proxy == "socks5://127.0.0.1:1080"
