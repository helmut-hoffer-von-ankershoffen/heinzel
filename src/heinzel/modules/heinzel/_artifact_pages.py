"""What a Heinzel says about a page, turned into the page that is kept: its values, how often, and its rules (ADR 0238).

Whatever goes on by itself later, a call every hour, a notice, an alert or a place on Today, needs the person's word.
In a chat that holds nobody else's words their Heinzel's word is theirs. Once it does, the wish has to stand in what
they have just typed (`_artifact_word`); else it is kept as a question, and nothing of it happens before their press.
After a private read, a direct request to put the existing chat page on Today is local and reversible. A place on
the person's own devices and what keeps a card there up to date have rules of their own (`_native_repeat`, ADR 0249).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_markup",
    "heinzel.modules.heinzel._artifact_reading",
    "heinzel.modules.heinzel._artifact_refresh",
    "heinzel.modules.heinzel._artifact_rules",
    "heinzel.modules.heinzel._artifact_sentence",
    "heinzel.modules.heinzel._artifact_word",
    "heinzel.modules.heinzel._native_repeat",
    "heinzel.modules.heinzel._native_word",
]

import json
import re
import unicodedata
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field, replace
from html.parser import HTMLParser
from typing import Any, Final, Literal, Self, cast, override

from pydantic import ConfigDict, Field, JsonValue, model_validator

from heinzel import HeinzelError
from heinzel.modules.heinzel._artifact_markup import is_code, is_empty, real
from heinzel.modules.heinzel._artifact_models import (
    MAX_SCRIPT,
    SLOWEST_READ,
    Dates,
    File,
    Notes,
    Page,
    PageValue,
    Place,
    Read,
    Report,
    Row,
    Rule,
    Waiting,
)
from heinzel.modules.heinzel._artifact_reading import MOMENTS, Got, NotReadError, Reading, digest
from heinzel.modules.heinzel._artifact_refresh import MAX_REPEATED, in_words, interval_of, named
from heinzel.modules.heinzel._artifact_rules import number_column
from heinzel.modules.heinzel._artifact_sentence import is_plain, limits_in_words
from heinzel.modules.heinzel._artifact_word import (
    limits,
    names_place,
    repeats,
    typed_addresses,
)
from heinzel.modules.heinzel._native_repeat import going_on
from heinzel.modules.heinzel._native_word import asks_for_a_look, names_their_device
from heinzel.spec._model import BaseModel

HOUR: Final = 3600
_DATA_NAME: Final = re.compile(r"<hz-[a-z]+\b[^>]*?\bdata\s*=\s*[\"']?([\w-]+)", re.IGNORECASE)
_GERMAN: Final = str.maketrans({"ß": "ss"} | {each: f"{to}e" for each, to in zip("äöüÄÖÜ", "aouAOU", strict=True)})
_REMARK: Final = re.compile(r"(?<!:)//[^\n]*|/\*.*?\*/", re.DOTALL)
_SAID: Final = re.compile(r"[^\W\d_]{1,20}(?:_[^\W\d_]{1,20}){0,3}")
"""A name can come over every window with an alert: a stranger's message shall not fit into it."""
_ROWS: Final = frozenset({"hz-chart", "hz-table"})
_COLUMNS_IN: Final = ("x", "y", "column", "columns")
_OWN: Final[dict[str, tuple[type[Any], dict[str, Any]]]] = {
    "note-count": (Notes, {"view": "count"}),
    "latest-notes": (Notes, {"view": "latest"}),
    "notes-per-day": (Notes, {"view": "per-day"}),
    "next-dates": (Dates, {}),
    "job-report": (Report, {}),
    "file": (File, {}),
    "waiting": (Waiting, {}),
}
"""What hz reads itself for a page, without a tool and without a right: it goes to the person's screen alone."""


def slug_of(name: str) -> str:
    """A name of a value as hz keeps it: “Nächste Beiträge” is `Naechste_Beitraege`."""
    if re.fullmatch(r"\w+", name, re.ASCII):
        return name
    plain = unicodedata.normalize("NFKD", name.translate(_GERMAN)).encode("ascii", "ignore").decode()
    return re.sub(r"\W+", "_", plain, flags=re.ASCII).strip("_") or name


