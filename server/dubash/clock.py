"""Times are stored in UTC. Days are counted in India time."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

INDIA = ZoneInfo("Asia/Kolkata")


def now() -> datetime:
    return datetime.now(UTC)


def to_text(moment: datetime) -> str:
    """Fixed-width ISO text in UTC, so that text order is time order."""
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


def india_day_start(moment: datetime) -> datetime:
    local = moment.astimezone(INDIA)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def hours_later(moment: datetime, hours: int) -> datetime:
    return moment + timedelta(hours=hours)
