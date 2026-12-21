"""What Corte does by itself: the monthly report and deleting old data.

It runs inside the API, once a minute. With several processes, each task is taken by only one.
"""

import asyncio
import logging
from datetime import date, datetime

from app.core.clock import utcnow
from app.core.errors import Conflict, NotFound, Unprocessable
from app.modules.companies import service as companies
from app.modules.metrics.query import month_start, shift
from app.modules.reports import service as reports
from app.modules.settings import service as settings
from app.modules.settings.models import CompanySettings
from app.modules.sources import service as sources

logger = logging.getLogger(__name__)
_EVERY_SECONDS = 60


async def run_forever() -> None:
    while True:
        try:
            await tick(utcnow())
        except Exception:
            logger.exception("The automatic tasks failed; they will be tried again")
        await asyncio.sleep(_EVERY_SECONDS)


async def tick(now: datetime) -> None:
    await settings.ensure_all()
    while due := await settings.claim_run(now):
        try:
            await _write_report(due, now)
        except Exception:
            # Still taken for some minutes: after that it is tried again.
            logger.exception("Automatic report failed for company %s", due.company_id)
    while due := await settings.claim_cleaning(now):
        try:
            await _forget_old_data(due, now)
        except Exception:
            logger.exception("Could not delete old data of company %s", due.company_id)


async def _write_report(due: CompanySettings, now: datetime) -> None:
    assert due.next_run_at is not None  # noqa: S101  # it was found by its date
    zone = await companies.get_zone(due.company_id)
    period = shift(f"{due.next_run_at.astimezone(zone):%Y-%m}", -1)
    wait_for_data = False
    try:
        await reports.create(due.company_id, period, "schedule")
    except Conflict:
        pass  # someone generated it by hand
    except (NotFound, Unprocessable):  # the file of the month, or the metrics, are missing
        wait_for_data = True
    await settings.finish_run(due, wait_for_data=wait_for_data, now=now)


async def _forget_old_data(due: CompanySettings, now: datetime) -> None:
    await sources.forget_before(due.company_id, await _limit(due, now))


async def _limit(due: CompanySettings, now: datetime) -> date:
    """Keeps this month and as many complete ones as the company chose."""
    zone = await companies.get_zone(due.company_id)
    return month_start(shift(f"{now.astimezone(zone):%Y-%m}", -due.retention_months))
