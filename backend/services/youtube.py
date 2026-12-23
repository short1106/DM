"""Thin wrapper around yt-dlp: candidate search and audio download.

Covers YouTube and SoundCloud, which only differ in search prefix and URL.
"""

import logging
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from yt_dlp import YoutubeDL
from yt_dlp.cookies import CookieLoadError
from yt_dlp.networking.exceptions import HTTPError
from yt_dlp.utils import DownloadCancelled, DownloadError

from backend.config import get_config
from backend.cookies.keeper import get_keeper
from backend.errors import AppError, BotCheck, DownloadFailed, Invalid, UpstreamError
from backend.services.library import resolve_cookies_path, split_browser

log = logging.getLogger(__name__)

# `default` follows yt-dlp's own choice, `web_safari` still answers when that one is refused.
PLAYER_CLIENTS = ["default", "web_safari"]

VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
SOUND_ID = re.compile(r"^[0-9]{1,20}$")
_BLOCKED = re.compile(r"HTTP Error 403|HTTP Error 429|not a bot|Sign in to confirm", re.IGNORECASE)
# Too many requests (429) are no question of the sign-in.
_SIGN_IN = re.compile(r"HTTP Error 403|not a bot|Sign in to confirm", re.IGNORECASE)
_BOT_CHECK = re.compile(r"not a bot", re.IGNORECASE)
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
    # `BROWSER[:PROFILE]`, preferred over the file because a browser keeps its cookies fresh.
    cookies_browser: str = ""

    @property
    def has_cookies(self) -> bool:
        return bool(self.cookies_path or self.cookies_browser)

    def for_attempt(self, refresh: bool) -> "NetworkSettings":
        """A blocked request is repeated with the file, if there is one besides the browser."""
        return replace(self, cookies_browser="") if refresh and self.cookies_path else self


def thumbnail_url(video_id: str) -> str:
    return f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg"


@dataclass(frozen=True)
class Video:
    id: str
    title: str
    channel: str
    duration_s: float | None
    description: str = ""
    artwork_url: str | None = None

    @property
    def thumbnail_url(self) -> str:
        return thumbnail_url(self.id)


class TokenService:
    """Remembers that the PO token service fails.

    yt-dlp asks it once per format, and each failed attempt takes about ten seconds. Without a
    pause, a broken service would hold up every download for minutes.
    """

    PAUSE_SECONDS = 600
    # Shorter when it does not answer at all, because it may just be starting.
    UNREACHABLE_SECONDS = 60

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.error: str | None = None
        self._failed_at = 0.0
        self._reachable = True

    def record_failure(self, message: str, reachable: bool = True) -> None:
        self.error, self._failed_at = message, time.monotonic()
        self._reachable = reachable

    @property
    def paused(self) -> bool:
        pause = self.PAUSE_SECONDS if self._reachable else self.UNREACHABLE_SECONDS
        return self.error is not None and time.monotonic() - self._failed_at < pause


token_service = TokenService()


class _Logger:
    """Drops all output. yt-dlp logs every step, which makes this the place to stop it."""

    # The arguments of the running session, which yt-dlp reads again for each token.
    youtube_args: dict[str, list[str]]

    def __init__(self, cancelled: threading.Event | None) -> None:
        self._cancelled = cancelled

    def debug(self, message: str) -> None:
        if self._cancelled and self._cancelled.is_set():
            raise DownloadCancelled

    def warning(self, message: str) -> None:
        unreachable = "Error reaching GET" in message
        if unreachable or "Error fetching PO Token" in message:
            log.warning("yt-dlp: %s", clean_message(message))
            token_service.record_failure(clean_message(message), reachable=not unreachable)
            self.youtube_args["fetch_pot"] = ["never"]

    def error(self, message: str) -> None: ...


def clean_message(error: BaseException | str) -> str:
    """yt-dlp's own words, without terminal colors."""
    return re.sub(r"\x1b\[[0-9;]*m", "", str(error)).strip().removeprefix("ERROR:").strip()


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


def _browser_cookies(network: NetworkSettings) -> dict[str, Any]:
    browser, profile = split_browser(network.cookies_browser)
    return {"cookiesfrombrowser": (browser, profile, None, None)}


@contextmanager
def _session(
    network: NetworkSettings, cancelled: threading.Event | None = None, **options: Any
) -> Iterator[YoutubeDL]:
    """A yt-dlp instance with the cookies of the browser profile or, failing that, of the file.

    Both are read again each time. yt-dlp writes its cookie jar back on exit, so it works on a
    copy of the file. That keeps the export untouched and lets several downloads run at once.
    """
    logger = _Logger(cancelled)
    logger.youtube_args = {"player_client": PLAYER_CLIENTS}
    if token_service.paused:
        logger.youtube_args["fetch_pot"] = ["never"]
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
        "extractor_args": {
            "youtube": logger.youtube_args,
            "youtubepot-bgutilhttp": {"base_url": [get_config().youtube_pot_url]},
        },
        **options,
    }
    if network.proxy:
        params["proxy"] = network.proxy
    with tempfile.TemporaryDirectory(prefix="dulidan-") as workdir:
        if network.cookies_browser:
            try:
                with YoutubeDL(params | _browser_cookies(network)) as ydl:
                    # Reads the profile now, so that a failure does not surface halfway.
                    ydl.cookiejar  # noqa: B018
            except (CookieLoadError, DownloadError) as error:
                reason = clean_message(error)
                log.warning("yt-dlp: %s", reason)
                if not network.cookies_path:
                    raise Invalid(
                        f"Die Cookies des Browser-Profils sind nicht lesbar: {reason}"
                    ) from error
                network = replace(network, cookies_browser="")
        if network.cookies_browser:
            params |= _browser_cookies(network)
        elif network.cookies_path:
            source = resolve_cookies_path(network.cookies_path)
            if not source.is_file():
                raise Invalid("Die eingestellte Cookie-Datei existiert nicht mehr.")
            params["cookiefile"] = str(shutil.copyfile(source, Path(workdir) / "cookies.txt"))
        with YoutubeDL(params) as ydl:
            yield ydl


