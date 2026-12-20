import pytest
from httpx import AsyncClient

from app.modules.metrics.models import Metric
from tests.api import create_metric, log_in, on_time, upload_orders


@pytest.fixture(autouse=True)
async def logged_in(client: AsyncClient) -> None:
    await log_in(client)


async def test_a_new_company_has_no_months(client: AsyncClient):
    assert (await client.get("/api/v1/periods")).json() == []
    response = await client.get("/api/v1/overview/2026-11")
    assert (response.status_code, response.json()["detail"]) == (404, "No hay datos para ese mes.")


async def test_shows_every_metric_of_the_month(client: AsyncClient):
    source = await upload_orders(client)
    orders = on_time(source["id"], name="Pedidos", operation="count", target=None, filters=[])
    count = await create_metric(client, orders)
    share = await create_metric(client, on_time(source["id"]))

    assert (await client.get("/api/v1/periods")).json() == ["2026-11", "2026-10"]
    overview = (await client.get("/api/v1/overview/2026-11")).json()

    assert overview["data_as_of"] == "2026-11-06T23:59:00-05:00"
    assert overview["report"] is None
    values = [(m["id"], m["value"], m["previous"], m["history"]) for m in overview["metrics"]]
    assert values == [
        (count["id"], 4, 2, [2, 4]),
        (share["id"], 66.666667, 50, [50, 66.666667]),
    ]
    # The one off its target comes first.
    assert overview["highlight"] == {
        "metric_id": share["id"],
        "title": "Entregas a tiempo por region",
        "target": 95,
        "format": "percent",
        "better": "higher",
        "rows": [{"label": "Andina", "value": 100}, {"label": "Caribe", "value": 0}],
    }


async def test_the_first_month_has_nothing_to_compare_with(client: AsyncClient):
    source = await upload_orders(client)
    await create_metric(client, on_time(source["id"]))
    [metric] = (await client.get("/api/v1/overview/2026-10")).json()["metrics"]
    assert (metric["value"], metric["previous"], metric["history"]) == (50, None, [50])


async def test_a_metric_that_stopped_working_does_not_break_the_month(client: AsyncClient):
    source = await upload_orders(client)
    await create_metric(client, on_time(source["id"]))
    await Metric.find_all().set({"dimensions": ["zona"]})
    overview = await client.get("/api/v1/overview/2026-11")
    assert overview.status_code == 200
    assert overview.json()["metrics"][0]["value"] is None
