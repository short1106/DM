import hashlib
import threading
import time
from typing import Any

import httpx
import jwt
from fastapi import Request

from backend.auth.base import User
from backend.errors import Unauthorized, Unavailable
from backend.services.accounts import load_account

STREAM_PREFIX = "/api/stream/"


class LegacyTokens:
    """Tokens of projects that still sign with a shared secret.

    That secret could also create tokens, so it does not belong here. The auth server of the
    project checks these tokens instead, and its answer is remembered for a short time.
    """

    SECONDS = 300

    def __init__(self, auth_url: str, anon_key: str) -> None:
        self._url = f"{auth_url}/user"
        self._key = anon_key
        self._lock = threading.Lock()
        self._known: dict[str, tuple[float, dict[str, Any]]] = {}

    def verify(self, token: str) -> dict[str, Any]:
        digest = hashlib.sha256(token.encode()).hexdigest()
        now = time.time()
        with self._lock:
            self._known = {key: entry for key, entry in self._known.items() if entry[0] > now}
            if digest in self._known:
                return self._known[digest][1]
        # Not trusted yet, the expiry only limits how long the answer is remembered.
        expires = jwt.decode(token, options={"verify_signature": False}).get("exp", 0)
        try:
            response = httpx.get(
                self._url,
                headers={"apikey": self._key, "Authorization": f"Bearer {token}"},
                timeout=10,
            )
        except httpx.HTTPError as error:
            raise Unavailable("Der Anmeldedienst ist nicht erreichbar.") from error
        if response.status_code >= 500 or response.status_code == 429:
            raise Unavailable("Der Anmeldedienst ist gerade gestört.")
        if response.status_code != 200:
            raise jwt.InvalidTokenError("refused by the auth server")
        user = response.json()
        claims = {
            "sub": user["id"],
            "email": user.get("email"),
            "is_anonymous": user.get("is_anonymous"),
            "user_metadata": user.get("user_metadata"),
        }
        with self._lock:
            self._known[digest] = (min(now + self.SECONDS, expires), claims)
        return claims


class SupabaseProvider:
    """Verifies Supabase access tokens against the project's public signing keys."""

    def __init__(
        self,
        supabase_url: str,
        jwks_url: str = "",
        *,
        invites_required: bool = True,
        anon_key: str = "",
        admin_email: str = "",
    ) -> None:
        if not supabase_url:
            raise ValueError("AUTH_PROVIDER=supabase requires SUPABASE_URL")
        self._invites_required = invites_required
        self._admin_email = admin_email
        self._anon_key = anon_key
        self._legacy = LegacyTokens(f"{supabase_url.rstrip('/')}/auth/v1", anon_key)
        self._issuer = f"{supabase_url.rstrip('/')}/auth/v1"
        self._jwks = jwt.PyJWKClient(
            jwks_url or f"{self._issuer}/.well-known/jwks.json", cache_keys=True, timeout=10
        )

    def get_current_user(self, request: Request) -> User:
        claims = self._verify(self._read_token(request))
        if claims.get("is_anonymous"):
            raise Unauthorized("Bitte melde dich mit einem Konto an.")
        metadata = claims.get("user_metadata") or {}
        email = claims.get("email") or None
        name = metadata.get("full_name") or metadata.get("name") or email
        identity = User(id=claims["sub"], email=email, display_name=name, registered=False)
        return load_account(identity, self._invites_required, self._admin_email)

    def _verify(self, token: str) -> dict[str, Any]:
        try:
            if self._anon_key and jwt.get_unverified_header(token).get("alg") == "HS256":
                return self._legacy.verify(token)
            key = self._jwks.get_signing_key_from_jwt(token)
            return jwt.decode(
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
