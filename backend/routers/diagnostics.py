"""Live check of the audio sources."""

import asyncio

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool

from backend.auth import AdminUser
from backend.deps import Audio, Health, Metadata
from backend.errors import Conflict
from backend.schemas import DiagnosisOut
from backend.services.cookies import current_network
from backend.services.diagnostics import diagnose

router = APIRouter(prefix="/api/diagnostics", tags=["admin"])
_running: set[asyncio.Task] = set()


@router.get("/audio")
async def diagnose_audio(
    admin: AdminUser, catalog: Metadata, health: Health, audio: Audio
) -> DiagnosisOut:
    """Load a piece of a fixed track from every source, one after another.

    Takes up to a few minutes when sources do not answer. A failed stage is a regular result.
    """
    if _running:
        raise Conflict("Eine Prüfung läuft bereits.")
    task = asyncio.current_task()
    _running.add(task)
    try:
        network = await run_in_threadpool(current_network)
        result = await diagnose(catalog, network, health)
        audio.forget_previews()
        return result
    finally:
        _running.discard(task)
