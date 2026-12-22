import jwt
from fastapi import Request

from backend.auth.base import User
from backend.errors import Unauthorized, Unavailable
from backend.services.accounts import load_account

STREAM_PREFIX = "/api/stream/"


class SupabaseProvider:
    """Verifies Supabase access tokens against the project's public signing keys."""

    def __init__(
        self,
        supabase_url: str,
        jwks_url: str = "",
        *,
        invites_required: bool = True,
        admin_email: str = "",
    ) -> None:
        if not supabase_url:
            raise ValueError("AUTH_PROVIDER=supabase requires SUPABASE_URL")
        self._invites_required = invites_required
        self._admin_email = admin_email
        self._issuer = f"{supabase_url.rstrip('/')}/auth/v1"
        self._jwks = jwt.PyJWKClient(
            jwks_url or f"{self._issuer}/.well-known/jwks.json", cache_keys=True, timeout=10
        )

    def get_current_user(self, request: Request) -> User:
        token = self._read_token(request)
        try:
            key = self._jwks.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                key,
                algorithms=["ES256", "RS256", "EdDSA"],
                audience="authenticated",
                issuer=self._issuer,
                leeway=10,
                options={"require": ["exp", "sub", "aud", "iss"]},
            )
        except jwt.PyJWKClientConnectionError as error:
            raise Unavailable("Der Anmeldedienst ist nicht erreichbar.") from error
        except jwt.PyJWTError as error:
            raise Unauthorized("Die Anmeldung ist ungültig oder abgelaufen.") from error

        if claims.get("is_anonymous"):
            raise Unauthorized("Bitte melde dich mit einem Konto an.")
        metadata = claims.get("user_metadata") or {}
        email = claims.get("email") or None
        name = metadata.get("full_name") or metadata.get("name") or email
        identity = User(id=claims["sub"], email=email, display_name=name, registered=False)
        return load_account(identity, self._invites_required, self._admin_email)

    @staticmethod
    def _read_token(request: Request) -> str:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer" and token:
            return token
        # Media elements cannot send headers, so only the stream route accepts a query token.
        if request.url.path.startswith(STREAM_PREFIX):
            token = request.query_params.get("access_token", "")
            if token:
                return token
        raise Unauthorized("Bitte melde dich an.")
