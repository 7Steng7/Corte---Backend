import asyncio

import pytest
from httpx import AsyncClient

from app.modules.reports import writer
from app.modules.reports.models import Report
from tests.api import create_metric, log_in, on_time, upload, upload_orders
from tests.fake_claude import FakeClaude
from tests.files import csv_file

URL = "/api/v1/reports/2026-11"
GOOD = "Las entregas a tiempo subieron a 66,7 %, 28,3 puntos bajo la meta del 95 %."


@pytest.fixture
def claude(monkeypatch: pytest.MonkeyPatch) -> FakeClaude:
    fake = FakeClaude()
    monkeypatch.setattr(writer, "_client", fake.client)
    return fake


@pytest.fixture(autouse=True)
async def metric(client: AsyncClient) -> None:
    await log_in(client)
    source = await upload_orders(client)
    await create_metric(client, on_time(source["id"]))


async def test_writes_checks_and_approves(client: AsyncClient, claude: FakeClaude):
    claude.says(
        GOOD, explanations=("Caribe quedó en 0,0 %.",), observations=("Confirma a Caribe.",)
    )
    assert (await client.get(URL)).status_code == 404
    created = await client.post(URL)
    assert created.status_code == 201, created.text
    report = created.json()
    assert report["summary"] == [GOOD]
    assert all(figure["matches"] for figure in report["figures"])
    assert [figure["text"] for figure in report["figures"]] == ["66,7 %", "28,3", "95 %", "0,0 %"]
    assert report["observations"] == [
        "Confirma a Caribe.",
        "Los datos llegan hasta el día 6 de noviembre 2026: el mes puede estar incompleto.",
    ]
    assert (report["status"], report["trigger"]) == ("draft", "manual")
    assert (report["pdf_url"], report["web_url"]) == (None, None)
    assert (await client.get(URL)).json() == report
    assert (await client.post(URL)).status_code == 409

    overview = (await client.get("/api/v1/overview/2026-11")).json()["report"]
    assert (overview["status"], overview["verified"], overview["observations"]) == ("draft", 4, 2)
    assert (await client.get(f"{URL}/pdf")).status_code == 409

    approved = (await client.post(f"{URL}/approve")).json()
    assert approved["status"] == "approved"
    assert (await client.post(f"{URL}/approve")).json() == approved
    pdf = await client.get(approved["pdf_url"])
    assert (pdf.headers["content-type"], pdf.content[:5]) == ("application/pdf", b"%PDF-")
    assert 'filename="reporte-2026-11.pdf"' in pdf.headers["content-disposition"]


async def test_sends_only_calculated_totals(client: AsyncClient, claude: FakeClaude):
    claude.says(GOOD)
    await client.post(URL)
    [request] = claude.requests
    assert request["model"] == "claude-opus-5-5"
    assert request["fallbacks"] == "default"
    assert request["output_config"]["effort"] == "medium"
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert claude.headers and "server-side-fallback" in claude.headers["anthropic-beta"]
    content = request["messages"][0]["content"]
    assert '"mes": "66,7 %"' in content
    assert "Andina" in content  # a group
    assert "P1" not in content  # a row


async def test_asks_again_when_a_figure_is_wrong(client: AsyncClient, claude: FakeClaude):
    claude.says("Subieron a 70 %.")
    claude.says(GOOD)
    assert (await client.post(URL)).json()["summary"] == [GOOD]
    assert "70 %" in claude.requests[1]["messages"][0]["content"]
    saved = await Report.find_one()
    assert saved and (saved.input_tokens, saved.output_tokens) == (200, 100)


async def test_a_wrong_figure_cannot_be_approved(client: AsyncClient, claude: FakeClaude):
    claude.says("Subieron a 70 %.", observations=("Son 44 casos.",))
    claude.says("Subieron a 71 %.", observations=("Son 44 casos.",))
    report = (await client.post(URL)).json()
    assert [f["matches"] for f in report["figures"]] == [False]
    assert "Son 44 casos." not in report["observations"]
    rejected = await client.post(f"{URL}/approve")
    assert rejected.status_code == 409
    assert "71 %" in rejected.json()["detail"]

    edited = await client.patch(URL, json={"summary": [GOOD, " "], "explanations": []})
    assert edited.json()["summary"] == [GOOD]
    assert (await client.post(f"{URL}/approve")).status_code == 200


async def test_an_edit_is_checked_too(client: AsyncClient, claude: FakeClaude):
    claude.says(GOOD)
    await client.post(URL)
    edited = await client.patch(URL, json={"summary": ["Fue 99 %."], "explanations": []})
    assert edited.json()["figures"] == [
        {
            "text": "99 %",
            "matches": False,
            "expected": "No aparece en el cálculo de noviembre",
        }
    ]
    assert (await client.post(f"{URL}/approve")).status_code == 409
    empty = await client.patch(URL, json={"summary": [" "], "explanations": []})
    assert empty.status_code == 422


@pytest.mark.parametrize("status", [400, 401, 429, 500, 529])
async def test_without_claude_the_code_writes(client: AsyncClient, claude: FakeClaude, status):
    claude.fails(status)
    report = (await client.post(URL)).json()
    assert report["summary"][0].startswith("Noviembre 2026: Entregas a tiempo, 66,7 %")
    assert "la IA no estaba disponible" in report["observations"][0]
    assert all(figure["matches"] for figure in report["figures"])


async def test_an_incomplete_answer_is_not_used(client: AsyncClient, claude: FakeClaude):
    claude.answers.append('{"summary": ["Subieron')
    report = (await client.post(URL)).json()
    assert "la IA no estaba disponible" in report["observations"][0]


async def test_without_a_key_nothing_is_called(client: AsyncClient):
    assert "la IA no estaba disponible" in (await client.post(URL)).json()["observations"][0]


async def test_an_approved_report_never_changes(client: AsyncClient, claude: FakeClaude):
    claude.says(GOOD)
    await client.post(URL)
    claude.says("Las entregas a tiempo quedaron en 66,7 %.")
    assert "quedaron" in (await client.post(f"{URL}/regenerate")).json()["summary"][0]
    approved = (await client.post(f"{URL}/approve")).json()

    await upload(client, csv_file(["P9", "20/11/2026", "Caribe", "1", "Sí", "Entregado"]))
    assert (await client.post(f"{URL}/regenerate")).status_code == 409
    text = {"summary": ["Otro."], "explanations": []}
    assert (await client.patch(URL, json=text)).status_code == 409
    assert (await client.get(URL)).json() == approved


async def test_approving_while_someone_edits_does_not_publish_unseen_text(client: AsyncClient):
    await client.post(URL)
    edit = client.patch(URL, json={"summary": ["Fue 99 %."], "explanations": []})
    await asyncio.gather(edit, client.post(f"{URL}/approve"))
    report = (await client.get(URL)).json()
    assert report["status"] == "draft" or all(f["matches"] for f in report["figures"])


async def test_two_requests_make_one_report(client: AsyncClient):
    answers = await asyncio.gather(client.post(URL), client.post(URL))
    assert sorted(answer.status_code for answer in answers) == [201, 409]


async def test_explains_why_it_cannot_generate(client: AsyncClient):
    assert (await client.post("/api/v1/reports/2025-01")).status_code == 404
    assert (await client.post("/api/v1/reports/otro")).status_code == 404
    [metric] = (await client.get("/api/v1/metrics")).json()
    await client.delete(f"/api/v1/metrics/{metric['id']}")
    response = await client.post(URL)
    assert response.status_code == 422
    assert "Crea al menos una métrica" in response.json()["detail"]
