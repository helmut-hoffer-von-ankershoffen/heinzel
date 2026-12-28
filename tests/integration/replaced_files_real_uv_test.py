"""What `hz system update` and a running web server still load after real uv has replaced the files they run from.

The running hz is a real one, in a temporary uv tool: this source tree, and the published 0.9.99rc33. Python loads a
module at its first use, so whatever the rest of the command uses for the first time comes from the new version's files.
"""

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import time
import zipfile
from pathlib import Path

import httpx
import pytest

from heinzel import HeinzelError, Progress
from heinzel.services.install import _installation_continuity
from heinzel.services.install._installation import Installation
from heinzel.services.install._replaced_files import UPDATING
from heinzel.testing import scaled
from tests.integration.auto_update_real_uv_test import needs_uv, private_python  # noqa: F401 - fixture

pytestmark = [pytest.mark.integration, pytest.mark.timeout(120)]

ROOT = Path(__file__).resolve().parents[2]
RECORDER = ROOT / "tests/fixtures/after_swap.py"
ANSWERS = 'import sys\n\nprint("hz 2.0.0" if "--version" in sys.argv else "[]")\n'
"""All a version without any module answers: what an update asks a newly installed hz in a process of its own."""


def tree_wheel(folder: Path, version: str, root: Path, *, without: str = "") -> Path:
    """The hz in `root` as a wheel of `version`. It has no dependencies: its first line finds those of this test run.

    hz refuses to update a tool with a path file (`.pth`), so none can name them. `without` is a file it lacks.
    """
    dist = f"heinzel-{version}"
    paths = [root / "_heinzel_launcher.py", *sorted((root / "heinzel").rglob("*"))]
    left_out = {"static", "__pycache__"}  # the built web app is large, and no command reads it
    files = {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in paths
        if path.is_file() and not left_out & set(path.relative_to(root).parts)
    }
    files.pop(without, None)
    files["heinzel/heads/web/static/index.html"] = b"<!doctype html><title>hz</title>"
    dependencies = f"import sys; sys.path.append({sysconfig.get_path('purelib')!r})\n"
    files["heinzel/__init__.py"] = dependencies.encode() + files["heinzel/__init__.py"]
    files[f"{dist}.dist-info/METADATA"] = f"Metadata-Version: 2.1\nName: heinzel\nVersion: {version}\n".encode()
    files[f"{dist}.dist-info/WHEEL"] = (
        b"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    )
    files[f"{dist}.dist-info/entry_points.txt"] = b"[console_scripts]\nhz = _heinzel_launcher:cli\n"
    record = [
        f"{name},sha256={base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()},{len(data)}"
        for name, data in files.items()
    ]
    files[f"{dist}.dist-info/RECORD"] = "\n".join([*record, f"{dist}.dist-info/RECORD,,\n"]).encode()
    built = folder / f"{dist}-py3-none-any.whl"
    with zipfile.ZipFile(built, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return built


@pytest.fixture
def environment(tmp_path) -> dict[str, str]:
    """A home of its own, with uv's folders in it; nothing of the person's settings or of another uv tool."""
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    path = os.pathsep.join([str(tmp_path / "bin"), str(Path(shutil.which("uv") or "uv").parent), "/usr/bin", "/bin"])
    return {
        "HOME": str(home),
        "PATH": path,
        "UV_NO_CONFIG": "1",
        "UV_TOOL_DIR": str(tmp_path / "tools"),
        "UV_TOOL_BIN_DIR": str(tmp_path / "bin"),
        "UV_CACHE_DIR": str(tmp_path / "cache"),
        "HZ_PLUGINS_ENABLED": "false",
        "HZ_UPDATE_CHECK": "false",
        "NO_COLOR": "1",
    }


@pytest.fixture(scope="session")
def python(tmp_path_factory) -> str:
    """A Python uv tools may use, of this test run's minor version: the dependencies are this run's own."""
    base = tmp_path_factory.getbasetemp()
    shared = base.parent if "PYTEST_XDIST_WORKER" in os.environ else base
    return private_python(shared, f"{sys.version_info.major}.{sys.version_info.minor}")


def install(environment: dict[str, str], python: str, built: Path) -> None:
    """Put the wheel `built` in place as the uv tool, as a process other than a running hz does."""
    installed = subprocess.run(
        ["uv", "tool", "install", "-q", "--force", "--python", python, str(built)],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(60),
    )
    assert installed.returncode == 0, installed.stderr


def update(tmp_path: Path, environment: dict[str, str], python: str, running: Path, to: Path) -> dict[str, object]:
    """Install the wheel `running` as a uv tool; let that hz update itself to the wheel `to`. What was recorded."""
    install(environment, python, running)
    record = tmp_path / "record.json"
    tool = tmp_path / "tools/heinzel/bin/python"
    done = subprocess.run(
        [tool, "-I", RECORDER, record, "system", "update", "--source", to, "--no-desktop-app"],
        env=environment,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(100),
    )
    assert record.is_file(), done.stdout + done.stderr
    result = json.loads(record.read_text())
    assert result["code"] == 0, done.stdout + done.stderr
    assert result["replaced"] == 1, done.stdout + done.stderr
    return result


def test_the_update_command_loads_nothing_of_hz_after_the_files_were_replaced(tmp_path, environment, python):
    """The new version here has none of the running one's modules, so one loaded late could only fail."""
    bare = tmp_path / "bare"
    (bare / "heinzel").mkdir(parents=True)
    (bare / "heinzel/__init__.py").touch()
    (bare / "heinzel/__main__.py").write_text(ANSWERS)
    (bare / "_heinzel_launcher.py").write_text("def cli():\n    import heinzel.__main__\n")
    running = tree_wheel(tmp_path, "1.0.0", ROOT / "src")
    result = update(tmp_path, environment, python, running, tree_wheel(tmp_path, "2.0.0", bare))
    assert result["after"] == []


# The version a running hz asks for again and again --------------------------------------------------------------------


def test_what_uv_changes_is_read_again_by_the_next_question_and_nothing_else(
    tmp_path, environment, python, monkeypatch
):
    """Whatever uv leaves behind: the same version once more, another one, or a tool it was stopped at."""
    monkeypatch.setattr(_installation_continuity, "_SETTLE_NS", 0)  # else the first two seconds read every time
    reads, whole = [], _installation_continuity._snapshot
    monkeypatch.setattr(_installation_continuity, "_snapshot", lambda *a, **o: reads.append(1) or whole(*a, **o))
    one, two = (tree_wheel(tmp_path, version, ROOT / "src") for version in ("1.0.0", "2.0.0"))
    install(environment, python, one)
    prefix = (tmp_path / "tools/heinzel").resolve()
    tool = Installation(Progress(), prefix=prefix, uv="unused")

    def asked() -> tuple[str, bool]:
        """What it says, and whether it read the files for that."""
        reads.clear()
        return tool.checked_core_version(), bool(reads)

    assert [asked() for _ in range(3)] == [("1.0.0", True), ("1.0.0", False), ("1.0.0", False)]
    install(environment, python, one)
    assert [asked() for _ in range(2)] == [("1.0.0", True), ("1.0.0", False)]
    install(environment, python, two)
    assert [asked() for _ in range(2)] == [("2.0.0", True), ("2.0.0", False)]
    [site] = (prefix / "lib").glob("python*/site-packages")
    (site / "heinzel/modules/graph/_build.py").unlink()
    assert asked() == ("2.0.0", True)
    with zipfile.ZipFile(one) as archive:
        archive.extractall(site, [name for name in archive.namelist() if name.startswith("heinzel-1.0.0.dist-info/")])
    with pytest.raises(HeinzelError, match="cannot be safely observed"):
        tool.checked_core_version()


# The web server, whose files another process replaces ----------------------------------------------------------------

NO_LAUNCHCTL = '(version 1)(allow default)(deny process-exec (literal "/bin/launchctl"))'
NO_MANAGER = ["/usr/bin/sandbox-exec", "-p", NO_LAUNCHCTL]
"""On a Mac nothing here reaches the service manager, where the person's own hz is registered."""


@pytest.fixture
def server(tmp_path, environment, python):
    """`hz ui serve` of this tree as version 1.0.0, automatic updates off; a function that asks its API."""
    install(environment, python, tree_wheel(tmp_path, "1.0.0", ROOT / "src"))
    printed = tmp_path / "printed"
    command = [tmp_path / "bin/hz", "ui", "serve", "--port", "0", "--no-browser"]
    with printed.open("w") as out:
        process = subprocess.Popen(
            [*(NO_MANAGER if sys.platform == "darwin" else []), *command],
            env=environment | {"HZ_AUTO_UPDATE": "false"},
            cwd=tmp_path,
            stdout=out,
            stderr=subprocess.STDOUT,
        )

    def ask(path: str) -> tuple[int, dict[str, object]]:
        link = next(word for word in printed.read_text().split() if "#token=" in word)  # a notice may stand before it
        base, _, fragment = link.partition("/#token=")
        headers = {"Authorization": f"Bearer {fragment.split('&')[0]}"}
        answer = httpx.get(base + path, headers=headers, timeout=scaled(20))
        return answer.status_code, answer.json()

    try:
        until(lambda: "#token=" in printed.read_text(), printed.read_text)
        yield ask
    finally:
        process.terminate()
        process.wait(timeout=scaled(20))


def until(done, told, *, seconds: float = 30) -> None:
    deadline = time.monotonic() + scaled(seconds)
    while not done():
        assert time.monotonic() < deadline, told()
        time.sleep(scaled(0.1))


def version_of(server) -> str | None:
    """The version that answers; None when the restart cuts the question off, which a browser asks again."""
    try:
        return server("/api/lifecycle")[1]["version"]
    except httpx.TransportError:
        return None


@pytest.fixture
def told(tmp_path):
    """What the server's updater wrote, for a test that waits in vain."""
    return lambda: "\n".join(log.read_text() for log in (tmp_path / "home").rglob("auto-update.log"))


def test_a_server_that_misses_a_file_of_the_new_version_says_so_and_restarts_into_it(
    server, told, tmp_path, environment, python
):
    assert server("/api/lifecycle")[1]["version"] == "1.0.0"
    lacking = tree_wheel(tmp_path, "2.0.0", ROOT / "src", without="heinzel/modules/graph/_build.py")
    install(environment, python, lacking)
    assert server("/api/graph") == (503, {"error": UPDATING})  # the first use of the file that is gone
    until(lambda: version_of(server) == "2.0.0", told)


def test_a_server_never_restarts_into_a_half_replaced_tool(server, told, tmp_path):
    """uv was stopped once the new version was recorded, and before its package was there."""
    before = server("/api/lifecycle")[1]
    new = tree_wheel(tmp_path, "2.0.0", ROOT / "src")
    [site] = (tmp_path / "tools/heinzel/lib").glob("python*/site-packages")
    shutil.rmtree(site / "heinzel")
    shutil.rmtree(site / "heinzel-1.0.0.dist-info")
    with zipfile.ZipFile(new) as archive:
        archive.extractall(site, [name for name in archive.namelist() if name.startswith("heinzel-2.0.0.dist-info/")])
    for _ in range(12):  # a restart into this came within two seconds
        assert server("/api/graph") == (503, {"error": UPDATING})
        assert server("/api/lifecycle")[1] == before
        time.sleep(scaled(1))
    with zipfile.ZipFile(new) as archive:
        archive.extractall(site)
    until(lambda: version_of(server) == "2.0.0", told)


# The daemon, whose files another process replaces ---------------------------------------------------------------------

LATE = """
import sys
from heinzel.modules.system.daemon._resident import RESUME_REQUESTS, ResidentService
from heinzel.heads.cli import main

consume = ResidentService._consume_resume_requests

def late(self, scheduler):
    if (self.state_dir / RESUME_REQUESTS).exists():
        import heinzel.modules.graph._build
    return consume(self, scheduler)

ResidentService._consume_resume_requests = late
sys.argv = ["hz", "system", "daemon", "serve", "--foreground"]
main()
"""
"""The daemon, which here needs a part of hz for the first time when a person lets a stopped job run again."""


def test_a_daemon_that_misses_a_file_ends_and_the_new_hz_comes_back(tmp_path, environment, python):
    """The manager here starts it again whenever it ends, as launchd (`KeepAlive`) and systemd (`Restart=always`) do.

    The real launchd is not used: it runs the person's own daemon under the same label.
    """
    install(environment, python, tree_wheel(tmp_path, "1.0.0", ROOT / "src"))
    prefix = NO_MANAGER if sys.platform == "darwin" else []
    environment |= {"HZ_AUTO_UPDATE": "false", "HZ_SYSTEM_NOTIFY__NATIVE": "false"}
    log = tmp_path / "daemon.log"

    def start(*command: object) -> subprocess.Popen[bytes]:
        with log.open("a") as out:
            return subprocess.Popen(
                [*prefix, *map(str, command)], env=environment, cwd=tmp_path, stdout=out, stderr=subprocess.STDOUT
            )

    def beating() -> str | None:
        """The version of the daemon that runs now, as `hz system daemon status` reads it; None when it ended."""
        for found in (tmp_path / "home").rglob("daemon/heartbeat.json"):
            heartbeat = json.loads(found.read_text())
            return None if "stopped_at" in heartbeat else heartbeat["supervisor"]["version"]
        return None

    (tmp_path / "late.py").write_text(LATE)
    first = start(tmp_path / "tools/heinzel/bin/python", "-I", tmp_path / "late.py")
    second = None
    try:
        until(lambda: beating() == "1.0.0", log.read_text)
        lacking = tree_wheel(tmp_path, "2.0.0", ROOT / "src", without="heinzel/modules/graph/_build.py")
        install(environment, python, lacking)
        assert start(tmp_path / "bin/hz", "system", "daemon", "resume-job", "heinzel:prune").wait(scaled(30)) == 0
        until(lambda: first.poll() is not None, log.read_text)
        assert "was updated while this ran" in " ".join(log.read_text().split())
        second = start(tmp_path / "bin/hz", "system", "daemon", "serve", "--foreground")
        until(lambda: beating() == "2.0.0", log.read_text)
    finally:
        for process in filter(None, (first, second)):
            process.terminate()
            process.wait(timeout=scaled(30))


COMPILES = """
import sys, threading, time
from importlib.machinery import SourceFileLoader
from pathlib import Path

go, compiled = Path(sys.argv[1]), Path(sys.argv[2])
write = SourceFileLoader.set_data

def slowly(self, path, data, **options):
    if threading.current_thread().name != "late":
        return write(self, path, data, **options)
    compiled.touch()
    while Path(self.path).exists():
        time.sleep(0.0005)
    for _ in range(300):
        write(self, path, data, **options)
        time.sleep(0.001)

def late():
    while not go.exists():
        time.sleep(0.01)
    import heinzel.modules.graph._build

SourceFileLoader.set_data = slowly
threading.Thread(target=late, name="late", daemon=True).start()

from heinzel.heads.cli import main
sys.argv = ["hz", *sys.argv[3:]]
main()
"""
"""A server, which has just compiled a part of hz it needs for the first time when uv starts to empty the tool. It
writes that as Python does, which makes missing folders again, and goes on for a moment, as with several parts."""
HELLO = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "agent", "version": "1"}},
}


