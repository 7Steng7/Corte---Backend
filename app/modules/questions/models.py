from datetime import datetime
from typing import Literal

from beanie import PydanticObjectId
from pydantic import Field
from pymongo import ASCENDING, IndexModel

from app.core.clock import utcnow
from app.core.scoping import CompanyDocument

# What the code knows how to answer.
Kind = Literal["targets", "value", "ranking", "last_year"]


class Question(CompanyDocument):
    # What it calculates, so the same question is never suggested twice.
    key: str
    kind: Kind
    metric_id: PydanticObjectId | None = None
    dimension: str | None = None
    # The name when it was written: a suggestion about a renamed metric is written again.
    metric_name: str | None = None
    text: str
    # Other ways people ask it.
    variants: list[str] = Field(default_factory=list)
    # Dismissed ones are kept so they do not come back as suggestions.
    status: Literal["approved", "suggested", "dismissed"] = "suggested"
    created_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "questions"
        indexes = [  # noqa: RUF012
            IndexModel([("company_id", ASCENDING), ("key", ASCENDING)], unique=True)
        ]
