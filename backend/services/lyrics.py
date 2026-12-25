"""Song lyrics from the open database LRCLIB."""

import logging
import re
import threading
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import httpx

from backend.errors import UpstreamError
from backend.services.resolver import normalize

log = logging.getLogger(__name__)

API_URL = "https://lrclib.net/api"
# Times written for a recording of another length do not fit.
TOLERANCE_SECONDS = 3
CACHE_SIZE = 1000

_STAMP = re.compile(r"\[(\d+):(\d{1,2}(?:[.:]\d+)?)\]")
_ADDITION = re.compile(r"\s*[(\[][^)\]]*[)\]]|\s+-\s+.*$")


@dataclass(frozen=True)
class Line:
    text: str
    # Seconds from the start, missing if the lyrics have no times.
    time: float | None = None


@dataclass(frozen=True)
class Lyrics:
    synced: bool
    instrumental: bool
    lines: tuple[Line, ...]


def parse_synced(text: str) -> tuple[Line, ...]:
    """Read the LRC format, in which a repeated line can have several times."""
    lines = []
    for row in text.splitlines():
        stamps = _STAMP.findall(row)
        words = _STAMP.sub("", row).strip()
        for minutes, seconds in stamps:
            time = int(minutes) * 60 + float(seconds.replace(":", "."))
            lines.append(Line(words, time))
    return tuple(sorted(lines, key=lambda line: line.time or 0))


def _plain_title(title: str) -> str:
    return _ADDITION.sub("", title).strip() or title


def _read(item: dict[str, Any], seconds: float) -> Lyrics | None:
    fits = abs((item.get("duration") or 0) - seconds) <= TOLERANCE_SECONDS
    if fits and (lines := parse_synced(item.get("syncedLyrics") or "")):
        return Lyrics(synced=True, instrumental=False, lines=lines)
    text = (item.get("plainLyrics") or "").strip()
    if not text:
        text = "\n".join(line.text for line in parse_synced(item.get("syncedLyrics") or "")).strip()
    if text:
        lines = tuple(Line(row.strip()) for row in text.splitlines())
        return Lyrics(synced=False, instrumental=False, lines=lines)
    if item.get("instrumental") and fits:
        return Lyrics(synced=False, instrumental=True, lines=())
    return None


class LyricsDirectory:
    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(timeout=10, transport=transport)
        self._lock = threading.Lock()
        self._known: dict[tuple[str, str, int], Lyrics | None] = {}

    def _get(self, path: str, **params: Any) -> Any:
        """The answer, or None if there is no entry."""
        try:
            response = self._http.get(f"{API_URL}/{path}", params=params)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            log.warning("Lyrics request failed: %s", error)
            raise UpstreamError("Die Songtexte sind gerade nicht erreichbar.") from error

    def find(self, title: str, artist: str, duration_ms: int) -> Lyrics | None:
        key = (title, artist, duration_ms)
        with self._lock:
            if key in self._known:
                return self._known[key]
        found = self._find(title, artist, duration_ms / 1000)
        with self._lock:
            if len(self._known) >= CACHE_SIZE:
                self._known.pop(next(iter(self._known)))
            self._known[key] = found
        return found

    def _find(self, title: str, artist: str, seconds: float) -> Lyrics | None:
        main_artist = artist.split(", ")[0]
        exact = None
        if 1 <= seconds <= 3600:
            item = self._get(
                "get", track_name=title, artist_name=main_artist, duration=round(seconds)
            )
            exact = _read(item, seconds) if item else None
            if exact and (exact.synced or exact.instrumental):
                return exact

        wanted = normalize(_plain_title(title))
        names = {normalize(name) for name in (artist, *artist.split(", "))}
        found = self._get("search", track_name=_plain_title(title), artist_name=main_artist) or []
        matches = [
            lyrics
            for item in found
            if normalize(_plain_title(item.get("trackName") or "")) == wanted
            and any(
                f" {name} " in f" {normalize(item.get('artistName') or '')} "
                for name in names
                if name
            )
            and (lyrics := _read(item, seconds))
        ]
        timed = next((lyrics for lyrics in matches if lyrics.synced), None)
        words = next((lyrics for lyrics in matches if lyrics.lines), None)
        return timed or exact or words or next(iter(matches), None)


@lru_cache
def get_lyrics() -> LyricsDirectory:
    return LyricsDirectory()
