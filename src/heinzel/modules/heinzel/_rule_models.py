"""The rule by which a task runs on a trigger: comparisons joined by and, or and not, at any depth (ADR 0264).

A rule is stored as the JSON it was written in, brought into one form: that is what a person can ask to see. Here it is
read into a small tree, and refused when it is too long, too deep, or says two things at once. What a comparison asks
is the business of its source (`_rule_sources`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Literal, cast

from pydantic import ConfigDict, Field, JsonValue, field_validator, model_validator

from heinzel.spec._model import BaseModel

HERE: Final = "here"
"""At the place where the person is now, wherever that is."""
WORKSPACE: Final = "workspace"
"""At the place of this Mac."""
MOST: Final = 8
"""How many parts stand together in one all or any."""
DEEP: Final = 4
COMPARISONS: Final = 12
BYTES: Final = 4096
_TEXTS: Final = 7
_TEXT: Final = 200
_SPEC: Final = 1500
_WITHIN: Final = (10, 120)
_EVERY: Final = (1, 1440)
_GROUPS: Final[tuple[Literal["all", "any", "not"], ...]] = ("all", "any", "not")
_WAYS: Final = ("more", "less", "is", "is_not", "changes")
_BESIDE: Final = frozenset({"of", "at", "back", "unit", "within", "every", *_WAYS})
_CLOCK: Final = re.compile(r"(?:[01]?\d|2[0-3]):[0-5]\d")
_NUMBER: Final = re.compile(r"[+-]?\d{1,300}(?:\.\d{1,300})?", re.ASCII)

type Way = Literal["more", "less", "is", "is_not", "changes"]
type Literals = bool | float | str | tuple[str, ...]
"""What a value is compared with: yes or no, a number, a clock time or a text, or one of several texts."""
type Part = Comparison | Group
type Wake = Literal["true", "false", "both"]


@dataclass(frozen=True, slots=True)
class Comparison:
    """One thing that is looked at, and what it is compared with."""

    of: str
    """The property, such as `weather`; or the kind of the source, such as `file`, whose words stand in `spec`."""
    way: Way
    value: Literals
    at: str | None = None
    """The id of a place the person named, `here` or `workspace`; None where the property has no place."""
    back: float | str | None = None
    """Once it is so, it stays so until the value has passed this."""
    unit: str = ""
    within: int | None = None
    """It counts only so many minutes after it has turned so."""
    every: int | None = None
    """Look only every so many minutes; None: as often as its source finds right."""
    spec: Mapping[str, JsonValue] = field(default_factory=dict[str, JsonValue])

    @property
    def asks(self) -> str:
        """What is looked at, whatever it is compared with: two that ask the same are looked at once."""
        return json.dumps([self.of, self.at, dict(self.spec)], sort_keys=True, ensure_ascii=False)


@dataclass(frozen=True, slots=True)
class Group:
    """All of these, any of these, or not this."""

    how: Literal["all", "any", "not"]
    parts: "tuple[Part, ...]"


class RuleWords(BaseModel):
    """The rule as one plain sentence, written by hz when the rule was set."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    en: str = Field(description="In English.")
    de: str = Field(description="In German.")
    expression: str = Field(default="", description="The expression, one part a line, as `task-rule` shows it.")


