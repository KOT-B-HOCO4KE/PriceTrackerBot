from datetime import datetime, timedelta

import pytz
from apscheduler.triggers.cron import CronTrigger

from bot.scheduler import to_scheduler_timezone
from core.timeutil import (
    format_utc_offset,
    in_timezone,
    local_now,
    normalize_timezone,
    parse_utc_offset,
    resolve_timezone,
    timezone_display,
)


def test_parse_utc_offsets():
    assert parse_utc_offset("UTC+3") == timedelta(hours=3)
    assert parse_utc_offset("utc-5") == timedelta(hours=-5)
    assert parse_utc_offset("UTC−3") == timedelta(hours=-3)
    assert parse_utc_offset("+5:30") == timedelta(hours=5, minutes=30)
    assert parse_utc_offset("3") == timedelta(hours=3)
    assert parse_utc_offset("UTC") == timedelta(0)
    assert parse_utc_offset("Europe/Moscow") is None
    assert parse_utc_offset("UTC+15") is None
    assert parse_utc_offset("UTC-12:30") is None


def test_normalize_and_display_timezone():
    assert normalize_timezone("+3") == "UTC+3"
    assert normalize_timezone("UTC+05:30") == "UTC+5:30"
    assert normalize_timezone("Europe/Moscow") == "Europe/Moscow"
    assert normalize_timezone("not-a-timezone") is None

    assert format_utc_offset(timedelta(hours=3)) == "UTC+3"
    assert format_utc_offset(timedelta(hours=-5, minutes=-30)) == "UTC-5:30"
    assert timezone_display("UTC+3") == "UTC+3"

    moscow = timezone_display("Europe/Moscow")
    assert moscow.startswith("UTC+3")
    assert "Europe/Moscow" in moscow


def test_time_conversion_and_scheduler_timezone():
    assert (
        in_timezone(datetime(2026, 1, 1, 0, 0), "UTC+3").strftime("%H:%M")
        == "03:00"
    )
    assert local_now("UTC+3").utcoffset() == timedelta(hours=3)
    assert resolve_timezone("UTC+3").utcoffset(None) == timedelta(hours=3)

    scheduler_timezone = to_scheduler_timezone("UTC+3")
    assert scheduler_timezone.utcoffset(None) == timedelta(hours=3)

    # APScheduler 3 не принимает pytz.FixedOffset, поэтому здесь должен быть
    # обычный datetime.timezone; проверяем реальным cron-триггером.
    trigger = CronTrigger(
        hour=10, minute=0, timezone=to_scheduler_timezone("UTC+5:30")
    )
    next_run = trigger.get_next_fire_time(None, datetime.now(pytz.UTC))
    assert next_run.utcoffset() == timedelta(hours=5, minutes=30)
