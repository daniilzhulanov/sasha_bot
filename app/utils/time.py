from __future__ import annotations

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

WEEKDAY_SHORT_RU = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
MONTHS_RU = (
    "",
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
)


def to_utc_naive(dt_local: datetime, tz_name: str) -> datetime:
    """Convert a naive or aware local datetime in `tz_name` to naive UTC datetime."""
    tz = ZoneInfo(tz_name)
    if dt_local.tzinfo is None:
        aware = dt_local.replace(tzinfo=tz)
    else:
        aware = dt_local.astimezone(tz)
    return aware.astimezone(timezone.utc).replace(tzinfo=None)


def from_utc_naive(dt_utc: datetime, tz_name: str) -> datetime:
    """Convert naive UTC datetime to aware datetime in `tz_name`."""
    tz = ZoneInfo(tz_name)
    return dt_utc.replace(tzinfo=timezone.utc).astimezone(tz)


def format_dt(dt_utc: datetime, tz_name: str) -> str:
    """Format UTC naive datetime as `DD.MM (Вт) в HH:MM` in the target timezone."""
    local_dt = from_utc_naive(dt_utc, tz_name)
    wd = WEEKDAY_SHORT_RU[local_dt.weekday()]
    return f"{local_dt:%d.%m} ({wd}) в {local_dt:%H:%M}"


def format_time(dt_utc: datetime, tz_name: str) -> str:
    local_dt = from_utc_naive(dt_utc, tz_name)
    return f"{local_dt:%H:%M}"


def parse_hhmm(value: str) -> time:
    """Parse `HH:MM` string into datetime.time."""
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise ValueError("Expected HH:MM")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Invalid hour or minute")
    return time(hour=hour, minute=minute)


def parse_date_dmy(value: str) -> date:
    """Parse `DD.MM.YYYY` or `DD.MM` (current/next year) into datetime.date."""
    clean = value.strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(clean, fmt).date()
        except ValueError:
            pass
    try:
        parsed = datetime.strptime(clean, "%d.%m")
        today = date.today()
        candidate = parsed.replace(year=today.year).date()
        return candidate
    except ValueError as exc:
        raise ValueError("Expected DD.MM.YYYY or DD.MM") from exc


POPULAR_TIMEZONES: list[tuple[str, str]] = [
    ("МСК -3", "UTC"),
    ("МСК -2", "Etc/GMT-1"),
    ("МСК -1", "Etc/GMT-2"),
    ("МСК (0)", "Europe/Moscow"),
    ("МСК +1", "Etc/GMT-4"),
    ("МСК +2", "Etc/GMT-5"),
    ("МСК +3", "Etc/GMT-6"),
    ("МСК +4", "Etc/GMT-7"),
    ("МСК +5", "Etc/GMT-8"),
    ("МСК +6", "Etc/GMT-9"),
    ("МСК +7", "Etc/GMT-10"),
    ("МСК +8", "Etc/GMT-11"),
    ("МСК +9", "Etc/GMT-12"),
]


def format_tz_label(tz_name: str) -> str:
    for label, iana in POPULAR_TIMEZONES:
        if iana == tz_name:
            return label
    return tz_name


def parse_timezone_input(raw: str) -> str:
    """Parse IANA timezone or MSK offset like 'МСК+2' / 'UTC+5' into a valid ZoneInfo key."""
    text = raw.strip()
    upper = text.upper().replace(" ", "")
    if upper in ("МСК", "MSK"):
        return "Europe/Moscow"

    if upper.startswith(("МСК+", "МСК-", "MSK+", "MSK-")):
        delta = int(upper[3:])
        utc_offset = 3 + delta
        if not -12 <= utc_offset <= 14:
            raise ValueError("Invalid offset")
        if utc_offset == 0:
            return "UTC"
        sign = "-" if utc_offset > 0 else "+"
        iana = f"Etc/GMT{sign}{abs(utc_offset)}"
        ZoneInfo(iana)
        return iana

    if upper.startswith(("UTC+", "UTC-")):
        utc_offset = int(upper[3:])
        if not -12 <= utc_offset <= 14:
            raise ValueError("Invalid offset")
        if utc_offset == 0:
            return "UTC"
        sign = "-" if utc_offset > 0 else "+"
        iana = f"Etc/GMT{sign}{abs(utc_offset)}"
        ZoneInfo(iana)
        return iana

    try:
        ZoneInfo(text)
        return text
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown timezone: {text}") from exc

