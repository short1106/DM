"""Search among what people uploaded to YouTube and SoundCloud.

Finds what the catalogues lack: remixes, live recordings, sets and unreleased tracks.
"""

import logging
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy.orm import Session

from backend.audio.sources import SOURCES
from backend.errors import AppError
from backend.metadata import TrackMeta
from backend.models import Track
from backend.services import resolver
from backend.services.library import upsert_tracks
from backend.services.youtube import NetworkSettings, Video

log = logging.getLogger(__name__)

RESULTS_PER_SOURCE = 10
# Leaves out clips and the excerpts that SoundCloud offers instead of paid tracks.
MIN_SECONDS = 40
MAX_SECONDS = 3 * 3600


def _meta(source: str, video: Video) -> TrackMeta:
    channel = video.channel.removesuffix(" - Topic") or "Unbekannt"
    # Most uploads carry the artist in the title, which says more than the name of the channel.
    artist, dash, title = video.title.partition(" - ")
    named = bool(dash and artist.strip() and title.strip())
    return TrackMeta(
        source=source,
        source_id=video.id,
        title=title.strip() if named else video.title,
        artist=artist.strip() if named else channel,
        album="",
        duration_ms=round((video.duration_s or 0) * 1000),
        cover_url=video.thumbnail_url if source == "youtube" else video.artwork_url,
    )


def search_uploads(query: str, network: NetworkSettings) -> list[TrackMeta]:
    """Both sources at once. One of them failing only matters if the other finds nothing."""
    searches = {"youtube": resolver.search_videos, "soundcloud": resolver.search_sounds}
    with ThreadPoolExecutor(len(searches)) as pool:
        running = {
            name: pool.submit(search, query, RESULTS_PER_SOURCE, network)
            for name, search in searches.items()
        }
    found: list[TrackMeta] = []
    errors: list[AppError] = []
    for name in SOURCES:
        try:
            videos = running[name].result()
        except AppError as error:
            log.warning("Search for uploads at %s failed: %s", name, error.message)
            errors.append(error)
            continue
        found += [
            _meta(name, video)
            for video in videos
            if video.duration_s and MIN_SECONDS <= video.duration_s <= MAX_SECONDS
        ]
    if errors and not found:
        raise errors[0]
    return found


def store_uploads(db: Session, items: list[TrackMeta]) -> list[Track]:
    """An upload is its own recording, so there is nothing to match."""
    tracks = upsert_tracks(db, items)
    for track in tracks:
        if track.audio_source is None:
            track.audio_source, track.audio_source_id = track.source, track.source_id
            track.youtube_id = track.source_id if track.source == "youtube" else None
            track.resolve_state = "manual"
    db.flush()
    return tracks
