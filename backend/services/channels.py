"""Live radio and TV from open directories: Radio Browser and the channel list of iptv-org.

The server only reads the directories. Devices play the streams directly from the broadcaster.
"""

import logging
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal
from urllib.parse import urlparse

import httpx

from backend.errors import NotFound, UpstreamError
from backend.services.resolver import normalize

log = logging.getLogger(__name__)

type Kind = Literal["radio", "tv"]

# Every server has the complete directory, the first one that answers will do.
RADIO_SERVERS = ("de1", "de2", "fi1", "all")
TV_URL = "https://iptv-org.github.io/api"
TV_FILES = ("channels", "streams", "logos", "blocklist")
REFRESH_SECONDS = 24 * 3600
RETRY_SECONDS = 300
MAX_STREAMS = 4


@dataclass(frozen=True)
class Channel:
    kind: Kind
    id: str
    name: str
    # ISO 3166-1, empty if unknown.
    country: str
    logo_url: str | None
    # The best stream first, the others are for when it fails.
    streams: tuple[str, ...]
    hls: bool
    detail: str = ""


def _web_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = urlparse(value.strip())
        return value.strip() if parsed.scheme in ("http", "https") and parsed.hostname else None
    except ValueError:
        return None


def _secure_only(channel: Channel) -> Channel | None:
    """Pages opened with https must not load anything over plain http."""
    streams = tuple(url for url in channel.streams if url.startswith("https:"))
    if not streams:
        return None
    return Channel(**{**vars(channel), "streams": streams})


class RadioDirectory:
    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(timeout=8, transport=transport)
        self._server = 0

    def _get(self, path: str, **params: Any) -> list[dict[str, Any]]:
        for attempt in range(len(RADIO_SERVERS)):
            index = (self._server + attempt) % len(RADIO_SERVERS)
            url = f"https://{RADIO_SERVERS[index]}.api.radio-browser.info/json/{path}"
            try:
                response = self._http.get(url, params=params)
                response.raise_for_status()
                payload = response.json()
            except (httpx.HTTPError, ValueError) as error:
                log.warning("Radio directory %s failed: %s", RADIO_SERVERS[index], error)
                continue
            self._server = index
            return payload
        raise UpstreamError("Das Senderverzeichnis ist gerade nicht erreichbar.")

    @staticmethod
    def _channel(item: dict[str, Any]) -> Channel | None:
        streams = dict.fromkeys(
            url for key in ("url_resolved", "url") if (url := _web_url(item.get(key)))
        )
        if not streams:
            return None
        bitrate = item.get("bitrate") or 0
        tags = [tag.strip() for tag in (item.get("tags") or "").split(",") if tag.strip()]
        return Channel(
            kind="radio",
            id=item["stationuuid"],
            name=" ".join(item["name"].split()) or "Unbenannter Sender",
            country=(item.get("countrycode") or "").upper(),
            logo_url=_web_url(item.get("favicon")),
            streams=tuple(streams),
            hls=bool(item.get("hls")),
            detail=" · ".join([*tags[:3], *([f"{bitrate} kbit/s"] if bitrate else [])]),
        )

    def search(
        self, query: str, country: str, offset: int, limit: int, secure: bool
    ) -> tuple[list[Channel], int | None]:
        filters = {"name": query, "countrycode": country, "is_https": "true" if secure else ""}
        items = self._get(
            "stations/search",
            order="clickcount",
            reverse="true",
            hidebroken="true",
            offset=offset,
            limit=limit,
            **{key: value for key, value in filters.items() if value},
        )
        found = [channel for item in items if (channel := self._channel(item))]
        if secure:
            found = [channel for entry in found if (channel := _secure_only(entry))]
        return found, offset + limit if len(items) == limit else None

    def countries(self) -> dict[str, int]:
        items = self._get("countrycodes", hidebroken="true")
        return {item["name"]: item["stationcount"] for item in items if len(item["name"]) == 2}

    def get(self, channel_id: str) -> Channel:
        for item in self._get(f"stations/byuuid/{channel_id}"):
            if channel := self._channel(item):
                return channel
        raise NotFound("Diesen Sender gibt es nicht mehr.")


