from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.dialects.sqlite import insert

from backend import models
from backend.db import session_scope


@dataclass(frozen=True)
class User:
    id: str
    email: str | None
    display_name: str | None


class AuthProvider(Protocol):
    def get_current_user(self, request) -> User: ...


def load_or_create_user(user_id: str, email: str | None, display_name: str | None) -> User:
    """Return the stored user, creating the row the first time an identity shows up."""
    with session_scope() as db:
        row = db.get(models.User, user_id)
        if row is None:
            db.execute(
                insert(models.User)
                .values(id=user_id, email=email, display_name=display_name)
                .on_conflict_do_nothing()
            )
            row = db.get(models.User, user_id)
        elif email and row.email != email:
            row.email = email
        return User(id=row.id, email=row.email, display_name=row.display_name)
