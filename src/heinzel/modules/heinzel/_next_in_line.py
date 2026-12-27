"""When an answer ends and the person has written more meanwhile, the next answer begins, whether a page is open or not.

A page asks for each answer itself, and shows it while it is written. A phone that was put away asks for nothing, so hz
waits a moment for the page and then begins the answer in its place: with the rights of the call that asked for the
last one, which came from the same person, but as an answer that nobody watches (ADR 0193): what was allowed for once,
and what needs somebody at the app, is not there. Each answer that ends looks for the next message, until none waits.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._crew_tools",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._stop_now",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_now",
    "heinzel.modules.heinzel._unanswered",
    "heinzel.modules.heinzel._user_chat",
    "heinzel.modules.heinzel._user_chat_models",
    "heinzel.modules.heinzel._why_unanswered",
]

import contextlib
import logging
import sqlite3
import threading
import time
from collections.abc import Callable, Collection, Coroutine, Sequence
from dataclasses import replace
from functools import partial
from typing import Any, Final

from heinzel import HeinzelError, SessionEvent
from heinzel.kernel.ai._agent_writes import caller_or_none, calling
from heinzel.modules.heinzel._crew_tools import own_words
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._stop_now import message_in, run_answer
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_now import UNSEEN
from heinzel.modules.heinzel._unanswered import never_answered
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.heinzel._user_chat_models import UserChatAnswer
from heinzel.modules.heinzel._why_unanswered import why_kept
from heinzel.services.core._error_kind import broke
from heinzel.services.core._held_work import go_on
from heinzel.services.core._logging import log_event

logger = logging.getLogger(__name__)
type Ask = Callable[[str, str], Coroutine[Any, Any, UserChatAnswer]]
PAGE_ASKS: Final = 4.0
"""So many seconds an open page has to ask for the next answer itself."""
WAIT: Final = 1.0
"""So many seconds until it looks again while something else works in this conversation."""
AT_MOST: Final = 1800.0
"""So many seconds it waits for that."""
APPS: Final = frozenset({"api-bearer", "web-session", "web-device"})
"""Whose messages: those that came to the running hz. A command in a terminal ends with its own answer."""
_A_YES: Final = ("message-data-answer-", "message-search-answer-")
"""What hz writes when a card is pressed; a yes for once counts only while somebody watches."""
GOES_ON: Final = frozenset({None, "time"})
"""How an answer ended after which the next one begins: whole, or cut short by its own time."""
BEGUN: Final = frozenset({"interactive.started", "message.replied", "interactive.abandoned"})


def next_after(events: Sequence[SessionEvent], request: str) -> str | None:
    """The message after `request` that waits next, when hz may begin its answer by itself.

    That is what the person has written themselves. A yes for once would be used up where nobody watches, and what
    somebody else wrote in their place costs nothing until they look: hz then stops there, and passes over nothing.
    """
    before = message_in(list(events), request)
    if before is None:
        return None
    begun = {event.key for event in events if event.kind in BEGUN}
    for event in events:
        message = event.data.get("message_id")
        if event.kind == "message.accepted" and event.seq > before.seq and isinstance(message, str):
            if interactive_turn_id(message) in begun or never_answered(event):
                continue
            return message if of_the_person(event) else None
    return None


def of_the_person(accepted: SessionEvent) -> bool:
    """Whether the person wrote this message themselves, in a page or an app of theirs."""
    pressed = (accepted.key or "").startswith(_A_YES)
    return accepted.data.get("origin") in APPS and not pressed and bool(own_words(accepted, "theirs"))


def hand_on(chat: UserChatService, crud: SessionCrud, answer: UserChatAnswer) -> threading.Thread | None:
    """Begin the answer to the next message that waits, unless its page asks for it first; this returns at once.

    After a Stop hz begins nothing by itself: the person is there, and says what comes next. After an answer that
    failed it doesn't either: the next one would fail in the same way.
    """
    try:
        if answer.message.ending not in GOES_ON or chat.current.context().authentication not in APPS:
            return None
        if next_after(crud.repository.control_read(answer.session_id).events, answer.request_id) is None:
            return None
        ends = chat._ends() if chat._ends is not None else lambda: False  # noqa: SLF001 # pyright: ignore[reportPrivateUsage]
        line = Line(chat.answer, crud, answer.session_id, ends)
        return go_on(partial(_unwatched, line, answer.request_id), "hz-next")
    except (HeinzelError, OSError, sqlite3.Error) as exc:  # the answer that is there counts more than the next one
        log_event(logger, "heinzel.next.unanswered", level=logging.WARNING, error=broke(exc))
        return None


def _unwatched(line: "Line", request: str) -> None:
    caller = caller_or_none()
    UNSEEN.set(True)
    with calling(replace(caller, attended=False)) if caller is not None else contextlib.nullcontext():
        line.goes_on(request)


class Line:
    """What waits in one conversation, answered one after the other."""

    def __init__(self, ask: Ask, crud: SessionCrud, session: str, ends: Callable[[], bool]) -> None:
        """`ask` answers one message of the session; `ends` says that this process is about to."""
        self._ask, self._crud, self._session, self._ends = ask, crud, session, ends

    def begins(self, waits: str) -> None:
        """Answer the message `waits`, unless somebody has begun to, and then what waits after it.

        Raises:
            HeinzelError: If it can't be answered now, for example because the AI is signed out.
        """
        if (said := self._answer(waits)) is not None and said.message.ending in GOES_ON:
            self.goes_on(waits)

    def goes_on(self, request: str) -> None:
        """Answer what waits after `request`, until nothing does or somebody else answers it."""
        try:
            while (waits := self._left_to_hz(request)) is not None:
                said = self._answer(waits)
                if said is None or said.message.ending not in GOES_ON:
                    return
                request = waits
        except Exception as exc:  # noqa: BLE001 - nobody hears a thread that breaks; the message stays, and the page shows it
            log_event(logger, "heinzel.next.unanswered", level=logging.WARNING, error=broke(exc))

    def _waits(self, request: str) -> str | None:
        return None if self._ends() else next_after(self._crud.repository.control_read(self._session).events, request)

    def _left_to_hz(self, request: str) -> str | None:
        """The message that waits, when no page has asked for its answer in time."""
        waits, until = self._waits(request), time.monotonic() + PAGE_ASKS
        while waits is not None and time.monotonic() < until:
            time.sleep(min(0.25, PAGE_ASKS))
            first, waits = waits, self._waits(request)
            if first != waits and self._has(first, frozenset({"interactive.started"})):
                return None  # the page has asked for it: that answer hands on by itself
        return waits

    def _has(self, message: str, kinds: Collection[str]) -> bool:
        events, turn = self._crud.repository.control_read(self._session).events, interactive_turn_id(message)
        return any(event.kind in kinds and event.key == turn for event in events)

    def _answer(self, waits: str) -> UserChatAnswer | None:
        """Its answer; None when somebody else has begun it, or hz ends.

        Raises:
            HeinzelError: If it can't be answered now, for example because the AI is signed out.
        """
        with why_kept(self._session, waits):  # no page heard it: whoever opens the chat reads why
            return self._when_free(waits)

    def _when_free(self, waits: str) -> UserChatAnswer | None:
        """As `_answer`, once nothing else works in this conversation.

        Raises:
            HeinzelError: As `_answer`.
        """
        until = time.monotonic() + AT_MOST
        while True:
            try:
                return run_answer(self._ask(self._session, waits))
            except HeinzelError as exc:
                if not getattr(exc, "busy", False) or time.monotonic() > until:
                    raise
            time.sleep(WAIT)
            if self._ends() or self._has(waits, BEGUN):
                return None