class DataWish(BaseModel):
    """One value a page shall have."""

    model_config = ConfigDict(extra="forbid")

    name: str
    called: str = ""
    """The name as it was said, when it has letters or blanks a name can't have: a heading on a device."""
    tool: str | None = None
    args: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    pick: str = ""
    rows: list[Row] | None = None

    @model_validator(mode="after")
    def _named(self) -> Self:
        name, said = slug_of(self.name), " ".join(self.name.replace("_", " ").split())
        self.called = said if name != self.name and _SAID.fullmatch(said.replace(" ", "_")) else ""
        self.name = name
        return self


class RuleWish(BaseModel):
    """When the person shall hear of a value, or no longer."""

    model_config = ConfigDict(extra="forbid")

    value: str
    column: str = ""
    below: float | None = None
    above: float | None = None
    equals: float | None = None
    one: str = Field(default="", max_length=40)
    many: str = Field(default="", max_length=40)
    do: Literal["notice", "alert", "off"] = "notice"


@dataclass(frozen=True, slots=True)
class Word:
    """Whose words are in this turn, and what the person typed in it."""

    message: str = ""
    """What they have just typed in the app; empty when nobody did."""
    marked: bool = True
    """Whether somebody else's words are in the turn or its history."""
    private: bool = False
    """Whether private data was read in it."""
    used: Mapping[tuple[str, float], tuple[str, str]] = field(default_factory=dict[tuple[str, float], tuple[str, str]])
    """The numbers they typed that already became a rule in this turn, and which one: one number is one rule."""

    def _typed(self, wish: Callable[[str], bool], *, strict: bool = False, stays: bool = False) -> bool:
        """`stays`: nothing leaves hz by it and it only touches the person's own devices, whatever was read before."""
        if self.marked is False and not strict:
            return True
        typed = cast("object", self.message)
        return (stays or self.private is False) and isinstance(typed, str) and wish(typed)

    def may_repeat(self) -> bool:
        """Whether the person asks for a call to go on by itself."""
        return self._typed(repeats)

    def may_tell(self, rule: Rule) -> bool:
        """Whether they ask to hear of this number in this way."""
        if self.used.get((rule.do, rule.limit), (rule.value, rule.way)) != (rule.value, rule.way):
            return False

        def said(message: str) -> bool:
            typed = limits(message, rule.do)
            return rule.limit in typed and typed[rule.limit] in {None, rule.way}

        return self._typed(said, strict=rule.do == "alert")  # what comes over every window is said, never guessed

    def with_rule(self, rule: Rule) -> "Word":
        """The word after this rule was made of it."""
        return replace(self, used={**self.used, (rule.do, rule.limit): (rule.value, rule.way)})

    def puts_this_on_today(self) -> bool:
        """One local move after a private read. A mention, a quotation or another instruction is not enough."""
        return self._typed(
            lambda said: (
                re.fullmatch(
                    r"(?:please )?(?:put|show|pin) (?:it|this|this page) (?:on|onto) (?:today|the about screen)[.!]?",
                    " ".join(said.casefold().split()),
                )
                is not None
            ),
            strict=True,
            stays=True,
        )

    def may_stand(self, place: Place) -> bool:
        """Whether they ask for the page to stand there."""
        if place == "chat":
            return False
        if place == "device":
            # What comes onto a phone was asked for in so many words: never by a guess, never by nobody (ADR 0249).
            marked = self.marked is not False
            return self._typed(lambda said: names_their_device(said, marked=marked), strict=True, stays=True)
        return self._typed(lambda message: names_place(message, place))

    def may_change_there(self, title: str, *, colours: bool = False) -> bool:
        """Whether they ask for another look of what stands on their devices already; `colours`: of those alone."""
        typed = cast("object", self.message)
        if not isinstance(typed, str) or not typed.strip():
            return False
        return self._typed(lambda message: asks_for_a_look(message, title, colours=colours), stays=True)

    def addresses(self) -> list[str]:
        """The addresses they typed in this turn."""
        typed = cast("object", self.message)
        return typed_addresses(typed) if isinstance(typed, str) else []