class Rule(BaseModel):
    """When something is so, a task runs: comparisons joined by all, any and not."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    when: dict[str, JsonValue] = Field(
        description='What must be so, like {"any": [{"of": "degrees", "at": "home", "less": 0, "back": 2}, …]}.'
    )
    wake: Wake = Field(
        default="true", description="Run when it becomes true, when it stops being true, or at both, once each time."
    )
    said: RuleWords | None = Field(
        default=None,
        description="The same as a sentence, as hz wrote it when the rule was set.",
        exclude_if=lambda value: value is None,
    )

    @field_validator("when")
    @classmethod
    def in_one_form(cls, when: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """The expression as hz keeps it.

        Raises:
            ValueError: If it is too long or too deep, or says two things at once.
        """
        return written(read(when))

    @model_validator(mode="after")
    def turns_once(self) -> "Rule":
        """What counts only for a while goes with waking when it becomes so; it always stops being so by itself.

        Raises:
            ValueError: If the rule wakes at its end, too, or `within` stands under a not.
        """
        if any(each.way == "changes" for each in self.comparisons) and (
            self.wake != "true" or set(self.when) - {"of", "at", "changes", "every"} or self.when.get("of") != "weather"
        ):
            msg = 'Use {"of": "weather", "changes": true} alone, with an optional place and the default wake'
            raise ValueError(msg)
        if self.wake != "true" and any(each.within is not None for each in self.comparisons):
            msg = (
                'within goes only with wake "true": such a thing always ends by itself after those minutes. For both, '
                "leave it out and write each place once: that wakes you when it begins and when it ends"
            )
            raise ValueError(msg)
        return self

    @property
    def tree(self) -> Part:
        """The expression."""
        return read(self.when)

    @property
    def comparisons(self) -> list[Comparison]:
        """Its comparisons, in the order they are written; their number is their name in the memory."""
        return comparisons(self.tree)

    @property
    def digest(self) -> str:
        """What the memory of a rule belongs to: another expression begins anew, other words for it don't."""
        text = json.dumps([self.when, self.wake], sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(text.encode()).hexdigest()[:16]


def comparisons(part: Part) -> list[Comparison]:
    """The comparisons below `part`, in the order they are written."""
    return [part] if isinstance(part, Comparison) else [each for one in part.parts for each in comparisons(one)]


def read(when: object) -> Part:
    """The tree of an expression.

    Raises:
        ValueError: If it is none; the words are for the Heinzel that wrote it.
    """
    try:
        size = len(json.dumps(when, ensure_ascii=False).encode())
    except (TypeError, ValueError, RecursionError):
        msg = "The rule is no plain JSON"
        raise ValueError(msg) from None
    if size > BYTES:
        msg = f"The rule is too long: {BYTES} bytes are the most"
        raise ValueError(msg)
    tree = _part(when, 1)
    if len(comparisons(tree)) > COMPARISONS:
        msg = f"A rule holds {COMPARISONS} comparisons at most"
        raise ValueError(msg)
    return tree


def _part(said: object, depth: int, *, turned: bool = False) -> Part:
    if not isinstance(said, dict):
        msg = 'Each part is an object: {"all": […]}, {"any": […]}, {"not": …} or a comparison with "of"'
        raise ValueError(msg)  # noqa: TRY004 - pydantic makes a sentence of a ValueError
    table = cast("dict[str, object]", said)
    groups: list[Literal["all", "any", "not"]] = [name for name in _GROUPS if name in table]
    if not groups:
        return _comparison(table, turned=turned)
    if len(table) != 1:
        msg = f'Beside "{groups[0]}" nothing else stands in the same object; put it into the list'
        raise ValueError(msg)
    if depth >= DEEP:
        msg = f"A rule goes {DEEP} levels deep at most"
        raise ValueError(msg)
    how = groups[0]
    if how == "not":
        return Group("not", (_part(table["not"], depth + 1, turned=True),))
    parts = table[how]
    if not isinstance(parts, list) or not 2 <= len(cast("list[object]", parts)) <= MOST:  # noqa: PLR2004 - two make a pair
        msg = f'"{how}" takes a list of 2 to {MOST} parts'
        raise ValueError(msg)
    return Group(how, tuple(_part(each, depth + 1, turned=turned) for each in cast("list[object]", parts)))


_LIKE: Final = (
    'What hz looks at stands in of: {"of": "near", "at": "home", "is": false}, {"of": {"file": "todo.md", "take": '
    '"open"}, "more": 10}, {"of": {"judge": {…}}, "is": "angry"}'
)
"""The right form, said at once: models leave `of` out."""


def _comparison(said: Mapping[str, object], *, turned: bool) -> Comparison:
    if unknown := sorted(set(said) - _BESIDE):
        msg = (
            f"A comparison has no “{unknown[0][:40]}” beside of; it has of, at, one of {', '.join(_WAYS)}, and back, "
            f"unit, within. {_LIKE}"
        )
        raise ValueError(msg)
    ways = [name for name in _WAYS if name in said]
    if "of" not in said or len(ways) != 1:
        msg = f'A comparison says "of" and one of {", ".join(_WAYS)}. {_LIKE}'
        raise ValueError(msg)
    way = cast("Way", ways[0])
    of, spec = _asked(said["of"])
    at = _at(said.get("at"))
    unit = said.get("unit", "")
    if not isinstance(unit, str) or len(unit) > _TEXT:
        msg = '"unit" is a word'
        raise ValueError(msg)
    within = _minutes(said.get("within"), "within", _WITHIN)
    if within is not None and turned:
        opposite = '{"of": "near", "at": …, "is": false, "within": 15}'
        msg = f"within does not stand under a not: write the opposite, like {opposite}"
        raise ValueError(msg)
    if way == "changes" and (of != "weather" or said[way] is not True):
        msg = 'Use "changes": true for the weather'
        raise ValueError(msg)
    value = _value(way, said[way])
    return Comparison(
        of=of,
        way=way,
        value=value,
        at=at,
        back=_back(way, value, said.get("back")),
        unit=unit.strip(),
        within=within,
        every=_minutes(said.get("every"), "every", _EVERY),
        spec=spec,
    )


def fact_source(of: object, at: object) -> Comparison:
    """A source on its own. Its comparison fields are unused by a one-off read.

    Raises:
        ValueError: If the source or place is malformed.
    """
    name, spec = _asked(of)
    return Comparison(of=name, spec=spec, at=_at(at), way="is", value="")


def _at(at: object) -> str | None:
    if at is not None and (not isinstance(at, str) or not at.strip() or len(at) > _TEXT):
        msg = '"at" is the name of a place, here or workspace'
        raise ValueError(msg)
    return at.strip() if isinstance(at, str) else None


def _asked(of: object) -> tuple[str, dict[str, JsonValue]]:
    if isinstance(of, str) and of.strip():
        return of.strip().casefold().replace(" ", "_")[:_TEXT], {}
    if isinstance(of, dict) and of:
        spec = cast("dict[str, JsonValue]", of)
        if len(json.dumps(spec, ensure_ascii=False)) > _SPEC:
            msg = '"of" is too long'
            raise ValueError(msg)
        return "", spec  # its source is found by the words in it (`_rule_sources.source_of`)
    msg = '"of" is the name of a property, or an object that names a file, a tool, a program or the like'
    raise ValueError(msg)


def _minutes(said: object, name: str, bounds: tuple[int, int]) -> int | None:
    if said is None:
        return None
    if type(said) is not int or not bounds[0] <= said <= bounds[1]:
        msg = f'"{name}" is a number of minutes from {bounds[0]} to {bounds[1]}'
        raise ValueError(msg)
    return said


def _value(way: Way, said: object) -> Literals:
    if way in {"more", "less"}:
        if isinstance(said, str) and _CLOCK.fullmatch(said):
            return said.zfill(5)
        if isinstance(said, int | float) and not isinstance(said, bool) and abs(said) < 1e15:  # noqa: PLR2004 - no such count
            return said
        msg = f'"{way}" takes a number, or a clock time like 20:00'
        raise ValueError(msg)
    if isinstance(said, list):
        texts = cast("list[object]", said)
        if not 1 <= len(texts) <= _TEXTS or not all(isinstance(each, str) and 0 < len(each) <= _TEXT for each in texts):
            msg = f'"{way}" takes yes or no, a number, a text, or a list of 1 to {_TEXTS} texts'
            raise ValueError(msg)
        return tuple(cast("list[str]", texts)) if len(texts) > 1 else cast("list[str]", texts)[0]
    if isinstance(said, bool | int | float) or (isinstance(said, str) and 0 < len(said) <= _TEXT):
        return said
    msg = f'"{way}" takes yes or no, a number, or a text'
    raise ValueError(msg)


def _back(way: Way, value: Literals, said: object) -> float | str | None:
    if said is None:
        return None
    if (
        way not in {"more", "less"}
        or isinstance(value, str)
        or isinstance(said, bool)
        or not isinstance(said, int | float)
    ):
        msg = '"back" is a number beside more or less: once it is so, it stays so until the value has passed it'
        raise ValueError(msg)
    assert isinstance(value, int | float)  # noqa: S101 - of more and less only these are left
    if (said > value) if way == "more" else (said < value):
        side = "below" if way == "more" else "above"
        msg = f'"back" lies {side} the number of "{way}": it says where that ends again'
        raise ValueError(msg)
    return said


def written(part: Part) -> dict[str, JsonValue]:
    """The JSON of a tree, always in the same form."""
    if isinstance(part, Group):
        if part.how == "not":
            return {"not": written(part.parts[0])}
        return {part.how: [written(each) for each in part.parts]}
    value: JsonValue = list(part.value) if isinstance(part.value, tuple) else part.value
    said: dict[str, JsonValue] = {"of": dict(part.spec) or part.of}
    if part.at is not None:
        said["at"] = part.at
    said[part.way] = value
    beside: dict[str, JsonValue] = {
        "back": part.back,
        "unit": part.unit or None,
        "within": part.within,
        "every": part.every,
    }
    return said | {name: each for name, each in beside.items() if each is not None}


def with_these(part: Part, agreed: Sequence[Comparison]) -> Part:
    """The same tree with other comparisons, in the order of `comparisons`."""
    left = iter(agreed)

    def one(each: Part) -> Part:
        return (
            next(left) if isinstance(each, Comparison) else Group(each.how, tuple(one(inner) for inner in each.parts))
        )

    return one(part)


# How the values make an outcome ---------------------------------------------------------------------------------------


def minutes_of_day(clock: str) -> int:
    """20:00 as minutes since midnight."""
    return int(clock[:2]) * 60 + int(clock[3:])


def holds(each: Comparison, value: Literals, before: bool | None) -> bool | None:
    """Whether a known value fulfils the comparison; None when they can't be compared.

    `before`: what held at the last look. A number with a `back` stays as it was between the two.
    """
    if each.way == "changes":
        return False  # a trial has no previous observation to compare with
    if each.way in {"is", "is_not"}:
        wanted = each.value if isinstance(each.value, tuple) else (each.value,)
        so = any(_same(value, one) for one in wanted)
        return so if each.way == "is" else not so
    if isinstance(value, str):  # a number stands as text in many files and answers
        value = value if (number := plain_number(value)) is None else number
    if isinstance(value, bool | str | tuple):
        return None
    limit = minutes_of_day(each.value) if isinstance(each.value, str) else each.value
    if not isinstance(limit, int | float) or isinstance(limit, bool):
        return None
    back = each.back if isinstance(each.back, int | float) else None
    if each.way == "more":
        # “after 20:00” begins at 20:00 itself, and “more than 10” does not begin at 10
        beyond = value >= limit if isinstance(each.value, str) else value > limit
        return beyond or (before is True and back is not None and value >= back)
    return value < limit or (before is True and back is not None and value <= back)


def _same(value: Literals, wanted: Literals) -> bool:
    if isinstance(value, bool) or isinstance(wanted, bool):
        return str(value).strip().casefold() == str(wanted).strip().casefold()  # a text may say true, too
    if isinstance(value, str) and isinstance(wanted, str):
        return value.strip().casefold() == wanted.strip().casefold()
    if isinstance(value, str) or isinstance(wanted, str):
        one, other = (plain_number(each) if isinstance(each, str) else each for each in (value, wanted))
        return one is not None and one == other
    return value == wanted


def plain_number(text: str) -> float | None:
    """The number a text plainly is, like 12.5; None for any other text."""
    return float(text) if _NUMBER.fullmatch(text.strip()) else None


def counts(each: Comparison, *, so: bool | None, since: datetime | None, now: datetime) -> bool | None:
    """What a comparison gives the rule: with `within`, only so long after it turned so."""
    if each.within is None or not so:
        return so
    return since is not None and (now - since).total_seconds() <= each.within * 60


def truth(part: Part, values: "list[bool | None]") -> bool | None:
    """The outcome of the tree with a value for each comparison, in their order; None: it can't be known.

    Not known and no is no; not known or yes is yes; the opposite of not known is not known.
    """
    left = iter(values)

    def one(each: Part) -> bool | None:
        if isinstance(each, Comparison):
            return next(left)
        found = [one(inner) for inner in each.parts]  # each takes its own values, so none is left out early
        if each.how == "not":
            return None if found[0] is None else not found[0]
        ends = each.how == "any"
        return ends if ends in found else None if None in found else not ends

    return one(part)


def as_rule(said: Mapping[str, Any]) -> Rule:
    """The rule somebody wrote, without words that only hz writes.

    Raises:
        ValueError: If it is none.
    """
    return Rule.model_validate({name: value for name, value in said.items() if name != "said"})


class Aside(BaseModel):
    """The side of a task that is not chosen now, kept for whoever switches back. Nothing runs by it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schedule: dict[str, JsonValue] | None = Field(default=None, description="Its times, while it runs on a trigger.")
    rule: Rule | None = Field(default=None, description="Its rule, while it runs on a schedule.")


def rule_in(when: object) -> Rule | None:
    """The rule a task runs by. `when` may be of an hz of before there were any, which still is in memory."""
    return getattr(when, "rule", None)


__all__ = [
    "HERE",
    "WORKSPACE",
    "Aside",
    "Comparison",
    "Group",
    "Literals",
    "Part",
    "Rule",
    "RuleWords",
    "Wake",
    "Way",
    "as_rule",
    "comparisons",
    "counts",
    "fact_source",
    "holds",
    "minutes_of_day",
    "plain_number",
    "read",
    "rule_in",
    "truth",
    "with_these",
    "written",
]
