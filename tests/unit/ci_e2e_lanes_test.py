"""The browser E2E lanes follow the measured time per file, on Linux and on hosted macOS (tests/fixtures/ci).

On Linux the four lanes cost the same (linux_e2e_files.toml): a pull request waits for the slowest one.
The 0.9.78 candidate's macOS web-2 lane hit its 750 s session budget after a split estimated from summed test time:
each lane's estimate from the measured macOS seconds (macos_e2e_files.toml) stays at or below `share` of that budget.
"""

import math
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
MEASURED = tomllib.loads((REPO / "tests/fixtures/ci/macos_e2e_files.toml").read_text(encoding="utf-8"))
LINUX = tomllib.loads((REPO / "tests/fixtures/ci/linux_e2e_files.toml").read_text(encoding="utf-8"))
WEB_LANES = ("web-1", "web-2", "web-3", "web-4")


def _lane(suite: str) -> tuple[list[str], list[str], int]:
    """The tests/e2e paths, the deselected node ids and the session budget of SUITE's run on a macOS host."""
    out = subprocess.run(
        [
            "make",
            "--no-print-directory",
            "-o",
            "e2e-prepare",
            "test-e2e",
            f"SUITE={suite}",
            "E2E_HOST_OS=Darwin",
            "STEPS=@printf '%s\\n'",
        ],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
        timeout=scaled(10),
    ).stdout
    [command] = [line.removeprefix("e2e=") for line in out.splitlines() if line.startswith("e2e=")]
    words = command.split()
    selected = [word for word in words if word.startswith("tests/e2e/")]
    deselected = [word.removeprefix("--deselect=") for word in words if word.startswith("--deselect=")]
    [budget] = {int(value) for value in re.findall(r"--session-timeout=(\d+)", command)}
    return selected, deselected, budget


def _seconds(selected: list[str], deselected: list[str], table: dict = MEASURED) -> float:
    """The measured seconds of a selection: a file's entry, plus its held-apart nodes unless deselected."""
    seconds = table["seconds"]
    nodes = {key for key in seconds if "::" in key}
    chosen: set[str] = set()
    for path in selected:
        chosen.add(path)
        if "::" not in path:
            chosen |= {node for node in nodes if node.split("::")[0] == path and node not in deselected}
    return sum(seconds.get(path, table["unmeasured"]) for path in chosen)


def _estimate(seconds: float) -> int:
    return math.ceil(seconds / MEASURED["workers"]) + MEASURED["overhead"]


def test_every_macos_browser_lane_stays_within_its_share_of_the_session_budget():
    report, over = [], []
    for suite in WEB_LANES:
        selected, deselected, budget = _lane(suite)
        estimate = _estimate(_seconds(selected, deselected))
        limit = MEASURED["share"] * budget
        report.append(f"{suite}: {estimate} s of {limit:.0f} s")
        if estimate > limit:
            over.append(suite)
    assert not over, f"move files out of {', '.join(over)} (Makefile E2E_WEB_*_FILES): " + "; ".join(report)


def _spread(costs: dict[str, float]) -> float:
    return (max(costs.values()) - min(costs.values())) / max(costs.values())


def test_the_browser_lanes_cost_the_same_on_linux():
    """web-1 once took 7.4 minutes beside 3.9 for web-2, and every pull request waited for it."""
    costs = {suite: _seconds(*_lane(suite)[:2], LINUX) for suite in WEB_LANES}
    told = ", ".join(f"{suite} {cost / LINUX['workers']:.0f} s" for suite, cost in costs.items())
    assert _spread(costs) <= LINUX["spread"], f"move a file to a cheaper lane (Makefile E2E_WEB_*_FILES): {told}"


def test_the_linux_table_names_every_test_that_runs_apart_from_its_file():
    apart = {path for suite in WEB_LANES for path in _lane(suite)[0] if "::" in path}
    _, deselected, _ = _lane("web-1")
    assert apart == {node for node in deselected if not node.startswith("tests/e2e/docs_test.py::")}
    for table in (LINUX, MEASURED):
        assert {path for path in table["seconds"] if "::" in path} == apart


def test_every_browser_file_runs_in_exactly_one_web_lane():
    owners: dict[str, list[str]] = {}
    for suite in WEB_LANES:
        selected, _, _ = _lane(suite)
        for path in selected:
            owners.setdefault(path, []).append(suite)
    assert {path: lanes for path, lanes in owners.items() if len(lanes) > 1} == {}
    for table in (LINUX, MEASURED):
        measured = {path for path in table["seconds"] if "::" not in path}
        assert measured <= set(owners), "a measured file runs in no web lane"


def test_every_measured_file_exists():
    for table in (LINUX, MEASURED):
        assert [path for path in table["seconds"] if not (REPO / path.split("::")[0]).is_file()] == []


def test_a_lane_that_outgrows_its_share_fails():
    _, _, budget = _lane("web-2")
    selected = [path for path in MEASURED["seconds"] if "::" not in path]
    assert _estimate(_seconds(selected, [])) > MEASURED["share"] * budget
    assert _seconds(["tests/e2e/not_measured_yet_test.py"], []) == MEASURED["unmeasured"]
