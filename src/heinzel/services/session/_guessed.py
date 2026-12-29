"""Which values on a card nobody said: the Heinzel names them in `guessed`, hz adds those it finds (ADR 0193).

A person says “dentist, Wednesday, 15:15”, and the card also has an end and an address. A yes to it is a yes to them, so
the card marks them. A model forgets to say what it assumed; so hz looks for the times, days, addresses and names of
the call in what the person wrote in this chat and in what was read in it, and adds each field with one that stands in
neither. An answer that only repeats what the Heinzel had asked for proves nothing. It compares plainly: a mark too many
costs a look, a mark too few an appointment at the wrong place. What came as a picture hz can't read, so after one it
adds nothing in that turn.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import re
import threading
import unicodedata
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import cache
from typing import Any, Final, cast

GUESSED: Final = "guessed"
"""The argument every tool has whose call is a card, and the field of the card it ends up in."""
SCHEMA: Final[dict[str, Any]] = {"type": "array", "items": {"type": "string"}}
SAYS: Final = "Name in `guessed` each field whose value you assumed."
"""What the description of such a tool says about it."""


REACHES: Final = frozenset({"at", "every_minutes", "from", "to", "days", "tell"})
"""What a card about a Heinzel marks: when and how it reaches the person. A name or a look is a suggestion."""
BESIDES_AN_ASK: Final[set[str]] = {
    *("ask_id", "asked_at", "has", "was", "was_role", "problem", "look", "touches", "digest", "guessed", "servers")
}
"""What of such a card doesn't make two questions different: when it was asked, and how things stand beside it."""


def with_guesses(schema: dict[str, Any]) -> dict[str, Any]:
    """The `schema` of a tool whose every call is a card, now with `guessed`; one that takes nothing stays as it is."""
    fields: dict[str, Any] = schema.get("properties") or {}
    return schema | {"properties": {**fields, GUESSED: SCHEMA}} if fields else schema


_NO_WORDS: Final = re.compile(r"(?:^|.*_)(?:ids?|uid|ref|expected|hash|key|token|revision|time_?zone|tz)$")
"""Names of arguments that hold no value a person would say."""
_WHO_OR_WHERE: Final = frozenset(
    [
        "address",
        "assignee",
        "assignees",
        "attendee",
        "attendees",
        "bcc",
        "cc",
        "city",
        "company",
        "contact",
        "guest",
        "guests",
        "location",
        "name",
        "organizer",
        "owner",
        "participant",
        "participants",
        "people",
        "person",
        "persons",
        "place",
        "recipient",
        "recipients",
        "room",
        "to",
        "where",
        "who",
        "whom",
        "with",
    ]
)
"""An argument with one of these words in its name holds a name or a place: all of it is looked for."""

_CLOCK: Final = re.compile(r"(?<![\d:.])([01]?\d|2[0-4])[:.h]([0-5]\d)(?!\d)\s*([ap])?\.?(?:m\b)?")
_FULL_HOUR: Final = re.compile(r"(?<![\d:.])(\d{1,2})\s*(?:(uhr|o['\u2019]?clock)\b|([ap])\.?m\b)")
_BARE_HOUR: Final = re.compile(
    r"\b(?:at|by|from|to|till|until|around|before|after|and|um|ab|bis|von|vor|nach|gegen|und)\s+(\d{1,2})(?![\d:.]\d|\d)"
)
_SPAN: Final = re.compile(r"(?<![\d:.])(\d{1,2})\s*[-\u2013]\s*(\d{1,2})(?![\d:.]\d|\d)")
_PART: Final = re.compile(
    r"\b(half past|quarter past|quarter to|halb|viertel nach|viertel vor)\s+(\d{1,2}(?!\w)|[^\W\d]+)"
)
_PARTS: Final = {
    "half past": 30,
    "quarter past": 15,
    "quarter to": -15,
    "halb": -30,
    "viertel nach": 15,
    "viertel vor": -15,
}
_NUMBERS: Final = {
    word: number
    for words in (
        "one two three four five six seven eight nine ten eleven twelve",
        "eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf",
    )
    for number, word in enumerate(words.split(), 1)
}
_NAMED_TIME: Final = re.compile(r"\b(?:(noon|midday|mittags?)|midnight|mitternacht)\b")
_LASTS: Final = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[.,]\d{1,2})?)\s*-?\s*(min|minutes?|minuten?|h|hrs?|hours?|stunden?)\b"
)
_LASTS_IN_WORDS: Final = {
    "half an hour": 30,
    "halbe stunde": 30,
    "an hour": 60,
    "one hour": 60,
    "eine stunde": 60,
    "two hours": 120,
    "zwei stunden": 120,
}

