"""Queue, YouTube matching and audio delivery."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Header
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy import delete, func, select

from backend.auth import CurrentUser
from backend.db import session_scope
from backend.deps import Audio, Db
from backend.errors import NotFound
from backend.models import QueueItem
from backend.schemas import CandidateOut, ItemOut, QueueUpdate, ResolveOverride, TrackOut
from backend.services.audio import choose_format
from backend.services.library import get_track, read_settings, require_tracks
from backend.services.youtube import NetworkSettings

router = APIRouter(prefix="/api", tags=["playback"])


def _settings_of(user_id: str) -> tuple[dict[str, str], NetworkSettings]:
    with session_scope() as db:
        settings = read_settings(db, user_id)
    return settings, NetworkSettings(settings["cookies_path"], settings["proxy"])


# --- Queue ------------------------------------------------------------------------------------


@router.get("/queue")
def read_queue(user: CurrentUser, db: Db) -> list[ItemOut]:
    query = select(QueueItem).where(QueueItem.user_id == user.id).order_by(QueueItem.position)
    return list(db.scalars(query))


@router.post("/queue", status_code=201)
def update_queue(
    body: QueueUpdate,
    user: CurrentUser,
    db: Db,
    audio: Audio,
    background: BackgroundTasks,
    user_agent: Annotated[str, Header()] = "",
) -> list[ItemOut]:
    require_tracks(db, body.track_ids)
    start = 0
    if body.mode == "replace":
        db.execute(delete(QueueItem).where(QueueItem.user_id == user.id))
    else:
        highest = db.scalar(
            select(func.max(QueueItem.position)).where(QueueItem.user_id == user.id)
        )
        start = 0 if highest is None else highest + 1
    db.add_all(
        QueueItem(user_id=user.id, track_id=track_id, position=start + offset)
        for offset, track_id in enumerate(body.track_ids)
    )
    db.flush()
    queue = read_queue(user, db)
    if body.current_index is not None and body.current_index < len(queue):
        current = queue[body.current_index]
        background.add_task(
            audio.prefetch_after, user.id, current.track_id, body.current_index, user_agent
        )
    return queue


@router.delete("/queue/{item_id}", status_code=204)
def remove_from_queue(item_id: int, user: CurrentUser, db: Db) -> None:
    removed = db.execute(
        delete(QueueItem).where(QueueItem.id == item_id, QueueItem.user_id == user.id)
    )
    if not removed.rowcount:
        raise NotFound("Dieser Titel ist nicht mehr in der Warteschlange.")


# --- Matching ---------------------------------------------------------------------------------


@router.get("/resolve/{track_id}/candidates")
def read_candidates(track_id: int, user: CurrentUser, audio: Audio) -> list[CandidateOut]:
    _, network = _settings_of(user.id)
    candidates = audio.candidates(track_id, network)
    with session_scope() as db:
        selected = get_track(db, track_id).youtube_id
    return [
        CandidateOut(
            youtube_id=candidate.video.id,
            title=candidate.video.title,
            channel=candidate.video.channel,
            duration_ms=round(candidate.video.duration_s * 1000)
            if candidate.video.duration_s
            else None,
            thumbnail_url=candidate.video.thumbnail_url,
            score=candidate.score,
            isrc_match=candidate.isrc_match,
            selected=candidate.video.id == selected,
        )
        for candidate in candidates
    ]


@router.put("/resolve/{track_id}")
def override_match(
    track_id: int, body: ResolveOverride, user: CurrentUser, audio: Audio
) -> TrackOut:
    return audio.override(track_id, body.youtube_id)


# --- Stream -----------------------------------------------------------------------------------


@router.get(
    "/stream/{track_id}",
    response_class=FileResponse,
    responses={206: {"description": "Partial content"}, 416: {"description": "Invalid range"}},
)
async def stream(
    track_id: int,
    user: CurrentUser,
    audio: Audio,
    pos: int = -1,
    user_agent: Annotated[str, Header()] = "",
) -> FileResponse:
    """Send a track, preparing it first when it is not cached. Supports range requests.

    `pos` is the queue index being played and only steers prefetching.
    """
    settings, network = await run_in_threadpool(_settings_of, user.id)
    audio_format = choose_format(user_agent, settings["audio_format"])
    job = audio.request(track_id, audio_format, network)
    # Shielded: other listeners may share the job, and a finished file is worth keeping.
    path = await asyncio.shield(asyncio.wrap_future(job))
    # Scheduled before the body is sent, so a slow or aborted transfer cannot delay it.
    await run_in_threadpool(audio.prefetch_after, user.id, track_id, pos, user_agent)
    return FileResponse(
        path,
        media_type=audio_format.media_type,
        headers={"Cache-Control": "private, no-cache", "Vary": "User-Agent"},
    )