@dataclass(slots=True)
class Made:
    """A page as it shall be kept, and what was read for it just now."""

    page: Page
    looks: "dict[str, Got]" = field(default_factory=dict[str, "Got"])
    asks: list[str] = field(default_factory=list[str])
    """What waits for the person's press, in words."""
    told: list[Rule] = field(default_factory=list[Rule])
    """The rules the person asked for in this very turn, new or said again."""
    reworded: list[Rule] = field(default_factory=list[Rule])
    """The rules with other words for their number than those that stand, which nobody asked for: the old ones stay."""
    once: list[str] = field(default_factory=list[str])
    """The values that stay as they were read: the person said "This time" and not Always."""


@dataclass(frozen=True, slots=True)
class PageWish:
    """What the tool was told of a page; None: nothing of it."""

    html: str | None = None
    script: str | None = None
    data: list[DataWish] | None = None
    rules: list[RuleWish] | None = None
    every: int | None = None

    def __bool__(self) -> bool:
        """Whether it says anything."""
        return any(each is not None for each in (self.html, self.script, self.data, self.rules, self.every))

    def page(  # noqa: PLR0913 - the page before, how it is read, whose words these are, and where it shall stand
        self,
        before: Page | None,
        reading: Reading,
        word: Word,
        *,
        job: Callable[[str], str],
        room: int,
        device: bool = False,
    ) -> Made:
        """The page after this wish, on top of the one before; each new call is made once, so a mistake shows now.

        `room`: how many more values of this Heinzel hz can keep up to date. `device`: it shall stand on their devices.

        Raises:
            HeinzelError: If something doesn't fit or can't be read; the text is for the model.
        """
        old = {each.name: each for each in before.data} if before is not None else {}
        values, looks = dict(old), dict[str, Got]()
        for each in self.data or []:
            if word.marked and not _SAID.fullmatch(each.name):
                msg = f"{each.name}: name a value with one to four words of letters only, like prs_hourly"
                raise HeinzelError(msg)
            new = _value(each, old.get(each.name), reading, job)
            values[each.name] = new
            if new.read is not None and (each.name not in old or old[each.name].read != new.read):
                looks[each.name] = _looked(each.name, new.read, reading, device=device)
        self._keeps_what_is_drawn(before, values)
        once = self._once(values, looks, reading)
        typed = {name for name, each in values.items() if each.rows is not None}
        if (self.every or self.rules) and typed and (not self.rules or any(each.value in typed for each in self.rules)):
            msg = (
                f"{', '.join(sorted(typed))} has rows that were typed, so nothing can keep it up to date or watch it: "
                "say it again in data with the tool that reads it, and its args"
            )
            raise HeinzelError(msg)
        wanted = [each for each in self.rules or [] if each.do == "off" or each.value not in once]
        rules = _ruled(list(before.rules) if before is not None else [], wanted, values)
        told = list[Rule]()
        for rule in _ruled([], [wish for wish in wanted if wish.do != "off"], values):
            if word.may_tell(rule):
                word = word.with_rule(rule)
                told.append(rule)
        # What was agreed stays as it was, also when it is taken away and made again in one go: its words stand on a
        # locked screen, and its time decides when it speaks. Only the person's own wish for this very rule changes it.
        agreed = [rule for rule in before.rules if not rule.asks] if before is not None else []
        rules = [
            next((rule.called(each) for each in told if each.is_like(rule)), None)
            or next((each for each in agreed if each.is_like(rule)), rule)
            for rule in rules
        ]
        said = {rule.value for rule in told}
        there = going_on(values, looks, once, reading, word, every=self.every) if device else set[str]()
        values = {
            name: each if name in once else self._going_on(each, rules, said, word, there=name in there)
            for name, each in values.items()
        }
        rules = [
            rule.model_copy(update={"asks": rule not in told}) if _is_new(rule, before) else rule for rule in rules
        ]
        html, script = self._written(before, values, drawn_by_hz=device)
        page = Page(html=html, script=script, data=list(values.values()), rules=rules)
        if sum(each.read is not None and each.read.every is not None for each in page.data) > max(room, 0):
            msg = f"hz keeps {MAX_REPEATED} values of yours up to date at most"
            raise HeinzelError(msg)
        renamed = _ruled([], [wish for wish in wanted if wish.do != "off" and wish.one], values)
        return Made(page, looks, waiting(page), told, [each for each in renamed if each not in told], once)

    def _written(self, before: Page | None, values: Mapping[str, PageValue], *, drawn_by_hz: bool) -> tuple[str, str]:
        """The page's own words: its HTML and its script. A widget for their devices needs none: hz draws it.

        Raises:
            HeinzelError: If they draw nothing, or name a value that isn't there.
        """
        html = real(self.html) if self.html is not None else before.drawn if before is not None else ""
        script = self.script if self.script is not None else before.script if before is not None else ""
        # One that had none and is changed by a colour or a value stays as it is, also after it was taken off a device.
        had_none = before is not None and not before.html.strip() and self.html is None and self.script is None
        if not (drawn_by_hz or had_none) and is_empty(html) and "show" not in _REMARK.sub("", script):
            name = next(iter(values), "NAME")
            msg = f"The page draws nothing yet: give html too, like <hz-chart data={name} x=start y=merged></hz-chart>"
            raise HeinzelError(msg)
        if is_code(html):
            name = next(iter(values), "NAME")
            msg = (
                "Nothing was kept: in html a tag stands as text, with &lt; for <, so your person would read code. Send "
                f"html again with real tags, like <hz-chart data={name} x=start y=merged></hz-chart>, and write no "
                "&lt; for them. Only code that your person wants to read stands in <code>"
            )
            raise HeinzelError(msg)
        if missing := {name for name in _DATA_NAME.findall(html) if name not in values}:
            msg = f"The page names {', '.join(sorted(missing))}, but data has only {', '.join(values) or 'nothing'}"
            raise HeinzelError(msg)
        if values and not script.strip() and (bare := _Parts(html).bare()):
            msg = f"<{bare}> gets no rows: say which it draws, {' or '.join(f'data={name}' for name in values)}"
            raise HeinzelError(msg)
        return html, script

    def _once(self, values: Mapping[str, PageValue], looks: Mapping[str, Got], reading: Reading) -> list[str]:
        """The values hz can't read again by itself, though a look or a rule of this wish would need it."""
        asked = [each.value for each in self.rules or [] if each.do != "off"]
        found = list[str]()
        for name, each in values.items():
            if (read := each.read) is None or read.every is not None:
                continue
            wanted = self.every is not None or name in asked
            if (name in looks and looks[name].once) or (wanted and not reading.may_repeat(read)):
                found.append(name)
        return found

    def _keeps_what_is_drawn(self, before: Page | None, values: Mapping[str, PageValue]) -> None:
        """A rule for hours needs a value of its own: the days it is drawn from stay as they are.

        Raises:
            HeinzelError: If this wish would take the rows from under a page that draws them.
        """
        if before is None or self.html is not None or not self.rules:
            return
        drawn = set(_DATA_NAME.findall(before.drawn))
        for old in before.data:
            new = values[old.name]
            if old.name in drawn and old.read is not None and new.read is not None and old.read.args != new.read.args:
                msg = (
                    f"The page draws {old.name} as it is, with {old.read.args}; leave it, and add the value for this "
                    f"rule to data under a new name, like {old.name}_hourly"
                )
                raise HeinzelError(msg)

    def _going_on(self, value: PageValue, rules: list[Rule], said: set[str], word: Word, *, there: bool) -> PageValue:
        """The value with how often hz repeats its call, and whether that still waits for a press."""
        if (read := value.read) is None:
            return value
        ruled = any(rule.value == value.name for rule in rules)
        every = self.every or read.every or (HOUR if ruled or there else None)
        if every is None or (every == read.every and read.frozen == digest(read) and not read.asks):
            return value
        every = min(max(every, SLOWEST_READ), 86_400)
        may = word.may_repeat() or (value.name in said and every >= HOUR)  # a rule alone is for full hours
        there, may = there and not may, may or there
        new = read.model_copy(
            update={"every": every, "asks": not may, "there": there, "frozen": digest(read) if may else ""}
        )
        return value.model_copy(update={"read": new})


