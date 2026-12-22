"""Listening together. All routes are asynchronous, because jams live on the event loop."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Header, Query, Response
from sqlalchemy import select

from backend.auth import CurrentUser
from backend.db import session_scope
from backend.deps import Audio, Jams
from backend.models import Track
from backend.schemas import (
    JamAdd,
    JamCreate,
    JamEntryOut,
    JamEntryRef,
    JamMemberOut,
    JamMove,
    JamOut,
    JamPreview,
    JamSeek,
    JamUpdate,
    TrackOut,
)
from backend.services.audio import AudioService
from backend.services.jams import Jam, JamService
from backend.services.library import get_track, require_tracks
from backend.services.ratelimit import jam_limit, search_limit

router = APIRouter(prefix="/api/jam", tags=["jam"])


def _load_tracks(track_ids: list[int]) -> dict[int, TrackOut]:
    wanted = list(set(track_ids))
    found: dict[int, TrackOut] = {}
    with session_scope() as db:
        for start in range(0, len(wanted), 500):
            query = select(Track).where(Track.id.in_(wanted[start : start + 500]))
            found |= {track.id: TrackOut.model_validate(track) for track in db.scalars(query)}
    return found


def _check_tracks(track_ids: list[int]) -> None:
    with session_scope() as db:
        require_tracks(db, track_ids)


async def _show(jams: JamService, jam: Jam, user_id: str) -> JamOut:
    tracks = await asyncio.to_thread(_load_tracks, [entry.track_id for entry in jam.entries])
    names = {member.id: member.name for member in jam.members.values()}
    # Read after the database, so that the position is as fresh as possible and nothing of the
    # jam can change in between.
    return JamOut(
        code=jam.code,
        version=jam.version,
        is_host=user_id == jam.host_id,
        can_control=jam.may_control(user_id),
        guests_control=jam.guests_control,
        members=[
            JamMemberOut(
                name=member.name, is_host=member.id == jam.host_id, is_me=member.id == user_id
            )
            for member in jam.members.values()
        ],
        entries=[
            JamEntryOut(
                id=entry.id,
                track=tracks[entry.track_id],
                added_by=names.get(entry.added_by),
                mine=entry.added_by == user_id,
            )
            for entry in jam.entries
            if entry.track_id in tracks
        ],
        index=jam.index,
        playing=jam.playing,
        started=jam.since is not None,
        position=jams.position(jam),
    )


async def _prepare_next(audio: AudioService, jam: Jam, user_id: str, user_agent: str) -> None:
    """New or moved entries may change what has to be loaded ahead."""
    if jam.playing and jam.current:
        queue = [entry.track_id for entry in jam.entries]
        await audio.prefetch_after(user_id, jam.current.track_id, jam.index, user_agent, queue)


@router.post("", status_code=201, dependencies=[jam_limit])
async def start_jam(body: JamCreate, user: CurrentUser, jams: Jams) -> JamOut:
    """Start a jam with the given queue."""
    await asyncio.to_thread(_check_tracks, body.track_ids)
    jam = jams.create(user, body.track_ids, body.index, body.position, body.playing)
    return await _show(jams, jam, user.id)


@router.get("", responses={204: {"description": "In no jam"}}, response_model=JamOut)
async def read_jam(
    user: CurrentUser, jams: Jams, version: Annotated[int, Query()] = -1
) -> JamOut | Response:
    """The current jam. Waits up to 25 seconds for something newer than `version`."""
    jam = await jams.wait(user.id, version)
    return await _show(jams, jam, user.id) if jam else Response(status_code=204)


@router.get("/invite/{code}", dependencies=[search_limit])
async def read_invitation(code: str, user: CurrentUser, jams: Jams) -> JamPreview:
    """What a link leads to, before joining."""
    jam = jams.find(code)
    return JamPreview(
        code=jam.code, host=jam.members[jam.host_id].name, member_count=len(jam.members)
    )


@router.post("/join/{code}", dependencies=[search_limit])
async def join_jam(code: str, user: CurrentUser, jams: Jams) -> JamOut:
    return await _show(jams, jams.join(user, code), user.id)


@router.delete("", status_code=204)
async def leave_jam(user: CurrentUser, jams: Jams) -> None:
    """Leave the jam. If the host leaves, it ends for everybody."""
    jams.leave(user.id)


@router.patch("", status_code=204)
async def update_jam(body: JamUpdate, user: CurrentUser, jams: Jams) -> None:
    jams.set_guests_control(user.id, body.guests_control)


@router.post("/play", status_code=204, dependencies=[jam_limit])
async def play(user: CurrentUser, jams: Jams) -> None:
    jams.play(user.id)


@router.post("/pause", status_code=204, dependencies=[jam_limit])
async def pause(user: CurrentUser, jams: Jams) -> None:
    jams.pause(user.id)


@router.post("/seek", status_code=204, dependencies=[jam_limit])
async def seek(body: JamSeek, user: CurrentUser, jams: Jams) -> None:
    jams.seek(user.id, body.position)


@router.post("/jump", status_code=204, dependencies=[jam_limit])
async def jump(body: JamEntryRef, user: CurrentUser, jams: Jams) -> None:
    jams.jump(user.id, body.entry_id)


@router.post("/ready", status_code=204)
async def report_ready(body: JamEntryRef, user: CurrentUser, jams: Jams) -> None:
    jams.ready(user.id, body.entry_id)


@router.post("/finished", status_code=204)
async def report_finished(body: JamEntryRef, user: CurrentUser, jams: Jams) -> None:
    jams.finished(user.id, body.entry_id)


@router.post("/failed", status_code=204)
async def report_failure(body: JamEntryRef, user: CurrentUser, jams: Jams) -> None:
    """Skip a track that cannot be loaded. The trouble of a single device does not count."""
    entry = jams.require(user.id).current

    def failed() -> bool:
        with session_scope() as db:
            return get_track(db, entry.track_id).resolve_state == "failed"

    if entry and entry.id == body.entry_id and await asyncio.to_thread(failed):
        jams.finished(user.id, body.entry_id)


@router.post("/entries", status_code=204, dependencies=[jam_limit])
async def add_entries(
    body: JamAdd,
    user: CurrentUser,
    jams: Jams,
    audio: Audio,
    user_agent: Annotated[str, Header()] = "",
) -> None:
    await asyncio.to_thread(_check_tracks, body.track_ids)
    jams.add(user.id, body.track_ids, body.where)
    await _prepare_next(audio, jams.require(user.id), user.id, user_agent)


@router.patch("/entries/{entry_id}", status_code=204, dependencies=[jam_limit])
async def move_entry(entry_id: int, body: JamMove, user: CurrentUser, jams: Jams) -> None:
    jams.move(user.id, entry_id, body.to)


@router.delete("/entries/{entry_id}", status_code=204, dependencies=[jam_limit])
async def remove_entry(entry_id: int, user: CurrentUser, jams: Jams) -> None:
    jams.remove(user.id, entry_id)
