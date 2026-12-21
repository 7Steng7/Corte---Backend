"""The only door to Claude: counts what each company spends and stops at its monthly limit."""

import logging
from dataclasses import dataclass
from typing import Literal

import anthropic
from anthropic.types.beta import BetaUsage
from beanie import PydanticObjectId
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.modules.ai.models import AIUsage
from app.modules.companies import service as companies

logger = logging.getLogger(__name__)

Use = Literal["analyses", "questions", "suggestions"]
Effort = Literal["low", "medium", "high"]

# USD per million tokens, input and output: https://platform.claude.com/docs/en/about-claude/pricing
_PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-opus-4-8": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.1, 0.5),
}
# For a model that is not in the list: better to count too much than too little.
_HIGHEST_PRICE = (10.0, 50.0)


class AIUnavailable(Exception):
    """No key, no answer or an answer that cannot be used. The product goes on without it."""


class BudgetReached(AIUnavailable):
    """The company spent its limit for this month."""


@dataclass(frozen=True)
class Reply[T: BaseModel]:
    value: T
    model: str
    input_tokens: int
    output_tokens: int


def _client() -> anthropic.AsyncAnthropic:
    key = get_settings().anthropic_api_key
    if key is None or not key.get_secret_value():
        raise AIUnavailable
    return anthropic.AsyncAnthropic(api_key=key.get_secret_value(), timeout=120, max_retries=1)


async def get_usage(company_id: PydanticObjectId) -> AIUsage:
    """This month's, saved or not."""
    month = f"{await companies.today(company_id):%Y-%m}"
    usage = await AIUsage.scoped(company_id, AIUsage.month == month).first_or_none()
    return usage or AIUsage(company_id=company_id, month=month)


async def count(company_id: PydanticObjectId, use: Use, number: int = 1) -> None:
    """Counts finished work, which may have taken more than one call."""
    await _add(company_id, {use: number})


async def ask[T: BaseModel](
    company_id: PydanticObjectId,
    *,
    model: str,
    system: str,
    content: str,
    schema: type[T],
    effort: Effort,
) -> Reply[T]:
    """One question with an answer in the shape of `schema`. Raises AIUnavailable."""
    client = _client()
    usage = await get_usage(company_id)
    if usage.cost_usd >= get_settings().ai_monthly_budget_usd:
        raise BudgetReached
    try:
        async with client:
            response = await client.beta.messages.create(
                model=model,
                max_tokens=16_000,
                system=system,
                messages=[{"role": "user", "content": content}],
                output_config={
                    "effort": effort,
                    "format": {
                        "type": "json_schema",
                        "schema": anthropic.transform_schema(schema),
                    },
                },
                # If a safety filter declines by mistake, another model answers in the same call.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
    except anthropic.APIStatusError as exc:
        # Never the message: it could repeat data of the company.
        logger.warning("Claude answered %s (request %s)", exc.status_code, exc.request_id)
        raise AIUnavailable from exc
    except anthropic.APIConnectionError as exc:
        logger.warning("Could not reach Claude: %s", type(exc).__name__)
        raise AIUnavailable from exc

    # Before looking at the answer: a useless one is paid too.
    await _add(company_id, {"cost_usd": cost(response.model, response.usage)})
    if response.stop_reason != "end_turn":
        logger.warning("Claude stopped with %s", response.stop_reason)
        raise AIUnavailable
    text = "".join(block.text for block in response.content if block.type == "text")
    try:
        value = schema.model_validate_json(text)
    except ValidationError as exc:
        logger.warning("Claude gave an answer with another shape")
        raise AIUnavailable from exc
    return Reply(value, response.model, response.usage.input_tokens, response.usage.output_tokens)


def cost(model: str, usage: BetaUsage) -> float:
    """When another model had to answer, each one is charged at its own price."""
    parts = [
        (item.model, item.input_tokens, item.output_tokens)
        for item in usage.iterations or []
        if item.type in ("message", "fallback_message")
    ] or [(model, usage.input_tokens, usage.output_tokens)]
    total = 0.0
    for name, tokens_in, tokens_out in parts:
        price_in, price_out = _PRICES.get(str(name), _HIGHEST_PRICE)
        total += (tokens_in * price_in + tokens_out * price_out) / 1_000_000
    return total


async def _add(company_id: PydanticObjectId, amounts: dict[str, float]) -> None:
    month = f"{await companies.today(company_id):%Y-%m}"
    zero = {"cost_usd": 0.0, "analyses": 0, "questions": 0, "suggestions": 0}
    await AIUsage.get_pymongo_collection().update_one(
        {"company_id": company_id, "month": month},
        {"$inc": amounts, "$setOnInsert": {k: v for k, v in zero.items() if k not in amounts}},
        upsert=True,
    )
