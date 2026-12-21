from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from beanie import PydanticObjectId

from app.core.clock import utcnow
from app.modules.companies.models import Company


async def get_zone(company_id: PydanticObjectId) -> ZoneInfo:
    company = await Company.get(company_id)
    return ZoneInfo(company.timezone if company else "UTC")


async def today(company_id: PydanticObjectId) -> date:
    return utcnow().astimezone(await get_zone(company_id)).date()


async def end_of_day(company_id: PydanticObjectId, day: date) -> datetime:
    return datetime.combine(day, time(23, 59), tzinfo=await get_zone(company_id))


async def get_name(company_id: PydanticObjectId) -> str:
    company = await Company.get(company_id)
    return company.name if company else ""


async def get_country(company_id: PydanticObjectId) -> str:
    company = await Company.get(company_id)
    return company.country if company else "CO"
