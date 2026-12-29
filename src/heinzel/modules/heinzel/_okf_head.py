"""The head of a file in the Open Knowledge Format 0.3, read by the rules for whoever consumes one (ADR 0218).

Read is what the format defines, and what it does not know is kept beside it. Nothing here refuses a file: a key nobody
knows, a type nobody has heard of or a value of an odd shape is told, and the rest counts. What the format wants worked
out is worked out here alone: who confirmed a text as it stands now, whether it is still fresh, and what a computation
lacks. hz runs none, so it never says that a value is attested.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
import math
import re
from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, Literal, cast

import yaml
from pydantic import JsonValue

if TYPE_CHECKING:
    _Plain = yaml.SafeLoader
else:
    _Plain = getattr(yaml, "CSafeLoader", yaml.SafeLoader)  # the same rules, ten times faster

VERSION: Final = "0.3"
INDEX: Final = "index.md"
LOG: Final = "log.md"
RESERVED: Final = frozenset({INDEX, LOG})
"""Names that are never a concept, in whatever folder they are."""
ENDING: Final = ".md"
COMPUTATION: Final = "Attested Computation"
STATES: Final = frozenset({"draft", "stable", "deprecated"})
MOST_HEAD: Final = 64_000
"""Characters of a head; nobody reads a longer one."""
FENCE: Final = "---"
_MOST_VALUES: Final = 20_000
"""So many values of one head are looked at: an alias in YAML can stand for many more than were written."""
_DEEPEST: Final = 40
_KNOWN: Final = frozenset(
    {
        *("type", "title", "description", "resource", "tags", "sources", "usage_window", "generated", "verified"),
        *("status", "superseded_by", "stale_after", "runtime", "parameters", "computation", "executor", "attester"),
    }
)
_MOMENT: Final = re.compile(
    r"(\d{4}-\d{2}-\d{2})(?:[Tt ](\d{2}:\d{2}):(\d{2})(\.\d+)?([Zz]|[+-]\d{2}:\d{2}))?", re.ASCII
)
_CORE: Final = "tag:yaml.org,2002:"
_WHOLE: Final = r"[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+"
_BROKEN: Final = r"[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)"

type Tier = Literal["unverified", "machine-confirmed", "human-reviewed"]
type Freshness = Literal["", "fresh", "stale", "unclear"]


# YAML -----------------------------------------------------------------------------------------------------------------


class _Core(_Plain):
    """The plain values of YAML 1.2: `yes` is a word, `012` is twelve, and a day stays as it was written."""

    yaml_implicit_resolvers: dict[str, list[tuple[str, re.Pattern[str]]]] = {}  # noqa: RUF012 - as PyYAML has it


for _tag, _said, _first in (
    ("null", r"~|null|Null|NULL|", [*"~nN", ""]),
    ("bool", r"true|True|TRUE|false|False|FALSE", [*"tTfF"]),
    ("int", _WHOLE, [*"-+0123456789"]),
    ("float", _BROKEN, [*"-+.0123456789"]),
):
    _pattern = re.compile(rf"^(?:{_said})$")
    _Core.add_implicit_resolver(f"{_CORE}{_tag}", _pattern, _first)  # pyright: ignore[reportUnknownMemberType] - PyYAML stubs


def _whole_number(loader: yaml.SafeLoader, node: yaml.ScalarNode) -> int | str:
    said = str(loader.construct_scalar(node))
    sign, digits = (-1 if said.startswith("-") else 1), said.lstrip("+-")
    try:
        return sign * int(digits, {"0o": 8, "0x": 16}.get(digits[:2], 10))
    except ValueError:  # more digits than a number may have
        return said


def _as_written(loader: yaml.SafeLoader, node: yaml.Node) -> object:
    """A value with a tag of somebody's own, without the tag."""
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_scalar(cast("yaml.ScalarNode", node))


_Core.add_constructor(f"{_CORE}int", _whole_number)
_Core.add_constructor(f"{_CORE}timestamp", _as_written)
_Core.add_constructor(f"{_CORE}binary", _as_written)
_Core.add_constructor(None, _as_written)


