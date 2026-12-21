import csv
import io
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient

from app.modules.settings.models import CompanySettings
from tests.api import create_metric, log_in, on_time, upload_orders
from tests.fake_claude import FakeClaude

URL = "/api/v1/settings"
REPORT = "/api/v1/reports/2026-11"


@pytest.fixture(autouse=True)
async def session(client: AsyncClient) -> None:
    await log_in(client)


async def with_report(client: AsyncClient, **changes: Any) -> None:
    source = await upload_orders(client)
    await create_metric(client, on_time(source["id"], **changes))
    assert (await client.post(REPORT)).status_code == 201


async def read(client: AsyncClient, url: str) -> list[dict[str, str]]:
    response = await client.get(url.removeprefix("http://localhost:5173"))
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    return list(csv.DictReader(io.StringIO(response.text)))


async def test_starts_with_the_defaults(client: AsyncClient):
    settings = (await client.get(URL)).json()
    assert settings["bi"].pop("url").startswith("http://localhost:5173/api/v1/datasets/")
    assert settings["schedule"].pop("next_run_at") > datetime.now(UTC).isoformat()
    assert settings["usage"].pop("month") == f"{datetime.now(UTC):%Y-%m}"
    assert settings == {
        "schedule": {"enabled": True, "business_day": 3, "time": "06:00"},
        "bi": {"last_read_at": None, "rows": 0},
        "retention_months": 25,
        "stored": {"months": 0, "megabytes": 0},
        "usage": {
            "cost_usd": 0,
            "budget_usd": 10,
            "analyses": 0,
            "questions": 0,
            "suggestions": 0,
        },
    }
    assert (await client.get(URL)).json()["bi"]["url"].endswith(".csv")


async def test_changes_only_what_is_sent(client: AsyncClient):
    off = (await client.patch(URL, json={"schedule": {"enabled": False}})).json()
    assert off["schedule"] == {
        "enabled": False,
        "business_day": 3,
        "time": "06:00",
        "next_run_at": None,
    }
    body = {"schedule": {"enabled": True, "business_day": 1, "time": "08:00"}}
    on = (await client.patch(URL, json=body)).json()["schedule"]
    assert (on["enabled"], on["business_day"]) == (True, 1)
    assert "13:00:00" in on["next_run_at"]  # 8:00 in Bogotá
    kept = (await client.patch(URL, json={"retention_months": 13})).json()
    assert (kept["retention_months"], kept["schedule"]) == (13, on)


@pytest.mark.parametrize(
    "body",
    [
        {"retention_months": 12},
        {"retention_months": 38},
        {"schedule": {"time": "25:00"}},
        {"schedule": {"business_day": 0}},
    ],
)
async def test_rejects_values_out_of_range(client: AsyncClient, body):
    assert (await client.patch(URL, json=body)).status_code == 422


async def test_the_bi_link_has_only_approved_figures(client: AsyncClient):
    await with_report(client, name="=Entregas")
    url = (await client.get(URL)).json()["bi"]["url"]
    assert await read(client, url) == []
    await client.post(f"{REPORT}/approve")

    total, andina, caribe = await read(client, url)
    assert total | {"aprobado_en": ""} == {
        "periodo": "2026-11-01",
        "metrica": "'=Entregas",
        "dimension": "",
        "grupo": "",
        "valor": "66.666667",
        "valor_anterior": "50",
        "meta": "95",
        "cumple_meta": "no",
        "unidad": "%",
        "aprobado_en": "",
    }
    assert (andina["grupo"], andina["valor"]) == ("Andina", "100")
    assert (caribe["dimension"], caribe["valor"]) == ("region", "0")
    bi = (await client.get(URL)).json()["bi"]
    assert bi["rows"] == 3
    assert bi["last_read_at"] is not None


async def test_a_new_link_stops_the_old_one(client: AsyncClient):
    old = (await client.get(URL)).json()["bi"]["url"]
    new = (await client.post(f"{URL}/bi/rotate")).json()["bi"]["url"]
    assert new != old
    assert await read(client, new) == []
    response = await client.get(old.removeprefix("http://localhost:5173"))
    assert response.status_code == 404


async def test_shows_what_is_stored_and_spent(client: AsyncClient, claude: FakeClaude):
    claude.replies(questions=[])
    claude.says("Quedaron en 66,7 %.")
    await with_report(client)
    settings = (await client.get(URL)).json()
    assert settings["stored"]["months"] == 2
    assert settings["usage"]["analyses"] == 1
    assert settings["usage"]["suggestions"] == 3
    assert settings["usage"]["cost_usd"] == pytest.approx(0.0028)


async def test_the_home_screen_says_when_the_next_one_is(client: AsyncClient):
    await with_report(client)
    overview = (await client.get("/api/v1/overview/2026-11")).json()
    saved = await CompanySettings.find_one()
    assert saved and saved.next_run_at
    assert datetime.fromisoformat(overview["next_run_at"]) == saved.next_run_at
