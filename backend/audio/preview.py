"""The last resort of the chain: Deezer's public 30 second excerpts.

They are offered as plain MP3 files without a login. A track that plays this way is marked as a
preview everywhere, see `Track.is_preview`.
"""

import asyncio
from collections.abc import AsyncIterator
from urllib.parse import urlparse

import httpx

from backend.audio.base import ResolvedAudio
from backend.audio.gate import MAX_DEVIATION_MS
from backend.errors import DownloadFailed, NotFound, ResolveFailed
from backend.metadata.base import TrackMeta
from backend.metadata.deezer import DeezerProvider
from backend.services.resolver import channel_matches_artist

PREVIEW = "deezer_preview"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=15)


class DeezerPreviewSource:
    name = PREVIEW

    def __init__(self, deezer: DeezerProvider) -> None:
        self._deezer = deezer

    def _find(self, meta: TrackMeta) -> str:
        """The Deezer ID of a track from any catalogue."""
        if meta.source == self._deezer.name:
            return meta.source_id
        if meta.isrc:
            try:
                return self._deezer.get_track(f"isrc:{meta.isrc}").source_id
            except NotFound:
                pass
        for hit in self._deezer.search(f"{meta.artist} {meta.title}", "track", 5):
            same_length = abs(hit.duration_ms - meta.duration_ms) <= MAX_DEVIATION_MS
            if same_length and channel_matches_artist(hit.artist, meta.artist):
                return hit.source_id
        raise NotFound("Bei Deezer wurde dazu nichts gefunden.")

    async def resolve(self, meta: TrackMeta) -> ResolvedAudio:
        try:
            track_id = await asyncio.to_thread(self._find, meta)
        except NotFound as error:
            raise ResolveFailed("Bei Deezer gibt es dazu keine Vorschau.") from error
        return ResolvedAudio(source=self.name, source_id=track_id)

    async def stream(
        self, resolved: ResolvedAudio, statuses: list[int] | None = None
    ) -> AsyncIterator[bytes]:
        try:
            url = await asyncio.to_thread(self._deezer.get_preview_url, resolved.source_id)
        except NotFound:
            url = None
        if not url:
            raise ResolveFailed("Bei Deezer gibt es dazu keine Vorschau.")
        if not (urlparse(url).hostname or "").endswith(".dzcdn.net"):
            raise DownloadFailed("Deezer hat eine unerwartete Antwort geliefert.")
        try:
            async with _client() as client, client.stream("GET", url) as response:
                if statuses is not None:
                    statuses.append(response.status_code)
                if response.status_code != 200:
                    raise DownloadFailed(
                        f"Der Abruf der Deezer-Vorschau endete mit HTTP {response.status_code}.",
                        outage=response.status_code >= 500,
                    )
                async for chunk in response.aiter_bytes():
                    yield chunk
        except httpx.HTTPError as error:
            raise DownloadFailed(
                f"Die Deezer-Vorschau ist nicht erreichbar: {error or type(error).__name__}",
                outage=True,
            ) from error
