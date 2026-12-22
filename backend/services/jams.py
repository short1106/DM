"""Jams: several people hear the same queue at the same time, each on their own device.

The server keeps the queue and the clock. Clients wait for changes with a long poll and play
along. Everything lives on the event loop and in memory, so a restart of the server ends all jams.
"""

import asyncio
import secrets
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field

from backend.auth import User
from backend.errors import Forbidden, Invalid, NotFound

# Without letters and digits that look alike.
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6
MAX_ENTRIES = 1000
MAX_MEMBERS = 50
WAIT_SECONDS = 25
# Phones in the background are slow to ask again.
MEMBER_TIMEOUT = 180
# A jam that nobody has open any more.
IDLE_SECONDS = 1800


@dataclass
class Entry:
    id: int
    track_id: int
    added_by: str


@dataclass
class Member:
    id: str
    name: str
    seen: float


@dataclass
class Jam:
    code: str
    host_id: str
    members: dict[str, Member]
    entries: list[Entry] = field(default_factory=list)
    index: int = 0
    playing: bool = False
    # Position at `since`. The clock stands still until the first device has loaded the track.
    position: float = 0.0
    since: float | None = None
    guests_control: bool = True
    version: int = 1
    next_id: int = 1
    changed: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def current(self) -> Entry | None:
        return self.entries[self.index] if self.index < len(self.entries) else None

    def may_control(self, user_id: str) -> bool:
        return self.guests_control or user_id == self.host_id


