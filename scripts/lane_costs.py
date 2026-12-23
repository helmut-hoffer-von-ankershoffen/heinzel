# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Write tests/integration/lane_costs.toml, the measured cost of every integration file that CI's lanes are cut by.

    uv run --script scripts/lane_costs.py --platform linux JUNIT.xml [JUNIT.xml ...]
    uv run --script scripts/lane_costs.py --check
    uv run --script scripts/lane_costs.py --level unit --platform linux JUNIT.xml [JUNIT.xml ...]

A file's cost is the sum of its test cases' JUnit times (setup, call and teardown: the worker-seconds it takes from
its lane). Pass the JUnit reports of one platform's whole integration level, for example every lane of one CI run
(`pytest -m '(integration) and not perf' --junitxml=...`); a file the reports do not name keeps its committed cost, a
file that no longer exists is dropped. A file with no cost at all is refused with its name, so a new test file gets a
measured number, never a guess. `--check` only verifies that the table names exactly the integration files of the tree.

With `--level unit` it writes tests/unit/lane_costs.toml, which cuts Linux's two unit halves. There a file without a
cost is left out and counts as the median: hundreds of small files, one of which most pull requests add.
Standard library only (tests/integration_lanes.py holds the lane rules).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests import integration_lanes

ROOT = integration_lanes.ROOT
HEADER = """\
# Worker-seconds of each integration file per platform: the sum of its test cases' JUnit times (setup, call, teardown).
# CI cuts the integration level into lanes by these costs (tests/integration_lanes.py). Generated; do not edit by hand:
#   uv run --script scripts/lane_costs.py --platform linux|macos JUNIT.xml [...]
# tests/integration/integration_halves_test.py fails when a file is missing here or the lanes come out uneven.
"""


UNIT_HEADER = """\
# What each unit file costs beside the others: the sum of its test cases' JUnit times (setup, call, teardown) over the
# reports given. Linux's Test jobs cut the unit level into two halves by it (tests/integration_lanes.py); a file that is
# not here counts as the median. Generated; do not edit by hand. Measure anew when one half nears its 420 s:
#   uv run --script scripts/lane_costs.py --level unit --platform linux JUNIT.xml [...]
"""


def _test_file(case: ET.Element, root: Path) -> str | None:
    """The test file of one JUnit test case, relative to tests/: the xunit1 `file` attribute, else its classname."""
    if file := case.get("file"):
        path = Path(file)
        return path.relative_to("tests").as_posix() if path.parts[:1] == ("tests",) else None
    parts = (case.get("classname") or "").split(".")
    for end in range(len(parts), 0, -1):
        candidate = Path(*parts[:end]).with_suffix(".py")
        if candidate.parts[:1] == ("tests",) and (root / candidate).is_file():
            return candidate.relative_to("tests").as_posix()
    return None


def measured(reports: list[Path], root: Path = ROOT) -> dict[str, float]:
    """File -> summed seconds of its test cases over REPORTS."""
    costs: dict[str, float] = {}
    for report in reports:
        for case in ET.parse(report).getroot().iter("testcase"):  # noqa: S314 - the reports are pytest's own
            if (name := _test_file(case, root)) is not None:
                costs[name] = costs.get(name, 0.0) + float(case.get("time") or 0.0)
    return costs


def merge(committed: dict[str, float], fresh: dict[str, float], files: list[str]) -> dict[str, float]:
    """The new table of one platform: FRESH where measured, else COMMITTED, for exactly FILES.

    Raises:
        SystemExit: a file has neither a fresh nor a committed cost.
    """
    missing = [name for name in files if name not in fresh and name not in committed]
    if missing:
        message = "no measured cost for: " + ", ".join(missing) + " (pass a JUnit report that ran them)"
        raise SystemExit(message)
    # A tenth of a second at least: a file whose every test skips on this platform still takes its lane's collection.
    return {name: max(0.1, round(fresh.get(name, committed.get(name, 0.0)), 1)) for name in files}


def write_unit(reports: list[Path], root: Path) -> int:
    """The unit table: every measured file of the tree, else its committed cost."""
    table = root / integration_lanes.UNIT_COSTS.relative_to(integration_lanes.ROOT)
    known = integration_lanes.read_costs(table)["linux"] | measured(reports, root)
    costs = {name: max(0.1, round(known[name], 1)) for name in integration_lanes.unit_files(root) if name in known}
    table.write_text(UNIT_HEADER + "\n[linux]\n" + "".join(f'"{name}" = {cost}\n' for name, cost in costs.items()))
    halves = integration_lanes.lanes(sorted(costs), costs, integration_lanes.UNIT_LANES)
    loads = integration_lanes.loads(halves, costs)
    print(f"{len(costs)} files, halves of " + " and ".join(f"{loads[half]:.0f} s" for half in sorted(loads)))
    return 0


def render(tables: dict[str, dict[str, float]]) -> str:
    """The table file: one section per platform, files sorted."""
    sections = []
    for platform in integration_lanes.PLATFORMS:
        rows = "".join(f'"{name}" = {cost}\n' for name, cost in sorted(tables[platform].items()))
        sections.append(f"[{platform}]\n{rows}")
    return HEADER + "\n" + "\n".join(sections)


def problems(tables: dict[str, dict[str, float]], files: list[str]) -> list[str]:
    """Every file a platform's table misses or names but the tree does not have."""
    found = []
    for platform in integration_lanes.PLATFORMS:
        found += [f"{platform}: {name} has no cost" for name in files if name not in tables[platform]]
        found += [f"{platform}: {name} is not an integration file" for name in tables[platform] if name not in files]
    return found


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    """Write one platform's costs from JUnit reports, or --check the table; 0 when done or current."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--platform", choices=integration_lanes.PLATFORMS)
    parser.add_argument("--level", choices=("integration", "unit"), default="integration")
    parser.add_argument("--check", action="store_true", help="only verify the table against the tree")
    parser.add_argument("reports", nargs="*", type=Path, help="JUnit XML reports of one platform's integration level")
    args = parser.parse_args(argv)
    if args.level == "unit":
        if args.check or args.platform != "linux" or not args.reports:
            parser.error("the unit level is cut on Linux only: --platform linux and at least one JUnit report")
        return write_unit(args.reports, root)
    table = root / integration_lanes.COSTS.relative_to(integration_lanes.ROOT)
    files = integration_lanes.integration_files(root)
    tables = integration_lanes.read_costs(table) if table.is_file() else {p: {} for p in integration_lanes.PLATFORMS}
    if args.check:
        found = problems(tables, files)
        for line in found:
            print(line, file=sys.stderr)
        if found:
            fix = "uv run --script scripts/lane_costs.py --platform P JUNIT.xml"
            print(f"Regenerate it: {fix}", file=sys.stderr)
        return 1 if found else 0
    if not args.platform or not args.reports:
        parser.error("--platform and at least one JUnit report are required (or --check)")
    tables[args.platform] = merge(tables[args.platform], measured(args.reports, root), files)
    for platform in integration_lanes.PLATFORMS:
        if platform != args.platform:
            tables[platform] = {name: cost for name, cost in tables[platform].items() if name in files}
    table.write_text(render(tables))
    print(f"{table.relative_to(root)}: {len(files)} files, {args.platform} from {len(args.reports)} report(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
