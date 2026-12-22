"""Turns a track into a playable file: resolve, download, convert, cache, prefetch."""

import logging
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from weakref import WeakValueDictionary

from sqlalchemy import select, update

from backend.config import Config, get_config
from backend.db import session_scope
from backend.errors import AppError, DownloadFailed, ResolveFailed
from backend.models import QueueItem, Track
from backend.services import resolver, youtube
from backend.services.library import get_track, read_settings, upsert_tracks
from backend.services.spotify import SpotifyClient, get_spotify
from backend.services.youtube import NetworkSettings

log = logging.getLogger(__name__)

FFMPEG_TIMEOUT = 900
RESOLVED_STATES = ("ok", "manual")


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


def _convert(source: Path, target: Path, audio_format: AudioFormat) -> None:
    probe = subprocess.run(
        [
            *("ffprobe", "-v", "error", "-select_streams", "a:0"),
            *("-show_entries", "stream=codec_name", "-of", "csv=p=0", str(source)),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    same_codec = probe.stdout.strip() == audio_format.codec
    codec = ("copy",) if same_codec else audio_format.encoder
    result = subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(source)),
            *("-map", "0:a:0", "-map_metadata", "-1", "-c:a", *codec),
            *(*audio_format.muxer, str(target)),
        ],
        capture_output=True,
        text=True,
        timeout=FFMPEG_TIMEOUT,
    )
    if result.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
        log.error("ffmpeg failed: %s", result.stderr[-500:])
        raise DownloadFailed("Die Audiodatei konnte nicht umgewandelt werden.")


