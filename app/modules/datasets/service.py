"""The figures of the approved reports as a table that Power BI or Looker Studio can read."""

import csv
import io

from beanie import PydanticObjectId

from app.core.errors import NotFound
from app.modules.metrics.models import Format
from app.modules.metrics.numbers import UNITS
from app.modules.reports import service as reports
from app.modules.reports.models import Report
from app.modules.settings import service as settings

COLUMNS = (
    "periodo",
    "metrica",
    "dimension",
    "grupo",
    "valor",
    "valor_anterior",
    "meta",
    "cumple_meta",
    "unidad",
    "aprobado_en",
)
_Row = tuple[str, ...]


async def get_csv(token: str) -> str:
    owner = await settings.find_by_bi_token(token)
    if owner is None:
        raise NotFound("Este enlace no existe o dejó de funcionar.")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for report in await reports.list_approved(owner.company_id):
        writer.writerows(_rows(report))
    return out.getvalue()


async def count_rows(company_id: PydanticObjectId) -> int:
    approved = await reports.list_approved(company_id)
    return sum(len(report.indicators) + len(report.groups) for report in approved)


def _rows(report: Report) -> list[_Row]:
    """The total of each metric, with no group, and then its groups."""
    month = f"{report.period}-01"  # a date, so the tools can sort and group by it
    approved = f"{report.approved_at:%Y-%m-%dT%H:%M:%SZ}" if report.approved_at else ""
    rows: list[_Row] = []
    for item in report.indicators:
        met = "" if item.on_target is None else "sí" if item.on_target else "no"
        name, unit = _text(item.name), _unit(item.format)
        numbers = (_number(item.value), _number(item.previous), _number(item.target))
        rows.append((month, name, "", "", *numbers, met, unit, approved))
        rows += [
            (
                month,
                name,
                _text(group.dimension),
                _text(group.label),
                _number(group.value),
                _number(group.previous),
                "",
                "",
                unit,
                approved,
            )
            for group in report.groups
            if group.metric_id == item.id
        ]
    return rows


def _number(value: float | None) -> str:
    return "" if value is None else f"{value:.6f}".rstrip("0").rstrip(".")


def _unit(kind: Format) -> str:
    return "$" if kind == "currency" else UNITS[kind]


def _text(value: str) -> str:
    """Excel would run a name that starts like a formula."""
    return f"'{value}" if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value
