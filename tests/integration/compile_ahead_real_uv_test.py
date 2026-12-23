"""After an update the first job starts without compiling hz first (ADR 0116), against real uv, offline.

Stand-in wheels as in `auto_update_real_uv_test.py`, but hz has some hundred modules here, and its daemon is a process
that imports them all and then runs a job every few hundredths of a second, except while an installation changes. What
counts for a person is the pause between the old daemon's last job and the new one's first. The processor is slowed:
every process this test starts is stopped for three quarters of the time.
"""

import base64
import hashlib
import json
import logging
import os
import shutil
import signal
import subprocess
import threading
import time
import zipfile
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

import psutil
import pytest

from heinzel import Progress
from heinzel.kernel import DaemonHandoverObservation, DaemonHandoverPlan, DaemonHandoverRequest, Installation
from heinzel.kernel.install._installation import _run
from heinzel.modules.system.updater._announced import Announcement, environment_versions
from heinzel.modules.system.updater._update import UpdateService
from heinzel.services.install import _compile_ahead, _tool_commands
from heinzel.services.install._bytecode import web_cache
from heinzel.testing import scaled
from tests.integration.auto_update_real_uv_test import needs_uv, private_python, wheel  # noqa: F401 - a fixture

pytestmark = [pytest.mark.integration, pytest.mark.timeout(180)]

MODULES = 250
PAUSE = 10.0
"""The longest a person may wait for the next job, in seconds, on the slowed processor."""
RUN, STOP = 0.02, 0.06
DAEMON = """
import importlib, os, pathlib, sys, time
import heinzel
for number in range(heinzel.MODULES):
    importlib.import_module(f"heinzel.part{number}")
log, marker = map(pathlib.Path, sys.argv[1:])
while True:
    if not marker.exists():
        with log.open("a") as file:
            file.write(f"{os.getpid()} {heinzel.VERSION} {time.time()}\\n")
    time.sleep(0.03)
"""


def big_release(folder: Path, version: str) -> None:
    """hz at `version` with `MODULES` modules; those of another version differ, and one is new in it."""
    wheel(folder, "heinzel", version, script="hz")
    path = folder / f"heinzel-{version}-py3-none-any.whl"
    with zipfile.ZipFile(path) as archive:
        files = {name: archive.read(name).decode() for name in archive.namelist()}
    count = MODULES + int(version[0])
    files["heinzel/__init__.py"] += f"\nMODULES = {count}\n"
    body = "".join(
        f"\n\ndef step{line}(value, *more, scale={line}):\n    found = [item * scale for item in more if item]\n"
        f"    return {{'value': value, 'found': found, 'sum': sum(found) + {line}}}\n"
        for line in range(60)
    )
    files |= {f"heinzel/part{number}.py": f"VERSION = '{version}'\n{body}" for number in range(count)}
    record = f"heinzel-{version}.dist-info/RECORD"
    del files[record]
    rows = [
        f"{name},sha256={base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).rstrip(b'=').decode()},"
        f"{len(text.encode())}"
        for name, text in files.items()
    ]
    files[record] = "\n".join([*rows, f"{record},,"]) + "\n"
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)


@contextmanager
def slowed():
    """Stop every process this one started for `STOP` of each `RUN + STOP` seconds: a quarter of the processor."""
    over = threading.Event()

    def children() -> list[int]:
        return [child.pid for child in psutil.Process().children(recursive=True)]

    def signal_all(pids: list[int], what: signal.Signals) -> None:
        for pid in pids:
            try:
                os.kill(pid, what)
            except ProcessLookupError:
                continue

    def beat() -> None:
        while not over.is_set():
            pids = children()
            signal_all(pids, signal.SIGSTOP)
            time.sleep(STOP)
            signal_all(pids, signal.SIGCONT)
            time.sleep(RUN)

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    try:
        yield
    finally:
        over.set()
        thread.join()


