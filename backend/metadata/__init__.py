"""Metadata catalogues and the logic that picks one."""

import logging
import re
from functools import lru_cache

from backend.config import get_config
from backend.errors import AppError, Invalid
from backend.metadata.base import (
    AlbumMeta,
    ArtistMeta,
    MetadataProvider,
    PlaylistMeta,
    SearchHit,
    TrackMeta,
    make_ref,
    split_ref,
)
from backend.metadata.deezer import DeezerProvider
from backend.metadata.itunes import ITunesProvider
from backend.metadata.spotify import SpotifyProvider
from backend.services.health import SourceHealth, get_health

log = logging.getLogger(__name__)

PROVIDERS: dict[str, type] = {
    provider.name: provider for provider in (DeezerProvider, ITunesProvider, SpotifyProvider)
}

_LINK = re.compile(r"(deezer|spotify)(?:\.com/(?:[\w-]+/)*|:)playlist[/:](\w+)", re.IGNORECASE)


def parse_playlist_ref(reference: str) -> tuple[str, str]:
    """Accept links, `spotify:playlist:` URIs, prefixed IDs and bare IDs.

    Bare IDs are told apart by their shape: Deezer uses numbers, Spotify 22 characters.
    """
    text = reference.strip()
    if link := _LINK.search(text):
        source, playlist_id = link[1].lower(), link[2]
    else:
        source, _, playlist_id = text.rpartition(":")
        source = source or ("deezer" if text.isdecimal() else "spotify")
    pattern = {"deezer": r"[0-9]{1,20}", "spotify": r"[A-Za-z0-9]{22}"}.get(source)
    if pattern is None or not re.fullmatch(pattern, playlist_id):
        raise Invalid(
            "Das ist kein gültiger Link und keine ID einer Deezer- oder Spotify-Playlist."
        )
    return source, playlist_id


class Catalog:
    """Answers searches from the first catalogue that has results.

    Lookups by ID go to the catalogue the ID came from, because IDs mean nothing elsewhere.
    """

    def __init__(self, primary: str, fallbacks: list[str], health: SourceHealth) -> None:
        for name in (primary, *fallbacks):
            if name not in PROVIDERS:
                raise ValueError(f"Unknown metadata provider: {name}")
        self.primary = primary
        self._order = list(dict.fromkeys((primary, *fallbacks)))
        self._health = health
        self._providers: dict[str, MetadataProvider] = {
            name: provider() for name, provider in PROVIDERS.items()
        }

    def provider(self, name: str) -> MetadataProvider:
        return self._providers[name]

    def _tracked[T](self, name: str, operation) -> T:
        try:
            result = operation(self._providers[name])
        except AppError as error:
            if error.outage:
                self._health.record_failure(name, error.message)
            raise
        self._health.record_success(name)
        return result

    def search(self, query: str, kind: str, limit: int) -> list[SearchHit]:
        # Degraded sources go last instead of being dropped, they may be the only ones left.
        order = sorted(self._order, key=self._health.is_degraded)
        first_error: AppError | None = None
        answered = False
        for name in order:
            try:
                hits = self._tracked(name, lambda p: p.search(query, kind, limit))
            except AppError as error:
                log.warning("Search at %s failed: %s", name, error.message)
                first_error = first_error or error
                continue
            if hits:
                return hits
            answered = True
        if first_error and not answered:
            raise first_error
        return []

    def _lookup(self, ref: str) -> tuple[str, str]:
        return split_ref(ref, self.primary, frozenset(PROVIDERS))

    def track(self, ref: str) -> TrackMeta:
        name, track_id = self._lookup(ref)
        return self._tracked(name, lambda p: p.get_track(track_id))

    def track_by_isrc(self, isrc: str) -> TrackMeta | None:
        """Only Deezer can look recordings up by their code, None means that it does not help."""
        if "deezer" not in self._order:
            return None
        try:
            return self._tracked("deezer", lambda p: p.get_track(f"isrc:{isrc}"))
        except AppError:
            return None

    def album(self, ref: str) -> AlbumMeta:
        name, album_id = self._lookup(ref)
        return self._tracked(name, lambda p: p.get_album(album_id))

    def artist(self, ref: str) -> ArtistMeta:
        name, artist_id = self._lookup(ref)
        return self._tracked(name, lambda p: p.get_artist(artist_id))

    def playlist(self, reference: str, user_id: str) -> PlaylistMeta:
        name, playlist_id = parse_playlist_ref(reference)
        return self._tracked(name, lambda p: p.get_playlist(playlist_id, user_id))


@lru_cache
def get_catalog() -> Catalog:
    config = get_config()
    return Catalog(config.metadata_provider, config.metadata_fallback_list, get_health())


__all__ = [
    "AlbumMeta",
    "ArtistMeta",
    "Catalog",
    "MetadataProvider",
    "PlaylistMeta",
    "TrackMeta",
    "get_catalog",
    "make_ref",
]
