"""What hz itself checks before a sentence of the night counts: its places, its numbers, and that nothing is lost.

The AI that wrote a sentence is not asked whether it is true. A sentence without a place in the transcript is thrown
away here, and so is one with a number or a date that does not stand there (ADR 0223).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._transcript"]

import re
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from typing import Final, Literal

from heinzel.modules.heinzel._dream_day import Day, Entry
from heinzel.modules.heinzel._dream_models import Thing
from heinzel.modules.heinzel._transcript import folded

_MONTHS: Final = (
    ("january", "januar", "jan"),
    ("february", "februar", "feb"),
    ("march", "marz", "mar"),
    ("april", "apr"),
    ("may", "mai"),
    ("june", "juni", "jun"),
    ("july", "juli", "jul"),
    ("august", "aug"),
    ("september", "sep"),
    ("october", "oktober", "oct", "okt"),
    ("november", "nov"),
    ("december", "dezember", "dec", "dez"),
)
_MONTH_OF: Final = {name: number for number, names in enumerate(_MONTHS, start=1) for name in names}
_NAMES: Final = "|".join(sorted(_MONTH_OF, key=len, reverse=True))
_DATES: Final = (
    re.compile(r"\b(?P<y>\d{4})-(?P<m>\d\d)-(?P<d>\d\d)\b"),
    re.compile(rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th|\.)?\s+(?:of\s+)?(?P<n>{_NAMES})\b\.?(?:,?\s+(?P<y>\d{{4}}))?"),
    re.compile(rf"\b(?P<n>{_NAMES})\b\.?\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(?P<y>\d{{4}}))?"),
    re.compile(r"\b(?P<d>\d{1,2})\.(?P<m>\d{1,2})\.(?P<y>\d{4})?"),
    re.compile(rf"\b(?P<n>{_NAMES})\s+(?P<y>\d{{4}})\b"),
)
_NUMBER: Final = re.compile(r"\d+(?:[.,:]\d+)*")
_WORD: Final = re.compile(r"[^\W\d_][\w'\u2019-]*")
BEFORE: Final = timedelta(days=31)
AFTER: Final = timedelta(days=100)
"""“Tomorrow” and “next month” become a date; one further from the day it was said on has to stand there itself."""
A_YEAR: Final = timedelta(days=366)
"""“In May” is the next May, so its year may be added."""
_FROM: Final = re.compile(r"\s*\((?P<name>[^()]{1,60}), (?P<day>\d{1,2} \w+ \d{4}), (?P<place>[\w-]+)\)\s*$")
_UNTIL: Final = "Until "


_DAY_WORD: Final = re.compile(
    r"\b(?:to-?day|tonight|to-?morrow|yesterday|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|weeks?|weekend|months?|years?"
    r"|days?|next|last|ago|christmas|easter|heute|morgen|ubermorgen|gestern|(?:mon|diens|donners|frei|sams|sonn)tags?"
    r"|sonnabends?|mittwochs?|wochen?|wochenende|monate?n?|jahre?n?|tage?n?|nachste[nrsm]?|letzte[nrsm]?|vor|weihnachten"
    rf"|ostern|{_NAMES})\b"
)
"""Words by which somebody means a day. Without one, a date is made up, unless it is that of the talk itself."""
_CLOCK: Final = re.compile(r"\b(?:12|24)[ -]?(?:h|hours?|stunden)\b|\b(?:12|24)-(?=hour|stunden)")
"""“In 24-hour form” is how one says 19:30 in words; nobody has to have said 24."""


def numbers_in(text: str) -> set[str]:
    """The numbers of a text, so that 19.30 and 19:30 are the same."""
    return {re.sub(r"[.,]", ":", found) for found in _NUMBER.findall(text)}


_LINK: Final = re.compile(r"(?:https?://|www\.)[^\s)>\]]*[\w/]|[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
"""A link or an address; it has to be letter for letter what somebody said."""


_NO_NOTE: Final = re.compile(r"\[a secret|\bhz\b", re.IGNORECASE)


def why_not(thing: Thing, day: Day) -> str | None:
    """Why this sentence does not count; None when it does."""
    entries = [entry for place in thing.places if (entry := day.at(place)) is not None]
    if not entries:
        return "it names no place in the transcript"
    whose = {entry.who for entry in entries}
    if thing.kind == "rule" and whose != {"person"}:
        return "only the person says how a Heinzel shall work"
    if thing.kind in {"fact", "wish"} and "person" not in whose:
        return "the person did not say it"
    if thing.kind in {"lesson", "open"} and not whose & {"person", "hz"}:
        return "nobody but the Heinzel itself says so"
    text = f"{thing.about}. {thing.text}"  # its subject becomes the title of a note
    if _NO_NOTE.search(text):
        return "it is about a password or a key, or about hz itself"
    entries = [entry for entry in entries if entry.who != "heinzel" or _said_yes_to(entry, day)]
    said = [entry.text for entry in entries]
    strange = {link for link in _LINK.findall(text) if not any(link in text for text in said)}
    strange = strange or _numbers_not_said(text, entries)
    return f"nobody said {', '.join(sorted(strange))}" if strange else None


_NOT: Final = frozenset(
    ("no", "not", "never", "none", "nobody", "cannot", "nicht", "nie", "niemand", "kein", "keine", "keinen", "keiner")
)
_YES: Final = re.compile(
    r"\s*(?:(?:yes|yep|exactly|correct|ok|okay|ja|genau|stimmt|passt)\b|(?:right|richtig)\s*(?:[.,;!]|$))",
    re.IGNORECASE,
)
_YES_BUT: Final = _NOT | {"but", "aber", "sondern", "instead", "rather"}


def _said_yes_to(entry: Entry, day: Day) -> bool:
    """Whether the person's next words are a yes. Else a number or a day only the Heinzel named may be its guess."""
    after = day.at(entry.place + 1)
    if after is None or after.who != "person" or _YES.match(after.text) is None:
        return False
    return not numbers_in(after.text) and not _words(after.text) & _YES_BUT


