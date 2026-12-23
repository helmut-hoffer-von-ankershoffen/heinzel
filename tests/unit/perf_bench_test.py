"""scripts/perf_bench.py measures hz without the caller's secrets, tools or network."""

import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from scripts import perf_bench

    return perf_bench


SECRET = (
    "SSH_AUTH_SOCK",
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_MESSAGING_SOCKET",
    "CLAUDE_CODE_MESSAGING_TOKEN",
    "CLAUDE_CONFIG_DIR",
    "CODEX_HOME",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "HZ_CREDENTIAL_GITHUB_TOKEN",
    "HZ_CONFIG",
    "PYTHONPATH",
    "SOMETHING_NEW",
)


def test_a_variant_gets_no_token_socket_or_tool_home_of_the_caller(bench, tmp_path, monkeypatch):
    for name in SECRET:
        monkeypatch.setenv(name, "the-callers-own")
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", "/the-callers-own")
    environment = bench.sandbox(tmp_path)
    assert not set(SECRET) & set(environment)
    assert not [name for name, value in environment.items() if "the-callers-own" in value]
    assert environment["LC_ALL"] == "C.UTF-8"
    assert environment["HZ_DESKTOP_ISOLATED"] == "1"
    folders = [name for name in environment if name in bench.FOLDERS or name.startswith("XDG_") or name == "HOME"]
    assert len(folders) == len(bench.FOLDERS) + 5
    assert all(Path(environment[name]).is_relative_to(tmp_path) for name in folders)


def test_real_tools_need_the_flag_where_no_wall_exists(bench, monkeypatch):
    monkeypatch.setattr(bench.sys, "platform", "linux")
    with pytest.raises(SystemExit, match="--with-real-tools"):
        bench.command("/somewhere/bin/hz", real_tools=False)
    assert bench.command("/somewhere/bin/hz", real_tools=True) == ("/somewhere/bin/hz",)


@pytest.mark.skipif(sys.platform != "darwin", reason="sandbox-exec is macOS only")
def test_the_wall_hides_other_tools_and_the_network_from_the_variant(bench, tmp_path, monkeypatch):
    tools = tmp_path.resolve() / "homebrew"
    tools.mkdir()
    elsewhere = tmp_path.resolve() / "elsewhere"
    elsewhere.mkdir()
    for tool in (tools / "gh", elsewhere / "claude"):
        tool.write_text("#!/bin/sh\nexit 0\n")
        tool.chmod(0o755)
        assert subprocess.run([tool], check=False, timeout=process_hang()).returncode == 0  # it runs without the wall
    monkeypatch.setattr(bench, "TOOL_FOLDERS", (str(tools),))
    home = tmp_path.resolve() / "home"
    mine = home / "variant"
    mine.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    code = f"""
import json, os, shutil, socket, subprocess, sys
def runs(path):
    try:
        return subprocess.run([path, "ok"], capture_output=True).returncode == 0
    except OSError:
        return False
def writes(folder):
    try:
        open(os.path.join(folder, "written"), "w").close()
    except OSError:
        return False
    return True
def connects(address, family=socket.AF_INET):
    with socket.socket(family) as s:
        s.settimeout({scaled(5)})
        try:
            s.connect(address)
        except OSError:
            return False
        return True
port = int(sys.argv[1])
print(json.dumps({{
    "found": shutil.which("gh", path={str(tools)!r}), "gh": runs({str(tools / "gh")!r}),
    "claude": runs({str(elsewhere / "claude")!r}), "osascript": runs("/usr/bin/osascript"),
    "echo": runs("/bin/echo"), "home": writes({str(home)!r}), "own": writes({str(mine)!r}),
    "elsewhere": writes({str(elsewhere)!r}),
    "loopback": connects(("127.0.0.1", port)), "outside": connects(("192.0.2.1", 80)),
}}))
"""
    own = (Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve(), mine)
    with socket.create_server(("127.0.0.1", 0)) as server:
        found = subprocess.run(
            ["/usr/bin/sandbox-exec", "-p", bench.wall(own), sys.executable, "-I", "-c", code,
             str(server.getsockname()[1])],
            capture_output=True, text=True, check=False, timeout=scaled(30),
        )  # fmt: skip
    assert found.returncode == 0, found.stderr
    assert json.loads(found.stdout) == {
        "found": None,
        "gh": False,
        "claude": False,
        "osascript": False,
        "echo": True,
        "home": False,
        "own": True,
        "elsewhere": True,
        "loopback": True,
        "outside": False,
    }


@pytest.mark.parametrize(
    ("home", "refused"),
    [("tools/bin", True), ("tools/opt/python@3.15/bin", True), ("bin", True), ("uv/cpython/bin", False)],
)
def test_a_python_among_other_tools_would_open_the_wall_and_is_refused(bench, tmp_path, monkeypatch, home, refused):
    root = tmp_path.resolve()
    monkeypatch.setattr(bench, "TOOL_FOLDERS", (str(root / "tools"),))
    script = root / "venv" / "bin" / "hz"
    for folder in (script.parent, root / home):
        folder.mkdir(parents=True)
    script.write_text("")
    (root / "venv" / "pyvenv.cfg").write_text(f"home = {root / home}\nversion_info = 3.15.1\n")
    if refused:
        with pytest.raises(SystemExit, match="Python of uv"):
            bench.own_folders(script)
    else:
        assert bench.own_folders(script) == (root / "venv", root / "uv" / "cpython")


def test_a_server_that_ignores_the_stop_signal_is_killed(bench, tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "STOP_SECONDS", 0)
    code = (
        "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('up', flush=True); time.sleep(600)"
    )
    log = tmp_path / "log"
    server = bench.Server((sys.executable, "-I", "-c", code), (), {"HOME": str(tmp_path)}, log)
    while "up" not in log.read_text():
        assert server.process.poll() is None
        time.sleep(scaled(0.01))
    server.stop()
    assert server.process.returncode < 0
