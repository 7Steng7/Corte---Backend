from httpx import AsyncClient

from tests.api import create_metric, log_in, on_time, upload_orders


async def test_a_company_cannot_use_or_change_the_metrics_of_another(client: AsyncClient):
    await log_in(client)
    source = await upload_orders(client)
    metric = await create_metric(client, on_time(source["id"]))
    await log_in(client, email="otra@example.com", name="Otra Empresa")

    assert (await client.get("/api/v1/metrics")).json() == []
    assert (await client.get("/api/v1/periods")).json() == []
    assert (await client.get("/api/v1/overview/2026-11")).status_code == 404
    url = f"/api/v1/metrics/{metric['id']}"
    body = on_time(source["id"])
    assert (await client.patch(url, json=body)).status_code == 404
    assert (await client.delete(url)).status_code == 404
    # Nor calculate over its data by naming its source.
    assert (await client.post("/api/v1/metrics", json=body)).status_code == 404
    assert (await client.post("/api/v1/metrics/preview", json=body)).status_code == 404
