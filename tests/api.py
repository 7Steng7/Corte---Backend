"""Shortcuts to use the API as the panel does."""

from typing import Any

from httpx import AsyncClient

from tests.factories import EMAIL, PASSWORD, make_company
from tests.files import NOVEMBER, OCTOBER, csv_file


async def log_in(client: AsyncClient, email: str = EMAIL, name: str = "Operaciones SAS") -> None:
    await make_company(name=name, email=email)
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200


async def upload(client: AsyncClient, content: bytes, name: str = "pedidos.csv") -> dict[str, Any]:
    """Uploads and returns the source once it has been read."""
    response = await client.post("/api/v1/sources", files={"file": (name, content)})
    assert response.status_code == 201, response.text
    sources = (await client.get("/api/v1/sources")).json()
    return next(source for source in sources if source["id"] == response.json()["id"])


async def upload_orders(client: AsyncClient) -> dict[str, Any]:
    return await upload(client, csv_file(*OCTOBER, *NOVEMBER))


def on_time(source_id: str, **changes: Any) -> dict[str, Any]:
    """Share of orders on time, without the cancelled ones: 66.7 % in November."""
    return {
        "name": "Entregas a tiempo",
        "source_id": source_id,
        "operation": "percent",
        "column": None,
        "condition": {"column": "a_tiempo", "op": "eq", "value": "Sí"},
        "filters": [{"column": "estado", "op": "neq", "value": "Cancelado"}],
        "dimensions": ["region"],
        "target": 95,
        "better": "higher",
        "format": "percent",
        "delta_kind": "absolute",
        **changes,
    }


async def create_metric(client: AsyncClient, definition: dict[str, Any]) -> dict[str, Any]:
    response = await client.post("/api/v1/metrics", json=definition)
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created
