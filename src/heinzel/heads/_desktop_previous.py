"""The app the native one replaced, kept until the native one was seen to run on this Mac.

hz makes only the native app for the Mac, so a Mac with the Electron app gets the native one in its place, whether hz
installed the old one or the person did. Should the new one not start here, no release could bring the old one back.
So the old app stays beside it, in the hidden folder the installer swapped it into and without the `.app` that would
let macOS open it. It goes once the new app ran for `STEADY_SECONDS` or the next version came, or back to its place.

A note names that folder, and it is written before anything moves. The app itself says the rest: as long as it is in
the folder it is kept, and once it is in its place again the note goes (`tidy`). Both ways are the installer's one
journalled swap, so a kill or a full disk at any moment leaves the old app in its place or in the noted folder.

The installer calls `set_aside`, `tidy`, `seen` and `drop` with its lock held; the others take that lock.
"""

import shutil
import time
from contextlib import suppress
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from heinzel import HeinzelError
from heinzel.heads import _desktop_log
from heinzel.heads import _desktop_messages as say
from heinzel.heads._desktop_archive import BUNDLE_NAME
from heinzel.heads._desktop_receipt import Receipt
from heinzel.heads._desktop_report import SILENT
from heinzel.heads._desktop_sync import sync_directory
from heinzel.heads._desktop_unowned import to_trash
from heinzel.kernel import private_read, private_write
from heinzel.services.core._desktop_update_settled import forget_settled_update, settle_desktop_update

RECORD = "desktop-previous-app.json"
_KEPT = "app"
START_SECONDS = 20.0
"""How long the new app may take until one of its processes runs."""
STEADY_SECONDS = 5.0
"""How long it has to run then: an app that crashes at its start is gone before."""
_POLL_SECONDS = 0.25


class _Previous(BaseModel):
    """The replaced app and its record, where it is kept, and for which version of the native app."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1] = 1
    folder: str = Field(pattern=r"^\.heinzel-desktop-[a-z0-9_]{8}$")
    applications: str
    record: Receipt
    trial: str
    """The version that has yet to start here."""
    theirs: bool
    """Whether the person installed it, not hz: it goes to the Trash in the end and is never deleted."""

    @property
    def app(self) -> Path | None:
        """The old app in its folder, under its own name while the installer moves it; None once it is not there."""
        for name in (_KEPT, BUNDLE_NAME):
            app = Path(self.applications) / self.folder / name
            with suppress(FileNotFoundError):
                info = app.lstat()
                if (info.st_ino, getattr(info, "st_birthtime_ns", None)) == (self.record.inode, self.record.birth_time):
                    return app
        return None


def _config(home: Path | None) -> Path:
    return (home or Path.home()).resolve() / ".config" / "heinzel"  # a private file is never read through a link


def _read(config: Path) -> _Previous | None:
    """What is kept; a record that can't be read keeps nothing: there is no way back then, and the new app stays."""
    try:
        return _Previous.model_validate_json(private_read(config / RECORD))
    except (OSError, ValueError, HeinzelError):
        return None


def set_aside(record: Receipt, staging: Path, config: Path, *, trial: str, theirs: bool) -> None:
    """Note that the app of `record` is kept in `staging` once the one of version `trial` is in its place.

    Raises:
        HeinzelError: If that can't be noted, or an app kept before can't go. Nothing is replaced then.
        OSError: If the disk refuses the note.
    """
    drop(config)
    if kept(config.parent.parent):
        msg = "The app kept before could not be moved to the Trash."
        raise HeinzelError(msg)
    note = _Previous(folder=staging.name, applications=str(staging.parent), record=record, trial=trial, theirs=theirs)
    private_write(config / RECORD, note.model_dump_json())


