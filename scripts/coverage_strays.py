# /// script
# requires-python = ">=3.15"
# dependencies = ["coverage==7.18.0"]
# ///
"""Name the measured files outside this checkout's `src/` before `coverage report` stops without saying where.

A process that measures a copy of hz from another directory (a tool venv, an unpacked wheel) records its files
relative to its own working directory under `[run] relative_files`, such as `heinzel/__init__.py`. `coverage report`
then fails with "No source for code" and names no process. This reads every unmerged data file, prints each one
holding such files with what it holds, and exits 1 when any does, so the log says which data file to look at.

A test that stops a child process can stop it while coverage writes that child's data file. Nothing can be read from
such a file, and `coverage combine` passes over it, so it is named here and stops nothing.

Usage: uv run --script scripts/coverage_strays.py [DIRECTORY]   (default: the checkout root)
"""

import sys
from pathlib import Path

from coverage import CoverageData
from coverage.exceptions import DataError

ROOT = Path(__file__).resolve().parents[1]
SHOWN = 20


def strays(data_file: Path) -> list[str]:
    """The measured files of one data file that are not under the checkout's `src/`."""
    data = CoverageData(basename=str(data_file))
    data.read()
    source = ROOT / "src"
    return sorted(
        name
        for name in data.measured_files()
        if not (name.startswith("src/") or (Path(name).is_absolute() and Path(name).is_relative_to(source)))
    )


def main(argv: list[str]) -> int:
    """Print the data files with stray measured files; 1 when there are any."""
    directory = Path(argv[0]) if argv else ROOT
    found = 0
    for data_file in sorted(directory.glob(".coverage*")):
        if not data_file.is_file():
            continue
        try:
            names = strays(data_file)
        except DataError:
            print(f"{data_file.name}: unfinished, its process was stopped while it wrote; left out", file=sys.stderr)
            continue
        if not names:
            continue
        found += 1
        print(f"{data_file.name}: {len(names)} file(s) measured outside src/", file=sys.stderr)
        for name in names[:SHOWN]:
            print(f"  {name}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
