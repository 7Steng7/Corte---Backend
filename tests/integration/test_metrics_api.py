from typing import Any

import pytest
from httpx import AsyncClient

from tests.api import create_metric, log_in, on_time, upload, upload_orders
from tests.files import NOVEMBER, csv_file

URL = "/api/v1/metrics"
SOUTH = [{"column": "region", "op": "eq", "value": "Sur"}]


@pytest.fixture
async def source(client: AsyncClient) -> dict[str, Any]:
    await log_in(client)
    return await upload_orders(client)


async def preview(client: AsyncClient, definition: dict[str, Any]) -> dict[str, Any]:
    response = await client.post(f"{URL}/preview", json=definition)
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


async def test_previews_the_last_month_without_a_name_yet(client: AsyncClient, source):
    result = await preview(client, on_time(source["id"], name=""))
    assert result == {
        "period": "2026-11",
        "value": 66.666667,
        "previous": 50,
        "rows": 3,
        "breakdown": [
            {"label": "Andina", "rows": 2, "value": 100},
            {"label": "Caribe", "rows": 1, "value": 0},
        ],
        "query": (
            "SELECT region, avg(a_tiempo = 'Sí') * 100 AS valor\nFROM fuente\n"
            "WHERE estado <> 'Cancelado' AND fecha BETWEEN ? AND ?\nGROUP BY region"
        ),
    }


@pytest.mark.parametrize(
    ("changes", "value"),
    [
        ({"operation": "count", "filters": []}, 4),
        ({"operation": "sum", "column": "dias"}, 7.5),
        ({"operation": "avg", "column": "dias"}, 2.5),
        ({"operation": "count", "filters": [{"column": "dias", "op": "eq", "value": "3,5"}]}, 1),
        ({"operation": "count", "filters": SOUTH}, 0),
        ({"operation": "avg", "column": "dias", "filters": SOUTH}, None),
    ],
)
async def test_operations(client: AsyncClient, source, changes, value):
    assert (await preview(client, on_time(source["id"], **changes)))["value"] == value


async def test_different_from_includes_rows_without_the_value(client: AsyncClient, source):
    await upload(client, csv_file(["P5", "07/11/2026", "Caribe", "1", "Sí", ""]))
    definition = on_time(source["id"], operation="count")
    assert (await preview(client, definition))["value"] == 4


@pytest.mark.parametrize(
    ("changes", "detail"),
    [
        ({"condition": None}, "Elige qué columna cuenta como sí."),
        ({"operation": "avg"}, "Elige la columna que se va a calcular."),
        ({"operation": "sum", "column": "region"}, "«region» no tiene números"),
        ({"dimensions": ["zona"]}, "ya no tiene la columna «zona»"),
        ({"filters": [{"column": "dias", "op": "eq", "value": "x"}]}, "no es un valor posible"),
    ],
)
async def test_explains_definitions_that_cannot_be_calculated(
    client: AsyncClient, source, changes, detail
):
    for url in (URL, f"{URL}/preview"):
        response = await client.post(url, json=on_time(source["id"], **changes))
        assert response.status_code == 422
        assert detail in response.json()["detail"]


async def test_text_in_a_definition_is_never_sql(client: AsyncClient, source):
    filters = [{"column": "region", "op": "eq", "value": "x' OR 1=1 --"}]
    result = await preview(client, on_time(source["id"], operation="count", filters=filters))
    assert result["value"] == 0


async def test_creates_changes_and_deletes(client: AsyncClient, source):
    created = await create_metric(client, on_time(source["id"], name="  Entregas   a tiempo "))
    assert created["name"] == "Entregas a tiempo"
    changed = on_time(source["id"], target=90)
    updated = await client.patch(f"{URL}/{created['id']}", json=changed)
    assert updated.json() == {**changed, "id": created["id"]}
    assert (await client.get(URL)).json() == [updated.json()]

    used = await client.delete(f"/api/v1/sources/{source['id']}")
    assert used.status_code == 409
    assert "«Entregas a tiempo»" in used.json()["detail"]
    assert (await client.delete(f"{URL}/{created['id']}")).status_code == 204
    assert (await client.delete(f"/api/v1/sources/{source['id']}")).status_code == 204


async def test_names_the_field_that_is_missing(client: AsyncClient, source):
    response = await client.post(URL, json=on_time(source["id"], name=" "))
    assert response.json()["errors"] == [
        {"field": "body.name", "message": "Value error, Escribe un nombre."}
    ]


async def test_needs_the_date_of_the_period(client: AsyncClient):
    await log_in(client)
    rows = [row[:1] + row[2:] for row in NOVEMBER]
    header = ["id_pedido", "region", "dias", "a_tiempo", "estado"]
    source = await upload(client, csv_file(*rows, header=header))
    response = await client.post(URL, json=on_time(source["id"]))
    assert "tiene la fecha del periodo" in response.json()["detail"]
