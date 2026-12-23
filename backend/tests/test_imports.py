import io
import json
import threading
import time
import zipfile

import pytest

from backend.errors import AppError, Invalid, NotFound, UpstreamError
from backend.metadata import TrackMeta, get_catalog
from backend.services import imports
from backend.services.imports import _from_file, find_track, get_imports
from backend.services.library_files import MAX_UPLOAD_BYTES, Entry, read_library

LIBRARY = {
    "tracks": [
        {"artist": "Testband", "album": "A", "track": "Lied 1", "uri": "spotify:track:1"},
        {"artist": "Testband", "album": "A", "track": "Lied 2", "uri": "spotify:track:2"},
        {"artist": None, "album": None, "track": None},
    ],
    "albums": [],
}
PLAYLISTS = {
    "playlists": [
        {
            "name": "Sommer",
            "items": [
                {"track": {"trackName": "Lied 2", "artistName": "Testband", "albumName": "A"}},
                {"track": None, "episode": {"episodeName": "Folge 1"}},
                {"track": {"trackName": "Gibt es nicht", "artistName": "Niemand"}},
            ],
        },
        {"name": "Leer", "items": []},
    ]
}
CSV = (
    "\ufeffTrack URI,Track Name,Artist Name(s),Album Name,Track Duration (ms),ISRC\r\n"
    'spotify:track:1,"Hallo, Welt","Eins;Zwei",Album,200040,detest000001\r\n'
    'spotify:track:2,Earfquake,"Tyler, The Creator",Igor,,\r\n'
    "spotify:local:3,,,,,\r\n"
)


