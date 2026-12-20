import pytest

from app.modules.metrics.models import Metric
from app.modules.metrics.numbers import format_value, number
from app.modules.metrics.schemas import BreakdownRow, Snapshot
from app.modules.metrics.service import Calculated
from app.modules.reports.facts import Basis, Fact, check, collect, plain_text


def calculated(**changes) -> Calculated:
    shot = {
        "id": "m1",
        "name": "Entregas a tiempo",
        "format": "percent",
        "delta_kind": "absolute",
        "better": "higher",
        "value": 91.4,
        "previous": 93.2,
        "target": 95,
        **changes,
    }
    # Only the snapshot and the breakdowns are read.
    metric = Metric.model_construct(name=shot["name"])
    return Calculated(
        metric,
        Snapshot(**shot),
        {"bodega": [BreakdownRow(label="Bodega 2", rows=9, value=84)]},
        {"bodega": {"Bodega 2": 90}},
    )


@pytest.fixture
def basis() -> Basis:
    orders = calculated(
        name="Pedidos",
        format="integer",
        delta_kind="relative",
        value=12480,
        previous=11752,
        target=12000,
    )
    return collect("2026-11", [orders, calculated()])


def wrong(text: str, basis: Basis) -> list[str]:
    figures = check([text], basis.facts, basis.names, basis.period)
    return [figure.text for figure in figures if not figure.matches]


@pytest.mark.parametrize(
    "text",
    [
        "Noviembre de 2026 cerró con 12.480 pedidos, 6,2 % más que octubre (728 más).",
        "A tiempo: 91,4 %, 1,8 puntos menos y a 3,6 puntos de la meta del 95 %.",
        "La meta es 95,0 %.",
        "Entre 84,0 y 91,4%.",
        "La Bodega 2 bajó 6,0 puntos.",
        "Sin cifras.",
    ],
)
def test_accepts_the_calculated_figures(text, basis):
    assert wrong(text, basis) == []


@pytest.mark.parametrize(
    ("text", "bad"),
    [
        ("Subió a 91,5 %.", ["91,5 %"]),
        ("Cerca de 91 %.", ["91 %"]),  # rounded by its own
        ("Bajó 1,8 %.", ["1,8 %"]),  # they are points, not a percentage
        ("Tardó 91,4 días.", ["91,4 días"]),
        ("Fueron 12.48 pedidos.", ["12", "48"]),
        ("Son 124.80 pedidos.", ["124", "80"]),
        ("Hubo 2 bodegas.", ["2"]),  # the 2 is only valid inside the name
        ("La Bodega 2 y otras 2.", ["2"]),
        ("La Bodega 21.", ["21"]),
    ],
)
def test_marks_everything_else(text, bad, basis):
    assert wrong(text, basis) == bad


def test_a_wrong_figure_says_where_it_was_looked_for(basis):
    [figure] = check(["7 %"], basis.facts, [], "2026-11")
    assert figure.expected == "No aparece en el cálculo de noviembre"


def test_tells_the_change_in_words(basis):
    orders, on_time = basis.data
    assert orders["cambio"] == "subió 6,2 % o 728"
    assert on_time["cambio"] == "bajó 1,8 puntos"
    assert (on_time["cambio_favorable"], on_time["cumple_la_meta"]) == ("no", "no")
    assert on_time["por_grupo"]["bodega"][0]["cambio"] == "bajó 6,0 puntos"


def test_a_month_without_previous_or_with_zero():
    item = calculated(format="integer", delta_kind="relative", value=5, previous=0, target=None)
    assert collect("2026-11", [item]).data[0]["cambio"] == "subió 5"
    item = calculated(previous=None)
    assert collect("2026-11", [item]).data[0]["mes_anterior"] == "sin datos"
    item = calculated(value=None)
    assert collect("2026-11", [item]).data == [
        {"indicador": "Entregas a tiempo", "mes": "sin datos"}
    ]


def test_the_text_without_ai_passes_its_own_check(basis):
    shots = [calculated().snapshot, calculated(name="Top 10", value=3, previous=3).snapshot]
    basis = collect("2026-11", [calculated(), calculated(name="Top 10", value=3, previous=3)])
    summary, explanations = plain_text(basis, shots)
    assert summary == [
        "Noviembre 2026: Entregas a tiempo, 91,4 % (bajó 1,8 puntos frente al mes anterior); "
        "Top 10, 3,0 % (se mantuvo frente al mes anterior).",
        "Fuera de la meta: Entregas a tiempo, Top 10.",
    ]
    assert explanations == [
        "Entregas a tiempo por bodega, grupos que empeoraron: Bodega 2 (bajó 6,0 puntos)."
    ]
    assert wrong(" ".join(summary + explanations), basis) == []


def test_writes_numbers_like_the_panel():
    assert number(1234567.25, 1) == "1.234.567,3"
    assert number(2.5, 0) == "3"
    assert number(1e30, 0).startswith("1.000")
    assert format_value(18900, "currency") == "$18.900"
    assert format_value(2.6, "days") == "2,6 días"
    assert format_value(None, "integer") == "—"


def test_compares_signs_and_rounding():
    facts = [Fact(value=-1234.56, digits=1, unit="")]
    assert check(["Saldo de −1.234,6"], facts, [], "2026-11")[0].matches  # noqa: RUF001


def test_changes_and_targets_use_the_numbers_people_see():
    """91,3 % and 87,6 % are 3,7 points apart, even if the hidden decimals say 3,8."""
    data = collect("2026-11", [calculated(value=87.553, previous=91.345)]).data[0]
    assert data["cambio"] == "bajó 3,7 puntos"
    item = calculated(format="days", better="lower", value=3.04, previous=2.96, target=3)
    data = collect("2026-11", [item]).data[0]
    assert (data["cambio"], data["cumple_la_meta"]) == ("se mantuvo", "sí")