def tidy(config: Path) -> Path | None:
    """The folder that keeps the old app, with nothing else in it; a note whose app is not in its folder goes."""
    if (note := _read(config)) is None:
        return None
    if (app := note.app) is None:
        (config / RECORD).unlink()
        return None
    for left in [path for path in app.parent.iterdir() if path != app]:
        if left.is_dir() and not left.is_symlink():
            shutil.rmtree(left)
        else:
            left.unlink()
    if app.name != _KEPT:
        app.rename(app.with_name(_KEPT))
        sync_directory(app.parent)
    return app.parent


def drop(config: Path) -> None:
    """Delete the kept app, or move the person's own to the Trash; where that is refused, it stays kept."""
    if (note := _read(config)) is not None and (app := note.app) is not None:
        if note.theirs:
            try:
                to_trash(app, config.parent.parent)
            except OSError:
                return
        shutil.rmtree(app.parent, ignore_errors=True)
    with suppress(OSError):
        (config / RECORD).unlink()


def tried(version: str, config: Path) -> None:
    """Version `version` came: an app that was kept for the one before goes."""
    if (note := _read(config)) is not None and note.trial != version:
        drop(config)


def kept(home: Path | None = None) -> bool:
    """Whether a replaced app waits for the first start of the new one."""
    note = _read(_config(home))
    return note is not None and note.app is not None


def started(bundle: Path, *, wait: float = START_SECONDS) -> bool:
    """Whether the app at `bundle` runs within `wait` seconds and goes on for `STEADY_SECONDS`."""
    from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - it imports this module

    begun = time.monotonic()
    since: float | None = None
    while True:
        now = time.monotonic()
        if installer.is_open(bundle):
            since = now if since is None else since
            if now - since >= STEADY_SECONDS:
                return True
        elif since is not None or now - begun >= wait:
            return False
        time.sleep(_POLL_SECONDS)


def seen(bundle: Path, config: Path) -> None:
    """Let the kept app go when the native one at `bundle` runs now and goes on, whoever opened it."""
    if kept(config.parent.parent) and started(bundle, wait=0.0):
        drop(config)


def forget(home: Path | None = None) -> None:
    """The new app started: the kept one goes for good, and so does what an earlier start of it had settled."""
    from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - it imports this module

    home = (home or Path.home()).resolve(strict=True)
    with installer.locked_installation_config(home) as config:
        drop(config)
        forget_settled_update(home)


def put_back(home: Path | None = None) -> Path | None:
    """Put the kept app in the place of the native one that did not start, in one transaction like every install.

    That this version did not start is noted first, so nothing tries it again by itself, however this ends.

    Returns:
        Where the old app is again; None when the native app runs after all.

    Raises:
        DesktopInstallationError: If no app is kept for this version, or the kept one was changed. The native app stays.
        OSError: If the disk refuses it, with the same end.
    """
    from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - it imports this module

    home = (home or Path.home()).resolve(strict=True)
    with (
        _desktop_log.step("install", "put_back") as result,
        installer.locked_installation_config(home) as config,
    ):
        result["outcome"] = "none"
        installer.end_registration(home, config)
        bundle, native = installer.locate_installation(home, config)
        note, folder = _read(config), tidy(config)
        if (
            note is not None
            and folder is not None
            and native is not None
            and (native.flavor, native.release, bundle.parent) == ("swift", note.trial, folder.parent)
        ):
            settle_desktop_update(home, note.trial, say.NOT_STARTED)
            with installer.staging_folders(bundle.parent, config, folder) as (staging, files):
                (folder / _KEPT).rename(staging / BUNDLE_NAME)
                old = note.record
                installer.write_record(staging, files, old.release, Path(old.executable), native=old.flavor == "swift")
                state = installer.install_candidate(bundle, config, staging, files, native, SILENT)
            if state != "deferred":
                result.update(outcome=state, version=old.release, refused=native.release)
                return bundle
        if started(bundle, wait=0.0):
            return None
        raise installer.DesktopInstallationError(say.NOT_STARTED, say.not_put_back())
