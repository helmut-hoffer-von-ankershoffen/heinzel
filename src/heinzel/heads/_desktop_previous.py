"""The app the native one replaced, kept until the native one was seen to run on this Mac.

hz makes only the native app for the Mac, so a Mac with the Electron app gets the native one in its place, whether hz
installed the old one or the person did. Should the new one not start here, no release could bring the old one back.
So the old app stays beside it, in the hidden folder the installer swapped it into and without the `.app` that would
let macOS open it. It goes back to its place if the new one does not start. Once that ran for `STEADY_SECONDS` or asked
for its update as it quit, the old one goes to the Trash, however many versions came in between. hz deletes none.

A note names that folder, and it is written before anything moves. The app itself says the rest: as long as it is in
the folder it is kept. Both ways are the installer's one journalled swap, so a kill or a full disk at any moment leaves
the old app in its place or in the noted folder. The note stays when the app is back: it is that one app's mark, so
that the next version keeps it again, also a native one that the person had downloaded. While the note can't be read,
any app that hz replaced may be that one, and hz deletes none.

The installer calls `set_aside`, `tidy`, `clear`, `seen` and `uninstalled` with its lock held; the others take it.
"""

import os
import shutil
import time
from contextlib import suppress
from pathlib import Path
from subprocess import SubprocessError
from typing import Literal

import psutil
from pydantic import BaseModel, ConfigDict, Field

from heinzel import HeinzelError
from heinzel.heads import _desktop_log
from heinzel.heads import _desktop_messages as say
from heinzel.heads._desktop_archive import BUNDLE_NAME
from heinzel.heads._desktop_receipt import Receipt
from heinzel.heads._desktop_report import SILENT
from heinzel.heads._desktop_seal import ForeignAppError
from heinzel.heads._desktop_stale import STAGE_PREFIX
from heinzel.heads._desktop_sync import sync_directory
from heinzel.heads._desktop_unowned import to_trash
from heinzel.kernel import private_read, private_write
from heinzel.services.core._desktop_update_settled import (
    app_did_not_start,
    forget_settled_update,
    settle_desktop_update,
)

RECORD = "desktop-previous-app.json"
_KEPT = "app"
START_SECONDS = 20.0
"""How long the new app may take until one of its processes runs."""
STEADY_SECONDS = 5.0
"""How long it has to run then: an app that crashes at its start is gone before."""
_POLL_SECONDS = 0.25


class _Previous(BaseModel):
    """The replaced app and its record, and where it is kept."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1] = 1
    folder: str = Field(pattern=r"^\.heinzel-desktop-[a-z0-9_]{8}$")
    applications: str
    record: Receipt

    @property
    def app(self) -> Path | None:
        """The old app in its folder, under its own name while the installer moves it; None once it is not there."""
        for name in (_KEPT, BUNDLE_NAME):
            app = Path(self.applications) / self.folder / name
            if self.is_at(app):
                return app
        return None

    def is_at(self, app: Path) -> bool:
        """Whether the old app itself, not only one like it, is at `app`."""
        try:
            info = app.lstat()
        except FileNotFoundError:
            return False
        return (info.st_ino, getattr(info, "st_birthtime_ns", None)) == (self.record.inode, self.record.birth_time)


def _config(home: Path | None) -> Path:
    return (home or Path.home()).resolve() / ".config" / "heinzel"  # a private file is never read through a link


def _read(config: Path) -> _Previous | None:
    """What is kept; a record that can't be read keeps nothing: there is no way back then, and the new app stays."""
    try:
        return _Previous.model_validate_json(private_read(config / RECORD))
    except (OSError, ValueError, HeinzelError):
        return None


def unreadable(config: Path) -> bool:
    """Whether there is a note that can't be read: any app hz replaced may be the person's then."""
    return _read(config) is None and os.path.lexists(config / RECORD)


