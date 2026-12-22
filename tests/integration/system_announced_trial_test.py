"""The trial start of an announced update runs a real server process: an integration test (ADR 0116)."""

import errno
import json
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from heinzel.modules.system.updater import _trial as announced
from heinzel.testing import scaled

pytestmark = pytest.mark.integration

# The stand-in server starts as `python -I -S`: no site-packages to scan, which on a loaded macOS runner took the child
# longer to print its link than the unit test's 5 seconds (main run 41473262545). It needs only the standard library.
TRIAL_SERVER = """
import http.server, json, os, pathlib, socketserver, sys
for variable in ("HZ_STATE_DIR", "HZ_DATA_DIR", "HZ_CACHE_DIR", "HZ_LOG_DIR"):
    pathlib.Path(os.environ[variable], "written-by-the-trial").write_text("x")
config = pathlib.Path(os.environ["HZ_CONFIG_HOME"], "hz.toml")
config.write_text(config.read_text() + "written = true\\n")
pathlib.Path(sys.argv[1]).write_text(json.dumps(dict(os.environ)))

class Lifecycle(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"version": "9.9.9"}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

class LoopbackHTTPServer(http.server.HTTPServer):
    def server_bind(self):  # HTTPServer would ask DNS for a display name, which can stall for seconds on macOS
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

server = LoopbackHTTPServer(("127.0.0.1", 0), Lifecycle)
print(f"http://127.0.0.1:{server.server_port}/#token=t", flush=True)
try:
    server.serve_forever()
except KeyboardInterrupt:
    pass
"""


def test_a_trial_start_runs_on_throwaway_folders_and_leaves_the_live_ones_untouched(tmp_path, monkeypatch):
    live = {name: tmp_path / "live" / name for name in ("config", "state", "data", "cache", "log")}
    for folder in live.values():
        folder.mkdir(parents=True)
    (live["config"] / "hz.toml").write_text("[hz]\nui_port = 8737\n")
    for name, variable in [("state", "HZ_STATE_DIR"), ("data", "HZ_DATA_DIR"), ("cache", "HZ_CACHE_DIR")]:
        monkeypatch.setenv(variable, str(live[name]))
    monkeypatch.setenv("HZ_LOG_DIR", str(live["log"]))
    monkeypatch.setenv("HZ_CONFIG_HOME", str(live["config"]))
    seen = tmp_path / "seen.json"
    script = tmp_path / "trial.py"
    script.write_text(TRIAL_SERVER)

    trial = announced.trial_start(
        "9.9.9", timeout=scaled(30), command=[sys.executable, "-I", "-S", str(script), str(seen)]
    )
    assert trial.outcome == "started"

    assert (live["config"] / "hz.toml").read_text() == "[hz]\nui_port = 8737\n"
    assert [p.name for f in live.values() for p in f.iterdir()] == ["hz.toml"]  # nothing written anywhere live
    env = json.loads(seen.read_text())
    assert (env["HZ_AUTO_UPDATE"], env["HZ_UPDATE_CHECK"]) == ("false", "false")
    scratch = Path(env["HZ_STATE_DIR"]).parent
    assert scratch.name.startswith("hz-trial-")
    assert not scratch.exists()  # deleted with everything the trial wrote


def test_a_trial_start_that_answers_another_version_is_broken(tmp_path, monkeypatch):
    config = tmp_path / "config"
    config.mkdir()
    (config / "hz.toml").write_text("[hz]\n")
    monkeypatch.setenv("HZ_CONFIG_HOME", str(config))
    seen, script = tmp_path / "seen.json", tmp_path / "trial.py"
    script.write_text(TRIAL_SERVER)
    trial = announced.trial_start(
        "1.0.0", timeout=scaled(30), command=[sys.executable, "-I", "-S", str(script), str(seen)]
    )
    assert (trial.outcome, trial.broken) == ("wrong-answer", True)


def test_a_trial_start_whose_throwaway_folders_resist_deletion_still_answers(tmp_path, monkeypatch):
    """Live on 0.9.78: deleting the scratch raised ENOTEMPTY and the update's mutation stayed pending for hours."""
    config = tmp_path / "config"
    config.mkdir()
    (config / "hz.toml").write_text("[hz]\n")
    monkeypatch.setenv("HZ_CONFIG_HOME", str(config))
    real = shutil.rmtree
    resisted: list[str] = []

    def remove_directory(path):  # a file the trial's server still wrote appears while its folder is removed
        raise OSError(errno.ENOTEMPTY, "Directory not empty", path)

    def rmtree(path, *args, onexc=None, **kwargs):
        if Path(path).name.startswith("hz-trial-") and onexc is not None:
            resisted.append(str(path))
            try:  # as shutil does: the handler runs while the error is being handled, and may re-raise it
                remove_directory(path)
            except OSError as exc:
                onexc(remove_directory, path, exc)
            return
        real(path, *args, onexc=onexc, **kwargs)

    monkeypatch.setattr(tempfile._shutil, "rmtree", rmtree)
    seen, script = tmp_path / "seen.json", tmp_path / "trial.py"
    script.write_text(TRIAL_SERVER)

    answered = announced.trial_start(
        "9.9.9", timeout=scaled(30), command=[sys.executable, "-I", "-S", str(script), str(seen)]
    )

    assert answered.outcome == "started"
    assert resisted  # the deletion did fail, and the verdict stands
    monkeypatch.undo()
    real(resisted[0], ignore_errors=True)


@pytest.mark.timeout(40)
def test_a_trial_start_stops_its_server_at_once_when_this_process_ignores_sigint(tmp_path, monkeypatch):
    """Bead lb7p: under `nohup sh -c ... &` the tests ran with SIGINT ignored and the trial's server inherited that.

    The stand-in ends on SIGINT only; with SIGINT ignored it would run until the kill after the 15 second wait.
    """
    waits: list[float | None] = []
    wait = subprocess.Popen.wait

    def recorded(self, timeout=None):
        waits.append(timeout)
        return wait(self, timeout)

    monkeypatch.setattr(subprocess.Popen, "wait", recorded)
    config = tmp_path / "config"
    config.mkdir()
    (config / "hz.toml").write_text("[hz]\n")
    monkeypatch.setenv("HZ_CONFIG_HOME", str(config))
    seen, script = tmp_path / "seen.json", tmp_path / "trial.py"
    script.write_text(TRIAL_SERVER)
    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        started = time.monotonic()
        answered = announced.trial_start(
            "9.9.9", timeout=scaled(30), command=[sys.executable, "-I", "-S", str(script), str(seen)]
        )
        took = time.monotonic() - started
    finally:
        signal.signal(signal.SIGINT, previous)
    assert answered.outcome == "started"
    assert waits == [15]  # one wait: the server ended on SIGINT, no kill and no second wait
    assert took < 15


def test_the_trial_command_resets_sigint_and_keeps_the_command_and_its_arguments():
    command = announced.interruptible(["hz", "ui", "serve", "--port", "0"])
    assert command[:4] == [sys.executable, "-I", "-S", "-c"]
    assert "signal.signal(signal.SIGINT, signal.SIG_DFL)" in command[4]
    assert "os.execvp(sys.argv[1], sys.argv[1:])" in command[4]
    assert command[5:] == ["hz", "ui", "serve", "--port", "0"]