def _with_retry[T](
    operation: Callable[[NetworkSettings, bool], T],
    error_type: type[AppError],
    network: NetworkSettings,
    label: str = "YouTube",
) -> T:
    """Run a yt-dlp operation, retrying once with fresh state when the source blocks it.

    For YouTube, fresh state means that the sign-in in the browser profile is renewed first.

    Failures behind a custom proxy say nothing about the source itself, so they are not outages.
    """
    outage = not network.proxy
    keeper = get_keeper(network.cookies_browser) if label == "YouTube" else None
    signed_in = network.has_cookies
    if keeper and keeper.profile.managed:
        signed_in = True
        usable = keeper.ensure(network.proxy)
        profile = f"firefox:{keeper.profile.path}" if usable else ""
        network = replace(network, cookies_browser=profile)
    settings = network
    for refresh in (False, True):
        started = time.time()
        try:
            return operation(settings, refresh)
        except DownloadError as error:
            message = str(error)
            log.warning("yt-dlp: %s", clean_message(error))
            if _BLOCKED.search(message):
                sign_in = keeper is not None and _SIGN_IN.search(message)
                if not refresh:
                    renewed = sign_in and keeper.renew(network.proxy, since=started)
                    settings = network if renewed else network.for_attempt(refresh=True)
                    continue
                problem = keeper.problem if sign_in else None
                if problem or (label == "YouTube" and _BOT_CHECK.search(message)):
                    code = "cookies_expired" if signed_in else "cookies_missing"
                    raise BotCheck(code, outage=outage, detail=problem) from error
                advice = (
                    "Hinterlege in den Einstellungen eine aktuelle cookies.txt oder einen Proxy."
                    if label == "YouTube"
                    else "Versuche es später erneut."
                )
                raise error_type(
                    f"{label} blockiert die Anfrage. {advice}", outage=outage
                ) from error
            if _GONE.search(message):
                gone = error_type(
                    f"Diese {label}-Version ist nicht verfügbar. Wähle eine andere Version."
                )
                gone.gone = True
                raise gone from error
            if _OFFLINE.search(message):
                raise error_type(f"{label} ist gerade nicht erreichbar.", outage=outage) from error
            raise error_type(f"{label}-Fehler: {clean_message(error)[:200]}") from error
    raise AssertionError("unreachable")


def _search(
    prefix: str, query: str, limit: int, network: NetworkSettings, label: str, valid: re.Pattern
) -> list[Video]:
    def run(settings: NetworkSettings, refresh: bool) -> dict[str, Any]:
        with _session(settings, extract_flat=True, skip_download=True) as ydl:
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
            artwork_url=next(
                (image.get("url") for image in reversed(entry.get("thumbnails") or [])), None
            ),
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
    def run(settings: NetworkSettings, refresh: bool) -> Path:
        shutil.rmtree(directory, ignore_errors=True)
        directory.mkdir(parents=True)
        options = {"format": format_selector, "outtmpl": str(directory / "source.%(ext)s")}
        with _session(settings, cancelled, **options) as ydl:
            if refresh:
                ydl.cache.remove()
            ydl.extract_info(url(), download=True)
        files = [f for f in directory.iterdir() if f.stat().st_size > 0]
        if len(files) != 1:
            raise DownloadFailed(f"Der Download von {label} ist unvollständig.")
        return files[0]

    return _with_retry(run, DownloadFailed, network, label)


def sample(
    url: Callable[[], str],
    format_selector: str,
    network: NetworkSettings,
    label: str,
    limit: int,
    statuses: list[int],
    cancelled: threading.Event,
) -> int:
    """Load the beginning of a recording and return how many bytes arrived.

    This takes the same way as a real download and stops it after `limit` bytes. The HTTP status
    of every answer is added to `statuses`.
    """

    def run(settings: NetworkSettings, refresh: bool) -> int:
        loaded = 0

        def stop_when_enough(progress: dict[str, Any]) -> None:
            nonlocal loaded
            loaded = max(loaded, progress.get("downloaded_bytes") or 0)
            if loaded >= limit or cancelled.is_set():
                raise DownloadCancelled

        with tempfile.TemporaryDirectory(prefix="dulidan-") as directory:
            options = {"format": format_selector, "outtmpl": f"{directory}/sample.%(ext)s"}
            hooks = {"progress_hooks": [stop_when_enough]}
            with _session(settings, cancelled, **options, **hooks) as ydl:
                if refresh:
                    ydl.cache.remove()
                request = ydl.urlopen

                def recorded(*args: Any) -> Any:
                    target = args[0] if isinstance(args[0], str) else args[0].url
                    if target.startswith(get_config().youtube_pot_url):
                        # Its answers would pass for those of YouTube.
                        return request(*args)
                    try:
                        response = request(*args)
                    except HTTPError as error:
                        statuses.append(error.status)
                        raise
                    statuses.append(response.status)
                    return response

                ydl.urlopen = recorded
                with suppress(DownloadCancelled):
                    ydl.extract_info(url(), download=True)
        return loaded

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
