"""One isolated profile with real uv and real files over a launchd double: install, update, uninstall, recover.

The double answers a bootout at once and lists the job for a few more looks, as launchd does while the daemon drains.
"""

import hashlib
import json
import os
import shutil
import subprocess
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import Kernel, Settings
from heinzel.heads import _tool_install as tool
from heinzel.heads import install
from heinzel.kernel.install._tool_uninstall import owned_file
from heinzel.modules.system import _uninstall as system_uninstall
from heinzel.modules.system.daemon import _installation_lifecycle
from heinzel.modules.system.daemon._models import DaemonSettings
from heinzel.modules.system.daemon._service import DaemonService
from heinzel.modules.system.daemon._units import LABEL
from heinzel.modules.system.lifecycle._service import WebService
from heinzel.testing import scaled
from tests.e2e.offline_uninstall_test import RECOVERY_FIXTURE
from tests.fixtures.daemon_manager import RecordedManager

BOOT = "11111111-1111-4111-8111-111111111111"
FENCE = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}


class Launchd(RecordedManager):
    """One user session: only the daemon's label exists, and it stays listed for three looks after its bootout."""

    looks = 0

    def __call__(self, command):
        verb = command[1]
        if verb in {"print", "bootout"} and not command[-1].endswith(LABEL):
            return subprocess.CompletedProcess(command, 113, "", "Could not find service")
        if verb == "bootout":
            self.commands.append(list(command))
            self.looks = 3
            return subprocess.CompletedProcess(command, 0, "", "")
        if verb == "print" and self.looks:
            self.looks -= 1
            if not self.looks:
                self.registered = False
        if verb == "list":
            listed = f"-\t0\t{LABEL}\n" if self.registered else ""
            return subprocess.CompletedProcess(command, 0, f"PID\tStatus\tLabel\n{listed}", "")
        return super().__call__(command)


def _daemon(settings, root, launchd, selected):
    """The daemon service of one selected tool, over the double's session."""
    service = DaemonService(
        Kernel(settings),
        settings,
        DaemonSettings(unit_dir=root / "home/Library/LaunchAgents", mode="resident"),
        platform="darwin",
        runner=launchd,
        uid=os.getuid,
        which=lambda name: f"/bin/{name}",
        desktop_session=lambda: "Aqua",
        birth_fence=lambda: FENCE,
        process_birth=lambda: FENCE | {"ticks": 101},
        host_boot_evidence=lambda: (BOOT, 1),
        quiescence_probe=launchd.probe,
        continuity_fingerprint=selected.startup_fingerprint,
        quiescence_installation=selected,
    )
    service._boot_identity = lambda: BOOT
    service._service_manager_pid = os.getpid
    launchd.service = service
    return service


def _stage(uv, _prefix, directory):
    """The stand-in core carries no uv of its own; the removal runs the real one from its private copy."""
    directory.mkdir(parents=True, mode=0o700)
    copy = directory / "uv"
    shutil.copy(Path(uv).resolve(), copy)
    copy.chmod(0o500)
    captured = owned_file(copy, limit=512 * 1024 * 1024)
    return system_uninstall.VerifiedUV(copy, hashlib.sha256(captured.content).hexdigest(), captured.identity)


def _as_from_pypi(run, receipt, index):
    """uv records the test's local index as options; an install from PyPI records none."""

    def quiet(command, *args, **kwargs):
        result = run(command, *args, **kwargs)
        if list(command[1:3]) == ["tool", "install"] and receipt.exists():
            text = receipt.read_text()
            for line in ("[tool.options]\n", "no-index = true\n", f'find-links = ["{index.as_uri()}"]\n'):
                text = text.replace(line, "")
            receipt.write_text(text.rstrip("\n") + "\n")
        return result

    return quiet


