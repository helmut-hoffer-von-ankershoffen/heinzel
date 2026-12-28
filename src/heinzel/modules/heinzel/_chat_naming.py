"""The small model on this Mac gives the sections of a chat their headings, quietly and one after another (ADR 0234).

It is asked only for the talk of the person who looks, only once a section is over, and never in the thread that
answers. What it says is a guess: it is shown as plain text, starts nothing, and gives way to what the person calls a
section. Without a model nothing happens here, and a section is called by its first words.

What somebody outside wrote is left out of the question, so no heading comes from a stranger's text. A heading that
the rules made is not kept: the first words tell more.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_headings",
    "heinzel.modules.heinzel._chat_times",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._transcript",
]

import time
from contextvars import copy_context
from dataclasses import dataclass, field
from threading import Lock
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._chat_headings import keep_headings
from heinzel.modules.heinzel._chat_times import PAUSE
from heinzel.modules.heinzel._job_reader import is_the_person
from heinzel.modules.heinzel._transcript import Transcript

if TYPE_CHECKING:
    from heinzel.modules.heinzel._chat_times import ChatTimes
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.services.ai._local_mind import LocalMind

ANSWER: Final = 300
"""So many letters of an answer are looked at; what it is about stands in the question."""
FEW: Final = 5
"""The most words a heading has."""
MOST: Final = 6_000
"""The most letters of one section that are looked at."""
RESTS: Final = 300.0
"""So long nobody asks again after no model was there."""
BREATHES: Final = 60.0
"""And so long after a model that is there gave no answer: it is busy, or did not like the text."""


@dataclass(slots=True)
class _Chat:
    """What the quiet thread still has to do in one chat."""

    sections: list[tuple[int, int]]
    """From which place to which, the oldest first."""
    said: Transcript | None = None


@dataclass(slots=True)
class Naming:
    """Which chats are being named; there is one of them in a process."""

    _lock: Lock = field(default_factory=Lock)
    _busy: set[str] = field(default_factory=set[str])
    _tried: dict[str, set[int]] = field(default_factory=dict[str, set[int]])
    """Sections for which the model had no heading: it is not asked again until hz starts anew."""
    _rests_until: float = 0.0

    def begin(self, crud: "SessionCrud", mind: "LocalMind", times: "ChatTimes") -> bool:
        """Have the sections named that are over and have no heading, the newest first; whether that goes on now."""
        asks = crud.repository.authentication
        # A command at a terminal ends before the model has an answer.
        if asks == "cli" or not is_the_person(asks) or time.monotonic() < self._rests_until:
            return False
        session, quiet = times.session_id, crud.clock() - PAUSE
        with self._lock:
            if session in self._busy:
                return True
            tried = self._tried.get(session, set())
            wanted = [
                each
                for each in times.sections
                if each.kind == "talk"
                and not each.title
                and each.place not in tried
                and (each.end < times.last or each.until <= quiet)
            ]
            if not wanted:
                return False
            self._busy.add(session)
        return self._go_on(crud, mind, session, _Chat([(each.place, each.end) for each in wanted]))

    def again(self, session: str, place: int) -> None:
        """The person took their own heading away: the model may give it one."""
        with self._lock:
            self._tried.get(session, set()).discard(place)

    def _go_on(self, crud: "SessionCrud", mind: "LocalMind", session: str, chat: _Chat) -> bool:
        """One section for each piece of work, so that others who wait for the model come in between."""
        context = copy_context()
        going = bool(chat.sections) and mind.soon(lambda: context.run(self._one, crud, mind, session, chat))
        if not going:
            self._done(session)
        return going

    def _done(self, session: str) -> None:
        with self._lock:
            self._busy.discard(session)

    def _one(self, crud: "SessionCrud", mind: "LocalMind", session: str, chat: _Chat) -> None:
        goes_on = False
        try:
            goes_on = self._name(crud, mind, session, chat)
        finally:
            if not goes_on:
                self._done(session)  # the next look at the chat begins anew
        if goes_on:
            self._go_on(crud, mind, session, chat)

    def _name(self, crud: "SessionCrud", mind: "LocalMind", session: str, chat: _Chat) -> bool:
        if not mind.ready():
            self._rests_until = time.monotonic() + RESTS
            return False
        chat.said = chat.said or Transcript(crud, session)
        place, end = chat.sections.pop()
        text = _material(chat.said, place, end)
        guess = mind.heading(text)
        if guess.by != "rule" and guess.value:
            keep_headings(crud, session, {place: guess.value}, "model")
            return True
        with self._lock:
            self._tried.setdefault(session, set()).add(place)
        if len(text.split()) <= FEW:
            return True  # a text that short is its own heading
        self._rests_until = time.monotonic() + BREATHES
        return False


def _material(said: Transcript, place: int, end: int) -> str:
    """What was said from `place` to `end`, without who said it and without what somebody outside wrote.

    Only messages that are kept count, as in `_chat_times`: a heading made from anything else, such as the line that a
    scheduled turn did not run, would go again with the next look, and be asked for without end.
    """
    parts, size, kept = list[str](), 0, said.begins()
    for line in said.lines:
        if not place <= line.event.seq <= end or line.stranger or line.event.seq not in kept:
            continue
        text = " ".join((said.text(line) or "").split())
        if not text:
            continue
        text = text if line.who == "person" else text[:ANSWER]
        parts.append(text[: MOST - size])
        size += len(text)
        if size >= MOST:
            break
    return "\n".join(parts)


NAMING: Final = Naming()
