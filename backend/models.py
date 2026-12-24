"""Database schema.

`tracks` and the audio cache are shared by all users. Every other table is owned
by a user and carries `user_id`.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Float, ForeignKey, Index, Text, UniqueConstraint, false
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
    # user | admin
    role: Mapped[str] = mapped_column(Text, default="user", server_default="user")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Track(Base):
    __tablename__ = "tracks"
    __table_args__ = (
        Index("ix_tracks_source", "source", "source_id", unique=True),
        Index("ix_tracks_spotify_id", "spotify_id", unique=True),
        Index("ix_tracks_isrc", "isrc"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Catalogue the metadata came from. Rows from before there was a choice are from Spotify.
    source: Mapped[str] = mapped_column(Text, default="spotify", server_default="spotify")
    source_id: Mapped[str | None] = mapped_column(Text)
    spotify_id: Mapped[str | None] = mapped_column(Text)
    isrc: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    artist: Mapped[str] = mapped_column(Text)
    album: Mapped[str] = mapped_column(Text, default="")
    duration_ms: Mapped[int]
    cover_url: Mapped[str | None] = mapped_column(Text)
    youtube_id: Mapped[str | None] = mapped_column(Text)
    # Where the audio comes from. `youtube_id` repeats the ID when that is YouTube.
    audio_source: Mapped[str | None] = mapped_column(Text)
    audio_source_id: Mapped[str | None] = mapped_column(Text)
    resolve_score: Mapped[float | None] = mapped_column(Float)
    # pending | ok | failed | manual
    resolve_state: Mapped[str] = mapped_column(Text, default="pending")
    resolve_error: Mapped[str | None] = mapped_column(Text)
    resolve_error_source: Mapped[str | None] = mapped_column(Text)
    # Whether a failure may go away by itself, as opposed to no source having the track.
    resolve_retryable: Mapped[bool] = mapped_column(default=False, server_default=false())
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
    source: Mapped[str | None] = mapped_column(Text)
    source_id: Mapped[str | None] = mapped_column(Text)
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


class Play(Base):
    """When a user last played a track, only the latest ones are kept."""

    __tablename__ = "plays"

    user_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        default=LOCAL_USER_ID,
        server_default=LOCAL_USER_ID,
    )
    track_id: Mapped[int] = mapped_column(ForeignKey("tracks.id"), primary_key=True)
    played_at: Mapped[datetime]

    track: Mapped[Track] = relationship(lazy="joined")


class SavedChannel(Base):
    """A radio or TV channel that a user keeps, with everything needed to play it."""

    __tablename__ = "saved_channels"

    user_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        default=LOCAL_USER_ID,
        server_default=LOCAL_USER_ID,
    )
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    channel_id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSON)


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


class Invite(Base):
    """A code that lets one new user in."""

    __tablename__ = "invites"

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    # The creator owns the row, `key` makes it answer to `user_id` like every owned table.
    created_by: Mapped[str] = mapped_column(
        "created_by",
        Text,
        ForeignKey("users.id", ondelete="CASCADE"),
        key="user_id",
        nullable=False,
        server_default=LOCAL_USER_ID,
    )
    # `used_at` is what marks a code as used, it stays when the user is deleted.
    used_by: Mapped[str | None] = mapped_column(Text, ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    used_at: Mapped[datetime | None]


class Download(Base):
    """One finished download, for the statistics. Deliberately does not say which track."""

    __tablename__ = "downloads"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = _user_fk()
    source: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