class _Looked(_Core):
    """The same, and it notes each name that stands twice in one place."""

    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self.twice = dict[str, None]()

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Hashable, Any]:
        seen = set[str]()
        for key, _ in node.value:
            name = str(key.value)
            if name in seen:
                self.twice[name[:80]] = None
            seen.add(name)
        return super().construct_mapping(node, deep=deep)


class _TooMuchError(ValueError):
    """More than anybody writes into a head."""


def _plain(value: object, left: list[int], deep: int = 0) -> JsonValue:
    """The same in the values of JSON.

    Raises:
        _TooMuchError: If it goes on for too long, as an alias that holds itself does.
    """
    left[0] -= 1
    if left[0] < 0 or deep > _DEEPEST:
        raise _TooMuchError
    if value is None or isinstance(value, str | bool | int):
        return value
    if isinstance(value, Mapping):
        items = cast("Mapping[object, object]", value).items()
        return {"" if key is None else str(key): _plain(each, left, deep + 1) for key, each in items}
    if isinstance(value, list | tuple | set):
        return [_plain(each, left, deep + 1) for each in cast("list[object]", value)]
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)  # no number in JSON is endless
    return str(value)


# A file ---------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Taken:
    """A file in its two parts."""

    fields: dict[str, JsonValue] | None
    """What the head says; None if there is none, or it can't be read."""
    body: str
    wrong: str = ""
    """Why the head can't be read, for the person who can mend it."""
    twice: tuple[str, ...] = ()
    """Names that stand twice in it; the last one counts."""


def parts_of(text: str) -> tuple[int, int, int] | None:
    """Where the head of a file begins and ends, and where the text below its last line begins; None without one."""
    begin = 1 if text.startswith("\ufeff") else 0
    end = text.find("\n", begin)
    if end < 0 or text[begin:end].removesuffix("\r") != FENCE:
        return None
    first = at = end + 1
    while at < len(text):
        end = text.find("\n", at)
        line = text[at:] if end < 0 else text[at:end]
        if line.removesuffix("\r") == FENCE:
            return first, at, len(text) if end < 0 else end + 1
        if end < 0:
            break
        at = end + 1
    return None


def taken_apart(text: str) -> Taken:
    """The head of a file as values, and the text below it. One without a head is all text."""
    if (parts := parts_of(text)) is None:
        return Taken(None, text)
    first, last, below = parts
    fields, wrong, twice = _fields(text[first:last])
    return Taken(fields, text[below:], wrong, twice)


def _fields(head: str) -> tuple[dict[str, JsonValue] | None, str, tuple[str, ...]]:
    if len(head) > MOST_HEAD:
        return None, f"its head is longer than {MOST_HEAD:,} characters", ()
    try:
        loader = _Looked(head)
        try:
            read = loader.get_single_data()
        finally:
            loader.dispose()
        said = _plain({} if read is None else read, [_MOST_VALUES])
    except yaml.YAMLError as exc:
        return None, f"its head is no YAML{_where(exc)}", ()
    except (ValueError, RecursionError, TypeError):
        return None, "its head can't be read", ()
    if not isinstance(said, dict):
        return None, "its head is no list of names with values", ()
    return said, "", tuple(loader.twice)


def _where(exc: yaml.YAMLError) -> str:
    mark = getattr(exc, "problem_mark", None)
    return f" (line {mark.line + 2})" if mark is not None else ""


# What it says ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Event:
    """Who did something with a text, and when."""

    by: str
    at: str
    """As it was written."""

    @property
    def moment(self) -> datetime | None:
        """The same as a moment; None if it is none."""
        return moment_of(self.at)

    @property
    def human(self) -> bool:
        """Whether it names a person; a team or any other name does not."""
        return self.by.startswith("human:") and len(self.by) > len("human:")


@dataclass(frozen=True, slots=True)
class Source:
    """What a text is made from."""

    resource: str
    id: str = ""
    title: str = ""
    author: str = ""
    last_modified: str = ""
    usage_count: int | None = None


