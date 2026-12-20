from datetime import datetime
from typing import Literal

from beanie import PydanticObjectId
from pydantic import BaseModel, Field
from pymongo import ASCENDING, IndexModel

from app.core.clock import utcnow
from app.core.scoping import CompanyDocument

Kind = Literal["excel", "csv"]
ColumnType = Literal["text", "number", "date", "boolean"]
ColumnUsage = Literal["id", "period_date", "dimension", "measure", "filter", "ignore"]
Status = Literal["reading", "ready", "failed"]


class Column(BaseModel):
    # Name of the column in the stored data. Queries use it, never the name from the file.
    key: str
    name: str
    type: ColumnType
    usage: ColumnUsage
    sample: str = ""
    decimal: Literal[",", "."] = ","


class Upload(BaseModel):
    """One file that was read. Its rows are a Parquet file in GridFS."""

    file_id: PydanticObjectId
    filename: str
    uploaded_at: datetime


class Quality(BaseModel):
    read: int = 0
    duplicates: int = 0
    out_of_period: int = 0
    missing_dimension: int = 0


class Source(CompanyDocument):
    name: str
    kind: Kind
    detail: str
    status: Status = "reading"
    error: str | None = None
    reading_since: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    columns: list[Column] = Field(default_factory=list)
    uploads: list[Upload] = Field(default_factory=list)
    # Calculated each time the data or the use of its columns changes.
    rows: int = 0
    quality: Quality = Field(default_factory=Quality)
    periods: list[str] = Field(default_factory=list)

    class Settings:
        name = "sources"
        indexes = [IndexModel([("company_id", ASCENDING)])]  # noqa: RUF012

    def column(self, name: str) -> Column | None:
        return next((column for column in self.columns if column.name == name), None)

    @property
    def period_column(self) -> Column | None:
        return next((column for column in self.columns if column.usage == "period_date"), None)
