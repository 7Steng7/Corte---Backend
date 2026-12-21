from httpx import AsyncClient

from tests.api import create_metric, log_in, on_time, upload_orders


async def test_a_company_cannot_see_or_ask_the_questions_of_another(client: AsyncClient):
    await log_in(client)
    source = await upload_orders(client)
    await create_metric(client, on_time(source["id"]))
    [first, *_] = (await client.get("/api/v1/questions")).json()
    await client.post(f"/api/v1/questions/{first['id']}/approve")
    await log_in(client, email="otra@example.com", name="Otra Empresa")

    assert (await client.get("/api/v1/questions")).json() == []
    answer = await client.post("/api/v1/questions/ask", json={"text": first["text"]})
    assert answer.json()["kind"] == "no_metric"
    url = f"/api/v1/questions/{first['id']}"
    assert (await client.post(f"{url}/approve")).status_code == 404
    assert (await client.delete(url)).status_code == 404
