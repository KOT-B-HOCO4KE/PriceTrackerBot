from __future__ import annotations

import asyncio
import logging
from typing import Any

log = logging.getLogger(__name__)

WINDOWS_CONNECTION_ERRORS = {10053, 10054}


def is_ignorable_connection_reset(context: dict[str, Any]) -> bool:
    """WinError 10053/10054 в callback закрытия сокета — безвредный артефакт."""
    exception = context.get("exception")
    if not isinstance(
        exception, (ConnectionResetError, ConnectionAbortedError)
    ):
        return False

    code = getattr(exception, "winerror", None)
    if code is None:
        code = getattr(exception, "errno", None)
    if code is None and exception.args:
        code = exception.args[0]
    return code in WINDOWS_CONNECTION_ERRORS


def install_asyncio_exception_handler(
    loop: asyncio.AbstractEventLoop | None = None,
) -> None:
    """Не даёт Proactor-циклу Windows засорять лог сбросами keep-alive."""
    current_loop = loop or asyncio.get_running_loop()
    previous_handler = current_loop.get_exception_handler()

    def handler(
        active_loop: asyncio.AbstractEventLoop, context: dict[str, Any]
    ) -> None:
        if is_ignorable_connection_reset(context):
            log.debug(
                "Подавлен сброс TCP-соединения: %s",
                context.get("exception"),
            )
            return
        if previous_handler is not None:
            previous_handler(active_loop, context)
        else:
            active_loop.default_exception_handler(context)

    current_loop.set_exception_handler(handler)
