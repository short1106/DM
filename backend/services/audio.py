"""Turns a track into a playable file: resolve, download, convert, cache, prefetch."""

import asyncio
import logging
import os
import re
import shutil
import threading
import time
import uuid
from contextlib import aclosing
from dataclasses import dataclass
from pathlib import Path
from weakref import WeakValueDictionary

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.audio.base import AudioSource, ResolvedAudio
from backend.audio.gate import check_file, probe
from backend.audio.preview import PREVIEW, DeezerPreviewSource
from backend.audio.slots import DownloadJob, DownloadSlots
from backend.audio.sources import SOURCES
from backend.config import Config, get_config, split_names
from backend.db import session_scope
from backend.errors import AppError, BotCheck, DownloadFailed, ResolveFailed, Unavailable
from backend.metadata import Catalog, TrackMeta, get_catalog, make_ref
from backend.models import Download, QueueItem, Track, User
from backend.services import resolver, youtube
from backend.services.health import LABELS, SourceHealth, get_health
from backend.services.library import (
    get_track,
    read_network_settings,
    read_settings,
    upsert_tracks,
)
from backend.services.youtube import NetworkSettings

log = logging.getLogger(__name__)

FFMPEG_TIMEOUT = 900
# How long a preview is used before the sources with the full track are asked again.
PREVIEW_SECONDS = 600


type JobKey = tuple[int, str]


class SourceDegraded(Unavailable):
    """The source is known to be down and was not asked."""


@dataclass(frozen=True)
class SourceOptions:
    chain: tuple[str, ...]
    network: NetworkSettings


def source_options(db: Session, settings: dict[str, str]) -> SourceOptions:
    network = read_network_settings(db)
    return SourceOptions(
        chain=tuple(split_names(settings["audio_chain"])),
        network=NetworkSettings(**network),
    )


@dataclass(frozen=True)
class AudioFormat:
    name: str
    filename: str
    media_type: str
    # YouTube already offers both codecs. Preferring the native one avoids a lossy re-encode.
    selector: str
    codec: str
    encoder: tuple[str, ...]
    muxer: tuple[str, ...]


OPUS = AudioFormat(
    name="opus",
    filename="audio.webm",
    media_type="audio/webm",
    selector="bestaudio[acodec=opus]/bestaudio/best",
    codec="opus",
    encoder=("libopus", "-b:a", "160k"),
    muxer=("-f", "webm", "-cues_to_front", "1"),
)
AAC = AudioFormat(
    name="aac",
    filename="audio.m4a",
    media_type="audio/mp4",
    selector="bestaudio[acodec^=mp4a]/bestaudio/best",
    codec="aac",
    encoder=("aac", "-b:a", "192k"),
    # Fragmented MP4 with a leading segment index, which is what makes it seekable.
    muxer=(
        *("-f", "mp4", "-frag_duration", "5000000"),
        *("-movflags", "+empty_moov+delay_moov+default_base_moof+global_sidx"),
    ),
)
FORMATS = {OPUS.name: OPUS, AAC.name: AAC}

_WEBKIT_ONLY = re.compile(r"iPhone|iPad|iPod|CriOS|FxiOS|EdgiOS")
_OTHER_ENGINES = re.compile(r"Chrome|Chromium|Firefox|Android")


def choose_format(user_agent: str, preference: str) -> AudioFormat:
    if preference in FORMATS:
        return FORMATS[preference]
    if _WEBKIT_ONLY.search(user_agent):
        return AAC
    if "Safari" in user_agent and not _OTHER_ENGINES.search(user_agent):
        return AAC
    return OPUS


