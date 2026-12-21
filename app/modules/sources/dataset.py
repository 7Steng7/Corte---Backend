"""The rows of a source in DuckDB. Synchronous: it runs in a thread.

Columns are stored as c0, c1...: names from the files never become part of a query.
"""

import csv
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb

from app.modules.sources import reader
from app.modules.sources.models import Column, ColumnType, Kind, Quality
from app.modules.sources.reader import FileProblem
from app.modules.sources.values import Decimal, build_column, convert, detect, to_text

_SQL_TYPE: dict[ColumnType, str] = {
    "text": "VARCHAR",
    "number": "DOUBLE",
    "date": "DATE",
    "boolean": "BOOLEAN",
}
_EXPECTED: dict[ColumnType, str] = {
    "number": "un número",
    "date": "una fecha",
    "boolean": "Sí o No",
    "text": "un texto",
}


@dataclass(frozen=True)
class Prepared:
    columns: list[Column]
    parquet: bytes
    detail: str


@dataclass(frozen=True)
class Summary:
    rows: int
    quality: Quality
    periods: list[str]


def prepare(path: Path, kind: Kind, known: Sequence[Column]) -> Prepared:
    """Reads the file. With `known` columns, its values must fit their types."""
    sheet = reader.read(path, kind)
    rows = list(sheet.rows)
    position = {name: index for index, name in enumerate(sheet.names)}
    if known:
        columns = list(known)
    else:
        columns = [
            build_column(index, name, _present(rows, index)) for name, index in position.items()
        ]
        dates = [column for column in columns if column.type == "date"]
        if dates:
            dates[0].usage = "period_date"

    readers: list[tuple[int, Column, Decimal]] = []
    for column in columns:
        index = position[column.name]
        decimal = column.decimal
        if known and column.type == "number":
            # The same column may come once as 1.234,5 and once as 1234.5.
            found, other = detect(_present(rows, index))
            fits = all(
                convert(value, "number", decimal) is not None for value in _present(rows, index)
            )
            if not fits and found == "number":
                decimal = other
        readers.append((index, column, decimal))

    with tempfile.TemporaryDirectory() as folder:
        plain, packed = Path(folder, "rows.csv"), Path(folder, "rows.parquet")
        with plain.open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            for number, values in rows:
                line: list[object] = [number]
                for index, column, decimal in readers:
                    value = values[index]
                    if value is None:
                        line.append("")
                        continue
                    converted = convert(value, column.type, decimal)
                    if converted is None:
                        raise FileProblem(
                            f"La columna «{column.name}» trae «{to_text(value)[:40]}» en la fila "
                            f"{number} y se esperaba {_EXPECTED[column.type]}."
                        )
                    line.append(converted)
                writer.writerow(line)
        types = {"n": "BIGINT"} | {column.key: _SQL_TYPE[column.type] for column in columns}
        with duckdb.connect() as connection:
            connection.read_csv(
                str(plain),
                header=False,
                sep=",",
                quotechar='"',
                escapechar='"',
                na_values="",
                auto_detect=False,
                parallel=False,
                columns=types,
            ).write_parquet(str(packed), compression="zstd")
        return Prepared(columns, packed.read_bytes(), sheet.detail)


def _present(rows: list[tuple[int, list[object | None]]], index: int) -> list[object]:
    return [value for _, values in rows if (value := values[index]) is not None]


@contextmanager
def opened(
    columns: Sequence[Column], uploads: Sequence[bytes]
) -> Iterator[duckdb.DuckDBPyConnection]:
    """A connection with the table `data`: every upload, without the repeated rows."""
    with tempfile.TemporaryDirectory() as folder, duckdb.connect() as connection:
        connection.execute("SET memory_limit = '512MB'; SET threads = 2")
        for order, parquet in enumerate(uploads):
            path = Path(folder, f"{order}.parquet")
            path.write_bytes(parquet)
            rows = connection.read_parquet(str(path))
            rows.create(f"upload_{order}")
        yield _deduplicated(connection, columns, len(uploads))


