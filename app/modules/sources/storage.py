"""Parquet files in GridFS: inside MongoDB, so the API needs no disk of its own."""

import asyncio
from collections.abc import Sequence

from beanie import PydanticObjectId
from gridfs.asynchronous import AsyncGridFSBucket
from gridfs.errors import NoFile

from app.modules.sources.models import Source, Upload


def _bucket() -> AsyncGridFSBucket:
    return AsyncGridFSBucket(Source.get_pymongo_collection().database, bucket_name="uploads")


async def save(company_id: PydanticObjectId, filename: str, parquet: bytes) -> PydanticObjectId:
    metadata = {"company_id": company_id}
    file_id = await _bucket().upload_from_stream(filename, parquet, metadata=metadata)
    return PydanticObjectId(file_id)


async def load(uploads: Sequence[Upload]) -> list[bytes]:
    async def one(upload: Upload) -> bytes:
        stream = await _bucket().open_download_stream(upload.file_id)
        return await stream.read()

    return list(await asyncio.gather(*(one(upload) for upload in uploads)))


async def size(company_id: PydanticObjectId) -> int:
    """Bytes stored for the company."""
    files = Source.get_pymongo_collection().database["uploads.files"]
    cursor = await files.aggregate(
        [
            {"$match": {"metadata.company_id": company_id}},
            {"$group": {"_id": None, "total": {"$sum": "$length"}}},
        ]
    )
    found = await cursor.to_list()
    return int(found[0]["total"]) if found else 0


async def delete(uploads: Sequence[Upload]) -> None:
    for upload in uploads:
        try:
            await _bucket().delete(upload.file_id)
        except NoFile:
            continue
