"""Quality gate every automatically chosen recording has to pass."""

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

from backend.audio.base import ResolvedAudio
from backend.errors import DownloadFailed, ResolveFailed
from backend.metadata.base import TrackMeta
from backend.services.health import LABELS
from backend.services.resolver import channel_matches_artist

MAX_DEVIATION_MS = 5_000
MIN_BITRATE = 96_000
# For recordings that are the last resort.
MIN_LOOSE_BITRATE = 64_000
# What a recording reaches without points for its channel, see `resolver.score_video`.
EXACT_SCORE = 60


class QualityRejected(ResolveFailed):
    """The recording exists but is not good enough."""


@dataclass(frozen=True)
class AudioInfo:
    codec: str
    duration_ms: int
    bitrate: int


def check_duration(expected_ms: int, duration_ms: int | None, label: str) -> None:
    """Zero stands for a length that nobody knows, which fits everything."""
    if not expected_ms:
        return
    if duration_ms is None or abs(duration_ms - expected_ms) > MAX_DEVIATION_MS:
        raise QualityRejected(f"Die Version von {label} hat nicht die passende Länge.")


def check_listing(meta: TrackMeta, resolved: ResolvedAudio, *, allow_others: bool = False) -> None:
    """First pass, on what the source claims before anything is downloaded."""
    label = LABELS[resolved.source]
    check_duration(meta.duration_ms, resolved.duration_ms, label)
    by_artist = channel_matches_artist(resolved.uploader, meta.artist)
    # Uploads by others count if everything else fits: length, full title and named artist.
    exact = (resolved.score or 0) >= EXACT_SCORE and channel_matches_artist(
        resolved.title, meta.artist
    )
    if not by_artist and not (allow_others and exact):
        raise QualityRejected(f"Bei {label} gibt es keine passende Version vom Interpreten.")


def check_file(meta: TrackMeta, resolved: ResolvedAudio, info: AudioInfo) -> None:
    """Second pass, on the downloaded file. Catches previews and low-quality streams."""
    label = LABELS[resolved.source]
    # Without a length to go by, the file has to be as long as the source claims.
    expected = 0 if resolved.is_loose else meta.duration_ms
    check_duration(expected or resolved.duration_ms or 0, info.duration_ms, label)
    if info.bitrate < (MIN_LOOSE_BITRATE if resolved.is_loose else MIN_BITRATE):
        raise QualityRejected(
            f"Die Version von {label} hat nur {info.bitrate // 1000} kbit/s, "
            "eine passende Qualität fehlt."
        )


async def probe(file: Path) -> AudioInfo:
    process = await asyncio.create_subprocess_exec(
        *("ffprobe", "-v", "error", "-select_streams", "a:0", "-of", "json"),
        *("-show_entries", "stream=codec_name:format=duration,bit_rate", str(file)),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    output, _ = await process.communicate()
    try:
        data = json.loads(output)
        duration = float(data["format"]["duration"])
        return AudioInfo(
            codec=data["streams"][0]["codec_name"],
            duration_ms=round(duration * 1000),
            bitrate=int(data["format"]["bit_rate"]),
        )
    except (ValueError, LookupError) as error:
        raise DownloadFailed("Die geladene Datei enthält kein lesbares Audio.") from error
