"""Manage the macOS desktop bundle in /Applications (or ~/Applications) and its Finder CLI binding."""

import ctypes
import fcntl
import os
import platform
import shutil
import stat
import struct
import subprocess
import sys
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile, mkdtemp
from typing import Literal
from xml.parsers.expat import ExpatError

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from heinzel import HeinzelError
from heinzel.heads import _desktop_messages as say
from heinzel.heads import _desktop_previous as previous
from heinzel.heads import _desktop_widget as widget
from heinzel.heads._desktop_archive import BUNDLE_NAME, extract_bundle
from heinzel.heads._desktop_bundle import check_bundle, newer_macos
from heinzel.heads._desktop_closing import Closing
from heinzel.heads._desktop_lifecycle import QUIT_SECONDS, bundle_in_use, is_open, quit_app
from heinzel.heads._desktop_log import step
from heinzel.heads._desktop_receipt import Receipt as _Receipt
from heinzel.heads._desktop_release import VERSION, DesktopFlavor, fetch_archive, platform_flavor
from heinzel.heads._desktop_release import version_parts as _version_parts
from heinzel.heads._desktop_repair import install_again
from heinzel.heads._desktop_report import SILENT, Reporter
from heinzel.heads._desktop_seal import (
    SealReport,
    clear_our_quarantine,
    foreign,
    inspect_bundle,
    mark_quarantined,
    require_download,
)
from heinzel.heads._desktop_stale import STAGE_PREFIX, clear_stale_staging
from heinzel.heads._desktop_sync import sync_directory as _sync_directory
from heinzel.heads._desktop_sync import sync_tree as _sync_tree
from heinzel.kernel._desktop_app import (
    ELECTRON_ID,
    EXECUTABLES,
    NATIVE_ID,
    DesktopApp,
    read_bundle,
)
from heinzel.kernel._desktop_isolation import desktop_isolated

# Keep the established lifecycle imports available to installer callers.
__all__ = ["QUIT_SECONDS", "is_open", "quit_app"]

_RECEIPT = "desktop-installation.json"
_BINDING = "desktop-owned-cli.json"
INSTALLATION_JOURNAL = _JOURNAL = "desktop-installation-journal.json"
_USE_LOCK = "desktop-use.lock"
_CONFLICT = "The desktop bundle or its metadata is present without a matching ownership receipt."
_REPLACE_HINT = say.REPLACE_HINT
_MSG_ORPHANED = say.MSG_ORPHANED
_MSG_NO_RECORD = say.MSG_NO_RECORD
_MSG_MISMATCH = say.MSG_MISMATCH
_MSG_FOREIGN = say.MSG_FOREIGN
_MSG_BACKUP_EXISTS = say.MSG_BACKUP_EXISTS
_MSG_TRASH_FAILED = say.MSG_TRASH_FAILED
_MSG_JOURNAL_KEPT = say.MSG_JOURNAL_KEPT
_RENAME_SWAP = 0x00000002
_RENAME_EXCL = 0x00000004
_MAX_METADATA_BYTES = 4096
LOCK_WAIT = 120.0
"""Seconds to wait for another install, update or removal before giving up."""
_LOCK_NOTE_AFTER = 1.0
SYSTEM_APPLICATIONS = Path("/Applications")
"""Where Finder, Launchpad and Spotlight expect apps; used whenever this user may write there without a password."""
type DesktopInstallStatus = Literal["installed", "updated", "current", "deferred", "absent", "installed-pending"]


class DesktopInstallationError(HeinzelError):
    """The desktop bundle could not be managed safely.

    The message is the installer's diagnosis (shown with --details); `problem`, when set, is what a person reads.
    """

    def __init__(self, details: str, problem: say.Problem | None = None) -> None:
        super().__init__(details)
        self.problem = problem


class LeftoverInstallError(DesktopInstallationError):
    """An earlier install is recorded but its app is gone; `forget=True` sets the record aside and continues."""


type _Identity = tuple[int, int, int | None]
type _JournalState = Literal["pending", "committed", "rolled_back"]


class _MoveIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    public: _Identity | None
    private: _Identity | None


class _Journal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1] = 1
    state: _JournalState = "pending"
    operation: Literal["install", "uninstall"]
    staging: str = Field(pattern=r"^\.heinzel-desktop-[a-z0-9_]{8}$")
    metadata: str = Field(pattern=r"^\.heinzel-desktop-[a-z0-9_]{8}$")
    staging_identity: _Identity
    metadata_identity: _Identity
    bundle: _MoveIdentity
    binding: _MoveIdentity
    receipt: _MoveIdentity
    native_lifecycle: bool = False
    registered: bool = False
    applications: str | None = None
    """The folder the bundle moves in; absent in journals written before /Applications was supported."""


@dataclass(frozen=True)
class _Move:
    public: Path
    private: Path
    identity: _MoveIdentity

    def status(self) -> bool:
        actual = (_identity(self.public), _identity(self.private))
        before = (self.identity.public, self.identity.private)
        if actual == before:
            return False
        if actual == before[::-1]:
            return True
        raise DesktopInstallationError(_CONFLICT, say.not_matching())

    def apply(self, *, reverse: bool = False) -> None:
        if self.status() != reverse:
            raise DesktopInstallationError(_CONFLICT, say.not_matching())
        source, target = (self.public, self.private) if self.identity.private is None else (self.private, self.public)
        if reverse:
            source, target = target, source
        _rename(source, target, swap=self.identity.public is not None and self.identity.private is not None)
        if self.status() == reverse:
            raise DesktopInstallationError(_CONFLICT, say.not_matching())
        _sync_directory(source.parent)
        _sync_directory(target.parent)


