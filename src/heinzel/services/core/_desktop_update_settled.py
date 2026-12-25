"""A version of the desktop app that no automatic attempt can bring: it did not start here, or needs a newer macOS.

`_desktop_update_failure` bounds how often a failed update is repeated. Repeating these ends the same way, so nothing
tries by itself again until hz has another version, or this Mac the macOS that every version needs; a person's own
command still may.

Its own file and module: a published process holds the older ones in memory, and the installer it loads reads this.
"""

import platform
from contextlib import suppress
from pathlib import Path

from packaging.version import InvalidVersion, Version
from pydantic import Field, ValidationError

from heinzel.services.core._private_control import private_read, private_write
from heinzel.spec._errors import HeinzelError
from heinzel.spec._model import BaseModel

UPDATE_SETTLED = Path(".config/heinzel/desktop-update-settled.json")
"""Under the home folder."""


class DesktopUpdateSettled(BaseModel):
    """Why the app of one version is not tried again by itself."""

    version: str = Field(description="The hz release whose app it is.")
    reason: str = Field(description="Why, in one plain line.")
    macos: str | None = Field(
        default=None,
        description="The oldest macOS that app runs on, when this Mac's is older. A later app needs it too.",
    )
    left: str = Field(
        default="",
        description="What a person reads while that app is the one here: where the app before is, and what to do. It "
        "counts only then: once the one before is back, it is out of date.",
    )


def _file(home: Path) -> Path:
    return home.resolve() / UPDATE_SETTLED  # a private file is never read through a link, and a home may be one


def settle_desktop_update(home: Path, version: str, reason: str, *, macos: str | None = None, left: str = "") -> None:
    """Note that the app of `version` is not tried again by itself; on a full disk it is, and noted then."""
    found = DesktopUpdateSettled(version=version, reason=reason, macos=macos, left=left)
    with suppress(OSError, HeinzelError):
        private_write(_file(home), found.model_dump_json())


def desktop_update_settled(home: Path, version: str) -> DesktopUpdateSettled | None:
    """Why nothing tries the app of `version` by itself here; None when something may.

    That one did not start holds for its version alone. That this Mac's macOS is too old holds for each, so that none
    is downloaded only to be refused, until this Mac has the macOS it takes.
    """
    try:
        found = DesktopUpdateSettled.model_validate_json(private_read(_file(home)))
    except (OSError, ValidationError, UnicodeDecodeError, HeinzelError):
        return None
    if found.macos is None:
        return found if found.version == version else None
    try:
        return found if Version(platform.mac_ver()[0]) < Version(found.macos) else None
    except InvalidVersion:  # no Mac, or no version
        return None


def app_did_not_start(home: Path, version: str | None) -> str:
    """What to say of the app of `version`, which is the one here, when it did not start and none came back for it."""
    found = None if version is None else desktop_update_settled(home, version)
    return "" if found is None else found.left


def forget_settled_update(home: Path) -> None:
    """The app is here and in use: nothing is settled any more."""
    with suppress(OSError):
        (home / UPDATE_SETTLED).unlink()
