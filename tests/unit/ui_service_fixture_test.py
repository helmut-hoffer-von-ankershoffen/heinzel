"""Owned child output remains checked after graceful teardown needs a forced kill."""

import ast
import json
import subprocess
import sys
from types import SimpleNamespace

import psutil
import pytest

from heinzel.services.core._private_control import private_write
from heinzel.testing import process_hang, scaled
from tests.e2e import _ui_service
from tests.e2e._ui_service import RunningService

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def unscaled_deadlines(monkeypatch):
    """These tests check the 12 s readiness contract against a simulated clock, so the CI scale must not move it."""
    monkeypatch.setenv("HZ_TEST_TIMEOUT_SCALE", "1")


class HungChild:
    def __init__(self, output=b"", errors=b""):
        self.output, self.errors = output, errors
        self.killed = False
        self.terminated = False

    def poll(self):
        return -9 if self.killed else None

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True

    def communicate(self, timeout):
        if not self.killed:
            command = "owned-child"
            raise subprocess.TimeoutExpired(command, timeout)
        return self.output, self.errors


def running(child):
    service = SimpleNamespace(_control=lambda *args: None, runtime=SimpleNamespace(exists=lambda: True))
    result = RunningService(service, None, [], {})
    result.processes.append(child)
    return result


def test_forced_kill_does_not_skip_the_existing_session_url_guard():
    child = HungChild(output=b"/#token=" + b"t" * 43)
    other = HungChild()
    fixture = running(child)
    fixture.processes.append(other)
    with pytest.raises(AssertionError, match="session URL"):
        fixture.close()
    assert child.killed
    assert other.killed
    assert child.terminated
    assert other.terminated


def test_forced_kill_reports_only_safe_traceback_metadata():
    child = HungChild(
        errors=(
            b'Traceback (most recent call last):\n  File "/private/example/_supervision.py", line 42, in publish\n'
            b"RuntimeError: private-error-body-must-not-be-logged\n"
        )
    )
    fixture = running(child)
    with pytest.raises(AssertionError, match="unexpected traceback") as failure:
        fixture.close()
    message = str(failure.value)
    assert "RuntimeError" in message
    assert "_supervision.py" in message
    assert "private-error-body-must-not-be-logged" not in message
    assert "/private/example" not in message
    assert child.killed


def test_native_sample_exposes_only_bounded_static_thread_and_symbol_labels():
    report = (
        "Path: /private/private-error-body-must-not-be-logged\n"
        " 46 Thread_123: Thread-1 (when_started)\n"
        " + 46 fsync (in libsystem_kernel.dylib)\n"
        " + 46 private_error_body_must_not_be_logged (in private-library)\n"
        "Binary Images:\n /private/private-error-body-must-not-be-logged\n"
    )
    assert RunningService.sample_metadata(report) == [{"role": "publication", "symbols": ["fsync"]}]
    many_threads = "\n".join(f" 46 Thread_{number}: private-thread-name" for number in range(32))
    assert len(RunningService.sample_metadata(many_threads)) == 16


def test_python_startup_snapshots_expose_only_bounded_fixed_source_labels():
    snapshot = (
        "Stack (most recent call first):\nThread 0x1234:\n"
        '  File "/private/example/heinzel/heads/cli/__init__.py", line 42 in private_function_name\n'
        '  File "/private/example/private-file.py", line 7 in private_function_name\n'
        "private-error-body-must-not-be-logged\n"
    )
    frames = RunningService.startup_frames(snapshot * 5)
    assert frames == [[("heinzel/heads/cli/__init__.py", 42), ("other", 7)]] * 3
    many_frames = "Stack (most recent call first):\n" + (snapshot.splitlines()[2] + "\n") * 64
    assert len(RunningService.startup_frames(many_frames)[0]) == 32


@pytest.mark.parametrize(
    "identifier",
    [
        "heinzel/modules/system/plugin/docs/__init__.py",
        "heinzel/modules/system/plugin/docs/_build.py",
        "heinzel/modules/heinzel/_session_models.py",
        "heinzel/modules/graph/_models.py",
        "heinzel/kernel/look/_contributions.py",
        "pydantic/_internal/_model_construction.py",
        "rich/markdown.py",
        "markdown_it/parser_inline.py",
        "runpy.py",
    ],
)
def test_startup_snapshot_identifies_public_import_work_without_returning_path(identifier):
    report = (
        "Stack (most recent call first):\nThread 0x1234:\n"
        f'  File "/private/secret-owner/site-packages/{identifier}", line 63 in secret_function\n'
    )
    frames = RunningService.startup_frames(report)
    assert frames == [[(identifier, 63)]]
    assert "secret" not in repr(frames)


