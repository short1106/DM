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
    source: str
    source_id: str | None
    spotify_id: str | None
    isrc: str | None
    title: str
    artist: str
    album: str
    duration_ms: int
    cover_url: str | None
    youtube_id: str | None
    audio_source: str | None
    audio_source_id: str | None
    resolve_score: float | None
    resolve_state: Literal["pending", "ok", "failed", "manual"]
    resolve_error: str | None
    resolve_error_source: str | None


class AlbumOut(BaseModel):
    """IDs of albums, artists and remote playlists name their source: `deezer:302127`."""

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


class RemotePlaylistOut(BaseModel):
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
    playlists: list[RemotePlaylistOut] = []


class AlbumDetail(AlbumOut):
    tracks: list[TrackOut]


class ArtistDetail(ArtistOut):
    tracks: list[TrackOut]
    albums: list[AlbumOut]


class PlaylistOut(Row):
    id: int
    name: str
    description: str
    source: str | None
    source_id: str | None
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
    cookies_browser: str
    cookies_path: str
    proxy: str
    prefetch_count: int
    audio_format: Literal["auto", "opus", "aac"]
    audio_chain: str


class SettingsUpdate(BaseModel):
    cookies_browser: str | None = None
    cookies_path: str | None = None
    proxy: str | None = None
    prefetch_count: int | None = None
    audio_format: str | None = None
    audio_chain: str | None = None


class MeOut(BaseModel):
    id: str
    email: str | None
    display_name: str | None
    role: Literal["user", "admin"]
    auth_provider: Literal["local", "supabase"]
    # Whether new accounts have to use an invite.
    invites_required: bool
    # Whether the server has Spotify credentials, linking an account needs them.
    spotify_available: bool
    spotify_connected: bool


class FavoritesOut(BaseModel):
    playlist_id: int | None
    track_ids: list[int]


class LoginOut(BaseModel):
    authorize_url: str


class AuthConfigOut(BaseModel):
    """What the login page needs. The key is the public one."""

    provider: Literal["local", "supabase"]
    url: str
    key: str


class RegisterIn(BaseModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class SourceOut(Row):
    name: str
    label: str
    status: Literal["ok", "degraded"]
    last_error: str | None
    retry_in: int
    # Set while the source waits for the administrator, not for time to pass.
    problem: Literal["cookies_missing", "cookies_expired"] | None


class InviteOut(Row):
    code: str
    created_by: str
    used_by: str | None
    created_at: datetime
    used_at: datetime | None


class UserOut(Row):
    id: str
    email: str | None
    display_name: str | None
    role: Literal["user", "admin"]
    created_at: datetime


class HeartbeatOut(Row):
    """Automatic renewal of the YouTube sign-in."""

    # `no_browser` without Playwright, `no_profile` before the first sign-in.
    mode: Literal["off", "no_browser", "no_profile", "on"]
    result: Literal["ok", "signed_out", "failed"] | None
    reason: str | None
    last_run: datetime | None
    next_run: datetime | None


class CookieLoginOut(Row):
    state: Literal["open", "done", "cancelled", "failed"]
    reason: str | None
    # Address of the window on the server itself, null if it has a screen.
    url: str | None


class CookieCheckOut(BaseModel):
    ok: bool
    reason: str | None
    problem: Literal["cookies_missing", "cookies_expired"] | None
    # yt-dlp's own words
    error: str | None
    bytes_loaded: int
    heartbeat: HeartbeatOut | None


class StatsOut(BaseModel):
    users: int
    cache_bytes: int
    cache_max_bytes: int
    cache_files: int
    downloads_total: int
    downloads_today: int
    downloads_active: int
    download_slots: int
    sources: list[SourceOut]
    # null when the cookies come from another browser
    heartbeat: HeartbeatOut | None


class DiagnosisStage(Row):
    name: str
    label: str
    status: Literal["ok", "failed"]
    reason: str | None
    problem: Literal["cookies_missing", "cookies_expired"] | None
    # The unabridged message of yt-dlp, when it was yt-dlp that failed.
    error: str | None
    http_status: int | None
    duration_ms: int
    bytes_loaded: int
    recording: str | None


class DiagnosisOut(Row):
    track: str
    # Version of the PO token service, null when it cannot be reached.
    po_token_service: str | None
    # yt-dlp's own words when the service answers but creates no token.
    po_token_error: str | None
    stages: list[DiagnosisStage]


# --- Import -----------------------------------------------------------------------------------


class ImportListOut(BaseModel):
    name: str
    is_favorites: bool
    count: int


class ImportStart(BaseModel):
    # Positions in the offered lists.
    lists: Annotated[list[int], Field(min_length=1, max_length=10_000)]


class ImportOut(BaseModel):
    state: Literal["ready", "running", "done", "failed"]
    lists: list[ImportListOut]
    total: int
    done: int
    # Artist and title of what no catalogue has, complete once the import has ended.
    uncatalogued: list[str]
    playlists: int
    favorites: int
    error: str | None


# --- Radio ------------------------------------------------------------------------------------


class LyricLineOut(Row):
    text: str
    # Seconds from the start, missing if the lyrics have no times.
    time: float | None


class LyricsOut(Row):
    synced: bool
    instrumental: bool
    lines: list[LyricLineOut]


class StationOut(Row):
    id: str
    name: str
    country: str
    logo_url: str | None
    streams: list[str]
    hls: bool
    detail: str


class StationPage(BaseModel):
    stations: list[StationOut]
    next_offset: int | None


class CountryOut(BaseModel):
    code: str
    count: int


# --- Jam --------------------------------------------------------------------------------------


JamTracks = Annotated[list[int], Field(min_length=1, max_length=500)]


class JamCreate(BaseModel):
    track_ids: Annotated[list[int], Field(max_length=1000)] = []
    index: int = Field(default=0, ge=0)
    position: float = Field(default=0, ge=0, allow_inf_nan=False)
    playing: bool = False


class JamUpdate(BaseModel):
    guests_control: bool


class JamAdd(BaseModel):
    track_ids: JamTracks
    where: Literal["end", "next", "now"] = "end"


class JamEntryRef(BaseModel):
    entry_id: int


class JamMove(BaseModel):
    to: int = Field(ge=0)


class JamSeek(BaseModel):
    position: float = Field(ge=0, allow_inf_nan=False)


class JamMemberOut(BaseModel):
    name: str
    is_host: bool
    is_me: bool


class JamEntryOut(BaseModel):
    id: int
    track: TrackOut
    # Null when that person has left.
    added_by: str | None
    mine: bool


class JamPreview(BaseModel):
    code: str
    host: str
    member_count: int


class JamOut(BaseModel):
    code: str
    version: int
    is_host: bool
    can_control: bool
    guests_control: bool
    members: list[JamMemberOut]
    entries: list[JamEntryOut]
    index: int
    playing: bool
    # False while the first device is still loading, the position stands still until then.
    started: bool
    position: float
