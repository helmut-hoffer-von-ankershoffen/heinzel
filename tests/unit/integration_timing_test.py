"""Session timing reveals aggregate work without printing test data or worker errors."""

import math
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def reporter(request):
    return request.config.pluginmanager.get_plugin(str(Path(__file__).resolve().parents[1] / "conftest.py"))


def test_worker_timing_measures_cpu_and_phases_from_session_start(monkeypatch, reporter):
    times = iter((10.0, 30.0))
    cpus = iter(
        (
            SimpleNamespace(user=2, system=3, children_user=5, children_system=7),
            SimpleNamespace(user=4, system=6, children_user=9, children_system=12),
        )
    )
    monkeypatch.setattr(reporter, "time", SimpleNamespace(monotonic=lambda: next(times)))
    monkeypatch.setattr(reporter, "os", SimpleNamespace(times=lambda: next(cpus), environ=reporter.os.environ))
    config = SimpleNamespace(workeroutput={})
    timing = reporter._SessionTiming(config)
    for phase, duration in (("setup", 1.0), ("call", 4.0), ("teardown", 2.0)):
        timing.pytest_runtest_logreport(SimpleNamespace(when=phase, duration=duration))
    timing.pytest_sessionfinish(None, 2)
    assert config.workeroutput["heinzel_integration_timing"] == {
        "wall": 20.0,
        "cpu": 5,
        "child_cpu": 9,
        "phases": 7.0,
        "completed": 1,
    }


def test_unchanged_rounded_cpu_counters_still_emit_the_worker_report(monkeypatch, capsys, reporter):
    cpu = SimpleNamespace(user=0.49, system=0.11, children_user=0.49, children_system=0.11)
    monkeypatch.setattr(reporter, "os", SimpleNamespace(times=lambda: cpu, environ=reporter.os.environ))
    config = SimpleNamespace(workeroutput={})
    timing = reporter._SessionTiming(config)
    timing.pytest_runtest_logreport(SimpleNamespace(when="teardown", duration=0.001))
    timing.pytest_sessionfinish(None, 2)
    timing.pytest_testnodedown(
        SimpleNamespace(gateway=SimpleNamespace(id="gw0"), workeroutput=config.workeroutput), None
    )
    output = capsys.readouterr().out
    assert "INTEGRATION worker=gw0 completed=1 wall_seconds=" in output
    assert "cpu_seconds=0.000 child_cpu_seconds=0.000 phase_seconds=0.001" in output


@pytest.fixture
def valid_timing():
    return {"completed": 2, "wall": 5.0, "cpu": 1.0, "child_cpu": 0.5, "phases": 4.0}


@pytest.mark.parametrize("worker", ["private-worker", "gw0\nSECRET", None])
def test_invalid_worker_ids_with_valid_metrics_are_never_emitted(capsys, reporter, valid_timing, worker):
    timing = reporter._SessionTiming(SimpleNamespace())
    node = SimpleNamespace(
        gateway=SimpleNamespace(id=worker),
        workeroutput={"heinzel_integration_timing": valid_timing},
    )
    timing.pytest_xdist_node_collection_finished(node, ["SECRET"])
    timing.pytest_testnodedown(node, "SECRET")
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("key", ["completed", "wall", "cpu", "child_cpu", "phases"])
@pytest.mark.parametrize("value", ["SECRET", math.nan, math.inf, -1, None, True])
def test_each_invalid_metric_is_rejected_independently(capsys, reporter, valid_timing, key, value):
    timing = reporter._SessionTiming(SimpleNamespace())
    valid_timing[key] = value
    node = SimpleNamespace(gateway=SimpleNamespace(id="gw0"), workeroutput={"heinzel_integration_timing": valid_timing})
    timing.pytest_testnodedown(node, "SECRET")
    assert capsys.readouterr().out == ""


def test_valid_output_contains_only_worker_ids_counts_and_numbers(capsys, reporter, valid_timing):
    timing = reporter._SessionTiming(SimpleNamespace())
    node = SimpleNamespace(gateway=SimpleNamespace(id="gw0"), workeroutput={"heinzel_integration_timing": valid_timing})
    timing.pytest_xdist_node_collection_finished(node, ["SECRET"])
    timing.pytest_testnodedown(node, "SECRET")
    output = capsys.readouterr().out
    assert "INTEGRATION collected worker=gw0 tests=1 controller_seconds=" in output
    assert (
        "INTEGRATION worker=gw0 completed=2 wall_seconds=5.000 cpu_seconds=1.000 "
        "child_cpu_seconds=0.500 phase_seconds=4.000"
    ) in output
    assert "SECRET" not in output


