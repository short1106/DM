"""Registration, invites and roles."""

import secrets
import threading

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.auth.base import User
from backend.db import session_scope
from backend.errors import Invalid
from backend.models import (
    LOCAL_USER_ID,
    Download,
    Invite,
    Play,
    Playlist,
    PlaylistItem,
    QueueItem,
    Setting,
    SpotifyToken,
    utcnow,
)
from backend.models import User as UserRow

# Everything a user can own.
_OWNED = (Playlist, PlaylistItem, QueueItem, Play, Setting, SpotifyToken, Download, Invite)

# Serializes sign-ups, so that exactly one user can be the first.
_lock = threading.Lock()


def _as_user(row: UserRow) -> User:
    return User(id=row.id, email=row.email, display_name=row.display_name, role=row.role)


def ensure_local_user() -> User:
    """The built-in user owns everything created without accounts and administers it."""
    with session_scope() as db:
        row = db.get(UserRow, LOCAL_USER_ID)
        if row is None:
            row = UserRow(id=LOCAL_USER_ID, display_name="Lokal", role="admin")
            db.add(row)
        return _as_user(row)


def _create(db: Session, identity: User, role: str) -> UserRow:
    row = UserRow(
        id=identity.id, email=identity.email, display_name=identity.display_name, role=role
    )
    db.add(row)
    db.flush()
    return row


def _adopt_local_data(db: Session, user_id: str) -> None:
    """Playlists and settings from the time without accounts go to the first one."""
    for model in _OWNED:
        owner = model.__table__.c.user_id
        db.execute(update(model.__table__).where(owner == LOCAL_USER_ID).values({owner: user_id}))


def _becomes_admin(db: Session, identity: User, admin_email: str) -> bool:
    accounts = select(func.count()).select_from(UserRow).where(UserRow.id != LOCAL_USER_ID)
    if not admin_email.strip():
        return not db.scalar(accounts)
    wanted = (identity.email or "").casefold() == admin_email.strip().casefold()
    return wanted and not db.scalar(accounts.where(UserRow.role == "admin"))


def load_account(identity: User, invites_required: bool, admin_email: str = "") -> User:
    """Look up a verified identity.

    The first account ever, or the one with `admin_email` if that is set, becomes the
    administrator and takes over what the local user had. With
    `invites_required`, everybody after that comes back with `registered=False` until they have
    used an invite.
    """
    with session_scope() as db:
        row = db.get(UserRow, identity.id)
        if row is not None:
            if identity.email and row.email != identity.email:
                row.email = identity.email
            return _as_user(row)

    with _lock, session_scope() as db:
        if row := db.get(UserRow, identity.id):
            return _as_user(row)
        admin = _becomes_admin(db, identity, admin_email)
        if admin or not invites_required:
            row = _create(db, identity, "admin" if admin else "user")
            if admin:
                _adopt_local_data(db, row.id)
            return _as_user(row)
    return identity


def register(identity: User, code: str) -> User:
    """Create the account and use up the invite, both or neither."""
    if identity.registered:
        return identity
    with _lock, session_scope() as db:
        row = db.get(UserRow, identity.id) or _create(db, identity, "user")
        used = db.execute(
            update(Invite)
            .where(Invite.code == code.strip(), Invite.used_at.is_(None))
            .values(used_by=row.id, used_at=utcnow())
        )
        if used.rowcount != 1:
            raise Invalid("Dieser Einladungscode ist ungültig oder wurde schon benutzt.")
        return _as_user(row)


def create_invite(db: Session, user_id: str) -> Invite:
    invite = Invite(code=secrets.token_urlsafe(12), created_by=user_id)
    db.add(invite)
    db.flush()
    return invite
