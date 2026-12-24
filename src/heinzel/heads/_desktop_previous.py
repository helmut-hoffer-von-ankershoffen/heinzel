"""The Electron app the native app replaced, kept until the native app was seen to run on this Mac.

hz makes only the native app for the Mac, so a Mac that still has hz's Electron app gets the native one with its next
update. Should that one not start here, no release could bring the old app back: the newer ones have none for the Mac.
So the replaced app stays beside the new one, in a hidden folder and without the `.app` that would let macOS open it.
It goes for good once the native app ran for `STEADY_SECONDS`, or it goes back to its place with its record.

The installer calls `set_aside`, `seen`, `refused` and `drop` with its lock held; the others take that lock.
"""

import shutil
import time
from contextlib import suppress
from pathlib import Path
from tempfile import mkdtemp
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from heinzel import HeinzelError
from heinzel.heads import _desktop_log
from heinzel.heads._desktop_archive import BUNDLE_NAME
from heinzel.heads._desktop_receipt import Receipt
from heinzel.heads._desktop_report import SILENT
from heinzel.heads._desktop_sync import sync_directory
from heinzel.kernel import private_read, private_write

RECORD = "desktop-previous-app.json"
_PREFIX, _KEPT = ".heinzel-previous-", "app"
START_SECONDS = 20.0
"""How long the new app may take until one of its processes runs."""
STEADY_SECONDS = 5.0
"""How long it has to run then: an app that crashes at its start is gone before."""
_POLL_SECONDS = 0.25


class _Previous(BaseModel):
    """Where the replaced app is, and what its record has to say again when it goes back."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1] = 1
    folder: str = Field(pattern=r"^\.heinzel-previous-[a-z0-9_]{8}$")
    applications: str
    release: str
    executable: str
    refused: str | None = None
    """The version of the native app that did not start here; the replaced app is back in its place then."""

    @property
    def app(self) -> Path:
        return Path(self.applications) / self.folder / _KEPT


def _config(home: Path | None) -> Path:
    return (home or Path.home()) / ".config" / "heinzel"


def _read(config: Path) -> _Previous | None:
    """What is kept; a record that can't be read keeps nothing: there is no way back then, and the new app stays."""
    try:
        return _Previous.model_validate_json(private_read(config / RECORD))
    except (OSError, ValueError, HeinzelError):
        return None


def set_aside(app: Path, record: Receipt, config: Path) -> None:
    """Keep the replaced `app` out of the installer's staging folder; not being able to only costs the way back."""
    drop(config)
    applications = app.parent.parent
    with _desktop_log.step("install", "set_aside", version=record.release) as result:
        try:
            folder = Path(mkdtemp(prefix=_PREFIX, dir=applications))
            kept = _Previous(
                folder=folder.name,
                applications=str(applications),
                release=record.release,
                executable=record.executable,
            )
            private_write(config / RECORD, kept.model_dump_json())  # first, so a crash leaves nothing unnamed
            app.rename(kept.app)
            sync_directory(folder)
        except (OSError, HeinzelError) as exc:
            result.update(outcome="none", reason=type(exc).__name__)


def drop(config: Path) -> None:
    """Delete the kept app and its record."""
    if (previous := _read(config)) is not None:
        shutil.rmtree(previous.app.parent, ignore_errors=True)
    with suppress(OSError):
        (config / RECORD).unlink()


def kept(home: Path | None = None) -> bool:
    """Whether a replaced app waits for the first start of the new one."""
    previous = _read(_config(home))
    return previous is not None and previous.refused is None and previous.app.is_dir()


def refused(config: Path, version: str) -> bool:
    """Whether the native app of `version` did not start here, so that only a person tries that one again."""
    previous = _read(config)
    return previous is not None and previous.refused == version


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
    """Delete the kept app when the native one at `bundle` runs now and goes on: whoever opened it, it starts here."""
    if kept(config.parent.parent) and started(bundle, wait=0.0):
        drop(config)


def forget(home: Path | None = None) -> None:
    """The new app started: the kept one goes for good."""
    from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - it imports this module

    with installer.locked_installation_config((home or Path.home()).resolve(strict=True)) as config:
        drop(config)


def put_back(home: Path | None = None) -> Path | None:
    """Replace the native app that did not start by the kept one, in one transaction like every install.

    Returns:
        Where the app is again; None if none is kept, or the native app runs after all.

    Raises:
        HeinzelError: If the kept app was changed, or the native one is not the copy hz installed. Both stay then.
        OSError: If the disk refuses it.
    """
    from heinzel.heads import _desktop_installation as installer  # noqa: PLC0415 - it imports this module

    home = (home or Path.home()).resolve(strict=True)
    with (
        _desktop_log.step("install", "put_back") as result,
        installer.locked_installation_config(home) as config,
    ):
        result["outcome"] = "none"
        if not kept(home) or (previous := _read(config)) is None:
            return None
        installer.end_registration(home, config)
        bundle, native = installer.locate_installation(home, config)
        if native is None or native.flavor != "swift":
            return None
        with installer.staging_folders(bundle.parent, config) as (staging, files):
            shutil.copytree(previous.app, staging / BUNDLE_NAME, symlinks=True)  # kept until its copy is in place
            installer.write_record(staging, files, previous.release, Path(previous.executable), native=False)
            state = installer.install_candidate(bundle, config, staging, files, native, SILENT)
        if state == "deferred":
            return None
        shutil.rmtree(previous.app.parent, ignore_errors=True)
        private_write(config / RECORD, previous.model_copy(update={"refused": native.release}).model_dump_json())
        result.update(outcome=state, version=previous.release, refused=native.release)
        return bundle
