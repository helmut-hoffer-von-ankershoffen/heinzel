"""What a turn is told of the conversation before it: the newest messages that fit, after a summary of the older ones.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._beside",
    "heinzel.modules.heinzel._left_turns",
    "heinzel.modules.heinzel._plain_order",
    "heinzel.modules.heinzel._pointing",
    "heinzel.modules.heinzel._record_index",
    "heinzel.modules.heinzel._summed_ahead",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_done",
    "heinzel.modules.heinzel._turn_stop",
    "heinzel.modules.heinzel._turn_words",
    "heinzel.modules.heinzel._two_places",
    "heinzel.modules.heinzel._unanswered",
]

import contextlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import batched
from typing import TYPE_CHECKING, Any, Self

from pydantic import JsonValue, TypeAdapter, ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._beside import BESIDE, beside_key, kept_beside
from heinzel.modules.heinzel._left_turns import heard
from heinzel.modules.heinzel._plain_order import ASKED_AGAIN
from heinzel.modules.heinzel._pointing import as_told
from heinzel.modules.heinzel._record_index import RecordIndex
from heinzel.modules.heinzel._summed_ahead import THEIR_FILES, in_use
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_done import names_of
from heinzel.modules.heinzel._turn_stop import STOP
from heinzel.modules.heinzel._turn_words import plain, steps_of
from heinzel.modules.heinzel._two_places import said_at
from heinzel.modules.heinzel._unanswered import never_answered

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import SessionMessage

SUMMARY = "interactive.summary"
"""The event that keeps one summary, or says that it failed; older versions pass over it."""
ADDED = "interactive.summary-line"
"""The event that keeps a line of the person's beside the summary, or says that it is gone."""
RUN_BEGAN = "run_of_your_job"
RUN_WROTE = "report_of_that_run"
"""What a later turn is told a job's run is, instead of the person's words and its own."""
_MOST_READ = 160_000
"""How many bytes of older conversation one summary reads at most; the newest of it, when there is more."""
_MOST_FILES = 20
"""So many files of the older part are named beside its summary."""
_MOST_TOOLS = 40
"""How many different tools of an unfinished answer the next turn is told of."""
_UNTOLD: Mapping[str, Any] = {
    "role": "system",
    "text": "Your answer here is left out: it may repeat the person's own data, which this turn may not read.",
}


def _came_before(events: list[SessionEvent], accepted: SessionEvent) -> list[SessionEvent]:
    """Each message before `accepted`, and a later one that an answer before this one has taken in already."""
    ended, stopped = set[str | None](), set[str | None]()
    for event in events:
        if event.kind == "message.replied":
            ended.add(event.key)
        elif event.kind == STOP:
            stopped.add(event.turn)
    heard_early = ended - stopped  # a stopped one was never read
    return [
        event
        for event in events
        if event.kind == "message.accepted"
        and (
            event.seq < accepted.seq
            or (
                event.data.get("when_busy") == "steer"
                and interactive_turn_id(str(event.data.get("message_id"))) in heard_early
            )
        )
    ]


