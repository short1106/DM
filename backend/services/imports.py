"""Takes playlists and favorites over from a file, by finding every track in the catalogue.

A lookup per track adds up to minutes, so this runs in the background and the app asks how far it
is. Jobs live in memory. Every list is stored as soon as it is complete, a restart only loses the
ones that are not.
"""

import hashlib
import logging
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from backend.db import session_scope
from backend.errors import AppError, Conflict, Invalid, NotFound
from backend.metadata import Catalog, TrackMeta
from backend.metadata.base import FILE_SOURCE
from backend.services.library import upsert_tracks
from backend.services.library_files import Entry, TrackList
from backend.services.playlists import add_favorites, fill_playlist
from backend.services.resolver import normalize

log = logging.getLogger(__name__)

WORKERS = 2
# Leaves room at the catalogue for people who are searching meanwhile.
SECONDS_PER_LOOKUP = 0.3
OUTAGE_WAITS = (5, 20, 60)
KEEP_SECONDS = 24 * 3600
ACCEPT = 0.75
HITS = 10

_ISRC = re.compile(r"[A-Z]{2}[A-Z0-9]{3}\d{7}")
_FEATURING = re.compile(r"\s*[(\[]\s*(?:feat|ft|featuring|with)\b[^)\]]*[)\]]", re.IGNORECASE)
_REMASTER = re.compile(
    r"\s*(?:-\s+|[(\[])[^-()\[\]]*\bremaster(?:ed)?\b[^-()\[\]]*[)\]]?", re.IGNORECASE
)
_ADDITION = re.compile(r"\s*[(\[][^)\]]*[)\]]|\s+-\s+.*$")
_VARIANT = re.compile(
    r"\b(live|cover|remix|mix|karaoke|instrumental|nightcore|sped up|slowed|acoustic|akustik"
    r"|tribute|edit|demo|version|unplugged|orchestral)\b"
)


# --- Matching ---------------------------------------------------------------------------------


def _plain(title: str) -> str:
    return normalize(_REMASTER.sub("", _FEATURING.sub("", title)))


def _same_artist(entry: Entry, hit: TrackMeta) -> bool:
    wanted = {normalize(name) for name in entry.artists} - {""}
    offered = {normalize(name) for name in (hit.artist, *hit.artist.split(", "))} - {""}
    return any(
        a == b or f" {a} " in f" {b} " or f" {b} " in f" {a} " for a in wanted for b in offered
    )


def _score(entry: Entry, hit: TrackMeta) -> float:
    """1 means the same title by the same artist, more that length or album fit as well."""
    if not _same_artist(entry, hit):
        return 0
    wanted, offered = _plain(entry.title), _plain(hit.title)
    if wanted == offered:
        score = 1.0
    else:
        a, b = set(wanted.split()), set(offered.split())
        score = len(a & b) / len(a | b) if a | b else 0.0
    # A live recording or a remix is a different recording, in both directions.
    if set(_VARIANT.findall(wanted)) != set(_VARIANT.findall(offered)):
        score -= 0.3
    if entry.duration_ms:
        deviation = abs(entry.duration_ms - hit.duration_ms)
        score += 0.2 if deviation <= 3000 else -0.3 if deviation > 15_000 else 0
    if entry.album and normalize(entry.album) == normalize(hit.album):
        score += 0.1
    return score


def find_track(catalog: Catalog, entry: Entry) -> TrackMeta | None:
    if entry.isrc and _ISRC.fullmatch(entry.isrc) and (hit := catalog.track_by_isrc(entry.isrc)):
        return hit
    artist = entry.artists[0]
    title = _REMASTER.sub("", _FEATURING.sub("", entry.title)).strip()
    queries = dict.fromkeys(
        text[:200]
        for text in (f"{artist} {title}", f"{artist} {_ADDITION.sub('', title)}", title)
        if text.strip()
    )
    best: tuple[float, TrackMeta] | None = None
    for query in queries:
        for hit in catalog.search(query, "track", HITS):
            score = _score(entry, hit)
            if best is None or score > best[0]:
                best = score, hit
        if best and best[0] >= 1:
            break
    return best[1] if best and best[0] >= ACCEPT else None


def _from_file(entry: Entry) -> TrackMeta:
    """The track as the file describes it. Playing it searches YouTube and SoundCloud as usual."""
    key = "\n".join((normalize(entry.title), normalize(entry.artists[0]), normalize(entry.album)))
    return TrackMeta(
        source="spotify" if entry.spotify_id else FILE_SOURCE,
        source_id=entry.spotify_id or hashlib.sha256(key.encode()).hexdigest()[:32],
        title=entry.title,
        # The last name is the complete text of the file.
        artist=", ".join(name.strip() for name in entry.artists[-1].split(";") if name.strip()),
        album=entry.album,
        duration_ms=entry.duration_ms or 0,
        isrc=entry.isrc if entry.isrc and _ISRC.fullmatch(entry.isrc) else None,
    )