@pytest.mark.parametrize(
    "filename",
    [
        "private-plugin/_service.py",
        "heinzel/modules/private-customer/_service.py",
        "heinzel/modules/graph/private-token.py",
        "pydantic/private-customer.py",
        "private-token-heinzel/modules/graph/_models.py",
    ],
)
def test_startup_snapshot_keeps_unknown_plugin_and_similar_source_names_private(filename):
    report = f'Stack (most recent call first):\n  File "/private/secret-owner/{filename}", line 19 in secret_function\n'
    assert RunningService.startup_frames(report) == [[("other", 19)]]


@pytest.mark.parametrize("system_customizer", [False, True])
@pytest.mark.parametrize("isolated", [False, True])
def test_fixture_enables_fatal_traces_in_both_sdk_stages(tmp_path, system_customizer, isolated):
    prefix = tmp_path / "owned-sdk"
    env = {"HOME": str(tmp_path)}
    subprocess.run(
        [sys.executable, "-I", "-m", "venv", "--without-pip", str(prefix)],
        env=env,
        check=True,
        timeout=process_hang(),
    )
    probe = "import faulthandler; print(faulthandler.is_enabled())"
    if system_customizer:
        # Ubuntu's Python ships sitecustomize on its standard-library path, ahead of the virtualenv.
        system_library = tmp_path / "system-library"
        system_library.mkdir()
        (system_library / "sitecustomize.py").write_text("import sys\nsys._fixture_system_customizer = True\n")
        packages = next((prefix / "lib").glob("python*/site-packages"))
        (packages / "00-system-library.pth").write_text(f"import sys; sys.path.insert(0, {str(system_library)!r})\n")
        probe += "; import sys; assert sys._fixture_system_customizer"
    command = [str(prefix / "bin/python"), *(["-I"] if isolated else []), "-c", probe]
    assert subprocess.check_output(command, env=env, timeout=process_hang()) == b"False\n"
    _ui_service.startup_diagnostics(prefix, tmp_path)
    assert subprocess.check_output(command, env=env, timeout=process_hang()) == b"True\n"
    lines = (tmp_path / "startup-phases.txt").read_text().splitlines()
    assert lines
    assert all(line.split()[-1] == ("isolated" if isolated else "initial") for line in lines)


def test_early_signal_exit_reports_only_allowlisted_fatal_trace():
    fatal_stderr = (
        b"Fatal Python error: Segmentation fault\nCurrent thread 0x1234:\n"
        b'  File "/private/example/site-packages/heinzel/kernel/_boot.py", line 42 in private_function\n'
        b'  File "/private/example/site-packages/private_plugin.py", line 19 in private_function\n'
        b"private-error-body #token=secret\n"
    )
    child = SimpleNamespace(poll=lambda: -11, communicate=lambda timeout: (b"", fatal_stderr))
    fixture = running(child)
    fixture.service.status = lambda: SimpleNamespace(ready=False)
    with pytest.raises(pytest.fail.Exception) as failure:
        fixture.ready()
    message = str(failure.value)
    assert "owned process exit=-11, signal=11" in message
    trace = ast.literal_eval(message.split("crash trace=", 1)[1].removesuffix("."))
    assert trace == {"error": "Segmentation fault", "frames": [("heinzel/kernel/_boot.py", 42), ("other", 19)]}
    assert not any(
        secret in message
        for secret in ("/private/example", "private_plugin", "private_function", "private-error-body", "#token=")
    )


@pytest.mark.parametrize("returncode", [0, 75, -9])
def test_early_exit_reports_returncode_and_signal_without_child_output(returncode):
    secret = b"private-error-body-must-not-be-logged /private/example #token=secret"
    child = SimpleNamespace(
        poll=lambda: returncode,
        communicate=lambda timeout: (secret, b"Owned web publication failed: category=os errno=13\n" + secret),
    )
    fixture = running(child)
    fixture.service.status = lambda: SimpleNamespace(ready=False)
    with pytest.raises(pytest.fail.Exception) as failure:
        fixture.ready()
    message = str(failure.value)
    assert f"owned process exit={returncode}" in message
    assert f"signal={-returncode if returncode < 0 else None}" in message
    assert "{'category': 'os', 'errno': 13}" in message
    assert "private-error-body" not in message
    assert "/private/example" not in message
    assert "#token=" not in message


