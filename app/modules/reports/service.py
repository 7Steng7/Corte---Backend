"""Monthly reports: the code calculates and checks, Claude writes and a person approves."""

import asyncio
import calendar
import secrets
from datetime import timedelta
from typing import Any

from beanie import PydanticObjectId
from pymongo.errors import DuplicateKeyError

from app.core import rate_limit
from app.core.clock import utcnow
from app.core.errors import Conflict, NotFound, Unprocessable
from app.modules.ai.service import AIUnavailable, BudgetReached
from app.modules.companies import service as companies
from app.modules.metrics import service as metrics
from app.modules.metrics.numbers import period_label
from app.modules.metrics.service import Month
from app.modules.reports import facts, pdf, writer
from app.modules.reports.facts import Basis
from app.modules.reports.models import Group, Report, Trigger
from app.modules.sources import service as sources

# Each one may use paid AI. A person who reviews a month does not get near this.
_MAX_PER_HOUR = 20
_WITHOUT_AI = (
    "El texto solo describe las cifras: la IA no estaba disponible al generarlo. "
    "Puedes editarlo o regenerarlo más tarde."
)
_NO_BUDGET = (
    "El texto solo describe las cifras: se alcanzó el tope de gasto en IA de este mes. "
    "Puedes editarlo o regenerarlo el mes que viene."
)
_CHANGED = "El reporte cambió mientras tanto. Recarga la página y revísalo de nuevo."
_APPROVED = "El reporte ya está aprobado y no se puede cambiar."
_NOT_FOUND = "Ese mes no tiene un reporte."


async def find_report(company_id: PydanticObjectId, period: str) -> Report | None:
    return await Report.scoped(company_id, Report.period == period).first_or_none()


async def get_report(company_id: PydanticObjectId, period: str) -> Report:
    report = await find_report(company_id, period)
    if report is None:
        raise NotFound(_NOT_FOUND)
    return report


async def list_approved(company_id: PydanticObjectId) -> list[Report]:
    """The oldest month first."""
    found = Report.scoped(company_id, Report.status == "approved")
    return await found.sort("period").to_list()


async def create(company_id: PydanticObjectId, period: str, trigger: Trigger = "manual") -> Report:
    if await find_report(company_id, period):
        raise Conflict("Este mes ya tiene un reporte.")
    report = Report(**await _generate(company_id, period, trigger))
    try:
        await report.insert()
    except DuplicateKeyError as exc:  # two requests at the same time
        raise Conflict("Este mes ya tiene un reporte.") from exc
    return await get_report(company_id, period)  # with the dates as they were stored


async def regenerate(company_id: PydanticObjectId, period: str) -> Report:
    report = await get_report(company_id, period)
    if report.status == "approved":
        raise Conflict("Este mes ya tiene un reporte aprobado; no se reemplaza.")
    return await _change(report, await _generate(company_id, period, "manual"))


async def update_text(
    company_id: PydanticObjectId, period: str, summary: list[str], explanations: list[str]
) -> Report:
    report = await get_report(company_id, period)
    summary, explanations = [p for p in summary if p], [p for p in explanations if p]
    if not summary:
        raise Unprocessable("Escribe al menos un párrafo en el resumen.")
    figures = facts.check([*summary, *explanations], report.facts, report.names, period)
    return await _change(
        report, {"summary": summary, "explanations": explanations, "figures": figures}
    )


async def approve(company_id: PydanticObjectId, period: str) -> Report:
    report = await get_report(company_id, period)
    if report.status == "approved":
        return report  # pressed twice
    # Checked again here: nothing is published because of what was saved before.
    text = [*report.summary, *report.explanations]
    figures = facts.check(text, report.facts, report.names, period)
    wrong = [figure.text for figure in figures if not figure.matches]
    if wrong:
        raise Conflict(
            f"Hay cifras que no coinciden con los datos: {', '.join(wrong)}. "
            "Corrígelas antes de aprobar."
        )
    return await _change(
        report,
        {
            "status": "approved",
            "approved_at": utcnow(),
            "figures": figures,
            "public_token": secrets.token_urlsafe(32),
        },
    )


