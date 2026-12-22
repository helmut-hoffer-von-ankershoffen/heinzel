"""How a trial start ends with a real process (ADR 0116): its exit, its error output, a slow answer, a slow start."""

import subprocess
import sys
import time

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
    assert found.errors == []


def test_one_that_ends_by_itself_is_broken_and_says_why(tmp_path):
    source = "import sys\nprint('ValueError: no such port', file=sys.stderr)\nsys.exit(3)\n"
    found = trial(tmp_path, source, timeout=scaled(60))
    assert (found.outcome, found.exit_code, found.broken) == ("ended", 3, True)
    assert found.errors == ["ValueError: no such port"]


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
    assert "Traceback" in "\n".join(found.errors) or "still loading" in found.errors
    assert subprocess.run(["ps", "-p", seen.read_text()], capture_output=True, check=False).returncode != 0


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
    assert "No space left on device" in found.errors[0]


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
