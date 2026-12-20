from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.modules.metrics.schemas import Snapshot
from app.modules.reports.facts import Figure
from app.modules.reports.models import Status, Trigger

Paragraph = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


class TextIn(BaseModel):
    summary: list[Paragraph] = Field(max_length=20)
    explanations: list[Paragraph] = Field(max_length=20)


class ReportOut(BaseModel):
    period: str
    status: Status
    trigger: Trigger
    generated_at: datetime
    approved_at: datetime | None
    data_as_of: datetime
    summary: list[str]
    explanations: list[str]
    figures: list[Figure]
    observations: list[str]
    indicators: list[Snapshot]
    pdf_url: str | None
    # Address inside the panel that opens the report without a session.
    web_url: str | None


class PublicReport(BaseModel):
    """What anyone with the link sees: no drafts, observations or checks."""

    company: str
    period: str
    data_as_of: datetime
    generated_at: datetime
    summary: list[str]
    explanations: list[str]
    indicators: list[Snapshot]
    pdf_url: str
