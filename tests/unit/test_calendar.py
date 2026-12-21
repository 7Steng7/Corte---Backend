from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.modules.settings.calendar import business_day, next_run, next_try

BOGOTA = ZoneInfo("America/Bogota")


@pytest.mark.parametrize(
    ("month", "number", "day"),
    [
        ((2027, 1), 1, 4),  # the 1st is a holiday and then comes a weekend
        ((2027, 1), 3, 6),
        ((2026, 11), 1, 3),  # All Saints' Day moves to Monday the 2nd
        ((2026, 5), 1, 4),  # Labour Day is a Friday
        ((2026, 12), 3, 3),
    ],
)
def test_business_days_of_colombia(month, number, day):
    assert business_day(*month, number, "CO") == date(*month, day)


def test_the_next_run_is_always_in_the_future():
    def run(now: datetime) -> datetime:
        return next_run(now, 3, "06:00", BOGOTA, "CO")

    january = datetime(2027, 1, 6, 6, tzinfo=BOGOTA)
    assert run(datetime(2026, 12, 21, tzinfo=UTC)) == january
    assert run(datetime(2027, 1, 6, 10, 59, tzinfo=UTC)) == january  # 5:59 in Bogotá
    assert run(january) == datetime(2027, 2, 3, 6, tzinfo=BOGOTA)


def test_tries_again_each_day_of_the_same_month():
    first = datetime(2027, 1, 30, 6, tzinfo=BOGOTA)
    assert next_try(first, first, BOGOTA) == datetime(2027, 1, 31, 6, tzinfo=BOGOTA)
    late = datetime(2027, 1, 31, 7, tzinfo=BOGOTA)
    assert next_try(first, late, BOGOTA) is None
