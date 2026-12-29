"""The list of the skills as every turn hears it, short enough to go along with a talk (ADR 0237).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Sequence
from typing import Final

MOST: Final = 1_500
"""The most letters of the list that goes along with a talk."""
_LEAST: Final = 30
_TOLD: Final = (
    "Skills: how things are done for your person, written down step by step. Before you begin with something one of "
    "them fits, open it with skill_open and go by it. They are:"
)


def told(entries: Sequence[tuple[str, str]], most: int = MOST) -> str | None:
    """The list as every turn hears it: names and what each is for, cut evenly where there are too many."""
    if not entries:
        return None
    room = most - len(_TOLD)
    bare = [f"\n- {name}" for name, _ in entries]
    left = room - sum(map(len, bare)) - 2 * len(entries)
    lengths = sorted(len(about) for _, about in entries)
    for at, length in enumerate(lengths):  # the short ones stay whole, and the long ones share what they leave
        share = left // (len(lengths) - at)
        if length > share:
            break
        left -= length
    else:
        share = lengths[-1]
    if share >= _LEAST:
        return _TOLD + "".join(f"{line}: {_cut(about, share)}" for line, (_, about) in zip(bare, entries, strict=True))
    said, more = "", len(bare)
    for line in bare:
        if len(said) + len(line) > room - 70:
            break
        said, more = said + line, more - 1
    return _TOLD + said + (f"\n{more} more; skill_open without a name lists all of them." if more else "")


def _cut(text: str, length: int) -> str:
    return text if len(text) <= length else f"{text[: length - 1].rstrip()}…"


__all__ = ["MOST", "told"]
