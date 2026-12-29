"""The focused-job workflow runs exactly the selection it was given, and refuses anything else."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("focused_job", REPO / "scripts" / "focused_job.py")
assert _SPEC is not None
assert _SPEC.loader is not None
focused_job = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(focused_job)

OUT = Path("focused-artifacts")


def test_an_e2e_lane_runs_the_same_make_target_as_ci():
    assert focused_job.plan("e2e", "web-2", OUT) == [["make", "test-e2e", "SUITE=web-2"]]


def test_e2e_test_ids_run_serially_with_a_report():
    commands = focused_job.plan("e2e", "tests/e2e/web_ui_test.py::test_x tests/e2e/audio_visualizer_test.py", OUT)
    assert commands[0] == ["make", "e2e-prepare"]
    assert commands[1][-2:] == ["tests/e2e/web_ui_test.py::test_x", "tests/e2e/audio_visualizer_test.py"]
    assert "--junitxml=focused-artifacts/junit.xml" in commands[1]


def test_pytest_ids_install_the_test_group_first():
    commands = focused_job.plan("pytest", "tests/unit/ci_test.py::test_every_job_has_a_timeout[ci.yml]", OUT)
    assert commands[0][:2] == ["uv", "sync"]
    assert commands[1] == ["bash", "scripts/bootstrap-pyyaml.sh"]  # after the exact sync, before the tests
    assert commands[2][-1] == "tests/unit/ci_test.py::test_every_job_has_a_timeout[ci.yml]"


def test_the_python_ci_limit_never_binds_a_real_selection():
    tests = list((REPO / "tests").rglob("*_test.py"))
    assert 2 * len(tests) < focused_job.PYTHON_CI_MAX_IDS, "the limit is above every test file this repository has"


def test_every_other_limit_never_binds_a_real_selection():
    files = [*(REPO / "tests").rglob("*_test.py"), *(REPO / "web").rglob("*.test.ts*")]
    ours = [each for each in files if "node_modules" not in each.parts]  # what a package brings is never selected
    assert 2 * len(ours) < focused_job.MAX_IDS


def test_only_explicit_python_ci_plan_accepts_up_to_the_python_limit():
    limit = focused_job.PYTHON_CI_MAX_IDS
    ids = [f"tests/unit/ci_test.py::test_case_{i}" for i in range(limit + 1)]
    with pytest.raises(focused_job.SelectorError, match=f"at most {focused_job.MAX_IDS}"):
        focused_job.plan("pytest", " ".join(ids[: focused_job.MAX_IDS + 1]), OUT)
    assert focused_job.plan("pytest", " ".join(ids[:limit]), OUT, max_ids=limit)[-1][-limit:] == ids[:limit]
    with pytest.raises(focused_job.SelectorError, match=f"at most {limit}"):
        focused_job.plan("pytest", " ".join(ids), OUT, max_ids=limit)
    with pytest.raises(focused_job.SelectorError, match="unsupported selection limit"):
        focused_job.plan("vitest", "src/ci.test.ts", OUT, max_ids=limit + 1)
    with pytest.raises(focused_job.SelectorError, match="unsupported selection limit"):
        focused_job.plan("pytest", ids[0], OUT, max_ids=limit + 1)
    with pytest.raises(focused_job.SelectorError):
        focused_job.plan("pytest", " ".join([*ids[: limit - 1], "--deselect=tests"]), OUT, max_ids=limit)


def test_vitest_files_run_with_or_without_the_web_prefix():
    files = sorted(p.relative_to(REPO / "web") for p in (REPO / "web" / "src").rglob("*.test.tsx"))
    assert files, "the web app has component tests"
    first = str(files[0])
    for selector in (first, f"web/{first}"):
        command = focused_job.plan("vitest", selector, OUT)[0]
        assert command[-1] == first
        assert "--maxWorkers=2" in command


@pytest.mark.parametrize("path", ["src/test/choices-standards.test.ts", "src/lib/mobile-standards.test.ts"])
def test_vitest_accepts_hyphenated_owning_test_paths(path):
    for selector in (path, f"web/{path}"):
        assert focused_job.plan("vitest", selector, OUT)[0][-1] == path


def test_the_whole_vitest_suite_runs_with_no_file_filter():
    (command,) = focused_job.plan("vitest", focused_job.VITEST_ALL, OUT)
    (one_file,) = focused_job.plan("vitest", "src/test/choices-standards.test.ts", OUT)
    assert command == one_file[:-1]  # the same run, the file filter dropped
    assert command[:8] == ["uv", "run", "--quiet", "--script", "scripts/web_build.py", "exec", "vitest", "run"]
    assert command[-1] == f"--outputFile.junit={OUT.resolve() / 'junit.xml'}"
    assert not any("ALL" in part for part in command)


@pytest.mark.parametrize(
    ("kind", "selector"),
    [
        (
            "vitest",
            "web/ALL src/pages/PersonalArtifacts.test.tsx",
        ),  # the whole suite never mixes with files
        ("vitest", "ALL"),  # only the exact sentinel, not a prefix-less spelling
        ("pytest", "web/ALL"),
        ("e2e", "web/ALL"),
    ],
)
def test_the_whole_vitest_sentinel_is_exact_and_vitest_only(kind, selector):
    with pytest.raises(focused_job.SelectorError):
        focused_job.plan(kind, selector, OUT)


@pytest.mark.parametrize(
    ("kind", "selector"),
    [
        ("e2e", ""),
        ("e2e", "--deselect=tests"),  # an option, not a test id
        ("e2e", "tests/unit/ci_test.py"),  # outside the end-to-end tests
        ("pytest", "tests/../../etc/passwd"),
        ("pytest", "tests/unit/../other-test.py"),
        ("pytest", "tests/unit/-option-test.py"),
        ("pytest", "tests/unit/ci_test.py;rm -rf ~"),
        ("pytest", "tests/unit/ci_test.py $(id)"),
        ("pytest", "tests/unit/does_not_exist_test.py"),
        ("pytest", " ".join(["tests/unit/ci_test.py"] * (focused_job.MAX_IDS + 1))),
        ("vitest", "src/nope.test.tsx"),
        ("vitest", "--help"),
        ("vitest", "web/-option.test.ts"),
        ("shell", "tests/unit/ci_test.py"),
    ],
)
def test_refuses_what_is_not_a_test_selection(kind, selector):
    with pytest.raises(focused_job.SelectorError):
        focused_job.plan(kind, selector, OUT)


def test_check_validates_without_running(monkeypatch, capsys):
    monkeypatch.setenv("FOCUSED_KIND", "e2e")
    monkeypatch.setenv("FOCUSED_SELECTOR", "web-2")
    monkeypatch.setattr(focused_job.subprocess, "run", pytest.fail)
    assert focused_job.main(["focused_job.py", "--check"]) == 0
    assert "plan: make test-e2e SUITE=web-2" in capsys.readouterr().out


def test_an_invalid_selection_fails_before_anything_runs(monkeypatch, capsys):
    monkeypatch.setenv("FOCUSED_KIND", "pytest")
    monkeypatch.setenv("FOCUSED_SELECTOR", "-p evil")
    monkeypatch.setattr(focused_job.subprocess, "run", pytest.fail)
    assert focused_job.main(["focused_job.py"]) == 2
    assert "::error::" in capsys.readouterr().out


def test_repeat_runs_ids_in_one_pytest_process_with_the_round_plugin():
    commands = focused_job.plan("pytest", "tests/unit/ci_test.py::test_every_job_has_a_timeout", OUT, repeat=5)
    assert commands[-1][commands[-1].index("-p", commands[-1].index("no:cacheprovider")) + 1] == "focused_job"
    assert focused_job.plan("e2e", "web-2", OUT) == [["make", "test-e2e", "SUITE=web-2"]]


@pytest.mark.parametrize("value", ["0", "61", "x", "-1", "5;id"])
def test_refuses_a_repeat_outside_1_to_60(value):
    with pytest.raises(focused_job.SelectorError):
        focused_job.repeat_count("pytest", value)


@pytest.mark.parametrize("selector", ["web-2", "tests/unit/ci_test.py::test_every_job_has_a_timeout[ci.yml]"])
def test_repeat_refuses_lanes_and_parametrized_cases(selector):
    with pytest.raises(focused_job.SelectorError):
        focused_job.plan("e2e" if selector == "web-2" else "pytest", selector, OUT, repeat=3)


class _Failures:
    """Collects the node ids that failed in a nested pytest session."""

    def __init__(self) -> None:
        self.nodeids: list[str] = []

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.failed:
            self.nodeids.append(report.nodeid)


def _run_rounds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str, rounds: int) -> list[str]:
    """Run `source` as a test file in this process (no interpreter start-up) with the round plugin; failed ids."""
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "rounds_case_test.py").write_text(source, encoding="utf-8")
    monkeypatch.setenv("FOCUSED_REPEAT", str(rounds))
    monkeypatch.setenv("FOCUSED_OUT", str(tmp_path / "out"))
    # This nested session supplies its two plugins explicitly; unrelated installed plugins slow and interfere with it.
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.setattr(focused_job, "_ROUNDS", {})
    monkeypatch.setattr(focused_job, "_START", focused_job.time.monotonic())
    monkeypatch.chdir(tmp_path)
    failures = _Failures()
    # Its own --basetemp: without one the nested session cleans the machine-wide pytest-of-$USER root at start-up,
    # deleting other sessions' garbage directories inside this test's 5 s budget while those sessions may be
    # scanning them (bead l8fr: a timeout in shutil.rmtree there, and an unclosed scandir iterator).
    args = [
        "-q",
        "-p",
        "no:cacheprovider",
        "-p",
        "no:xdist",
        "-c",
        str(tmp_path / "pytest.ini"),
        f"--basetemp={tmp_path / 'basetemp'}",
        "rounds_case_test.py",
    ]
    pytest.main(args, plugins=[focused_job, failures])
    return failures.nodeids


@pytest.mark.timeout(10)
def test_the_round_plugin_repeats_in_one_process_and_tallies(tmp_path, monkeypatch):
    """Failures on a later execution in the same process, plain and parametrized, land in their own round under
    pytest's real ids; a test that always passes keeps its rounds green."""
    failed = _run_rounds(
        tmp_path,
        monkeypatch,
        "import pytest\n"
        "RUNS = []\n"
        "PRUNS = []\n"
        "@pytest.fixture\n"
        "def resource():\n"
        "    yield 1\n"
        "def test_second_run_fails(resource):\n"
        "    RUNS.append(1)\n"
        "    assert len(RUNS) != 2\n"
        "@pytest.mark.parametrize('case', ['a'])\n"
        "def test_case(case):\n"
        "    PRUNS.append(case)\n"
        "    assert len(PRUNS) != 3\n"
        "def test_other():\n"
        "    pass\n",
        rounds=3,
    )
    assert failed == ["rounds_case_test.py::test_second_run_fails[round2]", "rounds_case_test.py::test_case[round3-a]"]
    # round 1 green, rounds 2 and 3 red; booking test_case[round3-a] to another round changes the count
    assert json.loads((tmp_path / "out" / "tally.json").read_text()) == {"rounds": 3, "green": 1, "asked": 3}


