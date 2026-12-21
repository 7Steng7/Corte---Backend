import pytest
from httpx import AsyncClient
from pydantic import BaseModel

from app.core.config import get_settings
from app.modules.ai import service as ai
from app.modules.ai.service import AIUnavailable, BudgetReached
from tests.factories import make_company
from tests.fake_claude import FakeClaude


class Word(BaseModel):
    word: str


async def ask(company_id) -> str:
    reply = await ai.ask(
        company_id, model="claude-opus-5-5", system="s", content="c", schema=Word, effort="low"
    )
    return reply.value.word


@pytest.fixture
async def company_id(client: AsyncClient):
    company, _ = await make_company()
    return company.id


async def test_counts_the_cost_of_every_answer(company_id, claude: FakeClaude):
    claude.replies(word="hola")
    assert await ask(company_id) == "hola"
    # 100 tokens in at $4 and 50 out at $20 per million.
    assert (await ai.get_usage(company_id)).cost_usd == pytest.approx(0.0014)
    claude.replies(other="x")
    with pytest.raises(AIUnavailable):
        await ask(company_id)
    assert (await ai.get_usage(company_id)).cost_usd == pytest.approx(0.0028)


async def test_each_model_of_a_fallback_has_its_price(company_id, claude: FakeClaude):
    tokens = {"input_tokens": 1_000_000, "output_tokens": 0}
    cache = {"cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    claude.iterations = [
        {"type": "message", "model": "claude-opus-5-5", **tokens, **cache},
        {"type": "fallback_message", "model": "claude-opus-4-8", **tokens, **cache},
    ]
    claude.replies(word="hola")
    await ask(company_id)
    assert (await ai.get_usage(company_id)).cost_usd == pytest.approx(9)


async def test_stops_at_the_monthly_limit(company_id, claude: FakeClaude, monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_monthly_budget_usd", 0.001)
    claude.replies(word="hola")
    await ask(company_id)
    with pytest.raises(BudgetReached):
        await ask(company_id)
    assert len(claude.requests) == 1
    other, _ = await make_company(name="Otra", email="otra@example.com")
    claude.replies(word="hola")
    assert await ask(other.id) == "hola"
