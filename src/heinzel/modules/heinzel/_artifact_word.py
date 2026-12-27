"""Whether the person's own message asks for what a page may do from now on (ADR 0238).

A plugin's answer marks a chat as holding somebody else's words, and the mark stays. So a wish for the page Today, for a
call every hour or for a notice counts at once only where hz finds it in the message the person has just typed, by the
fixed words below and without the AI. Anything else waits for their press. What stands in quotes, in code or in a clause
that says no, or that only asks something, is no wish.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._asked_for",
]

import re
from collections.abc import Iterator
from typing import Final, Literal, cast

from heinzel.modules.heinzel._asked_for import split, wished

_QUOTED: Final = re.compile(  # the quotes of every language
    r"```.*?(?:```|\Z)|`[^`]*`|^\s*>.*?$|[“„«\u2039].*?(?:[”“»\u203a]|\Z)|\"[^\"]*(?:\"|\Z)", re.DOTALL | re.MULTILINE
)
_TODAY: Final = re.compile(
    r"\b(?:(?:on|onto|to|in)\s+(?:the\s+|my\s+)?(?:page\s+)?[“\"]?today\b(?!'s)"
    r"|(?:auf|zu|in)\s+(?:die\s+|der\s+|den\s+|meine\s+)?(?:seite\s+)?[“\"]?heute\b"
    r"|start\s?(?:page|seite|screen)|home\s?(?:page|screen)?|about(?:[\s-]*(?:page|screen|seite))"
    r"|(?:today|heute)[\s-]+(?:page|screen|seite))\b",
    re.IGNORECASE,
)
_BAR: Final = re.compile(
    r"\b(?:(?:top|menu|title)\s?bar|(?:top\s+|main\s+)?menu|(?:ober\w*\s+|menü|kopf|titel)leiste|leiste|menü)\b",
    re.IGNORECASE,
)
_CHANGES: Final = re.compile(
    r"\b(?:make|change|add|put|turn|show|remove|give|set|colou?r|paint|draw|use|replace|rename|call|count|reset|enlarge"
    r"|mach\w*|änder\w*|füg\w*|setz\w*|zeig\w*|nimm|nehm\w*|gib|färb\w*|mal\w*|benenn\w*|nenn\w*|stell\w*|leg\w*"
    r"|ersetz\w*|tausch\w*|zähl\w*|bau\w*|want|need|like|will|möchte|hätte|brauch\w*"
    r"|red|green|blue|yellow|orange|rot\w*|grün\w*|blau\w*|gelb\w*|bigger|smaller|larger|größer\w*|kleiner\w*)\b",
    re.IGNORECASE,
)
_KEEPS: Final = re.compile(
    r"\b(?:(?:keep|keeps|hold)\b.{0,60}?\b(?:up[\s-]+to[\s-]+date|current|fresh|updated)"
    r"|(?:halt\w*|bleib\w*)\b.{0,60}?\b(?:aktuell|auf\s+dem\s+(?:laufenden|neue\w*\s+stand))"
    r"|aktuell\s+(?:halten|bleiben))\b",
    re.IGNORECASE | re.DOTALL,
)
_DEED: Final = re.compile(
    r"\b(?:keep|hold|update|refresh|reload|renew|check|look|read|fetch|halt|aktualisier|erneuer|lad|schau|prüf|sieh|lies"
    r"|hol)\w*\b",
    re.IGNORECASE,
)
_NOT_MINE: Final = re.compile(
    r"\b(?:that|which|who)\s+(?:comes?|goes|go|is|are|arrives?|runs?|happens?|gets?)\b.*|(?<=\w)\s+(?:when|wann)\b.*"
    r"|,\s*(?:der|die|das)\s.*",
    re.IGNORECASE | re.DOTALL,
)
"""“The mail that comes every morning”, “when the bus goes every hour”: how often something else happens."""
_AGAIN: Final = re.compile(
    r"\b(?:(?:hourly|daily|weekly)(?=\W*(?:$|[,.;:!?)]|(?:and|or|please|from|by|on|in|with|so|at|for)\b))|regularly"
    r"|by\s+itself|itself|automatically|every\s+(?:\w+\s+)?(?:minutes?|hours?|days?|morning|evening|night|week)"
    r"|each\s+(?:hour|day|morning|evening|week)|stündlich|täglich|wöchentlich|regelmäßig|laufend|automatisch|von\s+selbst"
    r"|jede[nrs]?\s+(?:\w+\s+)?(?:minuten?|stunden?|tage?|morgen|abend|woche)|alle\s+\w+\s+(?:minuten|stunden|tage))\b",
    re.IGNORECASE,
)
_TELL: Final = re.compile(
    r"\b(?:tell|notify|notified|notification|notice|inform|ping|message|let\s+me\s+know"
    r"|sag\w*|meld\w*|benachrichtig\w*|informier\w*|bescheid|hinweis)\b",
    re.IGNORECASE,
)
_ALERT: Final = re.compile(r"\b(?:alert(?!ed|s)\w*|alarmier\w*|alarm|wake|weck\w*)\b", re.IGNORECASE)
_FOR_ME: Final = re.compile(
    r"\b(?:me|mich|mir|i\s+(?:want|need)|i\s?(?:'d|\u2019d|\s+would)\s+like|ich\s+(?:will|möchte|hätte|brauche))\b",
    re.IGNORECASE,
)
_WHEN: Final = re.compile(r"\bwhen\b", re.IGNORECASE)
"""“Can you alert me when it is at 0?” asks for no time."""
_OTHERS: Final = re.compile(
    r"(?<!\bi )\b(?:says|said|tells|told|writes|wrote|asks|asked|thinks|wants|sagt|sagte|schreibt|schrieb|meint|meinte"
    r"|fragt|fragte|bittet|bat|soll\s+ich|should\s+i)\b",
    re.IGNORECASE,
)
"""“He wrote: alert me at 7”: somebody else's wish, told by the person."""
Way = Literal["below", "above", "equals"]
_WAYS: Final[tuple[tuple[Way, re.Pattern[str]], ...]] = (
    ("below", re.compile(r"\b(?:below|under|less|fewer|lower|unter\w*|weniger|kleiner|niedriger)\b", re.IGNORECASE)),
    ("above", re.compile(r"\b(?:above|over|more|greater|higher|exceeds?|über\w*|mehr|größer|höher)\b", re.IGNORECASE)),
    ("equals", re.compile(r"\b(?:exactly|equals?|genau|gleich)\b", re.IGNORECASE)),
)
"""How a limit is named; “at 90,000” leaves open from which side."""
_NUMBER: Final = re.compile(r"(?<![\w.,:])-?\d+(?:[.,]\d+)?(?![\w:]|[.,]\d)")
_WORDS: Final = (
    ("zero", "no", "none", "null", "kein", "keine", "keiner", "keinen", "keins"),
    ("one", "ein", "eins", "eine", "einen", "einem", "einer"),
    ("two", "zwei"),
    ("three", "drei"),
    ("four", "vier"),
    ("five", "fünf"),
    ("six", "sechs"),
    ("seven", "sieben"),
    ("eight", "acht"),
    ("nine", "neun"),
    ("ten", "zehn"),
    ("eleven", "elf"),
    ("twelve", "zwölf"),
)
_NAMED: Final = {word: float(number) for number, words in enumerate(_WORDS) for word in words}
_NOTHING: Final = frozenset(_WORDS[0][1:3] + _WORDS[0][4:])
"""“when there are no more”: a word that means 0 and also says no to something; only the digits or “zero” are plain."""


