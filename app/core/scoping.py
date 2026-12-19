"""Base for every document that belongs to a company.

Queries go through `scoped()` / `get_scoped()`, which always add the company filter.
"""

from typing import Any, Self

from beanie import Document, PydanticObjectId
from beanie.odm.queries.find import FindMany


class CompanyDocument(Document):
    company_id: PydanticObjectId

    @classmethod
    def scoped(cls, company_id: PydanticObjectId, *filters: Any) -> FindMany[Self]:
        return cls.find(cls.company_id == company_id, *filters)

    @classmethod
    async def get_scoped(
        cls, company_id: PydanticObjectId, document_id: PydanticObjectId
    ) -> Self | None:
        return await cls.find_one(cls.id == document_id, cls.company_id == company_id)