@pytest.mark.parametrize(
    "encoded", [b"category=secret errno=13", b"category=os errno=13 /private/example", b"category=os errno=99999"]
)
def test_publication_diagnostics_refuse_unknown_or_unbounded_labels(encoded):
    assert RunningService.publication_failure(b"Owned web publication failed: " + encoded) is None


def owned_fixture(monkeypatch, tmp_path):
    clock = SimpleNamespace(value=10.0)
    child = SimpleNamespace(pid=4242, poll=lambda: None)
    service = SimpleNamespace(_control=lambda *args: None, directory=tmp_path, runtime=tmp_path / "runtime.json")
    private_write(service.runtime, json.dumps({"pid": child.pid}))
    fixture = RunningService(service, SimpleNamespace(), [], {})
    monkeypatch.setattr(_ui_service.time, "monotonic", lambda: clock.value)
    monkeypatch.setattr(_ui_service.subprocess, "Popen", lambda *args, **kwargs: child)
    fixture.launch()
    return fixture, child, clock


@pytest.mark.parametrize("observation", ["valid", "unavailable", "query-unavailable", "exited", "exit-during-query"])
def test_readiness_failure_observes_only_owned_cpu_before_native_sampling(observation, monkeypatch, tmp_path):
    fixture, child, clock = owned_fixture(monkeypatch, tmp_path)
    events, waits = [], []
    calls = 0
    exited = False

    def poll():
        nonlocal calls
        calls += 1
        return 0 if exited or (observation == "exited" and calls >= 3) else None

    def status():
        clock.value = 22.125
        return SimpleNamespace(ready=False, model_dump_json=lambda: '{"ready":false}')

    def process(pid):
        assert pid == child.pid == 4242
        events.append("cpu")
        if observation == "unavailable":
            raise psutil.AccessDenied(pid, msg="private-error-body /private/example #token=secret")

        def cpu_times():
            nonlocal exited
            if observation == "query-unavailable":
                message = "private-error-body /private/example #token=secret"
                raise OSError(message)
            exited = observation == "exit-during-query"
            return SimpleNamespace(user=1.25, system=0.5, args="private-error-body", environment="secret")

        return SimpleNamespace(cpu_times=cpu_times)

    def native():
        events.append("native")
        clock.value = 99.0
        return {"result": "sampled", "threads": []}

    child.poll = poll
    fixture.service.status = status
    monkeypatch.setattr(psutil, "Process", process)
    monkeypatch.setattr(_ui_service.threading, "Event", lambda: SimpleNamespace(wait=waits.append))
    monkeypatch.setattr(fixture, "wait_channel", lambda: "unavailable")
    monkeypatch.setattr(fixture, "native_state", native)
    with pytest.raises(pytest.fail.Exception) as failure:
        fixture.ready()
    message = str(failure.value)
    assert "did not become ready with a new lifecycle instance" in message
    assert "failed status calls=0" in message
    assert waits == [0.02]
    evidence = ast.literal_eval(message.split("publication evidence=", 1)[1].removesuffix("."))
    expected = {
        "result": {
            "valid": "sampled",
            "unavailable": "unavailable",
            "query-unavailable": "unavailable",
            "exited": "exited",
            "exit-during-query": "exited",
        }[observation],
        "process_wall_seconds": 12.125,
        "ready_wait_seconds": 12.125,
    }
    if observation == "valid":
        expected.update(process_user_seconds=1.25, process_system_seconds=0.5)
    assert evidence["cpu"] == expected
    assert events == (["native"] if observation == "exited" else ["cpu", "native"])
    assert not any(secret in message for secret in ("private-error-body", "/private/example", "#token=", "environment"))


@pytest.mark.parametrize("pid", [None, True, 0, -1, "4242"])
def test_cpu_observation_refuses_unknown_child_identity(pid, monkeypatch, tmp_path):
    fixture, child, clock = owned_fixture(monkeypatch, tmp_path)
    child.pid = pid
    fixture.ready_started = 10.0
    clock.value = 16.0
    monkeypatch.setattr(psutil, "Process", lambda pid: pytest.fail("An unknown PID must never be queried"))
    assert fixture.startup_cpu() == {"result": "unavailable"}


def test_cpu_observation_refuses_a_process_without_the_recorded_owned_launch(monkeypatch, tmp_path):
    fixture, child, _clock = owned_fixture(monkeypatch, tmp_path)
    fixture.processes.append(SimpleNamespace(pid=child.pid, poll=lambda: None))
    monkeypatch.setattr(psutil, "Process", lambda pid: pytest.fail("Only the recorded owned process may be queried"))
    assert fixture.startup_cpu() == {"result": "unavailable"}