class Daemon:
    """The daemon of the tool in `prefix`: its real process, and the seams an update hands it over with."""

    def __init__(self, prefix: Path, folder: Path) -> None:
        self.python, self.log, self.marker = prefix / "bin/python", folder / "jobs.log", folder / "changing"
        self.library = next(prefix.glob("lib/python*/site-packages"))
        self.log.touch()
        self.processes: list[subprocess.Popen[bytes]] = []
        self.compiled_before_start: set[tuple[str, int]] = set()

    def start(self) -> None:
        for old in self.processes:
            old.kill()
            old.wait()
        self.compiled_before_start = self.compiled()
        self.processes.append(subprocess.Popen([self.python, "-I", "-c", DAEMON, self.log, self.marker]))

    def compiled(self) -> set[tuple[str, int]]:
        """Every compiled module of hz, with its inode: a module compiled again is another file."""
        return {(path.name, path.stat().st_ino) for path in self.library.glob("heinzel/__pycache__/*.pyc")}

    def jobs(self, pid: int) -> list[tuple[str, float]]:
        rows = [line.split() for line in self.log.read_text().splitlines()]
        return [(row[1], float(row[2])) for row in rows if row[0] == str(pid) and len(row) == 3]

    def first_job(self) -> tuple[str, float]:
        """The version and time of the first job of the process started last."""
        process, deadline = self.processes[-1], time.monotonic() + scaled(60)
        while not (jobs := self.jobs(process.pid)):
            assert process.poll() is None, "the daemon ended"
            assert time.monotonic() < deadline, "the daemon runs no job"
            time.sleep(scaled(0.02))
        return jobs[0]

    def pause(self) -> float:
        """Seconds from the last job of the process before to the first of the one started last."""
        return self.first_job()[1] - self.jobs(self.processes[-2].pid)[-1][1]

    def close(self) -> None:
        for process in self.processes:
            process.kill()
            process.wait()

    # DaemonInstallationLifecycle.mutation and its scope
    def mutation(self, checkpoint, rollback_identity):
        @contextmanager
        def guard():
            self.marker.touch()
            self.checkpoint_matched = checkpoint()
            yield self
            self.marker.unlink()

        return guard()

    def capture(self) -> DaemonHandoverPlan:
        return DaemonHandoverPlan(active=True, platform="darwin", unit_signature="unit")

    def record_added(self, _constraints: tuple[str, ...], _options: object) -> None:
        pass

    def verified_complete(self, _generation: str) -> None:
        pass

    def abort_unchanged(self) -> None:
        pass

    def request(self, _plan: DaemonHandoverPlan) -> DaemonHandoverRequest:
        self.start()  # the service manager starts it at once; it runs nothing before the change is complete
        return DaemonHandoverRequest(requested=True, reason="kickstart", request_id="e" * 64)

    def observation(self, request_id: str) -> DaemonHandoverObservation:
        return DaemonHandoverObservation(request_id, self.first_job()[0], "f" * 64, (), "now", "unit", "unit")


class Tool:
    def __init__(self, installation: Installation, daemon: Daemon, folder: Path) -> None:
        self.installation, self.daemon, self.folder = installation, daemon, folder

    def update(self, *, starts: bool = True):
        now = datetime.now(UTC) + timedelta(days=1)
        service = UpdateService(
            self.installation,
            None,  # type: ignore[arg-type] - no release source is asked
            lifecycle=self.daemon,  # type: ignore[arg-type] - what an update uses of it
            home=self.folder / "home",
        )
        return service.apply_announced(
            Announcement("2.0.0", {}, exclude_newer=now, exclude_newer_core=now),
            current="1.0.0",
            folder=self.folder / "state",
            trial=lambda _version: starts,
        )


@pytest.fixture
def tool(tmp_path, monkeypatch):
    """hz 1.0.0, installed by real uv, with its daemon at work; 2.0.0 is published."""
    root = tmp_path.resolve()
    wheels = root / "wheels"
    wheels.mkdir()
    big_release(wheels, "1.0.0")
    for variable, folder in [("UV_TOOL_DIR", "tools"), ("UV_TOOL_BIN_DIR", "bin"), ("UV_CACHE_DIR", "cache")]:
        monkeypatch.setenv(variable, str(root / folder))
    monkeypatch.setenv("UV_NO_CONFIG", "1")
    monkeypatch.delenv("UV_EXCLUDE_NEWER", raising=False)
    monkeypatch.setattr("sys.dont_write_bytecode", False)  # as in an installed hz, whatever runs the tests
    receipt = root / "tools/heinzel/uv-receipt.toml"

    def runner(command, environment=None):
        installs = command[1:3] in (["tool", "install"], ["pip", "compile"])
        result = _run([*command, *(["--no-index", "--find-links", str(wheels)] if installs else [])], environment)
        if receipt.is_file():
            text = receipt.read_text()
            for line in ("no-index = true\n", f'find-links = ["{wheels.as_uri()}"]\n'):
                text = text.replace(line, "")
            receipt.write_text(text.replace("\n[tool.options]\n\n", "\n"))
        return result

    first = runner(["uv", "tool", "install", "--python", private_python(tmp_path), "heinzel"])
    assert first.returncode == 0, first.stderr
    receipt.write_text(receipt.read_text().replace("\n[tool.options]\n", "\n").rstrip("\n") + "\n")
    installation = Installation(Progress(), prefix=receipt.parent, uv=shutil.which("uv"), runner=runner)
    installation.record_startup_state(expected=installation.startup_fingerprint())
    installation.compile_lists = root / "hz-state/compile-ahead"
    big_release(wheels, "2.0.0")
    daemon = Daemon(receipt.parent, root)
    daemon.start()
    try:
        daemon.first_job()
        yield Tool(installation, daemon, root)
    finally:
        daemon.close()


