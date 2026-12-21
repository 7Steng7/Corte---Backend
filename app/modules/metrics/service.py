"""Metrics of a company and their values in each month."""

import asyncio
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

import duckdb
from beanie import PydanticObjectId

from app.core.errors import NotFound, Unprocessable
from app.modules.metrics import query as queries
from app.modules.metrics.models import Definition, Metric
from app.modules.metrics.query import Query, month_start, shift
from app.modules.metrics.schemas import BreakdownRow, MetricIn, Preview, Snapshot
from app.modules.sources import service as sources
from app.modules.sources.models import Source

HISTORY_MONTHS = 12


@dataclass(frozen=True)
class Calculated:
    metric: Metric
    snapshot: Snapshot
    breakdowns: dict[str, list[BreakdownRow]]
    before: dict[str, dict[str, float | None]]
    """The same groups in the previous month: dimension -> group -> value."""


@dataclass(frozen=True)
class Reading:
    """One metric in one month, with what a question may compare it with."""

    period: str
    snapshot: Snapshot
    last_year: float | None
    groups: list[BreakdownRow]


@dataclass(frozen=True)
class Month:
    metrics: list[Calculated]
    last_date: date
    """The most recent day with data in the month."""


async def list_metrics(company_id: PydanticObjectId) -> list[Metric]:
    return await Metric.scoped(company_id).sort("_id").to_list()


async def create(company_id: PydanticObjectId, definition: MetricIn) -> Metric:
    await _check(company_id, definition)
    return await Metric(company_id=company_id, **definition.model_dump()).insert()


async def update(
    company_id: PydanticObjectId, metric_id: PydanticObjectId, definition: MetricIn
) -> Metric:
    metric = await get_metric(company_id, metric_id)
    await _check(company_id, definition)
    await metric.set(definition.model_dump())
    return metric


async def delete(company_id: PydanticObjectId, metric_id: PydanticObjectId) -> None:
    metric = await get_metric(company_id, metric_id)
    await Metric.scoped(company_id, Metric.id == metric.id).delete()


async def get_metric(company_id: PydanticObjectId, metric_id: PydanticObjectId) -> Metric:
    metric = await Metric.get_scoped(company_id, metric_id)
    if metric is None:
        raise NotFound("Esa métrica no existe.")
    return metric


async def _check(company_id: PydanticObjectId, definition: Definition) -> tuple[Source, Query]:
    source = await sources.get_source(company_id, definition.source_id)
    return source, queries.build(definition, source)


async def preview(company_id: PydanticObjectId, definition: Definition) -> Preview:
    """The definition over the last month of its source, saved or not."""
    source, query = await _check(company_id, definition)
    if not source.periods:
        raise Unprocessable("La fuente todavía no tiene meses con datos.")
    period = source.periods[0]
    dimension = definition.dimensions[0] if definition.dimensions else None
    column = source.column(dimension) if dimension else None

    def run(connection: duckdb.DuckDBPyConnection) -> Preview:
        months = queries.by_month(connection, query, shift(period, -1), period)
        return Preview(
            period=period,
            value=_value(months, source, query, period),
            previous=_value(months, source, query, shift(period, -1)),
            rows=months.get(period, (None, 0))[1],
            breakdown=queries.by_dimension(connection, query, period, column) if column else [],
            query=query.readable(dimension),
        )

    return await sources.query(source, run)


def _value(
    months: dict[str, tuple[float | None, int]], source: Source, query: Query, period: str
) -> float | None:
    if period in months:
        return months[period][0]
    return 0.0 if query.additive and period in source.periods else None


async def list_periods(company_id: PydanticObjectId) -> list[str]:
    """Months with data in any source, the most recent first."""
    found = {month for s in await sources.list_sources(company_id) for month in s.periods}
    return sorted(found, reverse=True)


async def calculate(company_id: PydanticObjectId, period: str) -> Month:
    """Every metric in one month. Raises NotFound when no source has data for it."""
    all_sources = await sources.list_sources(company_id)
    if not any(period in source.periods for source in all_sources):
        raise NotFound("No hay datos para ese mes.")
    metrics = await list_metrics(company_id)
    by_source: dict[PydanticObjectId, list[Metric]] = defaultdict(list)
    for metric in metrics:
        by_source[metric.source_id].append(metric)

    results = await asyncio.gather(
        *(
            _calculate_source(source, by_source[source.id], period)
            for source in all_sources
            if source.id is not None and source.uploads
        )
    )
    calculated = {item.metric.id: item for items, _ in results for item in items}
    return Month(
        metrics=[calculated.get(metric.id) or _empty(metric) for metric in metrics],
        last_date=max(day for _, day in results if day is not None),
    )


async def read(
    company_id: PydanticObjectId, metric: Metric, period: str | None, dimension: str | None
) -> Reading | None:
    """The month asked for, or else the last one of its source. None without data."""
    source, query = await _check(company_id, metric)
    month = period or next(iter(source.periods), None)
    if month is None or month not in source.periods:
        return None
    column = source.column(dimension) if dimension else None

    def run(connection: duckdb.DuckDBPyConnection) -> Reading:
        months = queries.by_month(connection, query, shift(month, -12), month)
        value, previous, last_year = (
            _value(months, source, query, shift(month, -back)) for back in (0, 1, 12)
        )
        groups = queries.by_dimension(connection, query, month, column) if column else []
        return Reading(month, _snapshot(metric, value, previous, []), last_year, groups)

    return await sources.query(source, run)


async def _calculate_source(
    source: Source, metrics: list[Metric], period: str
) -> tuple[list[Calculated], date | None]:
    period_column = source.period_column
    if period_column is None:
        return [], None

    def run(connection: duckdb.DuckDBPyConnection) -> tuple[list[Calculated], date | None]:
        last = connection.execute(
            f"SELECT max({period_column.key}) FROM data "  # noqa: S608
            f"WHERE {period_column.key} >= ? AND {period_column.key} < ?",
            [month_start(period), month_start(shift(period, 1))],
        ).fetchall()[0][0]
        return [_calculate_metric(connection, source, m, period) for m in metrics], last

    return await sources.query(source, run)


def _calculate_metric(
    connection: duckdb.DuckDBPyConnection, source: Source, metric: Metric, period: str
) -> Calculated:
    try:
        query = queries.build(metric, source)
    except Unprocessable:
        # The columns changed after saving it. The panel says why when the metric is opened.
        return _empty(metric)
    months = queries.by_month(connection, query, shift(period, 1 - HISTORY_MONTHS), period)
    values = [
        _value(months, source, query, shift(period, offset))
        for offset in range(1 - HISTORY_MONTHS, 1)
    ]
    breakdowns = {
        name: queries.by_dimension(connection, query, period, column)
        for name in metric.dimensions
        if (column := source.column(name)) is not None
    }
    before = {
        name: {
            row.label: row.value
            for row in queries.by_dimension(connection, query, shift(period, -1), column)
        }
        for name in breakdowns
        if (column := source.column(name)) is not None
    }
    snapshot = _snapshot(metric, values[-1], values[-2], [v for v in values if v is not None])
    return Calculated(metric, snapshot, breakdowns, before)


def _empty(metric: Metric) -> Calculated:
    return Calculated(metric, _snapshot(metric, None, None, []), {}, {})


def _snapshot(
    metric: Metric, value: float | None, previous: float | None, history: list[float]
) -> Snapshot:
    return Snapshot(
        id=str(metric.id),
        name=metric.name,
        format=metric.format,
        delta_kind=metric.delta_kind,
        better=metric.better,
        value=value,
        previous=previous,
        target=metric.target,
        history=history,
    )
