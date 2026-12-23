"""How a trial start ends with a real process (ADR 0116): its exit, its error output, a slow answer, a slow start."""

import subprocess
import sys
import time
from pathlib import Path

import pytest

from heinzel.modules.system.updater import _trial
from heinzel.testing import scaled

pytestmark = pytest.mark.integration

SLOW_SERVER = """
import http.server, json, socketserver, sys, time
begun, asked = time.monotonic(), []
while time.monotonic() - begun < float(sys.argv[1]):
    pass  # it works, as an import does
class Lifecycle(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        asked.append(1)
        if len(asked) == 1:
            time.sleep(float(sys.argv[2]))
        self.send_response(503 if len(asked) == 2 else 200)
        self.end_headers()
        self.wfile.write(json.dumps({"version": "9.9.9"}).encode())
    def log_message(self, *_):
        pass
server = socketserver.TCPServer(("127.0.0.1", 0), Lifecycle)
print("starting", flush=True)
print(f"http://127.0.0.1:{server.server_address[1]}/#token=t", flush=True)
try:
    server.serve_forever()
except KeyboardInterrupt:
    pass
"""


@pytest.fixture(autouse=True)
def _own_configuration(tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path / "config"))


def trial(tmp_path, source, *arguments, **limits):
    script = tmp_path / "trial.py"
    script.write_text(source)
    return _trial.trial_start("9.9.9", command=[sys.executable, "-I", "-S", str(script), *arguments], **limits)


def test_a_server_that_works_for_a_while_and_answers_late_has_started(tmp_path, monkeypatch):
    monkeypatch.setattr(_trial, "ANSWER_SECONDS", 0.5)
    found = trial(tmp_path, SLOW_SERVER, "2", "1.5", timeout=scaled(60))
    assert found.outcome == "started"
    assert found.cpu_seconds > 0.5
    assert found.seconds >= 2
    assert (found.error, found.where) == (None, [])


def test_one_that_ends_by_itself_is_broken_and_says_why(tmp_path):
    found = trial(tmp_path, "import sys\nsys.exit(3)\n", timeout=scaled(60))
    assert (found.outcome, found.exit_code, found.broken) == ("ended", 3, True)
    found = trial(tmp_path, "raise ValueError('/Users/anna/a letter.txt')\n", timeout=scaled(60))
    assert (found.outcome, found.exit_code, found.error) == ("ended", 1, "ValueError")
    assert "anna" not in found.model_dump_json()


def test_one_that_never_gets_ready_is_slow_and_gone_afterwards(tmp_path):
    source = (
        "import os, pathlib, sys\n"
        "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))\n"
        "print('still loading', file=sys.stderr, flush=True)\n"
        "while True: pass\n"
    )
    seen = tmp_path / "pid"
    found = trial(tmp_path, source, str(seen), timeout=scaled(3))
    assert (found.outcome, found.broken) == ("slow", False)
    assert found.cpu_seconds > 0
    assert found.load is not None
    assert found.error is None  # the KeyboardInterrupt that ended it is ours
    assert (
        subprocess.run(["ps", "-p", seen.read_text()], capture_output=True, check=False, timeout=scaled(10)).returncode
        != 0
    )


def test_one_that_waits_for_nothing_has_stalled(tmp_path):
    found = trial(tmp_path, "import time\ntime.sleep(600)\n", timeout=scaled(120), stall=scaled(3))
    assert (found.outcome, found.broken) == ("stalled", False)
    assert found.seconds < scaled(60)


