from httpx import AsyncClient

from tests.api import create_metric, log_in, on_time, upload_orders


async def test_each_company_has_its_own_settings_and_link(client: AsyncClient):
    await log_in(client)
    source = await upload_orders(client)
    await create_metric(client, on_time(source["id"]))
    await client.post("/api/v1/reports/2026-11")
    await client.post("/api/v1/reports/2026-11/approve")
    await client.patch("/api/v1/settings", json={"retention_months": 13})
    first = (await client.get("/api/v1/settings")).json()
    assert first["bi"]["rows"] == 3

    await log_in(client, email="otra@example.com", name="Otra Empresa")
    second = (await client.get("/api/v1/settings")).json()
    assert second["retention_months"] == 25
    assert (second["bi"]["rows"], second["stored"]["months"]) == (0, 0)
    assert second["bi"]["url"] != first["bi"]["url"]

    client.cookies.clear()
    path = second["bi"]["url"].removeprefix("http://localhost:5173")
    assert (await client.get(path)).text.count("\n") == 1  # only the header
    assert (await client.get("/api/v1/datasets/null.csv")).status_code == 404
    assert (await client.get("/api/v1/datasets/None.csv")).status_code == 404
