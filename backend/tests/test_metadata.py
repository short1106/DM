"""The catalogue adapters against recorded answers of the real services.

The files in `recorded/` were taken from the live APIs. Fields the adapters do not read were
removed, and the playlist was shortened to three tracks.
"""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from backend import metadata
from backend.errors import Invalid, NotFound, Unavailable, UpstreamError
from backend.metadata import parse_playlist_ref
from backend.metadata.deezer import DeezerProvider
from backend.metadata.itunes import ITunesProvider
from backend.services.health import get_health

RECORDED = {
    file.stem: json.loads(file.read_text("utf-8"))
    for file in Path(__file__).with_name("recorded").glob("*.json")
}


class Replay(httpx.MockTransport):
    """Answers like the live service. Keys are paths, or paths with one query parameter."""

    def __init__(self, routes):
        super().__init__(self._answer)
        self.routes, self.requests = routes, []

    def _answer(self, request):
        self.requests.append(request.url)
        names = [f"{request.url.path}?{k}={v}" for k, v in request.url.params.items()]
        for name in [*names, request.url.path]:
            if name in self.routes:
                answer = self.routes[name]
                if isinstance(answer, list):
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                if isinstance(answer, httpx.Response):
                    return answer
                recording = RECORDED[answer]
                return httpx.Response(recording["status"], json=recording["body"])
        raise AssertionError(f"Nothing recorded for {request.url}")


DEEZER = {
    "/search": "deezer_search",
    "/search?index=3": "deezer_search_next",
    "/track/67238735": "deezer_track",
    "/album/6575789": "deezer_album",
    "/album/999999999999": "deezer_missing",
    "/artist/27": "deezer_artist",
    "/artist/27/top": "deezer_artist_top",
    "/artist/27/albums": "deezer_artist_albums",
    "/playlist/1313621735": "deezer_playlist",
}
ITUNES = {
    "/search": "itunes_search",
    "/lookup?id=617154241": "itunes_album",
    "/lookup?entity=song": "itunes_artist_songs",
    "/lookup?entity=album": "itunes_artist_albums",
    "/lookup?id=999999999999": "itunes_missing",
}


def deezer(**routes):
    replay = Replay(DEEZER | routes)
    provider = DeezerProvider(replay)
    provider.waits = []
    provider.api._sleep = provider.waits.append
    provider.replay = replay
    return provider


def itunes(**routes):
    provider = ITunesProvider(Replay(ITUNES | routes))
    provider.api._sleep = lambda _: None
    return provider


# --- Deezer -----------------------------------------------------------------------------------


def test_deezer_track():
    track = deezer().get_track("67238735")
    assert (track.source, track.source_id, track.isrc) == ("deezer", "67238735", "USQX91300108")
    assert track.title.startswith("Get Lucky")
    assert track.artist.startswith("Daft Punk, ")
    assert track.album == "Random Access Memories"
    assert track.duration_ms == RECORDED["deezer_track"]["body"]["duration"] * 1000
    assert urlparse(track.cover_url).hostname.endswith("dzcdn.net")


def test_deezer_search_follows_next_links():
    provider = deezer()
    hits = provider.search("daft punk", "track", 5)
    pages = [RECORDED[name]["body"]["data"] for name in ("deezer_search", "deezer_search_next")]
    assert [hit.source_id for hit in hits] == [str(item["id"]) for item in sum(pages, [])][:5]
    assert len(provider.replay.requests) == 2
    # The query must survive on the way to the second page.
    assert parse_qs(provider.replay.requests[1].query.decode())["q"] == ["daft punk"]


def test_deezer_containers():
    provider = deezer()
    album = provider.get_album("6575789")
    assert (album.name, album.release_date) == ("Random Access Memories", "2013-05-17")
    assert len(album.tracks) == album.total_tracks == 13
    assert {track.album for track in album.tracks} == {album.name}
    assert all(track.cover_url for track in album.tracks)

    artist = provider.get_artist("27")
    assert artist.name == "Daft Punk" and artist.tracks and artist.albums
    assert {album.artist for album in artist.albums} == {"Daft Punk"}

    playlist = provider.get_playlist("1313621735", "local")
    assert (playlist.name, playlist.owner) == ("Top USA", "Deezer Charts")
    assert len(playlist.tracks) == 3


def test_deezer_errors_inside_successful_answers():
    with pytest.raises(NotFound):
        deezer().get_album("999999999999")
    quota = httpx.Response(200, json={"error": {"code": 4, "message": "Quota limit exceeded"}})
    provider = deezer(**{"/track/67238735": [quota, "deezer_track"]})
    assert provider.get_track("67238735").isrc
    assert max(provider.waits) >= 0.5


def test_backoff_respects_retry_after():
    limited = httpx.Response(429, headers={"Retry-After": "7"})
    provider = deezer(**{"/track/67238735": [limited, "deezer_track"]})
    assert provider.get_track("67238735").isrc
    assert 7 in provider.waits

    provider = deezer(**{"/track/67238735": httpx.Response(429, headers={"Retry-After": "300"})})
    with pytest.raises(Unavailable) as refused:
        provider.get_track("67238735")
    assert refused.value.retry_after == 300 and refused.value.outage


