"""Limits concurrent downloads and lets playback go before prefetching."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any


class DownloadJob:
    """Work that needs a download slot.

    `listeners` are the users waiting to hear the result right now. A job without any is
    prefetching: it only runs in spare slots and gives its slot up when playback needs it.
    """

    def __init__(self, work: Callable[[], Awaitable[Any]]) -> None:
        self.listeners: set[str] = set()
        self.running = False
        self._work = work
        self._task: asyncio.Task | None = None
        self._preempted = False

    @property
    def urgent(self) -> bool:
        return bool(self.listeners)

    @property
    def preemptible(self) -> bool:
        return self.running and not self.urgent and not self._preempted

    def preempt(self) -> None:
        self._preempted = True
        if self._task:
            self._task.cancel()

    async def run(self, slots: "DownloadSlots") -> Any:
        """Run to completion, starting over after being preempted."""
        while True:
            await slots.acquire(self)
            self.running = True
            self._preempted = False
            try:
                self._task = asyncio.ensure_future(self._work())
                return await self._task
            except asyncio.CancelledError:
                if not self._preempted:
                    # Cancelled from outside: take the work down as well.
                    self._task.cancel()
                    await asyncio.wait([self._task])
                    raise
            finally:
                self.running = False
                self._task = None
                slots.release()


class DownloadSlots:
    """A semaphore with two classes of waiters.

    Playback queues at the semaphore itself. Prefetching never does, it waits until a slot is
    free and no playback is waiting, so it cannot get in front.
    """

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._semaphore = asyncio.Semaphore(limit)
        self._urgent_waiting = 0
        self._changed = asyncio.Event()
        self._running: set[DownloadJob] = set()

    @property
    def active(self) -> int:
        return len(self._running)

    async def acquire(self, job: DownloadJob) -> None:
        while not job.urgent and (self._semaphore.locked() or self._urgent_waiting):
            await self._changed.wait()
        if self._semaphore.locked():
            self._preempt_one()
        self._urgent_waiting += 1
        try:
            await self._semaphore.acquire()
        finally:
            self._urgent_waiting -= 1
        self._running.add(job)

    def release(self) -> None:
        self._running = {job for job in self._running if job.running}
        self._semaphore.release()
        self._notify()

    def wake(self) -> None:
        """Look at the priorities again, after a release or a change of listeners."""
        if self._urgent_waiting and self._semaphore.locked():
            self._preempt_one()
        self._notify()

    def _notify(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    def _preempt_one(self) -> None:
        victim = next((job for job in self._running if job.preemptible), None)
        if victim:
            victim.preempt()
