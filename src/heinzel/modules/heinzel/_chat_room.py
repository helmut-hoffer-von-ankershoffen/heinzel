"""How full a chat is, and what the person does about it: sum it up now, and say what the summary lacks (ADR 0203).

hz sums the older part of a chat up by itself when it no longer fits. Here the person does it when they want to. It is
one request to the chat's own AI, it counts like an answer, and it can be stopped. The messages stay as they are.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._ai_failed",
    "heinzel.modules.heinzel._at_work",
    "heinzel.modules.heinzel._context",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._never_answered",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._summed_ahead",
    "heinzel.modules.heinzel._talk_length",
    "heinzel.modules.heinzel._turn_history",
]

import asyncio
import contextlib
import contextvars
import logging
import secrets
import threading
from collections.abc import Generator
from dataclasses import replace
from typing import TYPE_CHECKING, Final

from heinzel import CurrentUser, HeinzelError, SessionEvent
from heinzel.kernel.ai._agent_writes import caller_or_none
from heinzel.modules.heinzel._ai_failed import why_it_failed
from heinzel.modules.heinzel._at_work import at_work
from heinzel.modules.heinzel._context import Talk, can_sum_up, context_of, first_unanswered, talk_of
from heinzel.modules.heinzel._context_models import ChatContext, ChatSummary, SummaryLine
from heinzel.modules.heinzel._data_journal import turns_that_read
from heinzel.modules.heinzel._never_answered import answerable
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.modules.heinzel._summed_ahead import AGAIN_AFTER, in_use, prepared
from heinzel.modules.heinzel._talk_length import choose_length
from heinzel.modules.heinzel._turn_history import ADDED, SUMMARY, answered, kept_summary, lines_added
from heinzel.modules.heinzel._turn_stop import TurnWork
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._plugin_choice import PluginTurnChoice
    from heinzel.modules.heinzel._turn_history import Told

LINES: Final = 10
"""So many lines of the person's are kept with a summary; all of them go along with every question."""
LETTERS: Final = 300


class _Press(TurnWork):
    """A summary somebody asked for: they read why none came, and hz's own next one waits for nothing."""

    pressed = True
    problem: HeinzelError | None = None


class _Ahead(TurnWork):
    """A summary nobody waits for (`_summed_ahead.py`)."""

    ahead = True

    def __init__(self, *, kept: int) -> None:
        super().__init__()
        self.kept = kept
        """How many bytes of the room count when hz looks how much stays word for word: half of them."""


_RUNNING: Final[dict[str, TurnWork]] = {}
"""The summaries this process is writing because somebody pressed, each by its chat."""
_TRIED: Final[dict[str, int]] = {}
"""How many messages each chat had when hz last tried to sum it up ahead and nothing came of it."""
_LOCK: Final = threading.Lock()
logger = logging.getLogger(__name__)


@contextlib.contextmanager
def _once[W: TurnWork](session: str, work: W) -> Generator[W]:
    """The only summary of this chat at this time; one that nobody waits for gives way to a person's.

    Yields:
        What a Stop ends.

    Raises:
        HeinzelError: If one is being written.
    """
    with _LOCK:
        other = _RUNNING.get(session)
        if isinstance(other, _Ahead) and not isinstance(work, _Ahead):
            other.end("stopped")
        elif other is not None:
            msg = "This chat is being summed up already"
            raise HeinzelError(msg)
        _RUNNING[session] = work
    try:
        yield work
    finally:
        with _LOCK:
            if _RUNNING.get(session) is work:
                del _RUNNING[session]


