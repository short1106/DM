"""Administration: invites, users, statistics and source status."""

from datetime import timedelta

from fastapi import APIRouter
from sqlalchemy import func, select

from backend.auth import AdminUser
from backend.config import get_config
from backend.deps import Audio, Db, Health
from backend.errors import Conflict, NotFound
from backend.models import LOCAL_USER_ID, Download, Invite, User, utcnow
from backend.schemas import InviteOut, SourceOut, StatsOut, UserOut
from backend.services.accounts import create_invite
from backend.services.cookies import current_keeper, heartbeat_status, source_states
from backend.services.health import LABELS

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/invites")
def list_invites(admin: AdminUser, db: Db) -> list[InviteOut]:
    return list(db.scalars(select(Invite).order_by(Invite.created_at.desc())))


@router.post("/invites", status_code=201)
def add_invite(admin: AdminUser, db: Db) -> InviteOut:
    return create_invite(db, admin.id)


@router.delete("/invites/{code}", status_code=204)
def delete_invite(code: str, admin: AdminUser, db: Db) -> None:
    """Withdraw an open invite, or tidy up a used one. Accounts are not affected."""
    invite = db.get(Invite, code)
    if invite is None:
        raise NotFound("Diese Einladung gibt es nicht.")
    db.delete(invite)


@router.get("/users")
def list_users(admin: AdminUser, db: Db) -> list[UserOut]:
    return list(db.scalars(select(User).order_by(User.created_at, User.id)))


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: str, admin: AdminUser, db: Db) -> None:
    """Delete an account with everything it owns. Coming back takes a new invite."""
    if user_id == admin.id:
        raise Conflict("Du kannst dein eigenes Konto nicht löschen.")
    if user_id == LOCAL_USER_ID:
        raise Conflict("Der lokale Nutzer gehört zum System und kann nicht gelöscht werden.")
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("Diesen Nutzer gibt es nicht.")
    db.delete(user)


@router.get("/stats")
def read_stats(admin: AdminUser, db: Db, audio: Audio, health: Health) -> StatsOut:
    files, size = audio.cache.usage()
    downloads = select(func.count()).select_from(Download)
    return StatsOut(
        users=db.scalar(select(func.count()).select_from(User)),
        cache_bytes=size,
        cache_max_bytes=get_config().cache_max_bytes,
        cache_files=files,
        downloads_total=db.scalar(downloads),
        downloads_today=db.scalar(
            downloads.where(Download.created_at > utcnow() - timedelta(days=1))
        ),
        downloads_active=audio.slots.active,
        download_slots=audio.slots.limit,
        sources=source_states(health),
        heartbeat=heartbeat_status(current_keeper()),
    )


@router.post("/sources/{name}/reset")
def reset_source(name: str, admin: AdminUser, health: Health, audio: Audio) -> list[SourceOut]:
    """Use a source again right away instead of waiting out its pause."""
    if name not in LABELS:
        raise NotFound("Diese Quelle gibt es nicht.")
    health.reset(name)
    audio.forget_previews()
    return source_states(health)
