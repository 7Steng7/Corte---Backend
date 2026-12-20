from httpx import AsyncClient

from app.modules.sources.models import Source
from tests.api import log_in, upload_orders


async def test_a_company_cannot_see_change_or_delete_the_sources_of_another(client: AsyncClient):
    await log_in(client)
    theirs = await upload_orders(client)
    await log_in(client, email="otra@example.com", name="Otra Empresa")

    assert (await client.get("/api/v1/sources")).json() == []
    url = f"/api/v1/sources/{theirs['id']}"
    assert (await client.patch(f"{url}/columns", json={"columns": []})).status_code == 404
    assert (await client.delete(url)).status_code == 404

    mine = await upload_orders(client)
    assert mine["id"] != theirs["id"], "the same columns never join data of two companies"
    assert mine["rows"] == theirs["rows"]
    assert await Source.count() == 2
