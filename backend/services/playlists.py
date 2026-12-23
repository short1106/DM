"""Adding tracks to playlists and to the favorites, a regular playlist that a setting points at."""

from sqlalchemy import delete, func, select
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


def track_ids_of(db: Session, playlist: Playlist) -> list[int]:
    query = select(PlaylistItem.track_id).where(PlaylistItem.playlist_id == playlist.id)
    return list(db.scalars(query.order_by(PlaylistItem.position)))


def add_favorites(db: Session, user_id: str, track_ids: list[int]) -> Playlist:
    """Tracks that are favorites already stay where they are."""
    playlist = find_favorites(db, user_id)
    if playlist is None:
        playlist = Playlist(user_id=user_id, name=FAVORITES_NAME)
        db.add(playlist)
        db.flush()
        write_setting(db, user_id, FAVORITES_KEY, str(playlist.id))
    known = set(track_ids_of(db, playlist))
    if new := [track_id for track_id in dict.fromkeys(track_ids) if track_id not in known]:
        append_tracks(db, playlist, new)
    return playlist


def fill_playlist(
    db: Session, user_id: str, name: str, track_ids: list[int], taken: set[int]
) -> Playlist:
    """Bring a playlist up to date, or create it if there is none of that name.

    Importing again completes a playlist this way instead of doubling it. `taken` holds the
    playlists that belong to another list of the same import.
    """
    query = (
        select(Playlist)
        .where(Playlist.user_id == user_id, Playlist.name == name, Playlist.id.not_in(taken))
        .order_by(Playlist.id.desc())
    )
    favorites = find_favorites(db, user_id)
    playlist = next(
        (p for p in db.scalars(query) if favorites is None or p.id != favorites.id), None
    )
    if playlist is None:
        playlist = Playlist(user_id=user_id, name=name)
        db.add(playlist)
        db.flush()
        append_tracks(db, playlist, track_ids)
        return playlist
    present = set(track_ids_of(db, playlist))
    if present <= set(track_ids):
        # Nothing was added by hand, so the order of the file can be restored as well.
        db.execute(delete(PlaylistItem).where(PlaylistItem.playlist_id == playlist.id))
        append_tracks(db, playlist, track_ids)
    elif new := [track_id for track_id in track_ids if track_id not in present]:
        append_tracks(db, playlist, new)
    return playlist
