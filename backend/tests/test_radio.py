import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from backend import db
from backend.errors import UpstreamError
from backend.services.radio import RadioDirectory, get_radio
from backend.tests.test_migration import ALEMBIC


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
    """Answers like the directory and remembers what was asked."""

    def __init__(self):
        self.requests = []
        self.down = set()
        self.stations = [station(1), station(2, url_resolved="", favicon="javascript:x")]

    def __call__(self, request):
        self.requests.append(request)
        host, path = request.url.host.split(".")[0], request.url.path
        if host in self.down:
            return httpx.Response(503)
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
    radio = RadioDirectory(transport)
    app.dependency_overrides[get_radio] = lambda: radio
    yield client
    app.dependency_overrides.clear()


def test_radio(live, directory):
    page = live.get("/api/radio/stations", params={"q": "pop", "country": "DE", "limit": 2}).json()
    first, second = page["stations"]
    assert (first["name"], first["detail"]) == ("Sender 1", "pop · rock · jazz · 128 kbit/s")
    assert first["streams"] == ["https://radio.example/1.mp3", "http://radio.example/1"]
    assert second["logo_url"] is None
    assert page["next_offset"] == 2
    asked = directory.requests[0].url.params
    assert (asked["name"], asked["countrycode"], asked["hidebroken"]) == ("pop", "DE", "true")
    assert live.get("/api/radio/countries").json() == [{"code": "DE", "count": 2}]


def test_https_pages_get_https_streams_only(live, directory):
    [only] = live.get("/api/radio/stations", params={"secure": True}).json()["stations"]
    assert only["streams"] == ["https://radio.example/1.mp3"]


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


def test_saved_stations(live, directory):
    for _ in range(2):
        assert live.put("/api/radio/saved/uuid-1").status_code == 200
    # Playing a saved station does not need the directory.
    directory.down = {"de1", "de2", "fi1", "all"}
    [saved] = live.get("/api/radio/saved").json()
    assert saved["id"] == "uuid-1" and saved["streams"]
    directory.down = set()
    assert live.put("/api/radio/saved/unknown").status_code == 404
    assert live.put("/api/radio/saved/a%20b").status_code == 422
    assert live.delete("/api/radio/saved/uuid-1").status_code == 204
    assert live.get("/api/radio/saved").json() == []


def test_update_keeps_stations_and_drops_tv(environment):
    command.upgrade(Config(ALEMBIC), "0007")
    insert = text("INSERT INTO saved_channels VALUES ('local', :kind, :id, 'N', '{}')")
    with db.get_engine().begin() as connection:
        user = "INSERT INTO users (id, role, created_at) VALUES ('local', 'admin', '2026-01-01')"
        connection.execute(text(user))
        for kind in ("radio", "tv"):
            connection.execute(insert, {"kind": kind, "id": kind})
    command.upgrade(Config(ALEMBIC), "head")
    with db.get_engine().connect() as connection:
        rows = connection.execute(text("SELECT station_id FROM saved_stations")).scalars()
        assert rows.all() == ["radio"]
