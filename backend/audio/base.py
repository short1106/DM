"""Interface of audio sources."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from backend.metadata.base import TrackMeta


@dataclass(frozen=True)
class ResolvedAudio:
    source: str
    source_id: str
    # What the source says about the recording. Empty for IDs that were stored earlier.
    uploader: str = ""
    title: str = ""
    duration_ms: int | None = None
    score: float | None = None

    @property
    def key(self) -> str:
        """Identifies the recording in the cache, across all users."""
        return f"{self.source}:{self.source_id}"


class AudioSource(Protocol):
    name: str

    async def resolve(self, meta: TrackMeta, skip: frozenset[str] = frozenset()) -> ResolvedAudio:
        """Find the best recording not in `skip` or raise ResolveFailed."""
        ...

    def stream(self, resolved: ResolvedAudio) -> AsyncIterator[bytes]:
        """Yield the original audio file. Cancelling the consumer stops the download."""
        ...
