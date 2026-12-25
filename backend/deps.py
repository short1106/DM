from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from backend.db import session_scope
from backend.metadata import Catalog, get_catalog
from backend.services.audio import AudioService, get_audio
from backend.services.health import SourceHealth, get_health
from backend.services.imports import ImportService, get_imports
from backend.services.jams import JamService, get_jams
from backend.services.lyrics import LyricsDirectory, get_lyrics
from backend.services.radio import RadioDirectory, get_radio
from backend.services.spotify import SpotifyClient, get_spotify


def _session() -> Iterator[Session]:
    with session_scope() as db:
        yield db


# Function scope commits before the response is sent, so clients can read their own writes.
Db = Annotated[Session, Depends(_session, scope="function")]
Spotify = Annotated[SpotifyClient, Depends(get_spotify)]


async def _audio() -> AudioService:
    # Asynchronous so that it runs on the event loop the service belongs to.
    return get_audio()


Audio = Annotated[AudioService, Depends(_audio)]


async def _jams() -> JamService:
    return get_jams()


Jams = Annotated[JamService, Depends(_jams)]
Lyrics = Annotated[LyricsDirectory, Depends(get_lyrics)]
Radio = Annotated[RadioDirectory, Depends(get_radio)]
Imports = Annotated[ImportService, Depends(get_imports)]
Metadata = Annotated[Catalog, Depends(get_catalog)]
Health = Annotated[SourceHealth, Depends(get_health)]
