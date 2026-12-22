import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

ISSUER = "https://project.supabase.co/auth/v1"


@pytest.fixture(scope="module")
def signing_key():
    return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture(scope="module")
def jwks_url(signing_key):
    jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(signing_key.public_key()))
    body = json.dumps({"keys": [jwk | {"kid": "k1", "alg": "ES256", "use": "sig"}]}).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args) -> None: ...

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/jwks.json"
    server.shutdown()


@pytest.fixture
def supabase(environment, jwks_url, downloads):
    environment.setenv("AUTH_PROVIDER", "supabase")
    environment.setenv("SUPABASE_URL", "https://project.supabase.co")
    environment.setenv("SUPABASE_JWKS_URL", jwks_url)
    from backend.main import app

    with TestClient(app) as client:
        yield client


def token(key, **overrides):
    claims = {
        "sub": "user-a",
        "email": "a@example.com",
        "aud": "authenticated",
        "iss": ISSUER,
        "exp": time.time() + 600,
    } | overrides
    return jwt.encode(claims, key, algorithm="ES256", headers={"kid": "k1"})


def bearer(value):
    return {"Authorization": f"Bearer {value}"}


def test_users_are_separated(supabase, signing_key):
    a, b = bearer(token(signing_key)), bearer(token(signing_key, sub="user-b"))
    me = supabase.get("/api/me", headers=a).json()
    assert (me["id"], me["auth_provider"]) == ("user-a", "supabase")
    playlist = supabase.post("/api/playlists", json={"name": "A"}, headers=a).json()
    url = f"/api/playlists/{playlist['id']}"
    assert supabase.get(url, headers=a).status_code == 200
    assert supabase.get("/api/playlists", headers=b).json() == []
    assert supabase.get(url, headers=b).status_code == 404
    assert supabase.patch(url, json={"name": "B"}, headers=b).status_code == 404
    assert supabase.delete(url, headers=b).status_code == 404


def test_invalid_tokens_are_rejected(supabase, signing_key):
    stranger = ec.generate_private_key(ec.SECP256R1())
    bad = [
        token(signing_key, exp=time.time() - 60),
        token(signing_key, aud="anon"),
        token(signing_key, iss="https://other.supabase.co/auth/v1"),
        token(stranger),
        jwt.encode({"sub": "user-a"}, "x" * 32, algorithm="HS256", headers={"kid": "k1"}),
        "garbage",
    ]
    for value in bad:
        assert supabase.get("/api/me", headers=bearer(value)).status_code == 401
    assert supabase.get("/api/me").status_code == 401
    assert supabase.get("/api/health").status_code == 200


def test_query_token_is_limited_to_streams(supabase, signing_key):
    params = {"access_token": token(signing_key)}
    assert supabase.get("/api/me", params=params).status_code == 401
    # Authenticated, so the unknown track is what the request fails on.
    assert supabase.get("/api/stream/12345", params=params).status_code == 404
    assert supabase.get("/api/stream/12345").status_code == 401


def test_anonymous_sign_ins_are_rejected(supabase, signing_key):
    headers = bearer(token(signing_key, is_anonymous=True))
    assert supabase.get("/api/me", headers=headers).status_code == 401


def test_login_page_learns_how_to_sign_in(environment, supabase):
    # Public on purpose, nobody is signed in yet.
    config = supabase.get("/api/auth/config").json()
    assert (config["provider"], config["url"]) == ("supabase", "https://project.supabase.co")


def test_dulidan_account_is_the_default(environment):
    from backend.config import DULIDAN_SUPABASE_KEY, DULIDAN_SUPABASE_URL, Config

    environment.delenv("AUTH_PROVIDER")
    environment.setenv("SUPABASE_URL", "")
    environment.setenv("SUPABASE_ANON_KEY", "")
    config = Config()
    assert config.auth_provider == "supabase"
    assert config.supabase_url == DULIDAN_SUPABASE_URL
    assert config.supabase_anon_key == DULIDAN_SUPABASE_KEY


def test_first_account_takes_over_local_data(supabase, signing_key):
    from backend.db import session_scope
    from backend.models import Playlist, Setting

    with session_scope() as db:
        db.add(Playlist(name="Von früher"))
        db.add(Setting(key="proxy", value="http://proxy"))
    a, b = bearer(token(signing_key)), bearer(token(signing_key, sub="user-b"))
    me = supabase.get("/api/me", headers=a).json()
    assert me["role"] == "admin"
    assert [p["name"] for p in supabase.get("/api/playlists", headers=a).json()] == ["Von früher"]
    assert supabase.get("/api/settings", headers=a).json()["proxy"] == "http://proxy"
    assert supabase.get("/api/me", headers=b).json()["role"] == "user"
    assert supabase.get("/api/playlists", headers=b).json() == []
