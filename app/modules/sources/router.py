from beanie import PydanticObjectId
from fastapi import APIRouter, BackgroundTasks, UploadFile, status

from app.modules.auth.dependencies import CurrentUserDep
from app.modules.sources import service
from app.modules.sources.models import Source
from app.modules.sources.schemas import ColumnOut, ColumnsPatch, SourceOut

router = APIRouter(prefix="/sources", tags=["sources"])


def _out(source: Source) -> SourceOut:
    interrupted = source.status == "reading" and not service.is_reading(source)
    quality = source.quality
    no_period = bool(source.columns) and source.period_column is None
    return SourceOut(
        id=str(source.id),
        name=source.name,
        kind=source.kind,
        detail=source.detail,
        status="failed" if interrupted else source.status,
        error=service.INTERRUPTED if interrupted else source.error,
        rows=source.rows,
        updated_at=source.updated_at,
        warnings=sum([no_period, quality.out_of_period > 0, quality.missing_dimension > 0]),
        columns=[ColumnOut(**column.model_dump()) for column in source.columns],
        quality=quality,
    )


@router.get("", summary="Sources of the company")
async def list_sources(user: CurrentUserDep) -> list[SourceOut]:
    return [_out(source) for source in await service.list_sources(user.company_id)]


@router.post("", status_code=status.HTTP_201_CREATED, summary="Upload an Excel or CSV file")
async def upload(user: CurrentUserDep, file: UploadFile, tasks: BackgroundTasks) -> SourceOut:
    """Answers at once with status `reading`; the rows are read in the background."""
    source, pending = await service.receive(
        user.company_id, file.filename or "", file.size or 0, file.file
    )
    tasks.add_task(service.process, pending)
    return _out(source)


@router.patch("/{source_id}/columns", summary="Set how each column is used")
async def update_columns(
    user: CurrentUserDep, source_id: PydanticObjectId, body: ColumnsPatch
) -> SourceOut:
    usage = {column.name: column.usage for column in body.columns}
    return _out(await service.update_columns(user.company_id, source_id, usage))


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a source")
async def delete_source(user: CurrentUserDep, source_id: PydanticObjectId) -> None:
    await service.delete_source(user.company_id, source_id)
