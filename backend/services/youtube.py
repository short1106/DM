"""Thin wrapper around yt-dlp: candidate search and audio download."""

import re
import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from backend.errors import AppError, DownloadFailed, Invalid, UpstreamError
from backend.services.library import resolve_cookies_path

VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_BLOCKED = re.compile(r"HTTP Error 403|HTTP Error 429|not a bot|Sign in to confirm", re.IGNORECASE)
_GONE = re.compile(
    r"Video unavailable|Private video|has been removed|not available in your country"
    r"|blocked it in your country|This video is not available",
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


class _SilentLogger:
    def debug(self, message: str) -> None: ...
    def warning(self, message: str) -> None: ...
    def error(self, message: str) -> None: ...


def check_video_id(video_id: str) -> str:
    if not VIDEO_ID.fullmatch(video_id):
        raise Invalid("Das ist keine gültige YouTube-Video-ID.")
    return video_id


def watch_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


@contextmanager
def _session(network: NetworkSettings, **options: Any) -> Iterator[YoutubeDL]:
    """A yt-dlp instance working on a private copy of the cookie file.

    yt-dlp writes its cookie jar back on exit. The copy keeps the user's export untouched and
    lets several downloads run at once. It is re-read each time, so replacing the file on disk
    takes effect immediately.
    """
    params: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _SilentLogger(),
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


def _with_retry[T](operation: Callable[[bool], T], error_type: type[AppError]) -> T:
    """Run a yt-dlp operation, retrying once with fresh state when YouTube blocks it."""
    for refresh in (False, True):
        try:
            return operation(refresh)
        except DownloadError as error:
            message = str(error)
            if _BLOCKED.search(message):
                if not refresh:
                    continue
                raise error_type(
                    "YouTube blockiert die Anfrage. Hinterlege in den Einstellungen "
                    "eine aktuelle cookies.txt oder einen Proxy."
                ) from error
            if _GONE.search(message):
                raise error_type(
                    "Dieses YouTube-Video ist nicht mehr verfügbar. Wähle eine andere Version."
                ) from error
            detail = re.sub(r"\x1b\[[0-9;]*m|^ERROR:\s*", "", message).strip()[:200]
            raise error_type(f"YouTube-Fehler: {detail}") from error
    raise AssertionError("unreachable")


def search_videos(query: str, limit: int, network: NetworkSettings) -> list[Video]:
    def run(refresh: bool) -> dict[str, Any]:
        with _session(network, extract_flat=True, skip_download=True) as ydl:
            if refresh:
                ydl.cache.remove()
            return ydl.extract_info(f"ytsearch{limit}:{query}", download=False)

    result = _with_retry(run, UpstreamError)
    return [
        Video(
            id=entry["id"],
            title=entry.get("title") or "",
            channel=entry.get("channel") or entry.get("uploader") or "",
            duration_s=entry.get("duration"),
            description=entry.get("description") or "",
        )
        for entry in result.get("entries") or []
        if entry and VIDEO_ID.fullmatch(entry.get("id") or "")
    ]


def download_audio(
    video_id: str, format_selector: str, directory: Path, network: NetworkSettings
) -> Path:
    """Download the selected audio stream into `directory` and return the file."""

    def run(refresh: bool) -> Path:
        shutil.rmtree(directory, ignore_errors=True)
        directory.mkdir(parents=True)
        options = {"format": format_selector, "outtmpl": str(directory / "source.%(ext)s")}
        with _session(network, **options) as ydl:
            if refresh:
                ydl.cache.remove()
            ydl.extract_info(watch_url(check_video_id(video_id)), download=True)
        files = [f for f in directory.iterdir() if f.stat().st_size > 0]
        if len(files) != 1:
            raise DownloadFailed("Der Download von YouTube ist unvollständig.")
        return files[0]

    return _with_retry(run, DownloadFailed)
