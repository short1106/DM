from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Request

from backend.auth.base import AuthProvider, User
from backend.auth.local import LocalSingleUserProvider
from backend.auth.supabase import SupabaseProvider
from backend.config import get_config


@lru_cache
def get_auth_provider() -> AuthProvider:
    config = get_config()
    if config.auth_provider == "supabase":
        return SupabaseProvider(config.supabase_url, config.supabase_jwks_url)
    return LocalSingleUserProvider()


def current_user(
    request: Request, provider: Annotated[AuthProvider, Depends(get_auth_provider)]
) -> User:
    return provider.get_current_user(request)


CurrentUser = Annotated[User, Depends(current_user)]

__all__ = ["AuthProvider", "CurrentUser", "User", "get_auth_provider"]
