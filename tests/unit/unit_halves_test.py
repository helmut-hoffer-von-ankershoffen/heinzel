"""CI runs the unit level on Linux as two halves of the same measured cost; together they run every file once."""

from types import SimpleNamespace

import pytest

from tests import conftest, integration_lanes

pytestmark = pytest.mark.unit

ROOT = integration_lanes.ROOT
FILES = integration_lanes.unit_files()
COSTS = integration_lanes.read_costs(integration_lanes.UNIT_COSTS)["linux"]


def ignored(name, half):
    """Whether a session of this half (0: the undivided level) leaves the file under tests/ out."""
    options = {"unit_half": half, "markexpr": "(unit) and not perf", "full_level_collection": False}
    settings = {"testpaths": ["tests"], "python_files": ["*_test.py"]}
    config = SimpleNamespace(getoption=options.__getitem__, getini=settings.__getitem__)
    return conftest.pytest_ignore_collect(ROOT / "tests" / name, config) is True


def test_every_unit_file_runs_in_exactly_one_half_and_other_levels_in_none():
    assert len(FILES) > 700
    assert all([ignored(name, 1), ignored(name, 2)].count(False) == 1 for name in FILES)
    assert not any(ignored(name, 0) for name in FILES)  # the undivided level, as on the Mac and under coverage
    others = [*conftest.integration_files(), "e2e/web_ui_test.py"]
    assert all(ignored(name, half) for name in others for half in (1, 2))
    assert not ignored("unit/conftest.py", 1)  # no test file: both halves load it
    assert not ignored("unit/conftest.py", 2)


def test_the_halves_cost_the_same():
    placed = integration_lanes.lanes(FILES, COSTS, integration_lanes.UNIT_LANES)
    loads = integration_lanes.loads(placed, dict.fromkeys(FILES, 0.0) | COSTS)
    assert max(loads.values()) <= 1.02 * min(loads.values()), loads


def test_the_costs_still_describe_the_level():
    """A new file counts as the median. Once a third has no cost, the halves are cut by guesses: measure anew."""
    missing = [name for name in FILES if name not in COSTS]
    assert len(missing) <= len(FILES) / 3, "run scripts/lane_costs.py --level unit with a JUnit report from Linux"
