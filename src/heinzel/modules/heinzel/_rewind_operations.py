"""Take a talk back to before one of your messages, and take that back (ADR 0242).

Only its person does it, never an agent: a Heinzel that could make its person's talk forget would hide what it said.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._left_turns",
    "heinzel.modules.heinzel._never_answered",
    "heinzel.modules.heinzel._rewind",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_words",
]

import contextlib
import secrets
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module, SessionEvent
from heinzel.kernel import McpChatSessions
from heinzel.modules.heinzel._job_operations import owner_only
from heinzel.modules.heinzel._job_reader import for_its_reader
from heinzel.modules.heinzel._left_turns import tools_called
from heinzel.modules.heinzel._never_answered import answerable
from heinzel.modules.heinzel._point_models import Pointed
from heinzel.modules.heinzel._rewind import BACK, REWOUND, gone, last_rewind, rewinds
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.modules.heinzel._thing_models import Added
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_words import plain, steps_of
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.spec._run_changes import Card, CardState

    type Cards = tuple[Sequence[Card], bool]
    """What can be read of them, and whether some can't."""

HEADS: Final = frozenset({"cli", "web", "api-private"})
Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]
_ENDS: Final = frozenset({"message.replied", "interactive.abandoned"})
_NAMED: Final = 6
"""So many different steps that did something are named; of what went out after a yes nothing is left out."""
_AFTER_A_YES: Final["dict[CardState, str]"] = {
    "done": "After your yes: {what}",
    "pressed": "After your yes, being done now: {what}",
    "unknown": "Nobody knows whether this was done: {what}",
}
"""The cards that stay done or may be, whatever goes; the others did nothing."""
_NO_CARDS: Final = "What came of your cards can't be read now"
_SOME_CARDS: Final = "What came of some of your cards can't be read now"
_BUSY: Final = "A message here still waits for its answer. Stop it first, then go back"


class Rewound(BaseModel):
    """How a talk stands after going back, or how it would."""

    session_id: SessionId = Field(description="The Heinzel.")
    rewind_id: str = Field(default="", description="What `undo-rewind` takes; empty while nothing has gone.")
    messages: int = Field(ge=0, description="How many messages of both no longer count.")
    exchanges: int = Field(ge=0, description="How many questions these were, each with its answer.")
    done: list[str] = Field(
        default_factory=list[str],
        description="What the Heinzel did since, in plain words, also after a yes on a card. It stays done.",
    )
    text: str = Field(default="", description="The words of the message, to change and send again.")
    things: list[Added] = Field(default_factory=list[Added], description="The files that went along with it.")
    pointed: list[Pointed] = Field(default_factory=list[Pointed], description="What its words point at with an @.")


