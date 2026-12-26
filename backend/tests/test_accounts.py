import re

import pytest

from backend.services.ratelimit import RateLimiter
from backend.tests.test_auth import bearer, jwks_url, signing_key, supabase, token  # noqa: F401


@pytest.fixture
def invited(environment, request):
    environment.setenv("INVITES_REQUIRED", "true")
    return request.getfixturevalue("supabase")


@pytest.fixture
def people(invited, signing_key):  # noqa: F811
    """Headers of an administrator (the first account) and of two strangers."""
    names = ("admin", "bea", "carl")
    headers = [bearer(token(signing_key, sub=name, email=f"{name}@example.com")) for name in names]
    assert invited.get("/api/me", headers=headers[0]).json()["role"] == "admin"
    return headers


def register(client, headers, code):
    return client.post("/api/auth/register", json={"code": code}, headers=headers)


def test_invite_is_used_up_by_registering(invited, people):
    admin, bea, carl = people
    refused = invited.get("/api/playlists", headers=bea)
    assert refused.status_code == 403 and refused.json()["code"] == "invite_required"
    assert register(invited, bea, "wrong").status_code == 422

    code = invited.post("/api/admin/invites", headers=admin).json()["code"]
    created = register(invited, bea, f" {code} ")
    assert created.status_code == 201 and created.json()["role"] == "user"
    assert invited.get("/api/playlists", headers=bea).status_code == 200

    assert register(invited, carl, code).status_code == 422
    assert invited.get("/api/me", headers=carl).status_code == 403
    [invite] = invited.get("/api/admin/invites", headers=admin).json()
    assert invite["used_by"] == "bea" and invite["used_at"] and invite["created_by"] == "admin"
    assert len(invited.get("/api/admin/users", headers=admin).json()) == 3


def test_registered_users_do_not_waste_invites(invited, people):
    admin = people[0]
    code = invited.post("/api/admin/invites", headers=admin).json()["code"]
    assert register(invited, admin, code).json()["role"] == "admin"
    assert invited.get("/api/admin/invites", headers=admin).json()[0]["used_at"] is None


def test_withdrawn_invite_does_not_work(invited, people):
    admin, bea, _ = people
    code = invited.post("/api/admin/invites", headers=admin).json()["code"]
    assert invited.delete(f"/api/admin/invites/{code}", headers=admin).status_code == 204
    assert invited.delete(f"/api/admin/invites/{code}", headers=admin).status_code == 404
    assert register(invited, bea, code).status_code == 422


def test_admin_routes_and_network_settings_are_for_admins(invited, people):
    admin, bea, _ = people
    code = invited.post("/api/admin/invites", headers=admin).json()["code"]
    register(invited, bea, code)
    for method, path in (
        ("GET", "invites"),
        ("POST", "invites"),
        ("DELETE", "invites/x"),
        ("GET", "users"),
        ("DELETE", "users/admin"),
        ("GET", "stats"),
        ("POST", "sources/youtube/reset"),
    ):
        assert invited.request(method, f"/api/admin/{path}", headers=bea).status_code == 403
    proxy = {"proxy": "http://10.0.0.1:80"}
    assert invited.put("/api/settings", json=proxy, headers=bea).status_code == 403
    assert invited.put("/api/settings", json={"prefetch_count": 1}, headers=bea).is_success


def test_deleting_a_user_removes_their_data_and_access(invited, people):
    admin, bea, _ = people
    code = invited.post("/api/admin/invites", headers=admin).json()["code"]
    register(invited, bea, code)
    invited.post("/api/playlists", json={"name": "B"}, headers=bea)
    for protected in ("admin", "local"):
        response = invited.delete(f"/api/admin/users/{protected}", headers=admin)
        assert response.status_code == 409
    assert invited.delete("/api/admin/users/bea", headers=admin).status_code == 204
    assert invited.get("/api/me", headers=bea).status_code == 403
    assert register(invited, bea, code).status_code == 422
    [invite] = invited.get("/api/admin/invites", headers=admin).json()
    assert invite["used_by"] is None and invite["used_at"]


