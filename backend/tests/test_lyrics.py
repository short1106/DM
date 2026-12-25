import httpx
import pytest

from backend.errors import UpstreamError
from backend.services.lyrics import Line, LyricsDirectory, get_lyrics, parse_synced

SYNCED = "[ar:Someone]\n[00:12.50] Zwei\n[00:01.00][01:01.00]Eins\n[00:20.00]"


def entry(**changes):
    return {
        "trackName": "Song",
        "artistName": "Artist",
        "duration": 200.0,
        "instrumental": False,
        "plainLyrics": "Eins\n\nZwei",
        "syncedLyrics": SYNCED,
    } | changes


class Database:
    def __init__(self, exact=None, found=()):
        self.exact, self.found = exact, list(found)
        self.status = 200
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status)
        if request.url.path == "/api/search":
            return httpx.Response(200, json=self.found)
        if self.exact is None:
            return httpx.Response(404, json={"code": 404})
        return httpx.Response(200, json=self.exact)


def find(database, title="Song", artist="Artist", duration_ms=200_000):
    return LyricsDirectory(httpx.MockTransport(database)).find(title, artist, duration_ms)


def test_times_are_read_and_sorted():
    assert parse_synced(SYNCED) == (
        Line("Eins", 1.0),
        Line("Zwei", 12.5),
        Line("", 20.0),
        Line("Eins", 61.0),
    )


def test_exact_entry():
    database = Database(entry())
    lyrics = find(database, artist="Artist, Guest")
    assert lyrics.synced and lyrics.lines[0].text == "Eins"
    [request] = database.requests
    assert dict(request.url.params) == {
        "track_name": "Song",
        "artist_name": "Artist",
        "duration": "200",
    }


def test_search_takes_the_same_song_only():
    others = [entry(trackName="Other"), entry(artistName="Artistic")]
    assert find(Database(found=others)) is None
    lyrics = find(Database(found=[*others, entry()]), title="Song (feat. Guest) - Remastered")
    assert lyrics.synced


def test_times_of_another_length_are_not_used():
    lyrics = find(Database(found=[entry(duration=230.0)]))
    assert not lyrics.synced
    assert lyrics.lines == (Line("Eins"), Line(""), Line("Zwei"))
    # Words are kept if the entry has nothing but lines with times.
    lyrics = find(Database(found=[entry(duration=230.0, plainLyrics=None)]))
    assert not lyrics.synced and lyrics.lines[0] == Line("Eins")


def test_words_with_times_win_over_plain_ones():
    plain = entry(syncedLyrics=None)
    assert find(Database(plain, [entry()])).synced
    assert find(Database(plain)).lines[0] == Line("Eins")


def test_instrumental():
    nothing = entry(instrumental=True, plainLyrics=None, syncedLyrics=None)
    assert find(Database(nothing)).instrumental


def test_answers_are_kept_but_failures_are_not():
    database = Database()
    directory = LyricsDirectory(httpx.MockTransport(database))
    database.status = 503
    with pytest.raises(UpstreamError):
        directory.find("Song", "Artist", 200_000)
    database.status = 200
    assert directory.find("Song", "Artist", 200_000) is None
    count = len(database.requests)
    assert directory.find("Song", "Artist", 200_000) is None
    assert len(database.requests) == count


def test_api(client, tracks):
    from backend.main import app

    track = tracks[0]
    database = Database(entry(duration=track["duration_ms"] / 1000))
    directory = LyricsDirectory(httpx.MockTransport(database))
    app.dependency_overrides[get_lyrics] = lambda: directory
    try:
        path = f"/api/tracks/{track['id']}/lyrics"
        answer = client.get(path).json()
        assert answer["synced"] is True
        assert answer["lines"][0] == {"time": 1.0, "text": "Eins"}
        assert client.get("/api/tracks/999999/lyrics").status_code == 404
        database.exact = None
        other = client.get(f"/api/tracks/{tracks[1]['id']}/lyrics")
        assert other.status_code == 200 and other.json() is None
    finally:
        app.dependency_overrides.clear()