def _join_tv(files: dict[str, list[dict[str, Any]]]) -> list[Channel]:
    blocked = {item["channel"] for item in files["blocklist"]}
    logos: dict[str, str] = {}
    for item in files["logos"]:
        if (item.get("in_use") or item["channel"] not in logos) and (url := _web_url(item["url"])):
            logos[item["channel"]] = url
    streams: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in files["streams"]:
        # Browsers cannot send these headers for a stream, so it would never play.
        if item.get("referrer") or item.get("user_agent") or not _web_url(item.get("url")):
            continue
        if item.get("channel") and ".m3u8" in item["url"]:
            streams[item["channel"]].append(item)

    def rank(item: dict[str, Any]) -> tuple[bool, bool, int]:
        labels = item.get("labels") or []
        quality = "".join(c for c in (item.get("quality") or "").split("p")[0] if c.isdigit())
        return "Geo-blocked" in labels, not item["url"].startswith("https:"), -int(quality or 0)

    result = []
    for item in files["channels"]:
        found = streams.get(item["id"])
        if not found or item.get("is_nsfw") or item.get("closed") or item["id"] in blocked:
            continue
        found.sort(key=rank)
        country = (item.get("country") or "").upper()
        notes = [", ".join(name.capitalize() for name in item.get("categories") or [])]
        if "Geo-blocked" in (found[0].get("labels") or []):
            notes.append("nur in manchen Ländern")
        result.append(
            Channel(
                kind="tv",
                id=item["id"],
                name=item["name"],
                country="GB" if country == "UK" else country,
                logo_url=logos.get(item["id"]),
                streams=tuple(dict.fromkeys(s["url"] for s in found))[:MAX_STREAMS],
                hls=True,
                detail=" · ".join(note for note in notes if note),
            )
        )
    return sorted(result, key=lambda channel: channel.name.casefold())


class TvDirectory:
    """The list comes as a few files, which are loaded once a day and searched in memory."""

    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = httpx.Client(timeout=30, transport=transport)
        self._clock = clock
        self._lock = threading.Lock()
        self._channels: list[Channel] = []
        self._names: list[str] = []
        self._load_at = float("-inf")

    def _all(self) -> list[tuple[Channel, str]]:
        with self._lock:
            now = self._clock()
            if now >= self._load_at:
                try:
                    files = {name: self._load(name) for name in TV_FILES}
                    self._channels = _join_tv(files)
                    self._names = [normalize(channel.name) for channel in self._channels]
                    self._load_at = now + REFRESH_SECONDS
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
                    log.warning("TV directory failed: %s", error)
                    if not self._channels:
                        raise UpstreamError(
                            "Das Senderverzeichnis ist gerade nicht erreichbar."
                        ) from error
                    # The old list still works.
                    self._load_at = now + RETRY_SECONDS
            return list(zip(self._channels, self._names, strict=True))

    def _load(self, name: str) -> list[dict[str, Any]]:
        response = self._http.get(f"{TV_URL}/{name}.json")
        response.raise_for_status()
        return response.json()

    def search(
        self, query: str, country: str, offset: int, limit: int, secure: bool
    ) -> tuple[list[Channel], int | None]:
        words = normalize(query).split()
        found = [
            channel
            for channel, name in self._all()
            if (not country or channel.country == country) and all(word in name for word in words)
        ]
        if secure:
            found = [channel for entry in found if (channel := _secure_only(entry))]
        end = offset + limit
        return found[offset:end], end if end < len(found) else None

    def countries(self) -> dict[str, int]:
        return dict(Counter(channel.country for channel, _ in self._all() if channel.country))

    def get(self, channel_id: str) -> Channel:
        for channel, _ in self._all():
            if channel.id == channel_id:
                return channel
        raise NotFound("Diesen Sender gibt es nicht mehr.")


@lru_cache
def get_directories() -> dict[str, RadioDirectory | TvDirectory]:
    return {"radio": RadioDirectory(), "tv": TvDirectory()}
