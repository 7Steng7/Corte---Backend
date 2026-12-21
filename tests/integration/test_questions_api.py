from typing import Any

import pytest
from httpx import AsyncClient

from tests.api import create_metric, log_in, on_time, upload, upload_orders
from tests.fake_claude import FakeClaude
from tests.files import csv_file

URL = "/api/v1/questions"
WORST = "¿Qué region tiene el valor más bajo en «Entregas a tiempo»?"
VALUE = "¿Cómo va «Entregas a tiempo» este mes?"


@pytest.fixture(autouse=True)
async def metric(client: AsyncClient) -> dict[str, Any]:
    await log_in(client)
    source = await upload_orders(client)
    return await create_metric(client, on_time(source["id"]))


async def bank(client: AsyncClient) -> dict[str, dict[str, Any]]:
    """By what each one measures."""
    return {question["metric"]: question for question in (await client.get(URL)).json()}


async def approve(client: AsyncClient, *measures: str) -> None:
    questions = await bank(client)
    for measure in measures or questions:
        response = await client.post(f"{URL}/{questions[measure]['id']}/approve")
        assert response.json()["status"] == "approved"


async def ask(client: AsyncClient, text: str) -> dict[str, Any]:
    response = await client.post(f"{URL}/ask", json={"text": text})
    assert response.status_code == 200, response.text
    answer: dict[str, Any] = response.json()
    return answer


async def test_suggests_what_it_can_calculate(client: AsyncClient):
    questions = await bank(client)
    assert {measure: q["text"] for measure, q in questions.items()} == {
        "Todas las métricas · frente a la meta": "¿Cómo vamos frente a la meta?",
        "Entregas a tiempo": VALUE,
        "Entregas a tiempo · por region": WORST,
    }
    assert {q["status"] for q in questions.values()} == {"suggested"}
    # Nothing is answered until a person approves.
    assert (await ask(client, VALUE))["kind"] == "no_metric"


async def test_answers_an_approved_question_without_ai(client: AsyncClient):
    await approve(client)
    answer = await ask(client, "como vamos, frente a la META")
    assert answer["text"] == (
        "En noviembre 2026 no se cumple ninguna meta: Entregas a tiempo (66,7 %; meta 95,0 %)."
    )
    answer = await ask(client, VALUE)
    assert answer["text"] == (
        "«Entregas a tiempo» fue 66,7 % en noviembre 2026, 28,3 puntos por debajo de la meta de "
        "95,0 %. Subió 16,7 puntos frente a octubre."
    )
    assert [row["label"] for row in answer["rows"]] == ["Octubre", "Noviembre"]
    answer = await ask(client, WORST)
    assert answer["text"] == (
        "En noviembre 2026, Caribe tiene el valor más bajo de «Entregas a tiempo» por region: "
        "0,0 %, 95,0 puntos por debajo de la meta de 95,0 %. El más alto es 100,0 %, en Andina."
    )
    assert (answer["highlight"], answer["period"]) == ("Caribe", "2026-11")


async def test_claude_only_chooses_the_question_and_the_month(
    client: AsyncClient, claude: FakeClaude
):
    await approve(client)
    claude.replies(question=2, period="2026-10")
    answer = await ask(client, "¿qué tan cumplidos fuimos en octubre?")
    assert answer["understood_as"]["text"] == VALUE
    assert answer["text"].startswith("«Entregas a tiempo» fue 50,0 % en octubre 2026")
    sent = claude.requests[0]["messages"][0]["content"]
    assert "qué tan cumplidos" in sent
    assert "Caribe" not in sent  # no data, only the questions
    assert "66" not in sent


