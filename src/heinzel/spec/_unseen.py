"""Characters nobody sees: a person who is asked about a text must see all of what it holds (ADR 0193).

`clean_text` takes out what could hide or reorder text on a screen. That is too little where somebody approves a text
word for word: more characters than those show nothing, and enough of them in a row can carry a whole message. Here is
the rest of them, and the one exception a reader would miss, the joiner and the style mark of an emoji.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Mapping
from typing import Final, cast

_UNSEEN: Final = (
    "[\\x00-\\x08\\x0b-\\x1f\\x7f-\\x9f"  # as in `clean_text`: controls but tab and newline
    "\\u00ad\\u034f\\u061c\\u115f\\u1160\\u17b4\\u17b5\\u180b-\\u180f"  # soft hyphen, joiners, fillers, selectors
    "\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f"  # zero-width characters, separators, directions, invisible signs
    "\\u2800\\u3164\\uffa0"  # letters and signs that are drawn as nothing
    "\\ud800-\\udfff\\ufe00-\\ufe0f\\ufeff\\ufff0-\\ufffc"  # lone surrogates, style marks, byte order mark, anchors
    "\\U0001bca0-\\U0001bca3\\U0001d173-\\U0001d17a"  # shorthand and music controls
    "\\U000e0000-\\U000e0fff]"  # tags and the other style marks
)
_BASE: Final = (
    "[\\u00a9\\u00ae\\u203c\\u2049\\u2122\\u2139\\u2190-\\u21ff\\u2300-\\u23ff\\u2460-\\u24ff\\u25a0-\\u27bf"
    "\\u2900-\\u297f\\u2b00-\\u2bff\\u3030\\u303d\\u3297\\u3299\\U0001f000-\\U0001faff]"
)
_STYLED: Final = f"{_BASE}[\\ufe0e\\ufe0f]?"
_FOUND = re.compile(f"({_STYLED}(?:\\u200d{_STYLED})*|[0-9#*]\\ufe0f\\u20e3)|{_UNSEEN}")
"""An emoji with what belongs to it, which stays, or one character nobody sees."""
_LINE_END = re.compile(r"(?<![^\S\n])[^\S\n]++(?=\n|\Z)")
"""The blanks at the end of a line: which ones and how many there are, nobody sees. Each run is looked at once."""


def without_unseen(value: object) -> object:
    """`value`, a text or JSON with texts in it, without the characters nobody sees; also in the names of its fields.

    Blanks at the end of a line go too. A text of nothing but blanks stays, for that is what it says.
    """
    if isinstance(value, str):
        text = _FOUND.sub(lambda found: found[1] or "", value)
        return _LINE_END.sub("", text) if text.strip() else text
    if isinstance(value, Mapping):
        fields = cast("Mapping[object, object]", value)
        return {without_unseen(name): without_unseen(each) for name, each in fields.items()}
    if isinstance(value, list):
        return [without_unseen(each) for each in cast("list[object]", value)]
    return value


def show_unseen(text: str) -> str:
    """`text` with each character nobody sees written out, `⟨U+202E⟩`, where it must stay what it is."""
    ends = _LINE_END.sub(lambda found: "".join(map(_written_out, found[0])), text)
    return _FOUND.sub(lambda found: found[1] or _written_out(found[0]), ends)


def _written_out(character: str) -> str:
    return f"⟨U+{ord(character):04X}⟩"


__all__ = ["show_unseen", "without_unseen"]
