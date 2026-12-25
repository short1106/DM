"""Search and catalogue pages, backed by the configured metadata provider."""

from typing import Annotated

from fastapi import APIRouter, Query

from backend.auth import CurrentUser
from backend.db import session_scope
from backend.deps import Db, Lyrics, Metadata
from backend.metadata import AlbumMeta, ArtistMeta, PlaylistMeta, make_ref
from backend.metadata.spotify import SpotifyProvider
from backend.schemas import (
    AlbumDetail,
    AlbumOut,
    ArtistDetail,
    ArtistOut,
    LyricsOut,
    RemotePlaylistOut,
    SearchOut,
    SearchType,
    TrackOut,
)
from backend.services.library import (
    get_track,
    get_track_by_any_id,
    read_network_settings,
    upsert_tracks,
)
from backend.services.ratelimit import lyrics_limit, search_limit
from backend.services.uploads import search_uploads, store_uploads
from backend.services.youtube import NetworkSettings

router = APIRouter(prefix="/api", tags=["catalog"])


def _album(album: AlbumMeta) -> AlbumOut:
    return AlbumOut(
        id=make_ref(album.source, album.source_id),
        name=album.name,
        artist=album.artist,
        artist_id=make_ref(album.source, album.artist_id) if album.artist_id else None,
        cover_url=album.cover_url,
        release_date=album.release_date,
        total_tracks=album.total_tracks,
    )


def _artist(artist: ArtistMeta) -> ArtistOut:
    return ArtistOut(
        id=make_ref(artist.source, artist.source_id), name=artist.name, image_url=artist.image_url
    )


def _playlist(playlist: PlaylistMeta) -> RemotePlaylistOut:
    return RemotePlaylistOut(
        id=make_ref(playlist.source, playlist.source_id),
        name=playlist.name,
        owner=playlist.owner,
        cover_url=playlist.cover_url,
        total_tracks=playlist.total_tracks,
    )


@router.get("/search", dependencies=[search_limit])
def search(
    user: CurrentUser,
    db: Db,
    catalog: Metadata,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    type: SearchType = "track",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> SearchOut:
    hits = catalog.search(q, type, limit)
    match type:
        case "track":
            return SearchOut(type=type, tracks=upsert_tracks(db, hits))
        case "album":
            return SearchOut(type=type, albums=[_album(hit) for hit in hits])
        case "artist":
            return SearchOut(type=type, artists=[_artist(hit) for hit in hits])
        case "playlist":
            return SearchOut(type=type, playlists=[_playlist(hit) for hit in hits])


@router.get("/search/uploads", dependencies=[search_limit])
def find_uploads(
    user: CurrentUser, q: Annotated[str, Query(min_length=1, max_length=200)]
) -> list[TrackOut]:
    """Uploads on YouTube and SoundCloud, for what the catalogues do not have."""
    with session_scope() as db:
        network = NetworkSettings(**read_network_settings(db))
    # The search takes seconds, so no connection to the database is held meanwhile.
    found = search_uploads(q, network)
    with session_scope() as db:
        return [TrackOut.model_validate(track) for track in store_uploads(db, found)]


@router.get("/tracks/{track_id}")
def read_track(track_id: str, user: CurrentUser, db: Db, catalog: Metadata) -> TrackOut:
    """Accepts a local track ID or a catalogue ID such as `deezer:3135556`."""
    return get_track_by_any_id(db, catalog, track_id)


@router.get("/tracks/{track_id}/lyrics", dependencies=[lyrics_limit])
def read_lyrics(track_id: int, user: CurrentUser, lyrics: Lyrics) -> LyricsOut | None:
    """Null if nobody has written them down yet."""
    with session_scope() as db:
        track = get_track(db, track_id)
        wanted = (track.title, track.artist, track.duration_ms)
    # The request can take a while, so no connection to the database is held meanwhile.
    found = lyrics.find(*wanted)
    return LyricsOut.model_validate(found) if found else None


@router.get("/albums/{album_id}")
def read_album(album_id: str, user: CurrentUser, db: Db, catalog: Metadata) -> AlbumDetail:
    album = catalog.album(album_id)
    return AlbumDetail(**_album(album).model_dump(), tracks=upsert_tracks(db, album.tracks))


@router.get("/artists/{artist_id}")
def read_artist(artist_id: str, user: CurrentUser, db: Db, catalog: Metadata) -> ArtistDetail:
    artist = catalog.artist(artist_id)
    return ArtistDetail(
        **_artist(artist).model_dump(),
        tracks=upsert_tracks(db, artist.tracks),
        albums=[_album(album) for album in artist.albums],
    )


@router.get("/spotify/playlists")
def read_spotify_playlists(user: CurrentUser) -> list[RemotePlaylistOut]:
    """Playlists of the linked Spotify account, offered for import."""
    return [_playlist(playlist) for playlist in SpotifyProvider().user_playlists(user.id)]
