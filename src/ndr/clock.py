"""All delivery dates are in Indian time."""
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def now():
    return datetime.now(IST)


def iso(t=None):
    # Stored in UTC so that text comparison in SQL is also time comparison.
    return (t or now()).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
