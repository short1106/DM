from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
SearchType = Literal["track", "album", "artist", "playlist"]


class Row(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class TrackOut(Row):
    id: int
    spotify_id: str | None
    isrc: str | None
    title: str
    artist: str
    album: str
    duration_ms: int
    cover_url: str | None
    youtube_id: str | None
    resolve_score: float | None
    resolve_state: Literal["pending", "ok", "failed", "manual"]
    resolve_error: str | None


class AlbumOut(BaseModel):
    id: str
    name: str
    artist: str
    artist_id: str | None
    cover_url: str | None
    release_date: str
    total_tracks: int


class ArtistOut(BaseModel):
    id: str
    name: str
    image_url: str | None


class SpotifyPlaylistOut(BaseModel):
    id: str
    name: str
    owner: str
    cover_url: str | None
    total_tracks: int | None


class SearchOut(BaseModel):
    type: SearchType
    tracks: list[TrackOut] = []
    albums: list[AlbumOut] = []
    artists: list[ArtistOut] = []
    playlists: list[SpotifyPlaylistOut] = []


class AlbumDetail(AlbumOut):
    tracks: list[TrackOut]


class ArtistDetail(ArtistOut):
    tracks: list[TrackOut]
    albums: list[AlbumOut]


class PlaylistOut(Row):
    id: int
    name: str
    description: str
    spotify_id: str | None
    cover_url: str | None
    created_at: datetime
    updated_at: datetime
    track_count: int


class ItemOut(Row):
    id: int
    position: int
    track: TrackOut


class PlaylistDetail(PlaylistOut):
    items: list[ItemOut]


class PlaylistCreate(BaseModel):
    name: Name
    description: Description = ""


class PlaylistUpdate(BaseModel):
    name: Name | None = None
    description: Description | None = None


class PlaylistItemsAdd(BaseModel):
    track_ids: list[int] = Field(min_length=1, max_length=10_000)


class PlaylistReorder(BaseModel):
    item_ids: list[int]


class QueueUpdate(BaseModel):
    """`replace` swaps the whole queue, `append` adds to its end."""

    track_ids: list[int] = Field(max_length=10_000)
    mode: Literal["append", "replace"] = "append"
    # Index of the playing track, used to prefetch what follows.
    current_index: int | None = Field(default=None, ge=0)


class CandidateOut(BaseModel):
    youtube_id: str
    title: str
    channel: str
    duration_ms: int | None
    thumbnail_url: str
    score: float | None
    isrc_match: bool
    selected: bool


class ResolveOverride(BaseModel):
    youtube_id: str


class SettingsOut(BaseModel):
    cookies_path: str
    proxy: str
    prefetch_count: int
    audio_format: Literal["auto", "opus", "aac"]


class SettingsUpdate(BaseModel):
    cookies_path: str | None = None
    proxy: str | None = None
    prefetch_count: int | None = None
    audio_format: str | None = None


class MeOut(BaseModel):
    id: str
    email: str | None
    display_name: str | None
    auth_provider: Literal["local", "supabase"]
    spotify_connected: bool


class FavoritesOut(BaseModel):
    playlist_id: int | None
    track_ids: list[int]


class LoginOut(BaseModel):
    authorize_url: str
