import httpx
import pytest
from fastapi.testclient import TestClient

from backend import auth, config, db, metadata
from backend.services import audio, health, ratelimit, resolver, spotify, youtube
from backend.tests.fakes import FakeSpotify, fake_search, serve_audio

CHROME = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/140.0 Safari/537.36"


@pytest.fixture(scope="session")
def audio_url(tmp_path_factory):
    return serve_audio(tmp_path_factory.mktemp("audio"))


@pytest.fixture
def fake_spotify():
    return FakeSpotify()


@pytest.fixture
def environment(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "cookies").mkdir()
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "client")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "secret")
    # The tests of the Spotify adapter run without fallbacks, others choose their own sources.
    monkeypatch.setenv("METADATA_PROVIDER", "spotify")
    monkeypatch.setenv("METADATA_FALLBACK", "")
    monkeypatch.setenv("AUDIO_CHAIN", "youtube")
    monkeypatch.setenv("AUTH_PROVIDER", "local")
    monkeypatch.setenv("INVITES_REQUIRED", "false")
    ratelimit.limiter.reset()
    caches = (
        config.get_config,
        db.get_engine,
        db._session_factory,
        auth.get_auth_provider,
        metadata.get_catalog,
        health.get_health,
    )
    for cache in caches:
        cache.cache_clear()
    yield monkeypatch
    db.get_engine().dispose()
    for cache in caches:
        cache.cache_clear()


@pytest.fixture
def downloads(monkeypatch, audio_url):
    """YouTube IDs in the order they were downloaded."""
    calls = []

    def watch_url(video_id):
        calls.append(video_id)
        return f"{audio_url}/a.webm"

    monkeypatch.setattr(youtube, "watch_url", watch_url)
    monkeypatch.setattr(resolver, "search_videos", fake_search)
    return calls


@pytest.fixture
def client(environment, fake_spotify, downloads):
    fake = spotify.SpotifyClient(config.get_config(), httpx.MockTransport(fake_spotify))
    fake._sleep = lambda seconds: None
    environment.setattr(spotify, "_client", fake)
    from backend.main import app

    with TestClient(app, headers={"User-Agent": CHROME}) as test_client:
        yield test_client
    audio.close_audio()


@pytest.fixture
def tracks(client):
    """The first ten search results."""
    return client.get("/api/search", params={"q": "lied", "limit": 10}).json()["tracks"]
