"""Thin wrapper around yt-dlp: candidate search and audio download.

Covers YouTube and SoundCloud, which only differ in search prefix and URL.
"""

import re
import shutil
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadCancelled, DownloadError

from backend.errors import AppError, DownloadFailed, Invalid, UpstreamError
from backend.services.library import resolve_cookies_path

VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
SOUND_ID = re.compile(r"^[0-9]{1,20}$")
_BLOCKED = re.compile(r"HTTP Error 403|HTTP Error 429|not a bot|Sign in to confirm", re.IGNORECASE)
_OFFLINE = re.compile(
    r"HTTP Error 5\d\d|timed? ?out|Failed to resolve|Unable to connect|Connection (?:refused|reset)"
    r"|Name or service not known|Unable to download (?:API page|webpage)|Tunnel connection failed",
    re.IGNORECASE,
)
_GONE = re.compile(
    r"Video unavailable|Private video|has been removed|not available in your country"
    r"|blocked it in your country|This video is not available|HTTP Error 404|DRM protected",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NetworkSettings:
    cookies_path: str = ""
    proxy: str = ""


@dataclass(frozen=True)
class Video:
    id: str
    title: str
    channel: str
    duration_s: float | None
    description: str = ""

    @property
    def thumbnail_url(self) -> str:
        return f"https://i.ytimg.com/vi/{self.id}/mqdefault.jpg"


class _Logger:
    """Drops all output. yt-dlp logs every step, which makes this the place to stop it."""

    def __init__(self, cancelled: threading.Event | None) -> None:
        self._cancelled = cancelled

    def debug(self, message: str) -> None:
        if self._cancelled and self._cancelled.is_set():
            raise DownloadCancelled

    def warning(self, message: str) -> None: ...
    def error(self, message: str) -> None: ...


def check_video_id(video_id: str) -> str:
    if not VIDEO_ID.fullmatch(video_id):
        raise Invalid("Das ist keine gültige YouTube-Video-ID.")
    return video_id


def sound_url(sound_id: str) -> str:
    if not SOUND_ID.fullmatch(sound_id):
        raise Invalid("Das ist keine gültige SoundCloud-ID.")
    return f"https://api.soundcloud.com/tracks/{sound_id}"


def watch_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


@contextmanager
def _session(
    network: NetworkSettings, cancelled: threading.Event | None = None, **options: Any
) -> Iterator[YoutubeDL]:
    """A yt-dlp instance working on a private copy of the cookie file.

    yt-dlp writes its cookie jar back on exit. The copy keeps the user's export untouched and
    lets several downloads run at once. It is re-read each time, so replacing the file on disk
    takes effect immediately.
    """
    logger = _Logger(cancelled)
    params: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": logger,
        "progress_hooks": [lambda _: logger.debug("")],
        "socket_timeout": 20,
        "retries": 3,
        "fragment_retries": 3,
        "noplaylist": True,
        **options,
    }
    if network.proxy:
        params["proxy"] = network.proxy
    with tempfile.TemporaryDirectory(prefix="dulidan-") as workdir:
        if network.cookies_path:
            source = resolve_cookies_path(network.cookies_path)
            if not source.is_file():
                raise Invalid("Die eingestellte Cookie-Datei existiert nicht mehr.")
            params["cookiefile"] = str(shutil.copyfile(source, Path(workdir) / "cookies.txt"))
        with YoutubeDL(params) as ydl:
            yield ydl


def _with_retry[T](
    operation: Callable[[bool], T],
    error_type: type[AppError],
    network: NetworkSettings,
    label: str = "YouTube",
) -> T:
    """Run a yt-dlp operation, retrying once with fresh state when the source blocks it.

    Failures behind a custom proxy say nothing about the source itself, so they are not outages.
    """
    outage = not network.proxy
    for refresh in (False, True):
        try:
            return operation(refresh)
        except DownloadError as error:
            message = str(error)
            if _BLOCKED.search(message):
                if not refresh:
                    continue
                advice = (
                    "Hinterlege in den Einstellungen eine aktuelle cookies.txt oder einen Proxy."
                    if label == "YouTube"
                    else "Versuche es später erneut."
                )
                raise error_type(
                    f"{label} blockiert die Anfrage. {advice}", outage=outage
                ) from error
            if _GONE.search(message):
                raise error_type(
                    f"Diese {label}-Version ist nicht verfügbar. Wähle eine andere Version."
                ) from error
            if _OFFLINE.search(message):
                raise error_type(f"{label} ist gerade nicht erreichbar.", outage=outage) from error
            detail = re.sub(r"\x1b\[[0-9;]*m|^ERROR:\s*", "", message).strip()[:200]
            raise error_type(f"{label}-Fehler: {detail}") from error
    raise AssertionError("unreachable")


def _search(
    prefix: str, query: str, limit: int, network: NetworkSettings, label: str, valid: re.Pattern
) -> list[Video]:
    def run(refresh: bool) -> dict[str, Any]:
        with _session(network, extract_flat=True, skip_download=True) as ydl:
            if refresh:
                ydl.cache.remove()
            return ydl.extract_info(f"{prefix}{limit}:{query}", download=False)

    result = _with_retry(run, UpstreamError, network, label)
    return [
        Video(
            id=str(entry["id"]),
            title=entry.get("title") or "",
            channel=entry.get("channel") or entry.get("uploader") or "",
            duration_s=entry.get("duration"),
            description=entry.get("description") or "",
        )
        for entry in result.get("entries") or []
        if entry and valid.fullmatch(str(entry.get("id") or ""))
    ]


def search_videos(query: str, limit: int, network: NetworkSettings) -> list[Video]:
    return _search("ytsearch", query, limit, network, "YouTube", VIDEO_ID)


def search_sounds(query: str, limit: int, network: NetworkSettings) -> list[Video]:
    # The proxy is meant for YouTube as much as for SoundCloud, the cookies are not.
    network = NetworkSettings(proxy=network.proxy)
    return _search("scsearch", query, limit, network, "SoundCloud", SOUND_ID)


def _download(
    url: Callable[[], str],
    format_selector: str,
    directory: Path,
    network: NetworkSettings,
    label: str,
    cancelled: threading.Event | None,
) -> Path:
    def run(refresh: bool) -> Path:
        shutil.rmtree(directory, ignore_errors=True)
        directory.mkdir(parents=True)
        options = {"format": format_selector, "outtmpl": str(directory / "source.%(ext)s")}
        with _session(network, cancelled, **options) as ydl:
            if refresh:
                ydl.cache.remove()
            ydl.extract_info(url(), download=True)
        files = [f for f in directory.iterdir() if f.stat().st_size > 0]
        if len(files) != 1:
            raise DownloadFailed(f"Der Download von {label} ist unvollständig.")
        return files[0]

    return _with_retry(run, DownloadFailed, network, label)


def download_audio(
    video_id: str,
    format_selector: str,
    directory: Path,
    network: NetworkSettings,
    cancelled: threading.Event | None = None,
) -> Path:
    """Download the selected audio stream into `directory` and return the file.

    Setting `cancelled` from another thread aborts with yt-dlp's DownloadCancelled.
    """
    check_video_id(video_id)
    return _download(
        lambda: watch_url(video_id), format_selector, directory, network, "YouTube", cancelled
    )


def download_sound(
    sound_id: str,
    format_selector: str,
    directory: Path,
    network: NetworkSettings,
    cancelled: threading.Event | None = None,
) -> Path:
    network = NetworkSettings(proxy=network.proxy)
    return _download(
        lambda: sound_url(sound_id), format_selector, directory, network, "SoundCloud", cancelled
    )
