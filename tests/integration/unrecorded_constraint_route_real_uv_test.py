"""The way out the installer prints for a constraint hz has no record of, per start state, against real uv.

| start state           | printed route                                                       |
| --------------------- | ------------------------------------------------------------------- |
| verified, macOS/Linux | `hz system uninstall`, installer, plugin restore, services          |
| wedged, macOS         | `hz ui uninstall`, `uv tool uninstall`, installer, restore, services |
| wedged, Linux         | none: no removal advice                                             |

Wedged is as a killed change leaves it: a dead owner's marker, no verified record. The tool folders, HOME and uv's
cache are the test's own; the stand-in releases are local wheels, so nothing reaches an index.
"""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError, Settings
from heinzel.heads import _tool_install as tool
from heinzel.heads import install
from heinzel.kernel import Installation, Kernel, ProcessOutcome, installation_mutation_pending
from heinzel.modules.system.daemon import _installation_lifecycle
from heinzel.modules.system.daemon._abandoned_mutation import host_boot
from heinzel.modules.system.daemon._models import DaemonSettings
from heinzel.modules.system.daemon._service import DaemonService
from heinzel.testing import process_hang, scaled
from tests.integration.auto_update_real_uv_test import needs_uv, original_python  # noqa: F401

pytestmark = [pytest.mark.integration, pytest.mark.timeout(120)]


def app(folder: Path, version: str) -> Path:
    """A stand-in core wheel with the three commands the standard installer expects."""
    info = f"heinzel-{version}.dist-info"
    files = {
        "heinzel/__init__.py": f'def main():\n    print("hz {version}")\n',
        "heinzel/__main__.py": "from heinzel import main\n\nmain()\n",  # the installer asks `python -m heinzel`
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: heinzel\nVersion: {version}\n",
        f"{info}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/entry_points.txt": "[console_scripts]\n" + "".join(f"{n} = heinzel:main\n" for n in tool.ENTRYPOINTS),
    }
    record = [
        f"{path},sha256={base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).rstrip(b'=').decode()},"
        f"{len(text.encode())}"
        for path, text in files.items()
    ]
    files[f"{info}/RECORD"] = "\n".join([*record, f"{info}/RECORD,,"]) + "\n"
    path = folder / f"heinzel-{version}-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return path


@pytest.fixture
def case(tmp_path, monkeypatch, original_python):  # noqa: F811 - the imported fixture
    """A real uv tool of release 1.0.0 with a pin nobody recorded, and the standard installer of 2.0.0."""
    uv = shutil.which("uv")
    assert uv
    pythons = subprocess.run(
        [uv, "python", "dir"], capture_output=True, text=True, check=True, timeout=process_hang()
    ).stdout.strip()
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    old, new = app(wheels, "1.0.0"), app(wheels, "2.0.0")
    for name, value in {
        "HOME": tmp_path / "home",
        "UV_TOOL_DIR": tmp_path / "tools",
        "UV_TOOL_BIN_DIR": tmp_path / "bin",
        "UV_CACHE_DIR": tmp_path / "cache",
        "UV_PYTHON_INSTALL_DIR": pythons,
        "UV_NO_CONFIG": "1",
        "UV_OFFLINE": "1",  # PyPI has no part in this: uv knows no variable for `--no-index`
    }.items():
        monkeypatch.setenv(name, str(value))
    (tmp_path / "home").mkdir()
    pins = tmp_path / "pins.txt"
    pins.write_text("heinzel==1.0.0\n")
    subprocess.run(
        [uv, "tool", "install", f"heinzel @ {old.as_uri()}", "--constraints", pins, "--python", original_python],
        check=True,
        capture_output=True,
        timeout=scaled(60),
    )
    target = tool.ToolTarget((tmp_path / "tools").resolve(), (tmp_path / "bin").resolve())
    settings = Settings(data_dir=tmp_path / "data", state_dir=tmp_path / "state", log_dir=tmp_path / "logs")
    (settings.data_dir / "app-artifacts").mkdir(parents=True, mode=0o700)

    def probe(arguments):
        output = {"managername": "Aqua\n", "manageruid": f"{os.getuid()}\n", "list": "PID Status Label\n"}
        return ProcessOutcome(0, output[arguments[-1]], "")

    class Booted:
        def bind(self, _kind, selected):
            self.selected = selected

        def provides(self, _kind):
            return True

        def resolve(self, _kind):
            return _installation_lifecycle(
                DaemonService(
                    Kernel(settings),
                    settings,
                    DaemonSettings(unit_dir=tmp_path / "units"),
                    platform="darwin",
                    host_boot_evidence=host_boot,  # the machine running the test, also off a Mac
                    quiescence_probe=probe,
                    continuity_fingerprint=self.selected.startup_fingerprint,
                    quiescence_installation=self.selected,
                    runner=lambda *_args: pytest.fail("must not call service manager"),
                )
            )

    digest = hashlib.sha256(new.read_bytes()).hexdigest()
    artifact = install.Artifact(name="heinzel", version="2.0.0", filename=new.name, sha256=digest, url="fixture")
    profile = install.AppProfile(format=2, core_version="2.0.0", sdk=1, artifacts=[artifact])
    published = settings.data_dir / "app-artifacts" / new.name
    shutil.copy(new, published)
    published.chmod(0o600)
    monkeypatch.setattr(install, "uv_executable", lambda: uv)
    monkeypatch.setattr(install, "resolve_target", lambda _uv: target)
    monkeypatch.setattr(install, "boot", lambda _settings: Booted())

    return SimpleNamespace(
        uv=uv,
        python=original_python,
        target=target,
        settings=settings,
        new=new,
        install=lambda: install._managed_install(profile, [artifact], [published], settings, set()),
    )


