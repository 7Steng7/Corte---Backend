from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field
from pymongo import ASCENDING, IndexModel

from app.core.scoping import CompanyDocument
from app.modules.metrics.schemas import Snapshot
from app.modules.reports.facts import Fact, Figure

Status = Literal["draft", "approved"]
Trigger = Literal["schedule", "manual"]


class Group(BaseModel):
    """A metric in one part of the company, as the BI link publishes it."""

    metric_id: str
    dimension: str
    label: str
    value: float
    previous: float | None


class Report(CompanyDocument):
    """Keeps a copy of everything it shows: later uploads never change it."""

    period: str
    company_name: str
    status: Status = "draft"
    trigger: Trigger
    # Goes up with each change. A change is saved only over the version it started from.
    version: int = 1
    generated_at: datetime
    approved_at: datetime | None = None
    data_as_of: datetime
    summary: list[str]
    explanations: list[str]
    figures: list[Figure]
    observations: list[str]
    indicators: list[Snapshot]
    groups: list[Group] = Field(default_factory=list)
    facts: list[Fact]
    names: list[str] = Field(default_factory=list)
    # Who wrote it and how much was used; `model` is None when it was the code.
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    # Opens the approved report without a session.
    public_token: str | None = None

    class Settings:
        name = "reports"
        indexes = [  # noqa: RUF012
            IndexModel([("company_id", ASCENDING), ("period", ASCENDING)], unique=True),
            IndexModel(
                [("public_token", ASCENDING)],
                unique=True,
                partialFilterExpression={"public_token": {"$type": "string"}},
            ),
        ]
