"""Bot checks, cookies, the diagnosis and the setup of yt-dlp."""

import http.cookiejar
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from yt_dlp.utils import DownloadError

import backend
from backend import db
from backend.config import get_config
from backend.services import diagnostics, resolver, youtube
from backend.services.youtube import NetworkSettings, Video
from backend.tests.fakes import video_id

BOT = "\x1b[0;31mERROR:\x1b[0m [youtube] x: Sign in to confirm you’re not a bot. Use --cookies"


@pytest.fixture
def sources(client, environment, audio_url):
    """YouTube asks for a sign-in, SoundCloud finds nothing."""

    class Sources:
        youtube = DownloadError(BOT)
        attempts = 0

    state = Sources()

    def watch_url(_):
        state.attempts += 1
        if isinstance(state.youtube, Exception):
            raise state.youtube
        return state.youtube

    environment.setattr(youtube, "watch_url", watch_url)
    environment.setattr(resolver, "search_sounds", lambda *_: [])
    chain = {"audio_chain": "youtube,soundcloud", "prefetch_count": 0}
    assert client.put("/api/settings", json=chain).status_code == 200
    state.full = f"{audio_url}/a.webm"
    return state


def play(client, track, **headers):
    response = client.get(f"/api/stream/{track['id']}", headers=headers)
    return response, client.get(f"/api/tracks/{track['id']}").json()


def youtube_status(client):
    return next(s for s in client.get("/api/sources").json() if s["name"] == "youtube")


def test_bot_check_is_retried_once_and_reported_as_cookie_problem(client, sources, tracks):
    play(client, tracks[0])
    assert sources.attempts == 2
    status = youtube_status(client)
    assert status["problem"] == "cookies_missing" and "keine Cookies" in status["last_error"]

    (Path("cookies") / "cookies.txt").write_text("# Netscape HTTP Cookie File\n")
    client.put("/api/settings", json={"cookies_path": "cookies.txt"})
    assert youtube_status(client)["problem"] is None
    _, track = play(client, tracks[0])
    assert youtube_status(client)["problem"] == "cookies_expired"
    assert "Cookies sind abgelaufen" in track["resolve_error"]


def test_track_plays_once_youtube_works(client, sources, tracks):
    response, track = play(client, tracks[0])
    assert response.status_code == 502 and track["resolve_state"] == "failed"
    sources.youtube = sources.full
    assert client.post("/api/admin/sources/youtube/reset").status_code == 200
    response, track = play(client, tracks[0], Range="bytes=5000-5999")
    assert response.status_code == 206 and len(response.content) == 1000
    assert track["audio_source"] == "youtube"
    assert track["youtube_id"] == video_id(1) and track["resolve_error"] is None
    assert youtube_status(client)["problem"] is None


# --- Diagnosis --------------------------------------------------------------------------------


@pytest.fixture
def reference(environment, sources):
    video = Video(video_id(1), "Never Gonna Give You Up", "Rick Astley", 213)
    sound = Video("300585048", "Sky High", "Elektronomia", 236)
    environment.setattr(resolver, "search_videos", lambda *_: [video])
    environment.setattr(resolver, "search_sounds", lambda *_: [sound])
    environment.setattr(youtube, "sound_url", lambda _: sources.full)


def stages(client):
    body = client.get("/api/diagnostics/audio").json()
    return {stage["name"]: stage for stage in body["stages"]}


def test_diagnosis_loads_real_bytes(client, sources, reference, environment):
    environment.setattr(diagnostics, "SAMPLE_BYTES", 100_000)
    sources.youtube = sources.full
    result = stages(client)
    assert list(result) == ["youtube", "soundcloud"]
    for stage in result.values():
        assert stage["status"] == "ok", stage
        assert stage["bytes_loaded"] >= 100_000 and stage["http_status"] == 200
        assert stage["reason"] is None


def test_diagnosis_names_the_bot_check_and_quotes_yt_dlp(client, sources, reference):
    stage = stages(client)["youtube"]
    assert (stage["status"], stage["problem"]) == ("failed", "cookies_missing")
    assert stage["error"] == "[youtube] x: Sign in to confirm you’re not a bot. Use --cookies"
    assert youtube_status(client)["problem"] == "cookies_missing"


def test_diagnosis_does_not_call_too_little_or_too_late_a_success(
    client, sources, reference, environment
):
    environment.setattr(diagnostics, "SAMPLE_BYTES", 10**9)
    sources.youtube = sources.full
    assert "nur" in stages(client)["youtube"]["reason"]
    environment.setattr(diagnostics, "STAGE_SECONDS", 0)
    stage = stages(client)["youtube"]
    assert stage["status"] == "failed" and "nach 0 Sekunden" in stage["reason"]


# --- Hardening --------------------------------------------------------------------------------


def firefox_profile(path: Path) -> Path:
    path.mkdir()
    with sqlite3.connect(path / "cookies.sqlite") as connection:
        connection.execute(
            "CREATE TABLE moz_cookies (host, name, value, path, expiry, isSecure, originAttributes)"
        )
        connection.execute(
            "INSERT INTO moz_cookies VALUES "
            "('.youtube.com', 'LOGIN_INFO', 'fresh', '/', 4102444800, 1, '')"
        )
    return path


def cookies(network: NetworkSettings) -> dict[str, str]:
    with youtube._session(network) as ydl:
        assert isinstance(ydl.cookiejar, http.cookiejar.CookieJar)
        return {cookie.name: cookie.value for cookie in ydl.cookiejar}


