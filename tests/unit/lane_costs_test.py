"""scripts/lane_costs.py: the integration lanes' cost table, written from JUnit reports and checked against the tree."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled
from tests import integration_lanes

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def lane_costs(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from scripts import lane_costs

    return lane_costs


def _tree(tmp_path: Path, *files: str) -> Path:
    for name in files:
        path = tmp_path / "tests" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    return tmp_path


def _junit(path: Path, *cases: tuple[str, str, float], xunit1: bool = False) -> Path:
    rows = []
    for classname, file, seconds in cases:
        extra = f' file="{file}"' if xunit1 else ""
        rows.append(f'<testcase classname="{classname}" name="t"{extra} time="{seconds}"/>')
    path.write_text(f'<testsuites><testsuite name="pytest">{"".join(rows)}</testsuite></testsuites>')
    return path


def test_costs_sum_each_files_cases_from_either_junit_family(lane_costs, tmp_path):
    root = _tree(tmp_path, "integration/a_test.py", "integration/b_test.py")
    xunit2 = _junit(
        tmp_path / "two.xml",
        ("tests.integration.a_test", "", 1.5),
        ("tests.integration.a_test.TestGroup", "", 2.0),  # a class inside the file
        ("tests.integration.b_test", "", 0.25),
        ("elsewhere.c_test", "", 9.0),  # outside tests/: ignored
    )
    cases = [("x", "tests/integration/b_test.py", 1.0), ("x", "src/x.py", 5.0)]
    xunit1 = _junit(tmp_path / "one.xml", *cases, xunit1=True)
    assert lane_costs.measured([xunit2, xunit1], root) == {"integration/a_test.py": 3.5, "integration/b_test.py": 1.25}


def test_merge_keeps_committed_costs_drops_gone_files_and_refuses_an_unmeasured_one(lane_costs):
    files = ["integration/a_test.py", "integration/b_test.py"]
    committed = {"integration/a_test.py": 3.0, "integration/gone_test.py": 9.0}
    assert lane_costs.merge(committed, {"integration/b_test.py": 0.01}, files) == {
        "integration/a_test.py": 3.0,
        "integration/b_test.py": 0.1,  # a skipped-only file still costs its collection
    }
    with pytest.raises(SystemExit, match=r"integration/b_test\.py"):
        lane_costs.merge(committed, {}, files)


def test_the_unit_table_keeps_known_costs_drops_gone_files_and_leaves_new_ones_out(lane_costs, tmp_path, capsys):
    root = _tree(tmp_path, "unit/a_test.py", "unit/b_test.py", "unit/new_test.py", "unit/steps_signal_test.py")
    table = root / "tests/unit/lane_costs.toml"
    table.write_text('[linux]\n"unit/b_test.py" = 2.0\n"unit/gone_test.py" = 9.0\n')
    cases = [("tests.unit.a_test", "", 3.04), ("tests.unit.steps_signal_test", "", 8.0)]
    assert (
        lane_costs.main(["--level", "unit", "--platform", "linux", str(_junit(tmp_path / "r.xml", *cases))], root) == 0
    )
    assert "2 files, halves of 3 s and 2 s" in capsys.readouterr().out
    # An integration file that lies among the unit files is no unit file.
    assert integration_lanes.read_costs(table)["linux"] == {"unit/a_test.py": 3.0, "unit/b_test.py": 2.0}
    for refused in (["--check"], ["--platform", "macos", "r.xml"], ["--platform", "linux"]):
        with pytest.raises(SystemExit):
            lane_costs.main(["--level", "unit", *refused], root)


def test_write_then_check_round_trips_and_check_names_a_missing_file(lane_costs, tmp_path, capsys):
    root = _tree(tmp_path, "integration/a_test.py", "unit/steps_signal_test.py")
    for name in integration_lanes.LEGACY_FILES:
        _tree(root, name)
    report = _junit(
        tmp_path / "r.xml",
        ("tests.integration.a_test", "", 4.0),
        *[("tests." + name.removesuffix(".py").replace("/", "."), "", 1.0) for name in integration_lanes.LEGACY_FILES],
    )
    (root / "tests/integration").mkdir(exist_ok=True)
    for platform in integration_lanes.PLATFORMS:
        assert lane_costs.main(["--platform", platform, str(report)], root) == 0
    table = integration_lanes.read_costs(root / "tests/integration/lane_costs.toml")
    assert table["linux"]["integration/a_test.py"] == table["macos"]["integration/a_test.py"] == 4.0
    assert lane_costs.main(["--check"], root) == 0
    _tree(root, "integration/new_test.py")
    assert lane_costs.main(["--check"], root) == 1
    assert "linux: integration/new_test.py has no cost" in capsys.readouterr().err


def test_the_committed_table_is_current_and_the_script_runs_from_the_shell():
    result = subprocess.run(
        [sys.executable, "scripts/lane_costs.py", "--check"],
        check=False,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=scaled(60),
    )
    assert result.returncode == 0, result.stderr