def _plain(value: JsonValue) -> str:
    """An argument as it goes out; a sign that nobody sees is written out, so that they see it too."""
    said = json.dumps(value, ensure_ascii=False)
    return "".join(
        each if each == " " or unicodedata.category(each)[0] not in "CZ" else f"\\u{ord(each):04x}" for each in said
    )


def _call(value: PageValue, read: Read) -> str:
    """One call with all its arguments, each on a line of its own."""
    lines = [f"{named(value.name)}: {read.tool}, {how_often(read.every)}"]
    return "\n".join([*lines, *(f"{_plain(name)}: {_plain(each)}" for name, each in read.args.items())])


def calls_of(page: Page) -> list[str]:
    """Every call hz makes for a page by itself."""
    return [_call(each, each.read) for each in page.data if each.read and each.read.every and not each.read.asks]


def waiting(page: Page) -> list[str]:
    """What of a page waits for the person's press, in plain words, each call with all its arguments."""
    calls = [_call(each, each.read) for each in page.data if each.read is not None and each.read.asks]
    return calls + [
        f"{'alert' if rule.do == 'alert' else 'tell'}: {in_words(rule)}" for rule in page.rules if rule.asks
    ]


def answered(page: Page, *, yes: bool) -> Page:
    """The page after the person's press on all that waited."""
    data = list[PageValue]()
    for each in page.data:
        read = each.read
        if read is not None and read.asks:
            new = {"asks": False, "frozen": digest(read)} if yes else {"asks": False, "every": None}
            data.append(each.model_copy(update={"read": read.model_copy(update=new)}))
        else:
            data.append(each)
    rules = [rule.model_copy(update={"asks": False}) for rule in page.rules if yes or not rule.asks]
    return page.model_copy(update={"data": data, "rules": rules})