def _check_platform() -> None:
    if desktop_isolated():
        msg = "The desktop app is disabled by HZ_DESKTOP_ISOLATED=1."
        raise DesktopInstallationError(msg, say.isolated_session())
    if sys.platform != "darwin" or platform.machine() != "arm64":
        msg = "Managed desktop installation requires an Apple silicon Mac."
        raise DesktopInstallationError(msg, say.needs_apple_silicon())


def system_applications_usable(path: Path | None = None) -> bool:
    """Whether this user can install into the system Applications folder without sudo or a password prompt.

    True for the usual root:admin 0775 folder when the user is in its group (admin users), or a folder the user
    owns. A world-writable or foreign-owned folder is never used.
    """
    if desktop_isolated():
        return False
    path = path or SYSTEM_APPLICATIONS
    try:
        info = path.lstat()
    except OSError:
        return False
    uid = os.getuid()
    return (
        stat.S_ISDIR(info.st_mode)
        and not info.st_mode & 0o002
        and (info.st_uid == uid or (info.st_uid == 0 and info.st_gid in os.getgroups()))
        and os.access(path, os.W_OK | os.X_OK)
    )


def _applications_directory(applications: Path, home: Path) -> None:
    if applications == home / "Applications":
        _owned_directory(applications)
    elif applications != SYSTEM_APPLICATIONS or not system_applications_usable(applications):
        msg = f"The desktop installer cannot safely use {applications}."
        raise DesktopInstallationError(msg, say.unsafe_folder(applications))


def _locate(home: Path, config: Path) -> tuple[Path, _Receipt | None]:
    """Find the owned bundle in /Applications or ~/Applications, else where a new one would go.

    Raises:
        DesktopInstallationError: If the receipt matches neither location or the target is not ours.
    """
    candidates = _bundles(home)
    for bundle in candidates:
        if os.path.lexists(bundle):
            try:
                record = _owned_installation(bundle, config)
            except DesktopInstallationError:
                continue
            if record is not None:
                return bundle, record
    target = candidates[0] if system_applications_usable() else candidates[1]
    if target == candidates[0] and os.path.lexists(target) and _read_metadata(config / _RECEIPT) is None:
        msg = _MSG_FOREIGN.format(target=target)
        raise DesktopInstallationError(msg, say.foreign_copy(target, everyone=True))
    return target, _owned_installation(target, config)


def _any_in_use(home: Path) -> bool:
    return any(_in_use(folder / BUNDLE_NAME) for folder in (SYSTEM_APPLICATIONS, home / "Applications"))


def _owned_directory(path: Path) -> None:
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        msg = f"The desktop installer cannot safely use {path}."
        raise DesktopInstallationError(msg, say.unsafe_folder(path))


@contextmanager
def _open_lock(path: Path) -> Generator[int]:
    fd = os.open(path, os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDWR, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077:
            msg = "The desktop installer could not establish a safe installation lock."
            raise DesktopInstallationError(msg, say.no_safe_start())
        yield fd
    finally:
        os.close(fd)


def _lock_exclusive(fd: int, reporter: Reporter) -> None:
    started = time.monotonic()
    noted = False
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            waited = time.monotonic() - started
            if waited >= LOCK_WAIT:
                msg = (
                    f"Another Heinzelmännchen install, update or removal has held the desktop lock for "
                    f'{LOCK_WAIT:.0f} seconds. Wait for it to finish or quit it (look for "hz app" in `ps aux`), '
                    "then run the command again."
                )
                raise DesktopInstallationError(msg, say.busy()) from None
            if not noted and waited >= _LOCK_NOTE_AFTER:
                reporter.note(say.WAIT_FOR_LOCK)
                noted = True
            time.sleep(0.1)
        else:
            return


@contextmanager
def _locked_config(home: Path, reporter: Reporter = SILENT) -> Generator[Path]:
    config = home / ".config" / "heinzel"
    _owned_directory(config.parent)
    _owned_directory(config)
    with _open_lock(config / "desktop-installation.lock") as fd:
        _lock_exclusive(fd, reporter)
        yield config


def _confirm_installed(bundle: Path, config: Path, reporter: Reporter) -> None:
    """Check on disk that the receipt-owned bundle is really where we report it.

    Raises:
        DesktopInstallationError: If the bundle is missing, not owned or not the expected app.
    """
    with reporter.phase(say.VERIFY_INSTALLED):
        record = _owned_installation(bundle, config)
        if record is None:
            msg = f"The desktop app is not at {bundle} after installation."
            raise DesktopInstallationError(msg, say.lost())
        _verify_bundle(bundle, record.release, DesktopFlavor(record.flavor))


@contextmanager
def _desktop_use(config: Path) -> Generator[bool]:
    # The Finder launcher takes the same BSD lock for its entire managed session.
    with _open_lock(config / _USE_LOCK) as fd:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def _read_metadata(path: Path) -> bytes | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077:
            msg = say.MSG_NOT_PRIVATE.format(path=path)
            raise _conflict(msg, say.untrusted_record(path))
        contents = source.read(_MAX_METADATA_BYTES + 1)
        if len(contents) > _MAX_METADATA_BYTES:
            msg = say.MSG_TOO_LARGE.format(path=path)
            raise _conflict(msg, say.untrusted_record(path))
        return contents


def _conflict(detail: str, problem: say.Problem | None = None) -> DesktopInstallationError:
    """The ownership error: the installer's diagnosis with paths, and what the person reads."""
    return DesktopInstallationError(f"{_CONFLICT} {detail}", problem)


def _everyone(path: Path) -> bool:
    return path == SYSTEM_APPLICATIONS


def _owned_installation(bundle: Path, config: Path) -> _Receipt | None:
    receipt = _read_metadata(config / _RECEIPT)
    binding = _read_metadata(config / _BINDING)
    try:
        info = bundle.lstat()
    except FileNotFoundError as exc:
        if receipt is None and binding is None:
            return None
        found = " and ".join(str(config / name) for name, data in ((_RECEIPT, receipt), (_BINDING, binding)) if data)
        msg = _MSG_ORPHANED.format(found=found, bundle=bundle)
        raise _conflict(msg, say.leftover_install(bundle.parent, everyone=_everyone(bundle.parent))) from exc
    if receipt is None or binding is None:
        missing = config / (_RECEIPT if receipt is None else _BINDING)
        msg = _MSG_NO_RECORD.format(bundle=bundle, missing=missing)
        raise _conflict(msg + _REPLACE_HINT, say.foreign_copy(bundle, everyone=_everyone(bundle.parent)))
    mismatch = _conflict(
        _MSG_MISMATCH.format(bundle=bundle, receipt=config / _RECEIPT) + _REPLACE_HINT,
        say.foreign_copy(bundle, everyone=_everyone(bundle.parent)),
    )
    try:
        record = _Receipt.model_validate_json(receipt)
    except ValidationError as exc:
        raise mismatch from exc
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or not record.matches(bundle, info)
        or not VERSION.fullmatch(record.release)
        or not Path(record.executable).is_absolute()
        or "\0" in record.executable
        or binding != record.binding()
    ):
        raise mismatch
    return record


