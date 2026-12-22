"""Automatic renewal of the YouTube sign-in. Only the browser itself is replaced."""

import sqlite3
import time
from pathlib import Path

import pytest
from yt_dlp.utils import DownloadError

from backend.config import get_config
from backend.cookies import heartbeat, keeper, login
from backend.cookies.heartbeat import SIGNED_OUT, Outcome
from backend.cookies.keeper import CookieKeeper, get_keeper
from backend.cookies.profile import Profile, ProfileError, State
from backend.services import cookies, resolver, youtube
from backend.services.youtube import NetworkSettings, Video
from backend.tests.fakes import video_id

BOT = "ERROR: [youtube] x: Sign in to confirm you’re not a bot. Use --cookies"
FORBIDDEN = "ERROR: unable to download video data: HTTP Error 403: Forbidden"


def sign_in(path: Path, value: str = "1", lifetime: float = 1e6) -> None:
    """What Firefox leaves behind after a sign-in."""
    path.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path / "cookies.sqlite")
    connection.execute(
        "CREATE TABLE IF NOT EXISTS moz_cookies "
        "(host, name, value, path, expiry, isSecure, originAttributes, UNIQUE (host, name))"
    )
    for name in ("LOGIN_INFO", "SAPISID"):
        connection.execute(
            "INSERT OR REPLACE INTO moz_cookies VALUES ('.youtube.com', ?, ?, '/', ?, 1, '')",
            (name, value, int(time.time() + lifetime)),
        )
    connection.commit()
    connection.close()


class Browser:
    """Stands in for the heartbeat process and counts its visits."""

    def __init__(self) -> None:
        self.visits = 0
        self.outcome = Outcome("ok")

    def run(self, path, proxy=""):
        self.visits += 1
        if self.outcome.result == "ok":
            sign_in(path, value=f"visit-{self.visits}")
        return self.outcome


@pytest.fixture
def browser(environment):
    keeper._keeper.cache_clear()
    fake = Browser()
    environment.setattr(heartbeat, "run", fake.run)
    environment.setattr(heartbeat, "available", lambda: True)
    yield fake
    keeper._keeper.cache_clear()


@pytest.fixture
def profile(browser):
    """The default profile after a sign-in long ago."""
    result = get_keeper("").profile
    result.create()
    sign_in(result.path)
    result.save()
    result.write_state(State(result="ok", last_run=time.time() - 3600, login_at=1.0))
    return result


@pytest.fixture
def tube(client, environment, audio_url):
    """YouTube that raises the errors in `failures`, then delivers."""

    class Tube:
        failures: list[str] = []
        used: list[dict[str, str]] = []

    state = Tube()
    state.failures, state.used = [], []

    def watch_url(_):
        if state.failures:
            raise DownloadError(state.failures.pop(0))
        return f"{audio_url}/a.webm"

    session = youtube._session

    def recorded(network, *args, **options):
        state.used.append(network.cookies_browser or network.cookies_path)
        return session(network, *args, **options)

    environment.setattr(youtube, "watch_url", watch_url)
    environment.setattr(youtube, "_session", recorded)
    return state


def play(client, track):
    return client.get(f"/api/stream/{track['id']}")


def youtube_state(client):
    return next(s for s in client.get("/api/sources").json() if s["name"] == "youtube")


# --- Healing ----------------------------------------------------------------------------------


@pytest.mark.parametrize("error", [BOT, FORBIDDEN])
def test_blocked_download_renews_the_sign_in_and_recovers(client, tube, profile, browser, error):
    track = client.get("/api/search", params={"q": "lied", "limit": 1}).json()["tracks"][0]
    tube.failures = [error]
    assert play(client, track).status_code == 200
    assert browser.visits == 1
    assert tube.used == [f"firefox:{profile.path}"] * 2
    assert youtube_state(client)["problem"] is None


def test_deleted_cookie_database_comes_back_without_help(client, tube, profile, browser, tracks):
    (profile.path / "cookies.sqlite").unlink()
    assert play(client, tracks[0]).status_code == 200
    assert browser.visits == 1 and profile.signed_in
    assert tube.used == [f"firefox:{profile.path}"]
    assert youtube_state(client)["problem"] is None


