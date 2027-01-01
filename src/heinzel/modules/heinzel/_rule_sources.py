"""Where the values of a rule come from: one small interface, and the table of all kinds (ADR 0264).

The expression, its memory and the waking know nothing but this file. To add a kind of source: write a subclass of
`Source` in a file of its own, and name it in `KINDS` by the word that stands in `of`. A property is a plain word
(`"of": "weather"`); a kind with words of its own is an object with that word (`"of": {"file": "Files/todo.md", …}`).

A source never decides anything. It says what it asks (`agreed`), what the value is now (`now`), and how a person reads
it (`subject`). It may be slow or fail: whatever it raises is “not known”, and a rule that hangs on it stays as it was.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_models",
]

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from importlib import import_module
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from heinzel import HeinzelError
from heinzel.modules.heinzel._rule_models import Comparison, Literals
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._private_data import DataRights

logger = logging.getLogger(__name__)

type Language = Literal["en", "de"]

KINDS: Final[dict[str, tuple[str, str]]] = {
    # hz's own properties
    "weather": ("_rule_properties", "WeatherKind"),
    "degrees": ("_rule_properties", "Degrees"),
    "light": ("_rule_properties", "Light"),
    "sun": ("_rule_properties", "Sun"),
    "clock": ("_rule_properties", "Clock"),
    "weekday": ("_rule_properties", "Weekday"),
    "part_of_day": ("_rule_properties", "PartOfDay"),
    "mac_busy": ("_rule_properties", "MacBusy"),
    "network": ("_rule_properties", "Network"),
    "on_battery": ("_rule_properties", "OnBattery"),
    "battery": ("_rule_properties", "Battery"),
    # PLACES: where the person is
    "near": ("_rule_places", "Near"),
    "distance": ("_rule_places", "Distance"),
    # FILES: what stands in a file, what a tool answers, what runs on this Mac
    "file": ("_rule_files", "FileSource"),
    "tool": ("_rule_tools", "ToolSource"),
    "variable": ("_rule_process", "VariableSource"),
    "program": ("_rule_process", "ProgramSource"),
    # MODEL: one word by a small model on this Mac
    "judge": ("_rule_judge", "JudgeSource"),
}
"""The word in `of`, and the file and class that know it; a file is loaded when a rule asks for it."""


@dataclass(frozen=True, slots=True)
class Value:
    """What a source found: a value, or why it is not known."""

    value: Literals | None
    why: str = ""
    """Why it is not known, in words for the person; only without a value."""
    outside: bool = False
    """Whether somebody else may have written it: it then stands in a frame, and marks the run it wakes."""
    strange: bool | None = None
    """Whether a stranger's words may be in it, for the turn that only tried it; None: as `outside`. A text out of the
    Heinzels' own files, or of a tool of hz itself, stands in a frame and is still nobody else's."""
    shown: str = ""
    """How a person reads it, where that is not plainly the value."""
    anew: str = ""
    """Another word here than last time: nobody did anything, hz only learned how it is. That wakes nobody."""


@dataclass(frozen=True, slots=True)
class Told:
    """A value from before now that a source heard of only now, with its own time."""

    id: str
    at: datetime
    value: Value
    late: bool = False
    """Whether it was so at `at` at the latest."""


@dataclass(frozen=True, slots=True)
class Entry:
    """One row or line of a text that has several, for whoever looks at each of them."""

    id: str
    text: str


@dataclass(slots=True)
class Look:
    """One look at what the rules of one Heinzel ask, at one moment."""

    kernel: "Kernel"
    crud: "SessionCrud"
    session: str
    now: datetime
    kept: dict[str, tuple[datetime, Value]] = field(default_factory=dict[str, tuple[datetime, Value]])
    """What was found a moment ago, by what was asked: one look serves all rules of all Heinzels."""
    weather: dict[str, tuple[datetime, Any]] = field(default_factory=dict[str, tuple[datetime, Any]])
    """The weather by point: the kind and the degrees come with one answer."""
    trial: bool = False
    """Whether a rule is only tried before it is set: nothing is kept then."""
    answers: dict[str, tuple[datetime, Any]] = field(default_factory=dict[str, tuple[datetime, Any]])
    """What a source read a moment ago, whole: rules that ask other parts of the same are served by one reading."""
    used: dict[str, Any] = field(default_factory=dict[str, Any])
    """What a source counts for one Heinzel and keeps over a restart, as JSON; it may change it."""
    ended: bool = False
    """Whether a run of this Heinzel has just ended: what it wrote is read at once, however new it is."""
    rights: "DataRights | None" = None
    """The active chat rights for profile checks on model-authored tool arguments."""
    block_tool_args: bool = False
    """A chat that has read private or outside data may not send new arguments through a fact read."""


class Source:
    """One kind of thing a rule can look at."""

    every: timedelta = timedelta(minutes=5)
    """How often it is looked at while a rule asks for it."""
    least: timedelta = timedelta(minutes=5)
    """How often at the most, when a rule names a rhythm of its own."""
    ways: "frozenset[str]" = frozenset({"more", "less", "is", "is_not"})
    """How its value can be compared."""
    values: "tuple[Literals, ...]" = ()
    """All values it can have, where these are few: so hz sees a rule that is always or never true."""
    how: str = ""
    """How a Heinzel writes it, in one or two lines for the description of its tool; empty: it is not offered yet."""
    place: Literal["none", "may", "must"] = "none"
    """Whether it is asked at a place: `may`, then without one it is the person's own; `must`, a place they named."""
    by_time: bool = False
    """Whether it can say its value for any moment, as the clock can: it is then worked out for a late crossing."""
    frugal: bool = True
    """Whether it is looked at less often while the battery is low."""
    last: bool = False
    """Asked only when the rule hangs on it alone, after all others."""
    own_work: bool = False
    """Whether the Heinzel itself can change it in a run: hz reads it after the run and wakes nobody for that."""
    of_one: bool = False
    """Whether its value belongs to one Heinzel, with what that one may read; else one look serves all of them."""
    private: bool = False
    """Whether its value is kept from everybody but the person and their own Heinzel."""

    def agreed(self, look: Look, each: Comparison) -> Comparison:
        """The comparison as hz keeps it: names as they are really called, and the band where none was named.

        Raises:
            HeinzelError: If it can't be asked; the text is for the Heinzel, and says how it is right.
        """
        return self.selected(look, each)

    def selected(self, look: Look, each: Comparison) -> Comparison:
        """Resolve the source and check access for one read, independently of any comparison."""
        del look
        return each

    def fits(self, look: Look, each: Comparison) -> None:
        """Asked when a rule is set, after `agreed`: whether what is there now can be compared so at all.

        Raises:
            HeinzelError: If it can't; the text is for the Heinzel, and says how it is right.
        """

    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        """The value at `look.now`. `keep`: what this source remembers for this comparison, as JSON; it may change it.

        Raises:
            NotImplementedError: Here; each source says it.
        """
        raise NotImplementedError

    def told(self, look: Look, each: Comparison, after: datetime) -> Sequence[Told]:
        """Values that turned at their own time after `after`, the oldest first; most sources know only now."""
        del look, each, after
        return ()

    def subject(self, each: Comparison, place: str, language: Language) -> str:
        """What is looked at, as the beginning of “… is more than 10”. `place`: “at home”, or empty.

        Raises:
            NotImplementedError: Here; each source says it.
        """
        raise NotImplementedError

    def named(self, each: Comparison) -> str:
        """What is looked at, as the expression shows it; empty: hz writes the words of its object one by one."""
        del each
        return ""

    def by_own_work(self, each: Comparison) -> bool:
        """`own_work`, for a source that has to look at the comparison to say it."""
        del each
        return self.own_work

    def clause(self, each: Comparison, place: str, language: Language) -> str:
        """The whole comparison as part of a sentence; empty: hz makes it from `subject` (`_rule_words`)."""
        del each, place, language
        return ""

    def entries(self, look: Look, each: Comparison) -> list[Entry]:
        """The rows or lines behind it, for a source that looks at each of them.

        Raises:
            HeinzelError: If it has none.
        """
        del look, each
        msg = "This has no rows or lines"
        raise HeinzelError(msg)

    def passed_over(self, look: Look, each: Comparison, keep: dict[str, Any]) -> None:
        """Told, when it is asked `last`, that the rule was decided without it: what is new now is let go by."""

    def taken(self, each: Comparison, keep: dict[str, Any]) -> None:
        """Told when a run hears of the change this brought: what was new is not new any more."""


