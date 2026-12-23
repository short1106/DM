"""The audio sources, both read through yt-dlp."""

import asyncio
import tempfile
import threading
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from backend.audio.base import AudioSource, ResolvedAudio
from backend.audio.gate import QualityRejected, check_listing
from backend.errors import ResolveFailed
from backend.metadata.base import TrackMeta
from backend.services import resolver, youtube
from backend.services.health import LABELS
from backend.services.youtube import NetworkSettings

CHUNK_SIZE = 256 * 1024

# Downloads block a thread for a long time and must not starve the shared default pool.
_threads = ThreadPoolExecutor(32, thread_name_prefix="yt-dlp")


class _YtDlpSource:
    name: str
    _find: Callable[[TrackMeta, NetworkSettings], list[resolver.Candidate]]
    _search: Callable[[str, int, NetworkSettings], list[youtube.Video]]
    _fetch: Callable[..., Path]

    def __init__(self, network: NetworkSettings, format_selector: str) -> None:
        self._network = network
        self._selector = format_selector
        self._candidates: list[resolver.Candidate] | None = None
        self._loose: list[resolver.Candidate] | None = None

    def _resolved(self, candidate: resolver.Candidate) -> ResolvedAudio:
        video = candidate.video
        return ResolvedAudio(
            source=self.name,
            source_id=video.id,
            uploader=video.channel,
            title=video.title,
            duration_ms=round(video.duration_s * 1000) if video.duration_s else None,
            score=candidate.score,
        )

    async def _resolve_loosely(self, meta: TrackMeta, skip: frozenset[str]) -> ResolvedAudio:
        if self._loose is None:

            def search(query: str) -> list[youtube.Video]:
                return type(self)._search(query, resolver.WIDE_COUNT, self._network)

            loop = asyncio.get_running_loop()
            self._loose = await loop.run_in_executor(
                _threads, lambda: resolver.find_loose(meta, search, self._candidates or [])
            )
        for candidate in self._loose:
            if candidate.video.id not in skip:
                return self._resolved(candidate)
        raise ResolveFailed(f"Auf {LABELS[self.name]} wurde keine passende Version gefunden.")

    async def resolve(
        self, meta: TrackMeta, skip: frozenset[str] = frozenset(), *, loose: bool = False
    ) -> ResolvedAudio:
        """Return the best candidate that reaches the score and passes the quality gate."""
        if loose:
            return await self._resolve_loosely(meta, skip)
        if self._candidates is None:
            loop = asyncio.get_running_loop()
            self._candidates = await loop.run_in_executor(
                _threads, lambda: type(self)._find(meta, self._network)
            )
        accepted = [
            candidate
            for candidate in self._candidates
            if resolver.best_match([candidate]) and candidate.video.id not in skip
        ]
        rejection: QualityRejected | None = None
        # What the artist published comes first, exact uploads by others second.
        for candidate, allow_others in [(c, others) for others in (False, True) for c in accepted]:
            resolved = self._resolved(candidate)
            try:
                check_listing(meta, resolved, allow_others=allow_others)
                return resolved
            except QualityRejected as error:
                rejection = rejection or error
        raise rejection or ResolveFailed(
            f"Auf {LABELS[self.name]} wurde keine passende Version gefunden."
        )

    async def stream(self, resolved: ResolvedAudio) -> AsyncIterator[bytes]:
        loop = asyncio.get_running_loop()
        cancelled = threading.Event()
        with tempfile.TemporaryDirectory(prefix="dulidan-") as directory:
            download = loop.run_in_executor(
                _threads,
                lambda: type(self)._fetch(
                    resolved.source_id,
                    self._selector,
                    Path(directory) / "download",
                    self._network,
                    cancelled,
                ),
            )
            try:
                # Unlike awaiting it directly, waiting does not cancel the thread's future.
                await asyncio.wait([download])
            except asyncio.CancelledError:
                # The thread still uses the directory and its slot until it noticed.
                cancelled.set()
                await asyncio.wait([download])
                # Marks the outcome as seen, which no longer matters to anyone.
                download.exception()
                raise
            file = download.result()
            with file.open("rb") as source:
                while chunk := await asyncio.to_thread(source.read, CHUNK_SIZE):
                    yield chunk


class YouTubeSource(_YtDlpSource):
    name = "youtube"
    _find = staticmethod(lambda meta, network: resolver.find_candidates(meta, network))
    _search = staticmethod(lambda *args: resolver.search_videos(*args))
    _fetch = staticmethod(lambda *args: youtube.download_audio(*args))


class SoundCloudSource(_YtDlpSource):
    name = "soundcloud"
    _find = staticmethod(lambda meta, network: resolver.find_sounds(meta, network))
    _search = staticmethod(lambda *args: resolver.search_sounds(*args))
    _fetch = staticmethod(lambda *args: youtube.download_sound(*args))


SOURCES: dict[str, Callable[[NetworkSettings, str], AudioSource]] = {
    source.name: source for source in (YouTubeSource, SoundCloudSource)
}
