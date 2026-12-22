"""The Firefox profile with the YouTube sign-in, as files on disk."""

import fcntl
import json
import os
import shutil
import sqlite3
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

_DATABASE = "cookies.sqlite"
_BACKUP = "cookies.backup.sqlite"
_STATE = ".dulidan-profile"
_LOCK = ".dulidan-lock"


class ProfileError(Exception):
    """The profile cannot be used right now. The message is meant for the UI."""


@dataclass
class State:
    """What is known about the sign-in. It lives in the profile and moves with it."""

    # ok, signed_out (only a person can help) or failed (worth another try)
    result: str | None = None
    reason: str | None = None
    last_run: float | None = None
    login_at: float | None = None


class Profile:
    def __init__(self, path: Path) -> None:
        self.path = path.absolute()

    # --- Ownership and access -----------------------------------------------------------------

    @property
    def managed(self) -> bool:
        """Only profiles created by the app are opened. The everyday profile of a person could
        be damaged by a browser of another version."""
        return (self.path / _STATE).is_file()

    def create(self) -> None:
        if self.managed:
            return
        try:
            self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
            if any(self.path.iterdir()):
                raise ProfileError(
                    f"Der Ordner {self.path} enthält schon ein anderes Profil. Wähle einen leeren."
                )
            self.write_state(State())
        except OSError as error:
            raise ProfileError(f"{self.path} ist nicht beschreibbar.") from error

    def check(self) -> None:
        """Raise unless a browser can be started on the profile."""
        if not self.path.is_dir():
            raise ProfileError(f"Der Profilordner {self.path} fehlt.")
        if not self.managed:
            raise ProfileError(f"Das Profil {self.path} gehört nicht zu Dulidan Music.")
        if not os.access(self.path, os.R_OK | os.W_OK | os.X_OK):
            raise ProfileError(f"Der Profilordner {self.path} ist nicht beschreibbar.")

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Reserve the profile for one browser, across processes."""
        self.check()
        with (self.path / _LOCK).open("w") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ProfileError("Das Browser-Profil wird gerade benutzt.") from None
            # Left behind by a killed browser or by another machine. Firefox would take the
            # process ID in there for a running instance.
            for name in ("lock", ".parentlock"):
                (self.path / name).unlink(missing_ok=True)
            yield

    # --- State --------------------------------------------------------------------------------

    def read_state(self) -> State:
        try:
            return State(**json.loads((self.path / _STATE).read_text()))
        except (OSError, ValueError, TypeError):
            return State()

    def write_state(self, state: State) -> None:
        draft = self.path / f"{_STATE}.new"
        draft.write_text(json.dumps(asdict(state)))
        draft.replace(self.path / _STATE)

    # --- Cookies ------------------------------------------------------------------------------

    @property
    def signed_in(self) -> bool:
        return self._signed_in(_DATABASE)

    def _signed_in(self, database: str) -> bool:
        """Whether the cookies of a YouTube account are there and not expired."""
        source = self.path / database
        with tempfile.TemporaryDirectory(prefix="dulidan-") as workdir:
            # A running Firefox locks the database, so read a copy together with its journal.
            copy = Path(workdir) / _DATABASE
            try:
                shutil.copyfile(source, copy)
                if (journal := self.path / f"{database}-wal").is_file():
                    shutil.copyfile(journal, f"{copy}-wal")
                connection = sqlite3.connect(copy)
                try:
                    rows = connection.execute(
                        "SELECT name, expiry FROM moz_cookies WHERE host LIKE '%.youtube.com'"
                    ).fetchall()
                finally:
                    connection.close()
            except (OSError, sqlite3.Error):
                return False
        now = time.time()
        # Newer versions of Firefox store milliseconds.
        names = {
            name for name, expiry in rows if (expiry / 1000 if expiry > 1e11 else expiry) > now
        }
        return "LOGIN_INFO" in names and bool(names & {"SAPISID", "__Secure-3PAPISID"})

    def sign_out(self) -> None:
        """Forget the YouTube session. The Google account stays known to the browser."""
        if not (self.path / _DATABASE).is_file():
            return
        connection = sqlite3.connect(self.path / _DATABASE)
        try:
            with connection:
                connection.execute("DELETE FROM moz_cookies WHERE name = 'LOGIN_INFO'")
        except sqlite3.Error as error:
            raise ProfileError("Die Cookies des Profils sind beschädigt.") from error
        finally:
            connection.close()

    def save(self) -> None:
        """Make the cookies readable for yt-dlp and keep a copy. No browser may be running."""
        connection = sqlite3.connect(self.path / _DATABASE)
        try:
            # yt-dlp reads the database file only, not the journal next to it.
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            connection.close()
        if self.signed_in:
            draft = self.path / f"{_BACKUP}.new"
            shutil.copyfile(self.path / _DATABASE, draft)
            draft.replace(self.path / _BACKUP)

    def restore(self) -> bool:
        """Bring the last good cookies back. Returns whether there were any."""
        if not self._signed_in(_BACKUP):
            return False
        for name in (f"{_DATABASE}-wal", f"{_DATABASE}-shm"):
            (self.path / name).unlink(missing_ok=True)
        shutil.copyfile(self.path / _BACKUP, self.path / _DATABASE)
        return True
