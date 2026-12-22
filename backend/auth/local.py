from fastapi import Request

from backend.auth.base import User, load_or_create_user
from backend.models import LOCAL_USER_ID


class LocalSingleUserProvider:
    """Every request belongs to the built-in `local` user."""

    def get_current_user(self, request: Request) -> User:
        return load_or_create_user(LOCAL_USER_ID, None, "Lokal")