def test_network_settings_of_the_admin_apply_to_everyone(client):
    from backend.db import session_scope
    from backend.services.library import read_network_settings

    client.put("/api/settings", json={"proxy": "socks5://host:1080"})
    with session_scope() as db:
        assert read_network_settings(db) == {"cookies_path": "", "proxy": "socks5://host:1080"}


def test_local_mode_has_admin_rights_without_invites(client):
    assert client.get("/api/me").json()["role"] == "admin"
    code = client.post("/api/admin/invites").json()["code"]
    assert client.post("/api/auth/register", json={"code": code}).json()["id"] == "local"
    assert client.get("/api/admin/invites").json()[0]["used_at"] is None
    assert client.delete("/api/admin/users/local").status_code == 409
    stats = client.get("/api/admin/stats").json()
    assert stats["users"] == 1 and stats["cache_bytes"] == 0 and stats["download_slots"] == 3
    assert client.post("/api/admin/sources/nope/reset").status_code == 404


def test_31st_search_in_a_minute_is_refused(client):
    for _ in range(30):
        assert client.get("/api/search", params={"q": "lied", "limit": 1}).status_code == 200
    response = client.get("/api/search", params={"q": "lied", "limit": 1})
    assert response.status_code == 429
    body = response.json()
    assert body["code"] == "rate_limited" and body["detail"]
    assert 50 <= int(response.headers["retry-after"]) == body["retry_after"] <= 60
    assert client.get("/api/playlists").status_code == 200


def test_playlist_writes_are_limited(client):
    for _ in range(60):
        assert client.post("/api/playlists", json={"name": "x"}).status_code == 201
    assert client.post("/api/playlists", json={"name": "x"}).status_code == 429


def test_limits_slide_and_are_separate_per_user():
    from backend.errors import RateLimited

    now = [0.0]
    limiter = RateLimiter()
    limiter._now = lambda: now[0]
    for second in range(30):
        now[0] = second
        limiter.hit("search", "a")
    with pytest.raises(RateLimited) as refused:
        limiter.hit("search", "a")
    assert refused.value.retry_after == 31
    limiter.hit("search", "b")
    now[0] = 60.0
    limiter.hit("search", "a")
    with pytest.raises(RateLimited):
        limiter.hit("search", "a")


def test_stream_limit_counts_starts_not_range_requests():
    from backend.errors import RateLimited

    limiter = RateLimiter()
    for _ in range(100):
        limiter.start_stream("a", 1)
    for track in range(2, 21):
        limiter.start_stream("a", track)
    with pytest.raises(RateLimited):
        limiter.start_stream("a", 21)
    limiter.start_stream("a", 20)
    limiter.stream_failed("a")
    with pytest.raises(RateLimited):
        limiter.start_stream("a", 20)


def test_only_the_named_account_becomes_administrator(environment, request, signing_key):  # noqa: F811
    environment.setenv("ADMIN_EMAIL", "Chefin@example.com")
    environment.setenv("INVITES_REQUIRED", "true")
    client = request.getfixturevalue("supabase")
    stranger = bearer(token(signing_key, sub="stranger", email="fremd@example.com"))
    boss = bearer(token(signing_key, sub="boss", email="chefin@example.com"))
    assert client.get("/api/me", headers=stranger).status_code == 403
    assert client.get("/api/me", headers=boss).json()["role"] == "admin"
    assert client.get("/api/me", headers=stranger).status_code == 403


def test_nothing_works_without_an_account(supabase):  # noqa: F811
    """Covers every route, new ones as well."""
    public = {"/api/health", "/api/auth/config", "/api/auth/spotify/callback"}
    paths = supabase.get("/api/openapi.json").json()["paths"]
    opened = {
        path
        for path, methods in paths.items()
        for method in methods
        if supabase.request(method, re.sub(r"\{\w+\}", "1", path)).status_code != 401
    }
    assert "/api/stream/{track_id}" in paths
    assert opened <= public
