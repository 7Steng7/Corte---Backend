"""When the automatic report runs, in the time zone and with the holidays of the company."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import holidays


def business_day(year: int, month: int, number: int, country: str) -> date:
    """The third business day of January 2027 in Colombia is Wednesday the 6th."""
    free = holidays.country_holidays(country, years=year)
    day = date(year, month, 1)
    while True:
        if day.weekday() < 5 and day not in free:
            number -= 1
            if number == 0:
                return day
        day += timedelta(days=1)


def next_run(now: datetime, number: int, at: str, zone: ZoneInfo, country: str) -> datetime:
    today = now.astimezone(zone)
    year, month = today.year, today.month
    while True:
        day = business_day(year, month, number, country)
        run = datetime.combine(day, time.fromisoformat(at), tzinfo=zone)
        if run > now:
            return run
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def next_try(run: datetime, now: datetime, zone: ZoneInfo) -> datetime | None:
    """The same time on a later day of the same month, while the data does not arrive."""
    local = run.astimezone(zone)
    later = local
    while later <= now:
        later += timedelta(days=1)
    return later if (later.year, later.month) == (local.year, local.month) else None