def installation(case) -> Installation:
    return Installation(None, prefix=case.target.prefix, uv=case.uv)  # type: ignore[arg-type]


def test_the_wedged_route_on_macos_leads_to_the_new_release(case):
    marker = case.settings.state_dir / "daemon/mutation-pending.json"
    marker.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    dead = subprocess.Popen(["/usr/bin/true"])
    dead.wait(timeout=scaled(10))
    marker.write_text(json.dumps({"token": "a" * 64, "pid": dead.pid}, indent=2) + "\n")
    marker.chmod(0o600)
    wedged = installation(case)
    assert not wedged.startup_state_matches()  # so `hz system uninstall` refuses this tool
    with pytest.raises(HeinzelError, match="tool uninstall heinzel") as refused:
        tool._validate_kept_constraints(
            case.target,
            case.uv,
            wedged,
            [f"heinzel @ {case.new.as_uri()}"],
            tuple(wedged.tool_constraints()),
            "darwin",
        )

    (command,) = re.findall(r"`([^`]*tool uninstall heinzel)`", str(refused.value))
    subprocess.run(["/bin/sh", "-c", command], check=True, capture_output=True, timeout=scaled(60))
    assert not case.target.prefix.exists()
    assert marker.exists()  # uv removes only the program

    assert case.install() == 0

    assert installation(case).startup_state_matches()
    assert installation(case).tool_constraints() == []
    assert not marker.exists()


def leftover_overrides(case, folder: Path) -> None:
    """What a standard install stopped after uv leaves: the receipt still names its wheel as an override."""
    subprocess.run([case.uv, "tool", "uninstall", "heinzel"], check=True, capture_output=True, timeout=scaled(60))
    old = case.new.with_name("heinzel-1.0.0-py3-none-any.whl")
    published = folder / hashlib.sha256(old.read_bytes()).hexdigest() / old.name
    published.parent.mkdir(parents=True)
    shutil.copy(old, published)
    overrides = folder.parent / "overrides.txt"
    overrides.write_text(f"heinzel @ {published.as_uri()}\n")
    subprocess.run(
        [case.uv, "tool", "install", "heinzel", "--override", overrides, "--python", case.python],
        check=True,
        capture_output=True,
        timeout=scaled(60),
    )


def test_the_installer_replaces_the_overrides_it_left_behind(case):
    leftover_overrides(case, case.settings.data_dir / "app-artifacts")
    marker = case.settings.state_dir / "daemon/mutation-pending.json"
    marker.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    dead = subprocess.Popen(["/usr/bin/true"])
    dead.wait(timeout=scaled(10))
    marker.write_text(json.dumps({"token": "a" * 64, "pid": dead.pid}, indent=2) + "\n")
    marker.chmod(0o600)
    with pytest.raises(HeinzelError, match="constraints cannot be safely preserved"):
        installation(case).tool_constraints()  # what blocks update and uninstall

    assert case.install() == 0

    assert installation(case).startup_state_matches()
    assert installation(case).tool_constraints() == []
    assert "overrides" not in (case.target.prefix / "uv-receipt.toml").read_text()
    assert not marker.exists()


def test_the_installer_recovers_over_a_killed_writers_startup_marker(case):
    """A change killed after its continuity marker leaves it in the tool folder uv reuses; the installer goes on."""
    subprocess.run([case.uv, "tool", "uninstall", "heinzel"], check=True, capture_output=True, timeout=scaled(60))
    old = case.new.with_name("heinzel-1.0.0-py3-none-any.whl")
    subprocess.run(
        [case.uv, "tool", "install", f"heinzel @ {old.as_uri()}", "--python", case.python],
        check=True,
        capture_output=True,
        timeout=scaled(60),
    )
    left = case.target.prefix / ".heinzel-startup-pending"
    left.touch(mode=0o600)
    marker = case.settings.state_dir / "daemon/mutation-pending.json"
    marker.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    dead = subprocess.Popen(["/usr/bin/true"])
    dead.wait(timeout=scaled(10))
    marker.write_text(json.dumps({"token": "a" * 64, "pid": dead.pid}, indent=2) + "\n")
    marker.chmod(0o600)

    assert case.install() == 0

    assert installation(case).startup_state_matches()
    assert not left.exists()
    assert not marker.exists()


def test_the_installer_keeps_overrides_it_did_not_publish(case):
    leftover_overrides(case, case.settings.data_dir / "own-wheels")
    receipt = (case.target.prefix / "uv-receipt.toml").read_bytes()

    with pytest.raises(HeinzelError, match="constraints cannot be safely preserved"):
        case.install()

    assert (case.target.prefix / "uv-receipt.toml").read_bytes() == receipt


def test_a_refused_verified_tool_stays_open_to_the_printed_route(case):
    verified = installation(case)
    verified.record_startup_state(expected=verified.startup_fingerprint())
    for _ in range(2):  # a second run says the same, not that something needs recovery
        with pytest.raises(HeinzelError, match="run `hz system uninstall`"):
            case.install()
    # What `hz system uninstall` requires; the command itself has its own e2e test.
    assert installation(case).startup_state_matches()
    assert not installation_mutation_pending(case.target.prefix, case.settings.state_dir)

    subprocess.run([case.uv, "tool", "uninstall", "heinzel"], check=True, capture_output=True, timeout=scaled(60))
    assert case.install() == 0
    assert installation(case).tool_constraints() == []


def test_a_wedged_linux_tool_gets_no_removal_advice(case):
    wedged = installation(case)
    with pytest.raises(HeinzelError, match="no safe way") as refused:
        tool._validate_kept_constraints(
            case.target,
            case.uv,
            wedged,
            [f"heinzel @ {case.new.as_uri()}"],
            tuple(wedged.tool_constraints()),
            "linux",
        )
    assert "uninstall" not in str(refused.value)
