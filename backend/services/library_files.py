"""Reads the files in which people take their music along from Spotify.

These are the ZIP of Spotify's own data export (`YourLibrary.json`, `Playlist1.json`) and CSV
files of export tools, one by one or in a ZIP.
"""

import csv
import io
import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from backend.errors import Invalid
from backend.services.playlists import FAVORITES_NAME
from backend.services.resolver import normalize

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_FILE_BYTES = 40 * 1024 * 1024
MAX_FILES = 1000
MAX_ENTRIES = 20_000

_TRACK_URI = re.compile(r"(?:spotify:track:|spotify\.com/(?:[\w-]+/)?track/)([A-Za-z0-9]{22})\b")
_FAVORITE_NAMES = {"liked", "liked songs", "lieblingssongs", "favorites", "favourites"}
_COLUMNS = {
    "title": ("track name", "title", "name", "titel"),
    "artist": ("artist name s", "artist name", "artist", "artists", "interpret"),
    "album": ("album name", "album"),
    "duration": ("track duration ms", "duration ms"),
    "isrc": ("isrc",),
    "uri": ("track uri", "spotify uri", "uri", "track url", "spotify url"),
    "playlist": ("playlist name", "playlist"),
}


@dataclass(frozen=True)
class Entry:
    title: str
    # The main artist comes first.
    artists: tuple[str, ...]
    album: str = ""
    duration_ms: int | None = None
    isrc: str | None = None
    spotify_id: str | None = None


@dataclass(frozen=True)
class TrackList:
    name: str
    is_favorites: bool
    entries: list[Entry]


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _spotify_id(uri: Any) -> str | None:
    match = _TRACK_URI.search(_text(uri))
    return match[1] if match else None


def _entry(title: Any, artist: Any, album: Any, uri: Any) -> list[Entry]:
    """Empty for podcasts and files of one's own, which have no artist or title."""
    if not _text(title) or not _text(artist):
        return []
    return [Entry(_text(title), (_text(artist),), _text(album), spotify_id=_spotify_id(uri))]


def _read_json(data: bytes) -> list[TrackList]:
    try:
        content = json.loads(data)
    except ValueError as error:
        raise Invalid("Die Datei ist beschädigt und lässt sich nicht lesen.") from error
    if not isinstance(content, dict):
        return []
    lists = []
    liked = [
        entry
        for item in _dicts(content.get("tracks"))
        for entry in _entry(
            item.get("track"), item.get("artist"), item.get("album"), item.get("uri")
        )
    ]
    if liked:
        lists.append(TrackList(FAVORITES_NAME, True, liked))
    for playlist in _dicts(content.get("playlists")):
        entries = []
        for item in _dicts(playlist.get("items")):
            track = item.get("track")
            if isinstance(track, dict):
                entries += _entry(
                    track.get("trackName"),
                    track.get("artistName"),
                    track.get("albumName"),
                    track.get("trackUri"),
                )
        lists.append(TrackList(_text(playlist.get("name")) or "Playlist", False, entries))
    return lists


def _split_artists(text: str) -> tuple[str, ...]:
    separator = ";" if ";" in text else ","
    names = [name.strip() for name in text.split(separator) if name.strip()]
    # "Tyler, The Creator" is one artist, so the complete text counts as a name as well.
    return tuple(dict.fromkeys((*names, text)))


def _read_csv(data: bytes, name: str) -> list[TrackList]:
    text = data.decode("utf-8-sig", errors="replace")
    header = text.partition("\n")[0]
    delimiter = max(",;\t", key=header.count)
    rows = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        titles = [normalize(column) for column in next(rows, [])]
        index = {
            field: next((titles.index(n) for n in names if n in titles), None)
            for field, names in _COLUMNS.items()
        }
        if index["title"] is None or index["artist"] is None:
            return []
        lists: dict[str, list[Entry]] = {}
        for row in rows:

            def cell(field: str, row: list[str] = row) -> str:
                position = index[field]
                return row[position].strip() if position is not None and position < len(row) else ""

            if not cell("title") or not cell("artist"):
                continue
            duration = cell("duration")
            lists.setdefault(cell("playlist") or name, []).append(
                Entry(
                    cell("title"),
                    _split_artists(cell("artist")),
                    cell("album"),
                    int(duration) if duration.isdecimal() and len(duration) < 10 else None,
                    cell("isrc").upper() or None,
                    _spotify_id(cell("uri")),
                )
            )
    except csv.Error as error:
        raise Invalid("Die CSV-Datei ist beschädigt und lässt sich nicht lesen.") from error
    return [
        TrackList(title, normalize(title) in _FAVORITE_NAMES, entries)
        for title, entries in lists.items()
    ]


def _read_file(path: str, data: bytes) -> list[TrackList]:
    file = PurePosixPath(path.replace("\\", "/"))
    if data.lstrip(b"\xef\xbb\xbf \r\n\t")[:1] == b"{":
        return _read_json(data)
    return _read_csv(data, file.stem.replace("_", " ").strip() or "Playlist")


def _read_zip(data: bytes) -> list[TrackList]:
    lists = []
    total = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            # The export also holds the listening history and personal data, which stay unread.
            wanted = [
                info
                for info in archive.infolist()
                if re.fullmatch(
                    r"(playlist\d*|yourlibrary\d*)\.json|(?!\._).*\.csv",
                    PurePosixPath(info.filename).name,
                    re.IGNORECASE,
                )
            ]
            if len(wanted) > MAX_FILES:
                raise Invalid("In der ZIP-Datei sind zu viele Dateien.")
            for info in wanted:
                with archive.open(info) as file:
                    content = file.read(MAX_FILE_BYTES - total + 1)
                total += len(content)
                if total > MAX_FILE_BYTES:
                    raise Invalid("Die ZIP-Datei ist entpackt zu groß.")
                lists += _read_file(info.filename, content)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError, EOFError) as error:
        raise Invalid("Die ZIP-Datei ist beschädigt oder verschlüsselt.") from error
    return lists


def read_library(name: str, data: bytes) -> list[TrackList]:
    """Everything with tracks in it, favorites first."""
    found = _read_zip(data) if data.startswith(b"PK") else _read_file(name, data)
    lists = [entry for entry in found if entry.entries]
    if not lists:
        raise Invalid(
            "In dieser Datei sind keine Playlists. Nimm die ZIP-Datei mit den Kontodaten von "
            "Spotify oder eine CSV-Datei."
        )
    if sum(len(entry.entries) for entry in lists) > MAX_ENTRIES:
        raise Invalid(f"Mehr als {MAX_ENTRIES} Titel auf einmal gehen nicht.")
    return sorted(lists, key=lambda entry: not entry.is_favorites)
