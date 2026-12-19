"""The company filter every module relies on."""

import pytest
from beanie import PydanticObjectId, init_beanie
from pymongo import AsyncMongoClient

from app.core.config import get_settings
from app.core.scoping import CompanyDocument


class Note(CompanyDocument):
    text: str

    class Settings:
        name = "test_notes"


@pytest.fixture
async def notes(database: None):
    settings = get_settings()
    client = AsyncMongoClient(settings.mongodb_uri.get_secret_value())
    await init_beanie(database=client[settings.mongodb_db], document_models=[Note])
    ours, theirs = PydanticObjectId(), PydanticObjectId()
    mine = await Note(company_id=ours, text="nuestra").insert()
    other = await Note(company_id=theirs, text="ajena").insert()
    yield ours, mine, other
    await Note.delete_all()
    await client.close()


async def test_lists_only_the_documents_of_the_company(notes):
    company_id, mine, _ = notes
    assert [note.id for note in await Note.scoped(company_id).to_list()] == [mine.id]


async def test_does_not_find_the_document_of_another_company_by_id(notes):
    company_id, mine, other = notes
    assert await Note.get_scoped(company_id, mine.id) is not None
    assert await Note.get_scoped(company_id, other.id) is None


async def test_does_not_delete_the_documents_of_another_company(notes):
    company_id, _, other = notes
    await Note.scoped(company_id, Note.id == other.id).delete()
    assert await Note.get(other.id) is not None
