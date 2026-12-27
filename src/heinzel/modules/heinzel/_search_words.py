"""What in the words of a search could be somebody's secret: a number, an address or a key (ADR 0226).

A turn that has read something private may still search while its person reads along, for a topic out of a mail tells
little. A code, an account number, an address or a key tells everything, so words that hold one wait on a card, unless
the person has typed it in this talk themselves. Numbers written out as words are not seen here.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._crew_tools",
    "heinzel.modules.heinzel._dream_day",
]

import re
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from datetime import date, timedelta
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._crew_tools import own_words
from heinzel.modules.heinzel._dream_day import without_keys

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

_NEAR: Final = timedelta(days=60)
"""How far from today a date is still one of the calendar and tells nobody anything."""
_BACK: Final = 200
"""How many of the newest messages of a talk are looked through for what the person typed."""
_BY_A_PRESS: Final = "message-search-answer-"
"""How the key of the message begins that a press on a card leaves: hz wrote those words, whoever pressed."""
_ADDRESS: Final = re.compile(r"\S+@\S+|\S*://\S+|\b(?:[\w-]+\.)+[^\W\d_]{2,}\b(?:/\S*)?")
_RUN: Final = re.compile(r"\d+(?:[\s\-./,:;()+_'\u2019*#|\\]{1,3}\d+)*")
"""Digits that belong together, whatever stands between them: 471 182, 471-182 and 471.182 are one number."""
_LETTERS: Final = re.compile(r"\b(?=[A-Z-]{6})[A-Z]+(?:-[A-Z]+)*\b")
"""Six capitals or more: codes to get back into an account often look like that."""
_ISO: Final = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DOTS: Final = re.compile(r"\b(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})\b")
_MONTHS: Final = (
    *(("jan",), ("feb",), ("mar", "mär", "mrz"), ("apr",), ("may", "mai"), ("jun",), ("jul",), ("aug",), ("sep",)),
    *(("oct", "okt"), ("nov",), ("dec", "dez")),
)
_DAY_FIRST: Final = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th|\.)?\s+([^\W\d_]{3,})\.?(?:,?\s+(\d{4}))?\b")
_MONTH_FIRST: Final = re.compile(r"\b([^\W\d_]{3,})\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?\b")
_OPERATOR: Final = re.compile(r"""[:"“”„«»|*~(){}\[\]<>=]|(?:^|\s)[-+]""")
"""What tells a search engine more than words: `site:`, a quote, a minus."""
_SIGN: Final = re.compile(r"[^\w\s.,?!'\u2019/&-]|_")
"""A picture, an arrow, a sign of maths: there are thousands, so one can stand for a number."""
_NO_WORD: Final = re.compile(r"[^\w\s]")
_MARKS: Final = 4
"""How many plain marks of a sentence a search may hold."""
_WORD: Final = re.compile(r"[^\W_]+")
_DATES: Final = 2
"""How many dates a search may hold and still be nobody else's."""
_EVERY_DAY: Final = frozenset(
    """
    a an and are at be by do does for from how in is it near of on or the to what when where which who will with
    address current currently date fare forecast hours latest map news now official open opening price prices rain
    review reviews route schedule snow start sun temperature ticket tickets time times timetable today tomorrow tonight
    weather week weekend wind year
    age deep depth distance elevation height high highest kilometres km length long many meters metres much old
    feet foot miles population size tall
    above bridge building castle church city country hill island lake level mount mountain mountains museum park peak
    river sea station street summit tower town valley village
    monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september
    october november december morning afternoon evening night
    am an auf bei das dem den der des die ein eine für ist im in mit nach oder über um und von vom was wann welche
    wer wie wird wo zu zum zur
    abend adresse aktuell aktuelle anfahrt beginn bewertung bewertungen datum fahrplan geöffnet heute jahr karte karten
    mittag morgen nachrichten nacht neu öffnungszeiten offiziell preis preise regen schnee sonne temperatur uhrzeit
    vorhersage wetter wettervorhersage wind woche wochenende
    alt alter einwohner entfernung groß größe hoch höhe kilometer lang länge meter metern tief tiefe viel viele
    berg brücke burg dorf fluss gipfel höchste höchster insel kirche land meer meeresspiegel see stadt tal turm
    montag dienstag mittwoch donnerstag freitag samstag sonntag januar februar märz april mai juni juli august september
    oktober november dezember
    """.split()  # noqa: SIM905 - a list of words is read more easily so
)
"""Words that say nothing about anybody; every search may hold them."""
_MOST_WORDS: Final = 12
"""So many words a search needs at most; a long row of them could be a message of its own."""
_SHORT: Final = 2
"""A number of so few digits, typed somewhere, says little; more than so many of them could spell a longer one."""


def typed_by(crud: "SessionCrud", session: str) -> list[str]:
    """What the person typed in this talk, each message by itself: nothing they passed on, nothing hz wrote for them."""
    said = list[str]()
    events = [each for each in crud.repository.control_read(session).events if each.kind == "message.accepted"]
    for event in events[-_BACK:]:
        if not (event.key or "").startswith(_BY_A_PRESS) and own_words(event, "yes"):
            said.append(crud.read_message(session, event).text)
    return said