class Rewinds:
    """Going back in the talk of one Heinzel."""

    def __init__(self, crud: SessionCrud, session: str, cards: "Callable[[], Cards] | None" = None) -> None:
        """`cards`: reads what the Heinzel left for a press, what became of it, and whether some can't be read."""
        self._crud, self._session, self._read_cards = crud, session, cards
        self._cards: Cards | None = ((), False)
        """As they stood before anything was locked; None: nobody can read them."""

    def _events(self) -> list[SessionEvent]:
        return self._crud.repository.control_read(self._session).events

    def to(self, message_id: str, *, look: bool, seen: int | None = None) -> Rewound:
        """Go back to before this message; `look`: only say what would go.

        Raises:
            HeinzelError: If there is no such message of the person's, an answer is on its way, the Heinzel is retired,
                or more would go than the `seen` number of messages.
        """
        self._look_at_cards()
        if look:
            return self._goes(self._events(), message_id)[0]
        with self._crud.repository.control_writer(self._session) as writer:
            events = self._events()
            if (last := last_rewind(events)) is not None and _first(events, last.start) == message_id:
                return self._told(events, last.key)  # an answer that was lost: it has gone already
            goes, start, keeps = self._goes(events, message_id)
            if seen is not None and seen != goes.messages:
                msg = "Something new was said meanwhile. Look again before you go back"
                raise HeinzelError(msg)
            key = f"rewind-{secrets.token_hex(8)}"
            writer.append(REWOUND, key=key, data={"start": start, **({"keeps": [*keeps]} if keeps else {})})
        return goes.model_copy(update={"rewind_id": key})

    def undo(self, rewind_id: str) -> None:
        """Let the part count again.

        Raises:
            HeinzelError: If the talk has gone on since, or this is not the last time somebody went back.
        """
        with self._crud.repository.control_writer(self._session) as writer:
            events = self._events()
            if any(event.kind == BACK and event.data.get("rewind") == rewind_id for event in events):
                return
            last = last_rewind(events)
            if last is None or last.key != rewind_id:
                msg = "You have written something new since, so this can't be taken back any more"
                raise HeinzelError(msg)
            writer.append(BACK, key=f"{rewind_id}-undone", data={"rewind": rewind_id})

    def _look_at_cards(self) -> None:
        self._cards = None
        with contextlib.suppress(HeinzelError, OSError):
            self._cards = self._read_cards() if self._read_cards is not None else ((), False)

    def _goes(self, events: list[SessionEvent], message_id: str) -> tuple[Rewound, int, list[str]]:
        told = answerable(self._crud, self._session, events)
        asked = [event for event in told if event.kind == "message.accepted"]
        target = next((event for event in asked if event.data.get("message_id") == message_id), None)
        if target is None or target.data.get("origin") == "daemon" or message_id.startswith("run-"):
            msg = "This chat has no such message of yours"
            raise HeinzelError(msg)
        if is_retired(events):
            msg = "This Heinzel is retired; restore it to chat with it again"
            raise HeinzelError(msg)
        ended = {event.key for event in told if event.kind in _ENDS}
        if any(interactive_turn_id(str(event.data.get("message_id"))) not in ended for event in asked):
            raise HeinzelError(_BUSY)
        first, taken = self._first_of(told, asked, target)
        # Taken in by an answer that stays: its words are in that answer, so it belongs there.
        before = {interactive_turn_id(str(e.data.get("message_id"))) for e in asked if e.seq < first.seq}
        keeps = [message for message, turn in taken.items() if turn in before]
        after = [e for e in asked if first.seq <= e.seq and e.data.get("message_id") not in keeps]
        both = [first, target] if first is not target else [target]
        return self._look(events, told, after, both), first.seq, keeps

    def _first_of(
        self, told: Sequence[SessionEvent], asked: Sequence[SessionEvent], target: SessionEvent
    ) -> tuple[SessionEvent, dict[str, str]]:
        """Where the talk is cut, and which later message was taken in by which turn.

        Words sent while an answer was being written may be part of the question that one answers: both go together.
        """
        steers = {str(e.data.get("message_id")) for e in asked if e.data.get("when_busy") == "steer"}
        turns = {interactive_turn_id(message): message for message in steers}
        taken = dict[str, str]()
        for event in told:
            if event.kind == "message.replied" and event.key in turns:
                heard = self._crud.read_message(self._session, event).heard_in
                if heard is not None:
                    taken[turns[event.key]] = heard
        turn = taken.get(str(target.data.get("message_id")))
        its = next((e for e in asked if interactive_turn_id(str(e.data.get("message_id"))) == turn), target)
        return (its if its.seq < target.seq else target), taken

    def _look(
        self,
        events: list[SessionEvent],
        told: Sequence[SessionEvent],
        after: Sequence[SessionEvent],
        both: Sequence[SessionEvent],
    ) -> Rewound:
        turns = [interactive_turn_id(str(event.data.get("message_id"))) for event in after]
        replies = [event for event in told if event.kind == "message.replied" and event.key in set(turns)]
        # hz's own short answer to words an answer took in is no message to anybody.
        spoken = sum(self._crud.read_message(self._session, event).took_in is None for event in replies)
        found = for_its_reader(self._crud, self._session, events, both)
        return Rewound(
            session_id=self._session,
            messages=len(after) + spoken,
            exchanges=len(after),
            done=[*self._pressed_since(both[0].ts), *done_in(events, turns)],
            text="\n\n".join(message.text for message in found if message.status != "expired"),
            things=[thing for message in found for thing in message.things if thing.here],
            pointed=[each for message in found for each in message.pointed],
        )

    def _pressed_since(self, start: datetime) -> list[str]:
        """What a yes on a card has done since, also on a card from before, and what may have been done."""
        if self._cards is None:  # said, for the person is about to go by it
            return [_NO_CARDS]
        cards, left_out = self._cards
        since = (card for card in cards if (card.decided or card.proposed) >= start)
        named = Counter(_AFTER_A_YES[card.state].format(what=card.what) for card in since if card.state in _AFTER_A_YES)
        said = [what if times == 1 else f"{what} ({times} times)" for what, times in named.items()]
        return [*said, _SOME_CARDS] if left_out else said

    def _told(self, events: list[SessionEvent], key: str) -> Rewound:
        out = gone(events)
        one = next(each for each in rewinds(events) if each.key == key)
        its = [e for e in events if e.seq in out and e.seq >= one.start]
        after = [event for event in its if event.kind == "message.accepted"]
        return self._look(events, its, after, after[:1]).model_copy(update={"rewind_id": key})


