"""Turns a definition into DuckDB queries.

Values always travel as parameters. Columns are looked up in the source and written with their
internal key (c0, c1...), so no text from a person or a file becomes SQL.
"""

from dataclasses import dataclass
from datetime import date

import duckdb

from app.core.errors import Unprocessable
from app.modules.metrics.models import Definition, Filter
from app.modules.metrics.schemas import BreakdownRow
from app.modules.sources.models import Column, Source
from app.modules.sources.values import Decimal, convert, to_text

NO_VALUE = "Sin dato"
_MAX_GROUPS = 50


def month_start(period: str) -> date:
    year, month = period.split("-")
    return date(int(year), int(month), 1)


def shift(period: str, months: int) -> str:
    start = month_start(period)
    index = start.year * 12 + start.month - 1 + months
    return f"{index // 12:04}-{index % 12 + 1:02}"


@dataclass(frozen=True)
class Query:
    select: str
    select_values: tuple[object, ...]
    where: str
    where_values: tuple[object, ...]
    period: str
    additive: bool
    """Counts and sums are 0, not unknown, in a month without matching rows."""
    readable_select: str
    readable_where: str

    def readable(self, dimension: str | None) -> str:
        head = f"{dimension}, " if dimension else ""
        tail = f"\nGROUP BY {dimension}" if dimension else ""
        return (
            f"SELECT {head}{self.readable_select} AS valor\n"
            f"FROM fuente\nWHERE {self.readable_where}{tail}"
        )


def _column(source: Source, name: str) -> Column:
    column = source.column(name)
    if column is None:
        raise Unprocessable(f"La fuente ya no tiene la columna «{name}».")
    return column


def _compare(source: Source, rule: Filter) -> tuple[str, object, str]:
    column = _column(source, rule.column)
    decimals: tuple[Decimal, ...] = (",", ".")
    text = rule.value.strip()
    found = (convert(text, column.type, decimal) for decimal in decimals)
    value = next((item for item in found if item is not None), None)
    if value is None:
        raise Unprocessable(f"«{rule.value}» no es un valor posible para «{rule.column}».")
    # A row without the value is also "different from" it.
    operator = "=" if rule.op == "eq" else "IS DISTINCT FROM"
    shown = "=" if rule.op == "eq" else "<>"
    quoted = text.replace("'", "''")
    return f"{column.key} {operator} ?", value, f"{rule.column} {shown} '{quoted}'"


def build(definition: Definition, source: Source) -> Query:
    """Raises Unprocessable when the definition does not fit the source."""
    if not source.columns:
        raise Unprocessable("La fuente todavía no tiene columnas para usar.")
    period = source.period_column
    if period is None:
        raise Unprocessable(
            f"Elige en Fuentes qué columna de «{source.name}» tiene la fecha del periodo."
        )
    for name in definition.dimensions:
        _column(source, name)

    values: tuple[object, ...] = ()
    if definition.operation == "count":
        select = readable = "count(*)"
    elif definition.operation == "percent":
        if definition.condition is None:
            raise Unprocessable("Elige qué columna cuenta como sí.")
        rule, value, shown = _compare(source, definition.condition)
        select = f"avg(CASE WHEN {rule} THEN 100.0 ELSE 0 END)"
        readable, values = f"avg({shown}) * 100", (value,)
    else:
        if not definition.column:
            raise Unprocessable("Elige la columna que se va a calcular.")
        column = _column(source, definition.column)
        if column.type != "number":
            raise Unprocessable(f"«{column.name}» no tiene números para calcular.")
        select = f"{definition.operation}({column.key})"
        readable = f"{definition.operation}({column.name})"

    rules = [_compare(source, rule) for rule in definition.filters]
    return Query(
        select=select,
        select_values=values,
        where=" AND ".join([f"{period.key} >= ? AND {period.key} < ?", *(r[0] for r in rules)]),
        where_values=tuple(rule[1] for rule in rules),
        period=period.key,
        additive=definition.operation in ("count", "sum"),
        readable_select=readable,
        readable_where=" AND ".join([*(r[2] for r in rules), f"{period.name} BETWEEN ? AND ?"]),
    )


def by_month(
    connection: duckdb.DuckDBPyConnection, query: Query, first: str, last: str
) -> dict[str, tuple[float | None, int]]:
    """Value and number of rows of each month that has matching rows."""
    days = [month_start(first), month_start(shift(last, 1))]
    rows = connection.execute(
        f"SELECT strftime({query.period}, '%Y-%m') AS month, {query.select}, count(*) "  # noqa: S608
        f"FROM data WHERE {query.where} GROUP BY month",
        [*query.select_values, *days, *query.where_values],
    ).fetchall()
    return {month: (_rounded(value), count) for month, value, count in rows}


def by_dimension(
    connection: duckdb.DuckDBPyConnection, query: Query, period: str, column: Column
) -> list[BreakdownRow]:
    days = [month_start(period), month_start(shift(period, 1))]
    rows = connection.execute(
        f"SELECT {column.key} AS label, count(*) AS total, {query.select} "  # noqa: S608
        f"FROM data WHERE {query.where} GROUP BY label ORDER BY total DESC, label "
        f"LIMIT {_MAX_GROUPS}",
        [*query.select_values, *days, *query.where_values],
    ).fetchall()
    return [
        BreakdownRow(
            label=NO_VALUE if label is None else to_text(label), rows=total, value=_rounded(value)
        )
        for label, total, value in rows
    ]


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(float(value), 6)
