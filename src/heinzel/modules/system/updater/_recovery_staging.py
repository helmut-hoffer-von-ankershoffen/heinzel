"""Stage and use a sealed recovery runtime for a supervised automatic update."""

__lazy_modules__ = [
    "heinzel.modules.system._recovery_boot",
    "heinzel.modules.system.updater._announced",
    "heinzel.modules.system.updater._busy",
    "heinzel.modules.system.updater._room",
]

import json
import os
import shutil
import stat
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path

from heinzel import HeinzelError
from heinzel.kernel import (
    Installation,
    MaintenanceLocks,
    host_maintenance_lock,
    installation_mutation_paths,
)
from heinzel.kernel._private_control import private_directory, private_write
from heinzel.kernel.install._installation_continuity import tool_python
from heinzel.modules.system._recovery_boot import NAME, file_digest, owned_path, path_absent, seal_tree
from heinzel.modules.system.updater._announced import KEPT, sync_directory, sync_tree
from heinzel.modules.system.updater._busy import InstallationBusyError
from heinzel.modules.system.updater._room import OtherDiskError, room_for
from heinzel.services.install._bytecode import CACHE, is_bytecode, without_bytecode

LOCK_WAIT_SECONDS = 20.0
"""How long an automatic update waits for another change to let go of a lock before it leaves and tries again later."""
LOCK_POLL_SECONDS = 0.25


def _requires_recovery(state: Path, launcher_ready: Callable[[Path], bool] | None) -> bool:
    directory = state / "ui"
    marker, launcher = directory / "service.json", directory / "launch.sh"
    if path_absent(marker) and path_absent(launcher):
        return False
    try:
        if launcher_ready is not None and launcher_ready(state):
            return True
    except (OSError, ValueError, HeinzelError):
        pass
    msg = "Migrate the owned web launcher with `hz ui install` before automatic updates can apply."
    raise HeinzelError(msg)


def _size(source: Path) -> int:
    total = 0
    for path in _sources(source):
        info = path.lstat()
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            msg = "The installed runtime contains links or special files and cannot be staged for automatic recovery."
            raise HeinzelError(msg)
        if stat.S_ISREG(info.st_mode):
            total += info.st_size
    return total


def _sources(folder: Path) -> Iterator[Path]:
    """Everything in `folder` but compiled code, which other processes write and replace meanwhile.

    Yields:
        Each folder and file.
    """
    for directory, folders, files in os.walk(folder):
        folders[:] = [name for name in folders if name != CACHE]
        yield from (Path(directory, name) for name in (*folders, *files) if not is_bytecode(directory, name))


def _prepare(installation: Installation, state: Path) -> None:
    prefix = installation.prefix
    selected = list(prefix.glob("lib/python*/site-packages"))
    if len(selected) != 1:
        msg = f"The running tool has {len(selected)} Python library folders, so automatic recovery can't stage it."
        raise HeinzelError(msg)
    if not installation.startup_state_matches():
        msg = (
            "hz can't confirm the installed tool is the one it last verified, so an automatic update can't stage its "
            "recovery. Run `hz system doctor fix`: it names the repair; automatic updates resume after it."
        )
        raise HeinzelError(msg)
    source = selected[0]
    owned_path(source)
    if state.stat().st_dev != prefix.stat().st_dev:
        raise OtherDiskError
    # Recovery needs another copy of the importable runtime in addition to the ordinary rollback snapshot.
    room_for(prefix, KEPT, beside=_size(source))
    generation, content = installation.startup_and_content_fingerprints()
    executable, _, _ = tool_python(prefix)
    executable_digest = file_digest(Path(executable))
    if Path(executable).is_relative_to(prefix):
        msg = "Automatic recovery needs a Python interpreter outside the mutable tool."
        raise HeinzelError(msg)
    destination = state / NAME
    private_directory(state)
    staged = destination.with_suffix(".partial")
    staged.mkdir(mode=0o700)
    library = staged / "site"
    shutil.copytree(source, library, symlinks=True, ignore=without_bytecode)
    library.chmod(0o700)
    _, seal = seal_tree(library)
    if installation.startup_fingerprint() != generation or not installation.startup_state_matches():
        msg = "The running tool changed while staging automatic recovery."
        raise HeinzelError(msg)
    private_write(staged / "proof.json", json.dumps([executable, executable_digest, seal, content]))
    sync_tree(staged)
    staged.rename(destination)
    sync_directory(state)


def _adopt_proven(installation: Installation, state: Path, data: Path) -> None:
    """Record a proven tool again (ADR 0108); a refusal changes nothing and `_prepare` then refuses as before.

    A process of an older release that finishes its update on these files holds modules without the proof: it
    adopts nothing, and the next process does.
    """
    try:
        from heinzel.modules.system._startup_adoption import adopt  # noqa: PLC0415 - see above: may not load
    except ImportError:
        return
    adopt(installation, state, data)


def retire_staged_recovery(state: Path) -> None:
    published = state / NAME
    for staged in (published, published.with_suffix(".partial")):
        if not path_absent(staged):
            owned_path(staged, private=True)
            shutil.rmtree(staged)
            sync_directory(state)


@contextmanager
def _alone(installation: Installation, state: Path) -> Generator[None]:
    """Hold the locks an automatic update needs; another change usually has them for a moment only.

    Raises:
        InstallationBusyError: If it still has one after `LOCK_WAIT_SECONDS`: nothing was changed, and the update tries
            again in minutes. As a plain refusal it counted as a failure and waited six hours (bead muhbd).
        HeinzelError: If a lock is foreign or not private.
    """
    locks = MaintenanceLocks((host_maintenance_lock(installation.prefix), state / "ui/lifecycle.lock"))
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(locks)
                break
            except HeinzelError as exc:
                if not isinstance(exc.__cause__, BlockingIOError):
                    raise
                if time.monotonic() >= deadline:
                    raise InstallationBusyError(str(exc)) from exc
            time.sleep(LOCK_POLL_SECONDS)
        yield


@contextmanager
def supervised_recovery(
    installation: Installation,
    folder: Path,
    launcher_ready: Callable[[Path], bool] | None,
    *,
    data: Path | None = None,
) -> Generator[None]:
    """Prepare a durable worker before the first mutation marker, then retire it once all fences are absent.

    A tool that differs from its verified record is first recorded again if it is proven (`_startup_adoption`,
    ADR 0108); `data` is the data folder that proof reads the installed profile and plugin history from, the state
    folder when None. A tool that is not proven is refused as before.
    """
    if folder.name != "auto-update":
        yield
        return
    installation = installation.for_interrupted_update()
    state = folder.parent.resolve()
    with _alone(installation, state):
        if not _requires_recovery(state, launcher_ready):
            yield
            return
        _require_clear(installation, state)
        retire_staged_recovery(state)
        if not installation.startup_state_matches():
            # Only here: under the update's locks, with every gate absent, before anything is staged or changed.
            _adopt_proven(installation, state, data or state)
        try:
            _prepare(installation, state)
            yield
        finally:
            if all(path_absent(path) for path in installation_mutation_paths(installation.prefix, state)):
                daemon = state / "daemon"
                if not path_absent(daemon):
                    sync_directory(daemon)
                retire_staged_recovery(state)


def _require_clear(installation: Installation, state: Path) -> None:
    if any(not path_absent(path) for path in installation_mutation_paths(installation.prefix, state)):
        msg = "Another installation change requires recovery before an automatic update."
        raise InstallationBusyError(msg)