def test_the_new_daemon_runs_its_first_job_soon_and_compiles_nothing(tool):
    with slowed():
        result = tool.update()
        pause = tool.daemon.pause()
    print(f"pause: {pause:.1f} s")  # noqa: T201 - shown with a failure
    assert result.updated, result.message
    assert tool.daemon.first_job()[0] == "2.0.0"
    assert len(tool.daemon.compiled_before_start) == MODULES + 2 + 1  # one module is new in this version
    assert tool.daemon.compiled() == tool.daemon.compiled_before_start
    assert pause < scaled(PAUSE)


def test_the_daemon_of_a_version_put_back_compiles_nothing_either(tool):
    with slowed():
        result = tool.update(starts=False)
        pause = tool.daemon.pause()
    assert (result.updated, result.restored) == (False, True), result.message
    assert tool.daemon.first_job()[0] == "1.0.0"
    assert len(tool.daemon.compiled_before_start) == MODULES + 1 + 1
    assert tool.daemon.compiled() == tool.daemon.compiled_before_start
    assert pause < scaled(PAUSE)


def test_what_uv_itself_puts_back_is_compiled_as_well(tool):
    installation = tool.installation
    restore = installation.tool_install_command("heinzel==1.0.0", [], original=True)
    assert installation.attempt(restore, "Restoring hz 1.0.0", recovery=True).returncode == 0
    tool.daemon.start()
    assert tool.daemon.first_job()[0] == "1.0.0"
    assert len(tool.daemon.compiled_before_start) == MODULES + 1 + 1
    assert tool.daemon.compiled() == tool.daemon.compiled_before_start


def test_the_modules_the_web_server_had_compiled_are_compiled_where_it_looks_for_them(tool):
    cache = web_cache(tool.folder / "hz-cache")
    part = "heinzel/part7.py"
    source = tool.daemon.library / part
    look = [tool.daemon.python, "-I", "-X", f"pycache_prefix={cache}", "-c", "import heinzel.part7"]
    subprocess.run(look, check=True, timeout=scaled(60))
    kept = cache / source.parent.relative_to("/")
    (before,) = kept.glob("part7.*.pyc")
    was = before.stat().st_ino
    tool.installation.web_bytecode = cache
    assert tool.update().updated
    names = {path.name.split(".")[0] for path in kept.glob("*.pyc")}
    assert names == {"__init__", "part7", f"part{MODULES + 1}"}  # what it had, and what is new: nothing else
    assert before.stat().st_ino != was
    now = before.stat().st_ino
    subprocess.run(look, check=True, timeout=scaled(60))
    assert before.stat().st_ino == now


def test_an_update_goes_on_when_compiling_takes_too_long(tool, monkeypatch, caplog):
    short = partial(_compile_ahead.compile_ahead, seconds=0.0)
    monkeypatch.setattr(_tool_commands, "compile_ahead", short)
    with caplog.at_level(logging.INFO, logger="heinzel"):
        assert tool.update().updated
    assert environment_versions(tool.installation.prefix)["heinzel"] == "2.0.0"
    (event,) = [record for record in caplog.records if record.getMessage() == "install.modules.compiled"]
    assert event.__dict__["outcome"] == "stopped", json.dumps(event.__dict__, default=str)
    assert tool.daemon.first_job()[0] == "2.0.0"
