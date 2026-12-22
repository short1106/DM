"""HTTP client for public JSON APIs: request spacing, backoff and error mapping."""

import threading
import time
from typing import Any

import httpx

from backend.errors import NotFound, Unavailable, UpstreamError

MAX_ATTEMPTS = 4
MAX_WAIT_SECONDS = 20
# Requests that would queue up for longer are refused, so an outage cannot pile up requests.
MAX_QUEUE_SECONDS = 5


class RateLimitedError(Exception):
    """Raised by a response check when the API reports its limit inside a 200 response."""


class JsonApi:
    def __init__(
        self,
        label: str,
        requests_per_second: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._label = label
        self._interval = 1 / requests_per_second
        self._http = httpx.Client(timeout=15, transport=transport)
        self._lock = threading.Lock()
        self._next_slot = 0.0
        self._sleep = time.sleep

    def _wait_for_slot(self) -> None:
        """Space requests evenly, across all threads."""
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next_slot)
            if slot - now > MAX_QUEUE_SECONDS:
                raise Unavailable(
                    f"{self._label} ist gerade überlastet.", retry_after=MAX_QUEUE_SECONDS
                )
            self._next_slot = slot + self._interval
        if slot > now:
            self._sleep(slot - now)

    def check(self, payload: Any) -> None:
        """Hook for APIs that report errors in the body of a successful response."""

    def get(self, url: str, **params: Any) -> dict[str, Any]:
        for attempt in range(MAX_ATTEMPTS):
            last_attempt = attempt == MAX_ATTEMPTS - 1
            wait = 0.5 * 2**attempt
            self._wait_for_slot()
            try:
                response = self._http.get(url, params=params or None)
            except httpx.TransportError as error:
                if last_attempt:
                    raise self._unreachable() from error
                self._sleep(wait)
                continue

            if response.status_code == 404:
                raise NotFound(f"Bei {self._label} wurde dazu nichts gefunden.")
            limited = response.status_code == 429
            if response.status_code == 200:
                try:
                    payload = response.json()
                    self.check(payload)
                    return payload
                except RateLimitedError:
                    limited = True
                except ValueError as error:
                    raise self._unreachable() from error
            elif response.status_code < 500 and not limited:
                raise UpstreamError(
                    f"{self._label} hat mit Fehler {response.status_code} geantwortet.",
                    outage=True,
                )

            header = response.headers.get("retry-after", "")
            if limited and header.isdigit():
                wait = max(float(header), wait)
            if last_attempt or wait > MAX_WAIT_SECONDS:
                if limited:
                    raise Unavailable(
                        f"{self._label} hat das Anfragelimit erreicht.",
                        retry_after=max(1, round(wait)),
                        outage=True,
                    )
                raise self._unreachable()
            self._sleep(wait)
        raise AssertionError("unreachable")

    def _unreachable(self) -> UpstreamError:
        return UpstreamError(f"{self._label} ist gerade nicht erreichbar.", outage=True)