def set_aside(record: Receipt, staging: Path, config: Path) -> None:
    """Note that the app of `record` is kept in `staging` once the native one is in its place.

    What the note before was about goes to the Trash first, also if that one can't be read: nothing names it later.

    Raises:
        HeinzelError: If that can't be noted, or an app kept before can't go. Nothing is replaced then.
        OSError: If the disk refuses the note.
    """
    before = place(config)
    for app in doubtful(config) if before is None else [before]:
        if _leaves(app, config) is None:
            shutil.rmtree(staging / BUNDLE_NAME, ignore_errors=True)  # the new one: `clear` could not tell whose it is
            msg = f"The app kept before could not be moved to the Trash: {app}"
            raise HeinzelError(msg)
    note = _Previous(folder=staging.name, applications=str(staging.parent), record=record)
    fresh = config / f"{RECORD}.new"
    private_write(fresh, note.model_dump_json())
    fresh.replace(config / RECORD)  # also over one that hz may not write to; it marks its app until then
    sync_directory(config)


def tidy(config: Path) -> Path | None:
    """The folder that keeps the old app, with nothing else in it; None while none is kept."""
    if (app := place(config)) is None:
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


def clear(folder: Path, config: Path) -> None:
    """Remove `folder` of an ended install, unless it keeps the app that was replaced.

    With a note that is there and can't be read, the app in it may be that one. Then that goes to the Trash. It stays if
    macOS refuses, and so does one that was about to go back: without the `.app`, `_desktop_stale` leaves it alone.
    """
    if tidy(config) == folder:
        return
    if unreadable(config):
        app = folder / BUNDLE_NAME
        if os.path.lexists(app):
            try:
                to_trash(app, config.parent.parent)
            except OSError:
                with suppress(FileNotFoundError):  # it is in the Trash, but the disk did not confirm it
                    app.rename(folder / _KEPT)
        if os.path.lexists(folder / _KEPT):
            return
    with suppress(FileNotFoundError):
        shutil.rmtree(folder)


def doubtful(config: Path) -> list[Path]:
    """Where apps stayed that may be the person's, while the note that would tell can't be read."""
    from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - it imports this module

    if not unreadable(config):
        return []
    beside = [bundle.parent for bundle in installer.bundles(config.parent.parent)]
    return [app for folder in beside for app in folder.glob(f"{STAGE_PREFIX}*/{_KEPT}")]


def _leaves(app: Path, config: Path) -> Path | None:
    """Move `app` out of its hidden folder to the Trash and say where it is there; None if macOS refused: it stays."""
    try:
        trashed = to_trash(app, config.parent.parent)
    except OSError:
        return None
    shutil.rmtree(app.parent, ignore_errors=True)
    return trashed


def drop(config: Path) -> Path | None:
    """Move the kept app to the Trash and say where it is there; None if there is none, or macOS refused: it stays.

    With none, the note stays too: it is the mark of the app that is back in its place, however often that runs.
    """
    if (app := place(config)) is None or (trashed := _leaves(app, config)) is None:
        return None
    with suppress(OSError):
        (config / RECORD).unlink()
    return trashed


def uninstalled(config: Path) -> list[str]:
    """No app of hz is here any more: the kept one goes to the Trash, and the note, which marks none now.

    Returns:
        The lines that say where an app stayed all the same.
    """
    drop(config)
    if (app := place(config)) is not None:
        return [say.not_trashed(app)]
    if stayed := doubtful(config):
        return [say.not_told_apart(app) for app in stayed]
    with suppress(OSError):
        (config / RECORD).unlink()
    return []


def came_back(record: Receipt, config: Path) -> bool:
    """Whether the app of `record` was kept or about to be before, and is in its place again."""
    note = _read(config)
    return note is not None and (note.record.inode, note.record.birth_time) == (record.inode, record.birth_time)


def place(config: Path) -> Path | None:
    """Where the replaced app is kept; None while none is."""
    note = _read(config)
    return None if note is None else note.app


def kept(home: Path | None = None) -> Path | None:
    """Where a replaced app waits for the first start of the new one; None while none does."""
    return place(_config(home))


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


def unproven(version: str | None, home: Path) -> bool:
    """Whether the native app of `version`, the one here, has yet to run: an app is kept, or its start failed before."""
    return kept(home) is not None or bool(app_did_not_start(home, version))


def _ran(version: str, config: Path) -> None:
    """The app of `version` ran: the one before goes, and nothing is said of a start that failed any more."""
    drop(config)
    if app_did_not_start(config.parent.parent, version):
        forget_settled_update(config.parent.parent)


def seen(bundle: Path, version: str, config: Path) -> None:
    """Let the kept app go when the native one of `version` at `bundle` runs now and goes on, whoever opened it."""
    if unproven(version, config.parent.parent) and started(bundle, wait=0.0):
        _ran(version, config)


