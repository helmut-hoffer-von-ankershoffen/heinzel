"""An automatic update against real uv, offline, in temporary tool folders (ADR 0116).

Two tiny local releases of a stand-in `heinzel` (with an `hz` script), a plugin and a dependency are built as wheels.
uv installs the first into a temporary uv tool folder; `system.apply-announced`'s install path then moves to the second,
or puts the first back. Nothing reaches an index or the real tool folders: uv runs with `--no-index` and the wheels'
folder, its tool, executable and cache folders are temporary, and no uv configuration file is read.
"""

import base64
import fcntl
import hashlib
import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tomllib
import zipfile
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import NoReturn

import pytest

from heinzel import HeinzelError, Progress
from heinzel.kernel import Installation, ReleaseSource
from heinzel.kernel.install import _installation_continuity
from heinzel.kernel.install._installation import _run
from heinzel.modules.system._models import PluginPlan, UpdatePlan
from heinzel.modules.system.plugin._follow import follow
from heinzel.modules.system.plugin._models import PluginSettings
from heinzel.modules.system.plugin._service import PluginService, _PackageMutation
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._announced import Announcement, environment_versions
from heinzel.modules.system.updater._download import DownloadFailedError, NotThereYetError
from heinzel.modules.system.updater._plugin_releases import PyPIPluginReleases
from heinzel.modules.system.updater._update import UpdateService
from heinzel.services.install._own_wheel import OwnWheel
from heinzel.testing import TIMEOUTS, process_hang, scaled
from tests.fixtures.installed_profile import automatic_update, mac, recover, uninstall  # noqa: F401

pytestmark = [pytest.mark.integration, pytest.mark.real_system]


def unavailable(reason: str, environ: Mapping[str, str] | None = None) -> NoReturn:
    """Skip locally, but fail in CI: this test guards the real-uv update path, so it must never skip unseen there."""
    env = os.environ if environ is None else environ
    if env.get("CI"):
        pytest.fail(reason)
    pytest.skip(reason)


@pytest.fixture(autouse=True)
def needs_uv():
    if shutil.which("uv") is None:
        unavailable("uv isn't installed, so there is no real uv to test with")


def wheel(  # noqa: PLR0913 - the fields of a wheel a test varies
    folder: Path,
    name: str,
    version: str,
    requires: tuple[str, ...] = (),
    script: str | None = None,
    *,
    python: str | None = None,
    extras: tuple[str, ...] = (),
    more: Mapping[str, str] | None = None,
) -> None:
    """A minimal pure-Python wheel of `name` at `version`, needing Python `python` if given; `more` files in it."""
    module, dist = name.replace("-", "_"), f"{name.replace('-', '_')}-{version}"
    metadata = (
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
        + (f"Requires-Python: {python}\n" if python else "")
        + "".join(f"Provides-Extra: {extra}\n" for extra in extras)
        + "".join(f"Requires-Dist: {item}\n" for item in requires)
    )
    files = {
        f"{module}/__init__.py": f'VERSION = "{version}"\n\n\ndef main():\n    print("{name} {version}")\n',
        f"{dist}.dist-info/METADATA": metadata,
        f"{dist}.dist-info/WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        **(more or {}),
    }
    if script:
        files[f"{dist}.dist-info/entry_points.txt"] = f"[console_scripts]\n{script} = {module}:main\n"
    record = []
    for path, text in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).rstrip(b"=").decode()
        record.append(f"{path},sha256={digest},{len(text.encode())}")
    files[f"{dist}.dist-info/RECORD"] = "\n".join([*record, f"{dist}.dist-info/RECORD,,"]) + "\n"
    with zipfile.ZipFile(folder / f"{dist}-py3-none-any.whl", "w") as archive:
        for path, text in files.items():
            archive.writestr(path, text)


def release(folder: Path, version: str, more: Mapping[str, str] | None = None) -> None:
    """hz, its plugin and its dependency at `version` (the dependency moves on as well, but must stay)."""
    wheel(folder, "heinzel", version, requires=("fakedep>=1",), script="hz", more=more)
    wheel(folder, "heinzel-clock", version, requires=("heinzel>=1",))
    wheel(folder, "fakedep", version)


