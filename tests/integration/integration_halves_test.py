"""CI runs the integration level as lanes cut by measured cost; together they must run every test exactly once."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled
from tests import conftest, integration_lanes

pytestmark = pytest.mark.integration

_ROOT = Path(__file__).resolve().parents[2]
# The most a lane may cost over the cheapest one, as a share of the dearest: the lanes stay within 5% of each other.
_SPREAD = 0.05
# The sessions this platform's CI jobs run: six on Linux, five on the Mac.
_LANES = integration_lanes.MAC_INTEGRATION_LANES if sys.platform == "darwin" else integration_lanes.INTEGRATION_LANES
CUTS = [("linux", 2), ("linux", 4), ("linux", 6), ("macos", 2), ("macos", 4), ("macos", 5)]
"""Into how many sessions CI cuts the level: Linux jobs into six, the Mac into five, coverage into two pairs of four."""


def _collect_all() -> dict[int, list[str]]:
    """Collect this host's lanes and the whole level (0) side by side: one import of the level each, one wait."""
    base = [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "-n", "0"]
    base += ["-m", "(integration) and not perf", f"--integration-shards={_LANES}"]
    runs = {
        lane: subprocess.Popen(
            [*base, f"--integration-half={lane}"], cwd=_ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        for lane in range(_LANES + 1)
    }
    collected = {}
    for lane, process in runs.items():
        out, err = process.communicate(timeout=scaled(50))
        assert process.returncode == 0, out[-2000:] + err[-2000:]
        collected[lane] = [line for line in out.splitlines() if "::" in line]
    return collected


def _spread(loads: dict[int, float]) -> float:
    return (max(loads.values()) - min(loads.values())) / max(loads.values())


@pytest.mark.parametrize("platform", integration_lanes.PLATFORMS)
def test_the_cost_table_names_exactly_the_integration_files(platform):
    """A new, renamed or removed test file must be measured into tests/integration/lane_costs.toml."""
    costs = integration_lanes.read_costs()[platform]
    files = conftest.integration_files()
    assert sorted(set(files) - set(costs)) == [], "no cost: run scripts/lane_costs.py with a JUnit report of them"
    assert sorted(set(costs) - set(files)) == [], "not an integration file: run scripts/lane_costs.py to drop it"
    assert all(cost > 0 for cost in costs.values())


@pytest.mark.parametrize(("platform", "shards"), CUTS)
def test_every_file_runs_in_one_session_and_the_sessions_cost_the_same(platform, shards):
    costs = integration_lanes.read_costs()[platform]
    files = conftest.integration_files()
    placed = integration_lanes.sessions(files, costs, shards)
    assert sorted(placed) == files
    assert set(placed.values()) == set(range(1, shards + 1))
    loads = integration_lanes.loads(placed, costs)
    assert _spread(loads) <= _SPREAD, loads
    assert "unit/modules/user_chat_test.py" in placed  # the legacy-placed integration files are cut too


@pytest.mark.parametrize("platform", integration_lanes.PLATFORMS)
def test_the_coverage_halves_are_lanes_one_and_two_and_lanes_three_and_four(platform):
    costs = integration_lanes.read_costs()[platform]
    files = conftest.integration_files()
    lanes = integration_lanes.sessions(files, costs, 4)
    halves = integration_lanes.sessions(files, costs, 2)
    assert {name: (lane + 1) // 2 for name, lane in lanes.items()} == halves


def test_this_host_cuts_by_its_own_platform_and_the_heaviest_files_sit_in_different_lanes():
    platform = integration_lanes.platform_name()
    assert platform == ("macos" if sys.platform == "darwin" else "linux")
    costs = integration_lanes.read_costs()[platform]
    heaviest = sorted(costs, key=lambda name: (-costs[name], name))[:_LANES]
    assert sorted(conftest.integration_half(name, _LANES) for name in heaviest) == list(range(1, _LANES + 1))


@pytest.mark.parametrize(("platform", "count"), [cut for cut in CUTS if cut[1] > 2])
@pytest.mark.parametrize("added", ["integration/a_new_test.py", "integration/m_new_test.py", "unit/z_new_test.py"])
def test_a_new_or_removed_file_keeps_the_lanes_level(platform, added, count):
    """Round robin in sorted order moved about 47 files and the lane costs with any added file (bead 4okm1)."""
    costs = integration_lanes.read_costs()[platform]
    files = conftest.integration_files()
    grown = {**costs, added: max(costs.values()) / 4}
    assert (
        _spread(integration_lanes.loads(integration_lanes.lanes(sorted([*files, added]), grown, count), grown))
        <= _SPREAD
    )
    shrunk = [name for name in files if name != max(costs, key=costs.__getitem__)]
    assert _spread(integration_lanes.loads(integration_lanes.lanes(shrunk, costs, count), costs)) <= _SPREAD


def test_a_file_missing_from_the_table_still_gets_a_lane_and_odd_session_counts_are_refused():
    costs = {"integration/a_test.py": 4.0, "integration/b_test.py": 2.0, "integration/c_test.py": 1.0}
    placed = integration_lanes.lanes([*costs, "integration/new_test.py"], costs, 2)
    assert placed == {
        "integration/a_test.py": 1,
        "integration/b_test.py": 2,
        "integration/new_test.py": 2,  # the median, 2.0
        "integration/c_test.py": 1,
    }
    with pytest.raises(ValueError, match="do not divide"):
        integration_lanes.sessions(list(costs), costs, 3)


@pytest.mark.timeout(60)
def test_real_collection_of_the_lanes_is_disjoint_and_equals_the_whole_level():
    collected = _collect_all()
    whole = collected.pop(0)
    assert all(collected.values())
    together = [node for nodes in collected.values() for node in nodes]
    assert len(together) == len(set(together))
    assert sorted(together) == sorted(whole)
    assert len(whole) == len(set(whole))