def asked_for_update(version: str, home: Path) -> None:
    """An app quit and asked for its update in this process: the native app does that only once it ran.

    The Electron app asks the same when hz quits it to replace it. That process is older than the new app is here.
    `version` is the one of hz.
    """
    from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - it imports this module

    if not unproven(version, home):
        return
    with installer.locked_installation_config(home.resolve(strict=True)) as config:
        bundle, native = installer.locate_installation(home.resolve(), config)
        if native is not None and psutil.Process().create_time() > bundle.lstat().st_ctime:
            _ran(native.release, config)


def forget(home: Path | None = None) -> None:
    """The new app started: the kept one goes for good, and so does what an earlier start of it had settled."""
    from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - it imports this module

    home = (home or Path.home()).resolve(strict=True)
    with installer.locked_installation_config(home) as config:
        drop(config)
        forget_settled_update(home)


def put_back(version: str | None, home: Path | None = None) -> Path | None:
    """Put the kept app in the place of the native one of `version` that did not start.

    That this version did not start is noted first, so nothing tries it again by itself, however this ends. Nobody may
    have watched: the browser and Doctor say the same as the error until the app ran (`app_did_not_start`).

    An app that was changed, or that is older than hz's signed apps, does not go back: it goes to the Trash. One that
    macOS could not check stays kept for the next try.

    Returns:
        Where the old app is again; None when the native app runs after all.

    Raises:
        DesktopInstallationError: If it is not back; its words say where it is. The native app stays.
    """
    from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - it imports this module

    home = (home or Path.home()).resolve(strict=True)
    trashed: Path | None = None
    try:
        with (
            _desktop_log.step("install", "put_back", refused=version) as result,
            installer.locked_installation_config(home) as config,
        ):
            result["outcome"] = "none"
            try:
                back = _swap_back(version, home, config)
            except ForeignAppError as exc:
                trashed = None if exc.__cause__ else drop(config)  # a check that could not run says nothing about it
                msg = f"hz may not install the app it replaced: {exc.reason}"
                raise installer.DesktopInstallationError(msg) from exc
            if back is not None:
                result["outcome"] = "back"
                return back
            if started(installer.locate_installation(home, config)[0], wait=0.0):
                return None
            msg = "Another version is in its place by now, or nothing is kept."
            raise installer.DesktopInstallationError(msg)
    except (HeinzelError, OSError, SubprocessError, RuntimeError, ValueError) as exc:
        msg, told, where = f"{say.NOT_STARTED} {exc}", app_did_not_start(home, version), kept(home)
        if told and where is None and trashed is None:  # it went to the Trash at an earlier try
            problem = say.Problem(*told.split("\n"))
        else:
            problem = say.not_put_back(where, trashed)
        if version is not None and told:
            _settle(home, version, problem)
        raise installer.DesktopInstallationError(msg, problem) from exc


def _settle(home: Path, version: str, problem: say.Problem) -> None:
    settle_desktop_update(home, version, say.NOT_STARTED, left="\n".join(problem.lines()))


def _swap_back(version: str | None, home: Path, config: Path) -> Path | None:
    """The swap of `put_back`, in one transaction like every install; None when it does not come to that."""
    from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - it imports this module

    installer.end_registration(home, config)
    bundle, native = installer.locate_installation(home, config)
    if native is not None and came_back(native, config):
        return bundle  # another hz was faster
    note, folder = _read(config), tidy(config)
    if note is None or native is None or (native.flavor, native.release) != ("swift", version):
        return None
    _settle(home, native.release, say.not_put_back(None if folder is None else folder / _KEPT))
    if folder is None or bundle.parent != folder.parent:
        return None
    with installer.staging_folders(bundle.parent, config, folder) as (staging, files):
        (folder / _KEPT).rename(staging / BUNDLE_NAME)
        old = note.record
        installer.write_record(staging, files, old.release, Path(old.executable), native=old.flavor == "swift")
        state = installer.install_candidate(bundle, config, staging, files, native, SILENT)
    if state == "deferred":
        return None
    settle_desktop_update(home, native.release, say.NOT_STARTED)  # it is not here now: no more to say of it
    return bundle
