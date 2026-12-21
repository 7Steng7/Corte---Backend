"""All configuration comes from environment variables (or .env in development).

Use `get_settings()` anywhere in the app. It is read once and cached.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    mongodb_uri: SecretStr
    mongodb_db: str = "corte"
    session_secret: SecretStr
    password_pepper: SecretStr
    allowed_origins: list[str] = ["http://localhost:5173"]
    # Where people open the panel. The links for BI tools start with it.
    public_url: str = "http://localhost:5173"
    # The monthly report and the deletion of old data.
    run_automation: bool = True
    # Without a key the reports are written by the code, with the same figures.
    anthropic_api_key: SecretStr | None = None
    report_model: str = "claude-opus-5-5"
    question_model: str = "claude-opus-5-5"
    # Per company. At the limit, the product goes on without AI until the next month.
    ai_monthly_budget_usd: float = Field(default=10, gt=0)

    @field_validator("session_secret", "password_pepper")
    @classmethod
    def long_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < MIN_SECRET_LENGTH:
            raise ValueError(f"must have at least {MIN_SECRET_LENGTH} characters")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