def _bundles(home: Path) -> tuple[Path, Path]:
    return (SYSTEM_APPLICATIONS / BUNDLE_NAME, home / "Applications" / BUNDLE_NAME)


def _set_aside(path: Path, stamp: str) -> Path:
    backup = path.with_name(f"{path.name}.orphaned-{stamp}")
    if os.path.lexists(backup):
        msg = _MSG_BACKUP_EXISTS.format(backup=backup)
        raise DesktopInstallationError(msg, say.busy())
    path.rename(backup)
    return backup


def _clear_orphaned_record(home: Path, config: Path, *, forget: bool) -> list[str]:
    """Set our own install record aside when the app it describes is gone from both folders.

    This happens when the app was moved to the Trash by hand (macOS offers only that for an app it calls damaged).
    Only the receipt and the binding, both written by this installer, are renamed and kept as backups; nothing is
    deleted and no other file is touched. A pending transaction journal is left to recovery.

    Returns:
        What was set aside, in plain words.

    Raises:
        LeftoverInstallError: If there is such a record and `forget` is False.
    """
    if os.path.lexists(config / _JOURNAL) or any(os.path.lexists(bundle) for bundle in _bundles(home)):
        return []
    leftovers = [config / name for name in (_RECEIPT, _BINDING) if _read_metadata(config / name) is not None]
    if not leftovers:
        return []
    if not forget:
        applications = SYSTEM_APPLICATIONS if system_applications_usable() else home / "Applications"
        found = " and ".join(map(str, leftovers))
        msg = f"{_CONFLICT} {_MSG_ORPHANED.format(found=found, bundle=applications / BUNDLE_NAME)}"
        raise LeftoverInstallError(msg, say.leftover_install(applications, everyone=_everyone(applications)))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backups = [_set_aside(path, stamp) for path in leftovers]
    _sync_directory(config)
    return [say.forgot_install(backups[0])]


def not_genuine(bundle: Path) -> str | None:
    """Why `bundle` is not a genuine Heinzel app that may be replaced unasked; None when it is one.

    Genuine means: the bundle itself (no symlink), the bundle id and executable of the native app or of the Electron
    app it follows, and a code seal that `inspect_bundle` accepts. Only such a copy is moved to the Trash without
    `--replace`.
    """
    found = read_bundle(bundle)
    if found is None:
        return None
    if (reason := _identity_problem(found)) is not None:
        return reason
    try:
        broken = inspect_bundle(bundle).problem is not None
    except (OSError, subprocess.SubprocessError):  # no codesign to ask: never vouch for the copy
        broken = True
    return say.REASON_SIGNATURE if broken else None


def _identity_problem(found: DesktopApp) -> str | None:
    if found.symlink:
        return say.REASON_SYMLINK
    wanted = next((name for variant, name in EXECUTABLES.items() if variant == found.variant), None)
    if wanted is None:
        return say.reason_bundle_id(found.bundle_id, NATIVE_ID)
    if found.executable != wanted:
        return say.reason_executable(found.executable, wanted)
    return None


def _owns_any(home: Path, config: Path) -> bool:
    for bundle in _bundles(home):
        with suppress(DesktopInstallationError):
            if os.path.lexists(bundle) and _owned_installation(bundle, config) is not None:
                return True
    return False


