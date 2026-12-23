"""Shared database helpers: track upserts and per-user settings."""

import re
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import func, select, tuple_
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.config import get_config, split_names
from backend.errors import Invalid, NotFound
from backend.metadata import Catalog, TrackMeta
from backend.models import Setting, Track, User

SETTING_KEYS = (
    "cookies_browser",
    "cookies_path",
    "proxy",
    "prefetch_count",
    "audio_format",
    "audio_chain",
)
# These decide what the server connects to and with whose account, so only admins set them.
NETWORK_KEYS = ("cookies_browser", "cookies_path", "proxy")
BROWSERS = ("firefox", "chrome", "chromium", "brave", "edge", "opera", "vivaldi", "whale", "safari")
AUDIO_SOURCES = ("youtube", "soundcloud")
AUDIO_FORMATS = ("auto", "opus", "aac")
MAX_PREFETCH = 10
_PROXY_SCHEMES = {"http", "https", "socks4", "socks5", "socks5h"}


def upsert_tracks(db: Session, items: list[TrackMeta]) -> list[Track]:
    """Store catalogue tracks and return the rows in the order of `items`."""
    if not items:
        return []
    rows = {
        (item.source, item.source_id): {
            "source": item.source,
            "source_id": item.source_id,
            "spotify_id": item.source_id if item.source == "spotify" else None,
            "isrc": item.isrc,
            "title": item.title,
            "artist": item.artist,
            "album": item.album,
            "duration_ms": item.duration_ms,
            "cover_url": item.cover_url,
        }
        for item in items
    }
    values = list(rows.values())
    found: dict[tuple[str, str], Track] = {}
    for start in range(0, len(values), 100):
        chunk = values[start : start + 100]
        statement = insert(Track).values(chunk)
        new = statement.excluded
        db.execute(
            statement.on_conflict_do_update(
                index_elements=[Track.source, Track.source_id],
                set_={
                    # Album listings omit the ISRC, never overwrite a known one with NULL.
                    "isrc": func.coalesce(new.isrc, Track.isrc),
                    "title": new.title,
                    "artist": new.artist,
                    "album": new.album,
                    # Zero means unknown.
                    "duration_ms": func.coalesce(
                        func.nullif(new.duration_ms, 0), Track.duration_ms
                    ),
                    "cover_url": func.coalesce(new.cover_url, Track.cover_url),
                },
            )
        )
        keys = [(row["source"], row["source_id"]) for row in chunk]
        query = select(Track).where(tuple_(Track.source, Track.source_id).in_(keys))
        for track in db.scalars(query.execution_options(populate_existing=True)):
            found[track.source, track.source_id] = track
    return [found[item.source, item.source_id] for item in items]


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


def get_track_by_any_id(db: Session, catalog: Catalog, ref: str) -> Track:
    """Look a track up by local ID, or by catalogue ID such as `deezer:3135556`."""
    if ref.isdecimal() and len(ref) < 19:
        return get_track(db, int(ref))
    return upsert_tracks(db, [catalog.track(ref)])[0]


# --- Settings -------------------------------------------------------------------------------


def default_settings() -> dict[str, str]:
    # Files from earlier versions can name sources that no longer exist.
    chain = [name for name in split_names(get_config().audio_chain) if name in AUDIO_SOURCES]
    return {
        "cookies_browser": "",
        "cookies_path": "",
        "proxy": "",
        "prefetch_count": "2",
        "audio_format": "auto",
        "audio_chain": ",".join(chain or AUDIO_SOURCES),
    }


def read_settings(db: Session, user_id: str) -> dict[str, str]:
    rows = db.scalars(select(Setting).where(Setting.user_id == user_id))
    stored = {row.key: row.value for row in rows if row.key in SETTING_KEYS}
    return default_settings() | stored


def read_network_settings(db: Session) -> dict[str, str]:
    """Cookies and proxy of the server, as entered by whichever admin has set them."""
    rows = db.execute(
        select(Setting.key, Setting.value)
        .join(User, User.id == Setting.user_id)
        .where(User.role == "admin", Setting.key.in_(NETWORK_KEYS), Setting.value != "")
        .order_by(User.created_at.desc(), User.id)
    )
    # Later rows win, so the longest-standing admin has the final say.
    return {"cookies_path": "", "proxy": ""} | {key: value for key, value in rows}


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


def split_browser(value: str) -> tuple[str, str | None]:
    """Take `BROWSER` or `BROWSER:PROFILE` apart. The profile is a name or a directory."""
    browser, _, profile = value.partition(":")
    return browser.strip().lower(), profile.strip() or None


def validate_settings(values: dict[str, str]) -> None:
    if value := values.get("cookies_browser"):
        browser, profile = split_browser(value)
        if browser not in BROWSERS:
            raise Invalid(f"Mögliche Browser sind: {', '.join(BROWSERS)}.")
        if profile and "/" in profile and not Path(profile).is_dir():
            raise Invalid(f"Der Profilordner {profile} wurde auf dem Server nicht gefunden.")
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
    if "audio_chain" in values:
        names = split_names(values["audio_chain"])
        if not names or len(set(names)) != len(names) or not set(names) <= set(AUDIO_SOURCES):
            raise Invalid(f"Mögliche Audioquellen sind: {', '.join(AUDIO_SOURCES)}.")
