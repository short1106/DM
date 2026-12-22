from fastapi import APIRouter
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from backend.auth import CurrentUser
from backend.deps import Db, Metadata
from backend.errors import Conflict, NotFound
from backend.models import Playlist, PlaylistItem, Setting, Track, utcnow
from backend.schemas import (
    FavoritesOut,
    PlaylistCreate,
    PlaylistDetail,
    PlaylistItemsAdd,
    PlaylistOut,
    PlaylistReorder,
    PlaylistUpdate,
)
from backend.services.library import (
    get_track,
    require_tracks,
    upsert_tracks,
    write_setting,
)
from backend.services.ratelimit import playlist_limit

router = APIRouter(prefix="/api", tags=["playlists"])

FAVORITES_KEY = "favorites_playlist_id"
FAVORITES_NAME = "Lieblingssongs"


def _owned(db: Session, user_id: str, playlist_id: int) -> Playlist:
    query = select(Playlist).where(Playlist.id == playlist_id, Playlist.user_id == user_id)
    playlist = db.scalar(query)
    if playlist is None:
        raise NotFound("Diese Playlist gibt es nicht.")
    return playlist


def _items(db: Session, playlist: Playlist) -> list[PlaylistItem]:
    query = (
        select(PlaylistItem)
        .where(PlaylistItem.playlist_id == playlist.id, PlaylistItem.user_id == playlist.user_id)
        .order_by(PlaylistItem.position)
    )
    return list(db.scalars(query))


def _detail(db: Session, playlist: Playlist) -> PlaylistDetail:
    items = _items(db, playlist)
    fallback = items[0].track.cover_url if items else None
    return PlaylistDetail(
        id=playlist.id,
        name=playlist.name,
        description=playlist.description,
        source=playlist.source,
        source_id=playlist.source_id,
        spotify_id=playlist.spotify_id,
        cover_url=playlist.cover_url or fallback,
        created_at=playlist.created_at,
        updated_at=playlist.updated_at,
        track_count=len(items),
        items=items,
    )


def _append(db: Session, playlist: Playlist, track_ids: list[int]) -> None:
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


@router.get("/playlists")
def list_playlists(user: CurrentUser, db: Db) -> list[PlaylistOut]:
    count = (
        select(func.count())
        .where(PlaylistItem.playlist_id == Playlist.id)
        .correlate(Playlist)
        .scalar_subquery()
    )
    first_cover = (
        select(Track.cover_url)
        .join(PlaylistItem, PlaylistItem.track_id == Track.id)
        .where(PlaylistItem.playlist_id == Playlist.id)
        .order_by(PlaylistItem.position)
        .limit(1)
        .correlate(Playlist)
        .scalar_subquery()
    )
    rows = db.execute(
        select(Playlist, count, first_cover)
        .where(Playlist.user_id == user.id)
        .order_by(func.lower(Playlist.name), Playlist.id)
    )
    return [
        PlaylistOut(
            id=playlist.id,
            name=playlist.name,
            description=playlist.description,
            source=playlist.source,
            source_id=playlist.source_id,
            spotify_id=playlist.spotify_id,
            cover_url=playlist.cover_url or cover,
            created_at=playlist.created_at,
            updated_at=playlist.updated_at,
            track_count=total,
        )
        for playlist, total, cover in rows
    ]


@router.post("/playlists", status_code=201, dependencies=[playlist_limit])
def create_playlist(body: PlaylistCreate, user: CurrentUser, db: Db) -> PlaylistDetail:
    playlist = Playlist(user_id=user.id, name=body.name, description=body.description)
    db.add(playlist)
    db.flush()
    return _detail(db, playlist)


@router.get("/playlists/{playlist_id}")
def read_playlist(playlist_id: int, user: CurrentUser, db: Db) -> PlaylistDetail:
    return _detail(db, _owned(db, user.id, playlist_id))


@router.patch("/playlists/{playlist_id}", dependencies=[playlist_limit])
def update_playlist(
    playlist_id: int, body: PlaylistUpdate, user: CurrentUser, db: Db
) -> PlaylistDetail:
    playlist = _owned(db, user.id, playlist_id)
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(playlist, key, value)
    db.flush()
    return _detail(db, playlist)


@router.delete("/playlists/{playlist_id}", status_code=204, dependencies=[playlist_limit])
def delete_playlist(playlist_id: int, user: CurrentUser, db: Db) -> None:
    db.delete(_owned(db, user.id, playlist_id))