class JamService:
    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._jams: dict[str, Jam] = {}
        self._now = now

    # --- Membership ---------------------------------------------------------------------------

    def create(
        self, user: User, track_ids: list[int], index: int, position: float, playing: bool
    ) -> Jam:
        self.leave(user.id)
        code = self._new_code()
        jam = Jam(code, user.id, {user.id: self._member(user)})
        self._append(jam, user.id, track_ids)
        jam.index = min(index, max(0, len(jam.entries) - 1))
        jam.position = position if jam.entries else 0.0
        jam.playing = playing and bool(jam.entries)
        self._jams[code] = jam
        return jam

    def join(self, user: User, code: str) -> Jam:
        jam = self.find(code)
        if user.id not in jam.members:
            if len(jam.members) >= MAX_MEMBERS:
                raise Invalid(f"In einem Jam ist Platz für {MAX_MEMBERS} Personen.")
            self.leave(user.id)
            jam.members[user.id] = self._member(user)
            self._touch(jam)
        return jam

    def leave(self, user_id: str) -> None:
        """Leave the current jam. When the host leaves, it ends for everybody."""
        jam = self.of(user_id)
        if jam is None:
            return
        if user_id == jam.host_id:
            self._end(jam)
        else:
            del jam.members[user_id]
            self._touch(jam)

    def find(self, code: str) -> Jam:
        self._expire()
        jam = self._jams.get(code.strip().upper())
        if jam is None:
            raise NotFound("Diesen Jam gibt es nicht mehr. Lass dir einen neuen Link schicken.")
        return jam

    def of(self, user_id: str) -> Jam | None:
        self._expire()
        return next((jam for jam in self._jams.values() if user_id in jam.members), None)

    def require(self, user_id: str) -> Jam:
        jam = self.of(user_id)
        if jam is None:
            raise NotFound("Du bist in keinem Jam.")
        return jam

    async def wait(self, user_id: str, version: int) -> Jam | None:
        """Return the jam once it differs from `version`, or after a while in any case."""
        jam = self.of(user_id)
        if jam is None:
            return None
        jam.members[user_id].seen = self._now()
        if jam.version == version:
            with suppress(TimeoutError):
                await asyncio.wait_for(jam.changed.wait(), WAIT_SECONDS)
            jam = self.of(user_id)
            if jam:
                jam.members[user_id].seen = self._now()
        return jam

    # --- Playback -----------------------------------------------------------------------------

    def position(self, jam: Jam) -> float:
        elapsed = self._now() - jam.since if jam.playing and jam.since is not None else 0.0
        return jam.position + elapsed

    def ready(self, user_id: str, entry_id: int) -> None:
        """A device has loaded the track. The first one starts the clock."""
        jam = self.require(user_id)
        if self._is_current(jam, entry_id) and jam.playing and jam.since is None:
            jam.since = self._now()
            self._touch(jam)

    def finished(self, user_id: str, entry_id: int) -> None:
        """Every device reports the end of a track, the first report counts."""
        jam = self.require(user_id)
        if not self._is_current(jam, entry_id):
            return
        if jam.index + 1 < len(jam.entries):
            self._go_to(jam, jam.index + 1)
        else:
            jam.playing, jam.position, jam.since = False, 0.0, None
            self._touch(jam)

    def play(self, user_id: str) -> None:
        jam = self._controlled(user_id)
        if jam.current and not jam.playing:
            jam.playing, jam.since = True, None
            self._touch(jam)

    def pause(self, user_id: str) -> None:
        jam = self._controlled(user_id)
        if jam.playing:
            jam.position = self.position(jam)
            jam.playing, jam.since = False, None
            self._touch(jam)

    def seek(self, user_id: str, seconds: float) -> None:
        jam = self._controlled(user_id)
        if jam.current:
            jam.position = seconds
            jam.since = self._now() if jam.since is not None else None
            self._touch(jam)

    def jump(self, user_id: str, entry_id: int) -> None:
        jam = self._controlled(user_id)
        self._go_to(jam, self._index_of(jam, entry_id))

    # --- Queue --------------------------------------------------------------------------------

    def add(self, user_id: str, track_ids: list[int], where: str) -> None:
        """`end`, `next`, or `now`, which also starts the first new track."""
        jam = self.require(user_id)
        if where == "now":
            self._controlled(user_id)
        was_empty = not jam.entries
        at = None if where == "end" or was_empty else jam.index + 1
        self._append(jam, user_id, track_ids, at)
        if where == "now" or was_empty:
            self._go_to(jam, at or 0)
        else:
            self._touch(jam)

    def remove(self, user_id: str, entry_id: int) -> None:
        jam = self.require(user_id)
        index = self._index_of(jam, entry_id)
        if jam.entries[index].added_by != user_id:
            self._controlled(user_id)
        was_current = index == jam.index
        del jam.entries[index]
        if index < jam.index:
            jam.index -= 1
        if was_current:
            if index < len(jam.entries):
                self._go_to(jam, index, playing=jam.playing)
                return
            jam.index = max(0, len(jam.entries) - 1)
            jam.playing, jam.position, jam.since = False, 0.0, None
        self._touch(jam)

    def move(self, user_id: str, entry_id: int, to: int) -> None:
        jam = self._controlled(user_id)
        current = jam.current
        entry = jam.entries.pop(self._index_of(jam, entry_id))
        jam.entries.insert(to, entry)
        jam.index = jam.entries.index(current)
        self._touch(jam)

    def set_guests_control(self, user_id: str, allowed: bool) -> None:
        jam = self.require(user_id)
        if user_id != jam.host_id:
            raise Forbidden("Das kann nur, wer den Jam gestartet hat.")
        jam.guests_control = allowed
        self._touch(jam)

    # --- Internals ----------------------------------------------------------------------------

    def _member(self, user: User) -> Member:
        # The part before the @ is enough, the full address is nobody else's business.
        name = (user.display_name or user.email or "Gast").partition("@")[0]
        return Member(user.id, name, self._now())

    def _new_code(self) -> str:
        while True:
            code = "".join(secrets.choice(_ALPHABET) for _ in range(CODE_LENGTH))
            if code not in self._jams:
                return code

    def _append(self, jam: Jam, user_id: str, track_ids: list[int], at: int | None = None) -> None:
        if len(jam.entries) + len(track_ids) > MAX_ENTRIES:
            raise Invalid(f"Ein Jam fasst höchstens {MAX_ENTRIES} Titel.")
        new = [Entry(jam.next_id + n, track_id, user_id) for n, track_id in enumerate(track_ids)]
        jam.next_id += len(new)
        at = len(jam.entries) if at is None else at
        jam.entries[at:at] = new

    def _go_to(self, jam: Jam, index: int, playing: bool = True) -> None:
        jam.index, jam.playing, jam.position, jam.since = index, playing, 0.0, None
        self._touch(jam)

    @staticmethod
    def _is_current(jam: Jam, entry_id: int) -> bool:
        return jam.current is not None and jam.current.id == entry_id

    @staticmethod
    def _index_of(jam: Jam, entry_id: int) -> int:
        for index, entry in enumerate(jam.entries):
            if entry.id == entry_id:
                return index
        raise NotFound("Dieser Titel ist nicht mehr im Jam.")

    def _controlled(self, user_id: str) -> Jam:
        jam = self.require(user_id)
        if not jam.may_control(user_id):
            raise Forbidden("Die Wiedergabe steuert, wer den Jam gestartet hat.")
        return jam

    @staticmethod
    def _touch(jam: Jam) -> None:
        jam.version += 1
        # Wakes everybody who waits now, later ones wait for the next change.
        jam.changed.set()
        jam.changed = asyncio.Event()

    def _end(self, jam: Jam) -> None:
        self._jams.pop(jam.code, None)
        self._touch(jam)

    def _expire(self) -> None:
        now = self._now()
        for jam in list(self._jams.values()):
            if all(now - member.seen > IDLE_SECONDS for member in jam.members.values()):
                self._end(jam)
                continue
            # The host stays, otherwise a phone that sleeps for a while would end the jam.
            gone = [
                member.id
                for member in jam.members.values()
                if now - member.seen > MEMBER_TIMEOUT and member.id != jam.host_id
            ]
            for user_id in gone:
                del jam.members[user_id]
            if gone:
                self._touch(jam)


_service: JamService | None = None


def get_jams() -> JamService:
    global _service
    if _service is None:
        _service = JamService()
    return _service


def close_jams() -> None:
    global _service
    _service = None
