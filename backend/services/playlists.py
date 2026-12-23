"""Adding tracks to playlists and to the favorites, a regular playlist that a setting points at."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import Playlist, PlaylistItem, Setting, utcnow
from backend.services.library import write_setting

FAVORITES_KEY = "favorites_playlist_id"
FAVORITES_NAME = "Lieblingssongs"


def append_tracks(db: Session, playlist: Playlist, track_ids: list[int]) -> None:
    last = select(func.max(PlaylistItem.position)).where(PlaylistItem.playlist_id == playlist.id)
    highest = db.scalar(last)
    start = 0 if highest is None else highest + 1
    db.add_all(
        PlaylistItem(
            user_id=playlist.user_id,
            playlist_id=playlist.id,
            track_id=track_id,
            position=start + offset,
        )
        for offset, track_id in enumerate(track_ids)
    )
    playlist.updated_at = utcnow()
    db.flush()


def find_favorites(db: Session, user_id: str) -> Playlist | None:
    setting = db.get(Setting, (user_id, FAVORITES_KEY))
    if setting is None:
        return None
    query = select(Playlist).where(Playlist.id == int(setting.value), Playlist.user_id == user_id)
    return db.scalar(query)


def favorite_ids(db: Session, playlist: Playlist) -> list[int]:
    query = select(PlaylistItem.track_id).where(PlaylistItem.playlist_id == playlist.id)
    return list(db.scalars(query))


def add_favorites(db: Session, user_id: str, track_ids: list[int]) -> Playlist:
    """Tracks that are favorites already stay where they are."""
    playlist = find_favorites(db, user_id)
    if playlist is None:
        playlist = Playlist(user_id=user_id, name=FAVORITES_NAME)
        db.add(playlist)
        db.flush()
        write_setting(db, user_id, FAVORITES_KEY, str(playlist.id))
    known = set(favorite_ids(db, playlist))
    if new := [track_id for track_id in dict.fromkeys(track_ids) if track_id not in known]:
        append_tracks(db, playlist, new)
    return playlist