def test_unreachable_after_repeated_server_errors():
    provider = deezer(**{"/track/67238735": httpx.Response(503)})
    with pytest.raises(UpstreamError) as failed:
        provider.get_track("67238735")
    assert failed.value.outage and len(provider.replay.requests) == 4


def test_deezer_is_asked_at_most_ten_times_a_second():
    provider = deezer()
    for _ in range(11):
        provider.get_track("67238735")
    # Nothing really slept, so the last wait is the whole distance to the eleventh slot.
    assert 0.8 < provider.waits[-1] <= 1.0


def test_requests_do_not_pile_up_behind_the_limit():
    provider = itunes()
    for _ in range(11):
        provider.search("x", "track", 3)
    with pytest.raises(Unavailable) as refused:
        provider.search("x", "track", 3)
    assert refused.value.retry_after == 5 and not refused.value.outage


# --- iTunes -----------------------------------------------------------------------------------


def test_itunes():
    provider = itunes()
    hits = provider.search("daft punk get lucky", "track", 3)
    assert hits and all(hit.source == "itunes" and hit.duration_ms > 30_000 for hit in hits)
    assert "600x600bb" in hits[0].cover_url
    assert provider.search("rock", "playlist", 5) == []

    album = provider.get_album("617154241")
    assert album.name == "Random Access Memories" and album.artist_id == "5468295"
    assert album.tracks[0].title == "Give Life Back to Music"

    artist = provider.get_artist("5468295")
    assert artist.name == "Daft Punk" and artist.tracks and artist.albums
    with pytest.raises(NotFound):
        provider.get_album("999999999999")


# --- Choosing a provider ----------------------------------------------------------------------


@pytest.fixture
def sources(environment, request):
    """The app with Deezer and iTunes. Routes can be replaced through `deezer.replay.routes`."""
    environment.setenv("METADATA_PROVIDER", "deezer")
    environment.setenv("METADATA_FALLBACK", "itunes")
    primary, fallback = deezer(), itunes()
    environment.setitem(metadata.PROVIDERS, "deezer", lambda: primary)
    environment.setitem(metadata.PROVIDERS, "itunes", lambda: fallback)
    return primary, request.getfixturevalue("client")


def search(client, **params):
    response = client.get("/api/search", params={"q": "daft punk", "limit": 3} | params)
    assert response.status_code == 200, response.text
    return response.json()


def test_search_without_login_uses_deezer(sources):
    _, client = sources
    tracks = search(client)["tracks"]
    assert {track["source"] for track in tracks} == {"deezer"}
    assert all(track["spotify_id"] is None for track in tracks)
    # The same recording keeps its local ID.
    assert search(client)["tracks"][0]["id"] == tracks[0]["id"]


def test_itunes_answers_when_deezer_has_nothing(sources):
    primary, client = sources
    primary.replay.routes["/search"] = "deezer_search_empty"
    assert {track["source"] for track in search(client)["tracks"]} == {"itunes"}
    primary.replay.routes["/search"] = httpx.Response(503)
    for _ in range(3):
        assert {track["source"] for track in search(client)["tracks"]} == {"itunes"}
    assert get_health().is_degraded("deezer")


def test_ids_name_their_source(sources):
    _, client = sources
    album = client.get("/api/albums/deezer:6575789").json()
    assert album["id"] == "deezer:6575789" and album["artist_id"] == "deezer:27"
    assert client.get("/api/albums/6575789").json()["id"] == "deezer:6575789"
    assert client.get("/api/albums/itunes:617154241").json()["id"] == "itunes:617154241"
    assert client.get("/api/artists/deezer:27").json()["name"] == "Daft Punk"
    assert client.get("/api/tracks/deezer:67238735").json()["isrc"] == "USQX91300108"


def test_import_of_a_public_deezer_playlist(sources):
    _, client = sources
    imported = client.post("/api/playlists/deezer:1313621735/import")
    assert imported.status_code == 201
    body = imported.json()
    assert (body["source"], body["source_id"], body["spotify_id"]) == (
        "deezer",
        "1313621735",
        None,
    )
    assert len(body["items"]) == 3


def test_provider_is_chosen_by_configuration(client):
    """The other tests run with METADATA_PROVIDER=spotify and unchanged code."""
    tracks = client.get("/api/search", params={"q": "lied"}).json()["tracks"]
    assert {track["source"] for track in tracks} == {"spotify"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1313621735", ("deezer", "1313621735")),
        ("deezer:1313621735", ("deezer", "1313621735")),
        ("https://www.deezer.com/de/playlist/1313621735?utm=x", ("deezer", "1313621735")),
        ("37i9dQZF1DXcBWIGoYBM5M", ("spotify", "37i9dQZF1DXcBWIGoYBM5M")),
        ("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M", ("spotify", "37i9dQZF1DXcBWIGoYBM5M")),
        (
            "https://open.spotify.com/intl-de/playlist/37i9dQZF1DXcBWIGoYBM5M?si=1",
            ("spotify", "37i9dQZF1DXcBWIGoYBM5M"),
        ),
    ],
)
def test_playlist_references(text, expected):
    assert parse_playlist_ref(text) == expected


@pytest.mark.parametrize("text", ["nope", "itunes:1", "deezer:abc", "../../x"])
def test_invalid_playlist_references(text):
    with pytest.raises(Invalid):
        parse_playlist_ref(text)
