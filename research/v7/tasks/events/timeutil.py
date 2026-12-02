"""Time helpers."""
import calendar
import time


def parse_ts(text):
    """An ISO time like 2026-03-01T10:00:00Z as seconds since the epoch."""
    return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ"))
