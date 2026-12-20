"""What each cell means: types, numbers as written in Colombia, dates and empty values."""

import re
from collections.abc import Sequence
from datetime import date, datetime
from typing import Literal

from app.modules.sources.models import Column, ColumnType, ColumnUsage

Decimal = Literal[",", "."]

_EMPTY = {"", "-", "n/a", "na", "null", "none", "#n/a", "#n/d"}
_TRUE = {"sí", "si", "true", "verdadero"}
_FALSE = {"no", "false", "falso"}
_ISO_DATE = re.compile(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[T ].*)?")
_LOCAL_DATE = re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})(?: .*)?")  # day first
_NUMBER = {
    ",": re.compile(r"-?(?:0|[1-9]\d*|[1-9]\d{0,2}(?:\.\d{3})+)(?:,\d+)?"),
    ".": re.compile(r"-?(?:0|[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+)(?:\.\d+)?"),
}
_ID_NAME = re.compile(r"(?:^|_| )(?:id|sku|codigo|código|cod|folio|consecutivo)(?:_| |$)", re.I)
_MAX_GROUPS = 50


def clean(value: object) -> object | None:
    """None for what people write when there is no data."""
    if isinstance(value, str):
        value = value.replace("\xa0", " ").strip()
        if value.casefold() in _EMPTY:
            return None
    return value


def parse_boolean(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    word = value.casefold() if isinstance(value, str) else None
    return True if word in _TRUE else False if word in _FALSE else None


def parse_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    if match := _ISO_DATE.fullmatch(value):
        year, month, day = match.groups()
    elif match := _LOCAL_DATE.fullmatch(value):
        day, month, year = match.groups()
    else:
        return None
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def parse_number(value: object, decimal: Decimal) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if not isinstance(value, str):
        return None
    text = value.replace("$", "").replace("%", "").replace(" ", "")
    if not _NUMBER[decimal].fullmatch(text):  # "007" is a code, not a number
        return None
    thousands = "." if decimal == "," else ","
    return float(text.replace(thousands, "").replace(decimal, "."))


def to_text(value: object) -> str:
    if isinstance(value, bool):
        return "Sí" if value else "No"
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value).replace(".", ",")
    return str(value)


def convert(value: object, column_type: ColumnType, decimal: Decimal) -> object | None:
    """The value with the type of its column, or None when it cannot be read as that type."""
    match column_type:
        case "boolean":
            return parse_boolean(value)
        case "date":
            return parse_date(value)
        case "number":
            return parse_number(value, decimal)
        case "text":
            return to_text(value)


def detect(values: Sequence[object]) -> tuple[ColumnType, Decimal]:
    """The type that fits every value of the column. `values` has no empty ones."""
    if not values:
        return "text", ","
    candidates: list[tuple[ColumnType, Decimal]] = [
        ("boolean", ","),
        ("date", ","),
        # "1.500" reads as one thousand five hundred unless another value rules it out.
        ("number", ","),
        ("number", "."),
    ]
    for column_type, decimal in candidates:
        if all(convert(value, column_type, decimal) is not None for value in values):
            return column_type, decimal
    return "text", ","


def guess_usage(name: str, column_type: ColumnType, values: Sequence[object]) -> ColumnUsage:
    """A starting point: the person reviews it in the panel."""
    if _ID_NAME.search(name):
        return "id"
    if column_type in ("number", "boolean"):
        return "measure"
    if column_type == "text" and 0 < len({to_text(value) for value in values}) <= _MAX_GROUPS:
        return "dimension"
    return "ignore"  # dates are assigned by the caller: only one sets the period


def build_column(index: int, name: str, values: Sequence[object]) -> Column:
    column_type, decimal = detect(values)
    return Column(
        key=f"c{index}",
        name=name,
        type=column_type,
        usage=guess_usage(name, column_type, values),
        sample=to_text(values[0])[:80] if values else "",
        decimal=decimal,
    )
