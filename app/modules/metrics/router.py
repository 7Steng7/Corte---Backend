from beanie import PydanticObjectId
from fastapi import APIRouter, BackgroundTasks, status

from app.modules.auth.dependencies import CurrentUserDep
from app.modules.metrics import service
from app.modules.metrics.models import Definition, Metric
from app.modules.metrics.schemas import MetricIn, MetricOut, Preview
from app.modules.questions import bank

router = APIRouter(prefix="/metrics", tags=["metrics"])


def _out(metric: Metric) -> MetricOut:
    return MetricOut(id=str(metric.id), **metric.model_dump(include=set(Definition.model_fields)))


@router.get("", summary="Metrics of the company")
async def list_metrics(user: CurrentUserDep) -> list[MetricOut]:
    return [_out(metric) for metric in await service.list_metrics(user.company_id)]


@router.post("", status_code=status.HTTP_201_CREATED, summary="Create a metric")
async def create(user: CurrentUserDep, body: MetricIn, tasks: BackgroundTasks) -> MetricOut:
    metric = await service.create(user.company_id, body)
    tasks.add_task(bank.sync, user.company_id)
    return _out(metric)


@router.post("/preview", summary="Calculate a definition without saving it")
async def preview(user: CurrentUserDep, body: Definition) -> Preview:
    return await service.preview(user.company_id, body)


@router.patch("/{metric_id}", summary="Change a metric")
async def update(
    user: CurrentUserDep, metric_id: PydanticObjectId, body: MetricIn, tasks: BackgroundTasks
) -> MetricOut:
    metric = await service.update(user.company_id, metric_id, body)
    tasks.add_task(bank.sync, user.company_id)
    return _out(metric)


@router.delete("/{metric_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a metric")
async def delete(user: CurrentUserDep, metric_id: PydanticObjectId, tasks: BackgroundTasks) -> None:
    await service.delete(user.company_id, metric_id)
    tasks.add_task(bank.sync, user.company_id)
