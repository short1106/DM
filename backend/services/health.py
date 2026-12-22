"""Tracks which external sources are down, so one outage does not look like many failures."""

import threading
import time
from dataclasses import dataclass
from functools import lru_cache

LABELS = {
    "deezer": "Deezer",
    "itunes": "iTunes",
    "spotify": "Spotify",
    "youtube": "YouTube",
    "soundcloud": "SoundCloud",
    "deezer_preview": "Deezer-Vorschau",
}
FAILURE_THRESHOLD = 3
DEGRADED_SECONDS = 600


@dataclass(frozen=True)
class SourceStatus:
    name: str
    label: str
    status: str
    last_error: str | None
    retry_in: int
    problem: str | None


@dataclass
class _State:
    failures: int = 0
    degraded_until: float = 0.0
    last_error: str | None = None
    problem: str | None = None


class SourceHealth:
    """A source counts as degraded after several outages in a row, for a fixed time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._states = {name: _State() for name in LABELS}
        self._now = time.monotonic

    def record_failure(self, name: str, message: str, problem: str | None = None) -> None:
        with self._lock:
            state = self._states[name]
            state.failures += 1
            state.last_error = message
            state.problem = problem
            if state.failures >= FAILURE_THRESHOLD:
                state.degraded_until = self._now() + DEGRADED_SECONDS
                state.failures = 0

    def record_success(self, name: str) -> None:
        self.reset(name)

    def reset(self, name: str) -> None:
        with self._lock:
            self._states[name] = _State()

    def is_degraded(self, name: str) -> bool:
        return self._states[name].degraded_until > self._now()

    def last_error(self, name: str) -> str | None:
        return self._states[name].last_error

    def snapshot(self) -> list[SourceStatus]:
        now = self._now()
        return [
            SourceStatus(
                name=name,
                label=LABELS[name],
                status="degraded" if state.degraded_until > now else "ok",
                last_error=state.last_error,
                retry_in=max(0, round(state.degraded_until - now)),
                problem=state.problem,
            )
            for name, state in self._states.items()
        ]


@lru_cache
def get_health() -> SourceHealth:
    return SourceHealth()
