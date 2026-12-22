"""Spotify Web API client. Metadata only.

App tokens (client credentials) cover search and catalogue lookups. A linked user account is
only needed for playlists, because Spotify returns playlist contents to owners and
collaborators only.
"""

import base64
import hashlib
import re
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
from sqlalchemy import delete, select

from backend.config import Config, get_config
from backend.db import session_scope
from backend.errors import Conflict, Forbidden, Invalid, NotFound, Unavailable, UpstreamError
from backend.models import SpotifyToken

API_URL = "https://api.spotify.com/v1"
ACCOUNTS_URL = "https://accounts.spotify.com"
MARKET = "DE"
SCOPES = "playlist-read-private playlist-read-collaborative playlist-modify-private"

SEARCH_PAGE_SIZE = 10  # Spotify caps search pages at 10 for personal apps.
MAX_ATTEMPTS = 5
MAX_WAIT_SECONDS = 20
EXPIRY_MARGIN = 60
LOGIN_TTL = 600

_ID = re.compile(r"^[A-Za-z0-9]{1,64}$")
_PLAYLIST_REFERENCE = re.compile(r"(?:playlist[/:])?([A-Za-z0-9]{22})(?:\?.*)?$")


@dataclass(frozen=True)
class PendingLogin:
    user_id: str
    verifier: str
    created_at: float


def parse_playlist_id(reference: str) -> str:
    """Accept a bare ID, a `spotify:playlist:` URI or an open.spotify.com link."""
    match = _PLAYLIST_REFERENCE.search(reference.strip())
    if not match:
        raise Invalid("Das ist keine gültige Spotify-Playlist-ID.")
    return match.group(1)