def pack(files: dict[str, str | dict]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            text = content if isinstance(content, str) else json.dumps(content)
            archive.writestr(name, text)
    return buffer.getvalue()


EXPORT = pack(
    {
        "Spotify Account Data/Playlist1.json": PLAYLISTS,
        "Spotify Account Data/YourLibrary.json": LIBRARY,
        "Spotify Account Data/Userdata.json": {"playlists": "private"},
        "Spotify Account Data/StreamingHistory_music_0.json": "[broken",
    }
)


# --- Files --------------------------------------------------------------------------------------


def test_reads_the_account_data_of_spotify():
    favorites, summer = read_library("my_spotify_data.zip", EXPORT)
    assert favorites.is_favorites and [e.title for e in favorites.entries] == ["Lied 1", "Lied 2"]
    assert summer.name == "Sommer" and not summer.is_favorites
    assert [e.title for e in summer.entries] == ["Lied 2", "Gibt es nicht"]


def test_reads_csv():
    [playlist] = read_library("road_trip.csv", CSV.encode())
    assert playlist.name == "road trip" and not playlist.is_favorites
    first, second = playlist.entries
    assert first == Entry(
        "Hallo, Welt", ("Eins", "Zwei", "Eins;Zwei"), "Album", 200040, "DETEST000001"
    )
    assert "Tyler, The Creator" in second.artists and second.duration_ms is None


@pytest.mark.parametrize("name", ["liked.csv", "Liked_Songs.csv", "Lieblingssongs.csv"])
def test_recognizes_liked_songs(name):
    assert read_library(name, CSV.encode())[0].is_favorites


def test_splits_a_csv_by_its_playlist_column():
    text = "Track name;Artist name;Playlist name\nA;X;Eins\nB;X;Zwei\nC;X;Eins\n"
    lists = read_library("all.csv", text.encode())
    assert [(p.name, len(p.entries)) for p in lists] == [("Eins", 2), ("Zwei", 1)]


@pytest.mark.parametrize(
    "data", [b"", b"PK\x03\x04broken", b"{broken", b"\x89PNG\r\n\x00", b"a,b\n1,2\n", b'{"a": 1}']
)
def test_refuses_other_files(data):
    with pytest.raises(Invalid):
        read_library("x", data)


def test_refuses_archives_that_unpack_to_too_much(monkeypatch):
    monkeypatch.setattr("backend.services.library_files.MAX_FILE_BYTES", 100)
    with pytest.raises(Invalid, match="zu groß"):
        read_library("x.zip", pack({"a.csv": CSV}))


def test_uncatalogued_tracks_keep_their_details():
    uri = "spotify:track:" + "a" * 22
    text = f"Track URI,Track Name,Artist Name(s),Track Duration (ms)\n{uri},Titel,A;B,61000\n"
    [entry] = read_library("x.csv", text.encode())[0].entries
    meta = _from_file(entry)
    assert (meta.source, meta.source_id) == ("spotify", "a" * 22)
    assert (meta.title, meta.artist, meta.duration_ms) == ("Titel", "A, B", 61000)
    unnamed = _from_file(Entry("Titel", ("Tyler, The Creator",)))
    assert unnamed.source == "file" and unnamed.artist == "Tyler, The Creator"
    assert unnamed.source_id == _from_file(Entry("titel", ("Tyler, the creator",))).source_id


# --- Matching -----------------------------------------------------------------------------------


class FakeCatalog:
    def __init__(self, *hits: tuple[str, str, int]) -> None:
        self.hits = [
            TrackMeta("deezer", str(number), title, artist, "", seconds * 1000)
            for number, (title, artist, seconds) in enumerate(hits)
        ]

    def track_by_isrc(self, isrc):
        return None

    def search(self, query, kind, limit):
        return self.hits


@pytest.mark.parametrize(
    ("entry", "hits", "expected"),
    [
        (Entry("Song", ("Band",)), [("Song (Live)", "Band", 200), ("Song", "Band", 200)], 1),
        (Entry("Song - Live", ("Band",)), [("Song", "Band", 200), ("Song (Live)", "Band", 200)], 1),
        (Entry("Song", ("Band",)), [("Song", "Coverband 3000", 200), ("Song", "Other", 200)], None),
        (Entry("Song - Remastered 2011", ("Band",)), [("Song", "Band", 200)], 0),
        (Entry("Song (feat. Guest)", ("Band",)), [("Song", "Band, Guest", 200)], 0),
        (Entry("Song", ("Band",), "", 200_000), [("Song", "Band", 400), ("Song", "Band", 201)], 1),
        (Entry("Song", ("Band",)), [("Something else", "Band", 200)], None),
        (Entry("Song", ("Band",)), [("Song (Karaoke Version)", "Band", 200)], None),
        (Entry("É", ("Beyoncé",)), [("E", "Beyonce", 200)], 0),
        (Entry("Song", ("Band",)), [], None),
    ],
)
def test_matching(entry, hits, expected):
    match = find_track(FakeCatalog(*hits), entry)
    assert (match and match.source_id) == (None if expected is None else str(expected))


# --- API ----------------------------------------------------------------------------------------


@pytest.fixture
def catalog(client, monkeypatch):
    monkeypatch.setattr(imports, "SECONDS_PER_LOOKUP", 0)
    monkeypatch.setattr(imports, "OUTAGE_WAITS", (0, 0))
    songs = [TrackMeta("deezer", str(n), f"Lied {n}", "Testband", "A", 1000) for n in (1, 2)]
    fake = get_catalog()
    monkeypatch.setattr(fake, "search", lambda query, kind, limit: songs)
    return fake


def upload(client, data=EXPORT, name="my_spotify_data.zip"):
    return client.post("/api/imports", params={"name": name}, content=data)


def finish(client):
    for _ in range(200):
        job = client.get("/api/imports").json()
        if job["state"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError("import did not finish")


def test_import(client, tracks, catalog):
    client.put(f"/api/favorites/{tracks[4]['id']}")
    assert client.get("/api/imports").status_code == 204
    offer = upload(client)
    assert offer.status_code == 201
    assert [(e["name"], e["count"]) for e in offer.json()["lists"]] == [
        ("Lieblingssongs", 2),
        ("Sommer", 2),
    ]
    assert client.get("/api/playlists").json()[0]["track_count"] == 1

    assert client.post("/api/imports/start", json={"lists": [0, 1]}).status_code == 202
    job = finish(client)
    assert (job["state"], job["done"]) == ("done", 4)
    assert job["uncatalogued"] == ["Niemand – Gibt es nicht"]
    assert (job["favorites"], job["playlists"]) == (2, 1)
    names = {p["name"]: p["track_count"] for p in client.get("/api/playlists").json()}
    assert names == {"Lieblingssongs": 3, "Sommer": 2}

    # Once more: nothing is doubled, and what is missing comes back.
    summer = next(p for p in client.get("/api/playlists").json() if p["name"] == "Sommer")
    url = f"/api/playlists/{summer['id']}"
    before = client.get(url).json()["items"]
    client.delete(f"{url}/items/{before[0]['id']}")
    upload(client)
    client.post("/api/imports/start", json={"lists": [0, 1]})
    finish(client)
    assert len(client.get("/api/playlists").json()) == 2
    after = client.get(url).json()["items"]
    assert [i["track"]["id"] for i in after] == [i["track"]["id"] for i in before]
    assert len(client.get("/api/favorites").json()["track_ids"]) == 3
    assert client.delete("/api/imports").status_code == 204
    assert client.get("/api/imports").status_code == 204


def test_invalid_requests(client, catalog, monkeypatch):
    assert client.post("/api/imports/start", json={"lists": [0]}).status_code == 409
    assert upload(client, b"nonsense").status_code == 422
    assert upload(client, b"x" * (MAX_UPLOAD_BYTES + 1)).status_code == 422
    upload(client)
    for lists in ([], [-1], [2]):
        assert client.post("/api/imports/start", json={"lists": lists}).status_code == 422


def test_waits_out_an_outage(client, catalog, monkeypatch):
    answers = [UpstreamError("weg"), UpstreamError("weg")]
    original = catalog.search

    def flaky(*args):
        if answers:
            raise answers.pop()
        return original(*args)

    monkeypatch.setattr(catalog, "search", flaky)
    upload(client)
    client.post("/api/imports/start", json={"lists": [0]})
    assert finish(client)["uncatalogued"] == []


def test_lasting_outage_fails_instead_of_reporting_missing_tracks(client, catalog, monkeypatch):
    def down(*args) -> AppError:
        raise UpstreamError("Deezer ist gerade nicht erreichbar.")

    monkeypatch.setattr(catalog, "search", down)
    upload(client)
    client.post("/api/imports/start", json={"lists": [0]})
    job = finish(client)
    assert (job["state"], job["uncatalogued"]) == ("failed", [])
    assert "Deezer" in job["error"]


def test_unknown_tracks_do_not_stop_the_import(client, catalog, monkeypatch):
    def missing(*args):
        raise NotFound("nichts")

    monkeypatch.setattr(catalog, "search", missing)
    upload(client)
    client.post("/api/imports/start", json={"lists": [0]})
    assert len(finish(client)["uncatalogued"]) == 2


def test_one_import_at_a_time_and_cancelling(client, catalog, monkeypatch):
    release = threading.Event()
    reached = threading.Event()

    def slow(*args):
        reached.set()
        release.wait(5)
        return []

    monkeypatch.setattr(catalog, "search", slow)
    upload(client)
    client.post("/api/imports/start", json={"lists": [0]})
    assert reached.wait(5)
    assert upload(client).status_code == 409
    assert get_imports().get("somebody-else") is None
    assert client.delete("/api/imports").status_code == 204
    release.set()
    assert client.get("/api/imports").status_code == 204
    assert client.get("/api/playlists").json() == []
