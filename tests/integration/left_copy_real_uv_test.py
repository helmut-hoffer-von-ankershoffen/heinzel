"""A person installs hz again before anybody looked at the copy a dead update left (ADR 0116): real uv, offline.

An update from 1.0.0 to 2.0.0 died after uv. The person installed 3.0.0 with `uv tool install`, as hz says after a
crash, and then the background service started: 1.0.0 was back, without a word. The service's own repair runs here, on
its real marker; the wheels are stand-ins that start as hz does.
"""

import hashlib
import json
import logging
import os
import pathlib
import subprocess
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.kernel import Installation, Settings
from heinzel.modules.system._repair import finish_left
from heinzel.modules.system.daemon._abandoned_mutation import host_boot, mutation_record
from heinzel.modules.system.daemon._models import DaemonSettings
from heinzel.modules.system.daemon._service import DaemonService
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._announced import ToolSnapshot, environment_versions
from heinzel.modules.system.updater._busy import InstallationBusyError
from heinzel.modules.system.updater._left_copy import LONGEST
from heinzel.modules.system.updater._update import UpdateService
from heinzel.services.install import _trusted_profile
from heinzel.services.install._startup_adoption import AdoptionDeferredError
from heinzel.testing import scaled
from tests.integration.auto_update_real_uv_test import (  # noqa: F401 - fixtures
    needs_uv,
    original_python,
    release,
    uv_tool,
)

pytestmark = [pytest.mark.integration, pytest.mark.timeout(120)]

STARTS = {f"heinzel/heads/{name}.py": "" for name in ("__init__", "cli", "web")}
"""What an hz loads when it starts: the start check loads the same."""


class Dead:
    """The tool folder, the copy and the marker an update to 2.0.0 left, and what looks at them."""

    def __init__(self, tool: Installation, root, kernel) -> None:
        self.tool, self.root = tool, root
        self.state, self.data = root / "state", root / "data"
        for folder in (self.state, self.data):
            folder.mkdir(mode=0o700, exist_ok=True)
        ToolSnapshot.take(tool.prefix, self.state / "auto-update", content=tool.content_fingerprint(), expected="2.0.0")
        self.install("heinzel==2.0.0")  # uv's part of it; then the process died
        gone = subprocess.Popen(["/usr/bin/true"])
        gone.wait(timeout=scaled(10))
        self.daemon = DaemonService(
            kernel,
            Settings(state_dir=self.state, data_dir=self.data),
            DaemonSettings(unit_dir=root / "units"),
            quiescence_installation=tool,
            continuity_fingerprint=tool.startup_fingerprint,
        )
        self.daemon._write_state("mutation-pending.json", mutation_record("a" * 64, gone.pid, host_boot()[0]))
        self.working = False
        self.updates = UpdateService(
            tool,
            None,
            lifecycle=SimpleNamespace(working=lambda: self.working),  # type: ignore[arg-type] - all it is asked here
            state=FileInstallationState(self.state),
            data=self.data,
        )

    def install(self, *arguments: str) -> None:
        done = self.tool._runner(["uv", "tool", "install", *arguments, "--with", "heinzel-clock"])
        assert done.returncode == 0, done.stderr

    def publish(self, version: str) -> None:
        """The standard app's verified profile and wheel of hz `version` are at hand."""
        [wheel] = (self.root / "wheels").glob(f"heinzel-{version}-*.whl")
        digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
        kept = self.data / "app-artifacts" / digest
        kept.mkdir(parents=True)
        (kept / wheel.name).write_bytes(wheel.read_bytes())
        artifact = {
            "name": "heinzel",
            "version": version,
            "filename": wheel.name,
            "sha256": digest,
            "url": f"https://example.invalid/{wheel.name}",
        }
        profile = {"format": 2, "core_version": version, "sdk": 1, "artifacts": [artifact]}
        (self.data / "standard-app.json").write_text(json.dumps(profile))

    def service_starts(self) -> bool | None:
        """What the background service does first: finish a change that ended half way."""

        def resolve(kind):
            if kind in {Installation, DaemonService}:
                return self.tool if kind is Installation else self.daemon
            msg = "no web service here"
            raise HeinzelError(msg)

        settings = SimpleNamespace(state_dir=self.state, data_dir=self.data)
        kernel = SimpleNamespace(resolve=resolve, settings=settings)
        return finish_left(kernel, lambda: self.updates.recover_announced(self.state / "auto-update"))

    def hz(self) -> str:
        """What the installed `hz` command says, as a person runs it."""
        command = [self.root / "bin/hz"]
        done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=scaled(60))
        return done.stdout.strip() or done.stderr

    def left(self) -> list[str]:
        names = [*self.state.glob("auto-update/*"), *self.state.glob("daemon/mutation-pending.json")]
        return sorted(path.name for path in names)


