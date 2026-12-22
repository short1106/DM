"""One visit to YouTube with the app's Firefox profile, which prolongs the sign-in.

Runs as a process of its own, `python -m backend.cookies.heartbeat PROFILE`, so that a browser
that hangs can be killed. The outcome is printed as JSON.
"""

import json
import os
import signal
import subprocess
import sys
from contextlib import suppress
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import unquote, urlsplit

URL = "https://www.youtube.com/"
TIMEOUT_SECONDS = 60
_PAGE_TIMEOUT_MS = 30_000
_SIGNED_OUT_HOSTS = ("consent.youtube.com", "accounts.google.com")
SIGNED_OUT = "YouTube hat die Anmeldung beendet. Melde dich einmal neu an."


@dataclass(frozen=True)
class Outcome:
    result: str
    reason: str | None = None


def available() -> bool:
    """Whether Playwright is installed. It is optional."""
    return find_spec("playwright") is not None


def _proxy(value: str) -> dict[str, str] | None:
    if not value:
        return None
    url = urlsplit(value)
    scheme = "socks5" if url.scheme == "socks5h" else url.scheme
    proxy = {"server": f"{scheme}://{url.hostname}:{url.port}"}
    if url.username:
        proxy |= {"username": unquote(url.username), "password": unquote(url.password or "")}
    return proxy


def visit(profile: Path, url: str, proxy: str) -> Outcome:
    from playwright.sync_api import Error, sync_playwright

    try:
        with sync_playwright() as playwright:
            context = playwright.firefox.launch_persistent_context(
                profile,
                headless=True,
                proxy=_proxy(proxy),
                firefox_user_prefs={
                    # Never around a proxy that is down.
                    "network.proxy.failover_direct": False,
                    # Without a connection, YouTube would answer from the profile.
                    "dom.serviceWorkers.enabled": False,
                },
            )
            try:
                page = context.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=_PAGE_TIMEOUT_MS)
                page.mouse.move(400, 400)
                for _ in range(4):
                    page.mouse.wheel(0, 500)
                    page.wait_for_timeout(1500)
                signed_in = page.evaluate(
                    "() => window.ytcfg ? Boolean(window.ytcfg.get('LOGGED_IN')) : null"
                )
                host = urlsplit(page.url).hostname
            finally:
                context.close()
    except Error as error:
        if "Executable doesn't exist" in error.message:
            return Outcome("failed", "Der Browser fehlt. Installiere ihn mit „make browser“.")
        return Outcome("failed", f"YouTube ließ sich nicht öffnen: {error.message.splitlines()[0]}")
    # Visitors without an account may be asked for consent or a sign-in first.
    if signed_in is None and host not in _SIGNED_OUT_HOSTS:
        return Outcome("failed", f"Statt YouTube kam eine andere Seite ({host}).")
    return Outcome("ok") if signed_in else Outcome("signed_out", SIGNED_OUT)


def run(profile: Path, proxy: str = "") -> Outcome:
    """Visit YouTube in a separate process with a hard time limit."""
    process = subprocess.Popen(
        [sys.executable, "-m", "backend.cookies.heartbeat", str(profile)],
        # The proxy can contain a password, which does not belong on the command line.
        env={**os.environ, "HEARTBEAT_PROXY": proxy},
        cwd=Path(__file__).parents[2],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        output, errors = process.communicate(timeout=TIMEOUT_SECONDS)
        return Outcome(**json.loads(output.splitlines()[-1]))
    except subprocess.TimeoutExpired:
        return Outcome("failed", f"Der Browser war nach {TIMEOUT_SECONDS} Sekunden nicht fertig.")
    except (IndexError, ValueError, TypeError):
        last = (errors.strip().splitlines() or ["keine Ausgabe"])[-1]
        return Outcome("failed", f"Der Browser ist abgestürzt: {last[:200]}")
    finally:
        # Also ends browser processes that outlived their parent.
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()


if __name__ == "__main__":
    outcome = visit(Path(sys.argv[1]), URL, os.environ.get("HEARTBEAT_PROXY", ""))
    print(json.dumps(outcome.__dict__))