@router.post("/playlists/{playlist_id}/items", status_code=201, dependencies=[playlist_limit])
def add_items(
    playlist_id: int, body: PlaylistItemsAdd, user: CurrentUser, db: Db
) -> PlaylistDetail:
    playlist = _owned(db, user.id, playlist_id)
    require_tracks(db, body.track_ids)
    _append(db, playlist, body.track_ids)
    return _detail(db, playlist)


@router.delete(
    "/playlists/{playlist_id}/items/{item_id}", status_code=204, dependencies=[playlist_limit]
)
def remove_item(playlist_id: int, item_id: int, user: CurrentUser, db: Db) -> None:
    playlist = _owned(db, user.id, playlist_id)
    removed = db.execute(
        delete(PlaylistItem).where(
            PlaylistItem.id == item_id,
            PlaylistItem.playlist_id == playlist.id,
            PlaylistItem.user_id == user.id,
        )
    )
    if not removed.rowcount:
        raise NotFound("Dieser Titel ist nicht mehr in der Playlist.")
    playlist.updated_at = utcnow()


@router.put("/playlists/{playlist_id}/reorder", dependencies=[playlist_limit])
def reorder_items(
    playlist_id: int, body: PlaylistReorder, user: CurrentUser, db: Db
) -> PlaylistDetail:
    """Takes the complete list of item IDs in their new order."""
    playlist = _owned(db, user.id, playlist_id)
    current = [item.id for item in _items(db, playlist)]
    if sorted(current) != sorted(body.item_ids):
        raise Conflict("Die Playlist wurde inzwischen geändert. Lade sie neu.")
    if body.item_ids:
        db.execute(
            update(PlaylistItem),
            [{"id": item_id, "position": index} for index, item_id in enumerate(body.item_ids)],
        )
        db.expire_all()
    playlist.updated_at = utcnow()
    db.flush()
    return _detail(db, playlist)


@router.post("/playlists/{reference}/import", status_code=201, dependencies=[playlist_limit])
def import_playlist(reference: str, user: CurrentUser, db: Db, catalog: Metadata) -> PlaylistDetail:
    """Copy a public Deezer playlist or a Spotify playlist of the linked account.

    Every import creates a new, independent playlist.
    """
    source = catalog.playlist(reference, user.id)
    tracks = upsert_tracks(db, source.tracks)
    playlist = Playlist(
        user_id=user.id,
        name=source.name[:200] or "Importierte Playlist",
        description=source.description[:1000],
        source=source.source,
        source_id=source.source_id,
        spotify_id=source.source_id if source.source == "spotify" else None,
        cover_url=source.cover_url,
    )
    db.add(playlist)
    db.flush()
    _append(db, playlist, [track.id for track in tracks])
    return _detail(db, playlist)


# --- Favorites: a regular playlist that the user's settings point at ---------------------------


def _favorites(db: Session, user_id: str) -> Playlist | None:
    setting = db.get(Setting, (user_id, FAVORITES_KEY))
    if setting is None:
        return None
    query = select(Playlist).where(Playlist.id == int(setting.value), Playlist.user_id == user_id)
    return db.scalar(query)


def _favorites_out(db: Session, playlist: Playlist | None) -> FavoritesOut:
    if playlist is None:
        return FavoritesOut(playlist_id=None, track_ids=[])
    query = select(PlaylistItem.track_id).where(PlaylistItem.playlist_id == playlist.id)
    return FavoritesOut(playlist_id=playlist.id, track_ids=list(db.scalars(query)))


@router.get("/favorites")
def read_favorites(user: CurrentUser, db: Db) -> FavoritesOut:
    return _favorites_out(db, _favorites(db, user.id))


@router.put("/favorites/{track_id}", dependencies=[playlist_limit])
def add_favorite(track_id: int, user: CurrentUser, db: Db) -> FavoritesOut:
    get_track(db, track_id)
    playlist = _favorites(db, user.id)
    if playlist is None:
        playlist = Playlist(user_id=user.id, name=FAVORITES_NAME)
        db.add(playlist)
        db.flush()
        write_setting(db, user.id, FAVORITES_KEY, str(playlist.id))
    if track_id not in _favorites_out(db, playlist).track_ids:
        _append(db, playlist, [track_id])
    return _favorites_out(db, playlist)


@router.delete("/favorites/{track_id}", dependencies=[playlist_limit])
def remove_favorite(track_id: int, user: CurrentUser, db: Db) -> FavoritesOut:
    playlist = _favorites(db, user.id)
    if playlist is not None:
        db.execute(
            delete(PlaylistItem).where(
                PlaylistItem.playlist_id == playlist.id, PlaylistItem.track_id == track_id
            )
        )
    return _favorites_out(db, playlist)
