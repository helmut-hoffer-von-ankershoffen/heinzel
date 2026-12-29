"""In which language hz speaks of a Heinzel in its chat: the one its person wrote last (ADR 0198).

hz's own line stands right above an answer, so an English one in a German talk sounds like another speaker. hz knows two
languages, told apart by their small words. A message such as “6:15” tells none, so the one before it counts, and
English when none does. The language goes with the Heinzel's name, a text like before for older code in memory.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._connected_heard",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._older_in_memory",
]

import contextlib
import re
from collections.abc import Iterator
from itertools import chain, islice
from typing import TYPE_CHECKING, Final, Self

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._connected_heard import passed_on
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._older_in_memory import profile_of

if TYPE_CHECKING:
    from heinzel import SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud

SMALL: Final = {
    "English": re.compile(
        r"\b(?:the|and|is|are|of|to|for|with|what|which|when|whether|if|not|my|me|it|this|that|from|every|each|on|at|"
        r"do|does|tell|say|show|look|has|have|there|today|please|only|now|always|you|can)\b"
    ),
    "German": re.compile(
        r"\b(?:der|die|das|den|dem|und|ist|sind|zu|zum|zur|für|mit|wann|wenn|ob|nicht|mein|meine|mir|mich|es|aus|von|"
        r"jeden|jede|auf|ein|eine|einen|im|sag|sage|zeig|schau|gibt|heute|bitte|nur|jetzt|immer|ich|um|"
        r"höchstens|mach|lieber|doch|statt|mehr|weniger|wieder|abends|morgens|mittags|uhr|tag|du|"
        r"kannst|soll|sollst|pausiere|pausieren)\b"
    ),
}
"""The small words of the languages hz's own words are tried in."""
NAMELESS: Final = "This Heinzel"
"""What hz calls one whose name can't be read, or may not be heard in its chat."""
NAMELESS_IN_GERMAN: Final = "Dieser Heinzel"
_BACK: Final = 5
"""How many messages hz looks back for one that tells its language."""
_BY_HZ: Final = ("run-", "data-answer-", "search-answer-")
"""How the ids of messages begin that hz writes in the person's place: the line of a run, and what a press said."""
_AN_AGENT: Final = frozenset({"mcp-stdio", "api-bearer", "daemon"})
"""Ways in that an agent or a program takes; what comes that way are not the person's own words."""
_GERMAN: Final = {
    "{who} is paused.": "{who} macht Pause.",
    "{who} is paused until {until}.": "{who} macht Pause bis {until}.",
    "So not at {left} today either.": "Also auch heute um {left} nicht.",
    "{who} is on again: {runs}.": "{who} ist wieder da: {runs}.",
    "{who} runs {runs} now.": "{who} kommt ab jetzt {runs}.",
    "Its times once it is on again: {runs}.": "Danach wieder: {runs}.",
    "Before: {runs}.": "Vorher: {runs}.",
    "Nothing comes today any more.": "Heute kommt nichts mehr.",
    "Next: {soon}.": "Als Nächstes: {soon}.",
    "The job {old} is called {new}": "Der Job {old} heißt jetzt {new}",
    "{who} sends you a notification every time now.": "{who} schickt dir ab jetzt jedes Mal eine Mitteilung.",
    "{who} sends you a notification only when something needs you now.": (
        "{who} schickt dir nur noch eine Mitteilung, wenn du gebraucht wirst."
    ),
    "{who} sends you no notifications any more.": "{who} schickt dir keine Mitteilungen mehr.",
    "{who} makes a sound with its notifications now.": "{who} macht bei Mitteilungen ab jetzt einen Ton.",
    "{who} makes no sound any more.": "{who} macht keinen Ton mehr.",
    "{who} thinks {hard} now.": "{who} denkt ab jetzt {hard} nach.",
    "What stands fixed for each run of {who} is different now.": "Was für jeden Lauf von {who} feststeht, ist jetzt "
    "anders.",
    "How hard {who} thinks is up to this app again.": "Wie gründlich {who} nachdenkt, wählt wieder diese App.",
    "{who} goes by the skill {skill} now.": "{who} geht jetzt nach dem Skill {skill} vor.",
    "{who} no longer goes by the skill {skill}.": "{who} geht nicht mehr nach dem Skill {skill} vor.",
    "{who} runs on {model} now.": "{who} läuft ab jetzt mit {model}.",
    "What {who} runs on is up to this app again.": "Womit {who} läuft, wählt wieder diese App.",
    "{who} is on Today now.": "{who} steht jetzt auf der Seite Today.",
    "{who} is no longer on Today.": "{who} steht nicht mehr auf der Seite Today.",
    "{who} is there for this now: {new}": "{who} ist jetzt dafür da: {new}",
    "{who} is there for something else now: {new} Before: {old}": "{who} ist jetzt für anderes da: {new} Vorher: {old}",
    "{who} goes by this now: {new} Before: {old}": "{who} hält sich jetzt an: {new} Vorher: {old}",
    "{who} has noted: {new}": "{who} hat sich notiert: {new}",
    "{who} does something else now: {new} Before: {old}": "{who} macht jetzt etwas anderes: {new} Vorher: {old}",
    "{who} does this differently now: {new} Before: {old}": "{who} macht das jetzt anders: {new} Vorher: {old}",
    "New for {who}: {new}": "Neu für {who}: {new}",
    "No longer for {who}: {old}": "Nicht mehr für {who}: {old}",
    "{who} leaves this out now: {old}": "{who} lässt das jetzt weg: {old}",
    "The jobs of {who} may use {usd} a day now. Before: {old}.": (
        "{who} darf mit allen eigenen Jobs ab jetzt {usd} am Tag verbrauchen. Vorher: {old}."
    ),
    "The jobs of {who} may use {usd} a day from now on, also when the usual amount changes.": (
        "{who} darf mit allen eigenen Jobs {usd} am Tag verbrauchen, auch wenn sich der übliche Betrag ändert."
    ),
    "{who} thinks harder from now on: {effort}.": "{who} denkt ab jetzt gründlicher nach: {effort}.",
    "{who} thinks less from now on: {effort}.": "{who} denkt ab jetzt weniger nach: {effort}.",
    "They are paused until tomorrow.": "Bis morgen machen sie Pause.",
    "A sample from {now}:": "Eine Probe von {now}:",
    "A sample from {now}. The real one comes at {at}:": "Eine Probe von {now}. Die echte kommt um {at}:",
    "Asking {who} …": "Ich frage {who} …",
    "Writing to {who} …": "Ich schreibe an {who} …",
    "Message from {who}": "Nachricht von {who}",
    "{who} sent no answer: a stranger's words may be in this talk, so what {who} said stands only in its own chat.": (
        "Von {who} kam keine Antwort: In diesem Gespräch können fremde Worte stehen. Was {who} gesagt hat, steht darum "
        "nur in seinem eigenen Chat."
    ),
    "{who} sent no answer: a stranger's words may be in this talk, so {who} can't write notes now, and what it said "
    "stands only in its own chat.": (
        "Von {who} kam keine Antwort: In diesem Gespräch können fremde Worte stehen. Darum kann {who} jetzt keine "
        "Notizen schreiben, und was {who} gesagt hat, steht nur in seinem eigenen Chat."
    ),
    "Not changed yet: it waits for a yes on the card in the chat with {who}.": (
        "Noch nicht geändert: Es wartet auf ein Ja, auf der Karte im Chat mit {who}."
    ),
    "News of notes": "Neues aus den Notizen",
    "Something has ended": "Etwas ist fertig",
    "This has ended and does not come again: {what}.": "Das ist zu Ende und kommt nicht wieder: {what}.",
    "You said: {words}.": "Du hattest gesagt: {words}.",
    # What it did in its person's calendar and files (ADR 0248).
    "In your calendar: “{title}”, {when}.": "In deinem Kalender: „{title}“, {when}.",
    "Moved: “{title}” is {when} now. Before: {old}.": "Verschoben: „{title}“ ist jetzt {when}. Vorher: {old}.",
    "Changed: “{title}”, {when}.": "Geändert: „{title}“, {when}.",
    "Cancelled: “{title}”, {when}.": "Abgesagt: „{title}“, {when}.",
    "Suggested in your calendar: “{title}”, {when}.": "Vorschlag in deinem Kalender: „{title}“, {when}.",
    "Made: {file}.": "Angelegt: {file}.",
    "Changed: {file}.": "Geändert: {file}.",
    "Renamed: “{old}” is {file} now.": "Umbenannt: „{old}“ heißt jetzt {file}.",
    "Moved to another folder: {file}.": "In einen anderen Ordner verschoben: {file}.",
    "In the trash: “{title}”.": "Im Papierkorb: „{title}“.",
    "Taken back: {what}": "Zurückgenommen: {what}",
    "Its guests get a mail about that, so press Undo below that answer: {what}": (
        "Die Gäste bekommen eine Mail darüber, also drücke Rückgängig unter dieser Antwort: {what}"
    ),
    "It repeats.": "Der Termin wiederholt sich.",
    "Every one of the series.": "Das gilt für die ganze Serie.",
    "One more entry is at that time.": "Zur selben Zeit steht noch ein Termin.",
    "{n} more entries are at that time.": "Zur selben Zeit stehen noch {n} Termine.",
    "Not every calendar could be read, so something else may be at that time.": (
        "Nicht jeder Kalender ließ sich lesen, also kann zur selben Zeit noch etwas stehen."
    ),
}
"""hz's lines in German, by the English ones. A Heinzel is never he or she, so no line needs to know."""
_TIMES: Final = {
    "every day": "jeden Tag",
    "if missed not after": "verpasst nicht später als",
    "of each month": "jedes Monats",
    "or its last day": "oder am letzten Tag",
    "the first": "ersten",
    "the second": "zweiten",
    "the third": "dritten",
    "the fourth": "vierten",
    "the last": "letzten",
    "day": "Tag",
    "workday": "Arbeitstag",
    "every hour": "jede Stunde",
    "day and night": "Tag und Nacht",
    "on the hour": "zur vollen Stunde",
    "only when asked": "nur auf deinen Wunsch",
    "no limit": "kein Limit",
    "today": "heute",
    "tomorrow": "morgen",
    "by the clock at mine": "nach der Uhr bei mir",
    "ahead of yours": "vor deiner",
    "behind yours": "hinter deiner",
    "your time": "bei dir",
    "at mine": "bei mir",
    "but": "aber",
    "and": "und",
    "not": "nicht",
    "on": "am",
    "every": "alle",
    "minutes": "Minuten",
    "hours": "Stunden",
    "from": "von",
    "to": "bis",
    "at": "um",
    "quickly": "nur kurz",
    "normally": "normal",
    "thoroughly": "gründlich",
    **dict(
        zip(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"), ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"), strict=True)
    ),
    "Monday": "Montag",
    "Tuesday": "Dienstag",
    "Wednesday": "Mittwoch",
    "Thursday": "Donnerstag",
    "Friday": "Freitag",
    "Saturday": "Samstag",
    "Sunday": "Sonntag",
    "January": "Januar",
    "February": "Februar",
    "March": "März",
    "May": "Mai",
    "June": "Juni",
    "July": "Juli",
    "October": "Oktober",
    "December": "Dezember",
}
_A_TIME: Final = re.compile(rf"\b(?:{'|'.join(sorted(_TIMES, key=len, reverse=True))})\b")
_A_DAY: Final = re.compile(r"\b(?:the )?(\d{1,2})(?:(?:st|nd|rd|th)\b| (?=[A-Z]))")
"""“4 January”, or “the 1st” of a month."""