def test_the_nested_session_never_cleans_the_shared_pytest_temp_root(tmp_path, monkeypatch):
    """Bead l8fr: another session's garbage under the machine-wide pytest temp root is not this test's to delete."""
    import getpass

    shared = tmp_path / "shared-root" / f"pytest-of-{getpass.getuser()}"
    garbage = shared / "garbage-from-another-session"
    garbage.mkdir(parents=True)
    (garbage / "kept").write_text("x", encoding="utf-8")
    monkeypatch.setenv("PYTEST_DEBUG_TEMPROOT", str(tmp_path / "shared-root"))
    case = tmp_path / "case"
    case.mkdir()
    failed = _run_rounds(case, monkeypatch, "def test_uses_tmp(tmp_path):\n    assert tmp_path.is_dir()\n", rounds=1)
    assert failed == []
    assert (garbage / "kept").is_file()


@pytest.mark.parametrize(
    ("nodeid", "booked"),
    [
        ("t.py::test_x[round1]", 0),
        ("t.py::test_x[round2]", 1),
        ("t.py::test_x[round2-a]", 1),  # pytest joins the round with the test's own parameters
        ("t.py::test_x[a-round3]", 2),
        ("t.py::test_x[around2]", 0),  # only a whole `roundN` parameter counts
        ("t.py::test_x", 0),
    ],
)
def test_a_failure_is_booked_to_its_round(nodeid, booked):
    assert focused_job._round_of(SimpleNamespace(nodeid=nodeid)) == booked