class SpotifyClient:
    def __init__(self, config: Config, transport: httpx.BaseTransport | None = None) -> None:
        self._config = config
        self._http = httpx.Client(timeout=15, transport=transport)
        self._sleep = time.sleep
        self._token_lock = threading.Lock()
        self._app_token = ""
        self._app_token_expires = 0.0
        self._blocked_until = 0.0
        self._logins: dict[str, PendingLogin] = {}

    # --- HTTP -----------------------------------------------------------------------------

    def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Send a request, waiting out rate limits and retrying transient failures."""
        blocked_for = self._blocked_until - time.monotonic()
        if blocked_for > MAX_WAIT_SECONDS:
            raise self._rate_limited(blocked_for)

        for attempt in range(MAX_ATTEMPTS):
            backoff = 0.5 * 2**attempt
            last_attempt = attempt == MAX_ATTEMPTS - 1
            try:
                response = self._http.request(method, url, **kwargs)
            except httpx.TransportError as error:
                if last_attempt:
                    raise UpstreamError("Spotify ist gerade nicht erreichbar.") from error
                self._sleep(backoff)
                continue

            if response.status_code == 429:
                header = response.headers.get("retry-after", "")
                wait = max(float(header) if header.isdigit() else 0.0, backoff)
                if last_attempt or wait > MAX_WAIT_SECONDS:
                    self._blocked_until = time.monotonic() + wait
                    raise self._rate_limited(wait)
                self._sleep(wait)
            elif response.status_code >= 500 and not last_attempt:
                self._sleep(backoff)
            else:
                return response
        raise UpstreamError("Spotify ist gerade nicht erreichbar.")

    @staticmethod
    def _rate_limited(seconds: float) -> Unavailable:
        wait = max(1, round(seconds))
        return Unavailable(
            f"Spotify hat das Anfragelimit erreicht. Neuer Versuch in {wait} Sekunden möglich.",
            retry_after=wait,
        )

    def _get(self, path: str, user_id: str | None = None, **params: Any) -> dict[str, Any]:
        """GET an API path (or a `next` link) as the app, or as a user when `user_id` is set."""
        url = path if path.startswith("https://") else f"{API_URL}{path}"
        if urlparse(url).hostname != urlparse(API_URL).hostname:
            raise UpstreamError("Spotify hat eine unerwartete Antwort geliefert.")

        for retry in (False, True):
            token = self._user_token(user_id, retry) if user_id else self._get_app_token(retry)
            response = self._send(
                "GET", url, params=params or None, headers={"Authorization": f"Bearer {token}"}
            )
            if response.status_code != 401:
                break

        match response.status_code:
            case 200:
                return response.json()
            case 400 | 404:
                raise NotFound("Bei Spotify wurde dazu nichts gefunden.")
            case 401:
                raise UpstreamError("Spotify hat die Anmeldung abgelehnt.")
            case 403:
                raise Forbidden(
                    "Spotify verweigert den Zugriff. Prüfe im Spotify-Dashboard, "
                    "ob die App aktiv ist und dein Konto freigeschaltet wurde."
                )
        raise UpstreamError(f"Spotify hat mit Fehler {response.status_code} geantwortet.")

    def _all_items(self, page: dict[str, Any], user_id: str | None = None) -> list[dict]:
        items = list(page.get("items") or [])
        while page.get("next"):
            page = self._get(page["next"], user_id)
            items.extend(page.get("items") or [])
        return [item for item in items if item]

    # --- Tokens ---------------------------------------------------------------------------

    def _get_app_token(self, force: bool = False) -> str:
        with self._token_lock:
            if not force and self._app_token and time.time() < self._app_token_expires:
                return self._app_token
            client_id, secret = self._config.spotify_client_id, self._config.spotify_client_secret
            if not client_id or not secret:
                raise Unavailable(
                    "Spotify ist nicht eingerichtet. Trage SPOTIFY_CLIENT_ID und "
                    "SPOTIFY_CLIENT_SECRET in der .env-Datei ein und starte neu."
                )
            response = self._send(
                "POST",
                f"{ACCOUNTS_URL}/api/token",
                data={"grant_type": "client_credentials"},
                auth=(client_id, secret),
            )
            if response.status_code != 200:
                raise Unavailable(
                    "Spotify lehnt die Zugangsdaten ab. Prüfe SPOTIFY_CLIENT_ID und "
                    "SPOTIFY_CLIENT_SECRET."
                )
            payload = response.json()
            self._app_token = payload["access_token"]
            self._app_token_expires = time.time() + payload["expires_in"] - EXPIRY_MARGIN
            return self._app_token

    def _user_token(self, user_id: str, force: bool = False) -> str:
        with self._token_lock:
            with session_scope() as db:
                row = db.scalar(select(SpotifyToken).where(SpotifyToken.user_id == user_id))
            if row is None:
                raise Conflict("Verbinde zuerst dein Spotify-Konto in den Einstellungen.")
            if not force and time.time() < row.expires_at:
                return row.access_token
            response = self._send(
                "POST",
                f"{ACCOUNTS_URL}/api/token",
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": row.refresh_token,
                    "client_id": self._config.spotify_client_id,
                },
            )
            if response.status_code in (400, 401):
                self.disconnect(user_id)
                raise Conflict("Die Verbindung zu Spotify ist abgelaufen. Verbinde dein Konto neu.")
            if response.status_code != 200:
                raise UpstreamError("Spotify konnte die Anmeldung nicht erneuern.")
            return self._store_user_token(user_id, response.json(), row.refresh_token)

    @staticmethod
    def _store_user_token(user_id: str, payload: dict[str, Any], old_refresh: str = "") -> str:
        with session_scope() as db:
            row = db.scalar(select(SpotifyToken).where(SpotifyToken.user_id == user_id))
            if row is None:
                row = SpotifyToken(user_id=user_id)
                db.add(row)
            row.access_token = payload["access_token"]
            row.refresh_token = payload.get("refresh_token") or old_refresh
            row.expires_at = time.time() + payload["expires_in"] - EXPIRY_MARGIN
        return payload["access_token"]

    # --- Account link (authorization code with PKCE) ----------------------------------------

    def begin_login(self, user_id: str) -> tuple[str, str]:
        """Return the authorize URL and the state that identifies this login attempt."""
        if not self._config.spotify_client_id:
            raise Unavailable("Spotify ist nicht eingerichtet: SPOTIFY_CLIENT_ID fehlt.")
        now = time.monotonic()
        self._logins = {
            state: login
            for state, login in self._logins.items()
            if now - login.created_at < LOGIN_TTL
        }
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        digest = hashlib.sha256(verifier.encode()).digest()
        self._logins[state] = PendingLogin(user_id, verifier, now)
        query = urlencode(
            {
                "client_id": self._config.spotify_client_id,
                "response_type": "code",
                "redirect_uri": self._config.spotify_redirect_uri,
                "state": state,
                "scope": SCOPES,
                "code_challenge_method": "S256",
                "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
            }
        )
        return f"{ACCOUNTS_URL}/authorize?{query}", state

    def finish_login(self, state: str, code: str) -> None:
        login = self._logins.pop(state, None)
        if login is None or time.monotonic() - login.created_at > LOGIN_TTL:
            raise Invalid("Die Spotify-Anmeldung ist abgelaufen. Starte sie erneut.")
        response = self._send(
            "POST",
            f"{ACCOUNTS_URL}/api/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self._config.spotify_redirect_uri,
                "client_id": self._config.spotify_client_id,
                "code_verifier": login.verifier,
            },
        )
        if response.status_code != 200:
            raise UpstreamError("Spotify hat die Anmeldung nicht bestätigt.")
        self._store_user_token(login.user_id, response.json())

    @staticmethod
    def is_connected(user_id: str) -> bool:
        with session_scope() as db:
            query = select(SpotifyToken.id).where(SpotifyToken.user_id == user_id)
            return db.scalar(query) is not None

    @staticmethod
    def disconnect(user_id: str) -> None:
        with session_scope() as db:
            db.execute(delete(SpotifyToken).where(SpotifyToken.user_id == user_id))

    # --- Catalogue ------------------------------------------------------------------------

    @staticmethod
    def _check_id(spotify_id: str) -> str:
        if not _ID.match(spotify_id):
            raise Invalid("Das ist keine gültige Spotify-ID.")
        return spotify_id

    def search(self, query: str, kind: str, limit: int) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for offset in range(0, limit, SEARCH_PAGE_SIZE):
            size = min(SEARCH_PAGE_SIZE, limit - offset)
            page = self._get(
                "/search", q=query, type=kind, market=MARKET, limit=size, offset=offset
            )[f"{kind}s"]
            items.extend(item for item in page["items"] if item)
            if not page.get("next"):
                break
        return items

    def track(self, spotify_id: str) -> dict[str, Any]:
        return self._get(f"/tracks/{self._check_id(spotify_id)}", market=MARKET)

    def album(self, spotify_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        album = self._get(f"/albums/{self._check_id(spotify_id)}", market=MARKET)
        return album, self._all_items(album["tracks"])

    def artist(self, spotify_id: str) -> dict[str, Any]:
        return self._get(f"/artists/{self._check_id(spotify_id)}")

    def artist_albums(self, spotify_id: str) -> list[dict[str, Any]]:
        page = self._get(
            f"/artists/{self._check_id(spotify_id)}/albums",
            include_groups="album,single",
            market=MARKET,
            limit=10,
        )
        items = list(page["items"])
        while page.get("next") and len(items) < 50:
            page = self._get(page["next"])
            items.extend(page["items"])
        return items

    def artist_tracks(self, artist: dict[str, Any]) -> list[dict[str, Any]]:
        """Popular tracks of an artist.

        The dedicated top-tracks endpoint is no longer available to personal apps. A field
        search returns tracks by relevance and is filtered to exactly this artist.
        """
        name = artist["name"].replace('"', " ")
        found = self.search(f'artist:"{name}"', "track", 20)
        return [t for t in found if any(a["id"] == artist["id"] for a in t["artists"])]

    # --- Playlists ------------------------------------------------------------------------

    def playlist(
        self, playlist_id: str, user_id: str
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Return playlist metadata and its tracks, using the linked account if there is one."""
        account = user_id if self.is_connected(user_id) else None
        path = f"/playlists/{self._check_id(playlist_id)}"
        playlist = self._get(path, account, market=MARKET)
        page = playlist.get("items") or playlist.get("tracks")
        if not isinstance(page, dict) or "items" not in page:
            raise Forbidden(
                "Spotify gibt den Inhalt dieser Playlist nur an ihren Besitzer und an "
                "Mitwirkende heraus."
                + ("" if account else " Verbinde dein Spotify-Konto in den Einstellungen.")
            )
        entries = self._all_items(page, account)
        candidates = [entry.get("item") or entry.get("track") for entry in entries]
        tracks = [t for t in candidates if t and t.get("type") == "track" and t.get("id")]
        return playlist, tracks

    def user_playlists(self, user_id: str) -> list[dict[str, Any]]:
        return self._all_items(self._get("/me/playlists", user_id, limit=50), user_id)


_client: SpotifyClient | None = None
_client_lock = threading.Lock()


def get_spotify() -> SpotifyClient:
    global _client
    with _client_lock:
        if _client is None:
            _client = SpotifyClient(get_config())
        return _client
