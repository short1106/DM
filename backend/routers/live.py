"""Live radio and TV."""

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi import Path as PathParam
from sqlalchemy import delete, select

from backend.auth import CurrentUser
from backend.db import session_scope
from backend.deps import Channels, Db
from backend.models import SavedChannel
from backend.schemas import ChannelKind, ChannelOut, ChannelPage, CountryOut
from backend.services.ratelimit import live_limit

router = APIRouter(prefix="/api/live", tags=["live"])

ChannelId = Annotated[str, PathParam(pattern=r"^[\w.@-]{1,120}$")]


@router.get("/saved")
def read_saved(user: CurrentUser, db: Db) -> list[ChannelOut]:
    query = select(SavedChannel).where(SavedChannel.user_id == user.id).order_by(SavedChannel.name)
    return [ChannelOut(**row.details) for row in db.scalars(query)]


@router.put("/saved/{kind}/{channel_id}", dependencies=[live_limit])
def save_channel(
    kind: ChannelKind, channel_id: ChannelId, user: CurrentUser, channels: Channels
) -> ChannelOut:
    # The directory can take a while, so no connection to the database is held meanwhile.
    channel = ChannelOut.model_validate(channels[kind].get(channel_id))
    with session_scope() as db:
        db.merge(
            SavedChannel(
                user_id=user.id,
                kind=kind,
                channel_id=channel_id,
                name=channel.name,
                details=channel.model_dump(),
            )
        )
    return channel


@router.delete("/saved/{kind}/{channel_id}", status_code=204, dependencies=[live_limit])
def forget_channel(kind: ChannelKind, channel_id: ChannelId, user: CurrentUser, db: Db) -> None:
    db.execute(
        delete(SavedChannel).where(
            SavedChannel.user_id == user.id,
            SavedChannel.kind == kind,
            SavedChannel.channel_id == channel_id,
        )
    )


@router.get("/{kind}/countries")
def read_countries(kind: ChannelKind, user: CurrentUser, channels: Channels) -> list[CountryOut]:
    counts = channels[kind].countries()
    return [CountryOut(code=code, count=count) for code, count in counts.items()]


@router.get("/{kind}", dependencies=[live_limit])
def search_channels(
    kind: ChannelKind,
    user: CurrentUser,
    channels: Channels,
    q: Annotated[str, Query(max_length=100)] = "",
    country: Annotated[str, Query(pattern=r"^([A-Z]{2})?$")] = "",
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 60,
    secure: bool = False,
) -> ChannelPage:
    """`secure` leaves out streams that a page opened with https could not play."""
    found, following = channels[kind].search(q.strip(), country, offset, limit, secure)
    return ChannelPage(
        channels=[ChannelOut.model_validate(channel) for channel in found], next_offset=following
    )
