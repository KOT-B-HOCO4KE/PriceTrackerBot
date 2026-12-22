from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

_UTC_OFFSET_RE = re.compile(
    r"^\s*(?:UTC|GMT)?\s*([+-])?\s*(\d{1,2})(?::?(\d{2}))?\s*$",
    re.IGNORECASE,
)
_UTC_NAMES = {"UTC", "GMT", "Z", "UT"}


def parse_utc_offset(value: str | None) -> timedelta | None:
    """Разбирает UTC+3, UTC-05:00, +5:30, 3, UTC и т. п."""
    if value is None:
        return None

    raw = value.strip().replace("−", "-").replace("–", "-")
    if not raw:
        return None
    if raw.upper() in _UTC_NAMES:
        return timedelta(0)

    match = _UTC_OFFSET_RE.fullmatch(raw)
    if not match:
        return None

    sign = -1 if match.group(1) == "-" else 1
    hours = int(match.group(2))
    minutes = int(match.group(3) or 0)
    if hours > 14 or minutes >= 60:
        return None

    total_minutes = sign * (hours * 60 + minutes)
    if total_minutes < -12 * 60 or total_minutes > 14 * 60:
        return None
    return timedelta(minutes=total_minutes)


def format_utc_offset(offset: timedelta) -> str:
    total_minutes = int(offset.total_seconds() // 60)
    sign = "+" if total_minutes >= 0 else "-"
    hours, minutes = divmod(abs(total_minutes), 60)
    suffix = f":{minutes:02d}" if minutes else ""
    return f"UTC{sign}{hours}{suffix}"


def resolve_timezone(value: str | None) -> tzinfo:
    """Возвращает fixed-offset для UTC±N или ZoneInfo для IANA-имени."""
    offset = parse_utc_offset(value)
    if offset is not None:
        return timezone(offset, name=format_utc_offset(offset))

    if value:
        try:
            return ZoneInfo(value)
        except Exception:
            pass
    return timezone.utc


def normalize_timezone(value: str | None) -> str | None:
    """Канонизирует ввод: +3 -> UTC+3; IANA-имя сохраняется как есть."""
    if value is None:
        return None

    raw = value.strip()
    if not raw:
        return None

    offset = parse_utc_offset(raw)
    if offset is not None:
        return format_utc_offset(offset)

    try:
        ZoneInfo(raw)
    except Exception:
        return None
    return raw


def timezone_display(value: str | None) -> str:
    """Красивый текст для настроек: UTC+3 или UTC+3 (Europe/Moscow)."""
    raw = (value or "").strip()
    offset = parse_utc_offset(raw)
    if offset is not None:
        return format_utc_offset(offset)

    if raw:
        try:
            tz = ZoneInfo(raw)
            current = datetime.now(tz).utcoffset() or timedelta(0)
            return f"{format_utc_offset(current)} ({raw})"
        except Exception:
            return raw
    return format_utc_offset(timedelta(0))


def utcnow() -> datetime:
    """Текущее время с зоной UTC."""
    return datetime.now(timezone.utc)


def utcnow_naive() -> datetime:
    """Naive UTC — так даты хранятся в SQLite."""
    return utcnow().replace(tzinfo=None)


def to_naive_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def as_utc(value: datetime) -> datetime:
    """Прикрепляет UTC к naive-дате из БД."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def in_timezone(value: datetime, timezone_name: str) -> datetime:
    return as_utc(value).astimezone(resolve_timezone(timezone_name))


def local_now(timezone_name: str) -> datetime:
    return datetime.now(resolve_timezone(timezone_name))
