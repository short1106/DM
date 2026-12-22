"""Current user, settings, Spotify account link and health."""

from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from backend.auth import CurrentUser
from backend.config import get_config
from backend.deps import Db, Spotify
from backend.errors import AppError, Invalid
from backend.models import User
from backend.schemas import LoginOut, MeOut, SettingsOut, SettingsUpdate
from backend.services.library import read_settings, validate_settings, write_setting
from backend.services.spotify import LOGIN_TTL

router = APIRouter(prefix="/api")

STATE_COOKIE = "dulidan_spotify_state"
CALLBACK_PATH = "/api/auth/spotify/callback"


@router.get("/health", tags=["system"])
def health(db: Db) -> dict[str, str]:
    db.execute(select(User.id).limit(1))
    return {"status": "ok"}


@router.get("/me", tags=["account"])
def read_me(user: CurrentUser, spotify: Spotify) -> MeOut:
    return MeOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        auth_provider=get_config().auth_provider,
        spotify_connected=spotify.is_connected(user.id),
    )


@router.get("/settings", tags=["account"])
def get_settings(user: CurrentUser, db: Db) -> SettingsOut:
    return SettingsOut.model_validate(read_settings(db, user.id))


@router.put("/settings", tags=["account"])
def put_settings(body: SettingsUpdate, user: CurrentUser, db: Db) -> SettingsOut:
    """Update the given settings, others stay as they are. Empty text clears a setting."""
    values = {key: str(value).strip() for key, value in body.model_dump(exclude_none=True).items()}
    validate_settings(values)
    for key, value in values.items():
        write_setting(db, user.id, key, value)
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
