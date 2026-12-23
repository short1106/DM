"""Taking playlists and favorites along from Spotify: upload a file, choose lists, wait."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from backend.auth import CurrentUser
from backend.deps import Imports, Metadata
from backend.errors import Invalid
from backend.schemas import ImportListOut, ImportOut, ImportStart
from backend.services.imports import ImportJob
from backend.services.library_files import MAX_UPLOAD_BYTES, read_library
from backend.services.ratelimit import playlist_limit

router = APIRouter(prefix="/api/imports", tags=["playlists"])


def _out(job: ImportJob) -> ImportOut:
    return ImportOut(
        state=job.state,
        lists=[
            ImportListOut(name=item.name, is_favorites=item.is_favorites, count=len(item.entries))
            for item in job.lists
        ],
        total=job.total,
        done=job.done,
        found=job.found,
        missing=list(job.missing) if job.state != "running" else [],
        playlists=job.playlists,
        favorites=job.favorites,
        error=job.error,
    )


@router.post("", status_code=201, dependencies=[playlist_limit])
async def upload_library(
    request: Request,
    user: CurrentUser,
    imports: Imports,
    name: Annotated[str, Query(max_length=300)] = "",
) -> ImportOut:
    """The body is the file itself. Nothing is imported until lists have been chosen."""
    imports.require_idle(user.id)
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_UPLOAD_BYTES:
            raise Invalid(f"Die Datei ist größer als {MAX_UPLOAD_BYTES // 1024**2} MB.")
    lists = await asyncio.to_thread(read_library, name, bytes(data))
    return _out(imports.prepare(user.id, lists))


@router.get("", responses={204: {"description": "No import"}}, response_model=ImportOut)
def read_import(user: CurrentUser, imports: Imports) -> ImportOut | Response:
    job = imports.get(user.id)
    return _out(job) if job else Response(status_code=204)


@router.post("/start", status_code=202, dependencies=[playlist_limit])
def start_import(
    body: ImportStart, user: CurrentUser, imports: Imports, catalog: Metadata
) -> ImportOut:
    return _out(imports.start(user.id, body.lists, catalog))


@router.delete("", status_code=204)
def discard_import(user: CurrentUser, imports: Imports) -> None:
    imports.discard(user.id)
