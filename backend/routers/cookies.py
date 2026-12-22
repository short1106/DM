"""The YouTube sign-in of the server."""

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool

from backend.auth import AdminUser
from backend.cookies.profile import ProfileError
from backend.deps import Audio, Health
from backend.errors import Conflict, NotFound
from backend.schemas import CookieCheckOut, CookieLoginOut
from backend.services.cookies import current_keeper, current_network, desk, validate

router = APIRouter(prefix="/api/settings/cookies", tags=["admin"])


@router.post("/validate")
async def validate_cookies(admin: AdminUser, health: Health, audio: Audio) -> CookieCheckOut:
    """Load 128 KB from YouTube. A failed check is a regular result."""
    result = await run_in_threadpool(validate, health)
    if result.ok:
        audio.forget_previews()
    return result


@router.post("/login", status_code=201)
def open_login(admin: AdminUser) -> CookieLoginOut:
    """Open a browser window on the server for signing in. Returns the open one if there is one."""
    network, keeper = current_network(), current_keeper()
    if keeper is None:
        raise Conflict("In den Einstellungen steht ein anderer Browser. Leere das Feld zuerst.")
    try:
        return desk.open(keeper, network.proxy)
    except ProfileError as error:
        raise Conflict(str(error)) from error


@router.get("/login")
def read_login(admin: AdminUser) -> CookieLoginOut:
    if desk.session is None:
        raise NotFound("Es ist keine Anmeldung offen.")
    return desk.session


@router.delete("/login", status_code=204)
def cancel_login(admin: AdminUser) -> None:
    desk.close()
