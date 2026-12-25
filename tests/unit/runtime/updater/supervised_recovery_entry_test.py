"""Verify launcher and recovery staging preconditions with an isolated SDK."""

import fcntl
import json
import shlex
import stat
import sys
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError, Progress
from heinzel.kernel import Installation, host_maintenance_lock, private_lock, private_write
from heinzel.modules.system._recovery_boot import NAME
from heinzel.modules.system.lifecycle._recovery_launcher import interpreter
from heinzel.modules.system.lifecycle._service import WebService
from heinzel.modules.system.updater import _adapter_alone, _busy, _recovery_staging
from heinzel.modules.system.updater._schedule_plan import failure_reason

pytestmark = pytest.mark.unit


@pytest.fixture
def installed_launch(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    state, prefix = root / "state", root / "tools" / "heinzel"
    monkeypatch.setenv("HOME", str(root))
    executable = root / "bin" / "hz"
    installed = prefix / "bin" / "hz"
    executable.parent.mkdir()
    installed.parent.mkdir(parents=True)
    installed.write_text("#!/bin/sh\nprintf 'old generation started\\n'\n")
    installed.chmod(0o700)
    executable.symlink_to(installed)
    # A physical executable in the fixture keeps the external interpreter checks independent of the
    # host Python's directory permissions. Forward every argument to the real interpreter.
    python = root / "python"
    base_python = Path(sys._base_executable).resolve(strict=True)
    python.write_text(f'#!/bin/sh\nexec {shlex.quote(str(base_python))} "$@"\n')
    python.chmod(0o700)
    (prefix / "bin" / "python").symlink_to(python)
    (prefix / "uv-receipt.toml").write_text(f"""
[tool]
requirements = [{{ name = "heinzel" }}]
entrypoints = [{{ name = "hz", install-path = "{executable}" }}]
""")
    # The staged fixture delegates to the separately installed test SDK. The actual recovery
    # remains the production worker, and this fixture avoids copying the full test dependency set.
    library = prefix / "lib/python3.15/site-packages"
    packages = library / "heinzel/modules/system/updater"
    packages.mkdir(parents=True)
    for directory in (packages, *packages.parents):
        if directory == library:
            break
        (directory / "__init__.py").touch()
    worker = library / "heinzel/modules/system/_auto_recovery_worker.py"
    command = "import sys; from heinzel.modules.system._auto_recovery_worker import main; sys.exit(main())"
    worker.write_text(
        "import os, sys\n\n"
        "def main():\n"
        f"    os.execv({sys.executable!r}, [{sys.executable!r}, '-I', '-B', '-c', {command!r}, *sys.argv[1:]])\n"
    )
    installation = Installation(Progress(), prefix=prefix, uv="/unused/uv")
    installation.record_startup_state(expected=installation.startup_fingerprint())
    web = WebService(state, root, executable, prefix=prefix, uv=prefix / "bin/uv")
    return web, installation, worker.relative_to(library)


def _launch(web, *, recovery=None):
    generation = "a" * 32
    content = web._launch_content(8123, generation, recovery=recovery)
    private_write(web.launcher, content)
    web.unit.parent.mkdir(parents=True)
    web.unit.write_text(web._content())
    private_write(
        web.marker,
        json.dumps(
            {
                "port": 8123,
                "generation": generation,
                "executable": str(web.executable),
                "prefix": str(web.prefix),
                "uv": str(web.uv),
                "profile": web.profile,
                "unit": str(web.unit),
                "content": web._content(),
                "launcher": content,
            }
        ),
    )
    return ["/bin/sh", str(web.launcher)]


def test_update_holds_first_install_locks_even_without_a_registered_web_service(installed_launch):
    web, installation, _ = installed_launch
    state = web.directory.parent
    assert not web.marker.exists()
    paths = (host_maintenance_lock(installation.prefix), web.directory / "lifecycle.lock")
    with _recovery_staging.supervised_recovery(installation, state / "auto-update", web.recovery_ready):
        for path in paths:
            with path.open("rb+") as contender, pytest.raises(BlockingIOError):
                fcntl.flock(contender, fcntl.LOCK_EX | fcntl.LOCK_NB)


@pytest.mark.parametrize("name", ["host", "web"])
def test_a_lock_that_another_change_holds_for_a_moment_is_waited_for(installed_launch, monkeypatch, name):
    """The Air, 24 Dec: heinzel-sm was refused twice for a lock held for a moment, and tried six hours later."""
    web, installation, _ = installed_launch
    state = web.directory.parent
    path = host_maintenance_lock(installation.prefix) if name == "host" else web.directory / "lifecycle.lock"
    waits = []
    with ExitStack() as other:
        other.enter_context(private_lock(path))

        def sleep(seconds: float) -> None:
            waits.append(seconds)
            if len(waits) == 3:
                other.close()

        monkeypatch.setattr(_adapter_alone.time, "sleep", sleep)
        with _recovery_staging.supervised_recovery(installation, state / "auto-update", web.recovery_ready):
            assert len(waits) == 3


def test_a_lock_that_stays_busy_lets_the_update_try_again_in_minutes(installed_launch, monkeypatch):
    web, installation, _ = installed_launch
    state = web.directory.parent
    monkeypatch.setattr(_adapter_alone, "LOCK_WAIT_SECONDS", 0.0)
    with (
        private_lock(web.directory / "lifecycle.lock"),
        pytest.raises(_busy.InstallationBusyError, match="Another web integration change is in progress"),
        _recovery_staging.supervised_recovery(installation, state / "auto-update", web.recovery_ready),
    ):
        pytest.fail("an update began beside another change")


def test_a_lock_that_is_not_private_is_no_busy_lock(installed_launch):
    web, installation, _ = installed_launch
    state = web.directory.parent
    path = web.directory / "lifecycle.lock"
    for folder in (state, path.parent):
        folder.mkdir(mode=0o700, exist_ok=True)
    path.touch()
    path.chmod(0o666)
    with (
        pytest.raises(HeinzelError, match="not owned and private") as refused,
        _recovery_staging.supervised_recovery(installation, state / "auto-update", web.recovery_ready),
    ):
        pytest.fail("an update began with a lock that others may hold")
    assert not isinstance(refused.value, _busy.InstallationBusyError)


def test_insufficient_recovery_space_refuses_before_arming_any_update(installed_launch, monkeypatch):
    web, installation, _ = installed_launch
    selected = interpreter(web.prefix)
    assert selected is not None
    _launch(web, recovery=selected)
    state = web.directory.parent
    monkeypatch.setattr(_recovery_staging.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    with (
        pytest.raises(HeinzelError, match=r"[1-9]\d* MB are needed and 0 MB are free, so nothing was changed"),
        _recovery_staging.supervised_recovery(installation, state / "auto-update", web.recovery_ready),
    ):
        pytest.fail("an update began without space for verified recovery")
    assert not (state / "auto-update" / "before-update").exists()
    assert not (state / "daemon" / "mutation-pending.json").exists()
    assert not (state / NAME).exists()


def test_registered_launcher_requires_recovery_capability_before_automatic_update(installed_launch):
    web, installation, _ = installed_launch
    _launch(web)
    state = web.directory.parent
    with (
        pytest.raises(HeinzelError, match="Migrate the owned web launcher"),
        _recovery_staging.supervised_recovery(installation, state / "auto-update", None),
    ):
        pytest.fail("a registered launcher admitted an update without a recovery capability")
    assert not (state / "auto-update" / "before-update").exists()
    assert not (state / "daemon" / "mutation-pending.json").exists()


def test_automatic_update_tightens_a_legacy_0755_state_folder_and_stages_recovery(installed_launch):
    # Reproduces the 0.9.58 report: a state folder left at 0755 by older installs refused every automatic update.
    web, installation, _ = installed_launch
    selected = interpreter(web.prefix)
    assert selected is not None
    _launch(web, recovery=selected)
    state = web.directory.parent
    (state / "auto-update").mkdir(mode=0o755)
    for folder in (state, state / "auto-update"):
        folder.chmod(0o755)
    with _recovery_staging.supervised_recovery(installation, state / "auto-update", web.recovery_ready):
        assert (state / NAME / "proof.json").is_file()
        assert stat.S_IMODE(state.lstat().st_mode) == 0o700
    assert not (state / NAME).exists()


def test_a_gate_of_another_change_refuses_as_busy_before_anything_is_staged(installed_launch):
    web, installation, _ = installed_launch
    selected = interpreter(web.prefix)
    assert selected is not None
    _launch(web, recovery=selected)
    state = web.directory.parent
    gate = state / "daemon" / "mutation-pending.json"
    gate.parent.mkdir(parents=True, exist_ok=True)
    gate.write_text("{}")
    with (
        pytest.raises(_busy.InstallationBusyError, match="Another installation change"),
        _recovery_staging.supervised_recovery(installation, state / "auto-update", web.recovery_ready),
    ):
        pytest.fail("an update began beside another installation change")
    assert gate.read_text() == "{}"  # the other change's record is never touched
    assert not (state / "auto-update" / "before-update").exists()
    assert not (state / NAME).exists()
    assert issubclass(_busy.InstallationBusyError, HeinzelError)  # every caller that handled the refusal still does


@pytest.mark.parametrize("change", ["changed", "unrecorded"])
def test_an_unverified_tool_names_the_one_repair_before_anything_is_staged(installed_launch, change):
    """The Pro's report: a tool that differs from its record refused every automatic update with a generic line."""
    web, installation, _ = installed_launch
    selected = interpreter(web.prefix)
    assert selected is not None
    _launch(web, recovery=selected)
    state = web.directory.parent
    if change == "changed":
        (web.prefix / "uv-receipt.toml").write_text((web.prefix / "uv-receipt.toml").read_text() + "# by hand\n")
    else:
        (web.prefix / ".heinzel-startup-state").unlink()
    with (
        pytest.raises(HeinzelError, match=r"can't confirm the installed tool.*`hz system doctor fix`") as refused,
        _recovery_staging.supervised_recovery(installation, state / "auto-update", web.recovery_ready),
    ):
        pytest.fail("an unverified tool admitted an automatic update")
    assert failure_reason(str(refused.value)) == str(refused.value)  # the pane shows it whole, command included
    assert not (state / NAME).exists()
    assert not (state / "auto-update" / "before-update").exists()


@pytest.mark.parametrize("folders", [0, 2])
def test_a_tool_without_exactly_one_library_folder_is_never_staged(installed_launch, folders):
    """Two `site-packages` folders would stage whichever the glob returns first; none has nothing to stage."""
    web, installation, _ = installed_launch
    selected = interpreter(web.prefix)
    assert selected is not None
    _launch(web, recovery=selected)
    state = web.directory.parent
    library = web.prefix / "lib/python3.15/site-packages"
    if folders == 0:
        library.rename(web.prefix / "lib/python3.15/aside")
    else:
        (web.prefix / "lib/python3.99/site-packages").mkdir(parents=True)
    with (
        pytest.raises(HeinzelError, match=f"has {folders} Python library folders"),
        _recovery_staging.supervised_recovery(installation, state / "auto-update", web.recovery_ready),
    ):
        pytest.fail("a tool without exactly one library folder admitted an automatic update")
    assert not (state / NAME).exists()
    assert not (state / NAME).with_suffix(".partial").exists()
    assert not (state / "auto-update" / "before-update").exists()
