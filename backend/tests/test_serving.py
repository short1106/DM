"""The web app served by the backend itself, and the token service that is not there."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.config import Config
from backend.services import youtube
from backend.services.youtube import NetworkSettings
from backend.web import mount_web_app


@pytest.fixture
def web(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<title>Dulidan Music</title>")
    (tmp_path / "assets" / "app-1.js").write_text("1")
    app = FastAPI()
    app.get("/api/health")(lambda: {"status": "ok"})
    mount_web_app(app, tmp_path)
    return TestClient(app)


@pytest.mark.parametrize("path", ["/", "/suche", "/album/deezer:1"])
def test_pages_get_the_entry_document(web, path):
    response = web.get(path)
    assert response.status_code == 200 and "Dulidan Music" in response.text
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-frame-options"] == "DENY"


def test_api_and_missing_files_are_not_pages(web):
    assert web.get("/api/health").json() == {"status": "ok"}
    assert web.get("/api/missing").status_code == 404
    assert web.get("/assets/old-build.js").status_code == 404
    assert web.get("/..%2f..%2fetc/passwd").text == "<title>Dulidan Music</title>"
    assert "immutable" in web.get("/assets/app-1.js").headers["cache-control"]


def test_listens_everywhere_unless_told_otherwise(monkeypatch):
    monkeypatch.delenv("HOST", raising=False)
    assert Config(_env_file=None).host == "0.0.0.0"
    monkeypatch.setenv("HOST", "127.0.0.1")
    assert Config(_env_file=None).host == "127.0.0.1"


def test_unreachable_token_service_is_skipped_only_briefly(environment):
    environment.setattr(youtube, "token_service", youtube.TokenService())
    with youtube._session(NetworkSettings()) as ydl:
        ydl.report_warning("[pot:bgutil:http] Error reaching GET http://127.0.0.1:4416/ping")
        assert ydl.params["extractor_args"]["youtube"]["fetch_pot"] == ["never"]
    assert youtube.token_service.paused
    environment.setattr(youtube.TokenService, "UNREACHABLE_SECONDS", 0)
    assert not youtube.token_service.paused


def test_only_a_built_web_app_is_served(monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_DIR", "")
    assert Config(_env_file=None).web_dir is None
    with pytest.raises(RuntimeError):
        mount_web_app(FastAPI(), tmp_path)
