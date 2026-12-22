"""Current user, registration, settings, source status, Spotify account link and health."""

from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from backend.auth import REGISTER_PATH, CurrentUser, User
from backend.config import get_config
from backend.deps import Audio, Db, Health, Spotify
from backend.errors import AppError, Forbidden, Invalid
from backend.models import User as UserRow
from backend.schemas import (
    AuthConfigOut,
    LoginOut,
    MeOut,
    RegisterIn,
    SettingsOut,
    SettingsUpdate,
    SourceOut,
)
from backend.services.accounts import register
from backend.services.cookies import source_states
from backend.services.library import (
    AUDIO_SOURCES,
    NETWORK_KEYS,
    read_settings,
    validate_settings,
    write_setting,
)
from backend.services.spotify import LOGIN_TTL, SpotifyClient

router = APIRouter(prefix="/api")

STATE_COOKIE = "dulidan_spotify_state"
CALLBACK_PATH = "/api/auth/spotify/callback"


@router.get("/health", tags=["system"])
def health(db: Db) -> dict[str, str]:
    db.execute(select(UserRow.id).limit(1))
    return {"status": "ok"}


def _me(user: User, spotify: SpotifyClient) -> MeOut:
    config = get_config()
    return MeOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        auth_provider=config.auth_provider,
        invites_required=config.auth_provider != "local" and config.invites_required,
        spotify_available=bool(config.spotify_client_id),
        spotify_connected=spotify.is_connected(user.id),
    )


@router.get("/auth/config", tags=["account"])
def read_auth_config() -> AuthConfigOut:
    """How to sign in. Public, because it is needed before that."""
    config = get_config()
    if config.auth_provider == "local":
        return AuthConfigOut(provider="local", url="", key="")
    return AuthConfigOut(
        provider="supabase", url=config.supabase_url.rstrip("/"), key=config.supabase_anon_key
    )


@router.get("/me", tags=["account"])
def read_me(user: CurrentUser, spotify: Spotify) -> MeOut:
    return _me(user, spotify)


@router.post(REGISTER_PATH.removeprefix("/api"), status_code=201, tags=["account"])
def register_account(body: RegisterIn, user: CurrentUser, spotify: Spotify) -> MeOut:
    """Turn a signed-in identity into an account by using up an invite.

    Existing accounts, including the local user, are returned as they are.
    """
    return _me(register(user, body.code), spotify)


@router.get("/sources", tags=["system"])
def read_sources(user: CurrentUser, health: Health) -> list[SourceOut]:
    return source_states(health)


@router.get("/settings", tags=["account"])
def get_settings(user: CurrentUser, db: Db) -> SettingsOut:
    return SettingsOut.model_validate(read_settings(db, user.id))


@router.put("/settings", tags=["account"])
def put_settings(
    body: SettingsUpdate, user: CurrentUser, db: Db, health: Health, audio: Audio
) -> SettingsOut:
    """Update the given settings, others stay as they are. Empty text clears a setting."""
    values = {key: str(value).strip() for key, value in body.model_dump(exclude_none=True).items()}
    network_changes = [key for key in NETWORK_KEYS if values.get(key)]
    if network_changes and not user.is_admin:
        raise Forbidden("Cookie-Datei und Proxy stellt der Administrator ein.")
    validate_settings(values)
    for key, value in values.items():
        write_setting(db, user.id, key, value)
    if network_changes:
        # New cookies or another proxy deserve a fresh start.
        for source in AUDIO_SOURCES:
            health.reset(source)
    if network_changes or "audio_chain" in values:
        audio.forget_previews()
    return SettingsOut.model_validate(read_settings(db, user.id))


@router.get("/auth/spotify/login", tags=["spotify account"])
def spotify_login(user: CurrentUser, spotify: Spotify, response: Response) -> LoginOut:
    """Start linking a Spotify account. The client navigates to the returned URL."""
    url, state = spotify.begin_login(user.id)
    response.set_cookie(
        STATE_COOKIE,
        state,
        max_age=LOGIN_TTL,
        path=CALLBACK_PATH,
        httponly=True,
        samesite="lax",
        secure=get_config().spotify_redirect_uri.startswith("https://"),
    )
    return LoginOut(authorize_url=url)


@router.get("/auth/spotify/callback", tags=["spotify account"])
def spotify_callback(
    spotify: Spotify,
    state: str = "",
    code: str = "",
    error: str = "",
    dulidan_spotify_state: Annotated[str, Cookie()] = "",
) -> RedirectResponse:
    """Spotify redirects here. The state ties the request to the user who started the login,
    the cookie makes sure it is still the same browser."""
    try:
        if error or not code:
            raise Invalid("Die Spotify-Anmeldung wurde abgebrochen.")
        if not state or state != dulidan_spotify_state:
            raise Invalid(
                "Die Spotify-Anmeldung passt nicht zu diesem Browser. Öffne Dulidan Music "
                "unter derselben Adresse wie in SPOTIFY_REDIRECT_URI."
            )
        spotify.finish_login(state, code)
        result = {"spotify": "connected"}
    except AppError as failure:
        result = {"spotify_error": failure.message}
    response = RedirectResponse(f"/einstellungen?{urlencode(result)}", status_code=303)
    response.delete_cookie(STATE_COOKIE, path=CALLBACK_PATH)
    return response


@router.delete("/auth/spotify", status_code=204, tags=["spotify account"])
def spotify_disconnect(user: CurrentUser, spotify: Spotify) -> None:
    spotify.disconnect(user.id)