def _trash_unowned(home: Path, config: Path, *, genuine: bool = False) -> list[str]:
    """Move every Heinzelmaennchen.app this installer does not own to the Trash; never delete it.

    With `genuine`, only when no copy is owned and only a genuine app (`not_genuine`): one installed from a download,
    by an older hz or replaced by its own updater. Anything else is refused with the reason.

    Returns:
        What was moved, in plain words.

    Raises:
        DesktopInstallationError: If such an app is not genuine, is running or cannot be moved to the Trash.
    """
    notes: list[str] = []
    if genuine and _owns_any(home, config):
        return notes
    for bundle in _bundles(home):
        if not os.path.lexists(bundle):
            continue
        with suppress(DesktopInstallationError):
            if _owned_installation(bundle, config) is not None:
                continue
        if genuine and (reason := not_genuine(bundle)) is not None:
            msg = f"{_CONFLICT} {bundle} is not a Heinzel app hz may replace: {reason}."
            raise DesktopInstallationError(msg, say.not_genuine(bundle, reason, everyone=_everyone(bundle.parent)))
        if _in_use(bundle):
            msg = f"{bundle} is in use."
            raise DesktopInstallationError(msg, say.app_running(bundle.parent))
        trash = home / ".Trash" / f"Heinzelmaennchen {time.strftime('%Y-%m-%d %H.%M.%S')}.app"
        try:
            _rename(bundle, trash)
        except OSError as exc:
            msg = _MSG_TRASH_FAILED.format(bundle=bundle, reason=exc.strerror)
            raise DesktopInstallationError(msg, say.trash_failed(bundle, everyone=_everyone(bundle.parent))) from exc
        _sync_directory(bundle.parent)
        notes.append(say.trashed_copy(bundle, trash.name))
    return notes


def _in_use(bundle: Path, *, besides: Path | None = None) -> bool:
    """Whether a process runs from inside `bundle` (or a translocated copy of it); `besides` is not counted."""
    return bundle_in_use(bundle, besides=besides)


def _verify_bundle(bundle: Path, version: str, flavor: DesktopFlavor) -> None:
    bundle_id, executable_name = (
        (NATIVE_ID, EXECUTABLES["native"]) if flavor == DesktopFlavor.NATIVE else (ELECTRON_ID, EXECUTABLES["electron"])
    )
    problem = "The verified archive does not contain the expected Apple silicon desktop bundle."
    try:
        check_bundle(bundle, version, bundle_id, executable_name)
    except (OSError, ValueError, ExpatError, struct.error) as exc:
        raise DesktopInstallationError(problem, say.bad_archive()) from exc


def _runs_here(bundle: Path) -> None:
    """Refuse an app that needs a newer macOS than this Mac's, before the present one is closed or replaced.

    Raises:
        DesktopInstallationError: If this Mac's macOS is too old for it.
    """
    if (macos := newer_macos(bundle)) is not None:
        msg = f"The desktop app needs macOS {macos[0]}, and this Mac runs {macos[1]}."
        raise DesktopInstallationError(msg, say.needs_macos(*macos))


def _prepare_for_gatekeeper(bundle: Path, *, keep_quarantine: bool) -> None:
    """Take only an app this project signed and Apple notarized; quarantine it only when asked.

    macOS has not quarantined what Heinzel downloaded, so it would not ask Apple itself.
    """
    require_download(bundle)
    if keep_quarantine:
        mark_quarantined(bundle)


def _rename(source: Path, target: Path, *, swap: bool = False) -> None:
    """Rename exclusively, or atomically exchange an owned target with the staging item.

    Raises:
        OSError: If the filesystem rejects the requested operation.
    """
    rename = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True).renamex_np
    rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(os.fsencode(source), os.fsencode(target), _RENAME_SWAP if swap else _RENAME_EXCL):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(target))


def _identity(path: Path) -> _Identity | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (
        not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
        or info.st_uid != os.getuid()
        or info.st_mode & 0o022
        or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)
    ):
        raise DesktopInstallationError(_CONFLICT, say.not_matching())
    return (info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None))


