"""Times are stored in UTC. Days are counted in India time."""

from datetime import UTC, date, datetime, timedelta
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


def india_today() -> date:
    return now().astimezone(INDIA).date()


def spoken_date(day: date) -> str:
    """The way a person says a date. Dubash must not read out 2027-01-01 or the year."""
    return f"{day.day} {day:%B}"


def spoken_time(moment: datetime) -> str:
    """Such as "26 December, 11:00 am", in India time."""
    local = moment.astimezone(INDIA)
    half = "am" if local.hour < 12 else "pm"
    return f"{spoken_date(local.date())}, {local.hour % 12 or 12}:{local:%M} {half}"


def hours_later(moment: datetime, hours: int) -> datetime:
    return moment + timedelta(hours=hours)
