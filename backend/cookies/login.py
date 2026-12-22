"""The one sign-in by a person, in the same Firefox profile that the heartbeat uses.

With a screen, Firefox simply opens. Without one it runs on a virtual screen that noVNC shows in
any browser. `python -m backend.cookies.login` does this from the command line.
"""

import logging
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import unquote, urlsplit

from backend.config import get_config
from backend.cookies import heartbeat
from backend.cookies.keeper import CookieKeeper, get_keeper
from backend.cookies.profile import ProfileError

log = logging.getLogger(__name__)

URL = (
    "https://accounts.google.com/ServiceLogin?service=youtube"
    "&continue=https%3A%2F%2Fwww.youtube.com%2F"
)
TIMEOUT_SECONDS = 15 * 60
# Time for YouTube to finish loading after the sign-in, before the window closes.
SETTLE_SECONDS = 8
NOVNC_FILES = Path("/usr/share/novnc")
SCREEN = (1280, 800)


def firefox_path() -> str:
    if not heartbeat.available():
        raise ProfileError("Der Browser fehlt. Installiere ihn mit „make browser“.")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        path = playwright.firefox.executable_path
    if not Path(path).is_file():
        raise ProfileError("Der Browser fehlt. Installiere ihn mit „make browser“.")
    return path


def has_screen() -> bool:
    return sys.platform == "darwin" or any(
        os.environ.get(name) for name in ("DISPLAY", "WAYLAND_DISPLAY")
    )


def _proxy_preferences(proxy: str) -> str:
    """Firefox has no command line option for a proxy."""
    if not proxy:
        return ""
    url = urlsplit(proxy)
    values: dict[str, str | int] = {"network.proxy.type": 1}
    kinds = ("socks",) if url.scheme.startswith("socks") else ("http", "ssl")
    for kind in kinds:
        values[f"network.proxy.{kind}"] = f'"{unquote(url.hostname or "")}"'
        values[f"network.proxy.{kind}_port"] = url.port or 1080
    if url.scheme.startswith("socks"):
        values["network.proxy.socks_version"] = 4 if url.scheme == "socks4" else 5
        values["network.proxy.socks_remote_dns"] = "true"
    values["network.proxy.failover_direct"] = "false"
    return "".join(f'user_pref("{key}", {value});\n' for key, value in values.items())


def _stop(process: subprocess.Popen) -> None:
    process.terminate()
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