_IN_A_VALUE: Final = re.compile(r"(?<![\d:])([01]\d|2[0-3]):([0-5]\d)(?!\d)")
_MOMENT: Final = re.compile(r"\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:[Zz]|[+-]\d{2}:?\d{2})?")
_DAY: Final = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_WEEKDAYS: Final = (
    ("monday", "mon", "montag", "mo"),
    ("tuesday", "tue", "dienstag", "di"),
    ("wednesday", "wed", "mittwoch", "mi"),
    ("thursday", "thu", "donnerstag", "do"),
    ("friday", "fri", "freitag", "fr"),
    ("saturday", "sat", "samstag", "sonnabend", "sa"),
    ("sunday", "sun", "sonntag", "so"),
)
_SHORT: Final = frozenset({"mo", "di", "mi", "do", "fr", "sa", "so", "sun", "sat"})
"""Short names that are words of their own: they count only before a comma, a dot or a number."""
_MONTHS: Final = (
    "jan(?:uary|uar)?",
    "feb(?:ruary|ruar)?",
    "mar(?:ch)?|märz?",
    "apr(?:il)?",
    "may|mai",
    "june?|juni",
    "july?|juli",
    "aug(?:ust)?",
    "sept?(?:ember)?",
    "o[ck]t(?:ober)?",
    "nov(?:ember)?",
    "de[cz](?:ember)?",
)
_REACH: Final = (
    (re.compile(r"\b(?:daily|every ?day|weekdays?|täglich|jeden tag|werktags)\b"), None),
    (re.compile(r"\b(?:months?|monat|weeks|wochen)\b"), 62),
    (re.compile(r"\bin \w+ (?:days?|tagen?)\b"), 31),
    (re.compile(r"\b(?:week|weekend|woche|wochenende)\b"), 14),
    (re.compile(r"\b(?:today|tonight|tomorrow|heute|morgen|übermorgen)\b"), 2),
)
"""Words that name a day by where it stands from now, and how many days from today that can be; None: any day.
hz doesn't work out which day it is, and takes each within reach as said."""
_NEAR: Final = {
    0: re.compile(r"\b(?:today|tonight|heute)\b"),
    1: re.compile(r"\b(?:tomorrow|morgen)\b"),
    2: re.compile(r"\b(?:day after tomorrow|übermorgen)\b"),
}
"""Those of them that name one day, by how far it is from today."""

_WEB_OR_MAIL: Final = re.compile(r"https?://\S+|[^\s<>()\[\],;\"']+@[^\s<>()\[\],;\"']+\.\w+")
_PHONE: Final = re.compile(r"(?<![\w-])\+?\d(?:[\s()/-]{0,2}\d){6,}(?![\w-])")
_TOKEN: Final = re.compile(r"\w+")