def messages_before(events: list[SessionEvent], accepted: SessionEvent, owner: str) -> list[SessionEvent]:
    """Each message before `accepted` with its reply, or with the record that it was set aside.

    One that came later counts too when an answer before this one has taken it in already (`_steer.py`).

    Raises:
        HeinzelError: If an earlier message still waits for its answer, or a record of it is invalid.
    """
    record, ordered = RecordIndex(events), list[SessionEvent]()
    for incoming in _came_before(events, accepted):
        incoming_id = incoming.data.get("message_id")
        if not isinstance(incoming_id, str):
            msg = "An earlier accepted message has an invalid identity"
            raise HeinzelError(msg)
        of_it = record.keyed(interactive_turn_id(incoming_id))
        prior_reply = next((event for event in of_it if event.kind == "message.replied"), None)
        if prior_reply is None:
            if never_answered(incoming):
                continue  # no turn ever begins for it, so it must not hold up what the person writes
            abandoned = [e for e in of_it if e.kind == "interactive.abandoned"]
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
                            and not any(e.kind == "interactive.started" for e in of_it)
                        )
                        or (
                            abandoned[0].data.get("unstarted") is not True
                            and any(
                                e.kind == "interactive.started"
                                and e.seq < abandoned[0].seq
                                and e.data.get("message_id") == incoming_id
                                for e in of_it
                            )
                        )
                    )
                ):
                    msg = "An earlier turn has an invalid resolution record"
                    raise HeinzelError(msg)
                ordered.extend((incoming, abandoned[0]))
                continue
            if any(event.kind == "interactive.started" for event in of_it):
                msg = "An earlier started turn has an uncertain outcome and must be inspected first"
            else:
                msg = "An earlier message has no answer yet. Try it again or leave it, and this one goes on"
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
    since: str = ""
    until: str = ""
    files: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Summary:
    """What an AI wrote down of the conversation up to `through`; as little to be trusted as the messages themselves."""

    text: str
    through: int
    messages: int
    incomplete: bool = False
    added: tuple[str, ...] = ()
    """What the person said is missing in it, in their own words."""
    since: str = ""
    until: str = ""
    """The first and the last day it covers, as 2026-12-24; hz writes them, not the AI."""
    files: tuple[str, ...] = ()
    """The ids of the newest files the person gave in what it covers: without the messages nobody would name them."""

    @classmethod
    def within(cls, room: int, text: str, older: Older) -> Self:
        """A summary of `older` that takes at most `room` bytes; one written longer is cut at its end and says so."""
        cut, kept = _size(text) > room, text
        while kept and _size(text) > room:  # with no room at all it ends at nothing
            kept = kept[: len(kept) * 9 // 10]
            text = f"{kept.rstrip()}…" if kept else ""
        incomplete = older.incomplete or cut
        return cls(
            text, older.through, older.messages, incomplete, since=older.since, until=older.until, files=older.files
        )

    def entry(self) -> dict[str, Any]:
        """How the next turns are told of it: as data in the conversation, never as a word of hz."""
        note: dict[str, Any] = {"some_messages_missing": True} if self.incomplete else {}
        if self.added:
            note["the_person_added"] = list(self.added)
        if self.since:
            note["days"] = self.since if self.since == self.until else f"{self.since} to {self.until}"
        if self.files:
            note[THEIR_FILES] = list(self.files)
        return {"role": "summary_of_older_messages", "text": self.text, "messages": self.messages, **note}

    def body(self) -> dict[str, JsonValue]:
        """How it is kept."""
        return {
            "text": self.text,
            "through": self.through,
            "messages": self.messages,
            "incomplete": self.incomplete,
            "since": self.since,
            "until": self.until,
            "files": list(self.files),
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
    held: tuple[SessionEvent, ...] = ()
    """The messages the last entries are, in their order."""


def answered(messages: Iterable[SessionEvent]) -> frozenset[str]:
    """The turns whose answers are among `messages`."""
    return frozenset(event.key for event in messages if event.kind == "message.replied" and event.key)


def without(messages: list[SessionEvent], turns: frozenset[str]) -> list[SessionEvent]:
    """The `messages` before a turn, each with its answer, but no exchange of `turns`."""
    return [event for pair in batched(messages, 2, strict=True) if pair[1].key not in turns for event in pair]


def kept_summary(crud: "SessionCrud", session_id: str, events: list[SessionEvent]) -> Summary | None:
    """The newest summary of this conversation that can still be read."""
    for event in reversed(events):
        if not in_use(event):
            continue
        with contextlib.suppress(HeinzelError, OSError, TypeError, KeyError, ValidationError):
            added = tuple(text for _, text in lines_added(crud, session_id, events))
            return replace(_KEPT.validate_python(crud.read_body(session_id, event)), added=added)
    return None


def lines_added(crud: "SessionCrud", session_id: str, events: list[SessionEvent]) -> list[tuple[str, str]]:
    """The lines the person keeps with the summary, each with its id, oldest first."""
    lines: dict[str, str] = {}
    for event in events:
        if event.kind != ADDED or event.key is None:
            continue
        if isinstance(gone := event.data.get("gone"), str):
            lines.pop(gone, None)
            continue
        with contextlib.suppress(HeinzelError, OSError):
            lines[event.key] = str(crud.read_body(session_id, event))
    return list(lines.items())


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
    record, history, held = RecordIndex(events), list[dict[str, Any]](), list[SessionEvent]()
    remaining = room - (_size(summary.entry()) if summary is not None else 0)
    omitted = left_out = False
    for previous_event in reversed(_after(earlier, summary)):
        answer_untold = previous_event.kind == "message.replied" and previous_event.key in untold
        entry = dict(_UNTOLD) if answer_untold else _entry(crud, session_id, record, previous_event)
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
    return Told(history, summary, left_out and not untold, answered(held) - untold, tuple(reversed(held)))


def beside_the_lines(room: int, summary: Summary | None) -> int:
    """What is left of the `room` for a talk and its summary beside the lines the person added."""
    return room if summary is None or not summary.added else max(0, room - _size(list(summary.added)))


def older_part(  # noqa: PLR0913, PLR0917 - one conversation and its bound
    crud: "SessionCrud",
    session_id: str,
    events: list[SessionEvent],
    earlier: list[SessionEvent],
    room: int,
    summary: Summary | None,
) -> Older | None:
    """What a new summary covers: all but the newest exchanges that fill half the room; None when that is nothing.

    Half, so that the next summary is due only when the conversation has grown by about as much again. The lines the
    person added go along with the next summary too, so it is half of what they leave.
    """
    room = beside_the_lines(room, summary)
    record, exchanges = RecordIndex(events), list(batched(_after(earlier, summary), 2, strict=True))
    sizes = 0
    kept = 0
    for exchange in reversed(exchanges):
        sizes += sum(_size(entry) for entry in _entries(crud, session_id, record, exchange))
        if kept and sizes > room // 2:
            break
        kept += 1
    covered = exchanges[: len(exchanges) - kept]
    if not covered:
        return None
    entries: list[dict[str, Any]] = []
    messages = read = 0
    for exchange in reversed(covered):
        told = _entries(crud, session_id, record, exchange)
        read += sum(_size(entry) for entry in told)
        if read > _MOST_READ and entries:
            break
        entries = [*told, *entries]
        messages += 1
    before = summary.messages if summary is not None else 0
    return Older(
        [{name: value for name, value in entry.items() if name != BESIDE} for entry in entries],
        min(covered[-1][0].seq, _waiting(events) - 1),
        before + 2 * len(covered),
        messages < len(covered) or (summary is not None and summary.incomplete),
        summary.since if summary is not None and summary.since else _day(covered[0][0]),
        _day(covered[-1][0]),
        _files_of(covered, summary),
    )


def _waiting(events: list[SessionEvent]) -> int:
    """The place of the first message without an end: one behind it may have been heard before it, and be older talk."""
    ended = {event.key for event in events if event.kind in {"message.replied", "interactive.abandoned"}}
    asked = (event for event in events if event.kind == "message.accepted")
    turns = ((event.seq, interactive_turn_id(str(event.data.get("message_id")))) for event in asked)
    return next((seq for seq, turn in turns if turn not in ended), events[-1].seq + 1)


def _day(event: SessionEvent) -> str:
    return event.ts.astimezone().date().isoformat()


def _files_of(covered: Iterable[tuple[SessionEvent, ...]], summary: Summary | None) -> tuple[str, ...]:
    """The newest files that were given in the `covered` exchanges and in what the last `summary` covers."""
    found = list(summary.files) if summary is not None else list[str]()
    for asked, *_ in covered:
        given = asked.data.get("things")
        found += [each for each in given if isinstance(each, str)] if isinstance(given, list) else []
    return tuple(dict.fromkeys(reversed(found)))[:_MOST_FILES][::-1]


def _after(earlier: list[SessionEvent], summary: Summary | None) -> list[SessionEvent]:
    """The exchanges behind the summary. A reply may be recorded after the next message came, so pairs stay pairs."""
    if summary is None:
        return earlier
    pairs = batched(earlier, 2, strict=True)
    return [event for pair in pairs if pair[0].seq > summary.through for event in pair]


def _entries(
    crud: "SessionCrud", session_id: str, record: RecordIndex, exchange: Iterable[SessionEvent]
) -> list[dict[str, Any]]:
    told = (_entry(crud, session_id, record, event) for event in exchange)
    return [entry for entry in told if entry is not None]


def _entry(crud: "SessionCrud", session_id: str, record: RecordIndex, event: SessionEvent) -> dict[str, Any] | None:
    """One earlier message as the model is told of it; None when its words are no longer kept."""
    if event.kind == "interactive.abandoned":
        return {"role": "system", "text": heard(event, record.of_turn(event.key))}
    item = crud.read_message(session_id, event)
    if item.status == "expired":
        return None
    # Nobody said these: what a run nobody watched was told and wrote is data, and may hold a stranger's words.
    role = (
        {"user": RUN_BEGAN, "assistant": RUN_WROTE}.get(item.role, item.role) if _of_a_run(event, record) else item.role
    )
    said = {"at": said_at(item.at, event.data)} if event.kind == "message.accepted" else {}
    given: dict[str, Any] = {"things": item.attachment_ids} if item.attachment_ids else {}
    if event.kind == "message.accepted":
        given |= kept_beside(crud, session_id, record.keyed(beside_key(event.key or "")), event.key)
    # An hz that updated itself may still hold the message class from before there was an `@` (ADR 0180).
    if pointed := getattr(item, "pointed", None):
        given["pointed"] = as_told(pointed)
    return {"role": role, **said, "text": item.text, **given, **_how_it_ended(item, record)}


def entry_of(crud: "SessionCrud", session: str, record: RecordIndex, event: SessionEvent) -> dict[str, Any] | None:
    """One message as a later turn is told of it, for a person who reads that."""
    return _entry(crud, session, record, event)


def _of_a_run(event: SessionEvent, record: RecordIndex) -> bool:
    """Whether the message is the line of a job's run, or its report."""
    request: object = (event.key or "").removeprefix("message-")
    if event.kind != "message.accepted":  # a report, by the start of its turn
        begun = (e for e in record.keyed(event.key) if e.kind == "interactive.started")
        request = next((e.data.get("message_id") for e in begun), None)
    return isinstance(request, str) and any(each.kind == "job.started" for each in record.keyed(request))


def characters_in(room: int, sample: Iterable[str]) -> int:
    """How many characters in the script of `sample` fit into `room` bytes of JSON, where most scripts take six each."""
    texts = [text for text in sample if text]
    written = sum(len(text) for text in texts)
    return room * written // sum(_size(text) for text in texts) if written else room


def _size(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=True).encode()) + 2


def _how_it_ended(reply: "SessionMessage", record: RecordIndex) -> dict[str, Any]:
    """That an answer ended early, and what it had already done.

    So half a sentence is not taken for the Heinzel's word, and "Go on" need not begin anew. Of one that ended well it
    says which steps were taken for it: without them a small model reads “I asked all three” as something it made up,
    takes it back, and does nothing more (ADR 0239).
    It is data of its own beside the answer's text, never a sentence to the model: hz's names of the tools, how each
    ended and what it made. What a tool answered is not repeated here.
    """
    # An hz that updated itself may still hold the message class from before an answer could end early (ADR 0180).
    ending = getattr(reply, "ending", None)
    if ending is None:
        return _done_for(reply, record)
    own: Sequence[SessionEvent] = record.of_turn(reply.turn_id) if reply.turn_id is not None else []
    counted = Counter(steps_of(own, reply.turn_id) if reply.turn_id is not None else [])
    names = names_of(own, reply.turn_id) if reply.turn_id is not None else {}
    steps = [
        {
            "tool": name,
            "result": status,
            "times": times,
            **({"made": names[name][-_MOST_TOOLS:]} if status == "completed" and name in names else {}),
        }
        for (name, status), times in counted.items()
    ]
    return {"ended_early": ending, **({"steps_already_made": steps[:_MOST_TOOLS]} if steps else {})}


def _done_for(reply: "SessionMessage", record: RecordIndex) -> dict[str, Any]:
    """The finished steps of an answer that ended well, in hz's words and by name only; nothing when it took none."""
    if reply.role != "assistant" or reply.turn_id is None:
        return {}
    done = [
        name
        for name, status in steps_of(record.of_turn(reply.turn_id), reply.turn_id)
        if status == "completed" and name != ASKED_AGAIN
    ]
    return {"done_for_it": [plain(name, done=True) for name in dict.fromkeys(done)][:_MOST_TOOLS]} if done else {}


_KEPT = TypeAdapter(Summary)
