from fastapi import APIRouter, Response, status

from app.modules.auth.dependencies import CurrentUserDep
from app.modules.reports import service
from app.modules.reports.models import Report
from app.modules.reports.schemas import PublicReport, ReportOut, TextIn

router = APIRouter(prefix="/reports", tags=["reports"])
# Without a session: whoever has the link of an approved report can read it.
public_router = APIRouter(prefix="/public/reports", tags=["public"])

_PRIVATE = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"}


def _out(report: Report) -> ReportOut:
    approved = report.status == "approved"
    return ReportOut(
        **report.model_dump(include=set(ReportOut.model_fields)),
        pdf_url=f"/api/v1/reports/{report.period}/pdf" if approved else None,
        web_url=f"/r/{report.public_token}" if report.public_token else None,
    )


def _pdf(content: bytes, period: str) -> Response:
    disposition = f'attachment; filename="reporte-{period}.pdf"'
    return Response(
        content,
        media_type="application/pdf",
        headers={**_PRIVATE, "Content-Disposition": disposition},
    )


@router.get("/{period}", summary="Report of a month")
async def get_report(user: CurrentUserDep, period: str) -> ReportOut:
    return _out(await service.get_report(user.company_id, period))


@router.post("/{period}", status_code=status.HTTP_201_CREATED, summary="Generate a report")
async def create(user: CurrentUserDep, period: str) -> ReportOut:
    return _out(await service.create(user.company_id, period))


@router.patch("/{period}", summary="Edit the text and check its figures again")
async def update_text(user: CurrentUserDep, period: str, body: TextIn) -> ReportOut:
    report = await service.update_text(user.company_id, period, body.summary, body.explanations)
    return _out(report)


@router.post("/{period}/approve", summary="Approve: creates the PDF and the web link")
async def approve(user: CurrentUserDep, period: str) -> ReportOut:
    return _out(await service.approve(user.company_id, period))


@router.post("/{period}/regenerate", summary="Replace a draft")
async def regenerate(user: CurrentUserDep, period: str) -> ReportOut:
    return _out(await service.regenerate(user.company_id, period))


@router.get("/{period}/pdf", summary="PDF of an approved report")
async def get_pdf(user: CurrentUserDep, period: str) -> Response:
    content = await service.get_pdf(user.company_id, period)
    return _pdf(content, period)


@public_router.get("/{token}", summary="Read an approved report with its link")
async def get_public(token: str, response: Response) -> PublicReport:
    report = await service.get_public(token)
    response.headers.update(_PRIVATE)
    return PublicReport(
        company=report.company_name,
        pdf_url=f"/api/v1/public/reports/{token}/pdf",
        **report.model_dump(include=set(PublicReport.model_fields)),
    )


@public_router.get("/{token}/pdf", summary="PDF of a report with its link")
async def get_public_pdf(token: str) -> Response:
    report = await service.get_public(token)
    return _pdf(await service.render_pdf(report), report.period)
