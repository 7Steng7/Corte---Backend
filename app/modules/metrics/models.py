from datetime import datetime
from typing import Literal

from beanie import PydanticObjectId
from pydantic import BaseModel, Field
from pymongo import ASCENDING, IndexModel

from app.core.clock import utcnow
from app.core.scoping import CompanyDocument

Operation = Literal["sum", "avg", "count", "percent"]
Format = Literal["integer", "percent", "days", "currency", "decimal"]
DeltaKind = Literal["relative", "absolute"]
Better = Literal["higher", "lower"]


class Filter(BaseModel):
    column: str = Field(max_length=200)
    op: Literal["eq", "neq"]
    value: str = Field(max_length=200)


class Definition(BaseModel):
    """What the visual editor builds. It is turned into a query; nobody writes SQL."""

    name: str = Field(max_length=120)
    source_id: PydanticObjectId
    operation: Operation
    column: str | None = Field(default=None, max_length=200)
    condition: Filter | None = None
    filters: list[Filter] = Field(default_factory=list, max_length=20)
    dimensions: list[str] = Field(default_factory=list, max_length=10)
    target: float | None = Field(default=None, allow_inf_nan=False)
    better: Better
    format: Format
    delta_kind: DeltaKind


class Metric(CompanyDocument, Definition):
    created_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "metrics"
        indexes = [  # noqa: RUF012
            IndexModel([("company_id", ASCENDING), ("source_id", ASCENDING)])
        ]
