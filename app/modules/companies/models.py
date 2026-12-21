from datetime import datetime

from beanie import Document
from pydantic import Field

from app.core.clock import utcnow


class Company(Document):
    """The only collection without company_id: it is the company."""

    name: str
    timezone: str
    # ISO 3166 code: its holidays are not business days.
    country: str = "CO"
    created_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "companies"
