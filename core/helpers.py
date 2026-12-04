"""Shared helpers."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

# The lab's local timezone — all user-facing times display in PKT.
LAB_TZ_NAME = 'Asia/Karachi'


def lab_tz():
    return ZoneInfo(LAB_TZ_NAME)


def local_input_to_utc(value):
    """Parse a datetime-local input value ('YYYY-MM-DDTHH:MM') that carries
    Asia/Karachi wall time and return a naive UTC datetime — the app's
    storage convention. Returns None on empty/invalid input."""
    if not value:
        return None
    try:
        dt = datetime.strptime(
            str(value).replace('T', ' ')[:16], '%Y-%m-%d %H:%M')
    except (ValueError, TypeError):
        return None
    return (dt.replace(tzinfo=lab_tz())
              .astimezone(timezone.utc)
              .replace(tzinfo=None))


def utc_to_local_input(dt):
    """Convert a stored naive-UTC datetime to a datetime-local input value
    in Asia/Karachi ('YYYY-MM-DDTHH:MM'). Returns '' for empty input."""
    if not dt:
        return ''
    aware = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return aware.astimezone(lab_tz()).strftime('%Y-%m-%dT%H:%M')


def utc_to_local_dt(dt):
    """Convert a stored naive-UTC datetime to an aware Asia/Karachi
    datetime (for templates that call .strftime on `now`)."""
    if not dt:
        return datetime.now(lab_tz())
    aware = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return aware.astimezone(lab_tz())
