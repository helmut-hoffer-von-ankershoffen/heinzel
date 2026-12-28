"""Which of two states of a skill is the newer one, and what hz last knew of each (ADR 0246, point 14).

A person has some dozens of skills, not 100,000 files, so nothing here counts: each state has a random stamp and keeps
the stamps of those before it. A state that names another one among them came after it. A list that came back from a
backup can't count a number twice then: whatever is changed on it is a stranger to what the other Macs have, and both
stay. A state longer ago than the stamps go back counts as a stranger, too.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._skill_text",
]

import hashlib
from dataclasses import dataclass, replace
from pathlib import Path
from secrets import token_hex
from typing import Final

from pydantic import TypeAdapter, ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._skill_between import Facts
from heinzel.modules.heinzel._skill_text import name_for
from heinzel.services.core._private_control import private_write
from heinzel.spec._skill_declarations import MAX_NAME

STAMP: Final = 16
"""Letters of a stamp."""
MOST_BEFORE: Final = 100
MOST_ASIDE: Final = 20
_MOST_FROM: Final = 20
"""Letters of the Mac in the name of a second skill."""


@dataclass(frozen=True, slots=True)
class SkillLine:
    """One skill in one state, or that it is gone."""

    name: str
    stamp: str
    before: tuple[str, ...]
    """The stamps of the states it came from, the newest first."""
    print: str | None
    """None once it is deleted."""
    at: float
    by: str
    """What the Mac is called it was changed on."""
    aside: tuple[str, ...] = ()
    """Those among the states before it that got a second name when two were changed. A Mac that still has one of them
    hears so that its text goes on under that name, though another Mac has settled the two already."""
    kept: int = 0
    """How often the person kept it here; this Mac's own."""
    facts: Facts | None = None
    """Of a deleted one: its own store forgets it after 30 days, and a Mac may be off for longer."""


def changed(before: SkillLine | None, now: SkillLine) -> SkillLine:
    """`now` as the state after `before`."""
    came = (before.stamp, *before.before) if before is not None else ()
    aside = before.aside if before is not None else ()
    return replace(now, stamp=token_hex(STAMP // 2), before=came[:MOST_BEFORE], aside=aside)


def newer(one: SkillLine, other: SkillLine) -> bool:
    """Whether `one` came after `other`."""
    return other.stamp in one.before


def settled(mine: SkillLine | None, theirs: SkillLine) -> tuple[SkillLine, SkillLine | None]:
    """What has its name from now on, and which of the two needs another one; the same on every Mac.

    A change wins over a deletion. Of two changes the first one keeps the name.
    """
    if mine is None or newer(theirs, mine):
        was_apart = mine is not None and mine.stamp in theirs.aside and mine.print not in {None, theirs.print}
        return theirs, mine if was_apart else None
    if mine.stamp == theirs.stamp or newer(mine, theirs):
        return mine, None
    first, second = sorted((mine, theirs), key=_order)
    came = dict.fromkeys([first.stamp, second.stamp, *_by_turns(first.before, second.before)])
    apart = second if second.print not in {None, first.print} else None
    aside = dict.fromkeys([*([second.stamp] if apart else []), *_by_turns(first.aside, second.aside)])
    both = replace(
        first,
        stamp=_hash("both", *sorted((mine.stamp, theirs.stamp))),
        before=tuple(came)[:MOST_BEFORE],
        aside=tuple(aside)[:MOST_ASIDE],
    )
    return both, apart


def _order(line: SkillLine) -> tuple[bool, float, str, str]:
    return line.print is None, line.at, line.print or "", line.stamp


def _by_turns(one: tuple[str, ...], other: tuple[str, ...]) -> list[str]:
    longest = max(len(one), len(other))
    return [each for at in range(longest) for each in (*one[at : at + 1], *other[at : at + 1])]


def second_name(line: SkillLine) -> str:
    """What the second of two is called: “offer-from-mini”, or with a piece of its hash once there is one like that."""
    try:
        said = "-from-" + name_for(line.by)[:_MOST_FROM].rstrip("-")
    except HeinzelError:
        said = "-from-another-mac"
    if line.name.endswith(said):
        said = f"-{(line.print or '')[:6]}"
    return line.name[: MAX_NAME - len(said)].rstrip("-") + said


def set_aside(line: SkillLine, name: str, print_: str) -> SkillLine:
    """`line` under its second name with the text it has there; its states begin anew, alike on every Mac."""
    return SkillLine(name, _hash("aside", line.stamp, name, print_), (), print_, line.at, line.by)


def _hash(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:STAMP]


_LINES: Final = TypeAdapter(list[SkillLine])


def read_lines(path: Path) -> dict[str, SkillLine]:
    """What hz last knew. A damaged list is none: then every skill counts as new, and nothing is lost by that.

    Raises:
        HeinzelError: If it is there and can't be read now.
    """
    try:
        return {each.name: each for each in _LINES.validate_json(path.read_bytes())}
    except (FileNotFoundError, ValidationError):
        return {}
    except OSError as exc:
        msg = "What hz knows of the skills on your other Macs can't be read now"
        raise HeinzelError(msg) from exc


def write_lines(path: Path, lines: dict[str, SkillLine]) -> None:
    """Keep it, whole or not at all."""
    private_write(path, _LINES.dump_json(sorted(lines.values(), key=lambda each: each.name)).decode())


__all__ = [
    "MOST_ASIDE",
    "MOST_BEFORE",
    "STAMP",
    "SkillLine",
    "changed",
    "newer",
    "read_lines",
    "second_name",
    "set_aside",
    "settled",
    "write_lines",
]