def _numbers_not_said(text: str, entries: Sequence[Entry]) -> set[str]:
    said = set[str]().union(*(numbers_in(entry.text) for entry in entries))
    rest = folded(text)
    if any(":" in number for number in said):
        rest = _CLOCK.sub(" ", rest)
    for shape in _DATES:
        for found in list(shape.finditer(rest)):
            if _is_near(found, entries):
                rest = rest.replace(found[0], " ")
    return numbers_in(rest) - said


def _but_dates(text: str) -> set[str]:
    """The numbers of a text without those of its dates: “from 26 December on” is no other price."""
    rest = folded(text)
    for shape in _DATES:
        rest = shape.sub(" ", rest)
    return numbers_in(rest)


def _is_near(found: "re.Match[str]", entries: Sequence[Entry]) -> bool:
    """Whether this date can be what somebody meant on the day of one of these entries."""
    parts = found.groupdict()
    month, day = _MONTH_OF[parts["n"]] if parts.get("n") else int(parts["m"]), parts.get("d")
    for entry in entries:
        said_on = entry.at.astimezone().date()
        words = folded(entry.text)
        of_a_day = _DAY_WORD.search(words) is not None or (day is not None and day in numbers_in(words))
        for year in [int(parts["y"])] if parts.get("y") else [said_on.year, said_on.year + 1, said_on.year - 1]:
            try:
                meant = date(year, month, int(day or 1))
            except ValueError:
                continue
            if (of_a_day or meant == said_on) and said_on - BEFORE <= meant <= said_on + (AFTER if day else A_YEAR):
                return True
    return False


# Lines of a note -----------------------------------------------------------------------------------------------------


def day_words(at: datetime) -> str:
    """26 December 2026, on the clock of the workspace."""
    local = at.astimezone()
    return f"{local.day} {local:%B %Y}"


def as_line(text: str, name: str, entry: Entry) -> str:
    """One sentence as a line of a note, with where it is from."""
    return f"- {text.strip()} ({name.replace('(', '').replace(')', '')}, {day_words(entry.at)}, {entry.where})"


def ended(line: str, at: datetime) -> str:
    """A line that is no longer so: it stays, with the day until which it was."""
    bare = re.sub(r"^\s*[-*+]\s+", "", line)
    return line if bare.startswith(_UNTIL) else f"- {_UNTIL}{day_words(at)}: {bare}"


def is_over(line: str) -> bool:
    """Whether a line says what is no longer so."""
    return line.lstrip("-*+ ").startswith(_UNTIL)


def bare(line: str) -> str:
    """What a line says, without its dot and its place."""
    return _FROM.sub("", re.sub(r"^\s*[-*+]\s+", "", line)).strip()


type Change = Literal["known", "ended", "reworded", "beside"]
_SENTENCE: Final = re.compile(rf"(?<=[\w)][.!?])\s+(?!(?i:{_NAMES}|märz)\b)(?=[^\W\d_a-z])")
"""Where a sentence begins; “14. März” is no such place."""


