from typing import Any

from beanie import Document, init_beanie
from pymongo import AsyncMongoClient

from app.core.config import Settings
from app.core.rate_limit import RateLimit
from app.modules.ai.models import AIUsage
from app.modules.auth.models import Session, User
from app.modules.companies.models import Company
from app.modules.metrics.models import Metric
from app.modules.questions.models import Question
from app.modules.reports.models import Report
from app.modules.settings.models import CompanySettings
from app.modules.sources.models import Source

DOCUMENT_MODELS: list[type[Document]] = [
    Company,
    User,
    Session,
    RateLimit,
    Source,
    Metric,
    Report,
    AIUsage,
    Question,
    CompanySettings,
]


async def init_db(settings: Settings) -> AsyncMongoClient[dict[str, Any]]:
    """Connects and creates the indexes, so the app does not start without its database."""
    # tz_aware: dates come back in UTC with their time zone, like they are stored.
    client: AsyncMongoClient[dict[str, Any]] = AsyncMongoClient(
        settings.mongodb_uri.get_secret_value(), tz_aware=True
    )
    await init_beanie(database=client[settings.mongodb_db], document_models=DOCUMENT_MODELS)
    return client
