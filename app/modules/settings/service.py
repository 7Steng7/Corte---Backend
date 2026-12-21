"""What each company decides about its reports and its data."""

import secrets
from datetime import datetime, timedelta

from beanie import PydanticObjectId
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.core.clock import utcnow
from app.modules.companies import service as companies
from app.modules.companies.models import Company
from app.modules.settings import calendar
from app.modules.settings.models import CompanySettings
from app.modules.settings.schemas import SettingsPatch

_LEASE = timedelta(minutes=15)
_BETWEEN_CLEANINGS = timedelta(hours=24)


def _new_token() -> str:
    return secrets.token_urlsafe(32)


async def get(company_id: PydanticObjectId) -> CompanySettings:
    """The settings of the company, with the defaults the first time."""
    found = await CompanySettings.scoped(company_id).first_or_none()
    if found is not None:
        return found
    now = utcnow()
    new = CompanySettings(
        company_id=company_id, next_run_at=None, bi_token=_new_token(), cleaned_at=now
    )
    new.next_run_at = await _next_run(new, now)
    try:
        return await new.insert()
    except DuplicateKeyError:  # two requests at the same time
        return await get(company_id)


async def ensure_all() -> None:
    """So the automatic report also runs for companies that never opened their settings."""
    known = {settings.company_id for settings in await CompanySettings.find_all().to_list()}
    for company in await Company.find_all().to_list():
        if company.id is not None and company.id not in known:
            await get(company.id)


async def _next_run(settings: CompanySettings, now: datetime) -> datetime | None:
    if not settings.enabled:
        return None
    zone = await companies.get_zone(settings.company_id)
    country = await companies.get_country(settings.company_id)
    return calendar.next_run(now, settings.business_day, settings.time, zone, country)


async def update(company_id: PydanticObjectId, patch: SettingsPatch) -> CompanySettings:
    settings, now = await get(company_id), utcnow()
    changes: dict[str, object] = {}
    if patch.schedule:
        changes |= patch.schedule.model_dump(exclude_none=True)
        changed = settings.model_copy(update=changes)
        changes |= {"next_run_at": await _next_run(changed, now), "running_until": None}
    if patch.retention_months is not None:
        # The next cleaning is a day away: there is time to undo a mistake.
        changes |= {"retention_months": patch.retention_months, "cleaned_at": now}
    if changes:
        await settings.set(changes)
    return settings


async def rotate_bi_token(company_id: PydanticObjectId) -> CompanySettings:
    settings = await get(company_id)
    await settings.set({"bi_token": _new_token(), "bi_last_read_at": None})
    return settings


async def find_by_bi_token(token: str) -> CompanySettings | None:
    """Without a company: the token is the permission."""
    settings = await CompanySettings.find_one(CompanySettings.bi_token == token)
    if settings is not None:
        await settings.set({"bi_last_read_at": utcnow()})
    return settings


async def claim_run(now: datetime) -> CompanySettings | None:
    """Takes one report whose time has come. Only one process gets each one."""
    return await _claim(
        {
            "enabled": True,
            "next_run_at": {"$lte": now},
            "$or": [{"running_until": None}, {"running_until": {"$lte": now}}],
        },
        {"running_until": now + _LEASE},
    )


async def finish_run(settings: CompanySettings, *, wait_for_data: bool, now: datetime) -> None:
    """Sets the next date, unless a person changed the schedule in the meantime."""
    run = settings.next_run_at
    later = None
    if wait_for_data and run is not None:
        later = calendar.next_try(run, now, await companies.get_zone(settings.company_id))
    following = later or await _next_run(settings, now)
    await CompanySettings.scoped(settings.company_id, CompanySettings.next_run_at == run).update(
        {"$set": {"next_run_at": following, "running_until": None}}
    )


async def claim_cleaning(now: datetime) -> CompanySettings | None:
    return await _claim({"cleaned_at": {"$lte": now - _BETWEEN_CLEANINGS}}, {"cleaned_at": now})


async def _claim(due: dict[str, object], taken: dict[str, object]) -> CompanySettings | None:
    found = await CompanySettings.get_pymongo_collection().find_one_and_update(
        due, {"$set": taken}, return_document=ReturnDocument.AFTER
    )
    return CompanySettings.model_validate(found) if found else None
