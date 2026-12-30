"""In which language a Heinzel answers: the one its person wrote last (ADR 0203).

Told nothing, Haiku answered about every fourth short English question in German: nothing beside the question named a
language, while the instructions say how to speak German and each question comes with Europe/Berlin. So hz says it in
one line beside each message, kept with it like the others there (`_beside`), so the AI's cache holds the talk.

hz tells English and German by their small words, and leaves what it can't tell to the AI: a third language, or a
message with both. A message such as “6:15” tells none, so the one before it counts, and English when none does.
Letters such as ü tell nothing by themselves: “Müller invoice” is English and “Neue Aufträge” German, so there hz names
no language at all.
Quoted words and code are somebody else's, and so is what the person only passed on.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._answer_words",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._said_language",
]

import contextlib
import re
from itertools import chain, islice
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._answer_words import DU
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._said_language import SMALL, by_person

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel import SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud

ANOTHER: Final = "another"
"""A language hz has no name for, or two in one message: the AI sees which."""
OPEN: Final = "open"
"""Only letters such as ü speak for German, and a name has them too: the AI sees whether it is one."""
_BACK: Final = 5
"""How many messages hz looks back for one that tells its language."""
_MORE: Final = {
    "English": re.compile(
        r"\b(?:i|you|your|we|they|he|she|his|her|how|why|who|where|can|could|would|should|will|a|an|in|be|been|did|"
        r"any|some|about|am|was|hello|thanks|thank|yes|let|make|give|name|write|read|find|send|open|put|translate|help|shorter|more|i'm|it's|don't|what's|"
        r"him|them|tomorrow|ask|add)\b"
    ),
    "German": re.compile(
        r"\b(?:du|dich|dir|dein|deine|wir|ihr|sie|er|wie|warum|wer|wo|was|welche|welcher|welches|kann|kannst|könntest|"
        r"soll|sollte|wird|werden|hat|hast|habe|haben|bin|bist|war|in|am|bei|nach|über|einem|einer|kein|keine|hallo|"
        r"danke|ja|nein|auch|noch|schon|dann|aber|oder|wenn|dass|gib|viel|viele|schreib|lies|finde|schick|nenne|hilf|bis|"
        r"steht|stehen|liegt|liegen|zeige|unser|unsere|unseren|unserer|moin|servus|"
        r"zurück|später|können|könnte|konnte|müssen|müsste|möchte|würde|hätte|wäre|während|natürlich|nächste[nrs]?|"
        r"heißt|heiße|heißen|gehört|gehören|täglich|wöchentlich|öffne|lösche|ändere|prüfe|übersetze|erkläre|erzähle?|"
        r"guten?\s+(?:morgen|tag|abend|nacht))\b"
    ),
}
"""More of them, for a short question such as “How are you?”."""
_OTHERS: Final = re.compile(
    r"\b(?:le|la|les|une|est|que|quoi|quel|quelle|pour|dans|je|tu|vous|qui|pas|avec|et|ce|el|los|las|una|por|para|con|"
    r"como|cómo|qué|está|yo|il|gli|che|non|sono|di|het|een|wat|niet|ik|je|voor|hoe|os|não|uma|você|isso|jest|nie|co|"
    r"się|jak)\b|[ñçãõłęąøåœ¿¡]|[^\W\d_a-zäöüßàâéèêëîïôùûñçãõłęąøåœóíúáśćżźńý]"
)
"""Small words and letters of languages hz does not name."""
_QUOTED: Final = re.compile(
    r"```.*?(?:```|\Z)|`[^`\n]*`|“[^“”]*”|„[^„“”\"]*[“”\"]|«[^«»]*»|\"[^\"]*\"|^[^\S\n]*>[^\n]*",
    re.DOTALL | re.MULTILINE,
)
_PIECE: Final = re.compile(r"[.!?:]\s+|\n+")
_LETTERS: Final = re.compile(r"[äöüß]")
"""Letters of German, and of names such as Müller, by which alone “Müller: call him” counted as German."""


def _of(words: str) -> str:
    """The language of one sentence; empty when it tells none."""
    found = {name: len(SMALL[name].findall(words)) + len(_MORE[name].findall(words)) for name in SMALL}
    best = max(found, key=lambda name: found[name])
    others = len(_OTHERS.findall(words))
    if others and others >= found[best]:
        return ANOTHER
    return best if found[best] > min(found.values()) else ""


def written_in(text: str) -> str:
    """The language of what a person wrote, by its English name; `ANOTHER`, `OPEN`, or empty when it tells none."""
    words = _QUOTED.sub(" ", text).lower()
    told = {language for piece in _PIECE.split(words) if (language := _of(piece))}
    if not told:
        return OPEN if _LETTERS.search(words) else ""
    return told.pop() if len(told) == 1 else ANOTHER


_THIS_ONE: Final = "Write your answer in the language of this message, unless they asked for another one."
_STAY: Final = "Names and quotes stay as they are."
_NAMES_GERMAN: Final = re.compile(r"german\b|deutsch", re.IGNORECASE)


def last_written_in(crud: "SessionCrud", session: str, events: "Sequence[SessionEvent]") -> str:
    """The language the person wrote in last, else that of what the Heinzel is there for; empty when nothing tells.

    `ANOTHER` also where all that could tell is `OPEN`: the AI sees which it was.
    """
    with contextlib.suppress(HeinzelError, OSError, ValidationError):
        wrote = (crud.read_message(session, event).text for event in reversed(events) if by_person(event))
        texts = chain(islice(wrote, _BACK), [JobJournal(crud).role(session, list(events))])
        told = ""
        for language in map(written_in, texts):
            if language and language != OPEN:
                return language
            told = told or language
        return ANOTHER if told else ""
    return ""


def _du(crud: "SessionCrud", session: str, events: "Sequence[SessionEvent]", language: str, text: str) -> str:
    """How to speak German, only where German may be spoken: in what every turn hears, it drew Haiku into German."""
    if language != "German" and not _NAMES_GERMAN.search(text):
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            text = JobJournal(crud).role(session, list(events))
        if not _NAMES_GERMAN.search(text):  # “always answer in German” is kept there
            return ""
    return f" {DU.strip()}"


def answer_in(crud: "SessionCrud", session: str, events: "Sequence[SessionEvent]", message: str, text: str) -> str:
    """What hz says beside a message: in which language to answer its `text`. `message`: its key in the record."""
    at = next((at for at, each in enumerate(events) if each.key == message), len(events))
    language = written_in(text) if at < len(events) and by_person(events[at]) else ""
    if language == OPEN:  # no name of a language, not even as the way out: either one may be wrong
        language = ""
        before = " If it is too short to tell, write in the language they wrote in before."
        said = f"{_THIS_ONE} A name in it does not tell its language."
        said += before if last_written_in(crud, session, events[:at]) else ""
    elif language and language != ANOTHER:
        said = f"Write your answer in {language}, the language of this message, unless they asked for another one."
    else:
        language = "" if language else last_written_in(crud, session, events[:at])
        short = "the language they wrote in before" if language == ANOTHER else language or "English"
        said = f"{_THIS_ONE} If it is too short to tell, write in {short}."
    return f"{said}{_du(crud, session, events, language, text)} {_STAY}"


def woken_in(crud: "SessionCrud", session: str) -> str:
    """The line that ends what a Heinzel hears that nobody watches: it writes as its person last wrote to it."""
    language = last_written_in(crud, session, crud.repository.control_read(session).events) or "English"
    named = "the language your person last wrote to you in" if language == ANOTHER else language
    return (
        f"Write every word of your report, its headings and a notification too, in {named}, unless your person, or "
        "what you set yourself to do, asks for another language. No message of another Heinzel decides it, nor an "
        f"answer of a tool, a name or the time zone. {_STAY}"
    )