class LoginSession:
    """An open browser window. `state` is open, done, cancelled or failed."""

    def __init__(self, keeper: CookieKeeper, proxy: str = "") -> None:
        self._keeper = keeper
        self._proxy = proxy
        self._cancelled = threading.Event()
        self._finished = threading.Event()
        self.state = "open"
        self.reason: str | None = None
        # Where to find the window when this machine has no screen.
        self.url: str | None = None

    def start(self) -> None:
        """Open the browser. Raises ProfileError if that is not possible."""
        firefox = firefox_path()
        profile = self._keeper.profile
        profile.create()
        with ExitStack() as stack:
            stack.enter_context(profile.locked())
            # So that only a new sign-in counts. If none follows, the backup is used again.
            profile.sign_out()
            environment = dict(os.environ)
            if not has_screen():
                environment["DISPLAY"] = self._open_virtual_screen(stack)
            preferences = profile.path / "user.js"
            preferences.write_text(_proxy_preferences(self._proxy))
            stack.callback(preferences.unlink, missing_ok=True)
            # Started directly, without remote control, it is a regular browser for Google.
            browser = subprocess.Popen(
                [
                    *(firefox, "-no-remote", "-profile", str(profile.path)),
                    *("-width", str(SCREEN[0]), "-height", str(SCREEN[1]), URL),
                ],
                env=environment,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            stack.callback(_stop, browser)
            threading.Thread(target=self._watch, args=(browser, stack.pop_all())).start()

    def _open_virtual_screen(self, stack: ExitStack) -> str:
        missing = [name for name in ("Xvfb", "x11vnc", "websockify") if not shutil.which(name)]
        if missing or not NOVNC_FILES.is_dir():
            raise ProfileError(
                "Dieser Rechner hat keinen Bildschirm. Installiere xvfb, x11vnc, websockify und "
                "novnc, oder melde dich am PC an und kopiere den Profilordner hierher."
            )
        quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        size = f"{SCREEN[0]}x{SCREEN[1]}x24"
        reader, writer = os.pipe()
        # Picks a free display number by itself and reports it.
        screen = subprocess.Popen(
            ["Xvfb", "-displayfd", str(writer), "-screen", "0", size, "-nolisten", "tcp"],
            pass_fds=[writer],
            **quiet,
        )
        os.close(writer)
        stack.callback(_stop, screen)
        with os.fdopen(reader) as answer:
            number = answer.readline().strip()
        if not number:
            raise ProfileError("Der virtuelle Bildschirm ließ sich nicht starten.")
        display = f":{number}"

        # Other websites could reach a port on localhost too, so the window needs a password.
        password = secrets.token_hex(4)
        secret = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="dulidan-"))) / "vnc"
        secret.touch(mode=0o600)
        secret.write_text(password)
        config = get_config()
        vnc_port = config.novnc_port + 1
        viewer = subprocess.Popen(
            [
                *("x11vnc", "-display", display, "-localhost", "-rfbport", str(vnc_port)),
                *("-forever", "-shared", "-noxdamage", "-passwdfile", str(secret)),
            ],
            **quiet,
        )
        stack.callback(_stop, viewer)
        bridge = subprocess.Popen(
            [
                *("websockify", "--web", str(NOVNC_FILES)),
                *(f"{config.novnc_host}:{config.novnc_port}", f"127.0.0.1:{vnc_port}"),
            ],
            **quiet,
        )
        stack.callback(_stop, bridge)
        # Behind the hash, so that the password does not end up in any log.
        self.url = (
            f"http://localhost:{config.novnc_port}/vnc.html"
            f"#autoconnect=true&resize=scale&password={password}"
        )
        return display

    def _watch(self, browser: subprocess.Popen, stack: ExitStack) -> None:
        deadline = time.monotonic() + TIMEOUT_SECONDS
        try:
            with stack:
                while browser.poll() is None and not self._cancelled.wait(2):
                    if time.monotonic() > deadline:
                        self.reason = "Nach 15 Minuten ohne Anmeldung ging das Fenster zu."
                        break
                    if self._keeper.profile.signed_in:
                        self._cancelled.wait(SETTLE_SECONDS)
                        break
                _stop(browser)
                if self._keeper.finish_login():
                    self.state, self.reason = "done", None
                elif self._cancelled.is_set():
                    self.state = "cancelled"
                else:
                    self.reason = self.reason or "Das Fenster wurde ohne Anmeldung geschlossen."
                    self.state = "failed"
        except Exception as error:
            log.exception("Sign-in failed")
            self.state, self.reason = "failed", str(error)
        finally:
            self._finished.set()

    def cancel(self) -> None:
        self._cancelled.set()

    def wait(self, timeout: float | None = None) -> bool:
        return self._finished.wait(timeout)


def main(network: Callable[[], dict[str, str]]) -> int:
    settings = network()
    keeper = get_keeper(settings.get("cookies_browser", ""))
    if keeper is None:
        print("The browser profile in the settings is not a Firefox folder.", file=sys.stderr)
        return 1
    session = LoginSession(keeper, settings["proxy"])
    try:
        session.start()
    except ProfileError as error:
        print(error, file=sys.stderr)
        return 1
    if session.url:
        print(f"Open this address on this machine and sign in to YouTube:\n\n  {session.url}\n")
    else:
        print("Sign in to YouTube in the Firefox window.")
    print("The window closes by itself afterwards.", flush=True)
    try:
        while not session.wait(1):
            pass
    except KeyboardInterrupt:
        session.cancel()
        session.wait(30)
    print("Signed in." if session.state == "done" else session.reason or "Cancelled.")
    return 0 if session.state == "done" else 1


if __name__ == "__main__":
    from backend.db import run_migrations, session_scope
    from backend.services.library import read_network_settings

    def read() -> dict[str, str]:
        run_migrations()
        with session_scope() as db:
            return read_network_settings(db)

    sys.exit(main(read))
