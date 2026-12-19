import asyncio
from datetime import timedelta

import pytest

from app.core import rate_limit
from app.core.clock import utcnow
from app.core.errors import TooManyRequests
from app.core.rate_limit import RateLimit

pytestmark = pytest.mark.usefixtures("database")
MINUTE = timedelta(minutes=1)


async def test_counts_requests_that_arrive_at_the_same_time():
    results = await asyncio.gather(
        *(rate_limit.hit("a", limit=5, window=MINUTE) for _ in range(12)), return_exceptions=True
    )
    assert sum(result is None for result in results) == 5
    blocked = [result for result in results if result is not None]
    assert all(isinstance(error, TooManyRequests) for error in blocked)
    assert all(0 < error.retry_after <= 60 for error in blocked)


async def test_each_key_has_its_own_count():
    await rate_limit.hit("a", limit=1, window=MINUTE)
    await rate_limit.hit("b", limit=1, window=MINUTE)


async def test_starts_again_when_the_window_ends_even_before_the_ttl_index_runs():
    await rate_limit.hit("a", limit=1, window=MINUTE)
    with pytest.raises(TooManyRequests):
        await rate_limit.hit("a", limit=1, window=MINUTE)
    await RateLimit.find_all().set({RateLimit.expires_at: utcnow() - timedelta(seconds=1)})
    await rate_limit.hit("a", limit=1, window=MINUTE)


async def test_does_not_store_the_email():
    await rate_limit.hit("login-email:laura@example.com", limit=1, window=MINUTE)
    entry = await RateLimit.find_one()
    assert entry is not None
    assert "laura" not in entry.id
