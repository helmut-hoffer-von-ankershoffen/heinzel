"""What a turn is told of the conversation before it: the newest messages that fit, after a summary of the older ones.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._left_turns",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_words",
    "heinzel.modules.heinzel._unanswered",
]

import contextlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import batched
from typing import TYPE_CHECKING, Any, Self

from pydantic import JsonValue, TypeAdapter, ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._left_turns import heard
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_words import steps_of
from heinzel.modules.heinzel._unanswered import never_answered

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import SessionMessage

SUMMARY = "interactive.summary"
"""The event that keeps one summary, or says that it failed; older versions pass over it."""
RUN_BEGAN = "run_of_your_job"
RUN_WROTE = "report_of_that_run"
"""What a later turn is told a job's run is, instead of the person's words and its own."""
_MOST_READ = 96_000
"""How many bytes of older conversation one summary reads at most; the newest of it, when there is more."""
_MOST_TOOLS = 40
"""How many different tools of an unfinished answer the next turn is told of."""
_UNTOLD: Mapping[str, Any] = {
    "role": "system",
    "text": "Your answer here is left out: it may repeat the person's own data, which this turn may not read.",
}


def messages_before(events: list[SessionEvent], accepted: SessionEvent, owner: str) -> list[SessionEvent]:
    """Each message before `accepted` with its reply, or with the record that it was set aside.

    Raises:
        HeinzelError: If an earlier message still waits for its answer, or a record of it is invalid.
    """
    earlier = [event for event in events if event.kind == "message.accepted" and event.seq < accepted.seq]
    ordered: list[SessionEvent] = []
    for incoming in earlier:
        incoming_id = incoming.data.get("message_id")
        if not isinstance(incoming_id, str):
            msg = "An earlier accepted message has an invalid identity"
            raise HeinzelError(msg)
        prior_reply = next(
            (
                event
                for event in events
                if event.kind == "message.replied" and event.key == interactive_turn_id(incoming_id)
            ),
            None,
        )
        if prior_reply is None:
            if never_answered(incoming):
                continue  # no turn ever begins for it, so it must not hold up what the person writes
            abandoned = [
                e for e in events if e.kind == "interactive.abandoned" and e.key == interactive_turn_id(incoming_id)
            ]
            if abandoned:
                if (
                    len(abandoned) != 1
                    or abandoned[0].data.get("message_id") != incoming_id
                    or abandoned[0].data.get("owner") != owner
                    or abandoned[0].data.get("origin") not in {"cli", "api-bearer", "web-session", "web-device"}
                    or not (
                        (
                            abandoned[0].data.get("unstarted") is True
                            and (
                                incoming.data.get("origin") == "daemon"
                                or (
                                    incoming.data.get("origin") in {"cli", "api-bearer", "web-session", "web-device"}
                                    and abandoned[0].data.get("expired_input") is True
                                )
                            )
                            and abandoned[0].seq > incoming.seq
                            and not any(
                                e.kind == "interactive.started" and e.key == interactive_turn_id(incoming_id)
                                for e in events
                            )
                        )
                        or (
                            abandoned[0].data.get("unstarted") is not True
                            and any(
                                e.kind == "interactive.started"
                                and e.key == interactive_turn_id(incoming_id)
                                and e.seq < abandoned[0].seq
                                and e.data.get("message_id") == incoming_id
                                for e in events
                            )
                        )
                    )
                ):
                    msg = "An earlier turn has an invalid resolution record"
                    raise HeinzelError(msg)
                ordered.extend((incoming, abandoned[0]))
                continue
            if any(
                event.kind == "interactive.started" and event.key == interactive_turn_id(incoming_id)
                for event in events
            ):
                msg = "An earlier started turn has an uncertain outcome and must be inspected first"
            else:
                msg = "An earlier accepted message must finish or be resolved first"
            raise HeinzelError(msg)
        ordered.extend((incoming, prior_reply))
    return ordered


@dataclass(frozen=True, slots=True)
class Older:
    """The exchanges a new summary covers: what the AI reads of them, oldest first."""

    entries: list[dict[str, Any]]
    through: int
    """The journal position of the last covered message of the person."""
    messages: int
    incomplete: bool
    """Whether the oldest ones were too many to read at once and are in no summary."""


@dataclass(frozen=True, slots=True)
class Summary:
    """What an AI wrote down of the conversation up to `through`; as little to be trusted as the messages themselves."""

    text: str
    through: int
    messages: int
    incomplete: bool = False

    @classmethod
    def within(cls, room: int, text: str, older: Older) -> Self:
        """A summary of `older` that takes at most `room` bytes; one written longer is cut at its end and says so."""
        cut, kept = _size(text) > room, text
        while kept and _size(text) > room:  # with no room at all it ends at nothing
            kept = kept[: len(kept) * 9 // 10]
            text = f"{kept.rstrip()}…" if kept else ""
        return cls(text, older.through, older.messages, older.incomplete or cut)

    def entry(self) -> dict[str, Any]:
        """How the next turns are told of it: as data in the conversation, never as a word of hz."""
        note = {"some_messages_missing": True} if self.incomplete else {}
        return {"role": "summary_of_older_messages", "text": self.text, "messages": self.messages, **note}

    def body(self) -> dict[str, JsonValue]:
        """How it is kept."""
        return {
            "text": self.text,
            "through": self.through,
            "messages": self.messages,
            "incomplete": self.incomplete,
        }


@dataclass(frozen=True, slots=True)
class Told:
    """What a turn is told of the conversation before it."""

    entries: list[dict[str, Any]]
    summary: Summary | None = None
    left_out: bool = False
    """Whether messages that are in no summary did not fit, and a summary may tell all of them."""
    turns: frozenset[str] = frozenset()
    """The turns whose answers are among the entries."""


def answered(messages: Iterable[SessionEvent]) -> frozenset[str]:
    """The turns whose answers are among `messages`."""
    return frozenset(event.key for event in messages if event.kind == "message.replied" and event.key)


def without(messages: list[SessionEvent], turns: frozenset[str]) -> list[SessionEvent]:
    """The `messages` before a turn, each with its answer, but no exchange of `turns`."""
    return [event for pair in batched(messages, 2, strict=True) if pair[1].key not in turns for event in pair]


def kept_summary(crud: "SessionCrud", session_id: str, events: list[SessionEvent]) -> Summary | None:
    """The newest summary of this conversation that can still be read."""
    for event in reversed(events):
        if event.kind != SUMMARY or event.data.get("failed") is True:
            continue
        with contextlib.suppress(HeinzelError, OSError, TypeError, KeyError, ValidationError):
            return _KEPT.validate_python(crud.read_body(session_id, event))
    return None


def newest_that_fit(  # noqa: PLR0913, PLR0917 - one conversation and its bound
    crud: "SessionCrud",
    session_id: str,
    events: list[SessionEvent],
    earlier: list[SessionEvent],
    room: int,
    summary: Summary | None = None,
    untold: frozenset[str] = frozenset(),
) -> Told:
    """The newest of the earlier messages that fit into `room` bytes of JSON, oldest first, after the `summary`.

    Where the answer of an `untold` turn stood it says so.
    """
    history: list[dict[str, Any]] = []
    held: list[SessionEvent] = []
    remaining = room - (_size(summary.entry()) if summary is not None else 0)
    omitted = left_out = False
    for previous_event in reversed(_after(earlier, summary)):
        answer_untold = previous_event.kind == "message.replied" and previous_event.key in untold
        entry = dict(_UNTOLD) if answer_untold else _entry(crud, session_id, events, previous_event)
        if entry is None:
            omitted = True
            continue
        size = _size(entry)
        if size > remaining:
            omitted = left_out = True
            break
        history.insert(0, entry)
        held.append(previous_event)
        remaining -= size
    if omitted:
        history.insert(0, {"role": "system", "text": "Some earlier conversation is omitted from this turn."})
    if summary is not None:
        history.insert(0, summary.entry())
    return Told(history, summary, left_out and not untold, answered(held) - untold)


def older_part(  # noqa: PLR0913, PLR0917 - one conversation and its bound
    crud: "SessionCrud",
    session_id: str,
    events: list[SessionEvent],
    earlier: list[SessionEvent],
    room: int,
    summary: Summary | None,
) -> Older | None:
    """What a new summary covers: all but the newest exchanges that fill half the room; None when that is nothing.

    Half, so that the next summary is due only when the conversation has grown by about as much again.
    """
    exchanges = list(batched(_after(earlier, summary), 2, strict=True))
    sizes = 0
    kept = 0
    for exchange in reversed(exchanges):
        sizes += sum(_size(entry) for entry in _entries(crud, session_id, events, exchange))
        if kept and sizes > room // 2:
            break
        kept += 1
    covered = exchanges[: len(exchanges) - kept]
    if not covered:
        return None
    entries: list[dict[str, Any]] = []
    messages = read = 0
    for exchange in reversed(covered):
        told = _entries(crud, session_id, events, exchange)
        read += sum(_size(entry) for entry in told)
        if read > _MOST_READ and entries:
            break
        entries = [*told, *entries]
        messages += 1
    before = summary.messages if summary is not None else 0
    return Older(
        entries,
        covered[-1][0].seq,
        before + 2 * len(covered),
        messages < len(covered) or (summary is not None and summary.incomplete),
    )


def _after(earlier: list[SessionEvent], summary: Summary | None) -> list[SessionEvent]:
    """The exchanges behind the summary. A reply may be recorded after the next message came, so pairs stay pairs."""
    if summary is None:
        return earlier
    pairs = batched(earlier, 2, strict=True)
    return [event for pair in pairs if pair[0].seq > summary.through for event in pair]


def _entries(
    crud: "SessionCrud", session_id: str, events: list[SessionEvent], exchange: Iterable[SessionEvent]
) -> list[dict[str, Any]]:
    told = (_entry(crud, session_id, events, event) for event in exchange)
    return [entry for entry in told if entry is not None]


def _entry(
    crud: "SessionCrud", session_id: str, events: list[SessionEvent], event: SessionEvent
) -> dict[str, Any] | None:
    """One earlier message as the model is told of it; None when its words are no longer kept."""
    if event.kind == "interactive.abandoned":
        return {"role": "system", "text": heard(event, events)}
    item = crud.read_message(session_id, event)
    if item.status == "expired":
        return None
    # Nobody said these: what a run nobody watched was told and wrote is data, and may hold a stranger's words.
    role = (
        {"user": RUN_BEGAN, "assistant": RUN_WROTE}.get(item.role, item.role) if _of_a_run(event, events) else item.role
    )
    return {"role": role, "text": item.text, **_how_it_ended(item, events)}


def _of_a_run(event: SessionEvent, events: list[SessionEvent]) -> bool:
    """Whether the message is the line of a job's run, or its report."""
    request: object = (event.key or "").removeprefix("message-")
    if event.kind != "message.accepted":  # a report, by the start of its turn
        begun = (e for e in events if e.kind == "interactive.started" and e.key == event.key)
        request = next((e.data.get("message_id") for e in begun), None)
    return any(each.kind == "job.started" and each.key == request for each in events)


def characters_in(room: int, sample: Iterable[str]) -> int:
    """How many characters in the script of `sample` fit into `room` bytes of JSON, where most scripts take six each."""
    texts = [text for text in sample if text]
    written = sum(len(text) for text in texts)
    return room * written // sum(_size(text) for text in texts) if written else room


def _size(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=True).encode()) + 2


def _how_it_ended(reply: "SessionMessage", events: list[SessionEvent]) -> dict[str, Any]:
    """That an answer ended early, and what it had already done.

    So half a sentence is not taken for the Heinzel's word, and "Go on" need not begin anew.
    It is data of its own beside the answer's text, never a sentence to the model: hz's names of the tools and how each
    ended. What a tool answered is not repeated here.
    """
    # An hz that updated itself may still hold the message class from before an answer could end early (ADR 0180).
    ending = getattr(reply, "ending", None)
    if ending is None:
        return {}
    counted = Counter(steps_of(events, reply.turn_id) if reply.turn_id is not None else [])
    steps = [{"tool": name, "result": status, "times": times} for (name, status), times in counted.items()]
    return {"ended_early": ending, **({"steps_already_made": steps[:_MOST_TOOLS]} if steps else {})}


_KEPT = TypeAdapter(Summary)
