"""Database schema.

`tracks` and the audio cache are shared by all users. Every other table is owned
by a user and carries `user_id`.
"""

from datetime import UTC, datetime

from sqlalchemy import Float, ForeignKey, Index, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

LOCAL_USER_ID = "local"


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    email: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Track(Base):
    __tablename__ = "tracks"
    __table_args__ = (
        Index("ix_tracks_spotify_id", "spotify_id", unique=True),
        Index("ix_tracks_isrc", "isrc"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    spotify_id: Mapped[str | None] = mapped_column(Text)
    isrc: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    artist: Mapped[str] = mapped_column(Text)
    album: Mapped[str] = mapped_column(Text, default="")
    duration_ms: Mapped[int]
    cover_url: Mapped[str | None] = mapped_column(Text)
    youtube_id: Mapped[str | None] = mapped_column(Text)
    resolve_score: Mapped[float | None] = mapped_column(Float)
    # pending | ok | failed | manual
    resolve_state: Mapped[str] = mapped_column(Text, default="pending")
    resolve_error: Mapped[str | None] = mapped_column(Text)
    cached_path: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


def _user_fk() -> Mapped[str]:
    return mapped_column(
        Text,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        default=LOCAL_USER_ID,
        server_default=LOCAL_USER_ID,
    )


class Playlist(Base):
    __tablename__ = "playlists"
    __table_args__ = (Index("ix_playlists_user_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = _user_fk()
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, default="")
    spotify_id: Mapped[str | None] = mapped_column(Text)
    cover_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class PlaylistItem(Base):
    __tablename__ = "playlist_items"
    __table_args__ = (Index("ix_playlist_items_playlist_position", "playlist_id", "position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = _user_fk()
    playlist_id: Mapped[int] = mapped_column(ForeignKey("playlists.id", ondelete="CASCADE"))
    track_id: Mapped[int] = mapped_column(ForeignKey("tracks.id"))
    position: Mapped[int]

    track: Mapped[Track] = relationship(lazy="joined")


class QueueItem(Base):
    __tablename__ = "queue"
    __table_args__ = (Index("ix_queue_user_position", "user_id", "position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = _user_fk()
    track_id: Mapped[int] = mapped_column(ForeignKey("tracks.id"))
    position: Mapped[int]

    track: Mapped[Track] = relationship(lazy="joined")


class Setting(Base):
    __tablename__ = "settings"

    user_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        default=LOCAL_USER_ID,
        server_default=LOCAL_USER_ID,
    )
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class SpotifyToken(Base):
    """Tokens of the optional Spotify account link. Never exposed through the API."""

    __tablename__ = "spotify_tokens"
    __table_args__ = (UniqueConstraint("user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = _user_fk()
    access_token: Mapped[str] = mapped_column(Text)
    refresh_token: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[float]
