"""The locks an automatic update needs, waited for a moment when another change of the installation has one."""

__lazy_modules__ = ["heinzel.modules.system.updater._busy"]

import time
from collections.abc import Generator
from contextlib import ExitStack, contextmanager
from pathlib import Path

from heinzel import HeinzelError
from heinzel.kernel import Installation, MaintenanceLocks, host_maintenance_lock
from heinzel.modules.system.updater._busy import InstallationBusyError

LOCK_WAIT_SECONDS = 20.0
"""How long an automatic update waits for another change to let go of a lock before it leaves and tries again later."""
LOCK_POLL_SECONDS = 0.25


@contextmanager
def alone(installation: Installation, state: Path) -> Generator[None]:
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
