"""Python unit lanes select the locked wheel without touching Node executable bytes."""

import importlib.util
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from heinzel.testing import process_hang

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def selector(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("ci_node", ROOT / "scripts/ci_node.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    prefix = tmp_path / "venv"
    site = prefix / "lib/site-packages"
    binary = site / module.NODE_RECORD
    binary.parent.mkdir(parents=True)
    marker = tmp_path / "node-started"
    binary.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 91\n")
    binary.chmod(0o111)  # Selection needs only executable metadata, not readable bytes.
    output = tmp_path / "github-path"
    output.write_text("prior-entry\n")
    distribution = SimpleNamespace(
        version="24.19.0", files=[Path(module.NODE_RECORD)], locate_file=lambda name: site / str(name)
    )
    monkeypatch.setattr(module.importlib.metadata, "distribution", lambda name: distribution)
    monkeypatch.setattr(module.build, "node_bin", lambda: binary.parent)
    monkeypatch.setattr(module.sys, "prefix", str(prefix))
    monkeypatch.setenv("GITHUB_PATH", str(output))
    original_open = Path.open

    def open_without_node_bytes(path, *args, **kwargs):
        if path == binary:
            pytest.fail("Selector must not read or hash the Node executable")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_without_node_bytes)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("Selector must not execute Node or any child"))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("Selector must not execute Node or any child"))
    return module, distribution, binary, output, marker


def test_selection_exports_only_the_owned_wheel_bin_and_logs_unobserved_runtime(selector, capsys):
    module, _distribution, binary, output, marker = selector
    module.main()
    assert output.read_text() == f"prior-entry\n{binary.parent}\n"
    identity = json.loads(capsys.readouterr().out.removeprefix("node_identity "))
    assert identity == {
        "phase": "python-tests-selected",
        "runtime_version": "unobserved",
        "locked_distribution_version": "24.19.0",
        "executable": str(binary),
    }
    assert not marker.exists()


@pytest.mark.parametrize(
    "problem",
    [
        "wrong-version",
        "missing",
        "record-missing",
        "outside",
        "different-record",
        "metadata-outside",
        "not-executable",
        "writable",
        "foreign-owner",
    ],
)
def test_invalid_wheel_never_exports_a_path_or_executes_node(selector, monkeypatch, tmp_path, problem):
    module, distribution, binary, output, marker = selector
    if problem == "wrong-version":
        distribution.version = "22.23.4"
    elif problem == "missing":
        binary.unlink()
    elif problem == "record-missing":
        distribution.files = []
    elif problem == "outside":
        outside = tmp_path / "foreign/bin/node"
        outside.parent.mkdir(parents=True)
        outside.write_text("not executed")
        outside.chmod(0o111)
        monkeypatch.setattr(module.build, "node_bin", lambda: outside.parent)
        distribution.locate_file = lambda name: outside if str(name) else outside.parent.parent
    elif problem == "different-record":
        distribution.locate_file = lambda name: tmp_path / "missing" / str(name)
    elif problem == "metadata-outside":
        distribution.locate_file = lambda name: binary if str(name) else tmp_path / "foreign"
    elif problem in {"not-executable", "writable"}:
        binary.chmod(0o600 if problem == "not-executable" else 0o777)
    elif problem == "foreign-owner":
        owner = module.os.getuid()
        monkeypatch.setattr(module.os, "getuid", lambda: owner + 1)
    with pytest.raises(RuntimeError, match=r"locked|wheel"):
        module.main()
    assert output.read_text() == "prior-entry\n"
    assert not marker.exists()


@pytest.mark.parametrize(
    ("part", "selected"),
    [
        ("unit-1", "-m '(unit) and not perf' --unit-lane=1 --unit-shards=2 -n 4"),
        ("unit-2", "-m '(unit) and not perf' --unit-lane=2 --unit-shards=2 -n 4"),
        ("integration-1", "-m '(integration) and not perf' --integration-half=1 -n 4"),
        ("integration-2", "-m '(integration) and not perf' --integration-half=2 -n 4"),
    ],
)
def test_hosted_coverage_allows_twenty_minutes_for_each_measured_part(monkeypatch, part, selected):
    job = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]["coverage-tests"]
    assert part in job["strategy"]["matrix"]["part"]
    measurement = next(step for step in job["steps"] if step.get("run") == "make test-cover")
    assert measurement["env"] == {
        "COVERAGE_PART": "${{ matrix.part }}",
        "COVERAGE_SESSION_TIMEOUT": "1200",
        "STEP_TIMEOUT": "1260",
    }
    assert job["timeout-minutes"] == 26
    monkeypatch.setenv("COVERAGE_PART", part)
    plan = subprocess.check_output(
        ["make", "-n", "test-cover", "PARALLEL_WORKERS=4", "COVERAGE_SESSION_TIMEOUT=1200"],
        cwd=ROOT,
        text=True,
        timeout=process_hang(),
    )
    assert f"{selected} -q --session-timeout=1200" in plan
    assert f"mv .coverage .coverage.{part}" in plan