def _deduplicated(
    connection: duckdb.DuckDBPyConnection, columns: Sequence[Column], uploads: int
) -> duckdb.DuckDBPyConnection:
    union = " UNION ALL ".join(
        f"SELECT {order} AS upload, * FROM upload_{order}"  # noqa: S608  # numbers from range()
        for order in range(uploads)
    )
    connection.execute(f"CREATE TABLE everything AS {union}")
    every = ", ".join(column.key for column in columns)
    connection.execute(
        f"CREATE TABLE data AS SELECT * FROM everything QUALIFY row_number() "  # noqa: S608
        f"OVER (PARTITION BY {every} ORDER BY upload DESC, n DESC) = 1"
    )
    # A corrected file replaces the rows it brings again: same id and date, whatever changed in
    # the rest. Within one file an id may repeat, like a product in several warehouses.
    ids = [column.key for column in columns if column.usage == "id"]
    if ids:
        same = ", ".join(ids + [c.key for c in columns if c.usage == "period_date"])
        incomplete = " OR ".join(f"{key} IS NULL" for key in ids)
        connection.execute(
            f"CREATE OR REPLACE TABLE data AS SELECT * FROM data "  # noqa: S608
            f"QUALIFY {incomplete} OR upload = max(upload) OVER (PARTITION BY {same})"
        )
    # From here on, queries only see these tables: no files, no network.
    connection.execute("SET enable_external_access = false; SET lock_configuration = true")
    return connection


def trim(parquet: bytes, period_key: str, limit: date, *, keep_undated: bool) -> bytes | None:
    """The upload without the rows before `limit`; None when nothing is left."""
    with tempfile.TemporaryDirectory() as folder, duckdb.connect() as connection:
        before, after = Path(folder, "before.parquet"), Path(folder, "after.parquet")
        before.write_bytes(parquet)
        keep = f"coalesce({period_key} >= $limit, {str(keep_undated).lower()})"
        connection.read_parquet(str(before)).create("upload")
        total, kept = connection.execute(
            f"SELECT count(*), count(*) FILTER ({keep}) FROM upload",  # noqa: S608
            {"limit": limit},
        ).fetchall()[0]
        if kept == total:
            return parquet
        if kept == 0:
            return None
        connection.sql(
            f"SELECT * FROM upload WHERE {keep} ORDER BY n",  # noqa: S608
            params={"limit": limit},
        ).write_parquet(str(after), compression="zstd")
        return after.read_bytes()


def summarize(columns: Sequence[Column], uploads: Sequence[bytes], today: date) -> Summary:
    period = next((c.key for c in columns if c.usage == "period_date"), None)
    dimensions = [column.key for column in columns if column.usage == "dimension"]
    missing = " OR ".join(f"{key} IS NULL" for key in dimensions) or "false"
    # Dates after this month are typing mistakes: they do not open a month in the panel.
    valid = f"coalesce({period} <= last_day($today::DATE), false)" if period else "true"
    with opened(columns, uploads) as connection:
        read = connection.execute("SELECT count(*) FROM everything").fetchall()[0][0]
        rows, out, incomplete = connection.execute(
            f"SELECT count(*), count(*) FILTER (NOT {valid}), count(*) FILTER ({missing}) "  # noqa: S608
            "FROM data",
            {"today": today} if period else None,
        ).fetchall()[0]
        months = (
            connection.execute(
                f"SELECT DISTINCT strftime({period}, '%Y-%m') AS month FROM data "  # noqa: S608
                f"WHERE {valid} ORDER BY month DESC",
                {"today": today},
            ).fetchall()
            if period
            else []
        )
    quality = Quality(
        read=read, duplicates=read - rows, out_of_period=out, missing_dimension=incomplete
    )
    return Summary(rows, quality, [month for (month,) in months])
