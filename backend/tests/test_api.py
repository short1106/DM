import httpx
import pytest

from backend.models import Base
from backend.tests.conftest import CHROME
from backend.tests.fakes import FOREIGN_PLAYLIST_ID, PLAYLIST_ID

SAFARI = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Version/18.0 Safari/604.1"


def ids(playlist):
    return [item["id"] for item in playlist["items"]]


def test_search_pages_through_results_without_user_login(client, fake_spotify):
    result = client.get("/api/search", params={"q": "lied", "limit": 25}).json()
    assert [t["title"] for t in result["tracks"]] == [f"Lied {n}" for n in range(1, 26)]
    searches = [r for r in fake_spotify.requests if r.url.path == "/v1/search"]
    assert len(searches) == 3
    assert {r.url.params["market"] for r in searches} == {"DE"}


@pytest.mark.parametrize("kind", ["album", "artist", "playlist"])
def test_search_other_types(client, kind):
    result = client.get("/api/search", params={"q": "x", "type": kind}).json()
    assert len(result[f"{kind}s"]) == 1


def test_album_keeps_known_isrc_and_follows_pages(client, tracks):
    album = client.get("/api/albums/album1").json()
    assert [t["id"] for t in album["tracks"]] == [t["id"] for t in tracks[:4]]
    assert album["tracks"][0]["isrc"] == "DETEST000001"


def test_artist_page(client):
    artist = client.get("/api/artists/artist1").json()
    assert len(artist["tracks"]) == 20 and len(artist["albums"]) == 1


def test_track_by_local_and_spotify_id(client, tracks):
    assert client.get(f"/api/tracks/{tracks[0]['id']}").json() == tracks[0]
    assert client.get("/api/tracks/track1").json() == tracks[0]
    assert client.get("/api/tracks/99999").status_code == 404
    assert client.get("/api/tracks/..%2Fme").status_code in (404, 422)


def test_rate_limit_is_waited_out_or_reported(client, fake_spotify):
    client.get("/api/search", params={"q": "warm up"})
    fake_spotify.scripted = [httpx.Response(429, headers={"Retry-After": "3"})]
    assert client.get("/api/search", params={"q": "a"}).status_code == 200
    fake_spotify.scripted = [httpx.Response(429, headers={"Retry-After": "900"})]
    response = client.get("/api/search", params={"q": "b"})
    assert response.status_code == 503 and response.headers["retry-after"] == "900"
    count = len(fake_spotify.requests)
    assert client.get("/api/search", params={"q": "c"}).status_code == 503
    assert len(fake_spotify.requests) == count


def test_expired_app_token_is_renewed(client, fake_spotify):
    client.get("/api/search", params={"q": "warm up"})
    fake_spotify.scripted = [httpx.Response(401)]
    assert client.get("/api/search", params={"q": "a"}).status_code == 200


def test_playlist_lifecycle(client, tracks):
    playlist = client.post("/api/playlists", json={"name": " Meine Liste "}).json()
    url = f"/api/playlists/{playlist['id']}"
    assert playlist["name"] == "Meine Liste"
    body = {"track_ids": [t["id"] for t in tracks[:3]]}
    playlist = client.post(f"{url}/items", json=body).json()
    order = list(reversed(ids(playlist)))
    assert ids(client.put(f"{url}/reorder", json={"item_ids": order}).json()) == order
    assert ids(client.get(url).json()) == order
    assert client.put(f"{url}/reorder", json={"item_ids": order[:2]}).status_code == 409
    assert client.delete(f"{url}/items/{order[1]}").status_code == 204
    assert ids(client.get(url).json()) == [order[0], order[2]]
    renamed = client.patch(url, json={"name": "Neu", "description": "Text"}).json()
    assert (renamed["name"], renamed["description"]) == ("Neu", "Text")
    assert client.get("/api/playlists").json()[0]["track_count"] == 2
    assert client.post(f"{url}/items", json={"track_ids": [99999]}).status_code == 404
    assert client.delete(url).status_code == 204
    assert client.get("/api/playlists").json() == []


def test_import(client):
    playlist = client.post(f"/api/playlists/{PLAYLIST_ID}/import").json()
    assert playlist["name"] == "Importliste"
    assert [i["track"]["title"] for i in playlist["items"]] == ["Lied 5", "Lied 6"]
    refused = client.post(f"/api/playlists/{FOREIGN_PLAYLIST_ID}/import")
    assert refused.status_code == 403 and "Besitzer" in refused.json()["detail"]
    assert client.post("/api/playlists/nope/import").status_code == 422


