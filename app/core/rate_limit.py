"""Request limits, counted in MongoDB so they hold with several API processes."""

import hashlib
import math
from datetime import datetime, timedelta

from beanie import Document
from pymongo import ASCENDING, IndexModel, ReturnDocument

from app.core.clock import utcnow
from app.core.errors import TooManyRequests


class RateLimit(Document):
    """Holds no company data: the key is stored as a hash because it may contain an email."""

    id: str  # type: ignore[assignment]
    hits: int
    expires_at: datetime

    class Settings:
        name = "rate_limits"
        indexes = [  # noqa: RUF012
            IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0)
        ]


async def hit(key: str, *, limit: int, window: timedelta) -> None:
    """Counts one request; raises TooManyRequests over `limit` until the window ends."""
    now = utcnow()
    active = {"$gt": ["$expires_at", now]}
    # One atomic update: requests at the same time cannot skip the count.
    entry = await RateLimit.get_pymongo_collection().find_one_and_update(
        {"_id": hashlib.sha256(key.encode()).hexdigest()},
        [
            {
                "$set": {
                    "hits": {"$cond": [active, {"$add": ["$hits", 1]}, 1]},
                    "expires_at": {"$cond": [active, "$expires_at", now + window]},
                }
            }
        ],
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    assert entry is not None  # noqa: S101  # an upsert always returns the document
    if entry["hits"] > limit:
        raise TooManyRequests(max(1, math.ceil((entry["expires_at"] - now).total_seconds())))
