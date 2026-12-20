from httpx import AsyncClient

from tests.api import create_metric, log_in, on_time, upload_orders

URL = "/api/v1/reports/2026-11"


async def approved(client: AsyncClient) -> dict:
    await log_in(client)
    source = await upload_orders(client)
    await create_metric(client, on_time(source["id"]))
    await client.post(URL)
    return (await client.post(f"{URL}/approve")).json()


async def test_a_company_cannot_see_or_change_the_report_of_another(client: AsyncClient):
    report = await approved(client)
    await log_in(client, email="otra@example.com", name="Otra Empresa")

    body = {"summary": ["x"], "explanations": []}
    assert (await client.get(URL)).status_code == 404
    assert (await client.get(report["pdf_url"])).status_code == 404
    assert (await client.patch(URL, json=body)).status_code == 404
    for action in ("", "/approve", "/regenerate"):
        assert (await client.post(URL + action)).status_code == 404


async def test_the_link_opens_only_its_approved_report(client: AsyncClient):
    report = await approved(client)
    token = report["web_url"].removeprefix("/r/")
    client.cookies.clear()

    public = await client.get(f"/api/v1/public/reports/{token}")
    assert public.status_code == 200
    assert public.headers["cache-control"] == "private, no-store"
    assert set(public.json()) == {
        "company",
        "period",
        "data_as_of",
        "generated_at",
        "summary",
        "explanations",
        "indicators",
        "pdf_url",
    }
    assert (await client.get(public.json()["pdf_url"])).content.startswith(b"%PDF-")
    assert len(token) >= 43
    for other in ("null", "None", token[:-1]):
        assert (await client.get(f"/api/v1/public/reports/{other}")).status_code == 404
