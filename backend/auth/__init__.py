from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Request

from backend.auth.base import AuthProvider, User
from backend.auth.local import LocalSingleUserProvider
from backend.auth.supabase import SupabaseProvider
from backend.config import get_config
from backend.errors import Forbidden, InviteRequired

REGISTER_PATH = "/api/auth/register"


@lru_cache
def get_auth_provider() -> AuthProvider:
    config = get_config()
    if config.auth_provider == "supabase":
        return SupabaseProvider(
            config.supabase_url,
            config.supabase_jwks_url,
            invites_required=config.invites_required,
            anon_key=config.supabase_anon_key,
            admin_email=config.admin_email,
        )
    return LocalSingleUserProvider()


def current_user(
    request: Request, provider: Annotated[AuthProvider, Depends(get_auth_provider)]
) -> User:
    user = provider.get_current_user(request)
    # Registering is the one thing an invited person can do before having an account.
    if not user.registered and request.url.path != REGISTER_PATH:
        raise InviteRequired("Für dieses Konto brauchst du eine Einladung.")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def admin_user(user: CurrentUser) -> User:
    if not user.is_admin:
        raise Forbidden("Das dürfen nur Administratoren.")
    return user


AdminUser = Annotated[User, Depends(admin_user)]

__all__ = ["REGISTER_PATH", "AdminUser", "AuthProvider", "CurrentUser", "User", "get_auth_provider"]
