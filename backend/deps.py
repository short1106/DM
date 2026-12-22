from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from backend.db import session_scope
from backend.services.audio import AudioService, get_audio
from backend.services.spotify import SpotifyClient, get_spotify


def _session() -> Iterator[Session]:
    with session_scope() as db:
        yield db


# Function scope commits before the response is sent, so clients can read their own writes.
Db = Annotated[Session, Depends(_session, scope="function")]
Spotify = Annotated[SpotifyClient, Depends(get_spotify)]
Audio = Annotated[AudioService, Depends(get_audio)]