def test_the_coverage_job_judges_the_combined_data_of_every_part():
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
    parts, verdict = jobs["coverage-tests"], jobs["coverage"]
    assert parts["strategy"]["matrix"]["part"] == ["unit-1", "unit-2", "integration-1", "integration-2"]
    assert verdict["needs"] == ["changes", "coverage-tests"]
    upload = next(step for step in parts["steps"] if step.get("name") == "Upload this part's coverage data")
    assert upload["with"]["include-hidden-files"] is True
    assert upload["with"]["if-no-files-found"] == "error"
    steps = {step.get("name", step.get("run")): step for step in verdict["steps"]}
    order = list(steps)
    download = steps["Download the coverage data of the four parts"]["with"]
    assert (download["pattern"], download["merge-multiple"]) == ("coverage-data-*", True)
    assert (
        order.index("Download the coverage data of the four parts")
        < order.index("make coverage-combine")
        < order.index("Require every measured part to have passed")
        < order.index("Enforce coverage and record the measured total")
    )
    plan = subprocess.check_output(["make", "-n", "coverage-combine"], cwd=ROOT, text=True, timeout=process_hang())
    assert "coverage combine" in plan
    assert "coverage erase" not in plan


@pytest.mark.parametrize(("result", "code"), [("success", 0), ("failure", 1), ("skipped", 1), ("cancelled", 1)])
def test_coverage_fails_unless_every_measuring_job_passed(result, code):
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
    step = next(
        step for step in jobs["coverage"]["steps"] if step.get("name") == "Require every measured part to have passed"
    )
    run = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={"PATH": os.environ["PATH"], "PARTS": result},
        check=False,
        capture_output=True,
        timeout=process_hang(),
    )
    assert run.returncode == code


def test_python_cells_and_apple_build_select_locked_node():
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
    coverage = jobs["coverage"]
    steps = coverage["steps"]
    sync = next(step for step in steps if step.get("run", "").startswith("uv sync"))
    selected = next(
        step for step in steps if step.get("run") == "uv run --frozen --no-sync --no-build python scripts/ci_node.py"
    )
    assert sync["run"] == (
        "uv sync --frozen --no-build --no-dev --group test --group build --no-install-package pyyaml\n"
        "bash scripts/bootstrap-pyyaml.sh\n"
    )
    assert (
        steps.index(sync)
        < steps.index(selected)
        < next(i for i, step in enumerate(steps) if step.get("run") == "make coverage-combine")
    )
    assert coverage["env"]["UV_NO_SYNC"] == "1"
    test = jobs["test"]
    assert test["env"]["CI_NODE_GROUP_ARGUMENT"] == "${{ startsWith(matrix.levels, 'unit') && '--group=build' || '' }}"
    selected = next(
        step
        for step in test["steps"]
        if step.get("run") == "uv run --frozen --no-sync --no-build python scripts/ci_node.py"
    )
    assert selected["if"] == "needs.changes.outputs.affected != 'true' && (startsWith(matrix.levels, 'unit'))"
    bootstrap = next(step for step in test["steps"] if "bootstrap-pyyaml.sh" in step.get("run", ""))
    assert bootstrap["if"] == "needs.changes.outputs.affected != 'true'"  # a focused run tests in the Coverage job
    for mac, run in (
        ("macos-tests", "make test-parallel"),
        ("macos-units", "make test-parallel"),
        ("macos-units-second", "make test-parallel"),
        ("macos-apps", "make build-apple-ci"),
    ):
        steps = jobs[mac]["steps"]
        [sync] = [i for i, step in enumerate(steps) if step.get("run", "").startswith("uv sync")]
        commands = steps[sync]["run"].splitlines()
        assert "--group test --group build" in commands[0]
        node = commands.index("uv run --frozen --no-sync --no-build python scripts/ci_node.py")
        assert commands.index("bash scripts/bootstrap-pyyaml.sh") < node
        assert sync < next(i for i, step in enumerate(steps) if step.get("run") == run)
    for name, job in jobs.items():
        macs = {"macos-tests", "macos-units", "macos-units-second", "macos-apps"}
        if name not in {"test", "coverage-tests", "coverage", *macs}:
            assert not any("scripts/ci_node.py" in step.get("run", "") for step in job.get("steps", [])), name


