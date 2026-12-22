"""Optional adapter around the Spotify Web API client."""

from typing import Any

from backend.metadata.base import (
    AlbumMeta,
    ArtistMeta,
    PlaylistMeta,
    SearchHit,
    TrackMeta,
)
from backend.services.spotify import get_spotify

COVER_SIZE = 300


def _cover(images: list[dict[str, Any]] | None) -> str | None:
    """Pick the smallest image that is still at least `COVER_SIZE` pixels wide."""
    images = images or []
    large_enough = [i for i in images if (i.get("width") or 0) >= COVER_SIZE]
    if large_enough:
        return min(large_enough, key=lambda i: i["width"])["url"]
    return images[0]["url"] if images else None


class SpotifyProvider:
    name = "spotify"
    has_isrc = True

    def _tracks(
        self, items: list[dict[str, Any]], album: dict[str, Any] | None = None
    ) -> list[TrackMeta]:
        """Tracks inside an album response carry no album object, so it can be passed in."""
        tracks = []
        for item in items:
            if not item.get("id"):
                continue
            source = album or item.get("album") or {}
            tracks.append(
                TrackMeta(
                    source=self.name,
                    source_id=item["id"],
                    title=item["name"],
                    artist=", ".join(artist["name"] for artist in item["artists"]),
                    album=source.get("name") or "",
                    duration_ms=item["duration_ms"],
                    cover_url=_cover(source.get("images")),
                    isrc=(item.get("external_ids") or {}).get("isrc"),
                )
            )
        return tracks

    def _album(self, item: dict[str, Any], tracks: Any = ()) -> AlbumMeta:
        artists = item.get("artists") or []
        return AlbumMeta(
            source=self.name,
            source_id=item["id"],
            name=item["name"],
            artist=", ".join(artist["name"] for artist in artists),
            artist_id=artists[0]["id"] if artists else None,
            cover_url=_cover(item.get("images")),
            release_date=item.get("release_date") or "",
            total_tracks=item.get("total_tracks") or 0,
            tracks=list(tracks),
        )

    def _artist(self, item: dict[str, Any], tracks: Any = (), albums: Any = ()) -> ArtistMeta:
        return ArtistMeta(
            source=self.name,
            source_id=item["id"],
            name=item["name"],
            image_url=_cover(item.get("images")),
            tracks=list(tracks),
            albums=list(albums),
        )

    def _playlist(self, item: dict[str, Any], tracks: Any = ()) -> PlaylistMeta:
        contents = item.get("items") or item.get("tracks") or {}
        return PlaylistMeta(
            source=self.name,
            source_id=item["id"],
            name=item["name"],
            owner=(item.get("owner") or {}).get("display_name") or "",
            description=item.get("description") or "",
            cover_url=_cover(item.get("images")),
            total_tracks=contents.get("total"),
            tracks=list(tracks),
        )

    def search(self, query: str, kind: str, limit: int) -> list[SearchHit]:
        items = get_spotify().search(query, kind, limit)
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
        return self._tracks([get_spotify().track(track_id)])[0]

    def get_album(self, album_id: str) -> AlbumMeta:
        album, items = get_spotify().album(album_id)
        return self._album(album, self._tracks(items, album))

    def get_artist(self, artist_id: str) -> ArtistMeta:
        client = get_spotify()
        artist = client.artist(artist_id)
        tracks = self._tracks(client.artist_tracks(artist))
        albums = [self._album(album) for album in client.artist_albums(artist_id)]
        return self._artist(artist, tracks, albums)

    def get_playlist(self, playlist_id: str, user_id: str) -> PlaylistMeta:
        playlist, items = get_spotify().playlist(playlist_id, user_id)
        return self._playlist(playlist, self._tracks(items))

    def user_playlists(self, user_id: str) -> list[PlaylistMeta]:
        return [self._playlist(item) for item in get_spotify().user_playlists(user_id)]
