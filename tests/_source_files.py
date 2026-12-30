"""The Python files of this repository for the tests that ask something of all of them: read and parsed once a process.

Parsing them all takes a second on a Mac and three on GitHub's Linux, more than such a test may use. So it asks for its
part of them (`PARTS`), looks for its words in the text first, because a file without them can't hold the thing, and
parses what is left.
"""

import ast
from functools import cache
from pathlib import Path
from zlib import crc32

ROOT = Path(__file__).resolve().parents[1]
PARTS = range(6)
"""For `parametrize`: together they hold every file, also one that is gone and only named in a table."""


def part_of(name: str, parts: int = len(PARTS)) -> int:
    """The part a file belongs to, by its name alone."""
    return crc32(name.encode()) % parts


@cache
def python_files(folder: str) -> tuple[str, ...]:
    """The Python files below `folder`, by their path in the repository."""
    return tuple(sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / folder).rglob("*.py")))


@cache
def text_of(name: str) -> str:
    """What the file holds; a file that is gone holds nothing."""
    path = ROOT / name
    return path.read_text(encoding="utf-8") if path.is_file() else ""


@cache
def tree_of(name: str) -> ast.Module:
    """The parsed file."""
    return ast.parse(text_of(name))
