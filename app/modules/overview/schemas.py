from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.modules.metrics.models import Better, Format
from app.modules.metrics.schemas import Snapshot


class ReportSummary(BaseModel):
    status: Literal["draft", "approved"]
    generated_at: datetime
    trigger: Literal["schedule", "manual"]
    observations: int
    verified: int


class HighlightRow(BaseModel):
    label: str
    value: float


class Highlight(BaseModel):
    metric_id: str
    title: str
    target: float | None
    format: Format
    better: Better
    rows: list[HighlightRow]


class Overview(BaseModel):
    period: str
    data_as_of: datetime
    report: ReportSummary | None
    next_run_at: datetime | None
    metrics: list[Snapshot]
    highlight: Highlight | None
