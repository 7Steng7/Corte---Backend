"""Uploaded files: each source is one kind of file, with every month that was added to it."""

import asyncio
import logging
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path, PurePosixPath
from typing import IO

import duckdb
from beanie import PydanticObjectId

from app.core.clock import utcnow
from app.core.errors import Conflict, NotFound, PayloadTooLarge, Unprocessable
from app.modules.companies import service as companies
from app.modules.metrics.models import Metric
from app.modules.sources import dataset, reader, storage
from app.modules.sources.models import ColumnUsage, Kind, Quality, Source, Upload
from app.modules.sources.reader import FileProblem

logger = logging.getLogger(__name__)

MAX_BYTES = 20 * 1024 * 1024
TOO_LARGE = "El archivo pesa más de 20 MB."
# A restart of the API stops the reading: after this time it counts as failed.
READING_LIMIT = timedelta(minutes=10)
INTERRUPTED = "La lectura del archivo se interrumpió. Súbelo de nuevo."
_KINDS: dict[str, Kind] = {".xlsx": "excel", ".csv": "csv"}
_reading = asyncio.Semaphore(2)  # each one holds a whole file in memory


@dataclass(frozen=True)
class Pending:
    """A file received and not read yet. `folder` is deleted at the end."""

    source_id: PydanticObjectId
    company_id: PydanticObjectId
    filename: str
    kind: Kind
    folder: Path

    @property
    def path(self) -> Path:
        return self.folder / "upload"


def is_reading(source: Source) -> bool:
    return source.status == "reading" and utcnow() - source.reading_since < READING_LIMIT


async def list_sources(company_id: PydanticObjectId) -> list[Source]:
    return await Source.scoped(company_id).sort("_id").to_list()


async def get_source(company_id: PydanticObjectId, source_id: PydanticObjectId) -> Source:
    source = await Source.get_scoped(company_id, source_id)
    if source is None:
        raise NotFound("Esa fuente no existe.")
    return source


async def receive(
    company_id: PydanticObjectId, filename: str, size: int, file: IO[bytes]
) -> tuple[Source, Pending]:
    """Checks the file and finds its source. The rows are read later by `process`."""
    # Some browsers send the whole path.
    filename = PurePosixPath(filename.replace("\\", "/")).name[:150]
    kind = _KINDS.get(PurePosixPath(filename).suffix.lower())
    if kind is None:
        raise Unprocessable("Solo se aceptan archivos de Excel (.xlsx) o CSV.")
    if size > MAX_BYTES:
        raise PayloadTooLarge(TOO_LARGE)

    folder = Path(tempfile.mkdtemp(prefix="corte-"))
    try:
        path = folder / "upload"
        await asyncio.to_thread(_copy, file, path)
        sheet = await asyncio.to_thread(reader.read, path, kind)
        source = await _find(company_id, filename, sheet.names)
        if source is None:
            source = await Source(
                company_id=company_id, name=filename, kind=kind, detail=sheet.detail
            ).insert()
        else:
            await _claim(source)
        assert source.id is not None  # noqa: S101
        return source, Pending(source.id, company_id, filename, kind, folder)
    except FileProblem as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise Unprocessable(str(exc)) from exc
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def _copy(file: IO[bytes], path: Path) -> None:
    with path.open("wb") as copy:
        shutil.copyfileobj(file, copy)


async def _find(company_id: PydanticObjectId, filename: str, names: list[str]) -> Source | None:
    """The source this file continues: the one with its columns, or with its name."""
    sources = await list_sources(company_id)
    for source in sources:
        if source.columns and {column.name for column in source.columns} == set(names):
            return source
    stem = PurePosixPath(filename).stem.casefold()
    for source in sources:
        if PurePosixPath(source.name).stem.casefold() != stem:
            continue
        before = [column.name for column in source.columns]
        if not before:  # its first file failed
            return source
        missing = ", ".join(f"«{name}»" for name in before if name not in names)
        new = ", ".join(f"«{name}»" for name in names if name not in before)
        changes = [f"falta {missing}"] * bool(missing) + [f"aparece {new}"] * bool(new)
        raise Unprocessable(
            f"Las columnas de «{filename}» cambiaron: {' y '.join(changes)}. "
            "Usa los mismos nombres para agregar el mes."
        )
    return None


async def _claim(source: Source) -> None:
    """Marks the source as reading, unless another file is being read."""
    now = utcnow()
    result = await Source.scoped(
        source.company_id,
        {
            "_id": source.id,
            "$or": [
                {"status": {"$ne": "reading"}},
                {"reading_since": {"$lte": now - READING_LIMIT}},
            ],
        },
    ).update({"$set": {"status": "reading", "error": None, "reading_since": now}})
    if not result.modified_count:
        raise Conflict("Todavía estamos leyendo el archivo anterior. Espera unos segundos.")
    source.status, source.error, source.reading_since = "reading", None, now


async def process(pending: Pending) -> None:
    """Reads the file and adds it to its source. Runs after the response."""
    try:
        async with _reading:
            await _add(pending)
    except FileProblem as exc:
        await _fail(pending, str(exc))
    except Exception:
        # No file name: it may say something about the company.
        logger.exception("Could not read an upload of source %s", pending.source_id)
        await _fail(pending, "No se pudo leer el archivo. Revisa que no esté dañado.")
    finally:
        shutil.rmtree(pending.folder, ignore_errors=True)


