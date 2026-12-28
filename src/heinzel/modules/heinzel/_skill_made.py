"""Whose a version of a skill is, and the place in the chat it came from (ADR 0237).

A version keeps where the person said what it rests on, never their words. The app opens the chat at that place. A file
of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._crew_tools",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._turn_activity",
]

import contextlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._crew_tools import own_words
from heinzel.modules.heinzel._session_crud import history_cursor_before
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

if TYPE_CHECKING:
    from heinzel import SessionEvent, SessionRead
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._skill_models import SkillVersion
    from heinzel.modules.heinzel._skill_records import Kept

_SAID: Final = "message.accepted"
_ANSWERED: Final = "message.replied"


@dataclass(slots=True)
class Places:
    """Finds the places for one answer of hz; it reads each chat once."""

    crud: "SessionCrud"
    _read: "dict[str, SessionRead | None]" = field(default_factory=dict[str, "SessionRead | None"])

    def of(self, kept: "Kept") -> "SkillVersion":
        """A version without its text, with the way into the chat it came from; no way where there is none."""
        session, seq = self._place(kept)
        cursor = self._cursor(session, seq) if seq else None
        if cursor is None:
            return kept.seen()
        yours = bool(own_words(self._events(session)[seq - 1], "yours"))
        return kept.seen().model_copy(update={"session": session, "cursor": cursor, "yours": yours})

    def _place(self, kept: "Kept") -> tuple[str, int]:
        """The first message of the person it rests on, else the one it answered, else the report of the run."""
        if kept.said:
            return kept.said[0].session, kept.said[0].seq
        session, turn = kept.by.heinzel or "", kept.by.turn
        if not session or not turn:
            return "", 0
        events = self._events(session)
        said = next((each for each in events if each.kind == _SAID and _turn_of(each) == turn), None)
        found = said or next((each for each in events if (each.kind, each.key) == (_ANSWERED, turn)), None)
        return session, found.seq if found is not None else 0

    def _chat(self, session: str) -> "SessionRead | None":
        if session not in self._read:
            self._read[session] = None
            with contextlib.suppress(HeinzelError, OSError, ValueError):  # deleted, or damaged: then there is no way
                self._read[session] = self.crud.repository.control_read(session)
        return self._read[session]

    def _events(self, session: str) -> "list[SessionEvent]":
        chat = self._chat(session)
        return chat.events if chat is not None else []

    def _cursor(self, session: str, seq: int) -> str | None:
        chat = self._chat(session)
        if chat is None or not chat.hashes or not 0 < seq <= len(chat.events):
            return None
        if chat.events[seq - 1].kind not in {_SAID, _ANSWERED}:
            return None
        with contextlib.suppress(HeinzelError, ValueError):
            return history_cursor_before(self.crud, session, seq, len(chat.events), chat.hashes[-1])
        return None


def _turn_of(event: "SessionEvent") -> str:
    message = event.data.get("message_id")
    return interactive_turn_id(message) if isinstance(message, str) else ""


__all__ = ["Places"]
