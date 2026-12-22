"""Decides when the sign-in is renewed, and remembers how that went."""

import logging
import threading
import time
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from backend.config import get_config
from backend.cookies import heartbeat
from backend.cookies.profile import Profile, ProfileError

log = logging.getLogger(__name__)

# However many downloads fail at once, YouTube is not visited more often than this.
MIN_GAP_SECONDS = 15 * 60
# A visit that failed for technical reasons is repeated earlier than planned.
RETRY_SECONDS = 60 * 60


@dataclass(frozen=True)
class HeartbeatStatus:
    # off, no_browser, no_profile or on
    mode: str
    result: str | None
    reason: str | None
    last_run: float | None
    next_run: float | None


class CookieKeeper:
    def __init__(self, profile: Profile, interval_hours: float) -> None:
        self.profile = profile
        self.interval = interval_hours * 3600
        self._lock = threading.Lock()
        self._now = time.time

    @property
    def mode(self) -> str:
        if not self.interval:
            return "off"
        if not heartbeat.available():
            return "no_browser"
        return "on" if self.profile.managed else "no_profile"

    def status(self) -> HeartbeatStatus:
        state = self.profile.read_state()
        return HeartbeatStatus(
            self.mode, state.result, state.reason, state.last_run, self._next_run()
        )

    def _next_run(self) -> float | None:
        if self.mode != "on":
            return None
        state = self.profile.read_state()
        if state.last_run is None or state.last_run > self._now():
            return self._now()
        pause = min(self.interval, RETRY_SECONDS) if state.result == "failed" else self.interval
        return max(state.last_run + max(pause, MIN_GAP_SECONDS), self._now())

    @property
    def due(self) -> bool:
        next_run = self._next_run()
        return next_run is not None and next_run <= self._now()

    @property
    def problem(self) -> str | None:
        """Why only a person can help, if that is so."""
        if not self.profile.managed:
            return None
        state = self.profile.read_state()
        return state.reason if state.result == "signed_out" else None

    def ensure(self, proxy: str = "") -> bool:
        """Whether there is a sign-in to use. Lost cookies are brought back first."""
        if not self.profile.managed:
            return False
        if self.profile.signed_in:
            return True
        try:
            with self._lock, self.profile.locked():
                if not self.profile.signed_in and self.profile.restore():
                    log.info("Cookies of the browser profile were gone, restored the last ones")
        except (ProfileError, OSError) as error:
            log.warning("Browser profile: %s", error)
        # Once YouTube has ended the session, visiting again does not bring it back.
        if self.profile.read_state().result != "signed_out":
            self.renew(proxy)
        return self.profile.signed_in

    def renew(self, proxy: str = "", since: float | None = None) -> bool:
        """Visit YouTube now unless that happened recently. Returns whether it helped.

        A visit by somebody else that ended after `since` counts as well.
        """
        since = self._now() if since is None else since
        with self._lock:
            state = self.profile.read_state()
            last = state.last_run
            if last is not None and since <= last <= self._now():
                return state.result == "ok"
            if self.mode != "on" or (last and 0 <= self._now() - last < MIN_GAP_SECONDS):
                return False
            try:
                with self.profile.locked():
                    outcome = heartbeat.run(self.profile.path, proxy)
                    if outcome.result == "ok":
                        self.profile.save()
            except ProfileError as error:
                # Usually someone is signing in at the moment.
                log.info("Heartbeat skipped: %s", error)
                return False
            except Exception as error:
                log.exception("Heartbeat failed")
                outcome = heartbeat.Outcome("failed", str(error))
            log.info("Heartbeat: %s %s", outcome.result, outcome.reason or "")
            self.profile.write_state(
                replace(state, result=outcome.result, reason=outcome.reason, last_run=self._now())
            )
            return outcome.result == "ok"

    def finish_login(self) -> bool:
        """Take over what the person did in the browser. The profile is still locked."""
        if not self.profile.signed_in:
            return False
        self.profile.save()
        now = self._now()
        state = replace(
            self.profile.read_state(), result="ok", reason=None, last_run=now, login_at=now
        )
        self.profile.write_state(state)
        return True


def profile_path(cookies_browser: str) -> Path | None:
    """The profile that the setting refers to. Empty means the default one."""
    if not cookies_browser:
        return get_config().data_dir / "browser-profile"
    browser, _, path = cookies_browser.partition(":")
    path = path.strip()
    return Path(path) if browser.strip().lower() == "firefox" and "/" in path else None


@lru_cache(maxsize=8)
def _keeper(path: Path, hours: float) -> CookieKeeper:
    return CookieKeeper(Profile(path), hours)


def get_keeper(cookies_browser: str) -> CookieKeeper | None:
    path = profile_path(cookies_browser)
    if path is None:
        return None
    return _keeper(path.absolute(), get_config().cookies_heartbeat_hours)
