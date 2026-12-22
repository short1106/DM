"""The preview at the end of the chain, cookies, bot checks and the diagnosis."""

import http.cookiejar
import re
import sqlite3
import subprocess
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from yt_dlp.utils import DownloadError

import backend
from backend import db
from backend.audio import preview
from backend.config import get_config
from backend.metadata import get_catalog
from backend.services import diagnostics, resolver, youtube
from backend.services.youtube import NetworkSettings, Video
from backend.tests.fakes import SECONDS, video_id

BOT = "\x1b[0;31mERROR:\x1b[0m [youtube] x: Sign in to confirm you’re not a bot. Use --cookies"
PREVIEW_URL = "https://cdnt-preview.dzcdn.net/api/x.mp3"


@pytest.fixture(scope="session")
def excerpt(tmp_path_factory):
    file = tmp_path_factory.mktemp("preview") / "x.mp3"
    source = ["-f", "lavfi", "-i", "anoisesrc=duration=30", "-ac", "2", "-b:a", "128k"]
    subprocess.run(["ffmpeg", "-v", "error", *source, str(file)], check=True)
    return file.read_bytes()


@pytest.fixture
def sources(client, environment, audio_url, excerpt):
    """YouTube asks for a sign-in, SoundCloud finds nothing, Deezer has an excerpt."""

    class Sources:
        youtube = DownloadError(BOT)
        attempts = 0
        preview: str | None = PREVIEW_URL
        preview_answer = httpx.Response(200, content=excerpt)

    state = Sources()

    def watch_url(_):
        state.attempts += 1
        if isinstance(state.youtube, Exception):
            raise state.youtube
        return state.youtube

    def deezer(request):
        # `deezer:7` is found by ISRC, other lookups are for that ID.
        assert re.fullmatch(r"/track/(isrc:DETEST\d+|7)", request.url.path)
        body = {
            "id": 7,
            "title": "Lied",
            "artist": {"name": "Testband"},
            "duration": SECONDS,
            "preview": state.preview,
        }
        return httpx.Response(200, json=body)

    environment.setattr(youtube, "watch_url", watch_url)
    environment.setattr(resolver, "search_sounds", lambda *_: [])
    environment.setattr(
        get_catalog().provider("deezer").api,
        "_http",
        httpx.Client(transport=httpx.MockTransport(deezer)),
    )
    environment.setattr(
        preview,
        "_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(lambda _: state.preview_answer)),
    )
    chain = {"audio_chain": "youtube,soundcloud,deezer_preview", "prefetch_count": 0}
    assert client.put("/api/settings", json=chain).status_code == 200
    state.full = f"{audio_url}/a.webm"
    return state


def play(client, track, **headers):
    response = client.get(f"/api/stream/{track['id']}", headers=headers)
    return response, client.get(f"/api/tracks/{track['id']}").json()


def youtube_status(client):
    return next(s for s in client.get("/api/sources").json() if s["name"] == "youtube")


def test_preview_plays_and_names_youtube_as_the_reason(client, sources, tracks):
    response, track = play(client, tracks[0], Range="bytes=100-199")
    assert response.status_code == 206
    assert re.fullmatch(r"bytes 100-199/\d+", response.headers["content-range"])
    assert (track["is_preview"], track["audio_source"]) == (True, "deezer_preview")
    assert track["resolve_state"] == "ok"
    # SoundCloud failed later, but that must not hide what happened at YouTube.
    assert track["resolve_error_source"] == "youtube"
    assert "YouTube" in track["resolve_error"] and "Bot-Abfrage" in track["resolve_error"]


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


def test_reason_survives_the_pause_of_youtube(client, sources, tracks):
    for track in tracks[:4]:
        _, track = play(client, track)
    assert sources.attempts == 6
    assert "gestört" in track["resolve_error"] and "Bot-Abfrage" in track["resolve_error"]


def test_seeking_in_a_preview_does_not_ask_youtube_again(client, sources, tracks):
    for _ in range(3):
        assert play(client, tracks[0], Range="bytes=0-9")[0].status_code == 206
    assert sources.attempts == 2


def test_full_track_replaces_the_preview_once_youtube_works(client, sources, tracks):
    play(client, tracks[0])
    sources.youtube = sources.full
    assert client.post("/api/admin/sources/youtube/reset").status_code == 200
    response, track = play(client, tracks[0], Range="bytes=5000-5999")
    assert response.status_code == 206 and len(response.content) == 1000
    assert (track["is_preview"], track["audio_source"]) == (False, "youtube")
    assert track["youtube_id"] == video_id(1) and track["resolve_error"] is None
    assert youtube_status(client)["problem"] is None


def test_manual_choice_survives_a_preview(client, sources, tracks):
    client.put(f"/api/resolve/{tracks[0]['id']}", json={"youtube_id": video_id(9)})
    response, track = play(client, tracks[0])
    assert response.status_code == 200 and track["is_preview"]
    assert (track["resolve_state"], track["youtube_id"]) == ("manual", video_id(9))


def test_all_stages_exhausted_names_the_last_one(client, sources, tracks):
    sources.preview = None
    response, track = play(client, tracks[0])
    assert response.status_code == 409
    assert (track["resolve_state"], track["is_preview"]) == ("failed", False)
    assert track["resolve_error_source"] == "deezer_preview"


def test_preview_address_must_belong_to_deezer(client, sources, tracks):
    sources.preview = "http://169.254.169.254/latest"
    assert play(client, tracks[0])[0].status_code == 502


# --- Diagnosis --------------------------------------------------------------------------------


@pytest.fixture
def reference(environment, sources):
    video = Video(video_id(1), "Never Gonna Give You Up", "Rick Astley", 213)
    sound = Video("300585048", "Sky High", "Elektronomia", 236)
    environment.setattr(resolver, "search_videos", lambda *_: [video])
    environment.setattr(resolver, "search_sounds", lambda *_: [sound])
    environment.setattr(youtube, "sound_url", lambda _: sources.full)
    environment.setattr(preview.DeezerPreviewSource, "_find", lambda *_: "7")


def stages(client):
    body = client.get("/api/diagnostics/audio").json()
    return {stage["name"]: stage for stage in body["stages"]}


def test_diagnosis_loads_real_bytes(client, sources, reference, environment):
    environment.setattr(diagnostics, "SAMPLE_BYTES", 100_000)
    sources.youtube = sources.full
    result = stages(client)
    assert list(result) == ["youtube", "soundcloud", "deezer_preview"]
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
    row = connection.execute("SELECT youtube_id, resolve_score, is_preview FROM tracks").fetchone()
    assert row == ("aaaaaaaaaaa", 90, 0)
    assert connection.execute("SELECT user_id, value FROM settings").fetchall() == [
        ("local", "soundcloud,youtube,deezer_preview")
    ]
    assert connection.execute("SELECT count(*) FROM queue").fetchone() == (1,)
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