@pytest.mark.parametrize("elapsed", [-1, 601, float("nan"), float("inf")])
def test_cpu_observation_refuses_unbounded_elapsed_time(elapsed, monkeypatch, tmp_path):
    fixture, _child, clock = owned_fixture(monkeypatch, tmp_path)
    fixture.ready_started = 10.0
    clock.value += elapsed
    monkeypatch.setattr(psutil, "Process", lambda pid: pytest.fail("Unbounded wall time must remain unavailable"))
    assert fixture.startup_cpu() == {"result": "unavailable"}


@pytest.mark.parametrize(
    "value",
    [-1, 601, float("nan"), float("inf"), True, "private-error-body", pytest.param(10**1000, id="oversized-integer")],
)
def test_cpu_observation_exposes_only_finite_bounded_seconds(value, monkeypatch, tmp_path):
    fixture, _child, clock = owned_fixture(monkeypatch, tmp_path)
    fixture.ready_started = 10.0
    clock.value = 16.0
    monkeypatch.setattr(
        psutil, "Process", lambda pid: SimpleNamespace(cpu_times=lambda: SimpleNamespace(user=value, system=0.5))
    )
    assert fixture.startup_cpu() == {"result": "unavailable", "process_wall_seconds": 6.0, "ready_wait_seconds": 6.0}


@pytest.mark.parametrize("first_ready", [False, True])
@pytest.mark.parametrize("elapsed", [0.0, 11.999])
def test_successful_readiness_keeps_existing_gate_without_any_cpu_or_native_query(
    first_ready, elapsed, monkeypatch, tmp_path
):
    fixture, _child, clock = owned_fixture(monkeypatch, tmp_path)
    old = SimpleNamespace(ready=first_ready, instance="old")
    current = SimpleNamespace(ready=True, instance="new")
    responses = iter([old, current])
    reads, waits = [], []

    def status():
        reads.append(1)
        return next(responses)

    fixture.service.status = status
    monkeypatch.setattr(psutil, "Process", lambda pid: pytest.fail("Successful startup must not query CPU"))
    monkeypatch.setattr(fixture, "native_state", lambda: pytest.fail("Successful startup must not sample threads"))

    def wait(seconds):
        waits.append(seconds)
        clock.value = 10.0 + elapsed

    monkeypatch.setattr(_ui_service.threading, "Event", lambda: SimpleNamespace(wait=wait))
    assert fixture.ready(previous="old") is current
    assert reads == [1, 1]
    assert waits == [0.02]
    assert clock.value == 10.0 + elapsed


@pytest.mark.parametrize("publication", [None, '{"pid": 4241}', '{"pid": "4242"}', "{"])
def test_cold_readiness_waits_for_the_owned_child_before_authenticated_status(publication, monkeypatch, tmp_path):
    fixture, child, clock = owned_fixture(monkeypatch, tmp_path)
    runtime = fixture.service.runtime
    if publication is None:
        runtime.unlink()
    else:
        private_write(runtime, publication)
    reads = []
    unready = SimpleNamespace(ready=False)
    current = SimpleNamespace(ready=True, instance="new")

    def status():
        reads.append(clock.value)
        return current if clock.value >= 15.0 else unready

    def wait(seconds):
        assert seconds == 0.02
        clock.value += 1.0
        if clock.value == 14.0:
            private_write(runtime, json.dumps({"pid": child.pid}))

    fixture.service.status = status
    monkeypatch.setattr(_ui_service.threading, "Event", lambda: SimpleNamespace(wait=wait))
    assert fixture.ready() is current
    assert reads == [14.0, 15.0]


@pytest.mark.parametrize("publication", [None, '{"pid": 4241}'])
def test_unpublished_runtime_cannot_use_diagnostic_status_as_late_success(publication, monkeypatch, tmp_path):
    fixture, child, clock = owned_fixture(monkeypatch, tmp_path)
    if publication is None:
        fixture.service.runtime.unlink()
    else:
        private_write(fixture.service.runtime, publication)
    reads = []

    def status():
        reads.append(clock.value)
        return SimpleNamespace(ready=clock.value >= 22.0, instance="too-late", model_dump_json=lambda: "{}")

    def wait(_seconds):
        clock.value += 1.0
        if clock.value == 22.0:
            private_write(fixture.service.runtime, json.dumps({"pid": child.pid}))

    fixture.service.status = status
    monkeypatch.setattr(_ui_service.threading, "Event", lambda: SimpleNamespace(wait=wait))
    monkeypatch.setattr(fixture, "wait_channel", lambda: "unavailable")
    monkeypatch.setattr(fixture, "publication_evidence", lambda **kwargs: {})
    with pytest.raises(pytest.fail.Exception, match="did not become ready with a new lifecycle instance"):
        fixture.ready()
    assert reads == [22.0]