class AudioCache:
    """Finished files below `cache/{youtube_id}/`, bounded by size.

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

    def new_workdir(self) -> Path:
        path = self._work / uuid.uuid4().hex
        path.mkdir()
        return path

    def get(self, video_id: str, audio_format: AudioFormat) -> Path | None:
        path = self.root / video_id / audio_format.filename
        with self._lock:
            try:
                os.utime(path, ns=(time.time_ns(), path.stat().st_mtime_ns))
            except FileNotFoundError:
                return None
        return path

    def put(self, video_id: str, audio_format: AudioFormat, file: Path) -> Path:
        path = self.root / video_id / audio_format.filename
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
    def __init__(self, config: Config, spotify: SpotifyClient) -> None:
        self.cache = AudioCache(config.cache_dir, config.cache_max_bytes)
        self._spotify = spotify
        self._workers = ThreadPoolExecutor(8, thread_name_prefix="audio")
        self._prefetchers = ThreadPoolExecutor(2, thread_name_prefix="prefetch")
        self._guard = threading.Lock()
        self._jobs: dict[tuple[int, str], Future[Path]] = {}
        self._locks: WeakValueDictionary[str, threading.Lock] = WeakValueDictionary()
        self._prefetch_plan: dict[str, tuple[tuple[int, ...], str]] = {}

    def close(self) -> None:
        self._prefetch_plan.clear()
        self._prefetchers.shutdown(wait=False, cancel_futures=True)
        self._workers.shutdown(wait=False, cancel_futures=True)

    def _lock_for(self, key: str) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = self._locks[key] = threading.Lock()
            return lock

    # --- Resolving --------------------------------------------------------------------------

    def candidates(self, track_id: int, network: NetworkSettings) -> list[resolver.Candidate]:
        track = self._with_isrc(track_id)
        return resolver.find_candidates(track, network)

    def _with_isrc(self, track_id: int) -> Track:
        """Load a track. Album listings carry no ISRC, so fetch it when it is missing."""
        with session_scope() as db:
            track = get_track(db, track_id)
        if track.isrc or not track.spotify_id:
            return track
        try:
            details = self._spotify.track(track.spotify_id)
            with session_scope() as db:
                return upsert_tracks(db, [details])[0]
        except AppError as error:
            log.warning("No ISRC for track %s: %s", track_id, error.message)
            return track

    def _resolve(self, track_id: int, network: NetworkSettings) -> str:
        """Return the YouTube ID of a track. Known IDs are final until overridden."""
        with self._lock_for(f"resolve:{track_id}"):
            with session_scope() as db:
                track = get_track(db, track_id)
            if track.youtube_id:
                return track.youtube_id
            if track.resolve_state == "failed":
                raise ResolveFailed(track.resolve_error or "Keine passende Version gefunden.")

            match = resolver.best_match(self.candidates(track_id, network))
            with session_scope() as db:
                track = get_track(db, track_id)
                if track.resolve_state == "manual" and track.youtube_id:
                    return track.youtube_id
                if match is None:
                    message = "Auf YouTube wurde keine passende Version gefunden."
                    track.resolve_state = "failed"
                    track.resolve_error = message
                else:
                    track.youtube_id = match.video.id
                    track.resolve_score = match.score
                    track.resolve_state = "ok"
                    track.resolve_error = None
            if match is None:
                raise ResolveFailed(message)
            return match.video.id

    def override(self, track_id: int, video_id: str) -> Track:
        youtube.check_video_id(video_id)
        with session_scope() as db:
            track = get_track(db, track_id)
            track.youtube_id = video_id
            track.resolve_state = "manual"
            track.resolve_score = None
            track.resolve_error = None
            track.cached_path = None
        with self._guard:
            for audio_format in FORMATS:
                self._jobs.pop((track_id, audio_format), None)
            self._prefetch_plan.clear()
        return track

    # --- Files ------------------------------------------------------------------------------

    def request(
        self, track_id: int, audio_format: AudioFormat, network: NetworkSettings
    ) -> Future[Path]:
        """Start preparing a track, or join the job that already does."""
        key = (track_id, audio_format.name)
        with self._guard:
            job = self._jobs.get(key)
            if job is None:
                job = self._workers.submit(self._prepare, track_id, audio_format, network)
                self._jobs[key] = job
            else:
                return job
        job.add_done_callback(lambda done: self._forget(key, done))
        return job

    def _forget(self, key: tuple[int, str], job: Future[Path]) -> None:
        with self._guard:
            if self._jobs.get(key) is job:
                del self._jobs[key]

    def _prepare(self, track_id: int, audio_format: AudioFormat, network: NetworkSettings) -> Path:
        video_id = None
        try:
            video_id = self._resolve(track_id, network)
            path = self._fetch(video_id, audio_format, network)
        except AppError as error:
            self._record_failure(track_id, video_id, error)
            raise
        except Exception as error:
            log.exception("Preparing track %s failed", track_id)
            failure = DownloadFailed("Der Titel konnte nicht geladen werden.")
            self._record_failure(track_id, video_id, failure)
            raise failure from error
        self._record_success(track_id, video_id, path)
        return path

    def _fetch(self, video_id: str, audio_format: AudioFormat, network: NetworkSettings) -> Path:
        with self._lock_for(f"download:{video_id}:{audio_format.name}"):
            if cached := self.cache.get(video_id, audio_format):
                return cached
            workdir = self.cache.new_workdir()
            try:
                source = youtube.download_audio(
                    video_id, audio_format.selector, workdir / "download", network
                )
                converted = workdir / audio_format.filename
                _convert(source, converted, audio_format)
                return self.cache.put(video_id, audio_format, converted)
            finally:
                shutil.rmtree(workdir, ignore_errors=True)

    @staticmethod
    def _record_failure(track_id: int, video_id: str | None, error: AppError) -> None:
        """Keep the message for the UI.

        Only a failed download marks the track as failed. A search that could not run at all
        leaves it pending, so the next attempt starts over. The YouTube ID is kept either way.
        """
        with session_scope() as db:
            query = update(Track).where(Track.id == track_id)
            if video_id is None:
                db.execute(query.values(resolve_error=error.message))
            else:
                state = "failed" if isinstance(error, DownloadFailed) else Track.resolve_state
                db.execute(
                    query.where(Track.youtube_id == video_id).values(
                        resolve_state=state, resolve_error=error.message
                    )
                )

    @staticmethod
    def _record_success(track_id: int, video_id: str, path: Path) -> None:
        with session_scope() as db:
            track = get_track(db, track_id)
            if track.youtube_id != video_id:
                return
            if track.resolve_state not in RESOLVED_STATES:
                # Overrides are the only resolved tracks without a score.
                track.resolve_state = "ok" if track.resolve_score is not None else "manual"
            if track.resolve_error is not None:
                track.resolve_error = None
            if track.cached_path != str(path):
                track.cached_path = str(path)

    # --- Prefetch ---------------------------------------------------------------------------

    def prefetch_after(self, user_id: str, track_id: int, position: int, user_agent: str) -> None:
        """Prepare the tracks that follow the playing one in the user's queue.

        `position` is a hint that disambiguates tracks queued more than once.
        """
        with session_scope() as db:
            settings = read_settings(db, user_id)
            count = int(settings["prefetch_count"])
            query = (
                select(QueueItem.track_id)
                .where(QueueItem.user_id == user_id)
                .order_by(QueueItem.position)
            )
            queue = list(db.scalars(query))
        if not 0 <= position < len(queue) or queue[position] != track_id:
            if track_id not in queue:
                return
            position = queue.index(track_id)
        upcoming = tuple(queue[position + 1 : position + 1 + count])
        audio_format = choose_format(user_agent, settings["audio_format"])
        plan = (upcoming, audio_format.name)
        with self._guard:
            if self._prefetch_plan.get(user_id) == plan:
                return
            self._prefetch_plan[user_id] = plan
        if upcoming:
            network = NetworkSettings(settings["cookies_path"], settings["proxy"])
            self._prefetchers.submit(self._run_prefetch, user_id, plan, audio_format, network)

    def _run_prefetch(
        self,
        user_id: str,
        plan: tuple[tuple[int, ...], str],
        audio_format: AudioFormat,
        network: NetworkSettings,
    ) -> None:
        for track_id in plan[0]:
            if self._prefetch_plan.get(user_id) is not plan:
                return
            try:
                self.request(track_id, audio_format, network).result()
            except AppError as error:
                log.info("Prefetch of track %s skipped: %s", track_id, error)


_service: AudioService | None = None
_service_lock = threading.Lock()


def get_audio() -> AudioService:
    global _service
    with _service_lock:
        if _service is None:
            _service = AudioService(get_config(), get_spotify())
        return _service


def close_audio() -> None:
    global _service
    with _service_lock:
        if _service is not None:
            _service.close()
            _service = None
