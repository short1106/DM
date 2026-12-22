from fastapi import Request

from backend.auth.base import User
from backend.services.accounts import ensure_local_user


class LocalSingleUserProvider:
    """Every request belongs to the built-in `local` user, who is an administrator."""

    def get_current_user(self, request: Request) -> User:
        return ensure_local_user()
