"""In which language hz speaks of a Heinzel in its chat: the one its person wrote last (ADR 0198).

hz's own line stands right above an answer, so an English one in a German talk sounds like another speaker. hz knows two
languages, told apart by their small words. A message without any, such as “Rasieren!”, tells none for sure: there the
language of the AI's own answer counts (`_answered_in`), then the words of a wish or a look (`_look_language`), then the
messages before it, and English when none does. The language goes with the Heinzel's name, a text like before for older
code in memory.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._connected_heard",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._look_language",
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
from heinzel.modules.heinzel._look_language import language_of_look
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
        r"höchstens|mach|lieber|doch|statt|mehr|weniger|wieder|abends|morgens|mittags|uhr|(?<=\w )tag|du|"
        r"kannst|soll|sollst|pausiere|pausieren)\b"
    ),
}
"""The small words of the languages hz's own words are tried in."""
_IN_BOTH: Final = frozenset({"look", "show", "do", "on"})
"""Those of the English ones that a German wish may hold: “Ändere deinen Look” and “die Show”."""
_WISHED: Final = {
    "English": re.compile(
        r"\b(?:i|you|your|yours|yourself|hello|hi|yes|thanks|put|take|wear|get|give|make|dye|"
        r"shave|remove|off|a|an|no|in|new|call|name|"
        r"hats?|cap|shirt|trousers|boots?|beard|hair|scarf|glasses|sunglasses|umbrella|feather|braids|curls|"
        r"red|green|blue|yellow|purple|pink|brown|black|white|grey|gray|dark|light|old|young|short|long)\b"
    ),
    "German": re.compile(
        r"\b(?:dich|dir|dein|deine|deinen|zieh|setz|färb|rasier|rasiere|nimm|trag|trage|leg|weg|ab|ohne|kein|keine|"
        r"keinen|neue|neuen|nenn|heiß|hut|mütze|zylinder|hemd|hose|stiefel|schuhe|bart|haar|haare|haaren|locken|"
        r"zöpfe|schal|brille|sonnenbrille|regenschirm|feder|kleidung|farbe|muster|punkte|streifen|"
        r"(?:rot|grün|blau|gelb|braun|schwarz|weiß|grau|dunkel|hell|bunt|kurz|jung)(?:e[mnrs]?)?|dunkl\w+|"
        r"(?:hell|dunkel)(?:rot|grün|blau|gelb|braun|grau)\w*|(?:lang|alt)e[mnrs]?)\b|\b\w*[äöüß]\w*"
    ),
}
"""More of them for a short wish such as “Rasier dich.” or “Hut ab!”, which has none of the small words."""
NAMELESS: Final = "This Heinzel"
"""What hz calls one whose name can't be read, or may not be heard in its chat."""
NAMELESS_IN_GERMAN: Final = "Dieser Heinzel"
_BACK: Final = 40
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
    "{who} thinks {hard} now.": "{who} denkt ab jetzt {hard} nach.",
    "How hard {who} thinks is up to this app again.": "Wie gründlich {who} nachdenkt, wählt wieder diese App.",
    "{who} goes by the skill {skill} now.": "{who} geht jetzt nach dem Skill {skill} vor.",
    "{who} no longer goes by the skill {skill}.": "{who} geht nicht mehr nach dem Skill {skill} vor.",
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
    "How hard {who} thinks from now on: {effort}.": "So gründlich denkt {who} ab jetzt nach: {effort}.",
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
}
"""hz's lines in German, by the English ones. A Heinzel is never he or she, so no line needs to know."""
_TIMES: Final = {
    "every day": "jeden Tag",
    "every hour": "jede Stunde",
    "day and night": "Tag und Nacht",
    "on the hour": "zur vollen Stunde",
    "only when asked": "nur auf deinen Wunsch",
    "no limit": "kein Limit",
    "today": "heute",
    "tomorrow": "morgen",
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
_A_DAY: Final = re.compile(r"\b(\d{1,2}) (?=[A-Z])")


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
    found = {name: words.findall(text.lower()) for name, words in SMALL.items()}
    if len(found["English"]) == 1 and found["English"][0] in _IN_BOTH and not found["German"]:
        return ""  # “Neuer Look”: one such word alone may stand in either
    return _most({name: len(words) for name, words in found.items()})


def _most(found: dict[str, int]) -> str:
    first, second = sorted(found, key=lambda name: found[name], reverse=True)
    return first if found[first] > found[second] else ""


def _wished_in(text: str) -> str:
    """The language of what a person wrote to a Heinzel, also of a wish of two words."""
    return named(text) or _guessed(text)


def _guessed(text: str) -> str:
    """The same by words that may also be a name, or stand in both languages."""
    text = text.lower()
    return _most({name: len(words.findall(text)) for name, words in _WISHED.items()}) or language_of_look(text)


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
    # Once the answer is there, it counts before a guess: "Rosa" may be a name, and "Rasieren!" is in no list.
    name, language = NAMELESS, named(message) or getattr(message, "answered_in", "") or _guessed(message)
    with contextlib.suppress(HeinzelError, OSError, ValidationError):
        name = profile_of(crud, session).name if by_name else NAMELESS
        # A Heinzel its person made in another chat is described in their language, before they said a word here.
        texts = chain(islice(_wrote(crud, session), _BACK), [JobJournal(crud).standing(session).role])
        language = language or next((found for text in texts if (found := _wished_in(text))), "")
    return Called(NAMELESS_IN_GERMAN if name == NAMELESS and language == "German" else name, language)


def spoken_as(name: str, message: str) -> Called:
    """`name` as a line was made with, once the answer to `message` is there. Nothing is read: what counts is said."""
    language = named(message) or getattr(message, "answered_in", "") or language_of(name)
    nameless = NAMELESS_IN_GERMAN if language == "German" else NAMELESS
    return Called(nameless if name in {NAMELESS, NAMELESS_IN_GERMAN} else name, language)


def language_of(name: str) -> str:
    """In which language hz speaks of the Heinzel called `name`: English when nobody said."""
    return name.language if isinstance(name, Called) else ""


def say(language: str, line: str, **parts: str) -> str:
    """Hz's English `line` with its `parts`, in `language` where hz knows it."""
    return (_GERMAN[line] if language == "German" else line).format(**parts)


def times(language: str, words: str) -> str:
    """Times or another of hz's few words, such as “every day at 08:00”, in `language`. Nobody's own words go in."""
    if language != "German":
        return words
    return _A_TIME.sub(lambda found: _TIMES[found[0]], _A_DAY.sub(r"\1. ", words))


def quotation(language: str, words: str) -> str:
    """`words` between the marks of `language`."""
    return f"„{words}“" if language == "German" else f"“{words}”"