def test_readiness_still_fails_at_the_twelve_second_deadline(monkeypatch, tmp_path):
    fixture, _child, clock = owned_fixture(monkeypatch, tmp_path)
    reads, waits = [], []

    def status():
        reads.append(clock.value)
        return SimpleNamespace(ready=False, model_dump_json=lambda: '{"ready":false}')

    def wait(seconds):
        waits.append(seconds)
        clock.value += 1.0

    fixture.service.status = status
    monkeypatch.setattr(_ui_service.threading, "Event", lambda: SimpleNamespace(wait=wait))
    monkeypatch.setattr(fixture, "wait_channel", lambda: "unavailable")
    monkeypatch.setattr(fixture, "publication_evidence", lambda **kwargs: {})
    with pytest.raises(pytest.fail.Exception, match="did not become ready with a new lifecycle instance"):
        fixture.ready()
    assert reads == [float(second) for second in range(10, 22)]
    assert waits == [0.02] * 12
    assert clock.value - fixture.ready_started == 12.0


def test_crash_trace_reports_the_fatal_error_and_only_public_frame_locations():
    errors = (
        b"private-error-body-must-not-be-logged #token=secret\n"
        b"Fatal Python error: Segmentation fault\n\n"
        b"Current thread 0x00007f3d (most recent call first):\n"
        b'  File "/home/runner/.venv/lib/python3.14/site-packages/uvicorn/server.py", line 70 in serve\n'
        b'  File "/private/example/private-file.py", line 7 in private_function_name\n'
        b'  File "/usr/lib/python3.14/threading.py", line 118 in run\n'
        b"Extension modules: private_extension (total: 1)\n"
    )
    trace = RunningService.crash_trace(errors)
    assert trace == {
        "error": "Segmentation fault",
        "frames": [("uvicorn/server.py", 70), ("other", 7), ("threading.py", 118)],
    }
    assert "private" not in str(trace)
    assert RunningService.crash_trace(b"Fatal Python error: private text\n")["error"] == "other"
    assert RunningService.crash_trace(b"no crash here") == "none (no faulthandler output)"


def test_a_signal_exit_adds_the_crash_trace_and_still_hides_child_output():
    errors = b'#token=secret\nFatal Python error: Segmentation fault\n  File "/x/site-packages/a/b.py", line 2 in f\n'
    child = SimpleNamespace(poll=lambda: -11, communicate=lambda timeout: (b"", errors))
    fixture = running(child)
    fixture.service.status = lambda: SimpleNamespace(ready=False)
    with pytest.raises(pytest.fail.Exception) as failure:
        fixture.ready()
    message = str(failure.value)
    assert "signal=11" in message
    assert "crash trace={'error': 'Segmentation fault', 'frames': [('other', 2)]}" in message
    assert "a/b.py" not in message
    assert "#token=" not in message


@pytest.mark.parametrize("phase", ["initial", "isolated"])
def test_signal_exit_reports_only_the_owned_process_phase(tmp_path, phase):
    child = SimpleNamespace(pid=12345, poll=lambda: -11, communicate=lambda timeout: (b"private", b"secret"))
    fixture = running(child)
    fixture.service.directory = tmp_path
    fixture.service.status = lambda: SimpleNamespace(ready=False)
    (tmp_path / "startup-phases.txt").write_text(
        f"12345 {phase}\n67890 isolated\n12345 private-error-body #token=secret\n"
    )
    with pytest.raises(pytest.fail.Exception) as failure:
        fixture.ready()
    message = str(failure.value)
    assert f"last observed Python phase={phase}" in message
    assert "signal=11" in message
    assert not any(value in message for value in ("12345", "67890", "private", "secret"))
    (tmp_path / "startup-phases.txt").write_text("67890 isolated\n12345 unrecognized\n")
    assert fixture.startup_phase() == "unobserved"


