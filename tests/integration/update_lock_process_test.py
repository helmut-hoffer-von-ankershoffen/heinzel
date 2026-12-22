"""The update lock against another real process holding it: each test starts Python children (bead 6dfk6).

Every child imports the updater before it takes the lock, about 0.4 s each on an idle Mac mini; two of them in one test
left the unit level's 5 seconds at load 30, so these run at the integration level.
"""

import os
import select
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest

from heinzel import HeinzelError
from heinzel.modules.system.updater import _update_core
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._busy import InstallationBusyError
from heinzel.modules.system.updater._update import UpdateService
from heinzel.testing import scaled
from tests.unit.runtime.updater.system_update_all_test import AT_VERSION, _Told, tool
from tests.unit.runtime.updater.system_update_test import (
    FakeReleases,
    FakeUv,
    isolated_python,  # noqa: F401 - the autouse fixture that isolates the fake interpreter
)

pytestmark = [pytest.mark.integration, pytest.mark.real_system]

_HOLD_UPDATE = """\
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._update import UpdateService

def hold(*args, **kwargs):
    os.write(1, b"R")
    sys.stdin.buffer.read(1)

state = FileInstallationState(Path(sys.argv[1]))
mode = sys.argv[2]
service = UpdateService(None, None, state=state)
if mode == "manual":
    service._update_with_steps = hold
    service.update(current="0.2.0")
elif mode == "automatic":
    service._apply_announced = lambda *_a, **_k: hold() or SimpleNamespace(updated=False)
    service.apply_announced(object(), trial=lambda version: True)
else:
    with state.lock("update"):
        hold()
"""


@contextmanager
def _held_update(folder, mode):
    with subprocess.Popen(
        [sys.executable, "-c", _HOLD_UPDATE, str(folder), mode], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as child:
        try:
            assert child.stdout is not None
            assert child.stdin is not None
            assert select.select([child.stdout], [], [], scaled(3))[0], "child never acquired the update lock"
            assert os.read(child.stdout.fileno(), 1) == b"R"
            yield child
            if child.poll() is None:
                child.stdin.close()
                assert child.wait(timeout=scaled(2)) == 0
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=scaled(2))


@pytest.mark.parametrize("kind", ["manual", "automatic"])
def test_an_update_names_the_process_holding_the_lock_and_times_out(tmp_path, monkeypatch, kind):
    monkeypatch.setattr(_update_core, "UPDATE_LOCK_NOTICE", 0.05)
    monkeypatch.setattr(_update_core, "UPDATE_LOCK_SECONDS", 0.3)
    uv = FakeUv("0.2.0")
    told = _Told()
    state = FileInstallationState(tmp_path / "s")
    service = UpdateService(
        tool(tmp_path, AT_VERSION, uv),
        FakeReleases("0.4.0"),
        progress=told,
        state=state,
    )
    with _held_update(state.folder, kind) as child:
        description = f"{kind} update (PID {child.pid})"
        with pytest.raises(HeinzelError, match="couldn't start within") as exc:
            service.update(current="0.2.0")
        assert str(exc.value).endswith(
            f"The lock was held by the {description}. Wait for it to finish, then try again."
        )
        assert told.tasks == [f"Waiting for the {description}…"]
        assert child.poll() is None
    assert uv.commands == []  # nothing was installed
    assert state.update_owner() is None


def test_a_record_left_by_a_crashed_update_is_ignored_when_an_older_update_holds_the_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(_update_core, "UPDATE_LOCK_NOTICE", 0.05)
    monkeypatch.setattr(_update_core, "UPDATE_LOCK_SECONDS", 0.15)
    uv = FakeUv("0.2.0")
    told = _Told()
    state = FileInstallationState(tmp_path / "s")
    service = UpdateService(tool(tmp_path, AT_VERSION, uv), FakeReleases("0.4.0"), progress=told, state=state)
    with _held_update(state.folder, "automatic") as child:
        child.kill()
        assert child.wait(timeout=scaled(2)) < 0
    with _held_update(state.folder, "legacy"), pytest.raises(HeinzelError, match="another update was running") as exc:
        service.update(current="0.2.0")
    assert "PID" not in str(exc.value)
    assert isinstance(exc.value, InstallationBusyError)  # an automatic update tries again in minutes (ADR 0116)
    assert told.tasks == ["Waiting for another update…"]
    assert uv.commands == []


def test_an_update_acquires_the_lock_when_the_reported_holder_exits(tmp_path, monkeypatch):
    monkeypatch.setattr(_update_core, "UPDATE_LOCK_NOTICE", 0.05)
    uv = FakeUv("0.2.0")
    target = tool(tmp_path, AT_VERSION, uv)
    state = FileInstallationState(tmp_path / "state")
    told = _Told()
    service = UpdateService(target, FakeReleases("0.4.0"), progress=told, state=state)

    def update(*_args, **_kwargs):
        assert state.update_owner() == f"manual update (PID {os.getpid()})"

    monkeypatch.setattr(service, "_update_with_steps", update)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with _held_update(state.folder, "automatic") as child:
            result = executor.submit(service.update, current="0.2.0")
            assert told.started.wait(scaled(2))
            assert told.tasks == [f"Waiting for the automatic update (PID {child.pid})…"]
            assert not result.done()
        result.result(timeout=scaled(2))
    assert state.update_owner() is None