@pytest.mark.parametrize(
    ("arguments", "said"),
    [
        pytest.param(("system", "daemon", "serve", "--foreground"), None, id="daemon"),
        pytest.param(("ui", "serve", "--port", "0", "--no-browser"), "#token=", id="hz ui in a terminal"),
        pytest.param(("system", "serve", "mcp"), '"serverInfo"', id="MCP server of an agent"),
        pytest.param(("system", "serve", "api", "--port", "0"), "Uvicorn running", id="REST API"),
    ],
)
def test_a_server_that_compiles_is_never_in_the_way_of_a_typed_uv_command(
    tmp_path, environment, python, arguments, said
):
    """uv gave up half way, "Directory not empty", and left half a tool: hz's own updates ask uv again, a person can't
    know that (main's Mac lane, 23 December)."""
    install(environment, python, tree_wheel(tmp_path, "1.0.0", ROOT / "src"))
    prefix = NO_MANAGER if sys.platform == "darwin" else []
    environment |= {"HZ_AUTO_UPDATE": "false", "HZ_SYSTEM_NOTIFY__NATIVE": "false"}
    go, compiled, log = tmp_path / "go", tmp_path / "compiled", tmp_path / "daemon.log"
    new = tree_wheel(tmp_path, "2.0.0", ROOT / "src")
    (tmp_path / "compiles.py").write_text(COMPILES)
    command = [*prefix, tmp_path / "tools/heinzel/bin/python", "-I", tmp_path / "compiles.py", go, compiled, *arguments]
    with log.open("wb") as out:
        server = subprocess.Popen(
            command, env=environment, cwd=tmp_path, stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT
        )

    def serves() -> bool:
        if said is None:
            return any((tmp_path / "home").rglob("daemon/heartbeat.json"))
        return said in log.read_text()

    try:
        assert server.stdin is not None
        server.stdin.write(json.dumps(HELLO).encode() + b"\n")  # what an agent says first; the others don't read it
        server.stdin.flush()
        until(serves, log.read_text)
        go.touch()
        until(compiled.exists, log.read_text)
        install(environment, python, new)
        assert server.poll() is None  # it worked on meanwhile
    finally:
        server.terminate()
        server.communicate(timeout=scaled(30))
