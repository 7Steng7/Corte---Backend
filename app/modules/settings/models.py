from datetime import datetime

from pydantic import Field
from pymongo import ASCENDING, IndexModel

from app.core.scoping import CompanyDocument


class CompanySettings(CompanyDocument):
    # The automatic report: on this business day of each month it writes the month before.
    enabled: bool = True
    business_day: int = 3
    time: str = "06:00"
    next_run_at: datetime | None
    # Taken by one process until then; if it stops halfway, another one tries again.
    running_until: datetime | None = None
    # Opens the approved figures without a session, for BI tools.
    bi_token: str
    bi_last_read_at: datetime | None = None
    retention_months: int = Field(default=25)
    cleaned_at: datetime

    class Settings:
        name = "settings"
        indexes = [  # noqa: RUF012
            IndexModel([("company_id", ASCENDING)], unique=True),
            IndexModel([("bi_token", ASCENDING)], unique=True),
            IndexModel([("next_run_at", ASCENDING)]),
        ]
