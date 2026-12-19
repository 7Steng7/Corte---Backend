from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, field_validator

from app.core.errors import NotFound, register_error_handlers


class Body(BaseModel):
    name: str
    password: str

    @field_validator("name")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Escribe un nombre.")
        return value


app = FastAPI()
register_error_handlers(app)


@app.get("/missing")
async def missing():
    raise NotFound("No hay datos para ese mes.")


@app.post("/body")
async def body(data: Body):
    return data


@app.get("/boom")
async def boom():
    raise RuntimeError("secret internals")


client = TestClient(app, raise_server_exceptions=False)


def test_domain_errors_use_problem_details():
    response = client.get("/missing")
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "No hay datos para ese mes.",
        "instance": "/missing",
    }


def test_validation_errors_name_the_field_as_the_panel_expects():
    response = client.post("/body", json={"name": " ", "password": "x"})
    assert response.status_code == 422
    # The panel drops "body." and "Value error, " to write the message next to the field.
    assert response.json()["errors"] == [
        {"field": "body.name", "message": "Value error, Escribe un nombre."}
    ]


def test_validation_errors_never_echo_the_input():
    response = client.post("/body", json={"name": "Ana", "password": ["my secret value"]})
    assert response.status_code == 422
    assert "my secret value" not in response.text


def test_unexpected_errors_hide_internals():
    response = client.get("/boom")
    assert response.status_code == 500
    assert "secret internals" not in response.text
    assert response.json()["title"] == "Internal Server Error"


def test_framework_errors_use_problem_details():
    assert client.get("/nope").headers["content-type"] == "application/problem+json"
    not_allowed = client.post("/missing")
    assert not_allowed.status_code == 405
    assert not_allowed.headers["allow"] == "GET"
