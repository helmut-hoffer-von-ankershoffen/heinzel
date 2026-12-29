"""The browser E2E lanes follow the measured time per file, on Linux and on hosted macOS (tests/fixtures/ci).

On Linux all lanes but web-7 cost the same (linux_e2e_files.toml), as a pull request waits for the slowest one, and each
leaves a fifth of its session free: on 29 December 2026 web-1 ran 646 s of 600 with every test green.
web-7 is the one exception: its tests time how soon a change is seen, so they run one at a time and share no processor.
The 0.9.78 candidate's macOS web-2 lane hit its 750 s session budget after a split estimated from summed test time:
each lane's estimate from the measured macOS seconds (macos_e2e_files.toml) stays at or below `share` of that budget.
"""

import math
import re
import tomllib
from pathlib import Path

import pytest

from tests._e2e_lanes import lane_commands
from tests._make import printed

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
MEASURED = tomllib.loads((REPO / "tests/fixtures/ci/macos_e2e_files.toml").read_text(encoding="utf-8"))
LINUX = tomllib.loads((REPO / "tests/fixtures/ci/linux_e2e_files.toml").read_text(encoding="utf-8"))
WEB_LANES = ("web-1", "web-2", "web-3", "web-4", "web-5", "web-6", "web-7", "web-8", "web-9")
TIMED = LINUX["timed"]
EVEN_LANES = tuple(suite for suite in WEB_LANES if suite != TIMED)


def _lane(suite: str) -> tuple[list[str], list[str], int]:
    """The tests/e2e paths, the deselected node ids and the session budget of SUITE's run on a macOS host."""
    out = printed("-o", "e2e-prepare", "test-e2e", f"SUITE={suite}", "E2E_HOST_OS=Darwin", "STEPS=@printf '%s\\n'")
    commands = [line.partition("=")[2] for line in out.splitlines() if line.startswith("e2e")]
    assert len(commands) == (2 if suite == TIMED else 1)
    words = " ".join(commands).split()
    selected = [word for word in words if word.startswith("tests/e2e/")]
    deselected = [word.removeprefix("--deselect=") for word in words if word.startswith("--deselect=")]
    [budget] = {int(value) for value in re.findall(r"--session-timeout=(\d+)", " ".join(commands))}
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


def _estimate(seconds: float, suite: str = "") -> int:
    return math.ceil(seconds / (1 if suite == TIMED else MEASURED["workers"])) + MEASURED["overhead"]


def test_every_macos_browser_lane_stays_within_its_share_of_the_session_budget():
    report, over = [], []
    for suite in WEB_LANES:
        selected, deselected, budget = _lane(suite)
        estimate = _estimate(_seconds(selected, deselected), suite)
        limit = MEASURED["share"] * budget
        report.append(f"{suite}: {estimate} s of {limit:.0f} s")
        if estimate > limit:
            over.append(suite)
    assert not over, f"move files out of {', '.join(over)} (Makefile E2E_WEB_*_FILES): " + "; ".join(report)


def _spread(costs: dict[str, float]) -> float:
    return (max(costs.values()) - min(costs.values())) / max(costs.values())


def test_the_browser_lanes_cost_the_same_on_linux():
    """web-1 once took 7.4 minutes beside 3.9 for web-2, and every pull request waited for it."""
    assert EVEN_LANES == (
        "web-1",
        "web-2",
        "web-3",
        "web-4",
        "web-5",
        "web-6",
        "web-8",
        "web-9",
    )  # web-7 alone is excepted, see below
    costs = {suite: _seconds(*_lane(suite)[:2], LINUX) for suite in EVEN_LANES}
    told = ", ".join(f"{suite} {cost / LINUX['workers']:.0f} s" for suite, cost in costs.items())
    assert _spread(costs) <= LINUX["spread"], f"move a file to a cheaper lane (Makefile E2E_WEB_*_FILES): {told}"


def test_every_browser_lane_leaves_a_fifth_of_its_linux_session_free():
    """With the slowest times seen: GitHub's machines differ by half, and a lane at its limit is cut off all green."""
    for suite in EVEN_LANES:
        [command] = lane_commands(suite, "E2E_HOST_OS=Linux")
        [budget] = [int(word.partition("=")[2]) for word in command if word.startswith("--session-timeout=")]
        estimate = _seconds(*_lane(suite)[:2], LINUX) / LINUX["workers"] + LINUX["overhead"]
        assert estimate <= LINUX["share"] * budget, f"{suite}: {estimate:.0f} s of {budget} s; add a lane"


def test_the_timed_lane_has_only_the_tests_of_half_a_second_and_runs_them_one_at_a_time():
    """Beside two other browsers the half second measured the runner, not hz: 29 December 2026, web-3 and web-5."""
    assert TIMED == "web-7"
    selected, deselected, _ = _lane(TIMED)
    assert selected == ["tests/e2e/heinzel_news_test.py", "tests/e2e/look_times_test.py"]
    assert not [node for node in deselected if node.split("::")[0] in selected]
    for suite in WEB_LANES:
        for host in ("Darwin", "Linux"):
            for command in lane_commands(suite, f"E2E_HOST_OS={host}", "CPU_COUNT=8"):
                assert command[command.index("-n") + 1] == ("1" if suite == TIMED else "3")
    commands = lane_commands(TIMED, "E2E_HOST_OS=Linux")
    assert [command[-2] for command in commands] == selected  # a session for each file, one after another
    for command in commands:
        assert "--session-timeout=600" in command
        assert _seconds([command[-2]], [], LINUX) <= LINUX["timed_share"] * 600


def test_the_linux_table_names_every_test_that_runs_apart_from_its_file():
    apart = {path for suite in WEB_LANES for path in _lane(suite)[0] if "::" in path}
    deselected = {node for suite in WEB_LANES for node in _lane(suite)[1]}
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