def test_a_tool_folder_without_python_is_broken_and_no_room_for_a_trial_is_not(tmp_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(_trial.sys, "executable", str(tmp_path / "gone"))
        found = _trial.trial_start("9.9.9", command=["hz"])
        assert (found.outcome, found.broken) == ("missing", True)

    def full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(_trial, "copy_configuration", full)
    found = _trial.trial_start("9.9.9", command=["hz"])
    assert (found.outcome, found.broken) == ("unprepared", False)
    assert found.error == "OSError ENOSPC"


def test_the_processor_time_of_what_it_started_counts(tmp_path):
    busy = "import time\nend = time.monotonic() + 600\nwhile time.monotonic() < end: pass\n"
    source = f"import subprocess, sys\nsubprocess.run([sys.executable, '-I', '-S', '-c', {busy!r}])\n"
    with subprocess.Popen([sys.executable, "-I", "-S", "-c", source], start_new_session=True) as parent:
        try:
            deadline = time.monotonic() + scaled(30)
            while (_trial.cpu_seconds(parent.pid) or 0) < 1 and time.monotonic() < deadline:
                time.sleep(scaled(0.1))
            assert _trial.cpu_seconds(parent.pid) >= 1
        finally:
            _trial._stop(parent)


@pytest.mark.parametrize(
    ("error", "said"),
    [
        ("OSError(28, 'full')", "OSError ENOSPC"),
        ("OSError(24, 'files')", "OSError EMFILE"),
        ("TimeoutError()", "TimeoutError"),
        ("MemoryError()", "MemoryError"),
    ],
)
def test_one_that_lacked_room_or_time_is_not_broken(tmp_path, error, said):
    found = trial(tmp_path, f"raise {error}\n", timeout=scaled(60))
    assert (found.outcome, found.broken, found.exit_code, found.error) == ("starved", False, 1, said)


@pytest.mark.parametrize("line", ["220 mail.example.org ESMTP", "HTTP/1.1 " + "x" * 70_000])
def test_a_server_that_does_not_speak_http_is_a_wrong_answer(tmp_path, line):
    source = (
        "import socket, sys\n"
        "server = socket.create_server(('127.0.0.1', 0))\n"
        "print(f'http://127.0.0.1:{server.getsockname()[1]}/#token=t', flush=True)\n"
        "while True:\n"
        "    peer, _ = server.accept()\n"
        "    peer.recv(4096)\n"
        f"    peer.sendall({line!r}.encode() + b'\\r\\n\\r\\n')\n"
        "    peer.close()\n"
    )
    found = trial(tmp_path, source, timeout=scaled(60))
    assert (found.outcome, found.broken) == ("wrong-answer", True)


@pytest.mark.parametrize("before", [0, 4060, 4090, 600_000])
def test_an_output_nobody_can_decode_or_without_an_end_does_not_hold_it_up(tmp_path, before):
    """Both outputs share one pipe, and the link may come right after a half line, or be read in two parts."""
    source = SLOW_SERVER.replace(
        'print("starting", flush=True)',
        f"sys.stderr.buffer.write(b'\\xff' * {before}); sys.stderr.flush()",
    )
    assert trial(tmp_path, source, "0", "0", timeout=scaled(60)).outcome == "started"


def test_the_trial_ends_with_the_updater_that_started_it(tmp_path):
    """`kill -9` during a trial left the new server running, and its folder with a copy of the configuration."""
    seen = tmp_path / "seen"
    server = (
        "import os, pathlib, time\n"
        f"pathlib.Path({str(seen)!r}).write_text(str(os.getpid()) + ' ' + os.environ['HZ_CONFIG_HOME'])\n"
        "time.sleep(600)\n"
    )
    updater = (
        "import sys\n"
        "from heinzel.modules.system.updater._trial import trial_start\n"
        f"trial_start('9.9.9', command=[sys.executable, '-I', '-S', '-c', {server!r}])\n"
    )
    with subprocess.Popen([sys.executable, "-c", updater], start_new_session=True) as process:
        deadline = time.monotonic() + scaled(60)
        while not (seen.is_file() and seen.read_text()) and time.monotonic() < deadline:
            time.sleep(scaled(0.05))
        pid, config = seen.read_text().split(" ", 1)
        assert Path(config).is_dir()
        process.kill()
    while time.monotonic() < deadline and (alive(pid) or Path(config).parent.exists()):
        time.sleep(scaled(0.05))
    assert not alive(pid)
    assert not Path(config).parent.exists()


def alive(pid):
    return subprocess.run(["ps", "-p", pid], capture_output=True, check=False, timeout=scaled(10)).returncode == 0
