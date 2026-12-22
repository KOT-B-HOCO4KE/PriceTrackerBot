from __future__ import annotations

import logging

REDACTED = "<BOT_TOKEN>"
QUIET_LOGGERS = (
    "httpx",
    "httpcore",
    "aiohttp",
    "apscheduler",
    "aiogram",
    "sqlalchemy",
)


def configure_third_party_logging() -> None:
    """Оставляем в логах только предупреждения и ошибки библиотек."""
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


class SecretRedactionFilter(logging.Filter):
    """Заменяет секрет в готовом сообщении и аргументах записи."""

    def __init__(self, secret: str) -> None:
        super().__init__()
        self.secret = secret or ""

    def filter(self, record: logging.LogRecord) -> bool:
        if not self.secret:
            return True
        try:
            message = record.getMessage()
        except Exception:
            return True
        if self.secret in message:
            record.msg = message.replace(self.secret, REDACTED)
            record.args = ()
        return True


class RedactingFormatter(logging.Formatter):
    """Страховка на случай, если секрет попал в traceback/exception."""

    def __init__(
        self,
        fmt: str | None = None,
        datefmt: str | None = None,
        style: str = "%",
        secret: str = "",
    ) -> None:
        super().__init__(fmt, datefmt, style)
        self.secret = secret or ""

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        if self.secret:
            text = text.replace(self.secret, REDACTED)
        return text
