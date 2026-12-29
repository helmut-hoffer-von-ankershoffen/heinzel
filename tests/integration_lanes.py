"""The integration level's CI lanes: which pytest session runs which file, cut by each file's measured cost.

CI runs the integration level in sessions, each under its own 420 s cap: on Linux INTEGRATION_LANES (integration-1 to
integration-6), one job each, side by side; on the Mac MAC_INTEGRATION_LANES in two jobs (1, 3, 5 and 7
beside the macOS-only tests, 2, 4 and 6 after a quarter of the unit tests). The Coverage tests job runs it as two parts,
lanes 1+2 and lanes 3+4 of a cut into COVERAGE_LANES.
tests/integration/lane_costs.toml holds every file's measured worker-seconds per platform (scripts/lane_costs.py writes
it from JUnit reports), and the files go heaviest first to the cheapest lane (longest processing time first), so every
lane costs about the same no matter which unrelated file a pull request adds. Standard library only:
scripts/lane_costs.py imports it without the test environment.

The Linux Test jobs run the unit level as UNIT_LANES sessions (unit-1 to unit-6) cut the same way, by
tests/unit/lane_costs.toml; the Mac runs it as MAC_UNIT_LANES, one in one job and three in another,
and the Coverage tests jobs as COVERAGE_UNIT_LANES (unit-1 and unit-2). A unit test
file is small and there are hundreds, so a new one needs no measured cost: it counts as the median.
"""

from __future__ import annotations

import statistics
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COSTS = ROOT / "tests" / "integration" / "lane_costs.toml"
UNIT_COSTS = ROOT / "tests" / "unit" / "lane_costs.toml"
PLATFORMS = ("linux", "macos")
INTEGRATION_LANES = 6
MAC_INTEGRATION_LANES = 7
COVERAGE_LANES = 4
UNIT_LANES = 6
MAC_UNIT_LANES = 4
COVERAGE_UNIT_LANES = 2

# Keep these integration files' existing node IDs and unit-scoped fixtures until they can move together.
LEGACY_FILES = frozenset(
    {
        "unit/steps_signal_test.py",
        "unit/modules/autonomous_schedule_test.py",
        "unit/modules/user_chat_test.py",
        "unit/modules/scheduled_notifications_test.py",
    }
)


def integration_files(root: Path = ROOT) -> list[str]:
    """Every integration test file, relative to tests/, sorted."""
    found = {p.relative_to(root / "tests").as_posix() for p in (root / "tests" / "integration").rglob("*_test.py")}
    return sorted(found | LEGACY_FILES)


def unit_files(root: Path = ROOT) -> list[str]:
    """Every unit test file, relative to tests/, sorted."""
    found = {p.relative_to(root / "tests").as_posix() for p in (root / "tests" / "unit").rglob("*_test.py")}
    return sorted(found - LEGACY_FILES)


def platform_name(platform: str = sys.platform) -> str:
    """The cost column this host's sessions are cut by: macOS runs the Swift and AppKit tests Linux skips."""
    return "macos" if platform == "darwin" else "linux"


def read_costs(path: Path = COSTS) -> dict[str, dict[str, float]]:
    """PLATFORM -> {file: worker-seconds} from the committed table; empty without one (a copied test harness)."""
    if not path.is_file():
        return {platform: {} for platform in PLATFORMS}
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    return {platform: {name: float(cost) for name, cost in data.get(platform, {}).items()} for platform in PLATFORMS}


def lanes(files: list[str], costs: dict[str, float], count: int = INTEGRATION_LANES) -> dict[str, int]:
    """1 to COUNT per file: heaviest first, each to the lane with the least cost so far (ties: the lower lane).

    A file missing from COSTS counts as the table's median, so collection never breaks; the lane test refuses a table
    that misses a file.
    """
    default = statistics.median(costs.values()) if costs else 1.0
    loads = [0.0] * count
    placed: dict[str, int] = {}
    for name in sorted(files, key=lambda name: (-costs.get(name, default), name)):
        lane = min(range(count), key=lambda index: (loads[index], index))
        loads[lane] += costs.get(name, default)
        placed[name] = lane + 1
    return placed


def sessions(files: list[str], costs: dict[str, float], shards: int) -> dict[str, int]:
    """1 to SHARDS per file: Linux's or the Mac's lanes, or coverage's in SHARDS groups (2: lanes 1+2 and 3+4)."""
    if shards in {INTEGRATION_LANES, MAC_INTEGRATION_LANES}:
        return lanes(files, costs, shards)
    if shards < 1 or COVERAGE_LANES % shards:
        message = f"{shards} sessions do not divide the {COVERAGE_LANES} integration lanes of the coverage run"
        raise ValueError(message)
    group = COVERAGE_LANES // shards
    return {name: (lane - 1) // group + 1 for name, lane in lanes(files, costs, COVERAGE_LANES).items()}


def loads(placed: dict[str, int], costs: dict[str, float]) -> dict[int, float]:
    """Session -> its files' summed cost."""
    total: dict[int, float] = {}
    for name, session in placed.items():
        total[session] = total.get(session, 0.0) + costs[name]
    return total