def tells(words: str, typed: "Callable[[], Sequence[str]]", today: date) -> bool:
    """Whether `words` hold a number, an address or a key that the person has not `typed` in this talk."""
    words = _plain(words)
    rest = _years(_dates(words, today), today)
    addresses, numbers = _ADDRESS.findall(words), [each.group() for each in _RUN.finditer(rest)]
    keys = [*_keys(words), *_LETTERS.findall(words)]
    if not (addresses or numbers or keys):
        return False
    said = [_plain(each) for each in typed()]
    whole = {each.strip(".,;:!?()<>\"'“”„").casefold() for text in said for each in text.split()}
    if any(each.strip(".,;:!?()<>\"'“”„").casefold() not in whole for each in (*addresses, *keys)):
        return True
    known = {number for text in said for number in _numbers(text)}
    short = 0
    for run in numbers:
        parts = re.findall(r"\d+", run)
        if "".join(parts) in known:
            short += len("".join(parts)) <= _SHORT
            continue
        if any(each not in known for each in parts):
            return True
        short += sum(len(each) <= _SHORT for each in parts)
    return short > _SHORT


def only_theirs(words: str, typed: "Callable[[], Sequence[str]]", today: date) -> bool:
    """Whether `words` are the person's own, near dates and words of every day: nothing a mail could have put in.

    Which page of a search a turn opens then tells its owner nothing, for nobody else chose what was searched for.
    """
    if tells(words, typed, today) or _OPERATOR.search(_plain(words)) or len(_NO_WORD.findall(_plain(words))) > _MARKS:
        return False
    if _SIGN.search(_plain(words)):
        return False
    said = _WORD.findall(_years(_dates(_plain(words), today), today).casefold())
    if len(said) > _MOST_WORDS:
        return False
    return said.count("x") <= _DATES and not not_theirs(words, typed, today)


def not_theirs(words: str, typed: "Callable[[], Sequence[str]]", today: date) -> list[str]:
    """The words among `words` that are neither the person's own nor of every day, each once, in their order."""
    known = {word for text in typed() for word in _WORD.findall(_plain(text).casefold())}
    said = dict.fromkeys(_WORD.findall(_years(_dates(_plain(words), today), today).casefold()))
    return [word for word in said if word != "x" and word not in _EVERY_DAY and word not in known]


def says_something(words: str) -> bool:
    """Whether `words` hold any that is not of every day: a search for those alone finds nothing of use."""
    return any(each not in _EVERY_DAY for each in _WORD.findall(_plain(words).casefold()))


def _plain(text: str) -> str:
    """The text with one way to write a digit, a sign and a letter."""
    made = "".join(
        str(unicodedata.digit(each)) if each.isdigit() and not each.isascii() else each
        for each in unicodedata.normalize("NFKC", text).replace("\u3002", ".")
    )
    return re.sub(r"[\u2010-\u2015\u2212]", "-", made)


def _keys(words: str) -> list[str]:
    """The words that what knows passwords and keys would leave out."""
    left = without_keys(words).split()
    lost = list[str]()
    for each in words.split():
        if each in left:
            left.remove(each)
        else:
            lost.append(each)
    return lost


def _numbers(text: str) -> Iterator[str]:
    """Every number a text holds: each group of digits, and those that stand side by side as one.

    Yields:
        Its digits alone.
    """
    for run in _RUN.finditer(text):
        parts = re.findall(r"\d+", run.group())
        for first in range(len(parts)):
            for last in range(first + 1, min(len(parts), first + 8) + 1):
                yield "".join(parts[first:last])


def _dates(words: str, today: date) -> str:
    """The words without the dates near today."""

    def near(year: str | None, month: int, day: str) -> bool:
        for each in (int(year),) if year else (today.year - 1, today.year, today.year + 1):
            try:
                if abs(date(each, month, int(day)) - today) <= _NEAR:
                    return True
            except ValueError:  # no such day
                continue
        return False

    def month(name: str) -> int:
        low = name.casefold()
        return next((n for n, begins in enumerate(_MONTHS, 1) if low.startswith(begins)), 0)

    def drop(pattern: "re.Pattern[str]", read: "Callable[[re.Match[str]], tuple[str | None, int, str]]") -> None:
        nonlocal words
        words = pattern.sub(lambda found: " x " if (at := read(found))[1] and near(*at) else found.group(), words)

    drop(_ISO, lambda found: (found[1], int(found[2]), found[3]))
    drop(_DOTS, lambda found: (found[3], int(found[2]), found[1]))
    drop(_DAY_FIRST, lambda found: (found[3], month(found[2]), found[1]))
    drop(_MONTH_FIRST, lambda found: (found[3], month(found[1]), found[2]))
    return words


def _years(words: str, today: date) -> str:
    """The words without last year, this one and the next, where each stands alone."""
    near = {str(today.year + each) for each in (-1, 0, 1)}
    return _RUN.sub(lambda found: " x " if found.group() in near else found.group(), words)
