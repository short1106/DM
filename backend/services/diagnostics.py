"""Checks every audio source against the live services, with one fixed track."""

import asyncio
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx
from yt_dlp.utils import DownloadError

from backend.audio.preview import PREVIEW, DeezerPreviewSource
from backend.audio.sources import SOURCES
from backend.config import get_config
from backend.cookies.keeper import get_keeper
from backend.errors import AppError, BotCheck
from backend.metadata import Catalog
from backend.metadata.base import TrackMeta
from backend.services import youtube
from backend.services.health import LABELS, SourceHealth
from backend.services.youtube import NetworkSettings

SAMPLE_BYTES = 256 * 1024
# Long enough for renewing the sign-in and a second attempt.
STAGE_SECONDS = 150
FORMAT = "bestaudio[acodec=opus]/bestaudio/best"

REFERENCE_VIDEO = "dQw4w9WgXcQ"
REFERENCE_SOUND = "300585048"
REFERENCE = TrackMeta(
    source="itunes",
    source_id="",
    title="Never Gonna Give You Up",
    artist="Rick Astley",
    album="Whenever You Need Somebody",
    duration_ms=213_000,
)
# Most well-known recordings are protected at SoundCloud, this one is not.
SOUND_REFERENCE = TrackMeta(
    source="itunes",
    source_id="",
    title="Sky High",
    artist="Elektronomia",
    album="Sky High",
    duration_ms=236_000,
)


@dataclass
class Stage:
    name: str
    label: str
    status: str = "failed"
    reason: str | None = None
    problem: str | None = None
    error: str | None = None
    http_status: int | None = None
    duration_ms: int = 0
    bytes_loaded: int = 0
    recording: str | None = None
    # Filled while the stage runs, so that a timeout still tells how far it got.
    statuses: list[int] = field(default_factory=list)


@dataclass
class Diagnosis:
    track: str
    po_token_service: str | None
    po_token_error: str | None
    stages: list[Stage]


def signed_out(network: NetworkSettings) -> str | None:
    """Why the browser profile needs a person, unless a cookie file takes its place."""
    keeper = get_keeper(network.cookies_browser)
    return keeper.problem if keeper and not network.cookies_path else None


async def _po_token_service() -> str | None:
    try:
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            answer = await client.get(f"{get_config().youtube_pot_url}/ping")
            return str(answer.json()["version"])
    except (httpx.HTTPError, ValueError, LookupError, TypeError):
        return None


async def _media(
    stage: Stage, meta: TrackMeta, reference: str, url: Callable[[], str], network: NetworkSettings
) -> None:
    """Search first, then load the reference recording. Both have to work."""
    if stage.name == "soundcloud":
        # As in regular downloads, the cookies are for YouTube only.
        network = NetworkSettings(proxy=network.proxy)
    cancelled = threading.Event()
    try:
        await SOURCES[stage.name](network, FORMAT).resolve(meta)
        stage.recording = reference
        stage.bytes_loaded = await asyncio.to_thread(
            youtube.sample,
            *(url, FORMAT, network, stage.label, SAMPLE_BYTES, stage.statuses, cancelled),
        )
    finally:
        cancelled.set()


async def _preview(stage: Stage, catalog: Catalog) -> None:
    source = DeezerPreviewSource(catalog.provider("deezer"))
    resolved = await source.resolve(REFERENCE)
    stage.recording = resolved.source_id
    async for chunk in source.stream(resolved, stage.statuses):
        stage.bytes_loaded += len(chunk)


async def _run(stage: Stage, check: Callable[[Stage], Awaitable[None]]) -> Stage:
    started = time.monotonic()
    try:
        await asyncio.wait_for(check(stage), STAGE_SECONDS)
        if stage.bytes_loaded >= SAMPLE_BYTES:
            stage.status = "ok"
        else:
            stage.reason = (
                f"Es kamen nur {stage.bytes_loaded} von mindestens {SAMPLE_BYTES} Bytes an."
            )
    except TimeoutError:
        last = f"HTTP {stage.statuses[-1]}" if stage.statuses else "keine"
        stage.reason = (
            f"{stage.label} hat die Prüfung nach {STAGE_SECONDS} Sekunden nicht beendet, "
            f"letzte Antwort: {last}."
        )
    except AppError as error:
        stage.reason = error.message
        if isinstance(error, BotCheck):
            stage.problem = error.code
        if isinstance(error.__cause__, DownloadError):
            stage.error = youtube.clean_message(error.__cause__)
    stage.http_status = stage.statuses[-1] if stage.statuses else None
    stage.duration_ms = round((time.monotonic() - started) * 1000)
    return stage


async def diagnose(catalog: Catalog, network: NetworkSettings, health: SourceHealth) -> Diagnosis:
    """Run all stages one after another. Pauses are ignored, the point is to see for real."""

    def media(meta: TrackMeta, reference: str, url: Callable[[str], str]):
        return lambda stage: _media(stage, meta, reference, lambda: url(reference), network)

    checks = {
        "youtube": media(REFERENCE, REFERENCE_VIDEO, youtube.watch_url),
        "soundcloud": media(SOUND_REFERENCE, REFERENCE_SOUND, youtube.sound_url),
        PREVIEW: lambda stage: _preview(stage, catalog),
    }
    youtube.token_service.reset()
    stages = []
    for name, check in checks.items():
        stage = await _run(Stage(name, LABELS[name]), check)
        if name == "youtube" and not stage.problem and (reason := signed_out(network)):
            # Playback may still work without a sign-in, but it hangs by a thread.
            stage.problem = "cookies_expired"
            stage.reason = f"{stage.reason or ''} {reason}".strip()
        if stage.status == "ok":
            health.record_success(name)
        elif stage.problem:
            health.record_failure(name, stage.reason, stage.problem)
        stages.append(stage)
    return Diagnosis(
        f"{REFERENCE.artist} - {REFERENCE.title}",
        await _po_token_service(),
        youtube.token_service.error,
        stages,
    )
