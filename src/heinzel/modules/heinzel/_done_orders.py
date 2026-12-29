"""What came back from a tool without the lines hz wrote for the AI, and one that was cut as the text it is (ADR 0252).

An answer of hz's own tools tells the AI how to go on, such as what to say of a card or where to look for the rest.
Its person reads what came back and is told no such thing.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
import re
from typing import Final, cast

CUT: Final = "…(cut)"
"""How a result ends that was too long for the AI (`_tool_presentation.result_text`)."""
_FIELDS: Final = frozenset({"for your person"})
"""What hz says to the AI in a result that is data."""
_PLACE: Final = r"[^\n]*/printed-\d/[^\n]*"
"""The file with all that a command printed, in the folder of hz's own records."""
_LINES: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(rf"\n?^All it printed is in {_PLACE}; look for what you need there with rg\.$", re.MULTILINE),
    re.compile(rf"\n?^All of it is in {_PLACE}\.$", re.MULTILINE),
    re.compile(r" \(action [\w-]+\)(?=\. Tell them briefly)"),
    re.compile(r" Tell them briefly what it will do and why, then stop; don't call it again\."),
)
_HALF: Final = re.compile(r"(?<!\\)((?:\\\\)*)\\(?:u[0-9a-fA-F]{0,3})?$")
"""A sign that the cut went through."""


def for_a_person(content: object) -> object:
    """The same without what only the AI was told."""
    if isinstance(content, str):
        for line in _LINES:
            content = line.sub("", content)
        return content
    if isinstance(content, dict):
        return {name: value for name, value in cast("dict[str, object]", content).items() if name not in _FIELDS}
    return content


def text_that_was_cut(content: str) -> str | None:
    """The text of a result that is one long string of JSON and lost its end; None for anything else."""
    if not content.startswith('"') or not content.endswith(CUT):
        return None
    try:
        text = json.loads(_HALF.sub(r"\1", content.removesuffix(CUT)) + '"')
    except ValueError:
        return None
    # Half a sign of two parts would be no text any more.
    return f"{text.encode('utf-8', 'ignore').decode()}…" if isinstance(text, str) else None


__all__ = ["CUT", "for_a_person", "text_that_was_cut"]
