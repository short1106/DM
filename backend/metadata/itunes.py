"""Apple's iTunes Search API. No key needed, but no ISRCs, artist pictures or playlists."""

from typing import Any

import httpx

from backend.errors import NotFound
from backend.metadata.base import (
    AlbumMeta,
    ArtistMeta,
    PlaylistMeta,
    SearchHit,
    TrackMeta,
)
from backend.metadata.http import JsonApi

API_URL = "https://itunes.apple.com"
COUNTRY = "DE"
_ENTITIES = {"track": "song", "album": "album", "artist": "musicArtist"}


class ITunesProvider:
    name = "itunes"
    has_isrc = False

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self.api = JsonApi("iTunes", requests_per_second=2, transport=transport)

    @staticmethod
    def _cover(item: dict[str, Any]) -> str | None:
        """Artwork URLs contain the size, any other size is rendered on request."""
        url = item.get("artworkUrl100")
        return url.replace("100x100bb", "600x600bb") if url else None

    def _tracks(self, items: list[dict[str, Any]]) -> list[TrackMeta]:
        return [
            TrackMeta(
                source=self.name,
                source_id=str(item["trackId"]),
                title=item["trackName"],
                artist=item["artistName"],
                album=item.get("collectionName") or "",
                duration_ms=item["trackTimeMillis"],
                cover_url=self._cover(item),
            )
            for item in items
            # Entries without a length cannot be matched, music videos are not songs.
            if item.get("kind") == "song" and item.get("trackTimeMillis")
        ]

    def _album(self, item: dict[str, Any], tracks: Any = ()) -> AlbumMeta:
        return AlbumMeta(
            source=self.name,
            source_id=str(item["collectionId"]),
            name=item["collectionName"],
            artist=item["artistName"],
            artist_id=str(item["artistId"]) if item.get("artistId") else None,
            cover_url=self._cover(item),
            release_date=(item.get("releaseDate") or "")[:10],
            total_tracks=item.get("trackCount") or 0,
            tracks=list(tracks),
        )

    def _albums(self, items: list[dict[str, Any]]) -> list[AlbumMeta]:
        return [self._album(i) for i in items if i.get("wrapperType") == "collection"]

    def _artist(self, item: dict[str, Any], tracks: Any = (), albums: Any = ()) -> ArtistMeta:
        return ArtistMeta(
            source=self.name,
            source_id=str(item["artistId"]),
            name=item["artistName"],
            image_url=None,
            tracks=list(tracks),
            albums=list(albums),
        )

    def _lookup(self, item_id: str, **params: Any) -> list[dict[str, Any]]:
        results = self.api.get(f"{API_URL}/lookup", id=item_id, country=COUNTRY, **params)[
            "results"
        ]
        if not results:
            raise NotFound("Bei iTunes wurde dazu nichts gefunden.")
        return results

    def search(self, query: str, kind: str, limit: int) -> list[SearchHit]:
        entity = _ENTITIES.get(kind)
        if entity is None:
            return []
        items = self.api.get(
            f"{API_URL}/search",
            term=query,
            country=COUNTRY,
            media="music",
            entity=entity,
            limit=limit,
        )["results"]
        match kind:
            case "track":
                return self._tracks(items)
            case "album":
                return self._albums(items)
            case _:
                return [self._artist(i) for i in items if i.get("wrapperType") == "artist"]

    def get_track(self, track_id: str) -> TrackMeta:
        tracks = self._tracks(self._lookup(track_id))
        if not tracks:
            raise NotFound("Bei iTunes wurde dazu nichts gefunden.")
        return tracks[0]

    def get_album(self, album_id: str) -> AlbumMeta:
        items = self._lookup(album_id, entity="song", limit=200)
        if items[0].get("wrapperType") != "collection":
            raise NotFound("Bei iTunes wurde dazu nichts gefunden.")
        return self._album(items[0], self._tracks(items))

    def get_artist(self, artist_id: str) -> ArtistMeta:
        items = self._lookup(artist_id, entity="song", limit=20)
        if items[0].get("wrapperType") != "artist":
            raise NotFound("Bei iTunes wurde dazu nichts gefunden.")
        albums = self._lookup(artist_id, entity="album", limit=100)
        return self._artist(items[0], self._tracks(items), self._albums(albums))

    def get_playlist(self, playlist_id: str, user_id: str) -> PlaylistMeta:
        raise NotFound("iTunes bietet keine Playlists zum Import an.")
