from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.modules.metrics.models import Format


class QuestionOut(BaseModel):
    id: str
    text: str
    metric: str
    variants: list[str]
    status: Literal["approved", "suggested"]


class AskIn(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]


class Understood(BaseModel):
    id: str
    text: str


class Row(BaseModel):
    label: str
    value: float


class Answer(BaseModel):
    kind: Literal["answer"] = "answer"
    understood_as: Understood
    period: str
    text: str
    format: Format
    highlight: str | None = None
    rows: list[Row] = Field(default_factory=list)


class NoMetric(BaseModel):
    kind: Literal["no_metric"] = "no_metric"
    text: str
