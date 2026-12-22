"""Local stand-ins for Spotify and YouTube, used by the tests only.

yt-dlp and ffmpeg stay real: audio files are served by a local HTTP server and fetched by
yt-dlp's generic extractor.
"""

import functools
import http.server
import re
import subprocess
import threading
from pathlib import Path
from urllib.parse import parse_qs

import httpx

from backend.services.youtube import Video

ARTIST = {"id": "artist1", "name": "Testband", "images": []}
PLAYLIST_ID = "P" * 22
FOREIGN_PLAYLIST_ID = "F" * 22
SECONDS = 20


def video_id(number: int) -> str:
    return f"video{number:06d}"


def spotify_track(number: int, *, full: bool = True) -> dict:
    track = {
        "id": f"track{number}",
        "type": "track",
        "name": f"Lied {number}",
        "artists": [ARTIST],
        "duration_ms": SECONDS * 1000,
    }
    if full:
        track["external_ids"] = {"isrc": f"DETEST{number:06d}"}
        track["album"] = {"id": "album1", "name": "Erstes Album", "images": []}
    return track


class FakeSpotify:
    """Handler for httpx.MockTransport. Tracks 1-30 exist."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.scripted: list[httpx.Response] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.scripted:
            return self.scripted.pop(0)
        path = request.url.path
        if path == "/api/token":
            return self._token(request)
        bearer = request.headers["authorization"].removeprefix("Bearer ")
        params = request.url.params
        path = path.removeprefix("/v1")
        if path == "/search":
            return self._search(params)
        if match := re.fullmatch(r"/tracks/track(\d+)", path):
            return httpx.Response(200, json=spotify_track(int(match[1])))
        album = {
            "id": "album1",
            "name": "Erstes Album",
            "artists": [ARTIST],
            "images": [],
            "release_date": "2020-01-01",
            "total_tracks": 4,
        }
        if path == "/albums/album1":
            page = {
                "items": [spotify_track(n, full=False) for n in (1, 2)],
                "next": "https://api.spotify.com/v1/albums/album1/tracks?offset=2",
            }
            return httpx.Response(200, json=album | {"tracks": page})
        if path == "/albums/album1/tracks":
            items = [spotify_track(n, full=False) for n in (3, 4)]
            return httpx.Response(200, json={"items": items, "next": None})
        if path == "/artists/artist1":
            return httpx.Response(200, json=ARTIST)
        if path == "/artists/artist1/albums":
            return httpx.Response(200, json={"items": [album], "next": None})
        playlist = {"name": "Importliste", "description": "Von Spotify", "images": []}
        if path == f"/playlists/{PLAYLIST_ID}":
            entries = [{"item": spotify_track(n)} for n in (5, 6)] + [{"item": None}]
            contents = {"items": entries, "next": None, "total": 3}
            return httpx.Response(200, json=playlist | {"id": PLAYLIST_ID, "items": contents})
        if path == f"/playlists/{FOREIGN_PLAYLIST_ID}":
            return httpx.Response(200, json=playlist | {"id": FOREIGN_PLAYLIST_ID})
        if path == "/me/playlists" and bearer.startswith("user-"):
            own = playlist | {"id": PLAYLIST_ID, "owner": {"display_name": "Ich"}}
            return httpx.Response(200, json={"items": [own], "next": None})
        return httpx.Response(404, json={})

    @staticmethod
    def _token(request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode())
        prefix = "app" if form["grant_type"] == ["client_credentials"] else "user"
        payload = {"access_token": f"{prefix}-token", "expires_in": 3600}
        if prefix == "user":
            payload["refresh_token"] = "refresh"
        return httpx.Response(200, json=payload)

    @staticmethod
    def _search(params: httpx.QueryParams) -> httpx.Response:
        kind, limit, offset = params["type"], int(params["limit"]), int(params["offset"])
        if limit > 10:
            return httpx.Response(400, json={"error": {"message": "Invalid limit"}})
        if kind == "track":
            numbers = range(offset + 1, min(offset + limit, 30) + 1)
            items = [spotify_track(n) for n in numbers]
        elif kind == "artist":
            items = [ARTIST]
        elif kind == "album":
            items = [{"id": "album1", "name": "Erstes Album", "artists": [ARTIST], "images": []}]
        else:
            items = [None, {"id": PLAYLIST_ID, "name": "Importliste", "images": []}]
        more = kind == "track" and offset + limit < 30
        return httpx.Response(
            200, json={f"{kind}s": {"items": items, "next": "more" if more else None}}
        )


def fake_search(query: str, limit: int, network) -> list[Video]:
    """Track 9 only has versions that must be rejected, all others match."""
    number = int(re.search(r"(\d+)\"?(?: audio)?$", query)[1])
    if number == 9:
        return [Video(video_id(9), "Lied 9 (live, 10 hours)", "Someone", 36000)]
    return [
        Video(video_id(900 + number), f"Testband - Lied {number} (Live)", "Fan", SECONDS + 4),
        Video(video_id(number), f"Lied {number}", "Testband - Topic", SECONDS),
    ]


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None: ...


def serve_audio(directory: Path) -> str:
    """Serve one Opus and one AAC file and return the base URL."""
    for name, codec in (("a.webm", "libopus"), ("a.m4a", "aac")):
        subprocess.run(
            [
                *("ffmpeg", "-v", "error", "-y", "-f", "lavfi"),
                *("-i", f"sine=frequency=330:duration={SECONDS}", "-ac", "2", "-c:a", codec),
                *("-b:a", "160k", *(("-vbr", "off") if codec == "libopus" else ())),
                str(directory / name),
            ],
            check=True,
        )
    handler = functools.partial(QuietHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}"
