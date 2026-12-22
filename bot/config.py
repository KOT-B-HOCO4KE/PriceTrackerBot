from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    bot_token: str = ""
    telegram_proxy: str = ""
    telegram_proxy_fallback: bool = True
    database_url: str = "sqlite+aiosqlite:///data/pricetracker.db"

    default_timezone: str = "UTC+3"
    default_language: str = "ru"
    digest_default_hour: int = 10
    digest_default_minute: int = 0

    max_assets_per_user: int = 100
    request_timeout: float = 10.0
    log_level: str = "INFO"
    scheduler_enabled: bool = True
    alert_check_interval_minutes: int = Field(default=30, ge=1, le=1440)
    allow_group_chats: bool = False
    rate_limit_per_minute: int = 60

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("telegram_proxy", mode="before")
    @classmethod
    def normalize_telegram_proxy(cls, value):
        """aiogram/python-socks понимает socks5, но не curl-схему socks5h."""
        if not isinstance(value, str):
            return value
        value = value.strip()
        scheme, separator, rest = value.partition("://")
        if separator and scheme.lower() == "socks5h":
            return f"socks5://{rest}"
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
