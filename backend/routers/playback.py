"""Queue, YouTube matching and audio delivery."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Header
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert

from backend.auth import CurrentUser
from backend.db import session_scope
from backend.deps import Audio, Db, Jams
from backend.errors import AppError, NotFound
from backend.models import Play, QueueItem, utcnow
from backend.schemas import CandidateOut, ItemOut, QueueUpdate, ResolveOverride, TrackOut
from backend.services.audio import SourceOptions, choose_format, source_options
from backend.services.library import get_track, read_settings, require_tracks
from backend.services.ratelimit import limiter

router = APIRouter(prefix="/api", tags=["playback"])


def _settings_of(user_id: str) -> tuple[dict[str, str], SourceOptions]:
    with session_scope() as db:
        settings = read_settings(db, user_id)
        return settings, source_options(db, settings)


HISTORY_LENGTH = 50


def _remember_play(user_id: str, track_id: int) -> None:
    with session_scope() as db:
        # In one statement, as players ask for the same track several times at once.
        now = utcnow()
        play = insert(Play).values(user_id=user_id, track_id=track_id, played_at=now)
        db.execute(
            play.on_conflict_do_update(
                index_elements=["user_id", "track_id"], set_={"played_at": now}
            )
        )
        latest = (
            select(Play.track_id)
            .where(Play.user_id == user_id)
            .order_by(Play.played_at.desc())
            .limit(HISTORY_LENGTH)
        )
        db.execute(delete(Play).where(Play.user_id == user_id, Play.track_id.not_in(latest)))


@router.get("/history")
def read_history(user: CurrentUser, db: Db) -> list[TrackOut]:
    """What the user played last, newest first and every track once."""
    query = select(Play).where(Play.user_id == user.id).order_by(Play.played_at.desc())
    return [play.track for play in db.scalars(query)]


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
    _, options = _settings_of(user.id)
    candidates = audio.candidates(track_id, options.network)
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
async def override_match(
    track_id: int, body: ResolveOverride, user: CurrentUser, audio: Audio
) -> TrackOut:
    return await audio.override(track_id, body.youtube_id)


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
    jams: Jams,
    pos: int = -1,
    user_agent: Annotated[str, Header()] = "",
) -> FileResponse:
    """Send a track, preparing it first when it is not cached. Supports range requests.

    `pos` is the queue index being played and only steers prefetching.
    """
    limiter.start_stream(user.id, track_id)
    settings, options = await run_in_threadpool(_settings_of, user.id)
    audio_format = choose_format(user_agent, settings["audio_format"])
    try:
        path = await audio.play(user.id, track_id, audio_format, options)
    except AppError:
        limiter.stream_failed(user.id)
        raise
    await run_in_threadpool(_remember_play, user.id, track_id)
    # Scheduled before the body is sent, so a slow or aborted transfer cannot delay it.
    shared = None
    # A second device of the same person may play something of its own.
    if (jam := jams.of(user.id)) and jam.current and jam.current.track_id == track_id:
        pos, shared = jam.index, [entry.track_id for entry in jam.entries]
    await audio.prefetch_after(user.id, track_id, pos, user_agent, shared)
    return FileResponse(
        path,
        media_type=audio_format.media_type,
        headers={"Cache-Control": "private, no-cache", "Vary": "User-Agent"},
    )