@dataclass(frozen=True, slots=True)
class Facts:
    """What the head of a concept says, each in the one shape the format gives it."""

    kind: str = ""
    """Its `type`; without one it is no concept."""
    title: str = ""
    description: str = ""
    resource: str = ""
    tags: tuple[str, ...] = ()
    sources: tuple[Source, ...] = ()
    made: Event | None = None
    """`generated`."""
    checks: tuple[Event, ...] = ()
    """`verified`, also those from before the last change."""
    status: str = "stable"
    superseded_by: str = ""
    stale_after: str = ""
    runtime: str = ""
    computation: str = ""
    executor: str = ""
    attester: str = ""
    parameters: tuple[str, ...] = ()
    more: dict[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    """Every key the format does not define, as it is."""
    odd: tuple[tuple[str, str], ...] = ()
    """What was passed over: the key, and why."""

    @property
    def current(self) -> tuple[Event, ...]:
        """The checks that were made of the text as it stands now: those before its last change don't count."""
        if self.made is None:
            return self.checks
        made = self.made.moment
        return tuple(each for each in self.checks if made and each.moment and each.moment >= made)

    @property
    def tier(self) -> Tier:
        """How far this text was confirmed."""
        current = self.current
        if any(each.human for each in current):
            return "human-reviewed"
        return "machine-confirmed" if current else "unverified"

    def fresh(self, now: datetime | None = None) -> Freshness:
        """Whether somebody has to look at it again; `unclear` if the day can't be read, and that is never fresh."""
        if not self.stale_after:
            return ""
        until = moment_of(self.stale_after)
        return "unclear" if until is None else "stale" if (now or datetime.now(UTC)) >= until else "fresh"

    @property
    def is_current(self) -> bool:
        """Whether it counts as knowledge that holds: a state nobody knows does not."""
        return self.status in {"stable", "draft"}


def moment_of(said: str) -> datetime | None:
    """A day or a moment as RFC 3339 writes it; a day is its beginning in UTC. None for everything else."""
    if (found := _MOMENT.fullmatch(said.strip())) is None:
        return None
    day, clock, seconds, part, zone = found.groups()
    try:
        if clock is None:
            return datetime.combine(date.fromisoformat(day), datetime.min.time(), UTC)
        leap = seconds == "60"
        fraction = f".{part[1:7]:0<6}" if part else ""
        at = datetime.fromisoformat(f"{day}T{clock}:{'59' if leap else seconds}{fraction}{zone.upper()}")
        return at + timedelta(seconds=leap)
    except (ValueError, OverflowError):
        return None


def _is_none(value: JsonValue) -> bool:
    """Whether a value says as much as a key that is not there."""
    return value is None or value == [] or (isinstance(value, str) and not value.strip())


def listed(value: JsonValue) -> list[JsonValue]:
    """A value of a key that holds a list: one item is a list of one, also a mapping, and nothing is split."""
    if _is_none(value):
        return []
    return value if isinstance(value, list) else [value]


def _word(value: JsonValue) -> str:
    """A value as text; a list or a mapping is none."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value).strip() if isinstance(value, str | int | float) else ""


def facts_of(fields: Mapping[str, JsonValue]) -> Facts:
    """What a head says; whatever has an odd shape is passed over and told."""
    odd = list[tuple[str, str]]()

    def word(key: str) -> str:
        value = fields.get(key)
        if isinstance(value, dict | list) and value:
            odd.append((key, "is no text"))
        return _word(value)

    stale, status = word("stale_after"), word("status")
    if isinstance(fields.get("stale_after"), dict | list) and fields["stale_after"]:
        stale = json.dumps(fields["stale_after"], ensure_ascii=False)  # what can't be read is never fresh
    if stale and moment_of(stale) is None:
        odd.append(("stale_after", f"“{stale[:60]}” is no day and no moment with its time zone"))
    if status and status not in STATES:
        odd.append(("status", f"“{status[:60]}” is none of draft, stable, deprecated"))
    made = _made(fields.get("generated"), odd)
    facts = Facts(
        kind=word("type"),
        title=word("title"),
        description=word("description"),
        resource=word("resource"),
        tags=tuple(filter(None, map(_word, listed(fields.get("tags"))))),
        sources=_sources(fields.get("sources"), odd),
        made=made,
        checks=_checks(fields.get("verified"), odd),
        status=status or "stable",
        superseded_by=word("superseded_by"),
        stale_after=stale,
        runtime=word("runtime"),
        computation=word("computation"),
        executor=_inner(fields.get("executor")),
        attester=_inner(fields.get("attester")),
        parameters=_parameters(fields.get("parameters"), odd),
        more={key: value for key, value in fields.items() if key not in _KNOWN},
    )
    if facts.superseded_by and facts.status != "deprecated":
        odd.append(("superseded_by", "says something only with status: deprecated"))
    if facts.checks and not facts.current:
        odd.append(("verified", "is from before the last change, so nobody has confirmed the text as it is now"))
    _windows(fields, odd)
    return replace(facts, odd=tuple(dict.fromkeys(odd)))


def _windows(fields: Mapping[str, JsonValue], odd: list[tuple[str, str]]) -> None:
    window = fields.get("usage_window")
    for end in ("from", "to") if isinstance(window, dict) else ():
        said = _word(cast("dict[str, JsonValue]", window).get(end))
        if said and moment_of(said) is None:
            odd.append(("usage_window", f"“{said[:60]}” is no day and no moment with its time zone"))


def _made(value: JsonValue, odd: list[tuple[str, str]]) -> Event | None:
    if _is_none(value) or value == {}:
        return None
    if not isinstance(value, dict):
        odd.append(("generated", "is no `by` with an `at`"))
        return Event("", "")
    by, at = _word(value.get("by")), _word(value.get("at"))
    if not by:
        odd.append(("generated", "does not say `by` whom"))
    if at and moment_of(at) is None:
        odd.append(("generated", f"“{at[:60]}” is no day and no moment with its time zone"))
    return Event(by, at)


def _checks(value: JsonValue, odd: list[tuple[str, str]]) -> tuple[Event, ...]:
    found = list[Event]()
    for each in listed(value):
        if each in ({}, None):
            continue
        event = Event(_word(each.get("by")), _word(each.get("at"))) if isinstance(each, dict) else Event("", "")
        if not event.by or event.moment is None:
            odd.append(("verified", "has an entry without `by` whom and `at` which moment; it does not count"))
            continue
        found.append(event)
    return tuple(found)


def _sources(value: JsonValue, odd: list[tuple[str, str]]) -> tuple[Source, ...]:
    found, ids = list[Source](), set[str]()
    for each in listed(value):
        if not isinstance(each, dict) or not (resource := _word(each.get("resource"))):
            odd.append(("sources", "has an entry without `resource`; it does not count"))
            continue
        count, changed, own = each.get("usage_count"), _word(each.get("last_modified")), _word(each.get("id"))
        if changed and moment_of(changed) is None:
            odd.append(("sources", f"“{changed[:60]}” is no day and no moment with its time zone"))
        if own and own in ids:
            odd.append(("sources", f"has the id “{own[:60]}” twice"))
        ids.add(own)
        found.append(
            Source(
                resource=resource,
                id=own,
                title=_word(each.get("title")),
                author=_word(each.get("author")),
                last_modified=changed,
                usage_count=count if isinstance(count, int) and not isinstance(count, bool) else None,
            )
        )
    return tuple(found)


def _parameters(value: JsonValue, odd: list[tuple[str, str]]) -> tuple[str, ...]:
    found = list[str]()
    for each in listed(value):
        name, kind = (_word(each.get("name")), _word(each.get("type"))) if isinstance(each, dict) else ("", "")
        if not name or not kind:
            odd.append(("parameters", "has an entry without `name` and `type`; it does not count"))
            continue
        needed = isinstance(each, dict) and each.get("required") is True
        found.append(f"{name}: {kind}{'' if needed else ' (may be left out)'}")
    return tuple(found)


def _inner(value: JsonValue) -> str:
    return _word(value.get("resource")) if isinstance(value, dict) else ""


__all__ = [
    "COMPUTATION",
    "ENDING",
    "FENCE",
    "INDEX",
    "LOG",
    "MOST_HEAD",
    "RESERVED",
    "VERSION",
    "Event",
    "Facts",
    "Freshness",
    "Source",
    "Taken",
    "Tier",
    "facts_of",
    "listed",
    "moment_of",
    "parts_of",
    "taken_apart",
]