def how_often(every: int | None) -> str:
    """An interval in words."""
    if every is None:
        return "once"
    if every == HOUR:
        return "every hour"
    if every % HOUR == 0:
        return "every day" if every == 24 * HOUR else f"every {every // HOUR} hours"
    return f"every {every // 60} minutes"


def goes_on(page: Page) -> str:
    """What hz does for a page by itself: “Every hour by itself. Notice below 2 an hour, alert at 0.”; else empty."""
    every = interval_of(page)
    renews = f"{how_often(every).capitalize()} by itself" if every is not None else ""
    if renews and all(each.read.there for each in page.data if each.read is not None and each.read.every is not None):
        renews += " while their devices show it"
    return " ".join(filter(None, [f"{renews}." if renews else "", limits_in_words(page.rules)]))


def heard_of(looks: "Mapping[str, Got]") -> str:
    """What the model hears of the first looks: how much came, and the names of the fields; no value.

    Of the person's own data not even how much: this turn isn't marked as one that read it.
    """
    said = list[str]()
    for name, got in looks.items():
        if got.private:
            said.append(f"{name} was read")
            continue
        fields = "" if not got.rows else f" with {', '.join(got.rows[-1])}"
        said.append(f"{name} has {len(got.rows)} row{'' if len(got.rows) == 1 else 's'}{fields}")
    return "; ".join(said)


def _value(wish: DataWish, before: PageValue | None, reading: Reading, job: Callable[[str], str]) -> PageValue:
    """The value as it is kept.

    Raises:
        HeinzelError: If hz can't make this call; the text is for the model.
    """
    if wish.rows is not None:
        return PageValue(name=wish.name, rows=wish.rows)
    if not wish.tool:
        msg = f"{wish.name} needs tool, the name of a reading tool, or rows"
        raise HeinzelError(msg)
    if wish.tool in _OWN:
        shape, always = _OWN[wish.tool]
        args = dict(wish.args)
        if "job" in args:
            args["job_id"] = job(str(args.pop("job")))
        if "file" in args:
            args["path"] = args.pop("file")
        return PageValue(name=wish.name, own=shape.model_validate(args | always))
    try:
        read = reading.agreed(Read(tool=wish.tool, args=wish.args, pick=wish.pick))
    except NotReadError as exc:
        raise HeinzelError(str(exc)) from None
    same = before.read if before is not None else None
    if same is not None and digest(same) == digest(read):  # said again: what was agreed for it stays
        return PageValue(name=wish.name, read=same)
    return PageValue(name=wish.name, read=read)


