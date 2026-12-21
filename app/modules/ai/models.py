from pymongo import ASCENDING, IndexModel

from app.core.scoping import CompanyDocument


class AIUsage(CompanyDocument):
    """What a company spent on Claude in one month of its calendar."""

    month: str
    cost_usd: float = 0
    analyses: int = 0
    questions: int = 0
    suggestions: int = 0

    class Settings:
        name = "ai_usage"
        indexes = [  # noqa: RUF012
            IndexModel([("company_id", ASCENDING), ("month", ASCENDING)], unique=True)
        ]
