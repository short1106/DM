"""Application factory and startup."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend.auth import get_auth_provider
from backend.config import get_config
from backend.db import run_migrations
from backend.errors import AppError
from backend.routers import (
    account,
    admin,
    catalog,
    cookies,
    diagnostics,
    imports,
    jam,
    playback,
    playlists,
    radio,
)
from backend.services.accounts import ensure_local_user
from backend.services.audio import close_audio, get_audio
from backend.services.cookies import desk, keep_signed_in
from backend.services.health import get_health
from backend.services.imports import close_imports
from backend.services.jams import close_jams
from backend.web import mount_web_app

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
# httpx logs full URLs, which would put search queries into the log.
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    run_migrations()
    ensure_local_user()
    # Fail at startup instead of on the first request when something is misconfigured.
    get_auth_provider()
    get_audio()
    schedule = asyncio.create_task(keep_signed_in(get_health()))
    yield
    schedule.cancel()
    desk.close()
    close_imports()
    close_jams()
    close_audio()


app = FastAPI(
    title="Dulidan Music",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
)
for module in (
    account,
    admin,
    cookies,
    diagnostics,
    catalog,
    playlists,
    playback,
    jam,
    imports,
    radio,
):
    app.include_router(module.router)
if web_dir := get_config().web_dir:
    mount_web_app(app, web_dir)


@app.exception_handler(AppError)
def handle_app_error(_: Request, error: AppError) -> JSONResponse:
    headers = {"Retry-After": str(error.retry_after)} if error.retry_after else None
    body = {"detail": error.message}
    if error.code:
        body["code"] = error.code
    if error.retry_after:
        body["retry_after"] = error.retry_after
    return JSONResponse(body, error.status_code, headers)


@app.exception_handler(RequestValidationError)
def handle_validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    fields = ", ".join(str(e["loc"][-1]) for e in error.errors())
    return JSONResponse({"detail": f"Ungültige Eingabe: {fields}"}, 422)