@pytest.fixture
def mac(tmp_path, monkeypatch):
    from tests.integration.standard_reinstall_keeps_newer_real_uv_test import PROFILE, _profile

    root = tmp_path.resolve()
    uv = shutil.which("uv")
    assert uv
    pythons = subprocess.run(
        [uv, "python", "dir"], capture_output=True, text=True, check=True, timeout=scaled(30)
    ).stdout.strip()
    index = root / "index"
    index.mkdir()
    folders = {name: root / "profile" / name.lower() for name in ("CONFIG_HOME", "STATE_DIR", "DATA_DIR", "LOG_DIR")}
    for name in [name for name in os.environ if name.startswith("HZ_")]:
        monkeypatch.delenv(name)
    for name, value in {
        "HOME": root / "home",
        "UV_TOOL_DIR": root / "tools",
        "UV_TOOL_BIN_DIR": root / "bin",
        "UV_CACHE_DIR": root / "cache",
        "UV_PYTHON_INSTALL_DIR": pythons,
        "UV_NO_CONFIG": "1",
        "UV_OFFLINE": "1",  # PyPI has no part in this: uv knows no variable for `--no-index`
        "UV_FIND_LINKS": index,
        **{f"HZ_{name}": path for name, path in folders.items()},
    }.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.delenv("UV_PYTHON", raising=False)
    (root / "home").mkdir(mode=0o700)
    settings = Settings(data_dir=folders["DATA_DIR"], state_dir=folders["STATE_DIR"], log_dir=folders["LOG_DIR"])
    (settings.data_dir / install.ARTIFACTS).mkdir(parents=True, mode=0o700)
    profile, published = _profile(index, settings.data_dir / install.ARTIFACTS)
    target = tool.ToolTarget(root / "tools", root / "bin")
    launchd = Launchd(target.binary)
    receipt = target.prefix / "uv-receipt.toml"
    monkeypatch.setattr(subprocess, "run", _as_from_pypi(subprocess.run, receipt, index))

    daemon = partial(_daemon, settings, root, launchd)

    class Booted:
        def bind(self, _kind, selected):
            self.selected = selected

        def provides(self, _kind):
            return True

        def resolve(self, _kind):
            return _installation_lifecycle(daemon(self.selected))

    monkeypatch.setattr(install, "uv_executable", lambda: uv)
    monkeypatch.setattr(install, "boot", lambda _settings: Booted())
    launchd.attach(None)
    launchd.registered = False
    base = launchd.probe

    def session(command):  # the double names user 501; this profile is the test's own user
        result = base(command)
        return type(result)(0, f"{os.getuid()}\n", "") if command[1] == "manageruid" else result

    launchd.probe = session

    monkeypatch.setattr(system_uninstall, "stage", partial(_stage, uv))
    monkeypatch.setattr("heinzel.services.install._offline_remover.MAX_BINARY", 512 * 1024 * 1024)
    monkeypatch.setattr("heinzel.services.install._offline_uv.MAX_BINARY", 512 * 1024 * 1024)
    return SimpleNamespace(
        packages=list(PROFILE),
        root=root,
        uv=uv,
        index=index,
        target=target,
        settings=settings,
        launchd=launchd,
        daemon=daemon,
        install=lambda: install._managed_install(profile, profile.artifacts, published, settings, set()),
        installed=lambda: tool.target_installation(target, uv),
    )


def automatic_update(mac):
    """A newer plugin through the updater's own daemon scope, then the restarted daemon's first tick answers it."""
    from tests.integration.auto_update_real_uv_test import wheel

    wheel(mac.index, "heinzel-clock", "1.1.0")
    selected = mac.installed()
    service = mac.daemon(selected)
    with service.mutation_guard(selected.repaired_startup_state_matches, selected.rollback_identity) as scope:
        plan = scope.capture()
        command = selected.tool_install_command(
            "heinzel==2.0.0", ["heinzel-clock==1.1.0", "heinzel-dial"], reinstall=False
        )
        original = selected.receipt()
        selected.run(command, "the update failed", "Updating", mac.target.environment)
        generation = selected.restore_receipt_requirements(
            expected=selected.startup_fingerprint(), original=original, names=["heinzel", "heinzel-clock"]
        )
        selected.record_startup_state(expected=generation)
        scope.verified_complete(generation)
        assert scope.request(plan).requested
    service.tick()
    assert not service.status().version_mismatch
    assert selected.installed_versions(mac.packages)["heinzel-clock"] == "1.1.0"
    return (service.state_dir / "handover-request.json").read_bytes()


def uninstall(mac):
    selected = mac.installed()
    service = mac.daemon(selected)
    web = WebService(
        mac.settings.state_dir,
        Path.home(),
        mac.target.binary / "hz",
        platform="darwin",
        prefix=mac.target.prefix,
        runner=lambda command: service.owned_manager_command(list(command)),
        which=lambda _name: "/bin/launchctl",
    )
    return system_uninstall.uninstall_installation(selected, daemon=service, web=web, maintenance=Kernel(mac.settings))


def recover(mac):
    """The printed command, without an importable SDK; only its launchd answers are the double's."""
    (directory,) = (mac.settings.state_dir / "uninstall").iterdir()
    journal = json.loads((directory / "journal.json").read_text())
    result = subprocess.run(
        [journal["python"], "-I", "-c", RECOVERY_FIXTURE, str(directory / "recover.py")],
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(60),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["phase"] == "complete"
