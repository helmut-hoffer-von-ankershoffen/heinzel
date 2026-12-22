"""A busy lock names the work that holds it, never a web change that does not exist."""

from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.kernel import MaintenanceLocks
from heinzel.services.core._private_control import private_lock

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("name", "holder"),
    [
        ("daemon/tick.lock", "A job of the background service is running."),
        ("daemon/lifecycle.lock", "The background service is starting a job or being changed."),
        ("ui/lifecycle.lock", "Another web integration change is in progress."),
        ("calendar-reminders/lifecycle.lock", "The calendar reminders are being changed."),
        ("web/auto-update-apply.lock", "An automatic update is being installed."),
        ("update.lock", "Another change of this Heinzel installation is running."),
    ],
)
def test_a_busy_lock_names_its_holder(tmp_path: Path, name: str, holder: str) -> None:
    path = tmp_path.resolve() / "state" / name
    with private_lock(path), pytest.raises(HeinzelError) as refused, private_lock(path):
        pass
    assert str(refused.value) == f"{holder} Try again in a minute."


def test_the_locks_of_an_uninstall_name_the_daemon_job_that_is_in_the_way(tmp_path: Path) -> None:
    state = tmp_path.resolve() / "state"
    paths = [state / "ui/lifecycle.lock", state / "daemon/lifecycle.lock", state / "daemon/tick.lock"]
    with private_lock(paths[2]), pytest.raises(HeinzelError, match="A job of the background service is running"):
        MaintenanceLocks(paths).__enter__()
    with MaintenanceLocks(paths):  # once the job ended, everything taken before the refusal is free again
        pass
