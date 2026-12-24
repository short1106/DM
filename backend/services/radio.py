"""Live radio from the open directory Radio Browser.

The server only reads the directory. Devices play the streams directly from the broadcaster.
"""

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Any
from urllib.parse import urlparse

import httpx

from backend.errors import NotFound, UpstreamError

log = logging.getLogger(__name__)

# Every server has the complete directory, the first one that answers will do.
SERVERS = ("de1", "de2", "fi1", "all")


@dataclass(frozen=True)
class Station:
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


def _secure_only(station: Station) -> Station | None:
    """Pages opened with https must not load anything over plain http."""
    streams = tuple(url for url in station.streams if url.startswith("https:"))
    if not streams:
        return None
    return Station(**{**vars(station), "streams": streams})


class RadioDirectory:
    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(timeout=8, transport=transport)
        self._server = 0

    def _get(self, path: str, **params: Any) -> list[dict[str, Any]]:
        for attempt in range(len(SERVERS)):
            index = (self._server + attempt) % len(SERVERS)
            url = f"https://{SERVERS[index]}.api.radio-browser.info/json/{path}"
            try:
                response = self._http.get(url, params=params)
                response.raise_for_status()
                payload = response.json()
            except (httpx.HTTPError, ValueError) as error:
                log.warning("Radio directory %s failed: %s", SERVERS[index], error)
                continue
            self._server = index
            return payload
        raise UpstreamError("Das Senderverzeichnis ist gerade nicht erreichbar.")

    @staticmethod
    def _station(item: dict[str, Any]) -> Station | None:
        streams = dict.fromkeys(
            url for key in ("url_resolved", "url") if (url := _web_url(item.get(key)))
        )
        if not streams:
            return None
        bitrate = item.get("bitrate") or 0
        tags = [tag.strip() for tag in (item.get("tags") or "").split(",") if tag.strip()]
        return Station(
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
    ) -> tuple[list[Station], int | None]:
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
        found = [station for item in items if (station := self._station(item))]
        if secure:
            found = [station for entry in found if (station := _secure_only(entry))]
        return found, offset + limit if len(items) == limit else None

    def countries(self) -> dict[str, int]:
        items = self._get("countrycodes", hidebroken="true")
        return {item["name"]: item["stationcount"] for item in items if len(item["name"]) == 2}

    def get(self, station_id: str) -> Station:
        for item in self._get(f"stations/byuuid/{station_id}"):
            if station := self._station(item):
                return station
        raise NotFound("Diesen Sender gibt es nicht mehr.")


@lru_cache
def get_radio() -> RadioDirectory:
    return RadioDirectory()
