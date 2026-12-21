from fastapi import APIRouter

from app.core.config import get_settings
from app.modules.ai import service as ai
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.datasets import service as datasets
from app.modules.settings import service
from app.modules.settings.models import CompanySettings
from app.modules.settings.schemas import (
    Bi,
    Schedule,
    SettingsOut,
    SettingsPatch,
    Stored,
    Usage,
)
from app.modules.sources import service as sources

router = APIRouter(prefix="/settings", tags=["settings"])


async def _out(settings: CompanySettings) -> SettingsOut:
    company_id, config = settings.company_id, get_settings()
    months, size = await sources.stored(company_id)
    usage = await ai.get_usage(company_id)
    return SettingsOut(
        schedule=Schedule(**settings.model_dump(include=set(Schedule.model_fields))),
        bi=Bi(
            url=f"{config.public_url.rstrip('/')}/api/v1/datasets/{settings.bi_token}.csv",
            last_read_at=settings.bi_last_read_at,
            rows=await datasets.count_rows(company_id),
        ),
        retention_months=settings.retention_months,
        stored=Stored(months=months, megabytes=round(size / 1_000_000, 1)),
        usage=Usage(
            **usage.model_dump(include=set(Usage.model_fields)),
            budget_usd=config.ai_monthly_budget_usd,
        ),
    )


@router.get("", summary="Schedule, BI link, retention and use of AI")
async def get_all(user: CurrentUserDep) -> SettingsOut:
    return await _out(await service.get(user.company_id))


@router.patch("", summary="Change the schedule or the retention")
async def update(user: CurrentUserDep, body: SettingsPatch) -> SettingsOut:
    return await _out(await service.update(user.company_id, body))


@router.post("/bi/rotate", summary="New BI link; the old one stops working")
async def rotate(user: CurrentUserDep) -> SettingsOut:
    return await _out(await service.rotate_bi_token(user.company_id))