def test_deleted_database_comes_back_even_right_after_a_heartbeat(profile, browser):
    profile.write_state(State(result="ok", last_run=time.time()))
    (profile.path / "cookies.sqlite").unlink()
    assert get_keeper("").ensure()
    assert browser.visits == 0


def test_failed_heartbeat_leads_to_the_banner(client, tube, profile, browser, tracks):
    browser.outcome = Outcome("signed_out", SIGNED_OUT)
    tube.failures = [BOT] * 10
    response = play(client, tracks[0])
    assert response.status_code == 502 and SIGNED_OUT in response.json()["detail"]
    state = youtube_state(client)
    assert state["problem"] == "cookies_expired" and SIGNED_OUT in state["last_error"]


def test_diagnosis_reports_a_lost_sign_in(client, tube, profile, browser, environment):
    environment.setattr(
        resolver,
        "search_videos",
        lambda *_: [Video(video_id(1), "Never Gonna Give You Up", "Rick Astley", 213)],
    )
    browser.outcome = Outcome("signed_out", SIGNED_OUT)
    tube.failures = [BOT] * 2
    stage = client.get("/api/diagnostics/audio").json()["stages"][0]
    assert (stage["status"], stage["problem"]) == ("failed", "cookies_expired")
    assert SIGNED_OUT in stage["reason"] and "not a bot" in stage["error"]


def test_file_takes_over_when_the_heartbeat_does_not_help(client, tube, profile, browser, tracks):
    Path("cookies/cookies.txt").write_text("# Netscape HTTP Cookie File\n")
    client.put("/api/settings", json={"cookies_path": "cookies.txt"})
    browser.outcome = Outcome("signed_out", SIGNED_OUT)
    tube.failures = [BOT]
    assert play(client, tracks[0]).status_code == 200
    assert tube.used == [f"firefox:{profile.path}", "cookies.txt"]
    assert youtube_state(client)["problem"] is None


def test_too_many_requests_are_not_a_question_of_cookies(client, tube, profile, browser, tracks):
    tube.failures = ["HTTP Error 429: Too Many Requests"]
    assert play(client, tracks[0]).status_code == 200
    assert browser.visits == 0


# --- Rhythm -----------------------------------------------------------------------------------


def test_never_more_than_one_visit_in_15_minutes(client, tube, profile, browser, tracks):
    tube.failures = [BOT] * 100
    for track in tracks[:5]:
        play(client, track)
    assert browser.visits == 1
    clock = time.time()
    keep = get_keeper("")
    keep._now = lambda: clock + keeper.MIN_GAP_SECONDS + 60
    assert keep.renew() and browser.visits == 2


def test_schedule(profile, browser):
    keep = CookieKeeper(profile, 6)
    now = 1_800_000_000.0
    keep._now = lambda: now
    profile.write_state(State(result="ok", last_run=now - 5 * 3600))
    assert not keep.due and keep.status().next_run == now + 3600
    now += 3601
    assert keep.due and keep.renew() and not keep.due
    assert keep.status().next_run == now + 6 * 3600
    # A technical failure is repeated after an hour, a lost sign-in is not urgent.
    now += 6 * 3600
    browser.outcome = Outcome("failed", "Netz weg")
    assert not keep.renew() and keep.status().next_run == now + 3600


def test_interval_zero_switches_it_off(profile, browser):
    keep = CookieKeeper(profile, 0)
    assert keep.status().mode == "off" and keep.status().next_run is None
    assert not keep.due and not keep.renew() and browser.visits == 0


# --- Without Playwright, and foreign profiles --------------------------------------------------


def test_without_playwright_the_file_is_used(client, tube, browser, environment, tracks):
    environment.setattr(heartbeat, "available", lambda: False)
    Path("cookies/cookies.txt").write_text("# Netscape HTTP Cookie File\n")
    client.put("/api/settings", json={"cookies_path": "cookies.txt"})
    assert play(client, tracks[0]).status_code == 200
    assert tube.used == ["cookies.txt"] and browser.visits == 0
    assert client.get("/api/admin/stats").json()["heartbeat"]["mode"] == "no_browser"
    response = client.post("/api/settings/cookies/login")
    assert response.status_code == 409 and "make browser" in response.json()["detail"]