def test_browser_profile_comes_first_and_the_file_is_the_fallback(environment, tmp_path):
    line = ".youtube.com\tTRUE\t/\tTRUE\t4102444800\tLOGIN_INFO\texported\n"
    (tmp_path / "cookies" / "c.txt").write_text(f"# Netscape HTTP Cookie File\n{line}")
    profile = firefox_profile(tmp_path / "profile")
    both = NetworkSettings("c.txt", cookies_browser=f"firefox:{profile}")
    assert cookies(both) == {"LOGIN_INFO": "fresh"}
    assert cookies(both.for_attempt(refresh=True)) == {"LOGIN_INFO": "exported"}
    broken = NetworkSettings("c.txt", cookies_browser=f"firefox:{tmp_path}/missing/")
    assert cookies(broken) == {"LOGIN_INFO": "exported"}
    with pytest.raises(youtube.Invalid, match="could not find firefox"):
        cookies(NetworkSettings(cookies_browser=f"firefox:{tmp_path}/missing/"))


def test_browser_setting_is_checked(client, tmp_path):
    profile = firefox_profile(tmp_path / "profile")
    for value, status in (
        (f"firefox:{profile}", 200),
        ("firefox", 200),
        ("", 200),
        ("netscape", 422),
        (f"firefox:{tmp_path}/missing", 422),
    ):
        assert client.put("/api/settings", json={"cookies_browser": value}).status_code == status


def test_yt_dlp_is_set_up_for_youtube(environment):
    environment.setenv("YOUTUBE_POT_URL", "http://pot:4416")
    get_config.cache_clear()
    with youtube._session(NetworkSettings()) as ydl:
        arguments = ydl.params["extractor_args"]
        assert arguments["youtube"]["player_client"] == ["default", "web_safari"]
        assert arguments["youtubepot-bgutilhttp"]["base_url"] == ["http://pot:4416"]
        extractor = ydl.get_info_extractor("Youtube")
        extractor.initialize()
        providers = extractor._pot_director.providers
        assert "BgUtilHTTP" in providers


def test_migration_of_a_populated_database(environment):
    config = Config(Path(backend.__file__).with_name("alembic.ini"))
    command.upgrade(config, "0002")
    connection = sqlite3.connect(get_config().database_path)
    connection.executescript("""
        INSERT INTO users (id, role, created_at) VALUES ('local', 'admin', '2026-01-01');
        INSERT INTO tracks (id, source, source_id, title, artist, album, duration_ms, youtube_id,
                            audio_source, audio_source_id, resolve_score, resolve_state, created_at)
            VALUES (1, 'deezer', '5', 'A', 'X', '', 1000, 'aaaaaaaaaaa', 'youtube',
                    'aaaaaaaaaaa', 90, 'ok', '2026-01-01');
        INSERT INTO settings (key, value) VALUES ('audio_chain', 'soundcloud,youtube');
        INSERT INTO queue (track_id, position) VALUES (1, 0);
    """)
    connection.commit()
    db.run_migrations()
    row = connection.execute("SELECT youtube_id, resolve_score FROM tracks").fetchone()
    assert row == ("aaaaaaaaaaa", 90)
    assert connection.execute("SELECT user_id, value FROM settings").fetchall() == [
        ("local", "soundcloud,youtube")
    ]
    assert connection.execute("SELECT count(*) FROM queue").fetchone() == (1,)
    connection.close()


def test_migration_removes_previews(environment):
    config = Config(Path(backend.__file__).with_name("alembic.ini"))
    command.upgrade(config, "0003")
    connection = sqlite3.connect(get_config().database_path)
    connection.executescript("""
        INSERT INTO users (id, role, created_at) VALUES ('local', 'admin', '2026-01-01');
        INSERT INTO tracks (id, title, artist, album, duration_ms, youtube_id, audio_source,
                            audio_source_id, resolve_state, is_preview, cached_path, created_at)
            VALUES (1, 'A', 'X', '', 1, NULL, 'deezer_preview', '5', 'ok', 1, '/x', '2026-01-01'),
                   (2, 'B', 'X', '', 1, 'b', 'youtube', 'b', 'manual', 1, '/x', '2026-01-01'),
                   (3, 'C', 'X', '', 1, NULL, NULL, NULL, 'failed', 0, NULL, '2026-01-01');
        INSERT INTO settings (key, value) VALUES ('audio_chain', 'youtube,deezer_preview');
    """)
    connection.commit()
    db.run_migrations()
    assert connection.execute(
        "SELECT audio_source, resolve_state, cached_path FROM tracks ORDER BY id"
    ).fetchall() == [(None, "pending", None), ("youtube", "manual", None), (None, "pending", None)]
    assert connection.execute("SELECT value FROM settings").fetchall() == [("youtube",)]
    connection.close()


def test_failing_token_service_is_skipped_for_a_while(environment):
    environment.setattr(youtube, "token_service", youtube.TokenService())

    def policy(ydl):
        return ydl.params["extractor_args"]["youtube"].get("fetch_pot")

    with youtube._session(NetworkSettings()) as ydl:
        assert policy(ydl) is None
        ydl.report_warning("[youtube] [pot] Error fetching PO Token from x: HTTP Error 500")
        assert policy(ydl) == ["never"]
    with youtube._session(NetworkSettings()) as ydl:
        assert policy(ydl) == ["never"]
    assert "HTTP Error 500" in youtube.token_service.error
    environment.setattr(youtube.TokenService, "PAUSE_SECONDS", 0)
    with youtube._session(NetworkSettings()) as ydl:
        assert policy(ydl) is None
