"""Connects the automatic sign-in with the rest of the app: status, checks and schedule."""

import asyncio
import logging
import threading
from dataclasses import replace

from yt_dlp.utils import DownloadError

from backend.cookies.keeper import CookieKeeper, get_keeper
from backend.cookies.login import LoginSession
from backend.db import session_scope
from backend.errors import AppError, BotCheck, Conflict
from backend.schemas import CookieCheckOut, HeartbeatOut
from backend.services import youtube
from backend.services.audio import AudioService
from backend.services.diagnostics import FORMAT, REFERENCE_VIDEO, signed_out
from backend.services.health import SourceHealth, SourceStatus
from backend.services.library import read_network_settings
from backend.services.youtube import NetworkSettings

log = logging.getLogger(__name__)

PROBE_BYTES = 128 * 1024
TICK_SECONDS = 60


def current_network() -> NetworkSettings:
    with session_scope() as db:
        return NetworkSettings(**read_network_settings(db))


def current_keeper() -> CookieKeeper | None:
    return get_keeper(current_network().cookies_browser)


def heartbeat_status(keeper: CookieKeeper | None) -> HeartbeatOut | None:
    return HeartbeatOut.model_validate(keeper.status()) if keeper else None


def source_states(health: SourceHealth) -> list[SourceStatus]:
    """The state of all sources. A lost sign-in is a problem even before a download fails."""
    states = health.snapshot()
    if reason := signed_out(current_network()):
        states = [
            replace(state, problem="cookies_expired", last_error=reason)
            if state.name == "youtube"
            else state
            for state in states
        ]
    return states


_checking = threading.Lock()


def validate(health: SourceHealth) -> CookieCheckOut:
    """Load a real piece of audio from YouTube, renewing the sign-in if that is needed."""
    if not _checking.acquire(blocking=False):
        raise Conflict("Eine Prüfung läuft bereits.")
    try:
        network = current_network()
        loaded, reason, problem, error = 0, None, None, None
        try:
            loaded = youtube.sample(
                lambda: youtube.watch_url(REFERENCE_VIDEO),
                *(FORMAT, network, "YouTube", PROBE_BYTES, [], threading.Event()),
            )
            if loaded < PROBE_BYTES:
                reason = f"Es kamen nur {loaded} von mindestens {PROBE_BYTES} Bytes an."
        except AppError as failure:
            reason = failure.message
            problem = failure.code if isinstance(failure, BotCheck) else None
            if isinstance(failure.__cause__, DownloadError):
                error = youtube.clean_message(failure.__cause__)
        if reason is None:
            health.record_success("youtube")
        elif problem:
            health.record_failure("youtube", reason, problem)
        if not problem and (ended := signed_out(network)):
            problem, reason = "cookies_expired", f"{reason or ''} {ended}".strip()
        return CookieCheckOut(
            ok=loaded >= PROBE_BYTES,
            reason=reason,
            problem=problem,
            error=error,
            bytes_loaded=loaded,
            heartbeat=heartbeat_status(get_keeper(network.cookies_browser)),
        )
    finally:
        _checking.release()


class LoginDesk:
    """At most one sign-in window at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.session: LoginSession | None = None

    def open(self, keeper: CookieKeeper, proxy: str) -> LoginSession:
        with self._lock:
            if self.session is None or self.session.state != "open":
                session = LoginSession(keeper, proxy)
                session.start()
                self.session = session
            return self.session

    def close(self) -> None:
        with self._lock:
            session, self.session = self.session, None
        if session:
            session.cancel()
            session.wait(15)


desk = LoginDesk()


async def keep_signed_in(audio: AudioService, health: SourceHealth) -> None:
    """Runs next to the server: regular heartbeats, and a fresh start after a sign-in."""

    def look() -> float | None:
        network = current_network()
        keeper = get_keeper(network.cookies_browser)
        if keeper is None:
            return None
        if keeper.due:
            keeper.renew(network.proxy)
        return keeper.profile.read_state().login_at

    known = await asyncio.to_thread(look_login)
    while True:
        await asyncio.sleep(TICK_SECONDS)
        try:
            login = await asyncio.to_thread(look)
        except Exception:
            log.exception("The schedule for the sign-in failed, trying again")
            continue
        if login != known:
            # Also notices a sign-in from the command line.
            known = login
            health.reset("youtube")
            audio.forget_previews()


def look_login() -> float | None:
    keeper = current_keeper()
    return keeper.profile.read_state().login_at if keeper else None
