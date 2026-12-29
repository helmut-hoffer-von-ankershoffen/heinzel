"""The Debug Mac app is built only in a job whose sessions hold a test that links against it.

It costs a Mac about a minute. Both jobs of a full run built it, for one test file, which one of them runs.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from tests.fixtures import apple_debug_build

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
JOBS = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
PREPARE = "Prepare the Debug Mac app outside the timed integration sessions"
WHOLE = "env.MAC_PYTHON == 'true' && needs.changes.outputs.mac_affected != 'true'"


def test_the_named_users_are_all_there_are():
    imported = re.compile(r"^(from|import) .*\bapple_debug_build\b", re.MULTILINE)
    users = {
        path.relative_to(ROOT / "tests").as_posix()
        for path in (ROOT / "tests").rglob("*.py")
        if path != Path(__file__).resolve() and imported.search(path.read_text(encoding="utf-8"))
    }
    assert users == set(apple_debug_build.USERS)


@pytest.fixture
def built(monkeypatch):
    done: list[Path] = []
    monkeypatch.setattr(apple_debug_build, "prepare", done.append)
    monkeypatch.setattr(apple_debug_build, "session_of", {"a_test.py": 2, "b_test.py": 4}.__getitem__)
    monkeypatch.setattr(apple_debug_build, "USERS", ("a_test.py", "b_test.py"))
    return done


@pytest.mark.parametrize(("sessions", "builds"), [("1 3", False), ("1 2", True), ("4", True), ("", True)])
def test_it_is_built_for_the_sessions_that_use_it_and_when_none_is_named(built, tmp_path, capsys, sessions, builds):
    apple_debug_build.main([str(tmp_path), *sessions.split()])
    assert built == ([tmp_path.resolve()] if builds else [])
    assert ("not built" in capsys.readouterr().out) is not builds


def test_the_session_is_the_one_the_mac_collects_the_file_in():
    placed = {name: apple_debug_build.session_of(name) for name in apple_debug_build.USERS}
    from tests import integration_lanes as lanes

    expected = lanes.sessions(lanes.integration_files(), lanes.read_costs()["macos"], lanes.MAC_INTEGRATION_LANES)
    assert placed == {name: expected[name] for name in placed}


def test_each_job_names_the_sessions_it_runs():
    def sessions(job):
        [step] = [step for step in JOBS[job]["steps"] if step.get("name") == PREPARE]
        return step["env"]["INTEGRATION_SESSIONS"]

    def ran(job):
        steps = [step for step in JOBS[job]["steps"] if step.get("run") == "make test-parallel"]
        return next(
            step["env"]["INTEGRATION_SESSIONS"] for step in steps if step["env"]["TEST_LEVELS"] == "integration"
        )

    assert sessions("macos-units") == ran("macos-units") == "2 4 6"
    # Without the whole suite every macOS-only test runs here, and any selected one may.
    assert ran("macos-tests") == "1 3 5 7"
    assert sessions("macos-tests") == f"${{{{ {WHOLE} && '1 3 5 7' || '1 2 3 4 5 6 7' }}}}"
    recipe = (ROOT / "Makefile").read_text(encoding="utf-8").split("\napple-integration-prepare:", 1)[1]
    assert '"$(APPLE_DEBUG_BUILD)" $(INTEGRATION_SESSIONS)' in recipe.split("\n\n", 1)[0]