def test_favorites(client, tracks):
    first = tracks[0]["id"]
    assert client.get("/api/favorites").json() == {"playlist_id": None, "track_ids": []}
    client.put(f"/api/favorites/{first}")
    favorites = client.put(f"/api/favorites/{first}").json()
    assert favorites["track_ids"] == [first]
    client.delete(f"/api/playlists/{favorites['playlist_id']}")
    assert client.put(f"/api/favorites/{first}").json()["track_ids"] == [first]
    assert client.delete(f"/api/favorites/{first}").json()["track_ids"] == []


def test_settings_are_validated(client, environment):
    defaults = client.get("/api/settings").json()
    assert defaults["prefetch_count"] == 2
    assert client.put("/api/settings", json={"prefetch_count": 4}).json() == defaults | {
        "prefetch_count": 4
    }
    for bad in (
        {"cookies_path": "../data/dulidan.db"},
        {"cookies_path": "missing.txt"},
        {"proxy": "file:///etc/passwd"},
        {"prefetch_count": 11},
        {"prefetch_count": -1},
        {"audio_format": "mp3"},
    ):
        assert client.put("/api/settings", json=bad).status_code == 422, bad


def test_spotify_account_link(client):
    assert client.get("/api/spotify/playlists").status_code == 409
    login = client.get("/api/auth/spotify/login").json()["authorize_url"]
    params = httpx.URL(login).params
    assert params["code_challenge_method"] == "S256"
    callback = {"state": params["state"], "code": "abc"}
    stolen = client.get(
        "/api/auth/spotify/callback",
        params=callback,
        headers={"Cookie": "dulidan_spotify_state=other"},
        follow_redirects=False,
    )
    assert "spotify_error" in stolen.headers["location"]
    client.cookies.clear()
    params = httpx.URL(client.get("/api/auth/spotify/login").json()["authorize_url"]).params
    done = client.get(
        "/api/auth/spotify/callback",
        params={"state": params["state"], "code": "abc"},
        follow_redirects=False,
    )
    assert done.headers["location"] == "/einstellungen?spotify=connected"
    assert client.get("/api/me").json()["spotify_connected"] is True
    assert len(client.get("/api/spotify/playlists").json()) == 1
    client.delete("/api/auth/spotify")
    assert client.get("/api/me").json()["spotify_connected"] is False


def test_only_a_few_routes_work_without_a_user(client):
    from backend.auth import current_user
    from backend.main import app

    def depends_on_user(dependant):
        return dependant.call is current_user or any(
            depends_on_user(child) for child in dependant.dependencies
        )

    routes = {}

    def collect(items):
        for route in items:
            if hasattr(route, "dependant") and hasattr(route, "response_model"):
                routes[route.path, tuple(route.methods)] = depends_on_user(route.dependant)
            elif hasattr(route, "original_router"):
                collect(route.original_router.routes)

    collect(app.router.routes)
    assert len(routes) > 25
    open_routes = {path for (path, _), guarded in routes.items() if not guarded}
    # The login page has to know where to sign in before anybody is signed in.
    assert open_routes == {"/api/health", "/api/auth/config", "/api/auth/spotify/callback"}


def test_schema_has_user_id_everywhere_it_belongs(client):
    shared = {"users", "tracks"}
    for name, table in Base.metadata.tables.items():
        if name not in shared:
            column = table.c.user_id
            assert not column.nullable and column.server_default.arg == "local"


def test_user_agents():
    from backend.services.audio import choose_format

    assert choose_format(CHROME, "auto").name == "opus"
    assert choose_format(SAFARI, "auto").name == "aac"
    assert choose_format("Gecko/20100101 Firefox/140.0", "auto").name == "opus"
    assert choose_format(CHROME, "aac").name == "aac"


def test_history_has_every_track_once_newest_first(client, tracks):
    assert client.get("/api/history").json() == []
    first, second = tracks[0]["id"], tracks[1]["id"]
    for track_id in (first, second, first):
        assert client.get(f"/api/stream/{track_id}").status_code == 200
    assert [track["id"] for track in client.get("/api/history").json()] == [first, second]
