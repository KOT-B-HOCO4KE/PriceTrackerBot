import logging
import sys

from bot.logging_utils import (
    QUIET_LOGGERS,
    RedactingFormatter,
    SecretRedactionFilter,
    configure_third_party_logging,
)


def test_filter_replaces_token_in_message_and_args():
    secret = "123456:ABC-DEF"
    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        "telegram url: https://api.telegram.org/bot%s/getUpdates",
        (secret,),
        None,
    )

    SecretRedactionFilter(secret).filter(record)

    message = record.getMessage()
    assert secret not in message
    assert "<BOT_TOKEN>" in message


def test_formatter_replaces_token_in_traceback():
    secret = "123456:ABC-DEF"
    try:
        raise ValueError(f"failed with {secret}")
    except ValueError:
        exc_info = sys.exc_info()

    record = logging.LogRecord(
        "test",
        logging.ERROR,
        __file__,
        1,
        "handler failed",
        (),
        exc_info,
    )
    formatter = RedactingFormatter("%(message)s", secret=secret)

    text = formatter.format(record)

    assert secret not in text
    assert "<BOT_TOKEN>" in text


def test_third_party_loggers_are_quiet():
    configure_third_party_logging()

    for name in QUIET_LOGGERS:
        assert logging.getLogger(name).getEffectiveLevel() == logging.WARNING
