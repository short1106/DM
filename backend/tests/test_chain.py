import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from yt_dlp.utils import DownloadError

from backend.audio import sources
from backend.db import session_scope
from backend.metadata import TrackMeta
from backend.services import audio, health, resolver, youtube
from backend.services.library import upsert_tracks
from backend.services.youtube import NetworkSettings, Video
from backend.tests.fakes import SECONDS, video_id


@pytest.fixture
def chain(client, environment, audio_url, tmp_path_factory):
    """Both sources offer every track. Tests change `files`, `hits` or raise errors."""
    folder = tmp_path_factory.mktemp("variants")
    for name, seconds, bitrate in (
        ("short", 12, "160k"),
        ("long", SECONDS + 8, "160k"),
        ("poor", SECONDS, "48k"),
    ):
        command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=duration={seconds}"]
        command += ["-ac", "2", "-c:a", "libopus", "-b:a", bitrate, "-vbr", "off"]
        subprocess.run([*command, str(folder / f"{name}.webm")], check=True)

    class Chain:
        files = {"youtube": f"{audio_url}/a.webm", "soundcloud": f"{audio_url}/a.webm"}
        hits = {name: [("Testband", SECONDS)] for name in ("youtube", "soundcloud")}
        searches: list[str] = []
        short = (folder / "short.webm").as_uri()
        long = (folder / "long.webm").as_uri()
        poor = (folder / "poor.webm").as_uri()

    state = Chain()

    def search(name, make_id):
        def run(query, limit, network):
            state.searches.append(name)
            hits = state.hits[name]
            if isinstance(hits, Exception):
                raise hits
            title = query.replace("Testband", "").strip(' -"')
            return [Video(make_id(n), title, who, length) for n, (who, length) in enumerate(hits)]

        return run

    def url(name):
        def run(_):
            if isinstance(state.files[name], Exception):
                raise state.files[name]
            return state.files[name]

        return run

    session = youtube._session

    def allow_files(*args, **options):
        return session(*args, **options, enable_file_urls=True)

    environment.setattr(youtube, "_session", allow_files)
    environment.setattr(resolver, "search_videos", search("youtube", video_id))
    environment.setattr(resolver, "search_sounds", search("soundcloud", str))
    environment.setattr(youtube, "watch_url", url("youtube"))
    environment.setattr(youtube, "sound_url", url("soundcloud"))
    Chain.searches = []
    settings = {"audio_chain": "youtube,soundcloud", "prefetch_count": 0}
    assert client.put("/api/settings", json=settings).status_code == 200
    return state


def play(client, track):
    response = client.get(f"/api/stream/{track['id']}")
    return response, client.get(f"/api/tracks/{track['id']}").json()


def test_first_source_wins(client, chain, tracks):
    response, track = play(client, tracks[0])
    assert response.status_code == 200
    assert (track["audio_source"], track["youtube_id"]) == ("youtube", video_id(0))
    assert "soundcloud" not in chain.searches


@pytest.mark.parametrize("variant", ["short", "poor"])
def test_file_that_fails_the_gate_leads_to_the_next_source(client, chain, tracks, variant):
    chain.files["youtube"] = getattr(chain, variant)
    response, track = play(client, tracks[0])
    assert response.status_code == 200
    assert (track["audio_source"], track["resolve_state"]) == ("soundcloud", "ok")
    assert track["youtube_id"] is None
    assert audio.get_audio().cache.path_of("soundcloud:0", audio.OPUS).exists()


@pytest.mark.parametrize("listing", [("Testband", SECONDS + 7), ("Somebody", SECONDS)])
def test_listing_that_fails_the_gate_is_not_downloaded(client, chain, tracks, listing):
    chain.hits["youtube"] = [listing]
    chain.files["youtube"] = AssertionError("must not be downloaded")
    assert play(client, tracks[0])[1]["audio_source"] == "soundcloud"


def test_next_candidate_is_used_before_the_next_source(client, chain, tracks):
    chain.hits["youtube"] = [("Somebody", SECONDS), ("Testband", SECONDS)]
    assert play(client, tracks[0])[1]["youtube_id"] == video_id(1)


