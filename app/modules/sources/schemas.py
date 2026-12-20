from datetime import datetime

from pydantic import BaseModel, Field

from app.modules.sources.models import ColumnType, ColumnUsage, Kind, Quality, Status


class ColumnOut(BaseModel):
    name: str
    type: ColumnType
    sample: str
    usage: ColumnUsage


class SourceOut(BaseModel):
    id: str
    name: str
    kind: Kind
    detail: str
    status: Status
    # Why the last file could not be added. The data from before is still there.
    error: str | None
    rows: int
    updated_at: datetime
    warnings: int
    columns: list[ColumnOut]
    quality: Quality


class ColumnUse(BaseModel):
    name: str = Field(max_length=200)
    usage: ColumnUsage


class ColumnsPatch(BaseModel):
    columns: list[ColumnUse] = Field(max_length=200)
