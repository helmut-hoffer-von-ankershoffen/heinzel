"""The named steps of removing the owned web login service, shown as they run like the steps of its install."""

from collections.abc import Callable
from pathlib import Path

from heinzel import HeinzelError
from heinzel._phases import Phases
from heinzel.kernel import Progress

STOP_STEP = "Stopping the owned service"
REMOVE_STEP = "Removing the owned service definition"


def remove_owned_integration(
    progress: Progress | None, stop: Callable[[], None], files: tuple[Path, ...], reload_failed: Callable[[], bool]
) -> None:
    """Stop the owned service, then remove its files, telling `progress` each step.

    A failed stop leaves every file in place.

    Raises:
        HeinzelError: If the manager cannot reload its definitions after the removal.
    """
    phases = Phases(progress or Progress(), [("unload", STOP_STEP), ("remove", REMOVE_STEP)], operation="ui.uninstall")
    with phases.step("unload", STOP_STEP):
        stop()
    with phases.step("remove", REMOVE_STEP):
        for path in files:
            path.unlink()
        if reload_failed():
            msg = "Web integration was removed but systemd reload failed; inspect your user manager."
            raise HeinzelError(msg)
