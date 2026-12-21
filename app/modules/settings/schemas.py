from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field


class SchedulePatch(BaseModel):
    enabled: bool | None = None
    business_day: Annotated[int, Field(ge=1, le=10)] | None = None
    time: Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")] | None = None


class SettingsPatch(BaseModel):
    schedule: SchedulePatch | None = None
    # At least 13, to compare with the same month of the year before.
    retention_months: Annotated[int, Field(ge=13, le=37)] | None = None


class Schedule(BaseModel):
    enabled: bool
    business_day: int
    time: str
    next_run_at: datetime | None


class Bi(BaseModel):
    url: str
    last_read_at: datetime | None
    rows: int


class Stored(BaseModel):
    months: int
    megabytes: float


class Usage(BaseModel):
    month: str
    cost_usd: float
    budget_usd: float
    analyses: int
    questions: int
    suggestions: int


class SettingsOut(BaseModel):
    schedule: Schedule
    bi: Bi
    retention_months: int
    stored: Stored
    usage: Usage
