from pydantic import BaseModel, Field, field_validator

from app.modules.metrics.models import Better, Definition, DeltaKind, Format
from app.modules.metrics.numbers import shown


class MetricIn(Definition):
    @field_validator("name")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Escribe un nombre.")
        return value


class MetricOut(Definition):
    id: str


class BreakdownRow(BaseModel):
    label: str
    rows: int
    value: float | None


class Preview(BaseModel):
    period: str
    value: float | None
    previous: float | None
    rows: int
    breakdown: list[BreakdownRow]
    query: str


class Snapshot(BaseModel):
    """A metric in one month. Reports keep a copy, so an approved one never changes."""

    id: str
    name: str
    format: Format
    delta_kind: DeltaKind
    better: Better
    # None when the month has no data for it.
    value: float | None
    previous: float | None
    target: float | None
    # Up to 12 months, oldest first; the last one is this month.
    history: list[float] = Field(default_factory=list)

    @property
    def on_target(self) -> bool | None:
        if self.value is None or self.target is None:
            return None
        value, target = shown(self.value, self.format), shown(self.target, self.format)
        return value >= target if self.better == "higher" else value <= target