async def _add(pending: Pending) -> None:
    source = await Source.get_scoped(pending.company_id, pending.source_id)
    if source is None:
        return  # deleted in the meantime
    prepared = await asyncio.to_thread(
        dataset.prepare, pending.path, pending.kind, list(source.columns)
    )
    file_id = await storage.save(pending.company_id, pending.filename, prepared.parquet)
    now = utcnow()
    source.columns = prepared.columns
    source.uploads.append(Upload(file_id=file_id, filename=pending.filename, uploaded_at=now))
    source.detail, source.updated_at = prepared.detail, now
    source.status, source.error = "ready", None
    try:
        await _summarize(source)
        saved = await _save(source)
    except BaseException:
        await storage.delete(source.uploads[-1:])
        raise
    if not saved:
        await storage.delete(source.uploads[-1:])


async def _fail(pending: Pending, error: str) -> None:
    await Source.scoped(pending.company_id, Source.id == pending.source_id).update(
        {"$set": {"status": "failed", "error": error}}
    )


async def _summarize(source: Source) -> None:
    if not source.uploads:  # everything was older than the retention
        source.rows, source.quality, source.periods = 0, Quality(), []
        return
    today = await companies.today(source.company_id)
    uploads = await storage.load(source.uploads)
    summary = await asyncio.to_thread(dataset.summarize, source.columns, uploads, today)
    source.rows, source.quality, source.periods = summary.rows, summary.quality, summary.periods


async def _save(source: Source) -> bool:
    """Writes the source only if it still exists: it may have been deleted while reading."""
    values = source.model_dump(exclude={"id", "company_id", "revision_id"})
    result = await Source.scoped(source.company_id, Source.id == source.id).update({"$set": values})
    return bool(result.matched_count)


async def update_columns(
    company_id: PydanticObjectId, source_id: PydanticObjectId, usage: dict[str, ColumnUsage]
) -> Source:
    source = await get_source(company_id, source_id)
    if is_reading(source):
        raise Conflict("Espera a que termine la lectura del archivo.")
    for name, value in usage.items():
        column = source.column(name)
        if column is None:
            raise Unprocessable(f"La fuente no tiene la columna «{name}».")
        if value == "period_date" and column.type != "date":
            raise Unprocessable(f"«{name}» no tiene fechas, así que no puede definir el periodo.")
        if value == "measure" and column.type not in ("number", "boolean"):
            raise Unprocessable(f"«{name}» no tiene números, así que no puede ser una medida.")
        column.usage = value
    if sum(column.usage == "period_date" for column in source.columns) > 1:
        raise Unprocessable("Solo una columna puede ser la fecha del periodo.")
    await _summarize(source)
    await _save(source)
    return source


async def delete_source(company_id: PydanticObjectId, source_id: PydanticObjectId) -> None:
    source = await get_source(company_id, source_id)
    used_by = await Metric.scoped(company_id, Metric.source_id == source_id).to_list()
    if used_by:
        names = ", ".join(f"«{metric.name}»" for metric in used_by)
        raise Conflict(f"Estas métricas usan la fuente: {names}. Elimínalas primero.")
    await Source.scoped(company_id, Source.id == source.id).delete()
    await storage.delete(source.uploads)


async def query[T](source: Source, run: Callable[[duckdb.DuckDBPyConnection], T]) -> T:
    """Runs `run` in a thread with the table `data` of the source."""
    uploads = await storage.load(source.uploads)

    def work() -> T:
        with dataset.opened(source.columns, uploads) as connection:
            return run(connection)

    return await asyncio.to_thread(work)


async def stored(company_id: PydanticObjectId) -> tuple[int, int]:
    """Months with data and bytes used."""
    months = {month for source in await list_sources(company_id) for month in source.periods}
    return len(months), await storage.size(company_id)


async def forget_before(company_id: PydanticObjectId, limit: date) -> None:
    """Deletes the rows of the months before `limit`. The reports keep their own copy."""
    for source in await list_sources(company_id):
        if not is_reading(source):
            await _forget(source, limit)


async def _forget(source: Source, limit: date) -> None:
    period = source.period_column
    kept: list[Upload] = []
    old: list[Upload] = []
    new: list[Upload] = []
    for upload in source.uploads:
        # Rows without a date are as old as the file they came in.
        recent = upload.uploaded_at.date() >= limit
        [content] = await storage.load([upload])
        if period is None:
            trimmed = content if recent else None
        else:
            trimmed = await asyncio.to_thread(
                dataset.trim, content, period.key, limit, keep_undated=recent
            )
        if trimmed is content:
            kept.append(upload)
            continue
        old.append(upload)
        if trimmed is not None:
            file_id = await storage.save(source.company_id, upload.filename, trimmed)
            new.append(upload.model_copy(update={"file_id": file_id}))
            kept.append(new[-1])
    if not old:
        return
    source.uploads = kept
    await _summarize(source)
    values = source.model_dump(include={"uploads", "rows", "quality", "periods"})
    # Only if nobody uploaded a file in the meantime; if so, it waits until tomorrow.
    result = await Source.scoped(
        source.company_id,
        {"_id": source.id, "updated_at": source.updated_at, "status": {"$ne": "reading"}},
    ).update({"$set": values})
    await storage.delete(old if result.matched_count else new)