@pytest.fixture
def dead(tmp_path, monkeypatch, original_python, make_kernel):  # noqa: F811 - the imported fixture
    root = tmp_path.resolve()
    wheels = root / "wheels"
    wheels.mkdir()
    release(wheels, "1.0.0", STARTS)
    command = ["uv", "tool", "install", "--python", original_python, "heinzel", "--with", "heinzel-clock"]
    tool = uv_tool(root, monkeypatch, wheels, command)
    release(wheels, "2.0.0", STARTS)
    case = Dead(tool, root, make_kernel())
    release(wheels, "3.0.0", STARTS)
    monkeypatch.setattr(_trusted_profile, "build_opener", lambda *_handlers: pytest.fail("the network was asked"))
    return case


def told(caplog, event: str) -> list[dict[str, str]]:
    """The facts of every line of `event` in the log."""
    found = [record for record in caplog.records if record.getMessage() == event]
    return [{name: getattr(record, name, None) for name in ("installed", "expected", "copy")} for record in found]


@pytest.mark.parametrize("command", ["--force", "--reinstall"])  # uv takes hz's own record away with the first
def test_an_hz_that_a_person_installed_since_stays_and_the_copy_goes(dead, caplog, command):
    dead.publish("3.0.0")
    dead.install(command, "heinzel==3.0.0")
    assert (dead.tool.prefix / ".heinzel-startup-state").exists() == (command == "--reinstall")
    with caplog.at_level(logging.INFO):
        assert dead.service_starts() is True
    assert dead.hz() == "heinzel 3.0.0"
    assert dead.tool.startup_state_matches()
    assert dead.left() == []
    assert told(caplog, "update.copy.dropped") == [{"installed": "3.0.0", "expected": "2.0.0", "copy": "1.0.0"}]
    assert dead.service_starts() is None  # nothing is left to do


def test_the_new_version_stays_too_once_it_is_proven(dead):
    dead.publish("2.0.0")
    assert dead.service_starts() is True
    assert dead.hz() == "heinzel 2.0.0"
    assert dead.left() == []


@pytest.mark.parametrize("broken", ["changed", "does not start", "gone"])
def test_over_an_hz_that_can_not_be_proven_the_copy_goes_back(dead, caplog, broken):
    dead.publish("3.0.0")
    dead.install("--force", "heinzel==3.0.0")
    [package] = dead.tool.prefix.glob("lib/python*/site-packages/heinzel")
    if broken == "changed":
        (package / "__init__.py").write_text('def main():\n    print("heinzel 3.0.0")\n')
    elif broken == "does not start":
        (package / "heads/web.py").unlink()
    else:
        pathlib.Path(package.parents[2]).rename(dead.root / "elsewhere")
    with caplog.at_level(logging.INFO):
        assert dead.service_starts() is True
    assert dead.hz() == "heinzel 1.0.0"
    assert dead.tool.startup_state_matches()
    assert dead.left() == []
    assert len(told(caplog, "update.copy.put_back")) == 1


def test_while_nobody_can_be_asked_a_persons_hz_waits_and_the_updates_own_goes(dead, monkeypatch):
    def offline(*_arguments):
        msg = "the release server can't be reached"
        raise AdoptionDeferredError(msg)

    monkeypatch.setattr(_trusted_profile, "_fetch", offline)
    dead.install("--force", "heinzel==3.0.0")
    for _ in range(2):
        with pytest.raises(InstallationBusyError, match=r"copy of hz 1\.0\.0.*installed hz 3\.0\.0.*can't be reached"):
            dead.service_starts()
    assert dead.hz() == "heinzel 3.0.0"
    assert dead.left() == [".rollback", "before-update", "mutation-pending.json"]
    dead.install("--force", "heinzel==2.0.0")  # the update's own version: it comes again by itself
    assert dead.service_starts() is True
    assert dead.hz() == "heinzel 1.0.0"


def test_while_uv_of_the_dead_update_works_on_nobody_touches_the_copy(dead):
    """The same command again threw the copy away and said "Nothing was changed"; then uv put its hz in without one."""
    dead.publish("2.0.0")
    dead.working = True
    for ask in (dead.updates.recover_change, dead.service_starts):
        with pytest.raises(InstallationBusyError, match="uv is not done yet, so nothing was changed"):
            ask()
    assert dead.left() == [".rollback", "before-update", "mutation-pending.json"]
    dead.working = False
    assert dead.service_starts() is True
    assert dead.left() == []


def test_after_a_day_without_an_answer_the_jobs_go_before(dead, monkeypatch):
    def offline(*_arguments):
        msg = "the release server can't be reached"
        raise AdoptionDeferredError(msg)

    monkeypatch.setattr(_trusted_profile, "_fetch", offline)
    dead.install("--force", "heinzel==3.0.0")
    past = (datetime.now(UTC) - LONGEST - timedelta(minutes=1)).timestamp()
    os.utime(dead.state / "auto-update/before-update", (past, past))
    assert dead.service_starts() is True
    assert environment_versions(dead.tool.prefix)["heinzel"] == "1.0.0"
