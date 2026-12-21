import asyncio
from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from app.modules.automation import service as automation
from app.modules.reports import service as reports
from app.modules.reports.models import Report
from app.modules.settings.models import CompanySettings
from app.modules.sources.models import Source
from tests.api import create_metric, log_in, on_time, upload, upload_orders
from tests.files import csv_file

DAY = timedelta(days=1)
RUN = datetime.fromisoformat("2026-12-03T06:00:00-05:00")


async def due(**changes: Any) -> None:
    """The report of November is due on the third business day of December."""
    await automation.settings.ensure_all()
    await CompanySettings.find_all().set({"next_run_at": RUN, "cleaned_at": RUN, **changes})


async def saved() -> CompanySettings:
    found = await CompanySettings.find_one()
    assert found
    return found


@pytest.fixture
async def ready(client: AsyncClient) -> dict[str, Any]:
    await log_in(client)
    source = await upload_orders(client)
    await create_metric(client, on_time(source["id"]))
    await due()
    return source


async def test_writes_the_report_of_the_previous_month_once(ready):
    await automation.tick(RUN - timedelta(minutes=1))
    assert await Report.count() == 0
    # Two processes at the same minute.
    await asyncio.gather(automation.tick(RUN), automation.tick(RUN))
    [report] = await Report.find_all().to_list()
    assert (report.period, report.trigger, report.status) == ("2026-11", "schedule", "draft")
    settings = await saved()
    assert settings.next_run_at == datetime.fromisoformat("2027-01-06T06:00:00-05:00")
    assert settings.running_until is None


async def test_respects_a_report_made_by_hand(client: AsyncClient, ready):
    await client.post("/api/v1/reports/2026-11")
    await client.post("/api/v1/reports/2026-11/approve")
    await automation.tick(RUN)
    [report] = await Report.find_all().to_list()
    assert (report.trigger, report.status) == ("manual", "approved")
    assert (await saved()).next_run_at > RUN + 30 * DAY


async def test_waits_for_the_file_of_the_month(client: AsyncClient):
    await log_in(client)
    october = csv_file(["P1", "05/10/2026", "Caribe", "1", "Sí", "Entregado"])
    source = await upload(client, october)
    await create_metric(client, on_time(source["id"]))
    await due()
    await automation.tick(RUN)
    assert await Report.count() == 0
    assert (await saved()).next_run_at == RUN + DAY

    await upload(client, csv_file(["P2", "05/11/2026", "Caribe", "1", "Sí", "Entregado"]))
    await automation.tick(RUN + DAY)
    assert await Report.count() == 1
    assert (await saved()).next_run_at > RUN + 30 * DAY


async def test_a_disabled_schedule_does_nothing(ready):
    await due(enabled=False)
    await automation.tick(RUN + DAY)
    assert await Report.count() == 0


async def test_tries_again_when_something_breaks(ready, monkeypatch):
    async def broken(*_: Any) -> None:
        raise RuntimeError

    with monkeypatch.context() as patch:
        patch.setattr(reports, "create", broken)
        await automation.tick(RUN)
    await automation.tick(RUN + timedelta(minutes=5))
    assert await Report.count() == 0
    await automation.tick(RUN + timedelta(minutes=16))
    assert await Report.count() == 1


async def test_deletes_only_what_is_older_than_the_retention(client: AsyncClient, ready):
    old = ["A1", "05/11/2025", "Caribe", "1", "Sí", "Entregado"]
    older = ["A2", "31/10/2025", "Caribe", "1", "Sí", "Entregado"]
    await upload(client, csv_file(old, older))
    await upload(client, csv_file(older))
    await client.post("/api/v1/reports/2025-10")
    await due(next_run_at=None, retention_months=13)

    await automation.tick(RUN + DAY / 2)  # cleaned less than a day ago
    assert (await client.get("/api/v1/periods")).json()[-1] == "2025-10"
    before = (await client.get("/api/v1/metrics")).json()

    await automation.tick(RUN + DAY)
    assert (await client.get("/api/v1/periods")).json() == ["2026-11", "2026-10", "2025-11"]
    source = await Source.find_one()
    assert source and source.rows == 7
    files = Source.get_pymongo_collection().database["uploads.files"]
    assert (
        await files.count_documents({"metadata.company_id": source.company_id})
        == len(source.uploads)
        == 2
    )
    # The report keeps its copy, and the rest still works.
    assert (await client.get("/api/v1/reports/2025-10")).status_code == 200
    assert (await client.get("/api/v1/metrics")).json() == before
    assert (await client.get("/api/v1/overview/2025-11")).status_code == 200


async def test_a_source_can_be_left_empty_and_used_again(client: AsyncClient):
    await log_in(client)
    old = csv_file(["A1", "05/11/2020", "Caribe", "1", "Sí", "Entregado"])
    source = await upload(client, old)
    await create_metric(client, on_time(source["id"]))
    await due(next_run_at=None)
    await automation.tick(RUN + DAY)
    assert (await client.get("/api/v1/periods")).json() == []
    [empty] = (await client.get("/api/v1/sources")).json()
    assert (empty["rows"], len(empty["columns"])) == (0, 6)
    await upload_orders(client)
    assert len((await client.get("/api/v1/periods")).json()) == 2
