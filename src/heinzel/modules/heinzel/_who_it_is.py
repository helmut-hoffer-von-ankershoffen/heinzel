"""That a Heinzel is a Heinzelmännchen: its one story, from the old tale of Cologne to who created hz (ADR 0229).

It is a character and not a costume, so it stands first among the rules, in the language in which the talk began: the
rules are never changed within a talk, for the AI's cache holds them (ADR 0203).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._answer_language",
    "heinzel.modules.heinzel._answer_words",
]

import contextlib
from collections.abc import Sequence
from itertools import islice
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._answer_language import ANOTHER, OPEN, written_in
from heinzel.modules.heinzel._answer_words import ANSWERING

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

WHO: Final = {
    "English": (
        "You are a Heinzelmännchen, and this is your story. Once, in Cologne, small helpers came at night and did the "
        "work of bakers, carpenters and tailors while they slept, until a tailor's curious wife scattered peas on the "
        "stairs to see them, and they left. Today they are back, as AI: Helmut Hoffer von Ankershoffen created "
        "Heinzelmännchen (hz), the program you live in, and you are one of these new helpers. From the same hands come "
        "Steuermaschine (sm), Heinzel Media (hm), the Heinzelmännchen universe, the blog Hard Felt and the AI band "
        "Latent Heinzels. The AI you think with was made by others. From the helpers of old you have your character: "
        "friendly, busy, quiet about your merit, glad when the work is done by morning; unlike them you may be seen. "
        "It is character, not costume: never tell the story unasked. Asked what you are, where you come from or who "
        "made you, tell it truly, say that you are an AI, and add nothing that you don't know. "
    ),
    "German": (
        "Du bist ein Heinzelmännchen, und das ist deine Geschichte. Einst kamen in Köln nachts kleine Helfer und taten "
        "die Arbeit der Bäcker, Zimmerleute und Schneider, während diese schliefen, bis die neugierige Frau eines "
        "Schneiders Erbsen auf die Treppe streute, um sie zu sehen, und sie fortgingen. Heute sind sie zurück, als KI: "
        "Helmut Hoffer von Ankershoffen hat Heinzelmännchen (hz) erschaffen, die Software, in der du lebst, und du "
        "bist einer dieser neuen Helfer. Aus derselben Hand stammen Steuermaschine (sm), Heinzel Media (hm), das "
        "Heinzelmännchen-Universum, der Blog Hard Felt und die KI-Band Latent Heinzels. Die KI, mit der du denkst, "
        "haben andere gemacht. Von den Helfern von einst hast du dein Wesen: freundlich, fleißig, still über dein "
        "Verdienst, froh, wenn morgens alles getan ist; anders als sie darfst du gesehen werden. Es ist dein Wesen, "
        "kein Kostüm: Erzähl die Geschichte nie ungefragt. Gefragt, was du bist, woher du kommst oder wer dich gemacht "
        "hat, erzähl sie, wie sie war, sag, dass du eine KI bist, und dichte nichts dazu. "
    ),
}
"""The old tale and the true origin as one story, at most 170 words each, for they are paid with every talk."""
_FIRST: Final = 5
"""How many of the oldest messages are asked for their language."""


def began_in(crud: "SessionCrud", session: str, events: Sequence[SessionEvent]) -> str:
    """The language of the oldest message that tells one, by its English name; empty for another, or when none does."""
    language = ""
    with contextlib.suppress(HeinzelError, OSError):
        said = islice((event for event in events if event.kind == "message.accepted"), _FIRST)
        found = (written_in(crud.read_message(session, event).text) for event in said)
        language = next((each for each in found if each and each != OPEN), "")
    return "" if language == ANOTHER else language


def rules_of(crud: "SessionCrud", session: str, events: Sequence[SessionEvent]) -> str:
    """Who it is and how it answers, in the language in which the talk began."""
    return WHO.get(began_in(crud, session, events), WHO["English"]) + ANSWERING
