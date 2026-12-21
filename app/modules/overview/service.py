"""The month at a glance."""

from beanie import PydanticObjectId

from app.modules.companies import service as companies
from app.modules.metrics import service as metrics
from app.modules.metrics.service import Calculated
from app.modules.overview.schemas import Highlight, HighlightRow, Overview, ReportSummary
from app.modules.reports import service as reports
from app.modules.settings import service as settings

_MAX_BARS = 8


async def get_overview(company_id: PydanticObjectId, period: str) -> Overview:
    month = await metrics.calculate(company_id, period)
    report = await reports.find_report(company_id, period)
    return Overview(
        period=period,
        data_as_of=await companies.end_of_day(company_id, month.last_date),
        report=ReportSummary(
            status=report.status,
            generated_at=report.generated_at,
            trigger=report.trigger,
            observations=len(report.observations),
            verified=sum(figure.matches for figure in report.figures),
        )
        if report
        else None,
        next_run_at=(await settings.get(company_id)).next_run_at,
        metrics=[item.snapshot for item in month.metrics],
        highlight=_highlight(month.metrics),
    )


def _highlight(calculated: list[Calculated]) -> Highlight | None:
    """The breakdown to look at first: a metric off its target, or else the first one."""
    candidates = [
        item
        for item in calculated
        if item.snapshot.value is not None and any(item.breakdowns.values())
    ]
    if not candidates:
        return None
    chosen = next((c for c in candidates if c.snapshot.on_target is False), candidates[0])
    dimension, rows = next((name, rows) for name, rows in chosen.breakdowns.items() if rows)
    metric = chosen.metric
    bars = [HighlightRow(label=r.label, value=r.value) for r in rows if r.value is not None]
    return Highlight(
        metric_id=str(metric.id),
        title=f"{metric.name} por {dimension}",
        # The target of the whole month does not apply to each part of a count or a sum.
        target=metric.target if metric.operation in ("percent", "avg") else None,
        format=metric.format,
        better=metric.better,
        rows=bars[:_MAX_BARS],
    )