def test_closest_version_is_used_when_no_source_has_an_exact_one(client, chain, tracks):
    # Longer than the catalogue says, and the file is as long as the listing promises.
    chain.hits = {"youtube": [("Testband", SECONDS + 8)], "soundcloud": []}
    chain.files["youtube"] = chain.long
    response, track = play(client, tracks[0])
    assert response.status_code == 200
    assert track["resolve_state"] == "ok" and track["youtube_id"] == video_id(0)
    assert chain.searches.index("soundcloud") < len(chain.searches) - 1


def test_track_without_a_length_learns_it(client, chain):
    with session_scope() as db:
        meta = TrackMeta("file", "abc", "Lied 1", "Testband", "", 0)
        track_id = upsert_tracks(db, [meta])[0].id
    response, track = play(client, {"id": track_id})
    assert response.status_code == 200
    assert track["duration_ms"] == SECONDS * 1000 and track["cover_url"]
    with session_scope() as db:
        assert upsert_tracks(db, [meta])[0].duration_ms == SECONDS * 1000


def test_exhausted_chain_fails_for_good(client, chain, tracks):
    chain.files = {"youtube": chain.short, "soundcloud": chain.poor}
    response, track = play(client, tracks[0])
    assert response.status_code == 409
    assert track["resolve_state"] == "failed"
    assert track["resolve_error_source"] == "soundcloud"
    assert "SoundCloud" in track["resolve_error"] and "kbit/s" in track["resolve_error"]
    searches = len(chain.searches)
    assert play(client, tracks[0])[0].status_code == 409
    assert len(chain.searches) == searches


def test_outage_is_retried_on_the_next_play(client, chain, tracks):
    chain.hits["youtube"] = []
    chain.files["soundcloud"] = DownloadError("HTTP Error 503: Service Unavailable")
    response, track = play(client, tracks[0])
    assert response.status_code == 502 and track["resolve_error_source"] == "soundcloud"
    chain.files["soundcloud"] = chain.files["youtube"]
    response, track = play(client, tracks[0])
    assert response.status_code == 200
    assert track["resolve_state"] == "ok" and track["resolve_error_source"] is None


def test_manual_choice_skips_the_gate_and_the_chain(client, chain, tracks):
    chain.files["youtube"] = chain.short
    url = f"/api/resolve/{tracks[0]['id']}"
    client.put(url, json={"youtube_id": video_id(7)})
    response, track = play(client, tracks[0])
    assert response.status_code == 200
    assert (track["resolve_state"], track["youtube_id"]) == ("manual", video_id(7))
    chain.files["youtube"] = DownloadError("Video unavailable")
    client.put(url, json={"youtube_id": video_id(8)})
    response, track = play(client, tracks[0])
    assert response.status_code == 502 and track["youtube_id"] == video_id(8)


def test_order_and_choice_of_sources_is_a_setting(client, chain, tracks):
    client.put("/api/settings", json={"audio_chain": "soundcloud"})
    assert play(client, tracks[0])[1]["audio_source"] == "soundcloud"
    for bad in ("", "deezer", "youtube,youtube"):
        assert client.put("/api/settings", json={"audio_chain": bad}).status_code == 422


def test_repeated_outage_degrades_the_source_for_everyone(client, chain, tracks):
    chain.files["youtube"] = DownloadError("Sign in to confirm you're not a bot")
    for track in tracks[:3]:
        assert play(client, track)[1]["audio_source"] == "soundcloud"
    status = {s["name"]: s for s in client.get("/api/sources").json()}
    assert status["youtube"]["status"] == "degraded"
    assert 590 <= status["youtube"]["retry_in"] <= 600
    assert status["soundcloud"]["status"] == "ok"

    searches = chain.searches.count("youtube")
    play(client, tracks[3])
    assert chain.searches.count("youtube") == searches
    client.put("/api/settings", json={"audio_chain": "youtube"})
    response, track = play(client, tracks[4])
    assert response.status_code == 503 and "gestört" in track["resolve_error"]

    chain.files["youtube"] = chain.files["soundcloud"]
    assert client.post("/api/admin/sources/youtube/reset").status_code == 200
    assert play(client, tracks[4])[0].status_code == 200


