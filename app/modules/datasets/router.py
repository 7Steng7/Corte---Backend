from fastapi import APIRouter, Response

from app.modules.datasets import service

router = APIRouter(prefix="/datasets", tags=["public"])


@router.get("/{token}.csv", summary="Approved figures for BI tools, with their secret link")
async def get_dataset(token: str) -> Response:
    return Response(
        await service.get_csv(token),
        media_type="text/csv; charset=utf-8",
        headers={"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"},
    )