def _clauses(message: str) -> Iterator[str]:
    """The pieces of the message that can be a wish, without what somebody else may have written."""
    return (piece for piece in split(_QUOTED.sub(" ", message)) if wished(piece))


_PLACES: Final = {"today": _TODAY, "top": _BAR}


def names_place(message: str, place: Literal["today", "top"]) -> bool:
    """Whether the person asks for it to stand there; “how many today?” names no place."""
    return any(_PLACES[place].search(each) for each in _clauses(message))


def said_themselves(text: str, message: str) -> bool:
    """Whether this text stands whole and as it is in what the person typed, outside quotes and code."""
    wanted, typed = " ".join(text.split()), " ".join(_QUOTED.sub(" ", message).split())
    return bool(wanted) and re.search(rf"(?<![\w/.-]){re.escape(wanted)}(?![\w/-]|\.\w)", typed) is not None


_ADDRESS: Final = re.compile(r"(?<!\S)https://[^\s<>\"'()\[\]{}|\\^`]+(?=\s|$)")


def typed_addresses(message: str) -> list[str]:
    """The addresses that stand whole between spaces in what the person typed; nothing of a quote or of code."""
    return [each.rstrip(".,;:!?") for each in _ADDRESS.findall(_QUOTED.sub(" ", message))][:8]


def repeats(message: str) -> bool:
    """Whether the person asks for something to be kept up to date, or to be looked at again and again."""
    return any(
        _KEEPS.search(each) or (_DEED.search(each) and _AGAIN.search(_NOT_MINE.sub("", each)))
        for each in _clauses(message)
        if not _OTHERS.search(each)
    )


_SPAN: Final = re.compile(
    r"\b(?:in|within|per|every|innerhalb|binnen|pro|alle)\s+(?:the\s+last\s+|den\s+letzten\s+|von\s+)?\w+\s+"
    r"(?:minutes?|hours?|days?|weeks?|minuten?|stunden?|tage?n?|wochen?)\b",
    re.IGNORECASE,
)
"""“In einer Stunde”, “in 24 hours”: over which time is counted, and no number to hear of."""


