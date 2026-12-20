from datetime import date, datetime

import pytest

from app.modules.sources.values import clean, convert, detect, guess_usage


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["1.234,5", "12", "-3,25"], ("number", ",")),
        (["1234.5", "12"], ("number", ".")),
        (["1,234.50", "7"], ("number", ".")),
        (["1.500", "12.480"], ("number", ",")),
        (["$ 18.450", "19.200"], ("number", ",")),
        (["91,4 %", "80 %"], ("number", ",")),
        ([3, 4.5], ("number", ",")),
        (["007", "012"], ("text", ",")),
        (["Sí", "no", "SI"], ("boolean", ",")),
        ([True, False], ("boolean", ",")),
        (["14/11/2026", "1/2/2026"], ("date", ",")),
        (["2026-11-14", "2026-11-14 08:30"], ("date", ",")),
        (["31/02/2026"], ("text", ",")),
        (["12", "doce"], ("text", ",")),
        ([], ("text", ",")),
    ],
)
def test_detects_the_type_that_fits_every_value(values, expected):
    assert detect(values) == expected


@pytest.mark.parametrize(
    ("value", "kind", "decimal", "expected"),
    [
        ("1.234,5", "number", ",", 1234.5),
        ("1.500", "number", ",", 1500),
        ("1.500", "number", ".", 1.5),
        ("$ -18.450", "number", ",", -18450),
        ("03/11/2026", "date", ",", date(2026, 11, 3)),
        (datetime(2026, 11, 3, 8), "date", ",", date(2026, 11, 3)),
        (1001.0, "text", ",", "1001"),
        ("abc", "number", ",", None),
    ],
)
def test_converts(value, kind, decimal, expected):
    assert convert(value, kind, decimal) == expected


@pytest.mark.parametrize("value", ["", "  ", "N/A", "-", "\xa0"])
def test_what_people_write_for_no_data_is_empty(value):
    assert clean(value) is None


def test_guesses_how_each_column_is_used():
    assert guess_usage("id_pedido", "text", ["a"]) == "id"
    assert guess_usage("SKU", "text", ["a"]) == "id"
    assert guess_usage("cantidad", "number", [1]) == "measure"
    assert guess_usage("region", "text", ["Caribe", "Andina"]) == "dimension"
    assert guess_usage("observaciones", "text", [str(n) for n in range(60)]) == "ignore"
