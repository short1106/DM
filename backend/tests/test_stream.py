import os
import subprocess
import time

from yt_dlp.utils import DownloadError

from backend.services import audio, youtube
from backend.services.audio import AAC, OPUS, AudioCache
from backend.tests.fakes import SECONDS, video_id


def wait_for(condition, seconds=20):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError("condition was not met in time")


def cached(client, number, audio_format=OPUS):
    return audio.get_audio().cache.root / video_id(number) / audio_format.filename


def test_range_requests(client, tracks):
    url = f"/api/stream/{tracks[0]['id']}"
    full = client.get(url)
    size = len(full.content)
    assert full.status_code == 200
    assert full.headers["accept-ranges"] == "bytes"
    assert full.headers["content-type"] == "audio/webm"

    part = client.get(url, headers={"Range": "bytes=100-199"})
    assert part.status_code == 206
    assert part.headers["content-range"] == f"bytes 100-199/{size}"
    assert part.content == full.content[100:200]

    rest = client.get(url, headers={"Range": "bytes=1000-"})
    assert rest.headers["content-range"] == f"bytes 1000-{size - 1}/{size}"
    resumed = client.get(url, headers={"Range": "bytes=0-9", "If-Range": full.headers["etag"]})
    assert resumed.status_code == 206
    assert client.get(url, headers={"Range": f"bytes={size}-"}).status_code == 416


def probe(path, entries):
    command = ["ffprobe", "-v", "error", "-show_entries", entries, "-of", "csv=p=0", str(path)]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.split()


def test_opus_and_fragmented_aac(client, tracks):
    track = tracks[0]["id"]
    client.get(f"/api/stream/{track}")
    client.put("/api/settings", json={"audio_format": "aac"})
    response = client.get(f"/api/stream/{track}")
    assert response.headers["content-type"] == "audio/mp4"
    assert response.content.count(b"moof") >= SECONDS // 5
    assert b"sidx" in response.content[:2000]
    for audio_format, codec in ((OPUS, "opus"), (AAC, "aac")):
        file = cached(client, 1, audio_format)
        name, duration = probe(file, "stream=codec_name:format=duration")
        assert name == codec
        assert abs(float(duration) - SECONDS) < 0.5
    assert client.get("/api/tracks/track1").json()["resolve_state"] == "ok"


def test_resolved_and_downloaded_only_once(client, tracks, downloads):
    client.put("/api/settings", json={"prefetch_count": 0})
    for _ in range(3):
        client.get(f"/api/stream/{tracks[0]['id']}")
    assert downloads == [video_id(1)]


def test_prefetch_follows_the_queue(client, tracks):
    order = [tracks[0]["id"], tracks[4]["id"], tracks[2]["id"], tracks[3]["id"]]
    client.post("/api/queue", json={"track_ids": order, "mode": "replace"})
    client.get(f"/api/stream/{order[0]}", params={"pos": 0})
    wait_for(lambda: cached(client, 5).exists() and cached(client, 3).exists())
    assert not cached(client, 4).exists()


def test_queue(client, tracks):
    first, second = tracks[0]["id"], tracks[1]["id"]
    client.post("/api/queue", json={"track_ids": [first, second], "mode": "replace"})
    queue = client.post("/api/queue", json={"track_ids": [first]}).json()
    assert [i["track"]["id"] for i in queue] == [first, second, first]
    assert client.delete(f"/api/queue/{queue[1]['id']}").status_code == 204
    assert client.delete(f"/api/queue/{queue[1]['id']}").status_code == 404
    assert len(client.get("/api/queue").json()) == 2


def test_failed_match_and_manual_override(client, tracks, downloads):
    track = tracks[8]["id"]
    response = client.get(f"/api/stream/{track}")
    assert response.status_code == 409 and "passende" in response.json()["detail"]
    assert client.get(f"/api/tracks/{track}").json()["resolve_state"] == "failed"

    candidates = client.get(f"/api/resolve/{track}/candidates").json()
    assert candidates[0]["score"] is None
    choice = {"youtube_id": candidates[0]["youtube_id"]}
    assert client.put(f"/api/resolve/{track}", json=choice).json()["resolve_state"] == "manual"
    assert client.get(f"/api/stream/{track}").status_code == 200
    assert downloads == [choice["youtube_id"]]
    bad = client.put(f"/api/resolve/{track}", json={"youtube_id": "../../../etc"})
    assert bad.status_code == 422


def test_blocked_download_retries_then_fails_and_recovers(client, tracks, monkeypatch):
    attempts = []

    def blocked(self, url, download=True):
        attempts.append(self.params.get("cookiefile"))
        raise DownloadError("ERROR: Sign in to confirm you're not a bot")

    cookies = "# Netscape HTTP Cookie File\n"
    with open("cookies/cookies.txt", "w") as file:
        file.write(cookies)
    client.put("/api/settings", json={"cookies_path": "cookies.txt"})
    track = tracks[0]["id"]
    with monkeypatch.context() as patch:
        patch.setattr(youtube.YoutubeDL, "extract_info", blocked)
        response = client.get(f"/api/stream/{track}")
    assert response.status_code == 502 and "cookies.txt" in response.json()["detail"]
    assert len(attempts) == 2 and all(attempts) and attempts[0] != attempts[1]
    with open("cookies/cookies.txt") as file:
        assert file.read() == cookies
    state = client.get(f"/api/tracks/{track}").json()
    assert state["resolve_state"] == "failed" and "blockiert" in state["resolve_error"]

    assert client.get(f"/api/stream/{track}").status_code == 200
    state = client.get(f"/api/tracks/{track}").json()
    assert state["resolve_state"] == "ok" and state["resolve_error"] is None


def test_cache_evicts_least_recently_used(client, tmp_path):
    cache = AudioCache(tmp_path / "lru", max_bytes=250)

    def add(number):
        file = cache.new_workdir() / "file"
        file.write_bytes(b"x" * 100)
        time.sleep(0.01)
        return cache.put(video_id(number), OPUS, file)

    first, second = add(1), add(2)
    time.sleep(0.01)
    modified = os.stat(first).st_mtime_ns
    assert cache.get(video_id(1), OPUS) == first
    assert os.stat(first).st_mtime_ns == modified
    third = add(3)
    assert first.exists() and third.exists()
    assert not second.parent.exists()