async def _convert(source: Path, target: Path, audio_format: AudioFormat, codec: str) -> None:
    encoder = ("copy",) if codec == audio_format.codec else audio_format.encoder
    process = await asyncio.create_subprocess_exec(
        *("ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(source)),
        *("-map", "0:a:0", "-map_metadata", "-1", "-c:a", *encoder),
        *(*audio_format.muxer, str(target)),
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, errors = await asyncio.wait_for(process.communicate(), FFMPEG_TIMEOUT)
    except (asyncio.CancelledError, TimeoutError):
        process.kill()
        await process.wait()
        raise
    if process.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
        log.error("ffmpeg failed: %s", errors.decode(errors="replace")[-500:])
        raise DownloadFailed("Die Audiodatei konnte nicht umgewandelt werden.")


class AudioCache:
    """Finished files, shared by all users and bounded by total size.

    Keys have the form `{source}:{source_id}`. YouTube recordings live in a directory named by
    their plain ID, so files from before there were other sources stay valid.

    The access time is set explicitly on every use, so eviction order does not depend on mount
    options. The modification time stays put because HTTP validators are derived from it.
    """

    def __init__(self, root: Path, max_bytes: int) -> None:
        self.root = root.resolve()
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._work = self.root / ".work"
        shutil.rmtree(self._work, ignore_errors=True)
        self._work.mkdir(parents=True)

    def path_of(self, key: str, audio_format: AudioFormat) -> Path:
        return self.root / key.removeprefix("youtube:") / audio_format.filename

    def usage(self) -> tuple[int, int]:
        """Number of files and their total size."""
        with self._lock:
            sizes = [file.stat().st_size for file in self.root.glob("[!.]*/audio.*")]
        return len(sizes), sum(sizes)

    def new_workdir(self) -> Path:
        path = self._work / uuid.uuid4().hex
        path.mkdir()
        return path

    def get(self, key: str, audio_format: AudioFormat) -> Path | None:
        path = self.path_of(key, audio_format)
        with self._lock:
            try:
                os.utime(path, ns=(time.time_ns(), path.stat().st_mtime_ns))
            except FileNotFoundError:
                return None
        return path

    def put(self, key: str, audio_format: AudioFormat, file: Path) -> Path:
        path = self.path_of(key, audio_format)
        with self._lock:
            path.parent.mkdir(exist_ok=True)
            file.replace(path)
            os.utime(path)
            self._evict(keep=path)
        return path

    def _evict(self, keep: Path) -> None:
        files = [(f, f.stat()) for f in self.root.glob("[!.]*/audio.*")]
        total = sum(stat.st_size for _, stat in files)
        removed = []
        for file, stat in sorted(files, key=lambda entry: entry[1].st_atime_ns):
            if total <= self.max_bytes:
                break
            if file == keep:
                continue
            file.unlink()
            total -= stat.st_size
            removed.append(str(file))
            if not any(file.parent.iterdir()):
                file.parent.rmdir()
        if removed:
            with session_scope() as db:
                db.execute(
                    update(Track).where(Track.cached_path.in_(removed)).values(cached_path=None)
                )


class AudioService:
    """Prepares tracks for playback. Lives on the event loop of the server."""

    def __init__(self, config: Config, catalog: Catalog, health: SourceHealth) -> None:
        self.cache = AudioCache(config.cache_dir, config.cache_max_bytes)
        self.slots = DownloadSlots(config.max_concurrent_downloads)
        self._catalog = catalog
        self._health = health
        self._jobs: dict[JobKey, tuple[DownloadJob, asyncio.Task[Path]]] = {}
        self._playing: dict[str, JobKey] = {}
        self._prefetch: dict[str, tuple[tuple, asyncio.Task[None]]] = {}
        # What plays instead of the full track, and since when.
        self._previews: dict[int, tuple[float, ResolvedAudio]] = {}
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    def close(self) -> None:
        for _, task in (*self._prefetch.values(), *self._jobs.values()):
            task.cancel()

    # --- Matching by hand ---------------------------------------------------------------------

    def candidates(self, track_id: int, network: NetworkSettings) -> list[resolver.Candidate]:
        return resolver.find_candidates(self._load(track_id), network)

    async def override(self, track_id: int, video_id: str) -> Track:
        youtube.check_video_id(video_id)

        def store() -> Track:
            with session_scope() as db:
                track = get_track(db, track_id)
                track.youtube_id = track.audio_source_id = video_id
                track.audio_source = "youtube"
                track.resolve_state = "manual"
                track.resolve_score = None
                track.resolve_error = track.resolve_error_source = None
                track.resolve_retryable = False
                track.is_preview = False
                track.cached_path = None
            return track

        track = await asyncio.to_thread(store)
        self._previews.pop(track_id, None)
        for audio_format in FORMATS:
            self._jobs.pop((track_id, audio_format), None)
        self._stop_prefetching()
        return track

    # --- Playback -----------------------------------------------------------------------------

    async def play(
        self, user_id: str, track_id: int, audio_format: AudioFormat, options: SourceOptions
    ) -> Path:
        """Return the finished file, preparing it with priority when it is not cached."""
        if path := await asyncio.to_thread(self._cached, track_id, audio_format):
            self._listen(user_id, None)
            return path
        key = (track_id, audio_format.name)
        job, task = self._start(key, user_id, audio_format, options)
        self._listen(user_id, key)
        # Shielded: others may wait for the same job, and a finished file is worth keeping.
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.cancelled():
                raise Unavailable("Der Server wird gerade beendet.") from None
            raise

    def _listen(self, user_id: str, key: JobKey | None) -> None:
        """Move a user's priority to what they play now. Skipped tracks lose theirs."""
        previous = self._playing.pop(user_id, None)
        if previous != key and previous in self._jobs:
            self._jobs[previous][0].listeners.discard(user_id)
        if key is not None:
            self._playing[user_id] = key
            self._jobs[key][0].listeners.add(user_id)
        self.slots.wake()

    def _start(
        self, key: JobKey, user_id: str, audio_format: AudioFormat, options: SourceOptions
    ) -> tuple[DownloadJob, asyncio.Task[Path]]:
        """Start preparing a track, or join the job that already does."""
        if key in self._jobs:
            return self._jobs[key]
        job = DownloadJob(lambda: self._prepare(key[0], user_id, audio_format, options))
        task = asyncio.create_task(job.run(self.slots))
        entry = self._jobs[key] = (job, task)

        def forget(done: asyncio.Task[Path]) -> None:
            if self._jobs.get(key) is entry:
                del self._jobs[key]
            if not done.cancelled():
                # Marks the error as seen even if everyone who waited for it has left.
                done.exception()

        task.add_done_callback(forget)
        return entry

    def _load(self, track_id: int) -> Track:
        """Load a track. Listings can lack the ISRC, so fetch it when it is missing."""
        with session_scope() as db:
            track = get_track(db, track_id)
        if track.isrc or not track.source_id or not self._catalog.provider(track.source).has_isrc:
            return track
        try:
            details = self._catalog.track(make_ref(track.source, track.source_id))
        except AppError as error:
            log.warning("No ISRC for track %s: %s", track_id, error.message)
            return track
        with session_scope() as db:
            return upsert_tracks(db, [details])[0]

    def forget_previews(self) -> None:
        """Ask the sources with full tracks again, because something about them has changed."""
        self._previews.clear()

    def _cached(self, track_id: int, audio_format: AudioFormat) -> Path | None:
        with session_scope() as db:
            track = get_track(db, track_id)
        if track.is_preview:
            since, preview = self._previews.get(track_id, (None, None))
            if since is not None and time.monotonic() - since < PREVIEW_SECONDS:
                return self.cache.get(preview.key, audio_format)
            return None
        if not track.audio_source:
            return None
        resolved = ResolvedAudio(track.audio_source, track.audio_source_id)
        path = self.cache.get(resolved.key, audio_format)
        if path and (track.resolve_error or track.cached_path != str(path)):
            self._record_success(track_id, resolved, path)
        return path

    async def _prepare(
        self, track_id: int, user_id: str, audio_format: AudioFormat, options: SourceOptions
    ) -> Path:
        """Walk through the audio chain until a source delivers."""
        track = await asyncio.to_thread(self._load, track_id)
        # A final failure stands, unless the preview has not been tried yet.
        previewable = PREVIEW in options.chain and track.resolve_error_source != PREVIEW
        if track.resolve_state == "failed" and not track.resolve_retryable and not previewable:
            raise ResolveFailed(track.resolve_error or "Keine passende Version gefunden.")
        meta = TrackMeta(
            source=track.source,
            source_id=track.source_id or "",
            title=track.title,
            artist=track.artist,
            album=track.album,
            duration_ms=track.duration_ms,
            isrc=track.isrc,
        )
        stored = (
            ResolvedAudio(track.audio_source, track.audio_source_id, score=track.resolve_score)
            if track.audio_source and track.audio_source != PREVIEW
            else None
        )
        # A version chosen by hand has a source but no score. It is final and skips the gate.
        manual = stored is not None and stored.score is None
        chain = [name for name in options.chain if not stored or name != stored.source]
        if stored:
            rest = [name for name in chain if name == PREVIEW] if manual else chain
            chain = [stored.source, *rest]

        failures: list[tuple[str, AppError]] = []
        for name in chain:
            source = self._source(name, options.network, audio_format)
            known = stored if stored and stored.source == name else None
            try:
                resolved, path = await self._try_source(
                    source, meta, known, manual or name == PREVIEW, track_id, user_id, audio_format
                )
            except AppError as error:
                log.info("Track %s: %s failed: %s", track_id, name, error.message)
                failures.append((name, error))
                if isinstance(error, BotCheck):
                    self._health.record_failure(name, error.message, error.code)
                elif error.outage:
                    self._health.record_failure(name, error.message)
                continue
            self._health.record_success(name)
            if name == PREVIEW:
                self._previews[track_id] = (time.monotonic(), resolved)
                await asyncio.to_thread(
                    self._record_preview, track_id, track.audio_source_id, resolved, path, failures
                )
            else:
                self._previews.pop(track_id, None)
                await asyncio.to_thread(self._record_success, track_id, resolved, path)
            return path

        name, error = failures[-1]
        final = all(isinstance(failure, ResolveFailed) for _, failure in failures)
        await asyncio.to_thread(
            self._record_failure, track_id, track.audio_source_id, name, error, not final
        )
        raise error

    def _source(
        self, name: str, network: NetworkSettings, audio_format: AudioFormat
    ) -> AudioSource:
        if name == PREVIEW:
            return DeezerPreviewSource(self._catalog.provider("deezer"))
        return SOURCES[name](network, audio_format.selector)

    async def _try_source(
        self,
        source: AudioSource,
        meta: TrackMeta,
        known: ResolvedAudio | None,
        ungated: bool,
        track_id: int,
        user_id: str,
        audio_format: AudioFormat,
    ) -> tuple[ResolvedAudio, Path]:
        if self._health.is_degraded(source.name):
            raise SourceDegraded(
                f"{LABELS[source.name]} ist gerade gestört. "
                f"{self._health.last_error(source.name) or ''}".strip()
            )
        resolved = known or await source.resolve(meta)
        try:
            async with self._lock(f"{resolved.key}/{audio_format.name}"):
                if path := await asyncio.to_thread(self.cache.get, resolved.key, audio_format):
                    return resolved, path
                path = await self._download(
                    source, resolved, None if ungated else meta, user_id, audio_format
                )
                return resolved, path
        except AppError:
            raise
        except Exception as error:
            log.exception("Preparing track %s failed", track_id)
            raise DownloadFailed("Der Titel konnte nicht geladen werden.") from error

    def _lock(self, key: str) -> asyncio.Lock:
        """Different tracks can share a recording, which is then loaded only once."""
        lock = self._locks.get(key)
        if lock is None:
            lock = self._locks[key] = asyncio.Lock()
        return lock

    async def _download(
        self,
        source: AudioSource,
        resolved: ResolvedAudio,
        meta: TrackMeta | None,
        user_id: str,
        audio_format: AudioFormat,
    ) -> Path:
        workdir = self.cache.new_workdir()
        try:
            original = workdir / "original"
            with original.open("wb") as file:
                async with aclosing(source.stream(resolved)) as chunks:
                    async for chunk in chunks:
                        await asyncio.to_thread(file.write, chunk)
            info = await probe(original)
            if meta:
                check_file(meta, source.name, info)
            converted = workdir / audio_format.filename
            await _convert(original, converted, audio_format, info.codec)
            size = converted.stat().st_size
            path = await asyncio.to_thread(self.cache.put, resolved.key, audio_format, converted)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

        def count() -> None:
            with session_scope() as db:
                # The user can have been deleted while this was running.
                if db.get(User, user_id):
                    db.add(Download(user_id=user_id, source=source.name, size_bytes=size))

        await asyncio.to_thread(count)
        return path

    # --- Results ------------------------------------------------------------------------------

    @staticmethod
    def _record_failure(
        track_id: int, known_id: str | None, name: str, error: AppError, retryable: bool
    ) -> None:
        """Keep the reason for the UI, unless another version was chosen in the meantime."""
        with session_scope() as db:
            track = get_track(db, track_id)
            if track.audio_source_id != known_id:
                return
            track.is_preview = False
            track.resolve_state = "failed"
            track.resolve_error = error.message
            track.resolve_error_source = name
            track.resolve_retryable = retryable

    @staticmethod
    def _record_preview(
        track_id: int,
        known_id: str | None,
        resolved: ResolvedAudio,
        path: Path,
        failures: list[tuple[str, AppError]],
    ) -> None:
        """Mark the track as a preview and keep the reason why it is not more than that.

        YouTube carries most of the playback, so its reason comes first when it has one.
        """
        name, error = next((f for f in failures if f[0] == "youtube"), (None, None))
        if error is None and failures:
            name, error = failures[-1]
        with session_scope() as db:
            track = get_track(db, track_id)
            if track.audio_source_id != known_id:
                return
            chosen_by_hand = track.audio_source not in (None, PREVIEW) and (
                track.resolve_score is None
            )
            if not chosen_by_hand:
                track.audio_source = resolved.source
                track.audio_source_id = resolved.source_id
                track.youtube_id = None
                track.resolve_score = None
            track.resolve_state = "manual" if chosen_by_hand else "ok"
            track.resolve_error = error.message if error else None
            track.resolve_error_source = name
            track.resolve_retryable = True
            track.is_preview = True
            track.cached_path = str(path)

    @staticmethod
    def _record_success(track_id: int, resolved: ResolvedAudio, path: Path) -> None:
        with session_scope() as db:
            track = get_track(db, track_id)
            same = (track.audio_source, track.audio_source_id) == (
                resolved.source,
                resolved.source_id,
            )
            chosen_by_hand = (
                track.audio_source not in (None, PREVIEW) and track.resolve_score is None
            )
            if chosen_by_hand and not same:
                return
            if not same:
                track.audio_source = resolved.source
                track.audio_source_id = resolved.source_id
                track.youtube_id = resolved.source_id if resolved.source == "youtube" else None
                track.resolve_score = resolved.score
            track.resolve_state = "manual" if track.resolve_score is None else "ok"
            track.resolve_error = track.resolve_error_source = None
            track.resolve_retryable = False
            track.is_preview = False
            track.cached_path = str(path)

    # --- Prefetch -----------------------------------------------------------------------------

    def _stop_prefetching(self) -> None:
        for _, task in self._prefetch.values():
            task.cancel()
        self._prefetch.clear()

    async def prefetch_after(
        self, user_id: str, track_id: int, position: int, user_agent: str
    ) -> None:
        """Prepare the tracks that follow the playing one in the user's queue.

        `position` is a hint that disambiguates tracks queued more than once.
        """

        def read() -> tuple[dict[str, str], SourceOptions, list[int]]:
            with session_scope() as db:
                settings = read_settings(db, user_id)
                query = (
                    select(QueueItem.track_id)
                    .where(QueueItem.user_id == user_id)
                    .order_by(QueueItem.position)
                )
                return settings, source_options(db, settings), list(db.scalars(query))

        settings, options, queue = await asyncio.to_thread(read)
        if not 0 <= position < len(queue) or queue[position] != track_id:
            if track_id not in queue:
                return
            position = queue.index(track_id)
        count = int(settings["prefetch_count"])
        upcoming = tuple(queue[position + 1 : position + 1 + count])
        audio_format = choose_format(user_agent, settings["audio_format"])
        plan = (upcoming, audio_format.name)
        if user_id in self._prefetch:
            known, running = self._prefetch[user_id]
            if known == plan:
                return
            running.cancel()
        task = asyncio.create_task(self._run_prefetch(user_id, upcoming, audio_format, options))
        self._prefetch[user_id] = (plan, task)

    async def _run_prefetch(
        self,
        user_id: str,
        upcoming: tuple[int, ...],
        audio_format: AudioFormat,
        options: SourceOptions,
    ) -> None:
        for track_id in upcoming:
            if await asyncio.to_thread(self._cached, track_id, audio_format):
                continue
            key = (track_id, audio_format.name)
            owned = key not in self._jobs
            job, task = self._start(key, user_id, audio_format, options)
            try:
                await asyncio.shield(task)
            except AppError as error:
                log.info("Prefetch of track %s skipped: %s", track_id, error.message)
            except asyncio.CancelledError:
                # The plan changed. Drop work that has not begun and that nobody waits for.
                if owned and not job.running and not job.urgent:
                    task.cancel()
                raise


_service: AudioService | None = None


def get_audio() -> AudioService:
    global _service
    if _service is None:
        _service = AudioService(get_config(), get_catalog(), get_health())
    return _service


def close_audio() -> None:
    global _service
    if _service is not None:
        _service.close()
        _service = None