class ChatRoom:
    """How much of the AI's memory a chat takes, and its summary."""

    def __init__(self, chat: UserChatService, crud: SessionCrud, current: CurrentUser) -> None:
        self._chat, self._crud, self._current = chat, crud, current
        self._kernel: Kernel | None = getattr(chat, "_playbook_kernel", None)  # an updated hz has an older `chat`

    def _events(self, session: str) -> list[SessionEvent]:
        """What its journal holds, without the messages that nobody will ever answer: those hold up no summary."""
        return answerable(self._crud, session, self._crud.repository.control_read(session).events)

    def _choice(self, session: str) -> "tuple[PluginTurnChoice | None, bool]":
        """The model of a plugin that answers, and whether that can be known: its key may be missing right now."""
        with contextlib.suppress(HeinzelError):
            return self._chat.plugin_selected(session), True
        return None, False

    def _room(self, session: str, choice: "PluginTurnChoice | None") -> int:
        return self._chat.pace_with(choice, self._chat.pace_of(session)).history_bytes

    def context(self, session: str, *, every: bool = False) -> ChatContext:
        """How full it is; it says so also where the chosen AI can't be used right now."""
        choice, known = self._choice(session)
        return context_of(
            self._crud,
            session,
            self._room(session, choice),
            choice,
            known=known,
            every=every,
            kernel=self._kernel,
        )

    def talk(self, session: str) -> Talk:
        """The talk and what hz says before it, as the next question takes them along."""
        room = self._room(session, self._choice(session)[0])
        return talk_of(self._crud, session, self._events(session), room, self._kernel)

    def sum_up_at(self, session: str, kb: int | None) -> ChatContext:
        """Choose how long this talk may get before its older part is summed up; None leaves it to hz.

        Raises:
            HeinzelError: If that is no length to choose, or the Heinzel is retired.
        """
        self._chat.person()
        choose_length(self._crud, session, kb, secrets.token_hex(8))
        return self.context(session)

    async def sum_up(self, session: str) -> ChatContext:
        """Sum up all but the newest messages now, and say how full the chat is then.

        Raises:
            HeinzelError: If there is nothing to sum up, an answer is being written, or no summary came of it.
        """
        self._chat.person()
        with at_work(self._crud, session), _once(session, _Press()) as work:
            events = self._events(session)
            room = self._room(session, self._choice(session)[0])
            talk = talk_of(self._crud, session, events, room, self._kernel)
            if problem := self._why_not(session, events, talk):
                raise HeinzelError(problem)
            told = await self._asked(session, events, talk, work)
        if told.summary is not None and told.summary is not talk.told.summary:
            return self.context(session)  # also when a Stop came a moment too late
        if work.ending is not None:
            msg = "Stopped. The chat is as it was"
            raise HeinzelError(msg)
        if work.problem is not None:
            msg = f"No summary: {why_it_failed(work.problem).rstrip('. ')}. The chat is as it was"
            raise HeinzelError(msg)
        msg = "The AI wrote no summary, so the chat is as it was. Try again in a moment"
        raise HeinzelError(msg)

    def ahead(self, session: str) -> None:
        """After an answer: have the older part summed up in the background once the talk is long enough."""
        caller = caller_or_none()
        if caller is None or caller.kind != "person" or caller.id == "cli":
            return  # a terminal's process ends now, and nobody but the person has their chat summed up
        context = contextvars.copy_context()
        work = threading.Thread(target=context.run, args=(self._in_time, session), name="hz-sum-up-ahead", daemon=True)
        work.start()

    def _in_time(self, session: str) -> None:
        try:
            asyncio.run(self.prepare(session))
        except Exception as exc:  # noqa: BLE001 - the next question sums up by itself when it has to
            log_event(logger, "heinzel.summary.not_ahead", level=logging.WARNING, error=broke(exc))

    async def prepare(self, session: str) -> bool:
        """Sum up all but the newest quarter once the talk fills three quarters of its room; whether hz did."""
        with at_work(self._crud, session):  # it does not move away before that is written
            return await self._prepare(session)

    async def _prepare(self, session: str) -> bool:
        events = self._events(session)
        room = self._room(session, self._choice(session)[0])
        talk = talk_of(self._crud, session, events, room, self._kernel)
        asked = sum(event.kind == "message.accepted" for event in events)
        if (
            (talk.length < talk.room * 3 // 4 and not talk.told.left_out)
            or session in _RUNNING
            or prepared(self._crud, session, events, talk.told.summary) is not None
            or 0 <= asked - _TRIED.get(session, -AGAIN_AFTER) < AGAIN_AFTER
            or self._why_not(session, events, talk) is not None
        ):
            return False
        # What no longer fits is summed up as the next question would do it; else the talk goes on until it is used.
        with _once(session, _Ahead(kept=talk.room if talk.told.left_out else talk.room // 2)) as work:
            _TRIED[session] = asked
            await self._asked(session, events, talk, work)
        if done := prepared(self._crud, session, self._events(session), talk.told.summary) is not None:
            del _TRIED[session]
        return done

    def _why_not(self, session: str, events: list[SessionEvent], talk: Talk) -> str | None:
        if is_retired(events):
            return "This Heinzel is retired; restore it to chat with it again"
        if first_unanswered(events) is not None:
            return "This chat still waits for an answer. Sum it up when that has come"
        if not can_sum_up(self._crud, session, events, talk):
            return "This chat is too short to sum up"
        caller = caller_or_none()
        watched = caller is not None and caller.kind == "person" and caller.attended
        if not watched and answered(talk.earlier) & turns_that_read(events):
            return "This chat may repeat your own data, so only you can sum it up, in the app"  # as for every turn
        return None

    async def _asked(self, session: str, events: list[SessionEvent], talk: Talk, work: TurnWork) -> "Told":
        from heinzel.modules.heinzel._engine import TurnAuthority, TurnDeps, TurnLimits  # noqa: PLC0415 - a model runs
        from heinzel.modules.heinzel._turn_summary import SECONDS, sum_up  # noqa: PLC0415 - a model runs only here

        turn = f"interactive-{secrets.token_hex(32)}"
        model, hooks = await self._chat.aside(session, turn, SECONDS)
        authority = TurnAuthority(
            principal_id=self._current.principal().id,
            backend_id="internal-trusted-model",
            binding_revision=1,
            grant_revision=1,
            policy_revision=1,
        )
        async with work.watching(lambda: False):
            summed = await sum_up(
                self._crud,
                model,
                TurnDeps(session, turn, "asked", authority),
                work,
                replace(talk.told, left_out=True),
                # A person who presses wants it now, also after one that failed.
                events=[event for event in events if event.kind != SUMMARY or event.data.get("failed") is not True],
                earlier=talk.earlier,
                room=talk.room if talk.told.left_out or isinstance(work, _Ahead) else min(talk.room, talk.length),
                limits=TurnLimits(total_tokens=None, output_tokens=None),
                capabilities=hooks,
            )
        return summed.told

    def stop(self, session: str) -> bool:
        """Stop the summary that is being written; whether there was one."""
        self._chat.person()
        with _LOCK:
            work = _RUNNING.get(session)
        if work is not None:
            work.end("stopped")
        return work is not None

    def summary(self, session: str) -> ChatSummary:
        """What the Heinzel knows of the older part, with what the person added."""
        events = self._events(session)
        kept = kept_summary(self._crud, session, events)
        written = [event.ts for event in events if in_use(event)]
        return ChatSummary(
            session_id=session,
            text=kept.text if kept is not None else "",
            messages=kept.messages if kept is not None else 0,
            incomplete=kept is not None and kept.incomplete,
            at=written[-1] if kept is not None and written else None,
            since=getattr(kept, "since", ""),
            until=getattr(kept, "until", ""),
            added=[SummaryLine(id=key, text=text) for key, text in lines_added(self._crud, session, events)],
        )

    def add(self, session: str, text: str) -> ChatSummary:
        """Keep a line of the person's with the summary: the Heinzel reads it beside it from now on.

        Raises:
            HeinzelError: If there is no summary yet, or it has as many lines as go along.
        """
        self._chat.person()
        said, now = " ".join(text.split()), self.summary(session)
        if not now.text:
            msg = "This chat has no summary yet, so nothing is missing in it"
            raise HeinzelError(msg)
        if len(now.added) >= LINES:
            msg = f"There are {LINES} lines already. Take one out first"
            raise HeinzelError(msg)
        if not said:
            msg = "Write what is missing"
            raise HeinzelError(msg)
        with self._crud.repository.control_writer(session) as writer:
            body = immutable_body(writer, "summary-line", said, control=True)
            writer.append(ADDED, key=f"line-{secrets.token_hex(8)}", data=body.model_dump(mode="json"))
        return self.summary(session)

    def take_out(self, session: str, line: str) -> ChatSummary:
        """Take a line of the person's out again; one that is gone already is no mistake."""
        self._chat.person()
        if any(each.id == line for each in self.summary(session).added):
            with self._crud.repository.control_writer(session) as writer:
                writer.append(ADDED, key=f"gone-{line}", data={"gone": line})
        return self.summary(session)
