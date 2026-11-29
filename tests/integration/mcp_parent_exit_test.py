"""An owned MCP server ends when its parent does (ADR 0175, 4pih.3): `--exit-with-stdin` watches the parent's pipe.

The desktop app keeps the server's stdin open; when the app quits, crashes or is killed, the pipe ends and the server
shuts down, so no server is left holding a valid token after its owner is gone.
"""

import os
import signal
import socket
import subprocess
import sys
import threading
import time

import pytest

from heinzel.heads import _compose_owned
from heinzel.testing import scaled

pytestmark = pytest.mark.integration


def test_the_watch_asks_this_process_to_stop_once_its_stdin_ends():
    read, write = os.pipe()
    sent: list[tuple[int, int]] = []
    done = threading.Event()

    def kill(pid: int, number: int) -> None:
        sent.append((pid, number))
        done.set()

    try:
        _compose_owned.watch_parent(read, kill=kill)
        os.write(write, b"ignored")
        time.sleep(scaled(0.1))
        assert sent == []
        os.close(write)
        assert done.wait(scaled(5))
    finally:
        os.close(read)
    assert sent == [(os.getpid(), signal.SIGINT)]


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def test_a_real_server_ends_when_its_parent_pipe_closes(tmp_path):
    port = free_port()
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "HZ_CONFIG_HOME": str(tmp_path / "config"),
        "HZ_PLUGINS_ENABLED": "false",
        "HZ_UPDATE_CHECK": "false",
        "HZ_AUTO_UPDATE": "false",
    }
    subprocess.run(
        [
            sys.executable,
            "-m",
            "heinzel",
            "system",
            "serve",
            "mcp-token",
            "create",
            "--actor",
            "fixture",
            "--scope",
            "read",
        ],
        env=env,
        cwd=tmp_path,
        check=True,
        capture_output=True,
        timeout=scaled(60),
    )
    words = ["system", "serve", "mcp", "--transport", "streamable-http", "--port", str(port), "--exit-with-stdin"]
    server = subprocess.Popen(
        [sys.executable, "-m", "heinzel", *words],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=env,
        cwd=tmp_path,
    )
    try:
        deadline = time.monotonic() + 60
        listening = False
        while time.monotonic() < deadline and server.poll() is None and not listening:
            with socket.socket() as probe:
                listening = probe.connect_ex(("127.0.0.1", port)) == 0
            time.sleep(scaled(0.2))
        assert listening, (
            server.stderr.read().decode() if server.poll() is not None and server.stderr else "no listener"
        )
        assert server.stdin is not None
        server.stdin.close()
        assert server.wait(timeout=scaled(30)) in {0, 130}  # a normal Ctrl-C stop, not a kill
        with socket.socket() as probe:
            assert probe.connect_ex(("127.0.0.1", port)) != 0
    finally:
        if server.poll() is None:
            server.kill()
            server.wait(scaled(10))
        if server.stderr is not None:
            server.stderr.close()
