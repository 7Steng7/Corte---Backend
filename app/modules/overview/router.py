from fastapi import APIRouter

from app.modules.auth.dependencies import CurrentUserDep
from app.modules.metrics import service as metrics
from app.modules.overview import service
from app.modules.overview.schemas import Overview

router = APIRouter(tags=["overview"])


@router.get("/periods", summary="Months with data, the most recent first")
async def list_periods(user: CurrentUserDep) -> list[str]:
    return await metrics.list_periods(user.company_id)


@router.get("/overview/{period}", summary="The month at a glance")
async def get_overview(user: CurrentUserDep, period: str) -> Overview:
    return await service.get_overview(user.company_id, period)