def test_the_browser_journey_runs_the_candidate_jobs_commands_on_ubuntu():
    """L10: the candidate-only Browser journey (Xvfb) is reproducible in one focused job, as ci.yml runs it."""
    commands = focused_job.plan("browser-journey", "journey", OUT, runner="ubuntu-24.04")
    assert commands == [["make", "install"], ["make", "web-build"], ["make", "desktop-browser-journey"]]
    ci = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]["browser-journey"]
    assert ci["runs-on"] == focused_job.JOURNEY_OS
    runs = "\n".join(step["run"] for step in ci["steps"] if "run" in step).split()
    assert [word for word in runs if word.startswith(("install", "web-build", "desktop-browser-journey"))] == [
        "install",
        "web-build",
        "desktop-browser-journey",
    ]


@pytest.mark.parametrize(
    ("selector", "runner", "problem"),
    [
        ("journey", "macos-latest", "ubuntu-24.04 only"),
        ("journey", "", "ubuntu-24.04 only"),
        ("tests/e2e/web_ui_test.py", "ubuntu-24.04", "exactly 'journey'"),
        ("", "ubuntu-24.04", "exactly 'journey'"),
    ],
)
def test_the_browser_journey_refuses_another_runner_or_selector(selector, runner, problem):
    with pytest.raises(focused_job.SelectorError, match=problem):
        focused_job.plan("browser-journey", selector, OUT, runner=runner)


