"""Provider-neutral metadata objects and the interface every catalogue implements."""

from dataclasses import dataclass, field
from typing import Protocol

from backend.errors import Invalid

# Tracks that no catalogue has, with the details from an imported file.
FILE_SOURCE = "file"


def make_ref(source: str, source_id: str) -> str:
    """Public ID of a catalogue entry. IDs are only unique together with their source."""
    return f"{source}:{source_id}"


def split_ref(ref: str, default_source: str, known: frozenset[str]) -> tuple[str, str]:
    """Inverse of `make_ref`. A bare ID belongs to the default source."""
    source, separator, source_id = ref.partition(":")
    if not separator:
        source, source_id = default_source, ref
    if source not in known or not source_id.isalnum() or not source_id.isascii():
        raise Invalid("Das ist keine gültige ID.")
    return source, source_id


@dataclass(frozen=True)
class TrackMeta:
    source: str
    source_id: str
    title: str
    artist: str
    album: str
    duration_ms: int
    cover_url: str | None = None
    isrc: str | None = None


@dataclass(frozen=True)
class AlbumMeta:
    source: str
    source_id: str
    name: str
    artist: str
    artist_id: str | None
    cover_url: str | None
    release_date: str
    total_tracks: int
    tracks: list[TrackMeta] = field(default_factory=list)


@dataclass(frozen=True)
class ArtistMeta:
    source: str
    source_id: str
    name: str
    image_url: str | None
    tracks: list[TrackMeta] = field(default_factory=list)
    albums: list[AlbumMeta] = field(default_factory=list)


@dataclass(frozen=True)
class PlaylistMeta:
    source: str
    source_id: str
    name: str
    owner: str
    description: str
    cover_url: str | None
    total_tracks: int | None
    tracks: list[TrackMeta] = field(default_factory=list)


type SearchHit = TrackMeta | AlbumMeta | ArtistMeta | PlaylistMeta


class MetadataProvider(Protocol):
    """`user_id` only matters to catalogues that can act on behalf of a linked account."""

    name: str
    has_isrc: bool

    def search(self, query: str, kind: str, limit: int) -> list[SearchHit]: ...
    def get_track(self, track_id: str) -> TrackMeta: ...
    def get_album(self, album_id: str) -> AlbumMeta: ...
    def get_artist(self, artist_id: str) -> ArtistMeta: ...
    def get_playlist(self, playlist_id: str, user_id: str) -> PlaylistMeta: ...