# --- Jobs -------------------------------------------------------------------------------------


class _Cancelled(Exception):
    pass


@dataclass
class ImportJob:
    user_id: str
    lists: list[TrackList]
    created_at: float
    # ready | running | done | failed
    state: str = "ready"
    total: int = 0
    done: int = 0
    # Taken over with the details from the file.
    uncatalogued: list[str] = field(default_factory=list)
    filled: set[int] = field(default_factory=set)
    playlists: int = 0
    favorites: int = 0
    error: str | None = None
    cancelled: threading.Event = field(default_factory=threading.Event)


class ImportService:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._pause = SECONDS_PER_LOOKUP
        self._lock = threading.Lock()
        self._jobs: dict[str, ImportJob] = {}
        self._workers = ThreadPoolExecutor(WORKERS, thread_name_prefix="import")

    def get(self, user_id: str) -> ImportJob | None:
        with self._lock:
            now = self._clock()
            self._jobs = {
                key: job
                for key, job in self._jobs.items()
                if job.state == "running" or now - job.created_at < KEEP_SECONDS
            }
            return self._jobs.get(user_id)

    def prepare(self, user_id: str, lists: list[TrackList]) -> ImportJob:
        """Offer the lists for selection. Replaces what was there before."""
        self.require_idle(user_id)
        job = ImportJob(user_id, lists, self._clock())
        with self._lock:
            self._jobs[user_id] = job
        return job

    def require_idle(self, user_id: str) -> None:
        job = self.get(user_id)
        if job and job.state == "running":
            raise Conflict("Es läuft schon ein Import. Warte, bis er fertig ist.")

    def start(self, user_id: str, selected: list[int], catalog: Catalog) -> ImportJob:
        with self._lock:
            job = self._jobs.get(user_id)
            if job is None or job.state != "ready":
                raise Conflict("Lade die Datei noch einmal hoch.")
            chosen = sorted(set(selected))
            if not chosen or chosen[0] < 0 or chosen[-1] >= len(job.lists):
                raise Invalid("Wähle mindestens eine Liste aus.")
            job.lists = [job.lists[index] for index in chosen]
            job.total = sum(len(entry.entries) for entry in job.lists)
            job.state = "running"
        self._workers.submit(self._run, job, catalog)
        return job

    def discard(self, user_id: str) -> None:
        """Forget a job. What it has stored already stays."""
        with self._lock:
            job = self._jobs.pop(user_id, None)
        if job:
            job.cancelled.set()

    def close(self) -> None:
        with self._lock:
            for job in self._jobs.values():
                job.cancelled.set()
        self._workers.shutdown(cancel_futures=True)

    def _run(self, job: ImportJob, catalog: Catalog) -> None:
        try:
            known: dict[Entry, TrackMeta | None] = {}
            for tracks in job.lists:
                self._import_list(job, tracks, catalog, known)
            job.state = "done"
        except _Cancelled:
            pass
        except AppError as error:
            job.error, job.state = error.message, "failed"
        except Exception:
            log.exception("Import failed")
            job.error, job.state = "Beim Import ist etwas schiefgelaufen.", "failed"

    def _import_list(
        self,
        job: ImportJob,
        tracks: TrackList,
        catalog: Catalog,
        known: dict[Entry, TrackMeta | None],
    ) -> None:
        metas = []
        for entry in tracks.entries:
            if job.cancelled.is_set():
                raise _Cancelled
            if entry not in known:
                known[entry] = self._look_up(job, entry, catalog)
            meta = known[entry]
            if meta is None:
                job.uncatalogued.append(f"{entry.artists[0]} – {entry.title}")
            metas.append(meta or _from_file(entry))
            job.done += 1
        with session_scope() as db:
            ids = [track.id for track in upsert_tracks(db, metas)]
            if tracks.is_favorites:
                add_favorites(db, job.user_id, ids)
            else:
                playlist = fill_playlist(db, job.user_id, tracks.name[:200], ids, job.filled)
                job.filled.add(playlist.id)
        if tracks.is_favorites:
            job.favorites += len(set(ids))
        else:
            job.playlists += 1

    def _look_up(self, job: ImportJob, entry: Entry, catalog: Catalog) -> TrackMeta | None:
        for wait in (*OUTAGE_WAITS, None):
            started = time.monotonic()
            try:
                result = find_track(catalog, entry)
            except NotFound:
                result = None
            except AppError:
                # Without an answer the track would wrongly count as missing.
                if wait is None:
                    raise
                if job.cancelled.wait(wait):
                    raise _Cancelled from None
                continue
            job.cancelled.wait(max(0.0, self._pause - (time.monotonic() - started)))
            return result
        raise AssertionError("unreachable")


_service: ImportService | None = None
_service_lock = threading.Lock()


def get_imports() -> ImportService:
    global _service
    with _service_lock:
        if _service is None:
            _service = ImportService()
        return _service


def close_imports() -> None:
    global _service
    with _service_lock:
        service, _service = _service, None
    if service:
        service.close()
