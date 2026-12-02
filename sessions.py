"""Groups events into sessions and measures them."""
from timeutil import parse_ts

EVENTS = [
    ("alice", "2026-03-01T10:00:00Z"), ("alice", "2026-03-01T10:20:00Z"),
    ("bob", "2026-03-01T11:00:00Z"), ("bob", "2026-03-01T11:05:30Z"),
    ("alice", "2026-03-01T12:00:00Z"), ("alice", "2026-03-01T12:01:00Z"),
]


def durations():
    """Seconds between the first and the last event of each user."""
    first, last = {}, {}
    for user, text in EVENTS:
        at = parse_ts(text)
        first[user] = min(first.get(user, at), at)
        last[user] = max(last.get(user, at), at)
    return {user: last[user] - first[user] for user in first}
