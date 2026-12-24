import httpx
import pytest

from backend.errors import NotFound, UpstreamError
from backend.services.channels import RadioDirectory, TvDirectory, get_directories


def station(number, **changes):
    return {
        "stationuuid": f"uuid-{number}",
        "name": f" Sender  {number}\t",
        "url": f"http://radio.example/{number}",
        "url_resolved": f"https://radio.example/{number}.mp3",
        "favicon": "",
        "countrycode": "DE",
        "tags": "pop,rock,,jazz,mehr",
        "bitrate": 128,
        "hls": 0,
    } | changes


class Directory:
    """Answers for both directories and remembers what was asked."""

    def __init__(self):
        self.requests = []
        self.down = set()
        self.stations = [station(1), station(2, url_resolved="", favicon="javascript:x")]
        stream = {"labels": [], "quality": None, "user_agent": None, "referrer": None}
        channel = {"country": "DE", "categories": ["news"], "is_nsfw": False, "closed": None}
        self.files = {
            "channels": [
                channel | {"id": "Zwei.de", "name": "Zwei"},
                channel | {"id": "Eins.uk", "name": "Eins Köln", "country": "UK"},
                channel | {"id": "Nsfw.de", "name": "Nsfw", "is_nsfw": True},
                channel | {"id": "Closed.de", "name": "Closed", "closed": "2020-01-01"},
                channel | {"id": "Blocked.de", "name": "Blocked"},
                channel | {"id": "Header.de", "name": "Header"},
                channel | {"id": "Silent.de", "name": "Silent"},
            ],
            "streams": [
                *(
                    stream | {"channel": f"{name}.de", "url": f"https://tv.example/{name}.m3u8"}
                    for name in ("Nsfw", "Closed", "Blocked")
                ),
                stream | {"channel": "Zwei.de", "url": "http://tv.example/z.m3u8"},
                stream | {"channel": "Eins.uk", "url": "http://tv.example/sd.m3u8"},
                stream
                | {"channel": "Eins.uk", "url": "https://tv.example/sd.m3u8", "quality": "480p"},
                stream
                | {"channel": "Eins.uk", "url": "https://tv.example/hd.m3u8", "quality": "1080p"},
                stream
                | {"channel": "Header.de", "url": "https://x.example/a.m3u8", "referrer": "y"},
                stream | {"channel": None, "url": "https://x.example/b.m3u8"},
            ],
            "logos": [
                {"channel": "Eins.uk", "in_use": True, "url": "https://logo.example/new.png"},
                {"channel": "Eins.uk", "in_use": False, "url": "https://logo.example/old.png"},
            ],
            "blocklist": [{"channel": "Blocked.de", "reason": "dmca"}],
        }

    def __call__(self, request):
        self.requests.append(request)
        host, path = request.url.host.split(".")[0], request.url.path
        if host in self.down:
            return httpx.Response(503)
        if host == "iptv-org":
            return httpx.Response(200, json=self.files[path.split("/")[-1].removesuffix(".json")])
        if path == "/json/countrycodes":
            return httpx.Response(200, json=[{"name": "DE", "stationcount": 2}])
        if path == "/json/stations/byuuid/uuid-1":
            return httpx.Response(200, json=self.stations[:1])
        if path == "/json/stations/search":
            return httpx.Response(200, json=self.stations)
        return httpx.Response(200, json=[])


@pytest.fixture
def directory():
    return Directory()


@pytest.fixture
def live(client, directory):
    from backend.main import app

    transport = httpx.MockTransport(directory)
    both = {"radio": RadioDirectory(transport), "tv": TvDirectory(transport)}
    app.dependency_overrides[get_directories] = lambda: both
    yield client
    app.dependency_overrides.clear()


def test_radio(live, directory):
    page = live.get("/api/live/radio", params={"q": "pop", "country": "DE", "limit": 2}).json()
    first, second = page["channels"]
    assert (first["name"], first["detail"]) == ("Sender 1", "pop · rock · jazz · 128 kbit/s")
    assert first["streams"] == ["https://radio.example/1.mp3", "http://radio.example/1"]
    assert second["logo_url"] is None
    assert page["next_offset"] == 2
    asked = directory.requests[0].url.params
    assert (asked["name"], asked["countrycode"], asked["hidebroken"]) == ("pop", "DE", "true")
    assert live.get("/api/live/radio/countries").json() == [{"code": "DE", "count": 2}]


def test_https_pages_get_https_streams_only(live, directory):
    [only] = live.get("/api/live/radio", params={"secure": True}).json()["channels"]
    assert only["streams"] == ["https://radio.example/1.mp3"]
    [only] = live.get("/api/live/tv", params={"secure": True}).json()["channels"]
    assert only["id"] == "Eins.uk"


def test_radio_moves_on_to_the_next_server(directory):
    radio = RadioDirectory(httpx.MockTransport(directory))
    directory.down = {"de1"}
    assert radio.search("", "", 0, 10, False)[0]
    assert radio.search("", "", 0, 10, False)[0]
    # The one that answered is asked first from then on.
    assert [r.url.host.split(".")[0] for r in directory.requests] == ["de1", "de2", "de2"]
    directory.down = {"de1", "de2", "fi1", "all"}
    with pytest.raises(UpstreamError):
        radio.search("", "", 0, 10, False)


def test_tv(live):
    channels = live.get("/api/live/tv").json()["channels"]
    assert [c["id"] for c in channels] == ["Eins.uk", "Zwei.de"]
    assert channels[0]["streams"] == [
        "https://tv.example/hd.m3u8",
        "https://tv.example/sd.m3u8",
        "http://tv.example/sd.m3u8",
    ]
    assert channels[0]["country"] == "GB"
    assert channels[0]["logo_url"] == "https://logo.example/new.png"
    found = live.get("/api/live/tv", params={"q": "koln"}).json()["channels"]
    assert [c["id"] for c in found] == ["Eins.uk"]
    page = live.get("/api/live/tv", params={"limit": 1}).json()
    assert len(page["channels"]) == 1 and page["next_offset"] == 1


def test_tv_list_is_kept_and_survives_an_outage(directory):
    now = [0.0]
    tv = TvDirectory(httpx.MockTransport(directory), clock=lambda: now[0])
    directory.down = {"iptv-org"}
    with pytest.raises(UpstreamError):
        tv.countries()
    directory.down = set()
    assert tv.countries() == {"DE": 1, "GB": 1}
    count = len(directory.requests)
    tv.countries()
    assert len(directory.requests) == count
    now[0] = 2 * 24 * 3600
    directory.down = {"iptv-org"}
    assert tv.countries() == {"DE": 1, "GB": 1}
    with pytest.raises(NotFound):
        tv.get("Blocked.de")


def test_saved_channels(live):
    for path in ("radio/uuid-1", "tv/Eins.uk", "tv/Eins.uk"):
        assert live.put(f"/api/live/saved/{path}").status_code == 200
    assert [c["id"] for c in live.get("/api/live/saved").json()] == ["Eins.uk", "uuid-1"]
    assert live.delete("/api/live/saved/tv/Eins.uk").status_code == 204
    assert [c["id"] for c in live.get("/api/live/saved").json()] == ["uuid-1"]
    assert live.put("/api/live/saved/radio/unknown").status_code == 404
    assert live.put("/api/live/saved/radio/a%20b").status_code == 422
    assert live.get("/api/live/video").status_code == 422