async def _change(report: Report, changes: dict[str, Any]) -> Report:
    """Saves over the same draft that was read, or fails: an approved report never changes."""
    if report.status == "approved":
        raise Conflict(_APPROVED)
    updated: Report = Report.model_validate(
        {**report.model_dump(), **changes, "version": report.version + 1}
    )
    result = await Report.scoped(
        report.company_id,
        Report.id == report.id,
        Report.status == "draft",
        Report.version == report.version,
    ).update({"$set": updated.model_dump(exclude={"id", "company_id", "revision_id"})})
    if not result.matched_count:
        raise Conflict(_CHANGED)
    return await get_report(report.company_id, report.period)


async def get_public(token: str) -> Report:
    """The only query without a company: the token is the permission."""
    report = await Report.find_one(Report.public_token == token, Report.status == "approved")
    if report is None:
        raise NotFound("Este enlace no existe o dejó de funcionar.")
    return report


async def get_pdf(company_id: PydanticObjectId, period: str) -> bytes:
    report = await get_report(company_id, period)
    if report.status != "approved":
        raise Conflict("El PDF se crea cuando se aprueba el reporte.")
    return await render_pdf(report)


async def render_pdf(report: Report) -> bytes:
    return await asyncio.to_thread(pdf.render, report)


async def _generate(company_id: PydanticObjectId, period: str, trigger: Trigger) -> dict[str, Any]:
    month = await metrics.calculate(company_id, period)
    if not month.metrics:
        raise Unprocessable("Crea al menos una métrica antes de generar el reporte.")
    await rate_limit.hit(f"reports:{company_id}", limit=_MAX_PER_HOUR, window=timedelta(hours=1))

    indicators = [item.snapshot for item in month.metrics]
    basis = facts.collect(period, month.metrics)
    observations = await _about_the_data(company_id, period, month)
    try:
        written = await writer.write(company_id, basis)
    except AIUnavailable as exc:
        written = None
        observations.insert(0, _NO_BUDGET if isinstance(exc, BudgetReached) else _WITHOUT_AI)
    if written:
        text = written.value
        summary, explanations = text.summary, text.explanations
        # Nobody corrects an observation, so one with a wrong number is not shown.
        observations = [o for o in text.observations if _is_right(o, basis)] + observations
    else:
        summary, explanations = facts.plain_text(basis, indicators)
    return {
        "company_id": company_id,
        "company_name": await companies.get_name(company_id),
        "period": period,
        "trigger": trigger,
        "generated_at": utcnow(),
        "data_as_of": await companies.end_of_day(company_id, month.last_date),
        "summary": summary,
        "explanations": explanations,
        "figures": facts.check([*summary, *explanations], basis.facts, basis.names, period),
        "observations": observations,
        "indicators": indicators,
        "groups": [
            Group(
                metric_id=item.snapshot.id,
                dimension=dimension,
                label=row.label,
                value=row.value,
                previous=item.before.get(dimension, {}).get(row.label),
            )
            for item in month.metrics
            for dimension, rows in item.breakdowns.items()
            for row in rows
            if row.value is not None
        ],
        "facts": basis.facts,
        "names": basis.names,
        "model": written.model if written else None,
        "input_tokens": written.input_tokens if written else 0,
        "output_tokens": written.output_tokens if written else 0,
    }


def _is_right(text: str, basis: Basis) -> bool:
    return all(f.matches for f in facts.check([text], basis.facts, basis.names, basis.period))


async def _about_the_data(company_id: PydanticObjectId, period: str, month: Month) -> list[str]:
    """What the code knows about the data and a reviewer should know too."""
    notes = []
    last = month.last_date
    days = calendar.monthrange(last.year, last.month)[1]
    if last.day < days - 2:
        notes.append(
            f"Los datos llegan hasta el día {last.day} de {period_label(period)}: "
            "el mes puede estar incompleto."
        )
    empty = [item.snapshot.name for item in month.metrics if item.snapshot.value is None]
    if empty:
        notes.append(f"Sin datos este mes: {', '.join(empty)}.")
    used = {item.metric.source_id for item in month.metrics}
    for source in await sources.list_sources(company_id):
        if source.id in used and source.quality.missing_dimension:
            notes.append(
                f"«{source.name}» tiene {source.quality.missing_dimension} filas sin alguna "
                "dimensión; en los desgloses aparecen como «Sin dato»."
            )
    return notes
