"""The Coverage job names the data file that measured hz outside `src/`, before `coverage report` fails unexplained."""

import importlib.util
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from coverage import CoverageData

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("coverage_strays", ROOT / "scripts/coverage_strays.py")
assert SPEC
assert SPEC.loader
strays = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(strays)


def _data(directory: Path, suffix: str, *files: str) -> None:
    data = CoverageData(basename=str(directory / ".coverage"), suffix=suffix)
    data.add_lines({name: [1] for name in files})
    data.write()


def test_a_copy_measured_outside_src_is_named_with_its_data_file(tmp_path, capsys):
    _data(tmp_path, "worker", "src/heinzel/__init__.py")
    _data(tmp_path, "child", "src/heinzel/__init__.py", "heinzel/__init__.py")
    assert strays.main([str(tmp_path)]) == 1
    said = capsys.readouterr().err
    assert ".coverage.child: 1 file(s) measured outside src/" in said
    assert "  heinzel/__init__.py" in said
    assert "worker" not in said


def test_only_checkout_source_passes(tmp_path):
    _data(tmp_path, "worker", "src/heinzel/__init__.py", str(ROOT / "src/heinzel/kernel/__init__.py"))
    assert strays.main([str(tmp_path)]) == 0


def test_an_unfinished_file_of_a_stopped_child_is_named_and_stops_nothing(tmp_path, capsys):
    _data(tmp_path, "unit", "src/heinzel/__init__.py")
    with closing(sqlite3.connect(tmp_path / ".coverage.child")) as begun:  # the file is there, its tables are not yet
        begun.execute("CREATE TABLE coverage_schema (version integer)")
        begun.commit()
    assert strays.main([str(tmp_path)]) == 0
    assert ".coverage.child: unfinished" in capsys.readouterr().err
    _data(tmp_path, "copy", "heinzel/__init__.py")
    assert strays.main([str(tmp_path)]) == 1, "a file after it is still read"
