"""Deezer's public catalogue API. Needs neither a key nor an account."""

from typing import Any
from urllib.parse import urlparse

import httpx

from backend.errors import NotFound, UpstreamError
from backend.metadata.base import (
    AlbumMeta,
    ArtistMeta,
    PlaylistMeta,
    SearchHit,
    TrackMeta,
)
from backend.metadata.http import JsonApi, RateLimitedError

API_URL = "https://api.deezer.com"
PAGE_SIZE = 100
MAX_ALBUMS = 100

# Error codes of the `error` object, which arrives with HTTP status 200.
_QUOTA, _BUSY, _NOT_FOUND = 4, 700, 800
_PRIVATE = {200, 300}


class _DeezerApi(JsonApi):
    def check(self, payload: Any) -> None:
        error = payload.get("error") if isinstance(payload, dict) else None
        if not error:
            return
        code = error.get("code")
        if code in (_QUOTA, _BUSY):
            raise RateLimitedError
        if code == _NOT_FOUND:
            raise NotFound("Bei Deezer wurde dazu nichts gefunden.")
        if code in _PRIVATE:
            raise NotFound("Dieser Eintrag ist bei Deezer nicht öffentlich.")
        raise UpstreamError(f"Deezer meldet: {error.get('message') or 'unbekannter Fehler'}")


class DeezerProvider:
    name = "deezer"
    has_isrc = True

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self.api = _DeezerApi("Deezer", requests_per_second=10, transport=transport)

    def _pages(self, path: str, limit: int, **params: Any) -> list[dict[str, Any]]:
        """Collect up to `limit` entries by following the `next` links."""
        page = self.api.get(f"{API_URL}{path}", limit=min(limit, PAGE_SIZE), **params)
        items = list(page.get("data") or [])
        while page.get("next") and len(items) < limit:
            if urlparse(page["next"]).hostname != urlparse(API_URL).hostname:
                raise UpstreamError("Deezer hat eine unerwartete Antwort geliefert.")
            page = self.api.get(page["next"])
            if not page.get("data"):
                break
            items.extend(page["data"])
        return items[:limit]

    def _contents(self, path: str, embedded: dict[str, Any], total: int) -> list[dict[str, Any]]:
        """Tracks of a container. The embedded list can be cut off for long ones."""
        items = embedded.get("data") or []
        return items if len(items) >= total else self._pages(f"{path}/tracks", max(total, 1))

    def _track(self, item: dict[str, Any], album: dict[str, Any] | None = None) -> TrackMeta:
        album = album or item.get("album") or {}
        names = [person["name"] for person in item.get("contributors") or []]
        return TrackMeta(
            source=self.name,
            source_id=str(item["id"]),
            title=item["title"],
            artist=", ".join(dict.fromkeys(names)) or item["artist"]["name"],
            album=album.get("title") or "",
            duration_ms=int(item["duration"]) * 1000,
            cover_url=album.get("cover_big") or album.get("cover") or None,
            isrc=item.get("isrc") or None,
        )

    def _tracks(
        self, items: list[dict[str, Any]], album: dict[str, Any] | None = None
    ) -> list[TrackMeta]:
        return [self._track(item, album) for item in items if item.get("type") == "track"]

    def _album(
        self, item: dict[str, Any], artist: dict[str, Any] | None = None, tracks: Any = ()
    ) -> AlbumMeta:
        artist = item.get("artist") or artist or {}
        return AlbumMeta(
            source=self.name,
            source_id=str(item["id"]),
            name=item["title"],
            artist=artist.get("name") or "",
            artist_id=str(artist["id"]) if artist.get("id") else None,
            cover_url=item.get("cover_big") or item.get("cover") or None,
            release_date=item.get("release_date") or "",
            total_tracks=item.get("nb_tracks") or 0,
            tracks=list(tracks),
        )

    def _artist(self, item: dict[str, Any], tracks: Any = (), albums: Any = ()) -> ArtistMeta:
        return ArtistMeta(
            source=self.name,
            source_id=str(item["id"]),
            name=item["name"],
            image_url=item.get("picture_big") or item.get("picture") or None,
            tracks=list(tracks),
            albums=list(albums),
        )

    def _playlist(self, item: dict[str, Any], tracks: Any = ()) -> PlaylistMeta:
        owner = item.get("creator") or item.get("user") or {}
        return PlaylistMeta(
            source=self.name,
            source_id=str(item["id"]),
            name=item["title"],
            owner=owner.get("name") or "",
            description=item.get("description") or "",
            cover_url=item.get("picture_big") or item.get("picture") or None,
            total_tracks=item.get("nb_tracks"),
            tracks=list(tracks),
        )

    def search(self, query: str, kind: str, limit: int) -> list[SearchHit]:
        path = "/search" if kind == "track" else f"/search/{kind}"
        items = self._pages(path, limit, q=query)
        match kind:
            case "track":
                return self._tracks(items)
            case "album":
                return [self._album(item) for item in items]
            case "artist":
                return [self._artist(item) for item in items]
            case _:
                return [self._playlist(item) for item in items]

    def get_track(self, track_id: str) -> TrackMeta:
        return self._track(self.api.get(f"{API_URL}/track/{track_id}"))

    def get_preview_url(self, track_id: str) -> str | None:
        """Address of the public 30 second excerpt. It expires, so it is never stored."""
        return self.api.get(f"{API_URL}/track/{track_id}").get("preview") or None

    def get_album(self, album_id: str) -> AlbumMeta:
        path = f"/album/{album_id}"
        album = self.api.get(f"{API_URL}{path}")
        items = self._contents(path, album.get("tracks") or {}, album.get("nb_tracks") or 0)
        return self._album(album, tracks=self._tracks(items, album))

    def get_artist(self, artist_id: str) -> ArtistMeta:
        path = f"/artist/{artist_id}"
        artist = self.api.get(f"{API_URL}{path}")
        top = self._pages(f"{path}/top", 20)
        albums = self._pages(f"{path}/albums", MAX_ALBUMS)
        return self._artist(artist, self._tracks(top), [self._album(a, artist) for a in albums])

    def get_playlist(self, playlist_id: str, user_id: str) -> PlaylistMeta:
        path = f"/playlist/{playlist_id}"
        playlist = self.api.get(f"{API_URL}{path}")
        total = playlist.get("nb_tracks") or 0
        items = self._contents(path, playlist.get("tracks") or {}, total)
        return self._playlist(playlist, self._tracks(items))