def test_a_signal_exit_reads_the_trace_the_isolated_interpreter_wrote_to_its_private_file(tmp_path):
    child = SimpleNamespace(pid=1, poll=lambda: -11, communicate=lambda timeout: (b"", b"stderr was replaced"))
    fixture = running(child)
    fixture.service.directory = tmp_path
    fixture.service.status = lambda: SimpleNamespace(ready=False)
    trace = tmp_path / "startup-crash-1.txt"
    trace.write_bytes(
        b"Fatal Python error: Segmentation fault\n\nThread 0x1 (most recent call first):\n"
        b'  File "/x/site-packages/uvicorn/server.py", line 70 in serve\n'
    )
    with pytest.raises(pytest.fail.Exception) as failure:
        fixture.ready()
    assert "crash trace={'error': 'Segmentation fault', 'frames': [('uvicorn/server.py', 70)]}" in str(failure.value)
    child.pid = 2
    assert fixture.crash_file() == b""
    (tmp_path / "startup-crash-2.txt").symlink_to(trace)
    assert fixture.crash_file() == b""
    fixture.service.directory = tmp_path / "missing"
    assert fixture.crash_file() == b""


def test_startup_diagnostics_send_a_real_fatal_signal_to_the_private_file(tmp_path):
    prefix = tmp_path / "prefix"
    site = prefix / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    site.mkdir(parents=True)
    _ui_service.startup_diagnostics(prefix, tmp_path)
    code = f"import site, faulthandler; site.addsitedir({str(site)!r}); faulthandler._sigsegv()"
    crash = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, timeout=scaled(20), check=False)
    assert crash.returncode in {-11, 139}
    (trace,) = tmp_path.glob("startup-crash-*.txt")
    assert trace.stat().st_mode & 0o777 == 0o600
    assert b"Fatal Python error: Segmentation fault" in trace.read_bytes()


def test_startup_stacks_are_dumped_only_on_request_from_the_owned_live_child(tmp_path):
    # faulthandler's timed watchdog walks running threads' frames with every signal blocked: a freed frame chunk
    # killed the owned child with a silent SIGSEGV (bead 682qg). The hook must arm no watchdog at all.
    prefix = tmp_path / "prefix"
    site = prefix / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    site.mkdir(parents=True)
    _ui_service.startup_diagnostics(prefix, tmp_path)
    assert "dump_traceback_later" not in (site / "_heinzel_fixture_startup_diagnostics.py").read_text()
    code = (
        f"import site, sys, time; site.addsitedir({str(site)!r})\n"
        "def waiting():\n    print('armed', flush=True)\n    time.sleep(60)\nwaiting()\n"
    )
    child = subprocess.Popen([sys.executable, "-I", "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        assert child.stdout.readline() == b"armed\n"
        fixture = running(child)
        fixture.service.directory = tmp_path
        (tmp_path / "startup-stacks.txt").write_bytes(b'Stack (most recent call first):\n  File "x", line 1 in y\n')
        frames = fixture.startup_metadata()
        assert child.poll() is None
        # One snapshot of only the signalled thread, taken inside `waiting` (print or sleep line) called from line 5;
        # never the seeded bytes before the request.
        assert len(frames) == 1
        assert frames[0][-1] == ("other", 5)
        assert frames[0][:-1] in ([("other", 3)], [("other", 4)])
    finally:
        child.kill()
        child.communicate(timeout=process_hang())
    assert fixture.startup_metadata() == []


def test_relaunch_waits_for_stale_runtime_to_change_then_authenticates_the_replacement(monkeypatch, tmp_path):
    fixture, child, clock = owned_fixture(monkeypatch, tmp_path)
    child.poll = lambda: -9
    new_child = SimpleNamespace(pid=child.pid, poll=lambda: None)
    monkeypatch.setattr(_ui_service.subprocess, "Popen", lambda *args, **kwargs: new_child)
    fixture.launch()
    reads = []
    statuses = iter(
        [
            SimpleNamespace(ready=False),
            SimpleNamespace(ready=True, instance="old"),
            SimpleNamespace(ready=True, instance="new"),
        ]
    )

    def status():
        reads.append(clock.value)
        return next(statuses)

    def wait(seconds):
        assert seconds == 0.02
        clock.value += 1
        if clock.value == 16:
            private_write(fixture.service.runtime, json.dumps({"pid": new_child.pid + 1}))
        if clock.value == 17:
            private_write(fixture.service.runtime, json.dumps({"pid": new_child.pid}))

    fixture.service.status = status
    monkeypatch.setattr(_ui_service.threading, "Event", lambda: SimpleNamespace(wait=wait))
    assert fixture.ready(previous="old").instance == "new"
    assert reads == [17, 18, 19]
