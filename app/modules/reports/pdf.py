"""The approved report as a PDF."""

from pathlib import Path

from fpdf import FPDF
from fpdf.enums import TableBordersLayout, XPos, YPos
from fpdf.fonts import FontFace

from app.modules.metrics.schemas import Snapshot
from app.modules.reports.facts import direction, main_change
from app.modules.reports.models import Report
from app.modules.reports.numbers import format_value, month_name, period_label

_FONTS = Path(__file__).parent / "fonts"
_FONT = "DM Sans"
_INK, _MUTED, _LINE = (24, 28, 34), (98, 106, 118), (208, 213, 220)
_NOTES = {True: "Cumple", False: "No cumple", None: "—"}


class _Document(FPDF):
    def __init__(self, report: Report) -> None:
        super().__init__(format="A4")
        self.set_margins(20, 20)
        self.set_auto_page_break(True, margin=22)
        self.add_font(_FONT, "", _FONTS / "DMSans-Regular.ttf")
        self.add_font(_FONT, "B", _FONTS / "DMSans-Bold.ttf")
        self.set_title(f"Reporte de {period_label(report.period)} · {report.company_name}")
        self.set_lang("es-CO")
        self.set_creation_date(report.approved_at or report.generated_at)

    def footer(self) -> None:
        self.set_y(-15)
        self.set_font(_FONT, size=8)
        self.set_text_color(*_MUTED)
        self.cell(0, 5, f"Página {self.page_no()}", align="R")

    def text_block(
        self, text: str, *, size: float = 10.5, bold: bool = False, muted: bool = False
    ) -> None:
        self.set_font(_FONT, "B" if bold else "", size)
        self.set_text_color(*(_MUTED if muted else _INK))
        self.multi_cell(0, size * 0.53, text, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def heading(self, text: str) -> None:
        if self.will_page_break(30):  # not alone at the end of a page
            self.add_page()
        self.ln(5)
        self.text_block(text, size=13, bold=True)
        self.ln(2)


def render(report: Report) -> bytes:
    pdf = _Document(report)
    pdf.add_page()
    pdf.text_block("Reporte mensual", size=9, bold=True, muted=True)
    pdf.text_block(f"{report.company_name}, {period_label(report.period)}", size=20, bold=True)
    pdf.ln(1)
    day = report.data_as_of.day
    pdf.text_block(
        f"Datos al {day} de {month_name(report.period)} de {report.period[:4]}", size=9, muted=True
    )

    pdf.heading("Resumen ejecutivo")
    for paragraph in report.summary:
        pdf.text_block(paragraph)
        pdf.ln(2.5)

    pdf.heading("Indicadores")
    _indicators(pdf, report.indicators)

    if report.explanations:
        pdf.heading("Qué explica la variación")
        for point in report.explanations:
            pdf.text_block(f"·  {point}")
            pdf.ln(1.5)
    return bytes(pdf.output())


def _indicators(pdf: _Document, indicators: list[Snapshot]) -> None:
    pdf.set_font(_FONT, size=9)
    pdf.set_text_color(*_INK)
    pdf.set_draw_color(*_LINE)
    with pdf.table(
        col_widths=(34, 15, 15, 14, 14, 14),
        text_align=("LEFT", "RIGHT", "RIGHT", "RIGHT", "RIGHT", "LEFT"),
        borders_layout=TableBordersLayout.HORIZONTAL_LINES,
        headings_style=FontFace(emphasis="BOLD", color=_MUTED),
        line_height=5,
        padding=1.4,
    ) as table:
        table.row(("Métrica", "Mes", "Anterior", "Variación", "Meta", "Estado"))
        for item in indicators:
            table.row(
                (
                    item.name,
                    format_value(item.value, item.format),
                    format_value(item.previous, item.format),
                    _variation(item),
                    format_value(item.target, item.format),
                    "Sin datos" if item.value is None else _NOTES[item.on_target],
                )
            )


def _variation(item: Snapshot) -> str:
    change = main_change(item)
    if change is None or item.value is None or item.previous is None:
        return "—"
    signs = {"subió": "+", "bajó": "−", "se mantuvo": ""}  # noqa: RUF001
    return signs[direction(item.value, item.previous, item.format)] + change.text
