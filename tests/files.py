"""Small files like the ones people upload."""

import io

from openpyxl import Workbook

HEADER = ["id_pedido", "fecha", "region", "dias", "a_tiempo", "estado"]
NOVEMBER = [
    ["P1", "03/11/2026", "Caribe", "3,5", "No", "Entregado"],
    ["P2", "04/11/2026", "Andina", "2", "Sí", "Entregado"],
    ["P3", "05/11/2026", "Andina", "2", "Sí", "Entregado"],
    ["P4", "06/11/2026", "Caribe", "4", "Sí", "Cancelado"],
]
OCTOBER = [
    ["P8", "10/10/2026", "Caribe", "2", "Sí", "Entregado"],
    ["P9", "11/10/2026", "Andina", "3", "No", "Entregado"],
]


def csv_file(*rows: list[str], header: list[str] = HEADER) -> bytes:
    return "\n".join(";".join(row) for row in [header, *rows]).encode()


def excel_file(*rows: list[object], header: list[str] = HEADER, sheet: str = "Pedidos") -> bytes:
    book = Workbook()
    page = book.active
    assert page is not None
    page.title = sheet
    for row in [header, *rows]:
        page.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()