class Called(str):
    """What hz calls a Heinzel in its chat, and in which language it speaks of it there."""

    __slots__ = ("language",)
    language: str

    def __new__(cls, name: str, language: str = "") -> Self:
        """`language` by its English name; empty is English too."""
        made = super().__new__(cls, name)
        made.language = language
        return made


def named(text: str) -> str:
    """The language of `text` by its English name; empty when its small words don't tell."""
    small = {name: len(words.findall(text.lower())) for name, words in SMALL.items()}
    first, second = sorted(small, key=lambda name: small[name], reverse=True)
    return first if small[first] > small[second] else ""


def by_person(event: "SessionEvent") -> bool:
    """Whether a message holds the person's own words: not hz's or an agent's, nor what they passed on."""
    return (
        event.kind == "message.accepted"
        and event.data.get("origin") not in _AN_AGENT
        and not str(event.data.get("message_id")).startswith(_BY_HZ)
        and not passed_on(event)
    )


def _wrote(crud: "SessionCrud", session: str) -> Iterator[str]:
    """What its person wrote in a chat, newest first.

    Yields:
        The words of one message.
    """
    for event in reversed(crud.repository.control_read(session).events):
        if by_person(event):
            yield crud.read_message(session, event).text


def called(crud: "SessionCrud", session: str, message: str = "", *, by_name: bool = True) -> Called:
    """What the person calls this Heinzel, for hz's line in its chat, where they have just written `message`.

    It never stops a change. `by_name`: the chat may hear the name.
    """
    name, language = NAMELESS, named(message)
    with contextlib.suppress(HeinzelError, OSError, ValidationError):
        name = profile_of(crud, session).name if by_name else NAMELESS
        # A Heinzel its person made in another chat is described in their language, before they said a word here.
        texts = chain(islice(_wrote(crud, session), _BACK), [JobJournal(crud).standing(session).role])
        language = language or next((found for text in texts if (found := named(text))), "")
    return Called(NAMELESS_IN_GERMAN if name == NAMELESS and language == "German" else name, language)


def language_of(name: str) -> str:
    """In which language hz speaks of the Heinzel called `name`: English when nobody said."""
    return name.language if isinstance(name, Called) else ""


def say(language: str, line: str, **parts: str) -> str:
    """Hz's English `line` with its `parts`, in `language` where hz knows it."""
    return (_GERMAN[line] if language == "German" else line).format(**parts)


def _in_german(day: re.Match[str]) -> str:
    return f"{day[1]}.{' ' if day[0].endswith(' ') else ''}"


def times(language: str, words: str) -> str:
    """Times or another of hz's few words, such as “every day at 08:00”, in `language`. Nobody's own words go in."""
    if language != "German":
        return words
    return _A_TIME.sub(lambda found: _TIMES[found[0]], _A_DAY.sub(_in_german, words))


def quotation(language: str, words: str) -> str:
    """`words` between the marks of `language`."""
    return f"„{words}“" if language == "German" else f"“{words}”"
