"""Numbers as the panel writes them (es-CO): 12.480 · 6,2 % · 2,6 días · $18.900."""

from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Literal

from app.modules.metrics.models import Format

Unit = Literal["", "%", "días"]
DIGITS: dict[Format, int] = {"integer": 0, "percent": 1, "days": 1, "currency": 0, "decimal": 1}
UNITS: dict[Format, Unit] = {
    "integer": "",
    "percent": "%",
    "days": "días",
    "currency": "",
    "decimal": "",
}
MONTHS = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]


def rounded(value: float, digits: int) -> Decimal:
    """Rounds like the browser, with halves away from zero."""
    with localcontext(prec=400):  # enough for any float
        result = Decimal(value).quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP)
    return abs(result) if result == 0 else result


def shown(value: float, kind: Format) -> float:
    """The value with the decimals people see. Changes and targets are calculated from it, so
    the numbers of a report always add up at sight."""
    return float(rounded(value, DIGITS[kind]))


def number(value: float, digits: int) -> str:
    text = f"{rounded(value, digits):,.{digits}f}"
    return text.translate(str.maketrans(",.", ".,"))


def format_value(value: float | None, kind: Format) -> str:
    if value is None:
        return "—"
    text = number(value, DIGITS[kind])
    if kind == "currency":
        return f"${text}"
    return f"{text} {UNITS[kind]}".strip()


def month_name(period: str) -> str:
    return MONTHS[int(period[5:]) - 1]


def period_label(period: str) -> str:
    return f"{month_name(period)} {period[:4]}"