def test_foreign_profiles_are_never_opened(tmp_path, browser):
    sign_in(tmp_path / "everyday")
    foreign = Profile(tmp_path / "everyday")
    keep = CookieKeeper(foreign, 6)
    assert keep.status().mode == "no_profile" and not keep.renew() and browser.visits == 0
    with pytest.raises(ProfileError, match="anderes Profil"):
        foreign.create()


def test_profile_is_used_by_one_browser_at_a_time(profile, browser):
    with profile.locked():
        assert not get_keeper("").renew()
        with pytest.raises(ProfileError, match="gerade benutzt"), profile.locked():
            pass
    # Being busy is not a failed visit.
    assert browser.visits == 0 and profile.read_state().result == "ok"


def test_expired_cookies_are_no_sign_in(tmp_path):
    sign_in(tmp_path / "p", lifetime=-60)
    assert not Profile(tmp_path / "p").signed_in


# --- API --------------------------------------------------------------------------------------


def test_validate_loads_real_bytes(client, tube, profile, browser, environment):
    environment.setattr(cookies, "PROBE_BYTES", 100_000)
    tube.failures = [BOT]
    result = client.post("/api/settings/cookies/validate").json()
    assert result["ok"] and result["bytes_loaded"] >= 100_000 and result["reason"] is None
    assert browser.visits == 1 and result["heartbeat"]["result"] == "ok"

    tube.failures = [BOT] * 2
    result = client.post("/api/settings/cookies/validate").json()
    assert not result["ok"] and result["problem"] == "cookies_expired"
    assert "not a bot" in result["error"] and browser.visits == 1


def test_stats_show_the_heartbeat(client, profile, browser):
    status = client.get("/api/admin/stats").json()["heartbeat"]
    assert (status["mode"], status["result"]) == ("on", "ok")
    assert status["last_run"] < status["next_run"]


def test_sign_in_window(client, profile, browser, environment, tmp_path):
    """The session ends when the cookies are there, and the browser is closed."""
    profile.write_state(State(result="signed_out", reason=SIGNED_OUT))
    assert youtube_state(client)["problem"] == "cookies_expired"
    script = tmp_path / "firefox"
    script.write_text("#!/bin/sh\nexec sleep 60\n")
    script.chmod(0o755)
    environment.setattr(login, "firefox_path", lambda: str(script))
    environment.setattr(login, "has_screen", lambda: True)
    environment.setattr(login, "SETTLE_SECONDS", 0)
    opened = client.post("/api/settings/cookies/login").json()
    assert opened == {"state": "open", "reason": None, "url": None}
    # The old cookies do not count as the new sign-in.
    assert not profile.signed_in
    assert client.post("/api/settings/cookies/login").json()["state"] == "open"
    sign_in(profile.path, value="new")
    cookies.desk.session.wait(10)
    assert client.get("/api/settings/cookies/login").json()["state"] == "done"
    assert youtube_state(client)["problem"] is None
    assert not (profile.path / "user.js").exists()


def test_cancelled_sign_in_keeps_the_old_cookies(client, profile, browser, environment, tmp_path):
    script = tmp_path / "firefox"
    script.write_text("#!/bin/sh\nexec sleep 60\n")
    script.chmod(0o755)
    environment.setattr(login, "firefox_path", lambda: str(script))
    environment.setattr(login, "has_screen", lambda: True)
    client.post("/api/settings/cookies/login")
    assert client.delete("/api/settings/cookies/login").status_code == 204
    assert client.get("/api/settings/cookies/login").status_code == 404
    assert get_keeper("").ensure() and profile.signed_in


def test_default_profile_lies_in_the_data_folder(browser):
    assert keeper.profile_path("") == get_config().data_dir / "browser-profile"
    assert keeper.profile_path("chrome:/x/y") is None
    assert NetworkSettings().has_cookies is False
