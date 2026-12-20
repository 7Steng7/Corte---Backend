"""Reads Excel and CSV files. Plain functions, no database: they run in a thread."""

import csv
import io
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from app.modules.sources.models import Kind
from app.modules.sources.values import clean

MAX_ROWS = 200_000
MAX_COLUMNS = 100
MAX_NAME = 100
# An .xlsx is a zip: a small file can hide a huge one.
MAX_UNZIPPED_BYTES = 300 * 1024 * 1024


class FileProblem(Exception):
    """The message is for the person who uploaded the file."""


@dataclass(frozen=True)
class Sheet:
    names: list[str]
    detail: str
    rows: Iterator[tuple[int, list[object | None]]]
    """Row number in the file and its values, as many as names."""


def read(path: Path, kind: Kind) -> Sheet:
    cells, detail = _excel(path) if kind == "excel" else _csv(path)
    lines = enumerate(cells, start=1)
    for _, values in lines:
        header = [clean(value) for value in values]
        if any(value is not None for value in header):
            names = _names(header)
            return Sheet(names, detail, _rows(lines, len(names)))
    raise FileProblem("El archivo está vacío.")


def _names(header: list[object | None]) -> list[str]:
    while header[-1] is None:
        header.pop()
    if len(header) > MAX_COLUMNS:
        raise FileProblem(f"El archivo tiene más de {MAX_COLUMNS} columnas.")
    names = [
        " ".join(str(value).split())[:MAX_NAME] if value is not None else f"Columna {index}"
        for index, value in enumerate(header, start=1)
    ]
    repeated = next((name for name in names if names.count(name) > 1), None)
    if repeated:
        raise FileProblem(
            f"Hay más de una columna llamada «{repeated}». Cambia uno de los nombres."
        )
    return names


def _rows(lines: Any, width: int) -> Iterator[tuple[int, list[object | None]]]:
    count = 0
    for number, raw in lines:
        values = [clean(value) for value in raw]
        if all(value is None for value in values):
            continue
        if any(value is not None for value in values[width:]):
            raise FileProblem(f"La fila {number} tiene más valores que columnas el encabezado.")
        count += 1
        if count > MAX_ROWS:
            raise FileProblem(f"El archivo tiene más de {MAX_ROWS:,} filas.".replace(",", "."))
        yield number, values[:width] + [None] * (width - len(values))
    if count == 0:
        raise FileProblem("El archivo solo tiene el encabezado, sin filas de datos.")


def _excel(path: Path) -> tuple[Iterator[tuple[object, ...]], str]:
    problem = FileProblem("No se pudo abrir el archivo de Excel. Guárdalo de nuevo como .xlsx.")
    try:
        with zipfile.ZipFile(path) as package:
            if sum(item.file_size for item in package.infolist()) > MAX_UNZIPPED_BYTES:
                raise FileProblem("El archivo de Excel es demasiado grande.")
        book = load_workbook(io.BytesIO(path.read_bytes()), read_only=True, data_only=True)
        if not book.worksheets:
            raise problem
        sheet = book.worksheets[0]
        sheet.reset_dimensions()  # some programs write them wrong
    except (zipfile.BadZipFile, InvalidFileException, KeyError, ValueError, OSError) as exc:
        raise problem from exc

    def rows() -> Iterator[tuple[object, ...]]:
        try:
            yield from sheet.iter_rows(values_only=True)
        finally:
            book.close()

    return rows(), f"Excel · hoja {sheet.title}"


def _csv(path: Path) -> tuple[Iterator[list[str]], str]:
    data = path.read_bytes()
    if b"\0" in data:
        raise FileProblem("El archivo no es un CSV de texto.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")  # what Excel writes on Windows
    first = next((line for line in text.splitlines() if line.strip()), "")
    separators = {";": "punto y coma", ",": "coma", "\t": "tabulación"}
    separator = max(separators, key=lambda mark: len(next(csv.reader([first], delimiter=mark), [])))

    def rows() -> Iterator[list[str]]:
        try:
            yield from csv.reader(io.StringIO(text, newline=""), delimiter=separator)
        except csv.Error as exc:
            raise FileProblem("El CSV tiene filas que no se pueden leer.") from exc

    return rows(), f"CSV · separado por {separators[separator]}"
