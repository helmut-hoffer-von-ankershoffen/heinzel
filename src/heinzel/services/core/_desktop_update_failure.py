"""The record of an automatic desktop app update that did not end well: how often, when and why.

The web server writes it before it starts the installer, so an attempt that dies without a word counts too; the
installer completes it, and a success removes it. It bounds the retries (never a restart loop, never given up) and
lets `hz system update` and `hz system doctor` say why the app stayed behind.

Its own file, not part of `_desktop_app`, for the reason `_desktop_update_promise` names: a published process holds the
older module in memory. `heinzel.kernel._desktop_update_failure` is the published path and is this very module.
"""

import os
import stat
from contextlib import suppress
from pathlib import Path

from pydantic import Field, ValidationError

from heinzel.services import _resident
from heinzel.services.core._remembered import remembered
from heinzel.spec._model import BaseModel

UPDATE_FAILED = Path(".config/heinzel/desktop-update-failed.json")
"""Under the home folder."""
RETRY_AFTER = (3600.0, 6 * 3600.0, 24 * 3600.0)
"""How long after an attempt that touched the open app the next may start; from the third on it stays at once a day.

An app that needs longer to quit than the installer waits, on a busy Mac, is no reason never to update it.
"""
UNTOUCHED_RETRY = 6 * 3600.0
"""How long after a failure that left the open app alone (a failed download) the next may start, without an end."""
UNFINISHED = "The installer ended without saying why."
_MAX_BYTES = 4096
_REASON_LENGTH = 300


class DesktopUpdateFailure(BaseModel):
    """The attempts to bring the desktop app to `version` that have not succeeded."""

    version: str = Field(description="The hz release the app should have followed to.")
    tries: int = Field(ge=1, description="How many attempts were made in all.")
    restarts: int = Field(ge=0, description="Those that asked the open app to quit, or ended without a word.")
    touched: bool = Field(description="Whether the last one is among them.")
    running: bool = Field(description="Whether the last one was started automatically and has not said how it ended.")
    at: float = Field(description="When the last one started or failed, in seconds since 1970.")
    reason: str = Field(description="Why it failed, in one plain line.")
    until: float | None = Field(
        default=None, description="When GitHub answers again, if its limit was the reason; then the next may start."
    )

    @property
    def next_try(self) -> float:
        """When the app may be restarted for this release on its own again."""
        if self.until is not None and not self.touched:
            return self.until
        if not self.touched or not self.restarts:
            return self.at + UNTOUCHED_RETRY
        return self.at + RETRY_AFTER[min(self.restarts, len(RETRY_AFTER)) - 1]

    def holds(self, now: float) -> bool:
        """Whether no automatic attempt may start at `now`; one a clock that was ahead wrote down holds nothing."""
        return remembered(self.at, now) is not None and now < self.next_try


def may_replace_app(app: Path) -> bool:
    """Whether this account may replace the app where it is: its folder and the app itself let it.

    The folder rule is the installer's own (`system_applications_usable`). An app that is not there stands in no way.
    """
    try:
        app.lstat()
    except FileNotFoundError:
        return True
    except OSError:  # it is there, or may be, and this account can't even look at it
        return False
    try:
        folder = app.parent.lstat()
    except OSError:
        return False
    ours = folder.st_uid == os.getuid() or (folder.st_uid == 0 and folder.st_gid in os.getgroups())
    return (
        stat.S_ISDIR(folder.st_mode)
        and not folder.st_mode & 0o002
        and ours
        and os.access(app.parent, os.W_OK | os.X_OK)
        and os.access(app, os.W_OK)
    )


def desktop_update_failure(home: Path, version: str) -> DesktopUpdateFailure | None:
    """The record for `version`; None without one, for another release, or when it can't be read."""
    try:
        fd = os.open(home / UPDATE_FAILED, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as file:
            found = DesktopUpdateFailure.model_validate_json(file.read(_MAX_BYTES + 1))
    except (OSError, ValidationError):
        return None
    return found if found.version == version else None


def desktop_update_started(home: Path, version: str, now: float) -> bool:
    """Count an automatic attempt before it starts; False when it can't be recorded, so none may start.

    It counts as one that touched the app until it says otherwise: an installer that dies can't.
    """
    before = desktop_update_failure(home, version)
    return _write(
        home,
        DesktopUpdateFailure(
            version=version,
            tries=1 if before is None else before.tries + 1,
            restarts=1 if before is None else before.restarts + 1,
            touched=True,
            running=True,
            at=now,
            reason=UNFINISHED,
        ),
    )


def desktop_update_failed(  # noqa: PLR0913 - each fact of one attempt
    home: Path, version: str, reason: str, now: float, *, touched: bool, until: float | None = None
) -> None:
    """Say why the attempt under way failed, whether it had asked the open app to quit, and until when GitHub waits."""
    before = desktop_update_failure(home, version)
    running = before is not None and before.running  # counted when it started; a person's own attempt was not
    tries, restarts = (0, 0) if before is None else (before.tries, before.restarts)
    failure = DesktopUpdateFailure(
        version=version,
        tries=tries if running else tries + 1,
        restarts=max(0, restarts - running + touched),
        touched=touched,
        running=False,
        at=now,
        reason=" ".join(reason.split())[:_REASON_LENGTH] or UNFINISHED,
        until=until,
    )
    _write(home, failure)


def desktop_update_succeeded(home: Path) -> None:
    """The app is at the release: forget what failed before."""
    with suppress(OSError):
        (home / UPDATE_FAILED).unlink()


def _write(home: Path, record: DesktopUpdateFailure) -> bool:
    path = home / UPDATE_FAILED
    draft = path.with_name(f"{path.name}.{os.getpid()}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(record.model_dump_json())
        draft.replace(path)
    except OSError:
        return False
    return True


# The kernel path stays the home of every class and function (pickles, resident processes).
_resident.publish(globals(), "heinzel.kernel._desktop_update_failure")