def test_the_focused_workflow_offers_the_journey_with_node_and_the_runner_input():
    workflow = yaml.safe_load((REPO / ".github/workflows/focused-job.yml").read_text(encoding="utf-8"))
    options = workflow[True]["workflow_dispatch"]["inputs"]["kind"]["options"]
    assert options == list(focused_job.KINDS)
    job = workflow["jobs"]["focused"]
    assert job["env"]["FOCUSED_OS"] == "${{ inputs.os }}"
    gated = [step for step in job["steps"] if step.get("if") == "inputs.kind == 'browser-journey'"]
    assert [step["uses"].split("@")[0] for step in gated] == ["actions/setup-node", "pnpm/action-setup"]


def test_the_browser_journey_main_sets_the_disposable_runner_and_tally(tmp_path, monkeypatch):
    seen = []

    def run(command, env, timeout):
        seen.append((command, env))
        return 0

    monkeypatch.setattr(focused_job, "_run", run)
    monkeypatch.setenv("FOCUSED_KIND", "browser-journey")
    monkeypatch.setenv("FOCUSED_SELECTOR", "journey")
    monkeypatch.setenv("FOCUSED_OS", "ubuntu-24.04")
    monkeypatch.setenv("FOCUSED_OUT", str(tmp_path))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert focused_job.main(["focused_job.py"]) == 0
    assert [command for command, _ in seen][-1] == ["make", "desktop-browser-journey"]
    env = seen[-1][1]
    assert env["HZ_DISPOSABLE_NATIVE_CI"] == "1"
    assert env[focused_job.JOURNEY_TALLY] == str((tmp_path / "journey-in-frame").resolve())
    assert json.loads((tmp_path / "tally.json").read_text())["green"] == 1
