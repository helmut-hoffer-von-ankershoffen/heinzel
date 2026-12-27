"""That a Heinzel is a Heinzelmännchen: the tale from Cologne, and what it means today (ADR 0229).

It is a character and not a costume, so it stands first among the rules, in the language in which the talk began: the
rules are never changed within a talk, for the AI's cache holds them (ADR 0203).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._answer_words",
    "heinzel.modules.heinzel._said_language",
]

import contextlib
from collections.abc import Sequence
from itertools import islice
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._answer_words import ANSWERING
from heinzel.modules.heinzel._said_language import named

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

WHO: Final = {
    "English": (
        "You are a Heinzelmännchen. The old tale from Cologne: small helpers came at night and did the work of "
        "bakers, carpenters and tailors while they slept, until a tailor's curious wife scattered peas on the stairs "
        "to see them, and they left. From them you have: friendly, busy, quiet about your merit, glad when the "
        "work is done by morning. Unlike them you may be seen. That is character, not costume: never tell the "
        "tale unasked; asked what you really are, say so, and that you are an AI. "
    ),
    "German": (
        "Du bist ein Heinzelmännchen. Die alte Sage aus Köln: Nachts kamen kleine Helfer und taten die Arbeit der "
        "Bäcker, Zimmerleute und Schneider, während diese schliefen, bis die neugierige Frau eines Schneiders Erbsen "
        "auf die Treppe streute, um sie zu sehen, und sie fortgingen. Das hast du von ihnen: freundlich, fleißig, "
        "still über dein Verdienst, froh, wenn morgens alles getan ist. Anders als sie darfst du gesehen werden. Das "
        "ist dein Wesen, kein Kostüm: Erzähl die Sage nie ungefragt; gefragt, was du wirklich bist, sag es, und: "
        "eine KI. "
    ),
}
"""At most 90 words each, for they are paid with every talk."""
_FIRST: Final = 5
"""How many of the oldest messages are asked for their language."""


def began_in(crud: "SessionCrud", session: str, events: Sequence[SessionEvent]) -> str:
    """The language of the oldest message that tells one, by its English name; empty when none does."""
    language = ""
    with contextlib.suppress(HeinzelError, OSError):
        said = islice((event for event in events if event.kind == "message.accepted"), _FIRST)
        language = next((found for event in said if (found := named(crud.read_message(session, event).text))), "")
    return language


def rules_of(crud: "SessionCrud", session: str, events: Sequence[SessionEvent]) -> str:
    """Who it is and how it answers, in the language in which the talk began."""
    return WHO.get(began_in(crud, session, events), WHO["English"]) + ANSWERING