def _plain(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _hours(hour: int, minute: int, half: str | None) -> Iterator[int]:
    """The minutes of the day “3:15” may mean: with neither am nor pm, both.

    Yields:
        Each as minutes from midnight.
    """
    if half is None:
        yield hour % 24 * 60 + minute
    if 1 <= hour <= 12:  # noqa: PLR2004 - the clock face
        yield from (hour % 12 * 60 + minute + late for late in ((0, 720) if half is None else (720 * (half == "p"),)))


def _times(text: str) -> set[int]:
    """The minutes of the day that plain `text` names, in digits or in words."""
    found = {at for hour, minute, half in _CLOCK.findall(text) for at in _hours(int(hour), int(minute), half or None)}
    whole = [(hour, half or None) for hour, _, half in _FULL_HOUR.findall(text)]
    whole += [(hour, None) for hour in _BARE_HOUR.findall(text)]
    whole += [(hour, None) for span in _SPAN.findall(text) for hour in span]
    found |= {at for hour, half in whole if int(hour) <= 24 for at in _hours(int(hour), 0, half)}  # noqa: PLR2004
    for part, said in _PART.findall(text):
        hour = int(said) if said.isdecimal() else _NUMBERS.get(said, 0)
        found |= {(at + _PARTS[part]) % 1440 for at in _hours(hour, 0, None)} if hour else set()
    return found | {720 if noon else 0 for noon in _NAMED_TIME.findall(text)}


def _lengths(text: str) -> set[int]:
    said = {
        round(float(number.replace(",", ".")) * (1 if unit.startswith("min") else 60))
        for number, unit in _LASTS.findall(text)
    }
    return said | {minutes for words, minutes in _LASTS_IN_WORDS.items() if words in text}


def _names_day(text: str, day: date) -> bool:
    if day.isoformat() in text:
        return True
    names = _WEEKDAYS[day.weekday()]
    if any(re.search(rf"\b{name}{'(?=[.,]|\\s*\\d)' if name in _SHORT else 's?\\b'}", text) for name in names):
        return True
    month = _MONTHS[day.month - 1]
    number = rf"0?{day.day}(?:st|nd|rd|th|\.)?"
    written = (
        rf"(?<!\d){number}\s*(?:of\s+)?(?:{month})\b",
        rf"\b(?:{month})\b\.?\s+{number}(?!\d)",
        rf"(?<![\d.])0?{day.day}\.\s?0?{day.month}(?:\.|(?!\d))",
        rf"(?<![\d/])(?:0?{day.day}/0?{day.month}|0?{day.month}/0?{day.day})(?!\d)",
        rf"\b(?:the|am|on)\s+(?:the\s+)?0?{day.day}(?:st|nd|rd|th|\.)",
    )
    return any(re.search(each, text) for each in written)


def _moments(value: str) -> Iterator[tuple[date | None, set[int]]]:
    """Each day and time in a value, with the ways a person may have said the time: there and on this clock.

    Yields:
        The day, if there is one, and the minutes of the day; none for a whole day.
    """
    rest = value
    for said in _MOMENT.findall(value):
        rest = rest.replace(said, " ")
        with contextlib.suppress(ValueError):
            at = datetime.fromisoformat(said)
            here = [at, *([at.astimezone()] if at.tzinfo is not None else [])]
            clock = {each.hour * 60 + each.minute for each in here}
            yield at.date(), set[int]() if 0 in clock else clock  # midnight is how a whole day is written
    for year, month, day in _DAY.findall(rest):
        with contextlib.suppress(ValueError):
            yield date(int(year), int(month), int(day)), set()
    for hour, minute in _IN_A_VALUE.findall(_DAY.sub(" ", rest)):
        yield None, {int(hour) * 60 + int(minute)}


def _strings(name: str, value: object) -> Iterator[tuple[str, str]]:
    """Each text in a value with the name it stands under, however deep; none of what only a program reads.

    Yields:
        The name, and the text.
    """
    if _NO_WORDS.fullmatch(name.casefold()):
        return
    if isinstance(value, str):
        yield name, value
    elif isinstance(value, Mapping):
        for key, each in cast("Mapping[object, object]", value).items():
            yield from _strings(str(key), each)
    elif isinstance(value, list | tuple | set | frozenset):
        for each in cast("Iterable[object]", value):
            yield from _strings(name, each)
    elif isinstance(value, date):
        yield name, value.isoformat()


@dataclass
class Heard:
    """What one turn has to go by: the words of its person, and what it has read."""

    person: Callable[[], Iterable[str]] = tuple
    """What they wrote in this chat; asked for with the first card, for most turns make none."""
    earlier: Callable[[], Iterable[str]] = tuple
    """What was read in this chat before the turn; asked for only when a value stands nowhere else."""
    _read: list[str] = field(default_factory=list[str], init=False)
    _new: list[tuple[str, Mapping[str, Any] | None]] = field(
        default_factory=list[tuple[str, Mapping[str, Any] | None]], init=False
    )
    """What was read since the last card, each with what the Heinzel had asked for to get it."""
    _before: list[str] | None = field(default=None, init=False)
    _said: list[str] | None = field(default=None, init=False)
    _blind: bool = field(default=False, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    def read(self, answer: object, asked: Mapping[str, Any] | None = None) -> None:
        """Keep what a file says, or a tool that was `asked` for something; hz can't read a picture, the only other."""
        with self._lock:
            if isinstance(answer, str):
                self._new.append((answer, asked))
            else:
                self._blind = True

    def keep(self, answer: str, asked: Mapping[str, Any] | None = None) -> str:
        """The same `answer`, now also one of what was read."""
        self.read(answer, asked)
        return answer

    def _known(self) -> tuple[list[str], list[str]]:
        """What the person said and what was read in this turn, plainly; the caller holds the lock."""
        if self._said is None:
            self._said = [*map(_plain, self.person())]
        for answer, asked in self._new:
            self._read.append(without_echoes(answer, asked, [*self._said, *self._read]))
        self._new.clear()
        return self._said, [*self._read]

    def lacks(self, name: str, value: object, beside: Iterable[object] = ()) -> bool:
        """Whether a time, a day, an address or a name in `value` stands nowhere in it; `beside`: the card's others."""
        strings = list(_strings(name, value))
        if self._blind or not strings:
            return False
        starts = _starts(beside)
        with self._lock:
            said, read = self._known()
        if not _lack(strings, said, read, starts):
            return False
        with self._lock:
            if self._before is None:
                self._before = [*map(_plain, self.earlier())]
        return _lack(strings, said, [*read, *self._before], starts)

    def holds(self, name: str, value: object, beside: Iterable[object] = ()) -> bool:
        """Whether `value` is only a day or a time that the person named: then it is no guess, whoever says so."""
        strings = [text for _, text in _strings(name, value)]
        with self._lock:
            said = self._said
        starts = _starts(beside)
        return said is not None and bool(strings) and all(_is_said(text, said, starts) for text in strings)


def _without_time(plain: str, clock: set[int]) -> str:
    """Take one time out, however it is written: “16:00”, “16.00”, “4 pm” and “16 Uhr” are the same."""

    def cut(said: re.Match[str]) -> str:
        return " " if _times(said[0]) & clock else said[0]

    return _FULL_HOUR.sub(cut, _CLOCK.sub(cut, plain))


def without_echoes(answer: str, asked: Mapping[str, Any] | None, known: Iterable[str]) -> str:
    """`answer`, plainly, without what the Heinzel had `asked` for and nobody had said: “nothing at Lindenweg 5”."""
    plain, known = _plain(answer), list(known)
    for _, text in _strings("", asked or {}):
        moments = list(_moments(text))
        for day, clock in moments:
            if day is not None and not _is_known_day(day, known, known):
                plain = plain.replace(day.isoformat(), " ")
            if clock and not _says_time(known, clock, set()):
                plain = _without_time(plain, clock)
        phrase = _plain(text)
        few = phrase.isdecimal() and len(phrase) < 7  # noqa: PLR2004 - a year or a number, not a telephone's
        if not moments and not few and len(phrase) > 2 and not any(phrase in each for each in known):  # noqa: PLR2004
            plain = re.sub(rf"(?<!\w){re.escape(phrase)}(?!\w)", " ", plain)
    return plain


def _starts(values: Iterable[object]) -> set[int]:
    """The times on a card, from which a length may count that the person said in another message."""
    texts = (text for value in values for _, text in _strings("", value))
    return {at for text in texts for _, clock in _moments(text) for at in clock}


def _is_said(value: str, said: list[str], starts: set[int]) -> bool:
    moments = list(_moments(value))
    if not moments or _TOKEN.search(_without_moments(value)):
        return False
    days = [day for day, _ in moments if day is not None]
    clocks = [clock for _, clock in moments if clock]
    return all(
        any(
            _names_day(each, day) or ((away := _from_today(day)) in _NEAR and _NEAR[away].search(each)) for each in said
        )
        for day in days
    ) and all(_says_time(said, clock, starts) for clock in clocks)


def _lack(strings: list[tuple[str, str]], said: list[str], read: list[str], starts: set[int]) -> bool:
    texts = [" | ".join(said), *read]
    words = cache(lambda: [set(_TOKEN.findall(text)) for text in texts])  # once for all the guests of a card
    return any(
        _lacks_moment(text, said, read, starts) or _lacks_address(text, texts) or _lacks_name(under, text, words)
        for under, text in strings
    )


def _lacks_moment(value: str, said: list[str], read: list[str], starts: set[int]) -> bool:
    for day, clock in _moments(value):
        if day is not None and not _is_known_day(day, said, [*said, *read]):
            return True
        if clock and not _says_time(said, clock, starts) and not any(clock & _times(text) for text in read):
            return True
    return False


def _from_today(day: date) -> int:
    return (day - datetime.now().astimezone().date()).days


def _is_known_day(day: date, said: list[str], texts: list[str]) -> bool:
    away = abs(_from_today(day))
    reach = [words for words, days in _REACH if days is None or away <= days]
    return any(words.search(each) for words in reach for each in said) or any(_names_day(each, day) for each in texts)


def _says_time(said: list[str], clock: set[int], starts: set[int]) -> bool:
    """Whether the person named the time, or how long it takes from one in the same message or on the same card."""
    times = [_times(each) for each in said]
    named = set[int]().union(*times)
    if clock & named:
        return True
    for each, there in zip(said, times, strict=True):
        counts_from = there | (starts & named)
        if any(
            (at - long) % 1440 in counts_from or (at + long) % 1440 in counts_from
            for at in clock
            for long in _lengths(each)
        ):
            return True
    return False


def _lacks_address(value: str, texts: list[str]) -> bool:
    """Whether a link, a mail address or a phone number in it is new."""
    plain = _plain(value)
    parts = [each.rstrip(".,;:!?)/") for each in _WEB_OR_MAIL.findall(plain)]
    if any(all(part not in text for text in texts) for part in parts):
        return True
    numbers = [re.sub(r"\D", "", each)[-6:] for each in _PHONE.findall(_without_moments(plain))]
    return any(all(number not in re.sub(r"\D", "", text) for text in texts) for number in numbers)


def _lacks_name(under: str, value: str, known: Callable[[], list[set[str]]]) -> bool:
    """Whether a name or a place in it is new: one text has to have all its words."""
    words_of_it = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", under).casefold()
    if not _WHO_OR_WHERE & set(re.split(r"[_\W]+", words_of_it)):
        return False
    words = set(_TOKEN.findall(_without_moments(_plain(value))))
    return bool(words) and not any(words <= each for each in known())


def _without_moments(value: str) -> str:
    return _IN_A_VALUE.sub(" ", _DAY.sub(" ", _MOMENT.sub(" ", value)))


_HEARD: ContextVar[Heard | None] = ContextVar("hz_heard", default=None)
_ASKED: ContextVar[dict[str, Any] | None] = ContextVar("hz_asked", default=None)
_CALL: ContextVar[Mapping[str, Any] | None] = ContextVar("hz_guessing_call", default=None)


@contextlib.contextmanager
def hearing(heard: Heard | None) -> Generator[dict[str, Any]]:
    """Hold a card made in here to what the turn has `heard`; None: only the model says what it guessed.

    Yields:
        What the model asks for in here, filled as it calls.
    """
    asked = dict[str, Any]()
    token, mine = _HEARD.set(heard), _ASKED.set(asked)
    try:
        yield asked
    finally:
        _ASKED.reset(mine)
        _HEARD.reset(token)


@contextlib.contextmanager
def calling_with(arguments: Mapping[str, Any]) -> Generator[None]:
    """Keep what the model called a tool with, as long as that may become a card; an outer call holds.

    Yields:
        Nothing.
    """
    token = _CALL.set(arguments) if _CALL.get() is None else None
    if token is not None and (asked := _ASKED.get()) is not None:
        asked.update(arguments)
    try:
        yield
    finally:
        if token is not None:
            _CALL.reset(token)


def called_with[Answer](arguments: Mapping[str, Any], run: Callable[[], Answer]) -> Answer:
    """What `run` answers, with `arguments` kept for a card it may make (`calling_with`)."""
    with calling_with(arguments):
        return run()


def guesses(carrier: type, fields: Iterable[str] | None = None) -> dict[str, Any]:
    """What a `carrier` of a card gets of the call that made it: `guessed`, or nothing.

    `fields`: those the card has. An hz that updated itself may hold a carrier from before there was `guessed`; then
    the card is one without marks.
    """
    call, heard = _CALL.get(), _HEARD.get()
    known = getattr(carrier, "model_fields", None) or getattr(carrier, "__dataclass_fields__", {})
    if call is None or GUESSED not in known:
        return {}
    said: object = call.get(GUESSED)
    named = {str(each) for each in cast("list[object]", said)} if isinstance(said, list) else set[str]()
    given = {name: value for name, value in call.items() if name != GUESSED and value is not None}
    there = given.keys() if fields is None else given.keys() & set(fields)
    found = [name for name in given if name in there and _is_a_guess(heard, name, given, named=name in named)]
    return {GUESSED: found} if found else {}


def _is_a_guess(heard: Heard | None, name: str, given: Mapping[str, object], *, named: bool) -> bool:
    if heard is None:
        return named
    beside = [value for other, value in given.items() if other != name]
    try:
        return heard.lacks(name, given[name], beside) or (named and not heard.holds(name, given[name], beside))
    except Exception:  # noqa: BLE001 - a mark is not worth a card
        return named


__all__ = [
    "BESIDES_AN_ASK",
    "GUESSED",
    "REACHES",
    "SAYS",
    "SCHEMA",
    "Heard",
    "called_with",
    "calling_with",
    "guesses",
    "hearing",
    "with_guesses",
    "without_echoes",
]