def _write_journal(config: Path, journal: _Journal) -> None:
    with NamedTemporaryFile(dir=config, prefix=".desktop-journal-", delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(journal.model_dump_json().encode())
            file.flush()
            os.fsync(file.fileno())
            Path(temp).replace(config / _JOURNAL)
            _sync_directory(config)
        finally:
            temp.unlink(missing_ok=True)


def _moves(bundle: Path, config: Path, journal: _Journal) -> tuple[_Move, ...]:
    staging = bundle.parent / journal.staging
    metadata = config / journal.metadata
    app_move = _Move(bundle, staging / BUNDLE_NAME, journal.bundle)
    binding_move = _Move(config / _BINDING, metadata / _BINDING, journal.binding)
    receipt_move = _Move(config / _RECEIPT, metadata / _RECEIPT, journal.receipt)
    if journal.operation == "uninstall":
        return (app_move, binding_move, receipt_move)
    # Finder needs the binding by the time the app appears at its public path.
    return (binding_move, app_move, receipt_move)


def _journal_bundle(bundle: Path, journal: _Journal) -> Path:
    """The bundle path a journal's transaction moves: the folder it recorded, ~/Applications for older ones.

    Raises:
        DesktopInstallationError: If the journal names a folder the installer never uses.
    """
    if journal.applications is None:
        return bundle
    applications = Path(journal.applications)
    if applications not in {bundle.parent, SYSTEM_APPLICATIONS}:
        raise DesktopInstallationError(_CONFLICT, say.not_matching())
    return applications / BUNDLE_NAME


def _recover_transaction(bundle: Path, config: Path) -> None:
    data = _read_metadata(config / _JOURNAL)
    if data is None:
        return
    try:
        journal = _Journal.model_validate_json(data)
    except ValidationError as exc:
        raise DesktopInstallationError(_CONFLICT, say.not_matching()) from exc
    bundle = _journal_bundle(bundle, journal)

    directories = (
        (bundle.parent / journal.staging, journal.staging_identity),
        (config / journal.metadata, journal.metadata_identity),
    )
    for directory, expected in directories:
        actual = _identity(directory)
        if actual != expected and (journal.state == "pending" or actual is not None):
            raise DesktopInstallationError(_CONFLICT, say.not_matching())

    moves = _moves(bundle, config, journal)
    if journal.state == "pending":
        _rollback_pending(config, journal, moves)

    for move in moves:
        expected_public = move.identity.private if journal.state == "committed" else move.identity.public
        if _identity(move.public) != expected_public:
            raise DesktopInstallationError(_CONFLICT, say.not_matching())

    _owned_installation(bundle, config)
    if not _native_cleanup_ready(bundle, config, journal):
        return
    for directory, _ in directories:
        with suppress(FileNotFoundError):
            shutil.rmtree(directory)
        _sync_directory(directory.parent)
    (config / _JOURNAL).unlink()
    _sync_directory(config)


def _native_cleanup_ready(bundle: Path, config: Path, journal: _Journal) -> bool:
    if not journal.native_lifecycle:
        return True
    if journal.operation != "install":
        raise DesktopInstallationError(_CONFLICT, say.not_matching())
    retired = bundle.parent / journal.staging / BUNDLE_NAME
    retired_identity = _identity(retired)
    expected_retired = journal.bundle.public if journal.state == "committed" else journal.bundle.private
    if retired_identity is not None and retired_identity != expected_retired:
        raise DesktopInstallationError(_CONFLICT, say.not_matching())
    if journal.state == "committed" and not journal.registered:
        if not widget.register(bundle):
            return False  # Installed; preserve the journal so same-version retry actually registers.
        journal.registered = True
        _write_journal(config, journal)
    # Never roll back an installed app or delete possibly mapped retired resources.
    return retired_identity is None or not widget.retired_in_use(retired, bundle)


def _rollback_pending(config: Path, journal: _Journal, moves: tuple[_Move, ...]) -> None:
    # Check all entries before touching any. A crash during recovery leaves another valid prefix.
    statuses = tuple(move.status() for move in moves)
    if statuses != tuple(sorted(statuses, reverse=True)):
        raise DesktopInstallationError(_CONFLICT, say.not_matching())
    for move, applied in reversed(tuple(zip(moves, statuses, strict=True))):
        if applied:
            move.apply(reverse=True)
    journal.state = "rolled_back"
    _write_journal(config, journal)


def _move_identity(public: Path, private: Path) -> _MoveIdentity:
    return _MoveIdentity(public=_identity(public), private=_identity(private))


def _commit(  # noqa: PLR0913 - one transaction and what becomes of the replaced app
    bundle: Path,
    config: Path,
    staging: Path,
    files: Path,
    operation: Literal["install", "uninstall"],
    *,
    guard: Callable[[], None] | None = None,
    replaced: Callable[[Path], None] | None = None,
) -> None:
    """Move the staged files into place, or the present ones out, in one journalled transaction.

    `replaced` gets the app that was replaced, once the new one is in place for good; without it, it is deleted.

    Raises:
        DesktopInstallationError: If what is there changed; everything is as before then.
    """
    staging_identity = _identity(staging)
    metadata_identity = _identity(files)
    if staging_identity is None or metadata_identity is None:
        raise DesktopInstallationError(_CONFLICT, say.not_matching())
    journal = _Journal(
        operation=operation,
        native_lifecycle=operation == "install",
        staging=staging.name,
        metadata=files.name,
        staging_identity=staging_identity,
        metadata_identity=metadata_identity,
        bundle=_move_identity(bundle, staging / BUNDLE_NAME),
        binding=_move_identity(config / _BINDING, files / _BINDING),
        receipt=_move_identity(config / _RECEIPT, files / _RECEIPT),
        applications=str(bundle.parent),
    )
    _sync_directory(staging)
    _sync_directory(files)
    _sync_directory(staging.parent)
    _sync_directory(files.parent)
    if guard is not None:
        guard()
    try:
        _write_journal(config, journal)
        moves = _moves(bundle, config, journal)
        _apply_moves(moves, guarded=guard is not None)
        journal.state = "committed"
        _write_journal(config, journal)
    except BaseException as exc:
        try:
            _recover_transaction(bundle, config)
        except Exception as cleanup:  # noqa: BLE001 - recovery must preserve the original transaction failure
            exc.add_note(f"Desktop recovery needs attention: {cleanup}")
        raise
    if replaced is not None:
        replaced(staging / BUNDLE_NAME)
    _recover_transaction(bundle, config)


@contextmanager
def _staging(applications: Path, config: Path) -> Generator[tuple[Path, Path]]:
    files = Path(mkdtemp(prefix=STAGE_PREFIX, dir=config))
    try:
        staging = Path(mkdtemp(prefix=STAGE_PREFIX, dir=applications))
        try:
            yield staging, files
        finally:
            if not os.path.lexists(config / _JOURNAL):
                with suppress(FileNotFoundError):
                    shutil.rmtree(staging)
    finally:
        if not os.path.lexists(config / _JOURNAL):
            with suppress(FileNotFoundError):
                shutil.rmtree(files)


def _recover_before_use(home: Path, config: Path) -> bool:
    if not os.path.lexists(config / _JOURNAL):
        system = [SYSTEM_APPLICATIONS] if system_applications_usable() else []
        clear_stale_staging([config, home / "Applications", *system], lambda app: _in_use(app) or widget.in_use(app))
        return True
    with _desktop_use(config) as locked:
        if not locked or _any_in_use(home):
            return False
        try:
            _recover_transaction(home / "Applications" / BUNDLE_NAME, config)
        except DesktopInstallationError as exc:
            msg = _MSG_JOURNAL_KEPT.format(error=exc, journal=config / _JOURNAL)
            applications = home / "Applications"
            raise DesktopInstallationError(msg, say.interrupted(applications, everyone=False)) from exc
    return not os.path.lexists(config / _JOURNAL)


def _resume_native_install(home: Path, config: Path) -> bool | None:
    """Resume only committed native cleanup; other operations keep the conservative recovery gate.

    Raises:
        DesktopInstallationError: If a retained transaction is untrusted.
    """
    data = _read_metadata(config / _JOURNAL)
    if data is None:
        return None
    try:
        journal = _Journal.model_validate_json(data)
    except ValidationError as exc:
        raise DesktopInstallationError(_CONFLICT, say.not_matching()) from exc
    if not (journal.native_lifecycle and journal.operation == "install" and journal.state == "committed"):
        return None
    with _desktop_use(config) as locked:
        if not locked:
            return None
        _recover_transaction(home / "Applications" / BUNDLE_NAME, config)
        return not os.path.lexists(config / _JOURNAL)


def _end_registration(home: Path, config: Path) -> None:
    """End a committed install whose app macOS has not registered yet: that app is about to be replaced."""
    if (data := _read_metadata(config / _JOURNAL)) is None:
        return
    journal = _Journal.model_validate_json(data)
    if journal.state == "committed":
        journal.registered = True
        _write_journal(config, journal)
    _recover_transaction(home / "Applications" / BUNDLE_NAME, config)


def _migrate(bundle: Path, config: Path) -> Path:
    """Move an owned ~/Applications bundle into /Applications in one rename; keep it where it is otherwise.

    The rename keeps the bundle's identity, so the receipt stays valid and there is never a second copy.
    A different volume (EXDEV) or a refusal leaves the app where it was.
    """
    target = SYSTEM_APPLICATIONS / BUNDLE_NAME
    if bundle == target or not system_applications_usable():
        return bundle
    record = _owned_installation(bundle, config)
    in_use = widget.in_use if record is not None and record.flavor == "swift" else _in_use
    with _desktop_use(config) as locked:
        if not locked or in_use(bundle):
            return bundle
        try:
            _rename(bundle, target)
        except OSError:
            return bundle
        _sync_directory(bundle.parent)
        _sync_directory(target.parent)
    return target


def desktop_installed(home: Path | None = None) -> tuple[Path, str] | None:
    """Where the owned desktop app is installed now and its release, or None when it is not installed."""
    if desktop_isolated():
        return None
    home = (home or Path.home()).resolve(strict=True)
    config = home / ".config" / "heinzel"
    try:
        bundle, record = _locate(home, config)
    except DesktopInstallationError:
        return None
    return (bundle, record.release) if record is not None and bundle.is_dir() else None


def desktop_to_update(home: Path | None = None) -> tuple[Path, str | None] | None:
    """The owned app and its release, else a genuine copy hz would replace and its version; None otherwise."""
    if desktop_isolated():
        return None
    if (installed := desktop_installed(home)) is not None:
        return installed
    home = (home or Path.home()).resolve(strict=True)
    for bundle in _bundles(home):
        found = read_bundle(bundle)
        if found is not None and not_genuine(bundle) is None:
            return bundle, found.version
    return None


def desktop_location(home: Path | None = None) -> Path | None:
    """Where the owned desktop app is installed now, or None when it is not installed."""
    installed = desktop_installed(home)
    return None if installed is None else installed[0]


def install_desktop(  # noqa: PLR0913 - keyword-only options of one CLI command
    version: str,
    executable: Path,
    *,
    update_only: bool = False,
    home: Path | None = None,
    reporter: Reporter = SILENT,
    keep_quarantine: bool = False,
    replace: bool = False,
    forget: bool = False,
    notes: list[str] | None = None,
    flavor: DesktopFlavor | None = None,
    closing: Closing | None = None,
) -> DesktopInstallStatus:
    """Install or refresh the verified native app, or defer if the bundle is in use.

    An Electron app of hz is replaced by the native one, like by any newer version, and kept until that one was seen
    to run (`_desktop_previous`). `flavor` can only name the native app. `closing` closes an open app once its
    replacement is downloaded and verified; False defers the install.

    With `forget`, a record whose app is gone is set aside first (without it, LeftoverInstallError says so). With
    `replace`, an app this installer did not install is moved to the Trash first. Both are appended to `notes`.
    Every step logs a start and an outcome event (`desktop.install.*`).
    """
    _check_platform()
    platform_flavor(flavor, "darwin")
    home = (home or Path.home()).resolve(strict=True)
    notes = [] if notes is None else notes
    options = {"version": version, "update_only": update_only, "replace": replace, "forget": forget}
    with step("install", "run", **options) as result, _locked_config(home, reporter) as config:
        if _resume_native_install(home, config) is False:
            result["outcome"] = "installed-pending"
            return "installed-pending"
        state = _install_steps(
            version,
            executable,
            home,
            config,
            notes,
            reporter,
            update_only=update_only,
            replace=replace,
            forget=forget,
            keep_quarantine=keep_quarantine,
            closing=closing,
        )
        result["outcome"] = state
        return state


def _install_steps(  # noqa: PLR0913, PLR0917 - the options of install_desktop, passed through
    version: str,
    executable: Path,
    home: Path,
    config: Path,
    notes: list[str],
    reporter: Reporter,
    *,
    update_only: bool,
    replace: bool,
    forget: bool,
    keep_quarantine: bool,
    closing: Closing | None,
) -> DesktopInstallStatus:
    if os.path.lexists(home / "Applications"):
        _owned_directory(home / "Applications")
    with step("install", "recover") as result, reporter.phase(say.CHECK_RUNNING):
        ready = _recover_before_use(home, config)
        result["outcome"] = "ok" if ready else "deferred"
    if not ready:
        return "deferred"
    moved: list[str] = []
    if not update_only:
        with step("install", "replace", asked=replace) as result:
            moved = _trash_unowned(home, config, genuine=not replace)
            result["moved"] = len(moved)
        notes += moved
        forget = forget or replace or bool(moved)
        with step("install", "forget", forget=forget) as result:
            forgotten = _clear_orphaned_record(home, config, forget=forget)
            result["set_aside"] = len(forgotten)
        notes += forgotten
    with step("install", "locate") as result:
        bundle, existing = _locate(home, config)
        result.update({"path": str(bundle), "installed": existing is not None})
    if update_only:
        if existing is None:
            return "absent"
        previous.seen(bundle, config)
        if existing.flavor == "electron" and previous.refused(config, version):
            msg = f"The app of hz {version} did not start on this Mac."
            raise DesktopInstallationError(msg, say.did_not_start())
        if VERSION.fullmatch(version) and _version_parts(existing.release) > _version_parts(version):
            return "current"
    elif existing is not None:
        with step("install", "migrate", path=str(bundle)) as result:
            bundle = _migrate(bundle, config)
            result["path"] = str(bundle)
    _applications_directory(bundle.parent, home)
    with step("install", "release", path=str(bundle), version=version) as result:
        state = _install_release(
            version,
            executable,
            bundle,
            config,
            existing,
            reporter,
            keep_quarantine=keep_quarantine,
            closing=closing,
        )
        result["outcome"] = state
    if state != "deferred":
        _confirm_installed(bundle, config, reporter)
    return state


def _write_private(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(data)


def _install_release(  # noqa: PLR0913, PLR0917 - the transaction needs each of these
    version: str,
    executable: Path,
    bundle: Path,
    config: Path,
    existing: _Receipt | None,
    reporter: Reporter = SILENT,
    *,
    keep_quarantine: bool,
    guard: Callable[[], None] | None = None,
    committed: Callable[[_Receipt], None] | None = None,
    closing: Closing | None = None,
    repair: bool = False,
) -> DesktopInstallStatus:
    if (
        not VERSION.fullmatch(version)
        or not executable.is_absolute()
        or not executable.is_file()
        or not os.access(executable, os.X_OK)
    ):
        msg = "Desktop installation requires a published release and an absolute, executable hz path."
        raise DesktopInstallationError(msg, say.needs_stable_hz())
    if (
        existing
        and not repair
        and existing.flavor == "swift"
        and existing.release == version
        and existing.executable == str(executable)
    ):
        return "current"
    if (
        existing
        and closing is None
        and widget.in_use(bundle)
        and not (existing.flavor == "swift" and widget.can_stage(bundle))
    ):
        return "deferred"
    if guard is not None:
        guard()
    with _staging(bundle.parent, config) as (staging, files):
        archive = (closing.archive if closing else None) or fetch_archive(
            version, staging, reporter, flavor=DesktopFlavor.NATIVE
        )
        expanded = staging / "expanded"
        expanded.mkdir(mode=0o700)
        with reporter.phase(say.EXTRACT):
            candidate = extract_bundle(archive, expanded)
        with reporter.phase(say.CHECK_BUNDLE):
            _verify_bundle(candidate, version, DesktopFlavor.NATIVE)
            _runs_here(candidate)
        with reporter.phase(say.CHECK_SEAL):
            _prepare_for_gatekeeper(candidate, keep_quarantine=keep_quarantine)
        candidate.rename(staging / BUNDLE_NAME)
        with reporter.phase(say.WRITE_RECEIPT):
            record = _write_record(staging, files, version, executable, native=True)
        if (
            existing and closing is not None and not closing(bundle)
        ):  # as late as possible: all that can fail before did
            return "deferred"
        result = _install_candidate(bundle, config, staging, files, existing, reporter, guard=guard)
        if committed is not None and result in {"updated", "installed", "installed-pending"}:
            committed(record)
        return result


def _write_record(staging: Path, files: Path, version: str, executable: Path, *, native: bool) -> _Receipt:
    """Write the receipt and the binding of the app staged in `staging` into `files`, and sync all of it.

    Raises:
        DesktopInstallationError: If they are larger than such a file may be.
    """
    record = _Receipt.create(staging / BUNDLE_NAME, version, executable, native=native)
    metadata, binding = record.metadata(), record.binding()
    if max(len(metadata), len(binding)) > _MAX_METADATA_BYTES:
        msg = "The desktop installation metadata exceeds the allowed size."
        raise DesktopInstallationError(msg, say.untrusted_record(files / _RECEIPT))
    _write_private(files / _RECEIPT, metadata)
    _write_private(files / _BINDING, binding)
    _sync_tree(staging / BUNDLE_NAME)
    _sync_tree(files)
    return record


def _install_candidate(  # noqa: PLR0913, PLR0917 - staged transaction context
    bundle: Path,
    config: Path,
    staging: Path,
    files: Path,
    existing: _Receipt | None,
    reporter: Reporter,
    *,
    guard: Callable[[], None] | None = None,
) -> DesktopInstallStatus:
    in_use = widget.in_use
    with _desktop_use(config) as locked, reporter.phase(say.install_into(bundle.parent)):
        if not locked:
            return "deferred"
        if guard is not None:
            guard()
        if _owned_installation(bundle, config) != existing:
            raise DesktopInstallationError(_CONFLICT, say.not_matching())
        if existing and in_use(bundle) and not (existing.flavor == "swift" and widget.quiesce(bundle)):
            return "deferred"
        if (existing and in_use(bundle)) or _owned_installation(bundle, config) != existing:
            return "deferred"
        if guard is not None:
            guard()
        require_download(staging / BUNDLE_NAME)  # again: nothing may have changed it since it was checked
        keep = None
        if existing is not None and existing.flavor == "electron":
            keep = partial(previous.set_aside, record=existing, config=config)
        _commit(
            bundle,
            config,
            staging,
            files,
            "install",
            guard=guard,
            replaced=keep,
        )
        if os.path.lexists(config / _JOURNAL):
            return "installed-pending"
    return "updated" if existing else "installed"


def uninstall_desktop(
    *, home: Path | None = None, notes: list[str] | None = None, reporter: Reporter = SILENT
) -> Path | None:
    """Remove an owned, stopped desktop bundle and its binding from whichever Applications folder holds it.

    A record whose app is already gone is set aside instead (noted in `notes`), so uninstall always finishes.

    Returns:
        Where the removed app was, or None when no owned app was installed.

    Raises:
        DesktopInstallationError: If the running bundle must be quit before removal.
    """
    _check_platform()
    home = (home or Path.home()).resolve(strict=True)
    notes = [] if notes is None else notes
    with step("uninstall", "run") as result, _locked_config(home, reporter) as config:
        removed = _uninstall_steps(home, config, notes, reporter)
        result.update({"outcome": "removed" if removed else "absent", "path": str(removed) if removed else None})
        return removed


def _uninstall_steps(home: Path, config: Path, notes: list[str], reporter: Reporter) -> Path | None:
    if os.path.lexists(home / "Applications"):
        _owned_directory(home / "Applications")
    running = "Quit Heinzelmännchen before uninstalling the desktop app."
    if not _recover_before_use(home, config):
        raise DesktopInstallationError(running, say.app_running(home / "Applications", command="uninstall"))
    with step("uninstall", "forget") as result:
        forgotten = _clear_orphaned_record(home, config, forget=True)
        result["set_aside"] = len(forgotten)
    notes += forgotten
    bundle, existing = _locate(home, config)
    if existing is None:
        return None
    applications = bundle.parent
    _applications_directory(applications, home)
    with step("uninstall", "remove", path=str(bundle)), _desktop_use(config) as locked:
        if not locked or _in_use(bundle):
            raise DesktopInstallationError(running, say.app_running(applications, command="uninstall"))
        if _owned_installation(bundle, config) != existing:
            raise DesktopInstallationError(_CONFLICT, say.not_matching())
        with _staging(applications, config) as (staging, files), reporter.phase(say.remove(bundle)):
            _commit(bundle, config, staging, files, "uninstall")
        previous.drop(config)
    return bundle


def doctor_desktop(*, fix: bool = False, home: Path | None = None) -> tuple[SealReport | None, list[str]]:
    """Inspect the receipt-owned bundle; with `fix`, repair it and remove our own quarantine mark.

    Only an owned app that is not running is repaired: a changed one by the published app of its version, never a seal.

    Returns:
        The state after any repair (None when no owned app is installed) and the repairs made.

    Raises:
        DesktopInstallationError: If the app is running, can't be installed again, or its record does not match.
    """
    _check_platform()
    home = (home or Path.home()).resolve(strict=True)
    with _locked_config(home) as config:
        if not _recover_before_use(home, config):
            msg = "Quit Heinzelmännchen before checking the desktop app."
            raise DesktopInstallationError(msg, say.app_running(home / "Applications", command="doctor"))
        bundle, record = _locate(home, config)
        if record is None:
            return None, []
        reason = foreign(bundle) if fix and not _in_use(bundle) else None
        repairs = [install_again(_install_release, bundle, config, record, reason)] if reason else []
        if fix:
            with _desktop_use(config) as locked:
                if not locked or _in_use(bundle):
                    msg = "Quit Heinzelmännchen before repairing the desktop app."
                    raise DesktopInstallationError(msg, say.app_running(bundle.parent, command="doctor --fix"))
                if clear_our_quarantine(bundle):
                    repairs.append("Removed the quarantine mark Heinzel had added.")
                    _sync_tree(bundle)
        return inspect_bundle(bundle), repairs


def _apply_moves(moves: tuple[_Move, ...], *, guarded: bool) -> None:
    for index, move in enumerate(moves):
        if guarded and any(item.status() != (offset < index) for offset, item in enumerate(moves)):
            raise DesktopInstallationError(_CONFLICT, say.not_matching())
        move.apply()
    if not all(move.status() for move in moves):
        raise DesktopInstallationError(_CONFLICT, say.not_matching())


# Shared updater seams retain the historical installer objects and patch points.
InstallationReceipt = _Receipt
check_installation_platform = _check_platform
end_registration = _end_registration
install_candidate = _install_candidate
install_release = _install_release
locate_installation = _locate
locked_installation_config = _locked_config
runs_here = _runs_here
staging_folders = _staging
verify_installed_bundle = _verify_bundle
write_record = _write_record
