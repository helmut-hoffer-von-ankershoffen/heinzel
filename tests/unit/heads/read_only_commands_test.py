"""The web app runs a command from a model's text at once only when it is on this list of what only reads (ADR 0045).

It is generated from the operations' own `read_only`, core's only: a plugin's command is typed and waits.
Regenerate after adding or changing an operation with:

    uv run python tests/unit/heads/read_only_commands_test.py --write
"""

import re
import sys
from pathlib import Path

import pytest

from heinzel.kernel import Kernel, command_words, discover, exposed

pytestmark = pytest.mark.unit

LIST = Path(__file__).resolve().parents[3] / "web" / "src" / "lib" / "readOnlyCommands.ts"
HEADER = """\
// Core's commands that only read: generated from each operation's `read_only` by
// `uv run python tests/unit/heads/read_only_commands_test.py --write`, never edited by hand.
"""


def read_only() -> tuple[list[str], list[str]]:
    """The commands that only read: whole ones, and those that also have commands below them."""
    items = exposed(Kernel(records=discover(plugins=False)[0]), "cli")
    every = [" ".join(command_words(item.path)) for item in items]
    reading = sorted({" ".join(command_words(item.path)) for item in items if item.operation.read_only})
    above = [path for path in reading if any(other.startswith(path + " ") for other in every)]
    return [path for path in reading if path not in above], above


def rendered() -> str:
    whole, above = read_only()
    parts = [HEADER]
    for name, comment, paths in (
        ("READ_ONLY", "Whatever follows these words is an argument of the command.", whole),
        ("READ_ONLY_ABOVE", "These have commands below them that may write: only options may follow.", above),
    ):
        lines = "".join(f'  "hz {path}",\n' for path in paths)
        parts.append(f"\n/** {comment} */\nexport const {name}: ReadonlySet<string> = new Set([\n{lines}]);\n")
    return "".join(parts)


def test_the_list_is_what_the_operations_say():
    assert LIST.read_text(encoding="utf-8") == rendered(), "run this file with --write"


def test_nothing_that_writes_is_on_it_or_below_it():
    items = exposed(Kernel(records=discover(plugins=False)[0]), "cli")
    writing = {" ".join(command_words(item.path)) for item in items if not item.operation.read_only}
    listed = set(re.findall(r'^  "hz ([^"]+)",$', LIST.read_text(encoding="utf-8"), re.MULTILINE))
    whole, above = read_only()
    assert listed == {*whole, *above}
    assert not listed & writing
    assert not [path for path in writing if any(path.startswith(other + " ") for other in whole)]


if __name__ == "__main__" and "--write" in sys.argv:
    LIST.write_text(rendered(), encoding="utf-8")
