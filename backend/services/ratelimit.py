"""Per-user request limits.

Implemented as route dependencies rather than ASGI middleware, because the user is only known
once authentication ran. State is in memory, which matches the single worker process.
"""

import math
import threading
import time
from collections import defaultdict, deque

from fastapi import Depends

from backend.auth import CurrentUser
from backend.errors import RateLimited

WINDOW_SECONDS = 60
LIMITS = {"search": 30, "stream": 20, "playlist": 60, "jam": 120, "radio": 60, "lyrics": 60}


class RateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: defaultdict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._streaming: dict[str, int] = {}
        self._now = time.monotonic

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._streaming.clear()

    def hit(self, bucket: str, user_id: str) -> None:
        """Count a request in a sliding window. Refused requests do not extend the wait."""
        with self._lock:
            self._count(bucket, user_id)

    def _count(self, bucket: str, user_id: str) -> None:
        hits = self._hits[bucket, user_id]
        now = self._now()
        while hits and hits[0] <= now - WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= LIMITS[bucket]:
            raise RateLimited(retry_after=max(1, math.ceil(hits[0] + WINDOW_SECONDS - now)))
        hits.append(now)

    def start_stream(self, user_id: str, track_id: int) -> None:
        """Count a stream start. Further range requests for the same track are free."""
        with self._lock:
            if self._streaming.get(user_id) != track_id:
                self._count("stream", user_id)
                self._streaming[user_id] = track_id

    def stream_failed(self, user_id: str) -> None:
        """Make the next attempt count again, since it repeats all the work."""
        with self._lock:
            self._streaming.pop(user_id, None)


limiter = RateLimiter()


def _limit(bucket: str):
    def check(user: CurrentUser) -> None:
        limiter.hit(bucket, user.id)

    return Depends(check)


search_limit = _limit("search")
playlist_limit = _limit("playlist")
jam_limit = _limit("jam")
radio_limit = _limit("radio")
lyrics_limit = _limit("lyrics")
