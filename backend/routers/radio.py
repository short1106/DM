"""Live radio."""

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi import Path as PathParam
from sqlalchemy import delete, select

from backend.auth import CurrentUser
from backend.db import session_scope
from backend.deps import Db, Radio
from backend.models import SavedStation
from backend.schemas import CountryOut, StationOut, StationPage
from backend.services.ratelimit import radio_limit

router = APIRouter(prefix="/api/radio", tags=["radio"])

StationId = Annotated[str, PathParam(pattern=r"^[\w.@-]{1,120}$")]


@router.get("/saved")
def read_saved(user: CurrentUser, db: Db) -> list[StationOut]:
    query = select(SavedStation).where(SavedStation.user_id == user.id).order_by(SavedStation.name)
    return [StationOut(**row.details) for row in db.scalars(query)]


@router.put("/saved/{station_id}", dependencies=[radio_limit])
def save_station(station_id: StationId, user: CurrentUser, radio: Radio) -> StationOut:
    # The directory can take a while, so no connection to the database is held meanwhile.
    station = StationOut.model_validate(radio.get(station_id))
    with session_scope() as db:
        db.merge(
            SavedStation(
                user_id=user.id,
                station_id=station_id,
                name=station.name,
                details=station.model_dump(),
            )
        )
    return station


@router.delete("/saved/{station_id}", status_code=204, dependencies=[radio_limit])
def forget_station(station_id: StationId, user: CurrentUser, db: Db) -> None:
    db.execute(
        delete(SavedStation).where(
            SavedStation.user_id == user.id,
            SavedStation.station_id == station_id,
        )
    )


@router.get("/countries")
def read_countries(user: CurrentUser, radio: Radio) -> list[CountryOut]:
    counts = radio.countries()
    return [CountryOut(code=code, count=count) for code, count in counts.items()]


@router.get("/stations", dependencies=[radio_limit])
def search_stations(
    user: CurrentUser,
    radio: Radio,
    q: Annotated[str, Query(max_length=100)] = "",
    country: Annotated[str, Query(pattern=r"^([A-Z]{2})?$")] = "",
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 60,
    secure: bool = False,
) -> StationPage:
    """`secure` leaves out streams that a page opened with https could not play."""
    found, following = radio.search(q.strip(), country, offset, limit, secure)
    return StationPage(
        stations=[StationOut.model_validate(station) for station in found], next_offset=following
    )
