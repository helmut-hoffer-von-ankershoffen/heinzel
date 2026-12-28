"""Words a person sends while their Heinzel works reach it at its next step, not after it is done (ADR 0157).

The message is recorded like any other and says `steer`. Before each request to the AI the running turn looks for such
a message and hands its words on. Once the AI has answered that request, the message gets its end: a line that says in
which answer it was taken in. A request that fails or is stopped leaves the message as it was, and when no further step
comes, nobody has taken it: then it is the next message as always.

Only a person's own turn hears them, and only words they typed themselves: a link's are somebody else's (ADR 0198). A
message with files, that points at something, about a card or with a place chosen for it waits for its own answer, which
hears of these.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_a_card",
    "heinzel.modules.heinzel._came_through",
    "heinzel.modules.heinzel._crew_tools",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_talk",
]

import asyncio
import contextlib
import hashlib
import sqlite3
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final, override

from pydantic_ai import Agent, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelMessage, UserPromptPart

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._about_a_card import ABOUT, FIRST
from heinzel.modules.heinzel._came_through import came_through
from heinzel.modules.heinzel._crew_tools import own_words
from heinzel.modules.heinzel._engine import TurnDeps
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_models import SessionMessage
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_stop import Tail, TurnWork
from heinzel.modules.heinzel._turn_talk import line, moment_said

if TYPE_CHECKING:
    from heinzel.kernel import Emit
    from heinzel.modules.heinzel._session_crud import SessionCrud

TAKEN_IN: Final = "I read this while I was working on the answer to the message before it, and took it in there."
"""The whole answer to such a message, for the next turn and for an older hz; the page has words of its own."""
_MEANWHILE: Final = (
    "Your person wrote this while you were working. It counts from here on: take it into what you do and answer now."
)
_UNREADABLE: Final = (HeinzelError, OSError, sqlite3.Error)
_ENDS: Final = frozenset({"interactive.started", "interactive.abandoned", "message.replied"})


class Steer(AbstractCapability[TurnDeps]):
    """Hands a running turn what its person has written since it began."""

    def __init__(  # noqa: PLR0913, PLR0917 - the turn, and who hears of a message
        self,
        crud: "SessionCrud",
        session: str,
        turn: str,
        work: TurnWork | None,
        emit: "Emit | None",
        hears: Callable[[str], None] = lambda _words: None,
    ) -> None:
        """`emit` tells the window that waits which message was heard, and `hears` gets the words."""
        self._crud, self._session, self._turn, self._work = crud, session, turn, work
        self._emit, self._hears = emit, hears
        self._tail = Tail(crud.repository, session)
        self._waiting: dict[str, SessionEvent] = {}
        self._asked: dict[str, tuple[SessionEvent, str]] = {}
        self._beside = set[str | None]()
        self._looked = False
        self._came = ""
        """The connection the turn's own message came through."""

    @override
    async def before_node_run(self, ctx: RunContext[TurnDeps], *, node: Any) -> Any:
        """Before a request to the AI: what came in goes along with it."""
        if not Agent.is_model_request_node(node):
            return node
        if self._work is not None and self._work.ending is not None:
            # The closing answer goes on from the last kept step, which has the words of a request that ran out of time,
            # and not those of one that failed.
            known = _words_in(ctx.messages)
            self._asked = {key: asked for key, asked in self._asked.items() if asked[1] in known}
            return node
        for words in await asyncio.to_thread(self._new, ctx.messages):
            ctx.enqueue(words)
        return node

    @override
    async def after_node_run(self, ctx: RunContext[TurnDeps], *, node: Any, result: Any) -> Any:
        """The AI has answered: what went along with the request was read."""
        if Agent.is_model_request_node(node) and self._asked:
            await asyncio.to_thread(self._read)
        return result

    def _new(self, messages: Sequence[ModelMessage]) -> list[str]:
        try:
            events = self._tail.new()
        except _UNREADABLE:
            return []  # looked for again before the next request
        self._waiting = {
            key: asked[0] for key, asked in self._asked.items()
        } | self._waiting  # the request that had them got no answer
        self._asked = {}
        over = {event.key for event in events if event.kind in _ENDS}
        self._beside |= {event.key for event in events if event.kind in {ABOUT, FIRST}}
        for event in events:
            turn = interactive_turn_id(str(event.data.get("message_id")))
            if event.kind == "message.accepted" and turn == self._turn:
                self._came = came_through(event)
            wants = event.kind == "message.accepted" and event.data.get("when_busy") == "steer"
            if came_through(event) not in {"", self._came}:
                continue  # written at another computer: it does not join an answer that may do more than its own may
            if wants and own_words(event, "theirs") and event.key is not None and turn not in over | self._beside:
                self._waiting[event.key] = event
        said = self._heard_before(events, messages)
        for key, event in list(self._waiting.items()):
            with contextlib.suppress(*_UNREADABLE):  # then the next request takes it along
                words = self._words(event)
                del self._waiting[key]
                if words is not None:
                    self._asked[key] = (event, words)
                    said.append(words)
        return said

    def _heard_before(self, events: list[SessionEvent], messages: Sequence[ModelMessage]) -> list[str]:
        """What the turn had taken in before hz was cut off in it, as far as its kept part lacks the words."""
        if self._looked:
            return []
        self._looked = True
        begun = next((e.seq for e in events if e.kind == "interactive.started" and e.key == self._turn), None)
        started = {event.key for event in events if event.kind == "interactive.started"}
        accepted = {event.data.get("message_id"): event for event in events if event.kind == "message.accepted"}
        known, words = _words_in(messages), list[str]()
        for event in events:
            if event.kind != "message.replied" or begun is None or event.seq < begun or event.key in started:
                continue
            with contextlib.suppress(*_UNREADABLE):
                reply = self._crud.read_message(self._session, event)
                message = accepted.get(reply.took_in) if reply.heard_in == self._turn else None
                if message is not None:
                    item = self._crud.read_message(self._session, message)
                    self._hears(item.text)
                    words += [told] if (told := _told(item)) not in known else []
        return words

    def _words(self, accepted: SessionEvent) -> str | None:
        """What the AI is told of the message; None when it has an end or an answer of its own by now."""
        item = self._crud.read_message(self._session, accepted)
        turn = interactive_turn_id(item.id)
        events = self._crud.repository.control_read(self._session).events
        begun = any(event.key == turn and event.kind in _ENDS for event in events)
        if begun or item.status == "expired" or item.attachment_ids or item.pointed:
            return None
        self._hears(item.text)
        return _told(item)

    def _read(self) -> None:
        for key, (event, _) in list(self._asked.items()):
            with contextlib.suppress(*_UNREADABLE):  # it stays a message without an end: the next one
                self._end(event)
            del self._asked[key]

    def _end(self, accepted: SessionEvent) -> None:
        """Give the message its end in this turn, unless it has got one meanwhile."""
        item = self._crud.read_message(self._session, accepted)
        repo, turn = self._crud.repository, interactive_turn_id(item.id)
        with repo.control_writer(self._session) as writer:
            if any(event.key == turn and event.kind in _ENDS for event in repo.control_read(self._session).events):
                return
            reply = SessionMessage(
                id="reply-" + hashlib.sha256(item.id.encode()).hexdigest(),
                seq=1,
                turn_id=turn,
                role="assistant",
                text=TAKEN_IN,
                at=datetime.now(UTC),
                heard_in=self._turn,
                took_in=item.id,
            )
            body = immutable_body(writer, "reply", reply.model_dump(mode="json"), control=True)
            data = {"message_id": reply.id, **body.model_dump(mode="json")}
            writer.append("message.replied", key=turn, turn=turn, data=data)
        if self._emit is not None:
            with contextlib.suppress(Exception):  # nobody looks any more: the turn goes on
                self._emit("heard", {"turn": self._turn, "request_id": item.id})


def _told(item: SessionMessage) -> str:
    said = {"role": "user", "at": moment_said(item.at), "text": item.text}
    return "\n".join([line({"role": "system", "text": _MEANWHILE}), line(said)])


def _words_in(messages: Sequence[ModelMessage]) -> str:
    """All that a talk says in the person's place."""
    said = (part.content for each in messages for part in each.parts if isinstance(part, UserPromptPart))
    return "\n".join(text for one in said for text in ([one] if isinstance(one, str) else one) if isinstance(text, str))