def test_degraded_state_ends_by_itself():
    now = [0.0]
    status = health.SourceHealth()
    status._now = lambda: now[0]
    for _ in range(2):
        status.record_failure("youtube", "x")
    status.record_success("youtube")
    for _ in range(3):
        assert not status.is_degraded("youtube")
        status.record_failure("youtube", "x")
    assert status.is_degraded("youtube")
    now[0] = 601
    assert not status.is_degraded("youtube")


def test_cache_is_shared_between_tracks_with_the_same_recording(client, chain, tracks, environment):
    calls = []
    original = youtube.download_audio
    environment.setattr(
        youtube, "download_audio", lambda *args: calls.append(args[0]) or original(*args)
    )
    play(client, tracks[0])
    play(client, tracks[1])
    assert calls == [video_id(0)]
    stats = client.get("/api/admin/stats").json()
    assert (stats["downloads_total"], stats["cache_files"]) == (1, 1)


def test_playing_track_stops_a_running_prefetch(client, environment, tracks):
    """End to end with one slot: the prefetch thread is told to stop, then starts over."""
    service = audio.get_audio()
    environment.setattr(service.slots, "_semaphore", type(service.slots._semaphore)(1))
    prefetching, attempts = threading.Event(), []
    original = youtube.download_audio

    def slow(video, selector, directory, network, cancelled):
        attempts.append(video)
        if video == video_id(2) and attempts.count(video) == 1:
            prefetching.set()
            assert cancelled.wait(10)
            raise youtube.DownloadCancelled
        return original(video, selector, directory, network, cancelled)

    environment.setattr(youtube, "download_audio", slow)
    client.put("/api/settings", json={"prefetch_count": 1})
    order = [t["id"] for t in tracks[:2]]
    client.post("/api/queue", json={"track_ids": order, "mode": "replace"})
    assert client.get(f"/api/stream/{order[0]}?pos=0").status_code == 200
    assert prefetching.wait(10)
    assert client.get(f"/api/stream/{tracks[4]['id']}").status_code == 200
    deadline = time.monotonic() + 10
    while attempts.count(video_id(2)) < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert attempts == [video_id(1), video_id(2), video_id(5), video_id(2)]


def test_simultaneous_requests_share_one_download(client, tracks, downloads):
    client.put("/api/settings", json={"prefetch_count": 0})
    with ThreadPoolExecutor(4) as pool:
        url = f"/api/stream/{tracks[0]['id']}"
        codes = [r.status_code for r in pool.map(client.get, [url] * 4)]
    assert codes == [200] * 4 and downloads == [video_id(1)]


def test_cancelling_reaches_yt_dlp(audio_url, tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, "watch_url", lambda _: f"{audio_url}/a.webm")
    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(youtube.DownloadCancelled):
        youtube.download_audio(video_id(1), "best", tmp_path / "x", NetworkSettings(), cancelled)


def test_soundcloud_search_reads_flat_results(monkeypatch):
    entries = [
        {"id": 123, "title": "Lied", "uploader": "Testband", "duration": 20.5},
        {"id": "bad/../id", "title": "x"},
    ]
    queries = []

    def extract(self, url, download=True):
        queries.append(url)
        return {"entries": entries}

    monkeypatch.setattr(youtube.YoutubeDL, "extract_info", extract)
    found = youtube.search_sounds("Testband Lied", 5, NetworkSettings())
    assert queries == ["scsearch5:Testband Lied"]
    assert found == [Video("123", "Lied", "Testband", 20.5)]
    assert youtube.sound_url("123") == "https://api.soundcloud.com/tracks/123"


def test_every_source_is_registered_under_its_name():
    assert {name: s.name for name, s in sources.SOURCES.items()} == {
        "youtube": "youtube",
        "soundcloud": "soundcloud",
    }