def source_of(each: Comparison) -> tuple[str, Source]:
    """The kind of a comparison, and what knows it.

    Raises:
        HeinzelError: If there is no such property and no such kind.
    """
    named = [word for word in each.spec if word in KINDS] if each.spec else [each.of]
    if len(named) == 1 and named[0] in KINDS and bool(each.spec) is (named[0] in WITH_WORDS):
        return named[0], kind_of(named[0])
    known = ", ".join(word for word in KINDS if word not in WITH_WORDS)
    asked = next(iter(each.spec), "") if each.spec else each.of
    msg = (
        f"hz knows no “{asked[:60]}”. It knows {known}, and as objects {', '.join(sorted(WITH_WORDS))}. If your person "
        "means something else, say that you can't watch for it"
    )
    raise HeinzelError(msg)


WITH_WORDS: Final = frozenset({"file", "tool", "variable", "program", "judge"})
"""The kinds that say more than one word: they stand as an object."""


def kind_of(kind: str) -> Source:
    """What knows this word of `KINDS`; its file is loaded with the first question."""
    file, name = KINDS[kind]
    return cast("Source", getattr(import_module(f"heinzel.modules.heinzel.{file}"), name)())


def found(look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
    """What the source of this comparison says now; it never raises, for what can't be asked is not known."""
    try:
        kind, source = source_of(each)
    except HeinzelError as exc:
        return Value(None, why=str(exc))
    key = f"{look.session if source.of_one else ''}\0{each.asks}"
    if not source.last and (there := look.kept.get(key)) is not None and _fresh(there[0], source.every, look.now):
        return there[1]
    try:
        value = source.now(look, each, keep)
    except HeinzelError as exc:
        value = Value(None, why=str(exc)[:300])
    except Exception as exc:  # noqa: BLE001 - one source that breaks stops no other rule
        log_event(logger, "heinzel.rule.unknown", level=logging.WARNING, kind=kind, error=broke(exc))
        value = Value(None, why="something in this app broke; its log has more")
    if not source.last:
        look.kept[key] = (look.now, value)
    return value


def _fresh(looked: datetime, every: timedelta, now: datetime) -> bool:
    return timedelta(0) <= now - looked < every - every / 10


def rhythm(each: Comparison, source: Source, *, low: bool = False) -> timedelta:
    """How long after a look the next one comes; `low`: the battery is low."""
    own = max(source.least, timedelta(minutes=each.every)) if each.every is not None else source.every
    return own * 3 if low and source.frugal else own


class NotYet(Source):
    """A kind that hz has a word for and can't look at yet."""

    def selected(self, look: Look, each: Comparison) -> Comparison:
        del look, each
        msg = "This hz can't look at that yet; say so to your person"
        raise HeinzelError(msg)

    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        del look, each, keep
        return Value(None, why="this hz can't look at that yet")

    def subject(self, each: Comparison, place: str, language: Language) -> str:
        del place, language
        return str(next(iter(each.spec.values()), "?"))[:80]


def as_kept(each: Comparison, spec: Mapping[str, Any]) -> Comparison:
    """The same comparison with the words of its source as that source keeps them."""
    return replace(each, spec=dict(spec))


__all__ = [
    "KINDS",
    "WITH_WORDS",
    "Entry",
    "Language",
    "Look",
    "NotYet",
    "Source",
    "Told",
    "Value",
    "as_kept",
    "found",
    "kind_of",
    "rhythm",
    "source_of",
]