def _looked(name: str, read: Read, reading: Reading, *, device: bool) -> Got:
    """The first look of a new call, so a mistake shows now.

    Raises:
        HeinzelError: If it can't be read, or holds several lists, which no widget on a device can tell apart.
    """
    try:
        got = reading.now(read)
    except NotReadError as exc:
        msg = f"{name} could not be read, so nothing was kept: {exc}"
        raise HeinzelError(msg) from None
    if device and got.lists:
        msg = (
            f"{name} holds several lists: {', '.join(got.lists)}. Give each its own entry in data, with "
            f"pick: “{got.lists[0]}” and a name in their language"
        )
        raise HeinzelError(msg)
    return got


def _is_new(rule: Rule, before: Page | None) -> bool:
    """Whether nothing was agreed for this rule; one that waited is asked anew."""
    there = before.rules if before is not None else []
    return rule.asks or not any(not each.asks and each.is_like(rule) and each.column == rule.column for each in there)


def _ruled(rules: list[Rule], wishes: list[RuleWish], values: Mapping[str, PageValue]) -> list[Rule]:
    """The rules after these wishes: one that is said again is the same one, and `off` ends those it fits.

    Raises:
        HeinzelError: If there is no such value.
    """
    for wish in wishes:
        if wish.value not in values:
            msg = f"There is no value {wish.value} in data; there are {', '.join(values) or 'none'}"
            raise HeinzelError(msg)
        ways = {name: limit for name in ("below", "above", "equals") if (limit := getattr(wish, name)) is not None}
        if wish.do == "off":
            rules = [rule for rule in rules if rule.value != wish.value or (ways and {rule.way: rule.limit} != ways)]
            continue
        if not all(is_plain(words) for words in (wish.one, wish.many) if words):
            msg = "one and many are what a person reads: plain words, no name of a tool, a value or a column"
            raise HeinzelError(msg)
        one, many = (" ".join(words.split()) for words in (wish.one, wish.many))
        rule = Rule(value=wish.value, column=wish.column, do=wish.do, **ways, one=one, many=many)
        same = next((e for e in rules if not e.asks and e.is_like(rule) and wish.column in {"", e.column}), None)
        if same is not None:
            continue
        rules = [
            each  # one that still waits for a press goes when the same is said of another value
            for each in rules
            if (each.way, each.limit) != (rule.way, rule.limit)
            or (each.value != rule.value and not (each.asks and each.do == rule.do))
        ]
        rules.append(rule)
    return rules