@pytest.mark.parametrize(
    ("choice", "text"),
    [
        ({"question": None, "period": None}, "No hay una métrica"),
        ({"question": 9, "period": None}, "No hay una métrica"),
        ({"question": 2, "period": "el año pasado"}, "No hay una métrica"),
        ({"question": 2, "period": "2024-01"}, "No hay datos de enero 2024"),
        ({"question": 1, "period": "2024-01"}, "No hay datos de enero 2024"),
    ],
)
async def test_does_not_answer_something_else(
    client: AsyncClient, claude: FakeClaude, choice, text
):
    await approve(client)
    claude.replies(**choice)
    answer = await ask(client, "¿cuánto vendimos?")
    assert answer["kind"] == "no_metric"
    assert text in answer["text"]


async def test_without_ai_the_list_still_works(client: AsyncClient):
    await approve(client)
    assert "La IA no está disponible" in (await ask(client, "¿llegamos tarde?"))["text"]
    assert (await client.post(f"{URL}/ask", json={"text": " "})).status_code == 422


async def test_claude_words_the_suggestions(client: AsyncClient, claude: FakeClaude, metric):
    await client.delete(f"/api/v1/metrics/{metric['id']}")
    claude.replies(
        questions=[
            {"number": 1, "text": "¿Cumplimos?", "variants": ["¿vamos bien?", " "]},
            {"number": 2, "text": " ", "variants": []},
        ]
    )
    created = await create_metric(client, on_time(metric["source_id"]))
    questions = await bank(client)
    first = questions["Todas las métricas · frente a la meta"]
    assert (first["text"], first["variants"]) == ("¿Cumplimos?", ["¿vamos bien?"])
    assert questions["Entregas a tiempo"]["text"] == VALUE
    await approve(client)
    assert (await ask(client, "vamos bien"))["kind"] == "answer"
    # Saving again without changes costs nothing.
    await client.patch(f"/api/v1/metrics/{created['id']}", json=on_time(metric["source_id"]))
    assert len(claude.requests) == 1


async def test_a_dismissed_question_does_not_come_back(client: AsyncClient, metric):
    url = f"{URL}/{(await bank(client))['Entregas a tiempo']['id']}"
    assert (await client.delete(url)).status_code == 204
    assert (await client.delete(url)).status_code == 404
    await client.patch(f"/api/v1/metrics/{metric['id']}", json=on_time(metric["source_id"]))
    assert "Entregas a tiempo" not in await bank(client)


async def test_follows_the_changes_of_a_metric(client: AsyncClient, metric):
    await approve(client, "Entregas a tiempo · por region")
    changed = on_time(metric["source_id"], name="Puntualidad", dimensions=["estado"])
    await client.patch(f"/api/v1/metrics/{metric['id']}", json=changed)
    questions = await bank(client)
    assert "Puntualidad · por estado" in questions
    assert "Puntualidad · por region" not in questions
    assert questions["Puntualidad"]["text"] == "¿Cómo va «Puntualidad» este mes?"
    await client.delete(f"/api/v1/metrics/{metric['id']}")
    assert await bank(client) == {}


async def test_compares_with_last_year_only_when_there_is_data(client: AsyncClient):
    measure = "Entregas a tiempo · frente al año anterior"
    assert measure not in await bank(client)
    await upload(client, csv_file(["A1", "05/11/2025", "Caribe", "1", "Sí", "Entregado"]))
    await bank(client)  # it notices and suggests in the background
    await approve(client, measure)
    answer = await ask(client, (await bank(client))[measure]["text"])
    assert answer["text"] == (
        "«Entregas a tiempo» bajó 33,3 puntos frente al mismo mes del año anterior: 66,7 % en "
        "noviembre 2026 y 100,0 % en noviembre 2025."
    )


async def test_counts_look_for_the_biggest_group(client: AsyncClient, metric):
    orders = on_time(
        metric["source_id"], name="Pedidos", operation="count", format="integer", target=2
    )
    await create_metric(client, orders)
    await approve(client, "Pedidos · por region")
    answer = await ask(client, "¿Qué region tiene el valor más alto en «Pedidos»?")
    assert answer["text"] == (
        "En noviembre 2026, Andina tiene el valor más alto de «Pedidos» por region: 2. "
        "El más bajo es 1, en Caribe."
    )