@pytest.mark.parametrize(
    "expression", ["unit", "integration", "e2e", "(unit or integration) and not perf", "(integration) and not perf"]
)
def test_timing_registers_only_for_the_existing_integration_matrix_expression(monkeypatch, reporter, expression):
    monkeypatch.delenv("PYTEST_XDIST_WORKER", raising=False)
    registered = []
    config = SimpleNamespace(
        getoption=lambda _name: expression,
        pluginmanager=SimpleNamespace(register=lambda plugin, name: registered.append(name)),
    )
    reporter.pytest_configure(config)
    assert ("heinzel-integration-session-timing" in registered) == (expression == "(integration) and not perf")


def _protocol(cap, session):
    hook = cap.pytest_runtest_protocol(SimpleNamespace(session=session))
    next(hook)
    with pytest.raises(StopIteration):
        next(hook)


def _machine(monkeypatch, reporter, *, load: float, runner: bool) -> None:
    """A person's machine or a CI runner with `load` processes to run per CPU."""
    monkeypatch.setattr(reporter.os, "getloadavg", lambda: (load * (reporter.os.cpu_count() or 1), 0.0, 0.0))
    monkeypatch.setenv("CI", "true") if runner else monkeypatch.delenv("CI", raising=False)


def test_a_busy_machine_moves_the_session_cap_once_and_then_ends_the_session(monkeypatch, reporter):
    """Bead a37kq: at a load of 40 a unit suite without a failure ended at its 120 s, and the push was refused."""
    now = iter((0.0, 119.0, 121.0, 599.0, 601.0))
    monkeypatch.setattr(reporter, "time", SimpleNamespace(monotonic=lambda: next(now)))
    _machine(monkeypatch, reporter, load=1.1, runner=False)
    cap, session = reporter._MonotonicSessionCap(120.0), SimpleNamespace(shouldfail=False)
    for _ in range(3):
        _protocol(cap, session)
        assert session.shouldfail is False
    _protocol(cap, session)
    assert session.shouldfail == "session-timeout: 600.0 sec exceeded"


@pytest.mark.parametrize(("load", "runner"), [(0.9, False), (1.1, True)], ids=["calm", "CI"])
def test_a_calm_machine_and_a_runner_keep_the_session_cap(monkeypatch, reporter, load, runner):
    now = iter((0.0, 121.0))
    monkeypatch.setattr(reporter, "time", SimpleNamespace(monotonic=lambda: next(now)))
    _machine(monkeypatch, reporter, load=load, runner=runner)
    cap, session = reporter._MonotonicSessionCap(120.0), SimpleNamespace(shouldfail=False)
    _protocol(cap, session)
    assert session.shouldfail == "session-timeout: 120.0 sec exceeded"


def test_the_session_cap_counts_monotonic_time_not_a_wall_clock_that_jumped(monkeypatch, reporter):
    """Bead z48yp: a runner VM paused by its host for 224 s ended a 202 s session as over its 420 s cap."""
    _machine(monkeypatch, reporter, load=0.0, runner=True)
    now = iter((100.0, 100.0 + 419.0, 100.0 + 421.0))
    monkeypatch.setattr(reporter, "time", SimpleNamespace(monotonic=lambda: next(now)))
    cap = reporter._MonotonicSessionCap(420.0)
    session = SimpleNamespace(shouldfail=False)
    _protocol(cap, session)
    assert session.shouldfail is False
    _protocol(cap, session)
    assert session.shouldfail == "session-timeout: 420.0 sec exceeded"


def test_the_configured_cap_replaces_pytest_timeouts_wall_clock_check(reporter):
    from pytest_timeout import SESSION_EXPIRE_KEY, SESSION_TIMEOUT_KEY

    registered = {}
    config = SimpleNamespace(
        stash={SESSION_TIMEOUT_KEY: 420.0, SESSION_EXPIRE_KEY: 12345.0},
        pluginmanager=SimpleNamespace(register=lambda plugin, name: registered.update({name: plugin})),
    )
    reporter.pytest_configure_session_clock(config)
    assert config.stash[SESSION_EXPIRE_KEY] == 0
    assert isinstance(registered["heinzel-monotonic-session-timeout"], reporter._MonotonicSessionCap)


def test_no_session_cap_registers_nothing(reporter):
    from pytest_timeout import SESSION_EXPIRE_KEY, SESSION_TIMEOUT_KEY

    config = SimpleNamespace(
        stash={SESSION_TIMEOUT_KEY: 0, SESSION_EXPIRE_KEY: 0},
        pluginmanager=SimpleNamespace(register=lambda plugin, name: pytest.fail("registered " + name)),
    )
    reporter.pytest_configure_session_clock(config)
    assert config.stash[SESSION_EXPIRE_KEY] == 0