def _first(events: Sequence[SessionEvent], start: int) -> object:
    return next((e.data.get("message_id") for e in events if e.seq == start), None)


def done_in(events: Sequence[SessionEvent], turns: Sequence[str], most: int | None = _NAMED) -> list[str]:
    """What was done in these turns and stays, in plain words; what only looked is left out."""
    names = dict[str, None]()
    for turn in turns:
        own = [event for event in events if event.turn == turn]
        changed = set(tools_called(own, turn))
        names |= dict.fromkeys(name for name, how in steps_of(own, turn) if how == "completed" and name in changed)
    return list(dict.fromkeys(plain(name, done=True) for name in names))[:most]


def _cards_of(kernel: Kernel, session: str) -> "Cards":
    if not kernel.provides(McpChatSessions):
        return (), False
    return kernel.resolve(McpChatSessions).readable_cards(session)


def cards_left_out(kernel: Kernel, session: str) -> bool:
    """Whether a card of this Heinzel may be missing from what a person is told, for its file can't be read now."""
    try:
        return _cards_of(kernel, session)[1]
    except (HeinzelError, OSError):
        return True


def register_rewind_operations(module: Module) -> None:
    """Declare going back, and taking that back; no agent has either."""

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def rewind_chat(  # noqa: PLR0913, PLR0917 - whose talk, to where, and what the person has seen
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        message_id: Annotated[RequestId, Field(description="The message of yours before which the chat goes on.")],
        dry_run: Annotated[bool, Field(description="Only show what would go.")] = False,
        seen: Annotated[
            int | None,
            Field(ge=1, description="How many messages you saw go; refused when there are more or fewer by now."),
        ] = None,
    ) -> Rewound:
        """Take a chat back to before one of your messages; the Heinzel no longer knows what came after.

        Nothing is erased, and what the Heinzel did stays done.
        """
        owner_only(current)
        back = Rewinds(service, session_id, lambda: _cards_of(kernel, session_id))
        return back.to(message_id, look=dry_run, seen=seen)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def undo_rewind(
        service: SessionCrud,
        current: CurrentUser,
        session_id: Identity,
        rewind_id: Annotated[
            str, Field(pattern=r"^rewind-[0-9a-f]{16}$", description="The time you went back, as its answer names it.")
        ],
    ) -> Rewound:
        """Let the part of a chat count again that you went back from; only until you write something new."""
        owner_only(current)
        Rewinds(service, session_id).undo(rewind_id)
        return Rewound(session_id=session_id, messages=0, exchanges=0)


__all__ = ["Rewinds", "Rewound", "cards_left_out", "done_in", "register_rewind_operations"]
