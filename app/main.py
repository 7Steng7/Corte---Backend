import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress

from fastapi import APIRouter, FastAPI, Request, Response

from app.core.config import get_settings
from app.core.db import init_db
from app.core.errors import problem, register_error_handlers
from app.modules.auth.router import router as auth_router
from app.modules.automation.service import run_forever
from app.modules.datasets.router import router as datasets_router
from app.modules.metrics.router import router as metrics_router
from app.modules.overview.router import router as overview_router
from app.modules.questions.router import router as questions_router
from app.modules.reports.router import public_router as public_reports_router
from app.modules.reports.router import router as reports_router
from app.modules.settings.router import router as settings_router
from app.modules.sources.router import router as sources_router
from app.modules.sources.service import MAX_BYTES, TOO_LARGE

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        client = await init_db(settings)
        automation = asyncio.create_task(run_forever()) if settings.run_automation else None
        yield
        if automation:
            automation.cancel()
            with suppress(asyncio.CancelledError):
                await automation
        await client.close()

    show_docs = settings.environment != "production"
    app = FastAPI(
        title="Corte API",
        lifespan=lifespan,
        docs_url="/api/docs" if show_docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if show_docs else None,
    )

    register_error_handlers(app)

    @app.middleware("http")
    async def check_request(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # CSRF: the cookie travels by itself, and browsers always say where these requests start.
        origin = request.headers.get("origin")
        if request.method in UNSAFE_METHODS and origin and origin not in settings.allowed_origins:
            return problem(request, 403)
        # Before reading the body; the exact size of the file is checked after.
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > MAX_BYTES + 100_000:
            return problem(request, 413, TOO_LARGE)
        return await call_next(request)

    api = APIRouter(prefix="/api/v1")

    @api.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    api.include_router(auth_router)
    api.include_router(sources_router)
    api.include_router(metrics_router)
    api.include_router(overview_router)
    api.include_router(reports_router)
    api.include_router(public_reports_router)
    api.include_router(questions_router)
    api.include_router(settings_router)
    api.include_router(datasets_router)
    app.include_router(api)
    return app
