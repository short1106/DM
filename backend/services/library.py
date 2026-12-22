"""Shared database helpers: track upserts and per-user settings."""

import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.config import get_config
from backend.errors import Invalid, NotFound
from backend.models import Setting, Track
from backend.services.spotify import SpotifyClient

DEFAULT_SETTINGS = {
    "cookies_path": "",
    "proxy": "",
    "prefetch_count": "2",
    "audio_format": "auto",
}
AUDIO_FORMATS = ("auto", "opus", "aac")
MAX_PREFETCH = 10
_PROXY_SCHEMES = {"http", "https", "socks4", "socks5", "socks5h"}


def cover_of(images: list[dict[str, Any]] | None, target: int = 300) -> str | None:
    """Pick the smallest image that is still at least `target` pixels wide."""
    images = images or []
    large_enough = [i for i in images if (i.get("width") or 0) >= target]
    if large_enough:
        return min(large_enough, key=lambda i: i["width"])["url"]
    return images[0]["url"] if images else None


def upsert_tracks(
    db: Session, items: list[dict[str, Any]], album: dict[str, Any] | None = None
) -> list[Track]:
    """Store Spotify tracks and return the rows in the order of `items`.

    Tracks inside an album response carry no album object, so it can be passed in.
    """
    items = [item for item in items if item.get("id")]
    if not items:
        return []
    rows: dict[str, dict[str, Any]] = {}
    for item in items:
        source = album or item.get("album") or {}
        rows[item["id"]] = {
            "spotify_id": item["id"],
            "isrc": (item.get("external_ids") or {}).get("isrc"),
            "title": item["name"],
            "artist": ", ".join(artist["name"] for artist in item["artists"]),
            "album": source.get("name") or "",
            "duration_ms": item["duration_ms"],
            "cover_url": cover_of(source.get("images")),
        }
    values = list(rows.values())
    found: dict[str, Track] = {}
    for start in range(0, len(values), 100):
        chunk = values[start : start + 100]
        statement = insert(Track).values(chunk)
        new = statement.excluded
        db.execute(
            statement.on_conflict_do_update(
                index_elements=[Track.spotify_id],
                set_={
                    # Album listings omit the ISRC, never overwrite a known one with NULL.
                    "isrc": func.coalesce(new.isrc, Track.isrc),
                    "title": new.title,
                    "artist": new.artist,
                    "album": new.album,
                    "duration_ms": new.duration_ms,
                    "cover_url": func.coalesce(new.cover_url, Track.cover_url),
                },
            )
        )
        ids = [row["spotify_id"] for row in chunk]
        query = select(Track).where(Track.spotify_id.in_(ids))
        for track in db.scalars(query.execution_options(populate_existing=True)):
            found[track.spotify_id] = track
    return [found[item["id"]] for item in items]


def get_track(db: Session, track_id: int) -> Track:
    track = db.get(Track, track_id)
    if track is None:
        raise NotFound("Dieser Titel ist nicht bekannt.")
    return track


def require_tracks(db: Session, track_ids: list[int]) -> None:
    """Raise unless every ID refers to a stored track."""
    wanted = list(set(track_ids))
    known = 0
    for start in range(0, len(wanted), 500):
        chunk = wanted[start : start + 500]
        known += db.scalar(select(func.count()).where(Track.id.in_(chunk))) or 0
    if known != len(wanted):
        raise NotFound("Mindestens ein Titel ist nicht bekannt.")


def get_track_by_any_id(db: Session, spotify: SpotifyClient, track_id: str) -> Track:
    """Look a track up by local ID, or by Spotify ID (fetching it when it is new)."""
    if track_id.isdigit() and len(track_id) < 19:
        return get_track(db, int(track_id))
    track = db.scalar(select(Track).where(Track.spotify_id == track_id))
    return track or upsert_tracks(db, [spotify.track(track_id)])[0]


# --- Settings -------------------------------------------------------------------------------


def read_settings(db: Session, user_id: str) -> dict[str, str]:
    rows = db.scalars(select(Setting).where(Setting.user_id == user_id))
    stored = {row.key: row.value for row in rows if row.key in DEFAULT_SETTINGS}
    return DEFAULT_SETTINGS | stored


def write_setting(db: Session, user_id: str, key: str, value: str) -> None:
    db.execute(
        insert(Setting)
        .values(user_id=user_id, key=key, value=value)
        .on_conflict_do_update(index_elements=["user_id", "key"], set_={"value": value})
    )


def resolve_cookies_path(value: str) -> Path:
    """Map a setting to a file, confined to the cookies directory of the server."""
    base = get_config().cookies_dir.resolve()
    path = (base / value).resolve()
    if not path.is_relative_to(base) or path == base:
        raise Invalid(f"Die Cookie-Datei muss im Ordner {base} liegen.")
    return path


def validate_settings(values: dict[str, str]) -> None:
    if cookies := values.get("cookies_path"):
        path = resolve_cookies_path(cookies)
        if not path.is_file():
            raise Invalid(f"Die Cookie-Datei {path.name} wurde nicht gefunden.")
    if proxy := values.get("proxy"):
        parsed = urlparse(proxy)
        if parsed.scheme not in _PROXY_SCHEMES or not parsed.hostname:
            raise Invalid("Der Proxy muss eine Adresse wie socks5://host:1080 sein.")
    if "prefetch_count" in values:
        count = values["prefetch_count"]
        if not re.fullmatch(r"\d{1,2}", count) or int(count) > MAX_PREFETCH:
            raise Invalid(f"Es können 0 bis {MAX_PREFETCH} Titel vorausgeladen werden.")
    if values.get("audio_format", "auto") not in AUDIO_FORMATS:
        raise Invalid("Dieses Audioformat gibt es nicht.")
