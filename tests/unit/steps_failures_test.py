"""Of a failing pytest the step wrapper shows what failed, with its traceback, and not the list of skipped tests."""

import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.unit

_RUNNER = Path(__file__).resolve().parents[2] / "scripts" / "steps.py"
_SKIPPED = [f"SKIPPED [1] tests/unit/picture_test.py:{line}: Photos are opened on a Mac only" for line in range(60)]


def _heading(text: str, mark: str = "=") -> str:
    return f" {text} ".center(80, mark)


def _failure(name: str, trace: list[str], printed: list[str]) -> list[str]:
    return [_heading(name, "_"), *trace, *([_heading("Captured stdout call", "-"), *printed] if printed else [])]


def _report(folder: Path, lines: list[str]) -> list[str]:
    """What the wrapper prints for a step that ends with these lines and exit code 1."""
    output = folder / "output.txt"
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env = {key: value for key, value in os.environ.items() if key != "VERBOSE"}  # CI sets VERBOSE=1
    result = subprocess.run(
        [sys.executable, str(_RUNNER), f"tests=cat {shlex.quote(str(output))}; exit 1"],
        capture_output=True,
        text=True,
        env=env,
        timeout=scaled(30),
        check=False,
    )
    assert result.returncode == 1
    return result.stdout.splitlines()


def test_the_one_error_comes_first_with_its_traceback_and_no_skipped_test_is_listed(tmp_path):
    trace = ["cls = <class 'Runner'>", "_ _ _ _ _ _ _ _", ">       accept()", "E       OSError: Bad file descriptor"]
    name = "ERROR at setup of test_the_places"
    last = [
        "ERROR tests/unit/places_test.py::test_the_places - OSError",
        "41992 passed, 448 skipped, 1 error in 609.22s",
    ]
    dots = ["." * 72] * 800
    summary = _heading("short test summary info")
    shown = _report(tmp_path, [*dots, _heading("ERRORS"), *_failure(name, trace, []), summary, *_SKIPPED, *last])
    assert shown[0].startswith("✗ tests")
    assert "rerun with VERBOSE=1" in shown[1]
    assert shown[2:7] == [f"  {line}" for line in _failure(name, trace, [])]
    assert shown[-3:] == [f"  {line}" for line in (summary, *last)]
    assert not [line for line in shown if "SKIPPED" in line]


def test_long_and_many_failures_are_cut_and_each_keeps_its_end(tmp_path):
    trace = [f"    line {number}" for number in range(900)]
    three = [
        line
        for name in "abc"
        for line in _failure(f"test_{name}", [*trace, f"E   wrong in {name}"], [*["noise"] * 900, "x" * 9000])
    ]
    shown = _report(tmp_path, [_heading("FAILURES"), *three, _heading("short test summary info"), "3 failed in 1s"])
    assert [line for line in shown if line.startswith("  E ")] == [f"  E   wrong in {name}" for name in "abc"]
    assert len(shown) < 300
    assert max(map(len, shown)) < 600

    many = [line for number in range(50) for line in _failure(f"test_{number}", [*trace, "E   wrong"], [])]
    failed = [f"FAILED tests/unit/a_test.py::test_{number}" for number in range(35)]
    shown = _report(tmp_path, [_heading("FAILURES"), *many, _heading("short test summary info"), *failed])
    assert "  … 40 more failures" in shown
    assert shown[-1] == f"  {failed[-1]}"
    assert len(shown) < 300


def test_the_output_of_another_tool_is_its_tail(tmp_path):
    shown = _report(tmp_path, [f"src/a.py:{number}: error" for number in range(100)])
    assert shown[1].startswith("  … 60 other lines")
    assert shown[2:] == [f"  src/a.py:{number}: error" for number in range(60, 100)]