def _numbers(clause: str) -> Iterator[tuple[float, int]]:
    """Each number that stands in it, and where.

    Yields:
        The number and its place in the clause.
    """
    clause = _SPAN.sub(lambda found: " " * len(found[0]), clause)
    for found in _NUMBER.finditer(clause):
        yield float(found[0].replace(",", ".")), found.start()
    for found in re.finditer(r"\w+", clause):
        if (word := found[0].casefold()) in _NAMED and word not in _NOTHING:
            yield _NAMED[word], found.start()


def _way(clause: str, at: int) -> Way | None:
    """How the limit is named: by the last such word before it."""
    said: list[tuple[int, Way]] = [
        (found.start(), way) for way, form in _WAYS for found in form.finditer(clause, 0, at)
    ]
    return max(said)[1] if said else None


def limits(message: str, do: Literal["notice", "alert"]) -> dict[float, Way | None]:
    """The numbers the person wants to hear of in this way, each with its direction where they named one.

    The word for it stands in the same piece, they ask for themselves, and nobody else said it.
    """
    form, found = _ALERT if do == "alert" else _TELL, dict[float, Way | None]()
    for each in split(_QUOTED.sub(" ", message)):
        if not (form.search(each) and _FOR_ME.search(each)) or _OTHERS.search(each) or not wished(_WHEN.sub(" ", each)):
            continue
        found |= {number: _way(each, at) for number, at in _numbers(each)}
    return found


Span = Literal["hour", "day", "week", "month"]
_UNIT: Final = r"(?:(?P<hour>hour|hr|stunde|std)|(?P<day>day|tag)|(?P<week>week|woche)|(?P<month>month|monat))\b"
_PER: Final = re.compile(
    r"(?<!\bonce )(?<!\btwice )(?<!\btimes )(?<!\bhalf )(?<!\beinmal )(?<!\bzweimal )(?<!\bmal )(?<!\bhalben )"
    r"(?:\b(?:in|within|during|per|for|by|an?|innerhalb|binnen|während|pro|je|am|im|last|past|previous|letzte[nrs]?"
    r"|vergangene[nrs]?)\s+(?:(?:the|an?|one|any|last|past|previous|full|whole|single|einer?|einem|der|letzte[nrs]?"
    r"|vergangene[nrs]?|volle[nrs]?|ganze[nrs]?|jeder)\s+)*|/\s*)" + _UNIT,
    re.IGNORECASE,
)
_OF_EACH: Final = re.compile(
    r"\b(?:(?P<hour>hourly|stündliche\w*)|(?P<day>daily|tägliche\w*)|(?P<week>weekly|wöchentliche\w*)"
    r"|(?P<month>monthly|monatliche\w*))"
    r"(?=\s+(?!(?:when|if|whenever|once|as|and|or|at|by|on|from|in|to|please|wenn|falls|sobald|und|oder|um|auf)\b)\w)",
    re.IGNORECASE,
)
"""“Hourly PRs are below 2”; not “tell me hourly when”, which is how often."""
_MANY: Final = re.compile(
    r"\b(?:\d+|two|three|four|six|twelve|zwei|drei|vier|sechs|zwölf|few|paar|per|pro)\s+"
    r"(?:minutes?|hours|days|weeks|months|minuten?|stunden|tagen?|wochen|monaten?)\b",
    re.IGNORECASE,
)
_JOINS: Final = re.compile(r",|\b(?:and|und|then|dann)\b", re.IGNORECASE)


def _times(words: str, *forms: re.Pattern[str]) -> set[str]:
    return {found.lastgroup or "unclear" for form in forms for found in form.finditer(words)}


def _beside(piece: str, at: int) -> set[str]:
    """The times named with the number at this place: in the half that asks to be told of it."""
    begins = max((found.start() for form in (_TELL, _ALERT) for found in form.finditer(piece, 0, at)), default=0)
    half = piece[begins:]
    said = _times(half, _PER, _OF_EACH, _MANY)
    if len(said) > 1 and (joins := _JOINS.search(half, at - begins)):
        said = _times(half[: joins.start()], _PER, _OF_EACH, _MANY) or said
    return said


def counted_by(message: str, limit: float, *, beside: bool = False) -> Span | Literal["unclear"] | None:
    """Over which time the person counts: “below 2 in an hour”; None when they name none.

    What stands with the number counts, then the rest of the message, but not with `beside`. “unclear”: they name more
    than one time, or one that hz can't compare, such as three hours.
    """
    plain = _QUOTED.sub(" ", message)
    said = {
        time for each in split(plain) for number, at in _numbers(each) if number == limit for time in _beside(each, at)
    }
    said = said or (set() if beside else _times(plain, _PER))
    if len(said) > 1:
        return "unclear"
    return cast("Span | Literal['unclear'] | None", next(iter(said), None))


__all__ = [
    "Span",
    "counted_by",
    "limits",
    "names_place",
    "repeats",
    "said_themselves",
    "typed_addresses",
]