@pytest.mark.parametrize("level", ["unit", "integration", ""])
def test_python_sync_adds_only_existing_build_group_for_unit_bearing_cells(tmp_path, level):
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    steps = workflow["jobs"]["test"]["steps"]
    name = "Install Python 3.15 dependencies with the verified PyYAML compatibility build"
    command = next(step["run"] for step in steps if step.get("name") == name)
    # The PyYAML bootstrap itself is covered by its owning tests; inspect this sync's exact argument expansion.
    command = command.splitlines()[0]
    record = tmp_path / "args.json"
    uv = tmp_path / "uv"
    import sys

    uv.write_text(
        f"#!{sys.executable}\nimport json,sys\nfrom pathlib import Path\n"
        f"Path({str(record)!r}).write_text(json.dumps(sys.argv[1:]))\n"
    )
    uv.chmod(0o700)
    subprocess.run(
        ["/bin/bash", "-eu", "-c", command],
        env={"PATH": str(tmp_path), "CI_NODE_GROUP_ARGUMENT": "" if level == "integration" else "--group=build"},
        check=True,
        timeout=process_hang(),
    )
    expected = ["sync", "--frozen", "--no-build", "--no-dev", "--group", "test"]
    if level != "integration":
        expected.append("--group=build")
    expected.extend(["--no-install-package", "pyyaml"])
    assert json.loads(record.read_text()) == expected


@pytest.mark.parametrize("problem", ["module-missing", "not-venv", "distribution-missing"])
def test_missing_runtime_or_controller_environment_never_exports(selector, monkeypatch, problem):
    module, _distribution, _binary, output, marker = selector
    if problem == "not-venv":
        monkeypatch.setattr(module.sys, "base_prefix", module.sys.prefix)
    elif problem == "distribution-missing":

        def absent_distribution(_name):
            raise module.importlib.metadata.PackageNotFoundError

        monkeypatch.setattr(module.importlib.metadata, "distribution", absent_distribution)
    else:

        def absent_module():
            msg = "missing installed module"
            raise module.build.WebError(msg)

        monkeypatch.setattr(module.build, "node_bin", absent_module)
    with pytest.raises(RuntimeError, match=r"locked|wheel"):
        module.main()
    assert output.read_text() == "prior-entry\n"
    assert not marker.exists()


def test_independent_plugin_template_keeps_its_existing_runtime_setup():
    spec = importlib.util.spec_from_file_location("node_template", ROOT / "scripts/sync_template.py")
    sync = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sync)
    generated = sync.ci_workflow()
    assert "scripts/ci_node.py" not in generated
    assert "CI_NODE_GROUP_ARGUMENT" not in generated
    assert "--group test --group build" not in generated
    assert generated == (ROOT / "template/.github/workflows/ci.yml.jinja").read_text()


def _workers(cpus, *arguments):
    """The PARALLEL_WORKERS the Makefile derives when getconf reports `cpus` CPUs."""
    text = (ROOT / "Makefile").read_text(encoding="utf-8")
    shell = next(line for line in text.splitlines() if line.startswith("PARALLEL_WORKERS := $(shell"))
    assert "WORKER_CAP" in shell
    probe = f"CPU_COUNT := {cpus}\nWORKER_CAP ?= 6\n{shell}\nall:\n\t@echo $(PARALLEL_WORKERS)\n"
    # CI runs the suite under make, which may pass PARALLEL_WORKERS on in MAKEFLAGS and prints the directory.
    outer = {"MAKEFLAGS", "MFLAGS", "MAKELEVEL", "PARALLEL_WORKERS", "WORKER_CAP"}
    env = {name: value for name, value in os.environ.items() if name not in outer}
    return subprocess.check_output(
        ["make", "-f", "-", *arguments], input=probe, cwd=ROOT, env=env, text=True, timeout=process_hang()
    ).strip()


@pytest.mark.parametrize(("cpus", "expected"), [(1, "2"), (3, "3"), (4, "4"), (8, "6"), (18, "6")])
def test_parallel_workers_follow_the_cpu_count_between_two_and_the_cap(cpus, expected):
    assert _workers(cpus) == expected


def test_parallel_workers_can_be_overridden():
    assert _workers(18, "PARALLEL_WORKERS=5") == "5"
