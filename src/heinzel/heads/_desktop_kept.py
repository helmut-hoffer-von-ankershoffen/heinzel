"""The desktop app's release, downloaded and verified once and kept until it is installed.

What a published release holds never changes, but proving it costs several requests to GitHub's API. The app is often
open when its update is found, or the first try fails. So the verified archive is kept, one at a time: the check in the
background, the countdown and `hz app install` all take it, and the install itself then needs no network.
"""

import hashlib
import json
import os
import shutil
import stat
from contextlib import suppress
from pathlib import Path

import platformdirs

from heinzel import HeinzelError
from heinzel.heads._desktop_archive import MAX_ARCHIVE_BYTES
from heinzel.kernel import private_directory, private_write
from heinzel.spec._config import APP_NAME

FOLDER, RECORD = "desktop-release", "verified.json"


def _folder() -> Path:
    cache = os.environ.get("HZ_CACHE_DIR")
    return (Path(cache).expanduser() if cache else platformdirs.user_cache_path(APP_NAME)) / FOLDER


def record() -> Path:
    """The file that says which archive is here: it changes with every download and its acceptance."""
    return _folder() / RECORD


def _digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _found(version: str, flavor: str) -> tuple[Path, str] | None:
    """The kept archive of this release and flavor with the digest it was verified with."""
    folder = _folder()
    try:
        record = json.loads((folder / RECORD).read_text(encoding="utf-8"))
        if (record["version"], record["flavor"]) != (version, flavor):
            return None
        archive = folder / Path(str(record["name"])).name
        info = archive.lstat()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    ours = stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077
    return (archive, str(record["sha256"])) if ours and info.st_size <= MAX_ARCHIVE_BYTES else None


def name(version: str, flavor: str) -> str | None:
    """The kept archive's file name; None when there is none for this release and flavor."""
    found = _found(version, flavor)
    return None if found is None else found[0].name


def ready(version: str, flavor: str) -> bool:
    """Whether the release is here and the app in it was accepted (`accept`); its bytes are checked when it is taken."""
    if _found(version, flavor) is None:
        return False
    try:
        return json.loads((_folder() / RECORD).read_text(encoding="utf-8")).get("accepted") is True
    except (OSError, ValueError, AttributeError):
        return False


def accept(version: str, flavor: str) -> None:
    """Note that the app in the kept archive passed the installer's own checks: its identity and its signature."""
    if _found(version, flavor) is None:
        return
    with suppress(OSError, ValueError, HeinzelError):
        record = json.loads((_folder() / RECORD).read_text(encoding="utf-8"))
        private_write(_folder() / RECORD, json.dumps(record | {"accepted": True}))


def take(version: str, flavor: str, directory: Path) -> Path | None:
    """A copy of the kept archive in `directory`, its bytes checked now; None when there is none or it is damaged."""
    if (found := _found(version, flavor)) is None:
        return None
    archive, digest = found
    copy = directory / archive.name
    with suppress(OSError):
        shutil.copyfile(archive, copy)
        if _digest(copy) == digest:
            return copy
    copy.unlink(missing_ok=True)
    forget()
    return None


def keep(version: str, flavor: str, archive: Path) -> None:
    """Keep the archive just verified, in place of any other; not being able to only costs the next download."""
    folder = _folder()
    forget()
    try:
        private_directory(folder)
        target = folder / archive.name
        shutil.copyfile(archive, target)
        target.chmod(0o600)
        record = {"version": version, "flavor": flavor, "name": archive.name, "sha256": _digest(archive)}
        private_write(folder / RECORD, json.dumps(record))  # last: only a complete copy has a record
    except (OSError, HeinzelError):
        forget()


def forget() -> None:
    """The app is at its release: nothing needs the download any more."""
    shutil.rmtree(_folder(), ignore_errors=True)
