"""When hz starts again, what the person wrote and nobody had begun to answer is taken up (ADR 0157).

Each update restarts hz, and what waited behind an answer then waited for the next look at the chat. So hz looks once
after each start: a message the person sent from a page within the last day, that has no answer and none under way, and
that stands first in its chat, is answered. A page that is open again asks itself, and hz waits a moment for it.

It answers as the owner of this hz and as one that nobody watches (ADR 0193), and only what a signed-in page or app of
the owner had sent. It decides nothing for them: an answer hz was cut off in goes on when it had only looked
(`_go_on.py`), any other stays theirs to judge and holds up what stands behind it, and after a Stop only what they wrote
later is taken up.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._behind_a_run",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._go_on",
    "heinzel.modules.heinzel._left_turns",
    "heinzel.modules.heinzel._newer_message",
    "heinzel.modules.heinzel._next_in_line",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._stop_now",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_now",
    "heinzel.modules.heinzel._user_chat",
    "heinzel.modules.heinzel._user_chat_models",
]

import contextlib
import logging
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextvars import copy_context
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Final, override

from heinzel import CurrentUser, HeinzelError, SessionEvent
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel._behind_a_run import broken_off, turns_of_runs
from heinzel.modules.heinzel._data_journal import turns_that_read
from heinzel.modules.heinzel._go_on import goes_on
from heinzel.modules.heinzel._left_turns import queue_head
from heinzel.modules.heinzel._newer_message import go_past
from heinzel.modules.heinzel._next_in_line import APPS, BEGUN, GOES_ON, PAGE_ASKS, Line, of_the_person
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.modules.heinzel._stop_now import StoppableWork, asked_for, unless_stopped
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_now import UNSEEN
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.heinzel._user_chat_models import UserChatAnswer
from heinzel.services.core._error_kind import broke
from heinzel.services.core._held_work import go_on
from heinzel.services.core._identity import PRIVATE_WRITE
from heinzel.services.core._logging import log_event
from heinzel.services.session._first_answer import FirstAnswer

logger = logging.getLogger(__name__)
WITHIN: Final = timedelta(days=1)
"""What waited longer is the past: the person asks again if they still want to know."""
PAGE_COMES: Final = 20.0
"""So many seconds a page that was open has to find hz again and ask itself."""
AT_ONCE: Final = 2
"""How many chats are taken up at the same time after a start."""
_behind_runs: Final = threading.BoundedSemaphore(4)
"""The chats answered at the same time because a run there has ended; as many as messages wake at once."""


def left_waiting(crud: SessionCrud, session: str, now: datetime) -> str | None:
    """The message of this chat that hz may begin to answer by itself after a start, or when a run has ended.

    A run that broke off without an end holds nothing up, as when a page asks: the answer goes past it. An answer to the
    person that broke off stays theirs to judge.
    """
    events = crud.repository.control_read(session).events
    if not events or now - events[-1].ts > WITHIN or is_retired(events):
        return None
    broken = broken_off(crud.repository, session)
    if broken is None:
        return None
    first = queue_head([e for e in events if e.key not in broken], crud.repository.principal_id)
    if first is None or now - first.ts > WITHIN or not of_the_person(first):
        return None
    message = str(first.data["message_id"])
    turn = interactive_turn_id(message)
    if any(event.kind in BEGUN and event.key == turn for event in events) and not _goes_on_unwatched(events, turn):
        return None
    return message if _went_on(crud, session, events, first) else None


def _goes_on_unwatched(events: Sequence[SessionEvent], turn: str) -> bool:
    """Whether an answer hz was cut off in goes on here too: it had only looked, and at nothing of the person's data.

    What it had read of that it may have read for this once, while they watched; then it waits for their page.
    """
    return goes_on(events, turn) is not None and turn not in turns_that_read(events)


def _went_on(crud: SessionCrud, session: str, events: Sequence[SessionEvent], first: SessionEvent) -> bool:
    """Whether nothing speaks against going on with `first` after the last answer: no Stop, and no AI that failed.

    What was written after it is a new wish. What a run says in between is no answer to them: it
    lifts no Stop, and a Stop of the run, or its failure, holds nothing back.
    """
    reports = turns_of_runs(events)
    answers = (event for event in reversed(events) if event.kind == "message.replied" and event.key not in reports)
    last = next(answers, None)
    return last is None or first.seq > last.seq or crud.read_message(session, last).ending in GOES_ON | {"restart"}


class TakenUp:
    """Looks once for what waits in the chats of this hz's owner, and answers it."""

    def __init__(self, chat: UserChatService, crud: SessionCrud, current: CurrentUser) -> None:
        """Nothing is read before `look`."""
        self._chat, self._crud, self._current = chat, crud, current
        self._places = threading.BoundedSemaphore(AT_ONCE)

    def look(self) -> threading.Thread:
        """Look in the background, in a moment."""
        thread = threading.Thread(target=copy_context().run, args=(self._look,), name="hz-look", daemon=True)
        thread.start()
        return thread

    def _ends(self) -> Callable[[], bool]:
        return self._chat._ends() if self._chat._ends is not None else lambda: False  # noqa: SLF001 # pyright: ignore[reportPrivateUsage]

    def _look(self) -> None:
        time.sleep(PAGE_COMES)
        with contextlib.suppress(HeinzelError, OSError), self._current.local("daemon"):
            for thread in [
                go_on(partial(self._answers, self._places, *each), "hz-taken-up") for each in self._waiting()
            ]:
                if thread is not None:
                    thread.join()

    def _waiting(self) -> Iterator[tuple[str, str]]:
        now = datetime.now(UTC)
        for head in self._crud.repository.heads():
            with contextlib.suppress(HeinzelError, OSError, sqlite3.Error):  # a damaged one says so where it is shown
                waits = None if head.problem else left_waiting(self._crud, head.session, now)
                if waits is not None:
                    yield head.session, waits

    def _answers(self, places: threading.Semaphore, session: str, waits: str) -> None:
        ends = self._ends()
        try:
            with self._current.local("daemon"), calling(Caller("daemon", "start")):
                time.sleep(PAGE_ASKS)  # it may have been written this moment, and its page is about to ask
                with places:
                    asked = asked_for(session, interactive_turn_id(waits))
                    if not asked and not ends() and left_waiting(self._crud, session, datetime.now(UTC)) == waits:
                        Line(self._answer, self._crud, session, ends).begins(waits)
        except (HeinzelError, OSError) as exc:
            log_event(logger, "heinzel.taken_up.unanswered", level=logging.WARNING, error=broke(exc))

    def after_a_run(self, session: str) -> threading.Thread | None:
        """A run in this chat has its end: what the person wrote meanwhile is answered, unless its page asks first.

        This returns at once. A run in a terminal begins nothing: the command ends with it.
        """
        try:
            if self._ends()() or self._current.context().authentication == "cli":
                return None
            waits = left_waiting(self._crud, session, datetime.now(UTC))
            return go_on(partial(self._unwatched, session, waits), "hz-after-run") if waits is not None else None
        except (HeinzelError, OSError, sqlite3.Error) as exc:  # the run's own end counts more
            log_event(logger, "heinzel.taken_up.unanswered", level=logging.WARNING, error=broke(exc))
            return None

    def _unwatched(self, session: str, waits: str) -> None:
        UNSEEN.set(True)
        self._answers(_behind_runs, session, waits)

    def _the_message(self, session: str, request: str) -> SessionEvent:
        """The one message `request` of this chat.

        Raises:
            HeinzelError: If there is none, or more than one.
        """
        events = self._crud.repository.control_read(session).events
        found = [e for e in events if e.kind == "message.accepted" and e.key == f"message-{request}"]
        if len(found) != 1 or found[0].data.get("message_id") != request:
            msg = "This message has no authenticated user-chat origin"
            raise HeinzelError(msg)
        return found[0]

    async def _answer(self, session: str, request: str) -> UserChatAnswer:
        """Answer one message as the owner of this hz.

        Raises:
            HeinzelError: If this isn't hz itself at work for its owner, or no app of theirs had sent the message.
        """

        def verify() -> None:
            context = self._current.context()
            message = self._the_message(session, request)
            if (
                context.authentication != "daemon"
                or PRIVATE_WRITE not in context.permissions
                or context.principal != self._current.owner()
                or self._crud.repository.principal_id != context.principal.id
                or str(message.data.get("origin")) not in APPS
            ):
                msg = "This message has no authenticated user-chat origin"
                raise HeinzelError(msg)

        pace, work = self._chat.pace_of(session), StoppableWork()
        answer = self._chat.dispatch(
            session,
            request,
            verify,
            pace.requests,
            pace.seconds,
            user_proposals=True,
            prepare=lambda: go_past(
                self._crud, session, request, str(self._the_message(session, request).data["origin"])
            ),
            pace=pace,
            reads_data=True,
            work=work,
        )
        return await unless_stopped(self._crud, session, request, work, answer)


def comes_first(crud: SessionCrud, session: str) -> bool:
    """Whether the person's own message waits here, so that a run which has not begun lets it go first."""
    try:
        return left_waiting(crud, session, datetime.now(UTC)) is not None
    except (HeinzelError, OSError, sqlite3.Error):
        return False  # whoever begins says what is wrong


class AfterTheStart(FirstAnswer):
    """All that hz does for its chats once it runs."""

    def __init__(self, *each: Callable[[], object]) -> None:
        """`each` begins its work in the background."""
        self._each = each

    @override
    def prepare(self) -> None:
        """Begin all of it."""
        for begin in self._each:
            begin()


__all__ = ["AfterTheStart", "TakenUp", "comes_first", "left_waiting"]
