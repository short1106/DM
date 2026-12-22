"""Search and catalogue pages, backed by Spotify metadata."""

from typing import Annotated, Any

from fastapi import APIRouter, Query

from backend.auth import CurrentUser
from backend.deps import Db, Spotify
from backend.schemas import (
    AlbumDetail,
    AlbumOut,
    ArtistDetail,
    ArtistOut,
    SearchOut,
    SearchType,
    SpotifyPlaylistOut,
    TrackOut,
)
from backend.services.library import cover_of, get_track_by_any_id, upsert_tracks

router = APIRouter(prefix="/api", tags=["catalog"])


def _album(album: dict[str, Any]) -> AlbumOut:
    artists = album.get("artists") or []
    return AlbumOut(
        id=album["id"],
        name=album["name"],
        artist=", ".join(artist["name"] for artist in artists),
        artist_id=artists[0]["id"] if artists else None,
        cover_url=cover_of(album.get("images")),
        release_date=album.get("release_date") or "",
        total_tracks=album.get("total_tracks") or 0,
    )


def _artist(artist: dict[str, Any]) -> ArtistOut:
    return ArtistOut(id=artist["id"], name=artist["name"], image_url=cover_of(artist.get("images")))


def _playlist(playlist: dict[str, Any]) -> SpotifyPlaylistOut:
    contents = playlist.get("items") or playlist.get("tracks") or {}
    return SpotifyPlaylistOut(
        id=playlist["id"],
        name=playlist["name"],
        owner=(playlist.get("owner") or {}).get("display_name") or "",
        cover_url=cover_of(playlist.get("images")),
        total_tracks=contents.get("total"),
    )


@router.get("/search")
def search(
    user: CurrentUser,
    db: Db,
    spotify: Spotify,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    type: SearchType = "track",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> SearchOut:
    items = spotify.search(q, type, limit)
    match type:
        case "track":
            return SearchOut(type=type, tracks=upsert_tracks(db, items))
        case "album":
            return SearchOut(type=type, albums=[_album(item) for item in items])
        case "artist":
            return SearchOut(type=type, artists=[_artist(item) for item in items])
        case "playlist":
            return SearchOut(type=type, playlists=[_playlist(item) for item in items])


@router.get("/tracks/{track_id}")
def read_track(track_id: str, user: CurrentUser, db: Db, spotify: Spotify) -> TrackOut:
    """Accepts a local track ID or a Spotify track ID."""
    return get_track_by_any_id(db, spotify, track_id)


@router.get("/albums/{album_id}")
def read_album(album_id: str, user: CurrentUser, db: Db, spotify: Spotify) -> AlbumDetail:
    album, items = spotify.album(album_id)
    return AlbumDetail(**_album(album).model_dump(), tracks=upsert_tracks(db, items, album))


@router.get("/artists/{artist_id}")
def read_artist(artist_id: str, user: CurrentUser, db: Db, spotify: Spotify) -> ArtistDetail:
    artist = spotify.artist(artist_id)
    items = spotify.artist_tracks(artist)
    albums = [_album(album) for album in spotify.artist_albums(artist_id)]
    return ArtistDetail(
        **_artist(artist).model_dump(), tracks=upsert_tracks(db, items), albums=albums
    )


@router.get("/spotify/playlists")
def read_spotify_playlists(user: CurrentUser, spotify: Spotify) -> list[SpotifyPlaylistOut]:
    """Playlists of the linked Spotify account, offered for import."""
    return [_playlist(playlist) for playlist in spotify.user_playlists(user.id)]
