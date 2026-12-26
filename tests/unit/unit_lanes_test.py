"""CI runs the unit level on Linux as lanes of the same measured cost; together they run every file once."""

import re
from types import SimpleNamespace

import pytest

from tests import conftest, integration_lanes
from tests._make import printed

pytestmark = pytest.mark.unit

ROOT = integration_lanes.ROOT
FILES = integration_lanes.unit_files()
COSTS = integration_lanes.read_costs(integration_lanes.UNIT_COSTS)["linux"]
LANES = list(range(1, integration_lanes.UNIT_LANES + 1))


def ignored(name, lane):
    """Whether a session of this lane (0: the undivided level) leaves the file under tests/ out."""
    options = {"unit_lane": lane, "markexpr": "(unit) and not perf", "full_level_collection": False}
    settings = {"testpaths": ["tests"], "python_files": ["*_test.py"]}
    config = SimpleNamespace(getoption=options.__getitem__, getini=settings.__getitem__)
    return conftest.pytest_ignore_collect(ROOT / "tests" / name, config) is True


def test_every_unit_file_runs_in_exactly_one_lane_and_other_levels_in_none():
    assert len(FILES) > 700
    assert all([ignored(name, lane) for lane in LANES].count(False) == 1 for name in FILES)
    assert not any(ignored(name, 0) for name in FILES)  # the undivided level, as on the Mac and under coverage
    others = [*conftest.integration_files(), "e2e/web_ui_test.py"]
    assert all(ignored(name, lane) for name in others for lane in LANES)
    assert not any(ignored("unit/conftest.py", lane) for lane in LANES)  # no test file: every lane loads it


@pytest.mark.parametrize("lane", LANES)
def test_each_lanes_job_starts_its_own_lane(lane):
    """A lane the Makefile does not know would be tests that never run."""
    plan = printed("-n", "test-parallel", "PARALLEL_HOST_OS=Linux", f"TEST_LEVELS=unit-{lane}")
    assert re.findall(r"-m '([^']*)' --unit-lane=(\d+)", plan) == [("(unit) and not perf", str(lane))]


def test_the_lanes_cost_the_same():
    placed = integration_lanes.lanes(FILES, COSTS, integration_lanes.UNIT_LANES)
    loads = integration_lanes.loads(placed, dict.fromkeys(FILES, 0.0) | COSTS)
    assert max(loads.values()) <= 1.02 * min(loads.values()), loads


def test_the_costs_still_describe_the_level():
    """A new file counts as the median. Once a third has no cost, the lanes are cut by guesses: measure anew."""
    missing = [name for name in FILES if name not in COSTS]
    assert len(missing) <= len(FILES) / 3, "run scripts/lane_costs.py --level unit with a JUnit report from Linux"