def _words(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", folded(text)))


def _turns(line: str, text: str) -> bool:
    """Whether one says no where the other doesn't. “15, not 12” is no such no: there the numbers say what holds."""
    return not numbers_in(text) and _words(bare(line)) & _NOT != _words(text) & _NOT


def change_of(line: str, text: str, was: str, now: str) -> Change:
    """What a new sentence is to the line the AI says it takes the place of.

    `ended`: something in it is no longer so, and only this gets an “Until”. The AI names what `was` and what is so
    `now`, and hz looks both up: a line that already has the new words is not over, whatever the AI says. `reworded`:
    the same in other words, and nothing is lost. `beside`: hz can't tell, so both stay.
    """
    if _turns(line, text):
        return "ended"
    other = says_other_numbers(line, text)
    if not other and any(_words(each) <= _words(bare(line)) for each in (text, _NOT_SO.sub("", text))):
        return "known"
    old, new, was, now = folded(bare(line)), folded(text), folded(was.strip(" .")), folded(now.strip(" ."))
    if was and now and was != now:
        there = was in old and was not in new and now in new and now not in old
        same_numbers = numbers_in(was) and numbers_in(was) == numbers_in(now)
        if there and not same_numbers:
            return "ended"
    if other and not _but_dates(_so(bare(line))) <= _but_dates(_so(text)):
        return "ended"  # a number of the line does not hold any more; one that only came along ends nothing
    return "reworded" if loses_nothing(text, line) else "beside"


def says_other_numbers(line: str, text: str) -> bool:
    """Whether `text` says a number, but for its dates, that the line doesn't say. “15, not 12” says only 15."""
    return bool(_but_dates(_so(text)) - numbers_in(_so(bare(line))))


_SO_MANY: Final = r"(?:at\s+|um\s+)?[€$£]?\d[\d.:,]*"
_NOT_SO: Final = re.compile(
    rf"[,;(]?\s*\b(?:not|no longer|instead of|rather than|nicht mehr|nicht|statt|anstatt)\s+{_SO_MANY}", re.IGNORECASE
)
"""“, not 12”: the number that does not hold. “Not after 12” is a rule of its own and no such thing."""
_WAS_SO: Final = re.compile(rf"\b(?:it|es)\s+(?:was|used to be|war)\s+{_SO_MANY}", re.IGNORECASE)


def _so(text: str) -> str:
    """A text without the numbers of which it says that they don't hold; the whole of it if no other is left."""
    rest = _WAS_SO.sub(" ", _NOT_SO.sub(" ", text))
    return rest if numbers_in(rest) else text


_SMALL: Final = frozenset(
    ("a", "an", "the", "like", "please", "also", "always", "me", "der", "die", "das", "bitte", "auch", "immer", "mir")
)
"""Words that make no other rule of it."""


def is_agreed(rule: str, contract: str) -> bool:
    """Whether a sentence of what a Heinzel is there for says this rule already, but for a small word.

    Any other word may turn it round (morning, evening), so then the person is rather asked once more.
    """
    new = _words(rule) - _SMALL
    said = (each for line in contract.splitlines() for each in _SENTENCE.split(line))
    return bool(new) and any(_words(each) - _SMALL == new for each in said)


def ended_part(line: str, was: str, at: datetime) -> str:
    """The line with its “Until”; of several sentences only the one with `was` is over, and the others stay."""
    parts = _SENTENCE.split(bare(line))
    over = [part for part in parts if was.strip(" .") and folded(was.strip(" .")) in folded(part)]
    if len(parts) == 1 or len(over) != 1:
        return ended(line, at)
    rest = " ".join(part for part in parts if part is not over[0])
    begins = re.match(r"\s*(?:[-*+]\s+)?", line)
    source = _FROM.search(line)
    return f"{begins[0] if begins else ''}{rest}{source[0] if source else ''}\n{ended(over[0], at)}"


def is_known(text: str, lines: Iterable[str]) -> bool:
    """Whether one of these lines says the same, letter for letter but for capitals and marks."""
    return folded(text.strip(" .")) in {folded(bare(line).strip(" .")) for line in lines}


_BEGINS: Final = frozenset(
    [
        "the",
        "a",
        "an",
        "it",
        "its",
        "he",
        "she",
        "they",
        "we",
        "i",
        "you",
        "your",
        "my",
        "our",
        "this",
        "that",
        "these",
        "those",
        "there",
        "then",
        "now",
        "in",
        "on",
        "at",
        "for",
        "from",
        "to",
        "with",
        "of",
        "and",
        "but",
        "if",
        "when",
        "until",
        "since",
        "der",
        "die",
        "das",
        "den",
        "dem",
        "ein",
        "eine",
        "einen",
        "es",
        "er",
        "sie",
        "wir",
        "ich",
        "du",
        "dein",
        "deine",
        "mein",
        "meine",
        "unser",
        "unsere",
        "dies",
        "diese",
        "dann",
        "jetzt",
        "im",
        "am",
        "an",
        "auf",
        "bei",
        "fur",
        "von",
        "mit",
        "zu",
        "und",
        "aber",
        "wenn",
        "bis",
        "seit",
    ]
)
"""Words that are no name although a sentence begins with them."""


def loses_nothing(stays: str, goes: str) -> bool:
    """Whether every number and every name of `goes` stands in `stays`, so that it may go."""
    if is_over(goes) != is_over(stays):
        return False
    old, new = bare(goes), bare(stays)
    if numbers_in(old) - numbers_in(new) or "](" in old or "[[" in old:
        return False
    there = folded(new)
    words = _WORD.findall(old)
    names = [word for n, word in enumerate(words) if word[0].isupper() and (n or folded(word) not in _BEGINS)]
    return all(folded(name) in there for name in names)
