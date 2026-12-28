"""Which state of a skill is the newer one: all Macs come to the same end, and no text is lost (ADR 0246, point 14)."""

import random

import pytest

from heinzel.modules.heinzel._skill_states import (
    MOST_BEFORE,
    SkillLine,
    changed,
    newer,
    second_name,
    set_aside,
    settled,
)

pytestmark = pytest.mark.unit

MACS = ("mini", "air", "pro")


def write(before, name, text, at, by):
    return changed(before, SkillLine(name, "", (), text, at, by))


def hears(mine: dict, theirs: dict) -> None:
    """What one Mac makes of the list of another."""
    for line in [*theirs.values()]:
        _take(mine, line)


def _take(mine, line):
    known = mine.get(line.name)
    if known is not None and (known.stamp == line.stamp or newer(known, line)):
        return
    if known is None and line.print is None:
        return
    first, second = settled(known, line)
    if second is not None:
        name = second_name(second)
        _take(mine, set_aside(second, name, f"{second.print}~"))
    mine[line.name] = first


@pytest.mark.parametrize("seed", range(150))
def test_three_macs_in_a_row_end_alike_and_keep_every_last_text(seed):
    dice, macs = random.Random(seed), {name: {} for name in MACS}  # noqa: S311 - only to try many orders
    pairs = [("mini", "air"), ("air", "pro")]
    for clock in range(1, 13):
        mac = dice.choice(MACS)
        if dice.random() < 0.5:
            before = macs[mac].get("water")
            gone = before is not None and before.print is not None and dice.random() < 0.2
            macs[mac]["water"] = write(before, "water", None if gone else f"{clock:06}", clock, mac)
        else:
            one, other = dice.choice(pairs)
            hears(macs[one], macs[other])
            hears(macs[other], macs[one])
    last = {line.print for mac in macs.values() for line in mac.values() if line.print and _is_last(line, macs)}
    for _ in range(6):
        for one, other in pairs:
            hears(macs[one], macs[other])
            hears(macs[other], macs[one])
    ends = [{name: (line.stamp, line.print) for name, line in mac.items()} for mac in macs.values()]
    assert ends[0] == ends[1] == ends[2]
    texts = {text.rstrip("~") for _, text in ends[0].values() if text}
    assert {each.rstrip("~") for each in last} <= texts


def _is_last(line, macs) -> bool:
    """Whether no Mac has written on from this state."""
    return not any(newer(other, line) for mac in macs.values() for other in mac.values())


def test_a_state_from_very_long_ago_is_a_stranger_and_not_older():
    first = line = write(None, "water", "a" * 6, 1, "mini")
    for count in range(MOST_BEFORE + 1):
        line = write(line, "water", f"{count:06}", count, "mini")
    assert settled(first, line)[1] is not None


@pytest.mark.parametrize(("name", "by", "second"), [
    ("water", "Mac mini", "water-from-mac-mini"),
    ("water-from-mac-mini", "Mac mini", "water-from-mac-mini-abc123"),
    ("water", "...", "water-from-another-mac"),
    ("w" * 64, "air", "w" * 55 + "-from-air"),
])  # fmt: skip
def test_the_second_name(name, by, second):
    assert second_name(SkillLine(name, "", (), "abc123def", 0, by)) == second
