"""A candidate is judged against Stable measured beside it: what counts as worse, as noise and as not measured."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_performance", ROOT / "scripts/release_performance.py")
assert SPEC
assert SPEC.loader
performance = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = performance
SPEC.loader.exec_module(performance)
STABLE = {"cli_start_ms": 200.0, "daemon_cpu_pct": 0.1, "daemon_footprint_mb": 100.0, "web_footprint_mb": 150.0}
DIGEST = "b" * 64


@pytest.mark.parametrize(
    ("change", "worse"),
    [
        ({}, []),
        ({"cli_start_ms": 220.0, "web_footprint_mb": 100}, []),  # a tenth more is the limit, less is fine
        ({"cli_start_ms": 221.0}, ["Start of the command line: 200 to 221 ms"]),
        ({"daemon_footprint_mb": 130.0}, ["Memory of the background service: 100 to 130 MB"]),
        ({"daemon_cpu_pct": 0.3}, []),  # three times almost nothing is noise
        ({"daemon_cpu_pct": 0.31}, ["CPU of the background service while quiet: 0.1 to 0.31 %"]),
        ({"daemon_cpu_pct": 0.0}, []),
    ],
)
def test_worse_is_a_tenth_more_than_stable_and_more_than_noise(change, worse):
    assert performance.judge(STABLE, STABLE | change) == ([], worse)


@pytest.mark.parametrize("value", [None, "200", True, 0, -1.0])
def test_a_number_that_is_none_is_not_measured_never_better(value):
    assert performance.judge(STABLE, STABLE | {"cli_start_ms": value}) == (["cli_start_ms"], [])
    assert performance.judge(STABLE | {"cli_start_ms": value}, STABLE) == (["cli_start_ms"], [])
    assert performance.judge({}, {})[0] == list(performance.METRICS)


@pytest.fixture
def commands(monkeypatch, tmp_path):
    """Every command in place of the real one; the bench answers from `state.reports`, one report a pass."""
    state = SimpleNamespace(calls=[], environments=[], reports=[], shown=None)
    monkeypatch.chdir(tmp_path)  # it writes performance.json where it is started

    def run(command, *, env, **_):
        state.calls.append(command)
        state.environments.append(env)
        out = ""
        if command[-1] == "--version":
            name = Path(command[0]).parents[1].name
            out = f"hz {state.shown or {'stable': '0.9.99', 'candidate': '0.9.101'}[name]}"
        elif "perf_bench.py" in " ".join(command):
            out = json.dumps({"variants": state.reports.pop(0)})
        return subprocess.CompletedProcess(command, 0, out, "")

    monkeypatch.setattr(performance.subprocess, "run", run)
    return state


def measured(tmp_path):
    output = tmp_path / "performance.json"
    given = ["--version", "0.9.101", "--stable", "0.9.99", "--commit", "a" * 40, "--wheel-sha256", DIGEST]
    code = performance.main(given)
    return code, json.loads(output.read_text()) if output.exists() else None


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("--version", "0.9.101 --profile=x"),
        ("--version", "../0.9.101"),
        ("--version", "0.9.101.dev1"),
        ("--stable", "0.9.99\n"),
        ("--stable", "-c"),
        ("--wheel-sha256", "A" * 64),
        ("--wheel-sha256", "a" * 63),
        ("--rounds", "0"),
        ("--rounds", "1000"),
        ("--passes", "-3"),
        ("--quiet", "86400"),
        ("--quiet", "nan"),
    ],
)
def test_nothing_but_a_version_a_digest_and_small_numbers_reaches_a_command(tmp_path, commands, capsys, name, value):
    given = {"--version": "0.9.101", "--stable": "0.9.99", "--commit": "a" * 40, "--wheel-sha256": DIGEST} | {
        name: value
    }
    assert performance.main([f"{key}={part}" for key, part in given.items()]) == 1
    assert "not measured" in capsys.readouterr().err
    assert commands.calls == []
    assert not (tmp_path / "performance.json").exists()
    assert performance.exact("0.9.99rc28") == "0.9.99rc28"


def test_both_published_apps_run_side_by_side_and_the_median_counts(tmp_path, commands, monkeypatch, capsys):
    monkeypatch.setenv("GH_TOKEN", "t")
    monkeypatch.setenv("UV_FROZEN", "1")
    starts = (900.0, 210.0, 205.0)  # one slow pass is no verdict
    commands.reports = [{"stable": STABLE, "candidate": STABLE | {"cli_start_ms": start}} for start in starts]
    code, result = measured(tmp_path)
    assert code == 0
    assert result["variants"] == {"stable": STABLE, "candidate": STABLE | {"cli_start_ms": 210.0}}
    assert (result["from"], result["wheel_sha256"], result["passes"]) == ("0.9.99", DIGEST, 3)
    installers = [command for command in commands.calls if "hz-install" in command]
    assert [command[command.index("--from") + 1] for command in installers] == [
        "heinzel==0.9.99",
        f"heinzel @ {performance.CORE}/v0.9.101/heinzel-0.9.101-py3-none-any.whl#sha256={DIGEST}",
    ]
    assert [command[-1] for command in installers] == [
        f"{performance.APPS}/app-v{version}/standard.json" for version in ("0.9.99", "0.9.101")
    ]
    for command, env in zip(commands.calls, commands.environments, strict=True):
        if "hz-install" in command:  # its own home, and nothing of the workflow
            assert "heinzel-performance-" in env["HOME"]
            assert not {"GH_TOKEN", "UV_FROZEN"} & set(env)
    benches = [command for command in commands.calls if "--idle" in command]
    assert len(benches) == performance.PASSES
    assert all(sum(part == "--hz" for part in command) == 2 for command in benches)  # both in the same minutes
    assert "Not worse than Stable." in capsys.readouterr().out


def test_a_worse_candidate_fails_the_job_and_keeps_the_numbers(tmp_path, commands, capsys):
    commands.reports = [{"stable": STABLE, "candidate": STABLE | {"web_footprint_mb": 200.0}}] * 3
    code, result = measured(tmp_path)
    assert code == 1
    assert result["variants"]["candidate"]["web_footprint_mb"] == 200.0
    assert "**Worse than Stable** by more than 10%: Memory of the web server: 150 to 200 MB." in capsys.readouterr().out


def test_another_installed_version_or_a_failed_command_measures_nothing(tmp_path, commands, monkeypatch, capsys):
    commands.shown = "0.9.98"
    assert measured(tmp_path) == (1, None)
    assert "stable is hz 0.9.98, not 0.9.99" in capsys.readouterr().err
    failed = subprocess.CompletedProcess([], 2, "", "no network")
    monkeypatch.setattr(performance.subprocess, "run", lambda *_, **__: failed)
    assert measured(tmp_path) == (1, None)
    assert "ended 2: no network" in capsys.readouterr().err


def test_the_metrics_are_ones_the_bench_reports():
    bench = (ROOT / "scripts/perf_bench.py").read_text(encoding="utf-8")
    assert 'f"cli_{key}_{unit}"' in bench
    assert {name.partition("_")[2] for name in performance.METRICS if not name.startswith("cli_")} <= {
        part.partition('"')[0] for part in bench.split('f"{group}_')[1:]
    }
