"""Tries a rule once before it is set: what each part says now, and what is odd about the whole (ADR 0264).

So no rule is set blind. A part that hz can't look at is refused with the reason; what is so already, always or never,
is told to the Heinzel, which mends the rule itself.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._rule_places",
    "heinzel.modules.heinzel._rule_sources",
    "heinzel.modules.heinzel._rule_words",
    "heinzel.modules.heinzel._rules",
    "heinzel.modules.heinzel._two_places",
]

import contextlib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from itertools import combinations, pairwise, product
from math import prod
from typing import TYPE_CHECKING, Any, Final

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._rule_models import (
    Comparison,
    Group,
    Literals,
    Part,
    Rule,
    as_rule,
    comparisons,
    holds,
    minutes_of_day,
    truth,
    with_these,
    written,
)
from heinzel.modules.heinzel._rule_places import places_of, touch
from heinzel.modules.heinzel._rule_sources import Look, Value, found, source_of
from heinzel.modules.heinzel._rule_words import clause, compared, in_words, notation, of_others
from heinzel.modules.heinzel._rules import in_plain, names_of
from heinzel.modules.heinzel._two_places import answering
from heinzel.spec._place import kilometres, who_asks

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

_CASES: Final = 20_000
"""How many cases hz works through to see whether a rule is always or never so."""
_EARTH: Final = 111.0
"""Kilometres in one degree of latitude."""


@dataclass(frozen=True, slots=True)
class Tried:
    """A rule as hz keeps it, and what it says now."""

    rule: Rule
    values: list[Value]
    held: list[bool | None]
    outcome: bool | None
    notes: list[str]
    names: Mapping[str, str]

    @property
    def text(self) -> str:
        """All of it for the Heinzel that wrote the rule."""
        said = self.rule.said.en if self.rule.said is not None else ""
        lines = [f"The rule in hz's words: it runs {said}. What each part says now:"]
        parts = notation(self.rule, self.names)
        lines += [f"{'  ' * line.depth}{line.text}{self._beside(line.part)}" for line in parts]
        whole = {True: "true", False: "not true", None: "not known"}[self.outcome]
        lines.append(f"The whole is {whole} now.")
        if outside := [f"{at + 1}: {_shown(each)}" for at, each in enumerate(self.values) if each.outside]:
            lines.append(of_others(outside))
        return "\n".join([*lines, *self.notes])

    def _beside(self, part: int | None) -> str:
        if part is None:
            return ""
        value, held = self.values[part], self.held[part]
        if value.value is None:
            return f"    [not known: {value.why}]"
        shown = f"value {part + 1} below" if value.outside else _shown(value)
        return f"    [now {shown}: {'so' if held else 'not so'}]"


def _shown(value: Value) -> str:
    return value.shown or in_plain(value.value)


def try_rule(kernel: "Kernel", crud: "SessionCrud", session: str, said: Mapping[str, Any], now: datetime) -> Tried:
    """The rule somebody wrote, as hz keeps it, looked at once.

    Raises:
        HeinzelError: If it can't be watched, or can never turn; the text says how it is right.
    """
    try:
        rule = as_rule(said)
    except ValidationError as exc:
        msg = f"This rule does not fit: {exc.errors()[0]['msg'].removeprefix('Value error, ')}"
        raise HeinzelError(msg) from None
    look = Look(kernel, crud, session, now, trial=True)
    with (
        contextlib.nullcontext() if who_asks() is not None else answering(kernel, {}, now)
    ):  # who asks from outside stays
        each = [_agreed(look, one) for one in rule.comparisons]
        values = [found(look, one, {}) for one in each]
    held = [None if v.value is None else holds(one, v.value, None) for one, v in zip(each, values, strict=True)]
    for one, value, so in zip(each, values, held, strict=True):
        if value.value is not None and so is None:
            msg = (
                f"“{compared(one, names_of(kernel, session))}” can't be compared: its value now is {_shown(value)[:80]}"
            )
            raise HeinzelError(msg)
    tree, names = with_these(rule.tree, each), names_of(kernel, session)
    kept = Rule(when=written(tree), wake=rule.wake)
    kept = kept.model_copy(update={"said": in_words(kept, names)})
    after = [False if one.within is not None and so else so for one, so in zip(each, held, strict=True)]
    outcome = truth(tree, after)
    notes = [*_odd(tree, kernel, names), *_touching(kept, kernel), *_already(kept, outcome)]
    if unknown := sum(value.value is None for value in values):
        notes.append(
            f"{'One part is' if unknown == 1 else f'{unknown} parts are'} not known now. What is not known wakes "
            "nobody and changes nothing. Say so to your person, with the reason, if the rule hangs on it."
        )
    return Tried(kept, values, held, outcome, notes, names)


def _agreed(look: Look, each: Comparison) -> Comparison:
    """The comparison as its source keeps it.

    Raises:
        HeinzelError: If its source can't be asked so.
    """
    kind, source = source_of(each)
    if each.way not in source.ways:
        msg = f"{kind} goes with {' or '.join(sorted(source.ways))}, not with {each.way}"
        raise HeinzelError(msg)
    if each.at is not None and source.place == "none":
        msg = f"{kind} has no place: leave out at"
        raise HeinzelError(msg)
    kept = source.agreed(look, each)
    source.fits(look, kept)
    return kept


def _touching(rule: Rule, kernel: "Kernel") -> list[str]:
    """A word for each two places of a rule whose circles meet: on the way from the one to the other nothing turns."""
    places = places_of(kernel)
    asked_for = {one.at for one in rule.comparisons if one.of == "near"}
    near = [each for each in places.all() if each.id in asked_for] if places is not None and len(asked_for) > 1 else []
    return [
        f"Careful: the circles of “{one.name}” and “{other.name}” touch, so your person can be at both, and going from "
        "the one to the other may turn nothing. Tell them; a smaller distance for one of them can mend it."
        for one, other in combinations(near, 2)
        if touch(one, other)
    ]


def _already(rule: Rule, outcome: bool | None) -> list[str]:
    if outcome is None:
        return []
    if rule.wake == "true" and outcome:
        now = "It is true already now, which wakes nobody: you wake the next time it becomes true. "
        return [f"{now}If your person means right now, tell them so."]
    if rule.wake == "false" and not outcome:
        now = "It is not true now, so nothing can end yet: it has to become true first. "
        return [f"{now}Is what they wait for running at all? Tell them."]
    return []


# Always and never -----------------------------------------------------------------------------------------------------


def _odd(tree: Part, kernel: "Kernel", names: Mapping[str, str]) -> list[str]:
    """Which parts of a rule are always or never so, whatever the world does.

    Raises:
        HeinzelError: If the whole of it is: then it would never turn.
    """
    if isinstance(tree, Comparison) and tree.way == "changes":
        return []  # the previous reading is unknown at setup
    if (cases := _cases(tree, kernel)) is None:
        return []
    groups = list(_groups(tree, 0))
    seen = [set[bool | None]() for _ in groups]
    for case in cases:
        for (part, first), found_ in zip(groups, seen, strict=True):
            found_.add(truth(part, case[first : first + len(comparisons(part))]))
    notes = list[str]()
    for at, ((part, _), found_) in enumerate(zip(groups, seen, strict=True)):
        if len(found_) != 1:
            continue
        always = True in found_
        if at == 0:
            msg = (
                f"This rule is {'always' if always else 'never'} true, so it would never wake you. Write another one. "
                f"{_HINT if always else 'Look at what stands together under all.'}"
            )
            raise HeinzelError(msg)
        words = _words(part, names)
        notes.append(
            f"Careful: this part is {'always' if always else 'never'} true: {words}. {_HINT if always else ''}"
        )
    return [note.strip() for note in notes]


_HINT: Final = (
    "Whoever is at one place is always away from the other, so “leaves this or that place” is not either of them being "
    'false, but {"not": {"any": [near the one, near the other]}}, or near with is false and within for each.'
)


def _words(part: Part, names: Mapping[str, str]) -> str:
    if isinstance(part, Comparison):
        return clause(part, names, "en")
    return f"{part.how} of " + "; ".join(clause(each, names, "en") for each in comparisons(part))


def _groups(part: Part, first: int) -> Iterator[tuple[Part, int]]:
    """Every part of the tree with the number of its first comparison, the whole first.

    Yields:
        Each part, and that number.
    """
    yield part, first
    if isinstance(part, Group):
        for each in part.parts:
            yield from _groups(each, first)
            first += len(comparisons(each))


def _cases(tree: Part, kernel: "Kernel") -> Iterator[list[bool | None]] | None:
    """What the comparisons can say together, over all values that matter; None when there are too many."""
    each = comparisons(tree)
    where = [at for at, one in enumerate(each) if one.of in {"near", "distance"}]
    others = dict[str, list[int]]()
    for at, one in enumerate(each):
        if at not in where:
            others.setdefault(one.asks, []).append(at)
    choices: list[list[dict[int, bool]]] = [_whereabouts([(at, each[at]) for at in where], kernel)] if where else []
    choices += [_samples([(at, each[at]) for at in ats]) for ats in others.values()]
    choices += [[{at: True}, {at: False}] for at, one in enumerate(each) if one.within is not None]
    if prod(len(choice) for choice in choices) > _CASES:
        return None
    return (_case(len(each), chosen) for chosen in product(*choices))


def _case(many: int, chosen: "tuple[dict[int, bool], ...]") -> list[bool | None]:
    said: list[bool | None] = [None] * many
    for one in chosen:  # those of `within` come last: what is no longer new does not count
        for at, so in one.items():
            said[at] = so if said[at] is None else bool(said[at]) and so
    return said


def _samples(asked: list[tuple[int, Comparison]]) -> list[dict[int, bool]]:
    """What the comparisons of one and the same thing say for each value that makes a difference."""
    first = asked[0][1]
    values = _source_values(first)
    if not values:
        limits = sorted({_number(one.value) for _, one in asked if one.way in {"more", "less"}})
        between = [(a + b) / 2 for a, b in pairwise(limits)]
        numbers = [*limits, *between, limits[0] - 1, limits[-1] + 1] if limits else []
        named = [text for _, one in asked if one.way in {"is", "is_not"} for text in _several(one.value)]
        flips = [not text for text in named if isinstance(text, bool)]
        values = (*numbers, *named, *flips, *([] if flips and not numbers else ["\0another"]))
    return [{at: holds(one, value, None) is True for at, one in asked} for value in values]


def _source_values(each: Comparison) -> tuple[Literals, ...]:
    try:
        return source_of(each)[1].values
    except HeinzelError:
        return ()


def _several(value: Literals) -> tuple[Literals, ...]:
    return value if isinstance(value, tuple) else (value,)


def _number(value: Literals) -> float:
    if isinstance(value, str):
        return minutes_of_day(value)
    return float(value) if isinstance(value, int | float) else 0.0


def _whereabouts(asked: list[tuple[int, Comparison]], kernel: "Kernel") -> list[dict[int, bool]]:
    """What the comparisons of where the person is say, for each place they can be: at one of them, near or far."""
    service = places_of(kernel)
    known = {one.id: one for one in service.all()} if service is not None else {}
    used = [known[at] for at in dict.fromkeys(str(one.at) for _, one in asked) if at in known]
    reach = sorted(
        {known[str(one.at)].km if one.of == "near" else _number(one.value) for _, one in asked if one.at in known}
    )
    points = [(place.latitude, place.longitude) for place in used]
    steps = [0.0, *(limit * by / _EARTH for limit in reach for by in (0.9, 1.1))]
    spots = [(lat + step, lon) for lat, lon in points for step in steps]
    spots += [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a in points for b in points if a < b]
    spots.append((-89.0, 0.0))  # nobody's place: far from all of them

    def says(one: Comparison, spot: tuple[float, float]) -> bool:
        if (place := known.get(str(one.at))) is None:
            return False
        km = kilometres((place.latitude, place.longitude), spot)
        return holds(one, km <= place.km if one.of == "near" else km, None) is True

    return [{at: says(one, spot) for at, one in asked} for spot in spots]


__all__ = ["Tried", "try_rule"]