def private_python(shared: Path, minor: str = "3.13") -> str:
    """Reuse an accepted runner interpreter or provision one Python `minor` for this isolated pytest run."""
    runner = Path(sys.executable).resolve()
    try:
        _installation_continuity.external_python(runner)
    except HeinzelError:
        pass
    else:
        return str(runner)

    # Hosted images can have a controller Python outside the ownership policy. The old interpreter is immutable
    # input to these tests; cache only that interpreter rather than spending each case's 15 seconds provisioning it.
    name = "rollback-source-python" if minor == "3.13" else f"source-python-{minor}"
    folder = shared / name
    with (shared / f"{name}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not (folder / "complete").is_file():
            env = {**os.environ, "UV_NO_CONFIG": "1", "UV_CACHE_DIR": str(folder / "cache")}
            found = subprocess.run(
                [shutil.which("uv") or "uv", "python", "install", "--no-bin", minor, "--install-dir", str(folder)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
                timeout=scaled(60),
            )
            if found.returncode != 0:
                unavailable(f"no private Python for a uv tool, and uv couldn't install one: {found.stderr}")
        candidates = sorted(folder.glob(f"cpython-{minor}.*/bin/python{minor}"))
        if len(candidates) != 1:
            unavailable(f"uv did not provide one unambiguous private Python {minor}")
        python = candidates[0].resolve(strict=True)
        if not python.is_relative_to(folder.resolve(strict=True)):
            pytest.fail("uv selected an interpreter outside the private rollback fixture")
        _installation_continuity.external_python(python)
        (folder / "complete").touch()
        return str(python)


@pytest.fixture(scope="session")
def original_python(tmp_path_factory) -> str:
    base = tmp_path_factory.getbasetemp()
    shared = base.parent if "PYTEST_XDIST_WORKER" in os.environ else base
    return private_python(shared)


def offline_uv(wheels, receipt):
    """Real uv, offline from `wheels`; the receipt then forgets the two offline flags (only those lines), as a PyPI
    install records neither. Anything else uv writes, an empty `[tool.options]` table included, stays for the test to
    see."""
    offline = ["--no-index", "--find-links", str(wheels)]

    def runner(command, environment=None):
        result = _run(
            [*command, *offline] if command[1:3] in (["tool", "install"], ["pip", "compile"]) else command, environment
        )
        if receipt.is_file() and command[1:3] == ["tool", "install"]:
            text = receipt.read_text()
            for line in ("no-index = true\n", f'find-links = ["{wheels.as_uri()}"]\n'):
                text = text.replace(line, "")
            receipt.write_text(text)
        return result

    return runner


def uv_tool(tmp_path, monkeypatch, wheels, command):
    """Run `command`, a `uv tool install` of hz, offline from `wheels` into tool folders in `tmp_path`; its
    `Installation`. The receipt then has no `[tool.options]` table, as one from PyPI has none."""
    for variable, folder in [("UV_TOOL_DIR", "tools"), ("UV_TOOL_BIN_DIR", "bin"), ("UV_CACHE_DIR", "cache")]:
        monkeypatch.setenv(variable, str(tmp_path / folder))
    monkeypatch.setenv("UV_NO_CONFIG", "1")
    monkeypatch.delenv("UV_EXCLUDE_NEWER", raising=False)
    receipt = tmp_path / "tools" / "heinzel" / "uv-receipt.toml"
    runner = offline_uv(wheels, receipt)

    first = runner(command)
    assert first.returncode == 0, first.stderr
    # Setup only: the first install is to look as one from PyPI does, with no `[tool.options]` table at all.
    receipt.write_text(receipt.read_text().replace("\n[tool.options]\n", "\n").rstrip("\n") + "\n")
    assert "[tool.options]" not in receipt.read_text()
    prefix = (tmp_path / "tools" / "heinzel").resolve()
    installation = Installation(Progress(), prefix=prefix, uv=shutil.which("uv"), runner=runner)
    installation.record_startup_state(expected=installation.startup_fingerprint())
    return installation


@pytest.fixture
def tool(tmp_path, monkeypatch, original_python):
    """hz 1.0.0 with heinzel-clock 1.0.0 and fakedep 1.0.0, installed by real uv into temporary folders."""
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    release(wheels, "1.0.0")
    command = ["uv", "tool", "install", "--python", original_python, "heinzel", "--with", "heinzel-clock"]
    installation = uv_tool(tmp_path, monkeypatch, wheels, command)
    release(wheels, "2.0.0")  # published only now: what the update finds
    return installation


def apply(installation, tmp_path, *, starts, releases=None):
    now = datetime.now(UTC)
    announced = Announcement(
        "2.0.0",
        {"heinzel-clock": "2.0.0"},
        exclude_newer=now + timedelta(days=1),  # local wheels have no upload time; the flag must still go through uv
        exclude_newer_core=now + timedelta(days=1),
    )
    service = UpdateService(
        installation,
        releases,  # type: ignore[arg-type] - None: no release source is asked
        home=tmp_path / "home",
    )
    trial = starts if callable(starts) else lambda v: starts
    return service.apply_announced(announced, current="1.0.0", folder=tmp_path / "state", trial=trial)


@pytest.mark.timeout(60)  # two real uv installs: the first on a cold macOS runner took 15.25 s, past the 15 s level
def test_real_uv_installs_exactly_the_announced_versions_and_the_receipt_stays_clean(tool, tmp_path):
    before = (tool.prefix / "uv-receipt.toml").read_bytes()
    result = apply(tool, tmp_path, starts=True)
    assert result.updated, result.message
    versions = environment_versions(tool.prefix)
    assert (versions["heinzel"], versions["heinzel-clock"]) == ("2.0.0", "2.0.0")
    assert versions["fakedep"] == "1.0.0"  # a dependency is held where it was, though 2.0.0 is there
    after = (tool.prefix / "uv-receipt.toml").read_bytes()
    assert b"[tool.options]" not in after  # not even an empty table is left
    assert after == before  # no constraints, no options: byte for byte the receipt it was


def test_real_uv_puts_everything_back_when_the_new_version_does_not_start(tool, tmp_path):
    receipt = (tool.prefix / "uv-receipt.toml").read_bytes()
    result = apply(tool, tmp_path, starts=False)
    assert (result.updated, result.restored) == (False, True), result.message
    versions = environment_versions(tool.prefix)
    assert (versions["heinzel"], versions["heinzel-clock"], versions["fakedep"]) == ("1.0.0", "1.0.0", "1.0.0")
    assert (tool.prefix / "uv-receipt.toml").read_bytes() == receipt
    assert tool.startup_state_matches()


@pytest.mark.parametrize(
    "error", [http.client.BadStatusLine("220 mail"), RuntimeError(), KeyError("x"), KeyboardInterrupt()]
)
def test_real_uv_puts_everything_back_when_the_trial_itself_fails(tool, tmp_path, error):
    """The new hz stayed installed, untried, and the web service refused every later update until it restarted."""
    receipt = (tool.prefix / "uv-receipt.toml").read_bytes()

    def fails(_version):
        raise error

    if isinstance(error, Exception):
        result = apply(tool, tmp_path, starts=fails)
        assert (result.updated, result.restored, result.refused) == (False, True, False), result.message
        assert (result.trial.outcome, result.trial.error) == ("unprepared", type(error).__name__)
    else:
        with pytest.raises(type(error)):
            apply(tool, tmp_path, starts=fails)
    versions = environment_versions(tool.prefix)
    assert (versions["heinzel"], versions["heinzel-clock"], versions["fakedep"]) == ("1.0.0", "1.0.0", "1.0.0")
    assert (tool.prefix / "uv-receipt.toml").read_bytes() == receipt
    assert tool.startup_state_matches()
    assert not (tmp_path / "state" / "before-update").exists()  # nothing is left to recover
    assert apply(tool, tmp_path, starts=True).updated  # and the next update goes through


def test_real_uv_changes_nothing_while_the_index_does_not_list_a_release_yet(tool, tmp_path):
    [clock] = (tmp_path / "wheels").glob("heinzel_clock-2.0.0-*.whl")
    aside = clock.rename(tmp_path / clock.name)  # announced, and not on the page uv reads
    before = {path: path.lstat().st_ctime_ns for path in tool.prefix.rglob("*")}
    with pytest.raises(NotThereYetError) as failed:
        apply(tool, tmp_path, starts=lambda _version: pytest.fail("nothing was installed to try"))
    assert failed.value.releases == ["heinzel-clock==2.0.0"]
    assert {path: path.lstat().st_ctime_ns for path in tool.prefix.rglob("*")} == before  # not one file was touched
    assert not (tmp_path / "state").exists()  # and no copy was taken
    aside.rename(clock)
    assert apply(tool, tmp_path, starts=True).updated


COMPILING = """
import itertools, pathlib, sys, time
import importlib._bootstrap_external as python
prefix = pathlib.Path(sys.argv[1])
for number in itertools.count():
    for package in prefix.glob("lib/python*/site-packages/*/"):
        if package.name.endswith(".dist-info"):
            continue
        cache = package / "__pycache__"
        try:
            cache.mkdir(exist_ok=True)
            python._write_atomic(str(cache / f"module_{number % 40}.cpython-315.pyc"), b"inert" * 4000, 0o644)
            if number % 50 == 49:
                for file in cache.iterdir():
                    file.unlink(missing_ok=True)
                cache.rmdir()
        except OSError:
            pass
    if number == 3:
        print("compiling", flush=True)
"""
"""A process that imports one module after the other from the tool, as Python itself writes them."""


@pytest.mark.parametrize("starts", [True, False])
def test_real_uv_updates_and_puts_back_while_processes_keep_importing_from_the_tool(
    tool, tmp_path, monkeypatch, starts
):
    """The Pro, 23 Dec 00:25: "Installation changed during inspection (snapshot mismatch)", with half of it done."""
    command = [sys.executable, "-I", "-S", "-c", COMPILING, str(tool.prefix)]
    with (
        subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as one,
        subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as two,
    ):
        try:
            assert one.stdout.readline() == two.stdout.readline() == "compiling\n"
            for _ in range(3):
                before = tool.rollback_identity()
                assert tool.rollback_identity() == before
            uv = tool._runner

            def alone(command, environment=None):
                """uv stumbles over a folder that is filled while it removes it (`undisturbed`); not our matter here."""
                changing = command[1:3] == ["tool", "install"]
                for process in (one, two) if changing else ():
                    process.send_signal(signal.SIGSTOP)
                try:
                    return uv(command, environment)
                finally:
                    for process in (one, two) if changing else ():
                        process.send_signal(signal.SIGCONT)

            monkeypatch.setattr(tool, "_runner", alone)
            result = apply(tool, tmp_path, starts=starts)
            assert (one.poll(), two.poll()) == (None, None)
        finally:
            one.kill()
            two.kill()
    assert (result.updated, result.restored) == (starts, not starts), result.message
    assert environment_versions(tool.prefix)["heinzel"] == ("2.0.0" if starts else "1.0.0")
    assert tool.startup_state_matches() is not starts  # the record is the put-back one's; no lifecycle renews it here


# A release that needs a newer Python than the tool runs on ------------------------------------------------------------

NEWER = f"{sys.version_info.major}.{sys.version_info.minor + 1}"


class NeedsNewerPython(ReleaseSource):
    """Release metadata as PyPI publishes it: 2.0.0 needs the next Python minor version."""

    def requires_python(self, version, timeout):
        del timeout
        return f">={NEWER}" if version == "2.0.0" else None


MANAGED_PYTHON = pytest.mark.timeout(TIMEOUTS["integration"], func_only=True)
"""The level's limit for the test itself; the one download of a Python build (`python_downloads`) is setup."""


@pytest.fixture(scope="session")
def python_downloads(tmp_path_factory) -> Path:
    """The download cache of Python builds, filled once and kept in uv's own cache across runs.

    Every test below used to download the same Python build again: 5 to 6 seconds of network when idle, past the 15
    second level under load on the Mini, even once per run (bead l91vu). The download is setup now, done here once
    under a lock shared by the xdist workers; each test installs its Python from the cache (0.4 s) into its own
    temporary folder. A failed download here is left to `managed_python_or_skip`, which says why.
    """
    uv = shutil.which("uv") or "uv"
    found = subprocess.run([uv, "cache", "dir"], capture_output=True, text=True, check=False, timeout=process_hang())
    if found.returncode != 0 or not found.stdout.strip():
        unavailable(f"uv names no cache folder: {found.stderr}")
    folder = Path(found.stdout.strip()) / "python-downloads"
    folder.mkdir(parents=True, exist_ok=True)
    scratch = tmp_path_factory.mktemp("python-warmup")
    env = {
        **os.environ,
        "UV_PYTHON_CACHE_DIR": str(folder),
        "UV_PYTHON_INSTALL_DIR": str(scratch / "managed"),
        "UV_PYTHON_BIN_DIR": str(scratch / "bin"),
    }
    with (folder.parent / "python-downloads.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        subprocess.run(
            [uv, "python", "install", "--managed-python", "--no-bin", NEWER],
            env=env,
            capture_output=True,
            check=False,
            timeout=scaled(300),  # one download of a Python build
        )
    return folder


@pytest.fixture
def newer_release(tool, tmp_path, monkeypatch, python_downloads):
    """2.0.0 of hz needs the next Python; uv manages Pythons only in a temporary folder, with no executables linked."""
    wheel(tmp_path / "wheels", "heinzel", "2.0.0", requires=("fakedep>=1",), script="hz", python=f">={NEWER}")
    monkeypatch.setenv("UV_PYTHON_INSTALL_DIR", str(tmp_path / "managed"))
    monkeypatch.setenv("UV_PYTHON_CACHE_DIR", str(python_downloads))
    monkeypatch.setenv("UV_PYTHON_BIN_DIR", str(tmp_path / "python-bin"))
    monkeypatch.delenv("UV_PYTHON_DOWNLOADS", raising=False)
    return tool


@MANAGED_PYTHON
def test_real_uv_moves_to_a_managed_newer_python_the_release_needs(newer_release, tmp_path):
    managed_python_or_skip()
    result = apply(newer_release, tmp_path, starts=True, releases=NeedsNewerPython())
    assert result.updated, result.message
    versions = environment_versions(newer_release.prefix)
    assert (versions["heinzel"], versions["heinzel-clock"], versions["fakedep"]) == ("2.0.0", "2.0.0", "1.0.0")
    python = (newer_release.prefix / "bin" / "python").resolve()
    assert python.is_relative_to((tmp_path / "managed").resolve())
    assert python.name.startswith(f"python{NEWER}")
    assert not (tmp_path / "python-bin").exists() or not any((tmp_path / "python-bin").iterdir())


def managed_python_or_skip() -> None:
    """A uv-managed Python of the next minor version in the temporary folder, from the download cache if uv has one."""
    found = subprocess.run(
        [shutil.which("uv") or "uv", "python", "install", "--managed-python", "--no-bin", NEWER],
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(300),  # an install from the cache `python_downloads` filled; a download only if that failed
    )
    if found.returncode != 0:
        if "no download" in found.stderr.lower():
            pytest.skip(f"uv has no Python {NEWER} to download yet")
        unavailable(f"uv couldn't install a managed Python {NEWER} here: {found.stderr}")


@MANAGED_PYTHON
def test_real_uv_puts_back_the_old_python_and_its_continuity_when_the_move_does_not_start(newer_release, tmp_path):
    managed_python_or_skip()
    receipt = (newer_release.prefix / "uv-receipt.toml").read_bytes()
    python = (newer_release.prefix / "bin" / "python").resolve()
    result = apply(newer_release, tmp_path, starts=False, releases=NeedsNewerPython())
    assert (result.updated, result.restored) == (False, True), result.message
    versions = environment_versions(newer_release.prefix)
    assert (versions["heinzel"], versions["heinzel-clock"], versions["fakedep"]) == ("1.0.0", "1.0.0", "1.0.0")
    assert (newer_release.prefix / "uv-receipt.toml").read_bytes() == receipt
    assert (newer_release.prefix / "bin" / "python").resolve() == python
    assert newer_release.startup_state_matches()  # uv recreated the folder; the record survived it


@MANAGED_PYTHON
def test_real_uv_keeps_the_continuity_record_across_a_successful_move(newer_release, tmp_path):
    managed_python_or_skip()
    record = (newer_release.prefix / ".heinzel-startup-state").read_bytes()
    result = apply(newer_release, tmp_path, starts=True, releases=NeedsNewerPython())
    assert result.updated, result.message
    assert (newer_release.prefix / ".heinzel-startup-state").read_bytes() == record  # as after a same-Python update
    assert not (newer_release.prefix / ".heinzel-startup-pending").exists()


@MANAGED_PYTHON
def test_real_uv_interrupted_after_replacing_python_restores_verified_continuity(newer_release, tmp_path, monkeypatch):
    """The updater is killed during the trial. An error there would be put back at once, a dead process puts nothing."""
    managed_python_or_skip()
    original = (newer_release.prefix / "bin/python").resolve(), newer_release.content_fingerprint()

    def tried(version):
        assert version == "2.0.0"
        assert (newer_release.prefix / "bin/python").resolve() != original[0]
        return False

    def killed(*_args, **_kwargs):
        raise InterruptedError

    with monkeypatch.context() as dying:
        dying.setattr(UpdateService, "_put_back", killed)
        with pytest.raises(InterruptedError):
            apply(newer_release, tmp_path, starts=tried, releases=NeedsNewerPython())

    state = tmp_path / "state"
    fresh = Installation(Progress(), prefix=newer_release.prefix, uv=shutil.which("uv"))
    assert UpdateService(fresh, NeedsNewerPython()).recover_announced(state)
    assert (fresh.prefix / "bin/python").resolve() == original[0]
    assert fresh.content_fingerprint() == original[1]
    assert fresh.startup_state_matches()
    assert not list(state.iterdir())


@MANAGED_PYTHON
def test_real_uv_without_the_newer_python_stops_before_installing(newer_release, tmp_path, monkeypatch):
    monkeypatch.setenv("UV_PYTHON_DOWNLOADS", "never")
    receipt = (newer_release.prefix / "uv-receipt.toml").read_bytes()
    python = (newer_release.prefix / "bin" / "python").resolve()
    with pytest.raises(HeinzelError, match=rf"could not provide a uv-managed Python {re.escape(NEWER)}") as caught:
        apply(newer_release, tmp_path, starts=True, releases=NeedsNewerPython())
    assert "keeps working" in str(caught.value)
    versions = environment_versions(newer_release.prefix)
    assert (versions["heinzel"], versions["heinzel-clock"], versions["fakedep"]) == ("1.0.0", "1.0.0", "1.0.0")
    assert (newer_release.prefix / "uv-receipt.toml").read_bytes() == receipt
    assert (newer_release.prefix / "bin" / "python").resolve() == python
    assert newer_release.startup_state_matches()


def test_real_uv_without_a_network_is_a_failed_download_that_changed_nothing(tool, tmp_path, monkeypatch):
    receipt = (tool.prefix / "uv-receipt.toml").read_bytes()
    with socket.socket() as closed:  # bound but not listening: every connection is refused
        closed.bind(("127.0.0.1", 0))
        monkeypatch.setattr(tool, "_runner", _run)  # real uv with an index, without the fixture's offline flags
        monkeypatch.setenv("UV_DEFAULT_INDEX", f"http://127.0.0.1:{closed.getsockname()[1]}/simple")
        monkeypatch.setenv("UV_HTTP_RETRIES", "0")
        with pytest.raises(DownloadFailedError):
            apply(tool, tmp_path, starts=True)
    assert environment_versions(tool.prefix)["heinzel"] == "1.0.0"
    assert (tool.prefix / "uv-receipt.toml").read_bytes() == receipt
    assert tool.startup_state_matches()


@pytest.mark.parametrize(("environ", "outcome"), [({"CI": "true"}, pytest.fail.Exception), ({}, pytest.skip.Exception)])
def test_without_uv_or_a_python_the_test_fails_in_ci_and_skips_elsewhere(environ, outcome):
    with pytest.raises(outcome, match="no real uv"):
        unavailable("uv isn't installed, so there is no real uv to test with", environ)


def test_unsafe_runner_provisions_one_private_old_interpreter_for_repeated_installs(tmp_path, monkeypatch):
    unsafe = tmp_path / "unsafe-runner"
    unsafe.mkdir()
    executable = unsafe / "python"
    executable.touch(mode=0o700)
    unsafe.chmod(0o777)
    monkeypatch.setattr(sys, "executable", str(executable))
    shared = tmp_path / "pytest-run"
    shared.mkdir()
    folder = shared / "rollback-source-python"
    chosen = folder / "cpython-3.13.0-fixture/bin/python3.13"
    calls = []

    def install(command, *, env, **options):
        calls.append(command)
        assert command[1:] == ["python", "install", "--no-bin", "3.13", "--install-dir", str(folder)]
        assert options["timeout"] == scaled(60)
        assert env["UV_NO_CONFIG"] == "1"
        assert env["UV_CACHE_DIR"] == str(folder / "cache")
        chosen.parent.mkdir(parents=True)
        chosen.touch(mode=0o700)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", install)
    assert private_python(shared) == str(chosen.resolve())
    assert private_python(shared) == str(chosen.resolve())
    assert len(calls) == 1
    assert not (shared / "managed").exists()


# A plugin pinned to a tagged git commit (ADR 0137) --------------------------------------------------------------------

BACKEND = '''
"""A build backend with no dependencies, so uv builds the plugin offline: a wheel of the package folder."""
import base64, hashlib, pathlib, tomllib, zipfile


def _project():
    return tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    project = _project()
    name, version = project["name"], project["version"]
    dist = f"{name.replace('-', '_')}-{version}"
    files = {
        f"{name.replace('-', '_')}/__init__.py": pathlib.Path(name.replace("-", "_"), "__init__.py").read_text(),
        f"{dist}.dist-info/METADATA": f"Metadata-Version: 2.1\\nName: {name}\\nVersion: {version}\\n"
        + "".join(f"Requires-Dist: {item}\\n" for item in project.get("dependencies", [])),
        f"{dist}.dist-info/WHEEL": "Wheel-Version: 1.0\\nGenerator: test\\nRoot-Is-Purelib: true\\n"
        "Tag: py3-none-any\\n",
    }
    record = []
    for path, text in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).rstrip(b"=").decode()
        record.append(f"{path},sha256={digest},{len(text.encode())}")
    files[f"{dist}.dist-info/RECORD"] = "\\n".join([*record, f"{dist}.dist-info/RECORD,,"]) + "\\n"
    wheel = f"{dist}-py3-none-any.whl"
    with zipfile.ZipFile(pathlib.Path(wheel_directory, wheel), "w") as archive:
        for path, text in files.items():
            archive.writestr(path, text)
    return wheel
'''


def git(repository: Path, *arguments: str) -> str:
    environment = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    done = subprocess.run(
        [shutil.which("git") or "git", "-C", str(repository), *arguments],
        capture_output=True,
        text=True,
        check=True,
        env=environment,
        timeout=scaled(60),
    )
    return done.stdout.strip()


def plugin_commit(repository: Path, version: str) -> str:
    """Commit heinzel-maps at `version` in the local repository, tag it `heinzel-maps/v<version>`; the commit."""
    (repository / "heinzel_maps").mkdir(parents=True, exist_ok=True)
    (repository / "heinzel_maps" / "__init__.py").write_text(f'VERSION = "{version}"\n')
    (repository / "backend.py").write_text(BACKEND)
    (repository / "pyproject.toml").write_text(
        f'[project]\nname = "heinzel-maps"\nversion = "{version}"\ndependencies = ["heinzel>=1"]\n\n'
        '[build-system]\nrequires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n'
    )
    git(repository, "add", "-A")
    git(repository, "-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "-q", "-m", version)
    git(repository, "tag", f"heinzel-maps/v{version}")
    return git(repository, "rev-parse", "HEAD")


def test_real_uv_moves_a_tagged_git_plugin_to_exactly_the_announced_commit(tool, tmp_path):
    if shutil.which("git") is None:
        unavailable("git isn't installed, so there is no git plugin to test with")
    repository = tmp_path / "heinzel-maps"
    repository.mkdir()
    git(repository, "init", "-q", "-b", "main")
    first = plugin_commit(repository, "0.2.0")
    tool.run(
        tool.tool_install_command(
            "heinzel", ["heinzel-clock", f"heinzel-maps @ git+{repository.as_uri()}@{first}"], reinstall=False
        ),
        "uv couldn't add the git plugin",
        "Adding heinzel-maps",
    )
    tool.record_startup_state(expected=tool.startup_fingerprint())
    history = tmp_path / "data" / "plugins.jsonl"
    history.parent.mkdir()
    second = plugin_commit(repository, "0.3.0")
    before = environment_versions(tool.prefix)
    now = datetime.now(UTC)
    announced = Announcement(
        None,
        {"heinzel-maps": "0.3.0"},
        plugin_commits={"heinzel-maps": second},
        exclude_newer=now + timedelta(days=1),
    )
    service = UpdateService(
        tool,
        None,  # type: ignore[arg-type] - no release source is asked
        follow=lambda settled: follow(tool, history, settled=settled),
    )
    result = service.apply_announced(announced, current="1.0.0", folder=tmp_path / "state", trial=lambda v: True)
    assert result.updated, result.message
    versions = environment_versions(tool.prefix)
    assert versions["heinzel-maps"] == "0.3.0"
    assert '"heinzel-clock==1.0.0"' in history.read_text()  # what a restore offers after a fresh install
    assert {k: v for k, v in versions.items() if k != "heinzel-maps"} == {
        k: v for k, v in before.items() if k != "heinzel-maps"
    }  # hz, heinzel-clock and fakedep stay, though 2.0.0 of each is there
    assert second in (tool.prefix / "uv-receipt.toml").read_text()  # still pinned, now to the new commit


# Standard-app plugins installed from hash-bound local wheels, then an announced core-only update --------------------


@pytest.fixture
def standard_app(tool, tmp_path, original_python):
    """heinzel-clock as the standard app installs it: from a verified wheel in `app-artifacts`, by a transient
    override that is taken out of the receipt again, so the receipt names it as a bare index requirement."""
    artifacts = tmp_path / "data" / "app-artifacts"
    artifacts.mkdir(parents=True)
    wheel(artifacts, "heinzel-clock", "1.5.0", requires=("heinzel>=1",))
    clock = artifacts / "heinzel_clock-1.5.0-py3-none-any.whl"
    overrides = artifacts / ".verified-overrides"
    overrides.write_text(f"heinzel-clock @ {clock.as_uri()}#sha256={hashlib.sha256(clock.read_bytes()).hexdigest()}\n")
    later = tmp_path / "later"  # 2.0.0 is published only after this install, as in `tool`
    later.mkdir()
    for published in (tmp_path / "wheels").glob("*-2.0.0-*.whl"):
        published.rename(later / published.name)
    tool.run(
        [
            *tool.tool_install_command("heinzel", ["heinzel-clock"], reinstall=False),
            "--override",
            str(overrides),
            "--reinstall-package",
            "heinzel-clock",
        ],
        "uv couldn't install the standard-app plugin",
        "Installing heinzel-clock",
    )
    overrides.unlink()
    for published in later.iterdir():
        published.rename(tmp_path / "wheels" / published.name)
    generation = tool.remove_tool_overrides(expected=tool.startup_fingerprint(), overrides={"heinzel-clock": clock})
    tool.record_startup_state(expected=generation)
    receipt = (tool.prefix / "uv-receipt.toml").read_text()
    assert "overrides" not in receipt
    assert [pin.kind for pin in tool.plugin_pins()] == ["index"]
    assert clock.as_uri() not in receipt  # the receipt names heinzel-clock bare, as an index requirement
    return tool


@pytest.mark.timeout(60)
def test_real_uv_announced_core_only_update_keeps_standard_app_wheels(standard_app, tmp_path):
    before = environment_versions(standard_app.prefix)
    assert before["heinzel-clock"] == "1.5.0"
    now = datetime.now(UTC)
    announced = Announcement("2.0.0", {}, exclude_newer=now + timedelta(days=1))
    service = UpdateService(standard_app, None)  # type: ignore[arg-type] - no release source is asked
    result = service.apply_announced(announced, current="1.0.0", folder=tmp_path / "state", trial=lambda v: True)
    assert result.updated, result.message
    assert [pin.kind for pin in standard_app.plugin_pins()] == ["index"]

    def index(url, timeout):
        assert "/heinzel-clock/" in url
        return {"releases": {"2.0.0": [{"upload_time_iso_8601": now.isoformat(), "yanked": False}]}}

    assert PyPIPluginReleases(standard_app, index).newer(5.0) == {"heinzel-clock": "2.0.0"}

    versions = environment_versions(standard_app.prefix)
    assert versions["heinzel"] == "2.0.0"
    assert versions["heinzel-clock"] == "1.5.0"  # still the verified wheel, though 1.0.0 and 2.0.0 are in the index
    assert versions["fakedep"] == before["fakedep"]
    assert "sha256=" not in (standard_app.prefix / "uv-receipt.toml").read_text()  # the transient sources went again


# A plugin's old exact pin moves with it: adding a newer tag, and updates on a release candidate (bead n3qo4) -------


def constraints(installation):
    return tomllib.loads((installation.prefix / "uv-receipt.toml").read_text())["tool"].get("constraints", [])


@pytest.fixture
def pinned_git_plugin(tmp_path, monkeypatch, original_python):
    """hz with heinzel-clock and heinzel-maps 1.0.0 from a git commit; the receipt keeps an exact constraint on both,
    as an earlier change left on a Mac. heinzel-maps 1.1.0 is tagged in the repository afterwards."""
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    release(wheels, "1.0.0")
    if shutil.which("git") is None:
        unavailable("git isn't installed, so there is no git plugin to test with")
    source = tmp_path / "heinzel-maps"
    source.mkdir()
    git(source, "init", "-q", "-b", "main")
    spec = f"heinzel-maps @ git+{source.as_uri()}@{plugin_commit(source, '1.0.0')}"
    pins = tmp_path / "pins.txt"
    pins.write_text("heinzel-clock==1.0.0\nheinzel-maps==1.0.0\n")
    command = ["uv", "tool", "install", "--python", original_python, "heinzel", "--with", "heinzel-clock"]
    installation = uv_tool(tmp_path, monkeypatch, wheels, [*command, "--with", spec, "--constraints", str(pins)])
    plugin_commit(source, "1.1.0")
    release(wheels, "2.0.0")  # a newer heinzel-clock exists: its own pin must keep it at 1.0.0
    return installation, source


@pytest.mark.timeout(120)
def test_adding_a_newer_tag_of_a_plugin_replaces_only_its_old_exact_pin(pinned_git_plugin, make_kernel, tmp_path):
    """`hz system plugin add` of the newer tag failed: uv couldn't satisfy both the tag and the old exact version.
    A failed add keeps the old pin; the add of the newer tag replaces it and keeps every other constraint."""
    installation, source = pinned_git_plugin
    service = PluginService(make_kernel(), installation, PluginSettings(github_token=None, catalog_sources=[]))
    service.probe = lambda url: None

    def add(tag):
        spec = f"heinzel-maps @ git+{source.as_uri()}@{tag}"
        mutation = _PackageMutation(SimpleNamespace(record_added=lambda *_: None), installation.startup_fingerprint())  # type: ignore[arg-type]
        command = service.add_command(spec)
        service._run_package_change(
            command, "Failed to add plugin.", "Adding plugin", context=(mutation, ()), adding=spec
        )

    before = (installation.prefix / "uv-receipt.toml").read_text()
    with pytest.raises(HeinzelError):
        add("heinzel-maps/v9.9.9")  # no such tag
    assert (installation.prefix / "uv-receipt.toml").read_text() == before
    assert environment_versions(installation.prefix)["heinzel-maps"] == "1.0.0"
    add("heinzel-maps/v1.1.0")
    found = environment_versions(installation.prefix)
    assert (found["heinzel-maps"], found["heinzel-clock"]) == ("1.1.0", "1.0.0")
    assert constraints(installation) == [{"name": "heinzel-clock", "specifier": "==1.0.0"}]  # only its own pin went
    requirements = tomllib.loads((installation.prefix / "uv-receipt.toml").read_text())["tool"]["requirements"]
    [maps] = [entry for entry in requirements if entry["name"] == "heinzel-maps"]
    assert maps["git"].endswith("?rev=heinzel-maps%2Fv1.1.0")


@pytest.fixture
def dev_mac(tmp_path, monkeypatch, original_python):
    """A Mac on 18 Dec: hz 0.9.99rc8, the only release in the index, with heinzel-hm 0.3.61 pinned `==0.3.61`.
    Both releases of the plugin need `heinzel>=0.9.83,<0.10`, as heinzel-hm's do."""
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    wheel(wheels, "heinzel", "0.9.99rc8", script="hz")
    for version in ("0.3.61", "0.3.62"):
        wheel(wheels, "heinzel-hm", version, requires=("heinzel>=0.9.83,<0.10",))
    pins = tmp_path / "pins.txt"
    pins.write_text("heinzel-hm==0.3.61\n")
    command = ["uv", "tool", "install", "--python", original_python, "heinzel", "--with", "heinzel-hm"]
    installation = uv_tool(tmp_path, monkeypatch, wheels, [*command, "--constraints", str(pins)])
    assert environment_versions(installation.prefix)["heinzel-hm"] == "0.3.61"
    return installation


@pytest.mark.timeout(120)
def test_an_automatic_update_moves_a_plugin_past_its_old_pin_on_a_release_candidate(dev_mac, tmp_path):
    announced = Announcement(None, {"heinzel-hm": "0.3.62"}, exclude_newer=datetime.now(UTC) + timedelta(days=1))
    service = UpdateService(dev_mac, None, home=tmp_path / "home")  # type: ignore[arg-type]
    result = service.apply_announced(announced, current="0.9.99rc8", folder=tmp_path / "state", trial=lambda v: True)
    assert result.updated, result.message
    found = environment_versions(dev_mac.prefix)
    assert (found["heinzel"], found["heinzel-hm"]) == ("0.9.99rc8", "0.3.62")  # the range allows the candidate
    assert constraints(dev_mac) == []  # the old pin went


class Candidate(ReleaseSource):
    """The release source of a Dev Mac whose newest release is the candidate it runs."""

    def latest_version(self, timeout):
        return "0.9.99rc8"

    def highest_version(self, timeout, *, prereleases=False):
        return "0.9.99rc8"


@pytest.mark.timeout(120)
def test_an_update_by_hand_moves_a_plugin_past_its_old_pin_instead_of_holding_it_back(dev_mac, tmp_path, monkeypatch):
    """`hz system update` said "Held back at 0.3.61: it does not allow the new hz yet": uv refused the old pin."""
    wheel(tmp_path / "wheels", "heinzel-hm", "0.3.63", requires=("heinzel>=0.9.83,<0.10",))

    def hz(*args):
        found = environment_versions(dev_mac.prefix)
        if args == ("--version",):
            return f"hz {found['heinzel']}"
        return json.dumps([{"distribution": n, "version": v} for n, v in found.items() if n.startswith("heinzel-")])

    monkeypatch.setattr(dev_mac, "hz", hz)
    state = FileInstallationState(tmp_path / "state")
    service = UpdateService(dev_mac, Candidate(), home=tmp_path / "home", state=state, probe=lambda url: None)
    result = service.update(None, current="0.9.99rc8", daemon=False)
    [hm] = [plugin for plugin in result.plugins if plugin.distribution == "heinzel-hm"]
    assert (hm.status, hm.after) == ("upgraded", "0.3.63"), hm.reason
    assert environment_versions(dev_mac.prefix)["heinzel-hm"] == "0.3.63"


@pytest.mark.timeout(60)
@pytest.mark.parametrize("update_core", [True, False], ids=["core-and-plugins", "plugins-only"])
def test_real_uv_keeps_following_the_index_after_a_plugin_update_falls_back(
    update_core, tmp_path, monkeypatch, original_python
):
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    wheel(wheels, "heinzel", "1.0.0", script="hz")
    wheel(wheels, "heinzel-clock", "1.0.0", requires=("fakedep>=1; extra == 'calendar'",), extras=("calendar",))
    wheel(wheels, "fakedep", "1.0.0")
    wheel(wheels, "heinzel-maps", "1.0.0")
    core = "heinzel" if update_core else str(wheels / "heinzel-1.0.0-py3-none-any.whl")
    command = [
        "uv", "tool", "install", "--python", original_python, core,
        "--with", "heinzel-clock[calendar]>=1,<3", "--with", "heinzel-maps==1.0.0",
    ]  # fmt: skip
    installation = uv_tool(tmp_path, monkeypatch, wheels, command)
    original_clock = installation.receipt_entry("heinzel-clock")
    original_maps = installation.receipt_entry("heinzel-maps")
    next_core = "2.0.0" if update_core else "1.0.0"
    if update_core:
        wheel(wheels, "heinzel", next_core, script="hz")

    def hz(*args):
        found = environment_versions(installation.prefix)
        if args == ("--version",):
            return f"hz {found['heinzel']}"
        return json.dumps([{"distribution": n, "version": v} for n, v in found.items() if n.startswith("heinzel-")])

    monkeypatch.setattr(installation, "hz", hz)
    service = UpdateService(installation, Candidate(), home=tmp_path / "home", state=FileInstallationState(tmp_path))
    plan = UpdatePlan(
        current="1.0.0",
        latest=next_core,
        core="",
        plugins=[PluginPlan(distribution="heinzel-clock", installed="1.0.0", target="2.0.0", action="update")],
    )
    if update_core:
        original_receipt = installation.receipt()

        def fail_receipt_write(**kwargs):
            msg = "Could not write receipt"
            raise OSError(msg)

        with monkeypatch.context() as broken:
            broken.setattr(installation, "restore_receipt_requirements", fail_receipt_write)
            with pytest.raises(OSError, match="Could not write receipt"):
                service.update(current="1.0.0", agreed=plan, daemon=False)
        assert installation.receipt() == original_receipt
        assert environment_versions(installation.prefix)["heinzel"] == "1.0.0"

    result = service.update(current="1.0.0", agreed=plan, daemon=False)
    plugin = next(plugin for plugin in result.plugins if plugin.distribution == "heinzel-clock")
    assert (result.after, plugin.status, plugin.after) == (next_core, "failed", "1.0.0"), result.message
    assert installation.receipt_entry("heinzel-clock") == original_clock
    assert installation.receipt_entry("heinzel-maps") == original_maps
    assert environment_versions(installation.prefix)["fakedep"] == "1.0.0"

    wheel(wheels, "heinzel-clock", "2.0.0", requires=("fakedep>=1; extra == 'calendar'",), extras=("calendar",))
    index = {"releases": {"2.0.0": [{"upload_time_iso_8601": "2026-01-01T00:00:00Z", "yanked": False}]}}
    releases = PyPIPluginReleases(installation, lambda url, timeout: index)
    assert releases.newer(5.0) == {"heinzel-clock": "2.0.0"}
    if update_core:
        updated = service.apply_announced(
            Announcement(None, {"heinzel-clock": "2.0.0"}),
            current=next_core,
            folder=tmp_path / "auto",
            trial=lambda version: True,
        )
        assert updated.updated, updated.message
        assert environment_versions(installation.prefix)["heinzel-clock"] == "2.0.0"


@pytest.mark.parametrize("ending", ["one run", "recovery", "left by 0.9.98"])
@pytest.mark.timeout(180)
def test_a_fresh_install_works_after_an_update_and_an_uninstall(mac, monkeypatch, ending):  # noqa: F811 - the imported fixture
    """What a person made stays byte for byte; `left by 0.9.98`: its recovery kept the answered request in place."""
    assert mac.install() == 0
    mac.daemon(mac.installed()).install(timedelta(minutes=5), notifier=False, mode="resident")
    mine = {
        mac.settings.data_dir / "sessions/work.json": "my work",
        mac.settings.state_dir / "identity.json": "this Mac",
        Path(os.environ["HZ_CONFIG_HOME"]) / "config.toml": '[hz]\nlanguage = "de"\n',
    }
    for path, text in mine.items():
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_text(text)
        path.chmod(0o600)
    request = automatic_update(mac)
    state = mac.settings.state_dir / "daemon"

    copy = OwnWheel(mac.settings.cache_dir)
    copy.keep("https://example.invalid/heinzel-1.0.0-py3-none-any.whl", hashlib.sha256(b"wheel").hexdigest(), b"wheel")
    if ending == "one run":
        assert uninstall(mac).daemon_removed
        assert not copy.folder.exists()  # hz's own copy of its release goes with it
    else:

        def interrupted(*_args, **_kwargs):
            raise KeyboardInterrupt

        with monkeypatch.context() as patch:
            patch.setattr(Installation, "uninstall_offline", interrupted)
            with pytest.raises(KeyboardInterrupt):
                uninstall(mac)
        recover(mac)
    assert not mac.target.prefix.exists()
    assert not mac.launchd.registered
    assert not (state / "handover-request.json").exists()
    (archive,) = state.glob("uninstall-*")
    assert (archive / "handover-request.json").read_bytes() == request
    if ending == "left by 0.9.98":
        shutil.move(archive / "handover-request.json", state)
        shutil.rmtree(archive)

    assert mac.install() == 0

    selected = mac.installed()
    assert selected.startup_state_matches()
    assert not (state / "handover-request.json").exists()
    service = mac.daemon(selected)
    service.install(timedelta(minutes=5), notifier=False, mode="resident")
    service.tick()
    assert service.status().loaded
    assert not service.status().version_mismatch
    assert {path: path.read_text() for path in mine} == mine
    automatic_update(mac)  # and the next update is an ordinary one