class _Parts(HTMLParser):
    """The parts of a page that hz draws, each with its attributes."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.found: list[tuple[str, dict[str, str]]] = []
        self._filled: set[int] = set()
        """Which of them have rows of their own inside."""
        self._ended = True
        self.feed(html)
        self.close()

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.startswith("hz-"):
            self._ended = False
            self.found.append((tag, {name: value or "" for name, value in attrs}))

    @override
    def handle_data(self, data: str) -> None:
        if data.strip() and self.found and not self._ended:
            self._filled.add(len(self.found) - 1)

    @override
    def handle_endtag(self, tag: str) -> None:
        self._ended = self._ended or tag.startswith("hz-")

    def bare(self) -> str:
        """The first chart or table that says neither whose rows it draws nor has any inside; else empty."""
        for at, (tag, said) in enumerate(self.found):
            if tag in _ROWS and not (said.get("data") or said.get("rows")) and at not in self._filled:
                return tag
        return ""


def _named_in(said: Mapping[str, str], there: Collection[str]) -> list[str]:
    """The columns a part names, each without the title behind it, as the page itself reads them."""
    asked = list[str]()
    for text in filter(None, map(said.get, _COLUMNS_IN)):
        parts = [text] if text.strip().casefold() in there else re.split(r"[,|]", text)
        asked += [each if each.strip().casefold() in there else re.split(r"[:=]", each)[0] for each in parts]
    return [each.strip() for each in asked if each.strip()]


def settled(page: Page, rows: Mapping[str, list[Row]]) -> Page:
    """The page with the column of each rule named, once all it names is in the rows; else the Heinzel mends it now.

    Raises:
        HeinzelError: If a part of the page or a rule names a column that isn't there, or none where hz can't tell.
    """
    for tag, said in _Parts(page.drawn).found:
        there = {name.casefold() for row in rows.get(said.get("data", ""), []) for name in row}
        if there and (missing := [each for each in _named_in(said, there) if each.casefold() not in there]):
            columns = ", ".join(rows[said["data"]][-1])
            msg = f"<{tag}> names {', '.join(missing)}, but {said['data']} has only {columns}"
            raise HeinzelError(msg)
    rules = list[Rule]()
    for rule in page.rules:
        column = number_column(held, rule.column) if (held := rows.get(rule.value)) else rule.column
        if column is None:
            msg = (
                f"{rule.value} has no one number for this rule: name its column, one of {', '.join((held or [{}])[-1])}"
            )
            raise HeinzelError(msg)
        rules.append(rule.model_copy(update={"column": column}))
    return page.model_copy(update={"rules": rules})


def schema_of_data() -> "dict[str, JsonValue]":
    """How the model sees the values of a page."""
    fields: dict[str, JsonValue] = {
        "name": {
            "type": "string",
            "description": "What it counts, in their language, one to four words like prs_per_hour: an alert says it. "
            "The page names it in data=NAME.",
        },
        "tool": {
            "type": "string",
            "description": "A reading tool of yours, named as you call it (mcp__hz__…). hz calls it itself with args "
            f"and gives the page the rows. Or one of {', '.join(_OWN)}.",
        },
        "args": {"type": "object", "description": f"Its arguments. For times that go with the day write {MOMENTS}."},
        "pick": {"type": "string", "description": "Where the rows are in its answer, like rows or result.items."},
        "rows": {
            "type": "array",
            "items": {"type": "object"},
            "description": "Only what no tool of yours can read. Never rows a tool gave you: name that tool.",
        },
    }
    item: JsonValue = {"type": "object", "properties": fields, "additionalProperties": False, "required": ["name"]}
    return {"type": "array", "items": item, "description": "page: its values, by name; a new one is added."}


def schema_of_rules() -> "dict[str, JsonValue]":
    """How the model sees the rules of a page."""
    number: dict[str, JsonValue] = {"type": "number"}
    fields: dict[str, JsonValue] = {
        "value": {"type": "string", "description": "The name of the value in data."},
        "column": {"type": "string", "description": "Which number of its rows, if there are several."},
        "below": number,
        "above": number,
        "equals": number,
        "one": {
            "type": "string",
            "description": "What your person reads after the number 1, in their language: PR of hz merged. For what is "
            "no count, like a price: its name, and no many.",
        },
        "many": {"type": "string", "description": "The same after other numbers: PRs of hz merged."},
        "do": {
            "type": "string",
            "enum": ["notice", "alert", "off"],
            "description": "notice: when they want to be told or notified. alert: only when they say alert or alarm. "
            "off: this rule ends.",
        },
    }
    item: JsonValue = {
        "type": "object",
        "properties": fields,
        "additionalProperties": False,
        "required": ["value", "do"],
    }
    said = (
        "page: when your person wants to hear of a value. hz looks at its last full hour or day each time; no job is "
        "needed. A number per hour needs a value with a row for each hour in data: add it in the same call. The rules "
        "that are there stay."
    )
    return {"type": "array", "items": item, "description": said}


__all__ = [
    "MAX_SCRIPT",
    "DataWish",
    "Made",
    "PageWish",
    "RuleWish",
    "Word",
    "answered",
    "calls_of",
    "goes_on",
    "heard_of",
    "how_often",
    "named",
    "schema_of_data",
    "schema_of_rules",
    "settled",
    "waiting",
]


def data_of(page: Page) -> str:
    """The values and rules of a page as the tool takes them, for the model to change."""
    data = [
        {"name": each.name, "tool": each.read.tool, "args": each.read.args, "pick": each.read.pick}
        if each.read is not None
        else {"name": each.name, **({"rows": each.rows} if each.rows is not None else {"own": True})}
        for each in page.data
    ]
    rules = [{"value": each.value, each.way: each.limit, "do": each.do} for each in page.rules]
    return json.dumps({"data": data, "rules": rules}, ensure_ascii=False)
