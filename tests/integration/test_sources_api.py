from datetime import timedelta

import pytest
from httpx import AsyncClient

from app.core.clock import utcnow
from app.modules.sources import service, storage
from app.modules.sources.models import Source
from tests.api import log_in, upload, upload_orders
from tests.files import HEADER, NOVEMBER, OCTOBER, csv_file, excel_file

URL = "/api/v1/sources"


@pytest.fixture(autouse=True)
async def logged_in(client: AsyncClient) -> None:
    await log_in(client)


async def test_answers_before_reading_and_then_shows_the_columns(client: AsyncClient):
    assert (await client.get(URL)).json() == []
    response = await client.post(URL, files={"file": ("pedidos.csv", csv_file(*NOVEMBER))})
    assert response.status_code == 201
    assert (response.json()["status"], response.json()["columns"]) == ("reading", [])

    [source] = (await client.get(URL)).json()
    assert source["status"] == "ready"
    assert source["detail"] == "CSV · separado por punto y coma"
    assert source["rows"] == 4
    assert source["columns"][1] == {
        "name": "fecha",
        "type": "date",
        "sample": "03/11/2026",
        "usage": "period_date",
    }
    assert source["quality"] == {
        "read": 4,
        "duplicates": 0,
        "out_of_period": 0,
        "missing_dimension": 0,
    }


async def test_the_next_month_joins_the_source_with_the_same_columns(client: AsyncClient):
    first = await upload(client, csv_file(*OCTOBER), "pedidos-octubre.csv")
    second = await upload(client, excel_file(*NOVEMBER), "pedidos-noviembre.xlsx")
    assert second["id"] == first["id"]
    assert second["rows"] == 6
    source = await Source.find_one()
    assert source is not None
    assert source.periods == ["2026-11", "2026-10"]


async def test_warns_when_a_column_changed_its_name(client: AsyncClient):
    await upload_orders(client)
    renamed = ["zona" if name == "region" else name for name in HEADER]
    file = csv_file(*NOVEMBER, header=renamed)
    response = await client.post(URL, files={"file": ("pedidos.csv", file)})
    assert response.status_code == 422
    assert "falta «region» y aparece «zona»" in response.json()["detail"]


async def test_a_file_that_fails_keeps_the_previous_data(client: AsyncClient):
    await upload_orders(client)
    bad = ["P20", "01/12/2026", "Caribe", "tres", "Sí", "Entregado"]
    source = await upload(client, csv_file(bad))
    assert source["status"] == "failed"
    assert "trae «tres» en la fila 2" in source["error"]
    assert source["rows"] == 6

    fixed = await upload(client, csv_file([*bad[:3], "3", *bad[4:]]))
    assert (fixed["status"], fixed["error"], fixed["rows"]) == ("ready", None, 7)


@pytest.mark.parametrize(
    ("name", "content", "status", "detail"),
    [
        ("reporte.pdf", b"x", 422, "Solo se aceptan archivos de Excel (.xlsx) o CSV."),
        ("vacio.csv", b"", 422, "El archivo está vacío."),
        ("grande.csv", b"a" * (service.MAX_BYTES + 1), 413, "El archivo pesa más de 20 MB."),
    ],
)
async def test_rejects_files_it_cannot_use(client: AsyncClient, name, content, status, detail):
    response = await client.post(URL, files={"file": (name, content)})
    assert (response.status_code, response.json()["detail"]) == (status, detail)
    assert (await client.get(URL)).json() == []


async def test_one_file_at_a_time_unless_the_reading_was_interrupted(client: AsyncClient):
    await upload_orders(client)
    await Source.find_all().set({Source.status: "reading", Source.reading_since: utcnow()})
    file = {"file": ("pedidos.csv", csv_file(*NOVEMBER))}
    assert (await client.post(URL, files=file)).status_code == 409

    long_ago = utcnow() - service.READING_LIMIT - timedelta(seconds=1)
    await Source.find_all().set({Source.reading_since: long_ago})
    [source] = (await client.get(URL)).json()
    assert (source["status"], source["error"]) == ("failed", service.INTERRUPTED)
    assert (await upload_orders(client))["status"] == "ready"


async def test_changes_how_columns_are_used_and_counts_again(client: AsyncClient):
    source = await upload(client, csv_file(*NOVEMBER, ["P5", "07/11/2026", "", "1", "Sí", "x"]))
    assert (source["quality"]["missing_dimension"], source["warnings"]) == (1, 1)
    url = f"{URL}/{source['id']}/columns"
    body = {"columns": [{"name": "region", "usage": "filter"}]}
    updated = (await client.patch(url, json=body)).json()
    assert (updated["quality"]["missing_dimension"], updated["warnings"]) == (0, 0)
    assert updated["columns"][2]["usage"] == "filter"


@pytest.mark.parametrize(
    ("name", "usage", "detail"),
    [
        ("region", "period_date", "no tiene fechas"),
        ("region", "measure", "no tiene números"),
        ("otra", "filter", "no tiene la columna"),
    ],
)
async def test_rejects_uses_that_make_no_sense(client: AsyncClient, name, usage, detail):
    source = await upload_orders(client)
    body = {"columns": [{"name": name, "usage": usage}]}
    response = await client.patch(f"{URL}/{source['id']}/columns", json=body)
    assert response.status_code == 422
    assert detail in response.json()["detail"]


async def test_deletes_the_source_and_its_rows(client: AsyncClient):
    created = await upload_orders(client)
    source = await Source.find_one()
    assert source is not None
    assert (await client.delete(f"{URL}/{created['id']}")).status_code == 204
    assert (await client.get(URL)).json() == []
    with pytest.raises(Exception, match="no file"):
        await storage.load(source.uploads)
