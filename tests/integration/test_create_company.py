import pytest

from app.modules.auth.models import User
from app.scripts.create_company import create
from tests.factories import EMAIL, PASSWORD

ANSWERS = {
    "company_name": "Operaciones Ejemplo SAS",
    "timezone": "America/Bogota",
    "name": "Laura Méndez",
    "email": EMAIL,
    "password": PASSWORD,
}


@pytest.fixture(autouse=True)
async def shared_connection(database: None, monkeypatch: pytest.MonkeyPatch):
    """The script opens and closes its own connection; here it uses the one of the tests."""

    class Connection:
        async def close(self) -> None: ...

    async def init_db(_: object) -> Connection:
        return Connection()

    monkeypatch.setattr("app.scripts.create_company.init_db", init_db)


async def test_creates_the_account(capsys):
    assert await create(ANSWERS)
    assert "Listo: Operaciones Ejemplo SAS" in capsys.readouterr().out
    assert await User.find_one(User.email == EMAIL) is not None


async def test_says_why_it_was_not_created(capsys):
    assert not await create({**ANSWERS, "password": "corta"})
    assert "entre 15 y 128 caracteres" in capsys.readouterr().out
