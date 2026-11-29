"""Mounted footer: installing and removing the daemon from the app, on a fake launchd that never touches the host's.

The service is the real `DaemonService` with every effect replaced: a recording runner stands in for `launchctl` and
`uv`, the unit directory is temporary and the desktop session is a parameter. Nothing registers a login service here.
"""

import json
import os
import sys
import time
from pathlib import Path

import pytest

from heinzel import Settings
from heinzel.modules.system.daemon import DaemonService, DaemonSettings
from heinzel.modules.system.daemon._units import LABEL
from heinzel.testing import scaled
from tests.e2e._browser_result import check_browser, require_browser, wait_browser
from tests.e2e._mounted import MountedServer
from tests.e2e._person import known_person
from tests.e2e.docs_test import GuardedCommand
from tests.e2e.durable_five_minute_journey_test import BROWSER_CACHE, web_build
from tests.fixtures.daemon_manager import RecordedManager, record_tool

pytestmark = [pytest.mark.e2e, pytest.mark.real_system]
ROOT = Path(__file__).resolve().parents[2]


class FakeLaunchd(RecordedManager):
    """`launchctl` and `uv` as one recording runner; `bootstrap` waits for the browser to release it."""

    def __init__(self, bin_dir: Path, release: Path) -> None:
        super().__init__(bin_dir)
        self.release = release

    @property
    def mutations(self) -> list[str]:
        """Mutations only; ownership inspection also queries the manager's identity and registration."""
        return [command.split()[0] for command in super().verbs()]

    def __call__(self, command):
        if command[1:2] == ["bootstrap"]:
            deadline = time.monotonic() + 60
            while not self.release.exists() and time.monotonic() < deadline:
                time.sleep(scaled(0.05))
        return super().__call__(command)


def _fake_service(make_kernel, tmp_path, session):
    """The kernel, the service on the fake launchd, the gate that holds `bootstrap` and the temporary unit directory."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "hz").touch()
    release = tmp_path / "release"
    launchd = FakeLaunchd(bin_dir, release)
    installation = record_tool(tmp_path / "tools/heinzel", bin_dir)
    settings = Settings(
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        state_dir=tmp_path / "state",
        log_dir=tmp_path / "logs",
    )
    kernel = make_kernel(builtins=True, settings_=settings)
    units = tmp_path / "units"
    service = DaemonService(
        kernel,
        settings,
        DaemonSettings(unit_dir=units),
        runner=launchd,
        platform="darwin",
        uid=lambda: 501,
        which=lambda name: f"/bin/{name}",
        notifier_installed=lambda: True,
        desktop_session=lambda: session,
        install_notifier=lambda: None,
        birth_fence=lambda: None,
        process_birth=lambda: None,
        quiescence_installation=installation,
        quiescence_probe=launchd.probe,
    )
    launchd.attach(service)
    kernel.bind(DaemonService, service)
    return kernel, launchd, release, units


@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
@pytest.mark.parametrize("session", ["Aqua", "Background"])
def test_mounted_footer_installs_and_removes_the_daemon(make_kernel, tmp_path, monkeypatch, engine, session):
    web_build.ensure_built()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSER_CACHE))
    known_person(monkeypatch)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg-cache"))
    (tmp_path / "home").mkdir()
    kernel, launchd, release, units = _fake_service(make_kernel, tmp_path, session)

    with MountedServer(kernel, monkeypatch) as server:
        token = server.token
        command = [
            sys.executable,
            str(ROOT / "scripts/web_build.py"),
            "exec",
            "node",
            "e2e/daemon-install.mjs",
            server.url,
            engine,
            str(tmp_path),
            session,
        ]
        guarded = GuardedCommand(command, cwd=ROOT, env=os.environ.copy())
        try:
            returncode = require_browser(wait_browser(guarded, 240))
        finally:
            release.touch()  # never leave the fake launchd holding `bootstrap`
            guarded.stop()
        stdout, stderr = guarded.capture.text("stdout"), guarded.capture.text("stderr")
        check_browser(returncode, (stderr + "\n" + stdout).replace(token, "<redacted-session>"))
        result = json.loads(stdout.strip().splitlines()[-1])
        assert result["session"] == session
        if session == "Aqua":
            assert launchd.mutations.count("bootstrap") == 1  # one click, one install, whatever the double click did
            assert not (units / f"{LABEL}.plist").exists()  # and the uninstall at the end removed it again
        else:
            assert launchd.mutations == []  # read-only ownership inspection is allowed; the session changed nothing
            assert not units.exists()
