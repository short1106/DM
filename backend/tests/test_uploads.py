"""Finding more: uploads by others, second choices and the search beyond the catalogues."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import jwt
import pytest
from pydantic import ValidationError
from yt_dlp.utils import DownloadError

from backend.config import Config
from backend.services import resolver, uploads, youtube
from backend.services.youtube import Video
from backend.tests.fakes import SECONDS, video_id
from backend.tests.test_auth import bearer


def play(client, track):
    response = client.get(f"/api/stream/{track['id']}")
    return response, client.get(f"/api/tracks/{track['id']}").json()


@pytest.mark.parametrize(
    ("title", "length", "accepted"),
    [
        ("Testband - Lied 1 (Lyrics)", SECONDS, True),
        ("Lied 1", SECONDS, False),
        ("Testband - Lied 1 (Cover)", SECONDS, False),
        ("Testband - Lied 1", SECONDS + 4, True),
        ("Testband - Lied 2", SECONDS, False),
    ],
)
def test_exact_uploads_by_others_count(client, environment, tracks, title, length, accepted):
    hits = [Video(video_id(5), title, "Somebody", length)]
    environment.setattr(resolver, "search_videos", lambda *_: hits)
    assert (play(client, tracks[0])[0].status_code == 200) is accepted


def test_the_artist_comes_before_others(client, environment, tracks):
    hits = [
        Video(video_id(5), "Testband - Lied 1 Official Audio", "Somebody", SECONDS),
        Video(video_id(6), "Lied 1", "Testband", SECONDS + 4),
    ]
    environment.setattr(resolver, "search_videos", lambda *_: hits)
    assert play(client, tracks[0])[1]["youtube_id"] == video_id(6)


def test_blocked_video_leads_to_the_next_one(client, environment, tracks, audio_url):
    hits = [Video(video_id(n), "Lied 1", "Testband", SECONDS) for n in (5, 6)]
    tried = []

    def watch_url(wanted):
        tried.append(wanted)
        if wanted == video_id(5):
            raise DownloadError("Video unavailable. This video is not available in your country")
        return f"{audio_url}/a.webm"

    environment.setattr(resolver, "search_videos", lambda *_: hits)
    environment.setattr(youtube, "watch_url", watch_url)
    response, track = play(client, tracks[0])
    assert response.status_code == 200 and track["youtube_id"] == video_id(6)
    assert tried == [video_id(5), video_id(6)]


def test_uploads_can_be_found_and_played(client, environment, audio_url):
    environment.setattr(uploads, "MIN_SECONDS", SECONDS)
    environment.setattr(
        resolver,
        "search_videos",
        lambda *_: [
            Video(video_id(7), "DJ X - Mein Remix", "Kanal", SECONDS),
            Video(video_id(8), "Zu kurz", "Kanal", SECONDS - 1),
        ],
    )
    sounds = [Video("77", "Unreleased", "Artist", SECONDS + 30, artwork_url="https://i/x.jpg")]
    environment.setattr(resolver, "search_sounds", lambda *_: sounds)
    environment.setattr(youtube, "sound_url", lambda _: f"{audio_url}/a.webm")
    found = client.get("/api/search/uploads", params={"q": "remix"}).json()
    assert [(t["source"], t["artist"], t["title"]) for t in found] == [
        ("youtube", "DJ X", "Mein Remix"),
        ("soundcloud", "Artist", "Unreleased"),
    ]
    response, track = play(client, found[0])
    assert response.status_code == 200 and track["youtube_id"] == video_id(7)
    # The file is shorter than announced, which is what excerpts of paid tracks look like.
    assert play(client, found[1])[0].status_code == 409


def test_uploads_of_one_source_are_enough(client, environment):
    def broken(*_):
        raise youtube.UpstreamError("weg", outage=True)

    environment.setattr(resolver, "search_videos", broken)
    environment.setattr(resolver, "search_sounds", lambda *_: [Video("1", "T", "A", 100)])
    assert len(client.get("/api/search/uploads", params={"q": "x"}).json()) == 1
    environment.setattr(resolver, "search_sounds", broken)
    assert client.get("/api/search/uploads", params={"q": "x"}).status_code == 502


# --- Accounts on a public server ---------------------------------------------------------------


@pytest.fixture
def legacy(environment, downloads):
    """A Supabase project that signs with a shared secret. Its auth server knows one token."""
    valid = jwt.encode({"sub": "u1", "exp": time.time() + 600}, "s" * 32, algorithm="HS256")
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.headers["apikey"])
            ok = self.headers["Authorization"] == f"Bearer {valid}"
            self.send_response(200 if ok else 403)
            self.end_headers()
            self.wfile.write(json.dumps({"id": "u1", "email": "Chef@example.com"}).encode())

        def log_message(self, *args) -> None: ...

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    environment.setenv("AUTH_PROVIDER", "supabase")
    environment.setenv("SUPABASE_URL", f"http://127.0.0.1:{server.server_port}")
    environment.setenv("SUPABASE_ANON_KEY", "public")
    environment.setenv("INVITES_REQUIRED", "true")
    yield environment, valid, asked
    server.shutdown()


def test_projects_with_a_shared_secret(legacy):
    from fastapi.testclient import TestClient

    from backend.main import app

    _, valid, asked = legacy
    forged = jwt.encode({"sub": "u1", "exp": time.time() + 600}, "x" * 32, algorithm="HS256")
    with TestClient(app) as client:
        assert client.get("/api/me", headers=bearer(forged)).status_code == 401
        for _ in range(3):
            assert client.get("/api/me", headers=bearer(valid)).json()["id"] == "u1"
        assert asked == ["public", "public"]
        public = client.get("/api/auth/config").json()
        assert (public["provider"], public["key"]) == ("supabase", "public")


@pytest.mark.parametrize(("admin", "status"), [("chef@example.com", 200), ("other@x.de", 403)])
def test_only_the_appointed_admin_gets_in_first(legacy, admin, status):
    from fastapi.testclient import TestClient

    from backend.main import app

    environment, valid, _ = legacy
    environment.setenv("ADMIN_EMAIL", admin)
    with TestClient(app) as client:
        response = client.get("/api/me", headers=bearer(valid))
        assert response.status_code == status
        if status == 200:
            assert response.json()["role"] == "admin"


def test_public_server_needs_accounts(environment):
    environment.setenv("PUBLIC_DOMAIN", "x.duckdns.org")
    with pytest.raises(ValidationError, match="PUBLIC_DOMAIN needs accounts"):
        Config()
    environment.delenv("PUBLIC_DOMAIN")
