"""A turn that was set aside: what its record says, whether it settles its message, and what the next turn hears.

A file of its own, which no published hz has loaded: one that updates in place finishes on the new files beside its old
modules, and these names are in none of those (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._unanswered",
]

from collections import defaultdict
from collections.abc import Callable, Iterable

from pydantic import JsonValue

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._session_models import SessionMessage
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._unanswered import never_answered

HEADS = frozenset({"cli", "api-bearer", "web-session", "web-device"})
"""Where a person speaks for themselves; only from there a turn is set aside."""
# hz's own typed tools that only read, as a record names them; every other tool says it of itself.
_READS = frozenset(
    {
        "agent:current",
        "connected_read",
        "connected_read_set",
        "deeds:list",
        "heinzel:list",
        "heinzel:read",
        "hz.read",
        "job:list",
        "message:list",
        "note:read",
        "note:search",
        "playbook:list",
        "playbook:preview",
        "profile:current",
        "schedule:current",
        "source-set:current",
        "source:current",
        "tag:list",
        "text.word_count",
        "workspace:list",
        "transcript:read",
        "transcript:search",
        "transcript:timeline",
        "unavailable",
    }
)


def tools_called(events: Iterable[SessionEvent], turn: str) -> list[str]:
    """The tools a turn had asked for, one name for each call, without those that only read.

    A tool says of itself whether it only reads, and the record of the call keeps that (`looks`).
    """
    own = [event for event in events if event.turn == turn]
    looks = {_call(event) for event in own if event.data.get("looks") is True}
    names: list[str] = []
    for event in own:
        name = event.data.get("tool")
        asked = "requested" if event.kind == "interactive.tool" else "completed"
        if (
            event.kind in {"interactive.tool", "interactive.skill-tool"}
            and event.data.get("status") == asked
            and isinstance(name, str)
            and name not in _READS
            and _call(event) not in looks
        ):
            names.append(name)
    return names


def _call(event: SessionEvent) -> str:
    """Which call of its turn this event is about: its key without what became of the call."""
    return (event.key or "").rpartition("-")[0]


def heard(event: SessionEvent, events: Iterable[SessionEvent]) -> str:
    """What the next turn is told about one that was left: whether it ran, and what it may already have done."""
    if event.data.get("withdrawn") is True:
        return "The prior message was left unanswered by the person; nothing was done for it."
    tools = sorted(set(tools_called(events, event.key or "")))
    done = f" It had already asked for these tools, which may have taken effect: {', '.join(tools)}." if tools else ""
    return (
        "The prior message got no answer: its turn was set aside with an uncertain outcome, so nobody knows what of it "
        f"was done; it was not retried.{done} Do nothing of it again unless the person asks for it now."
    )


def leaving(
    request: str, accepted: SessionEvent, starts: list[SessionEvent], expired: Callable[[], bool]
) -> tuple[dict[str, JsonValue], bool]:
    """What the record of a turn being set aside says beside its owner, and whether the turn never started.

    A person's own message that was never answered can be left as an expired one always could. It is recorded as one,
    which every installed version reads, and as `withdrawn`, which tells the two apart.

    Raises:
        HeinzelError: If the request is neither an allowed unstarted turn nor a single recorded start.
    """
    origin = accepted.data.get("origin")
    if starts:
        if len(starts) != 1 or starts[0].data.get("message_id") != request:
            msg = "Only one recorded start of a stopped turn can be set aside"
            raise HeinzelError(msg)
        return {}, False
    if origin == "daemon":
        return {"unstarted": True}, True
    if never_answered(accepted):
        return {"unstarted": True, "withdrawn": True}, True
    if origin not in HEADS:
        msg = "Only a stopped turn, or an unanswered message of your own or of the background service, can be left"
        raise HeinzelError(msg)
    return {"unstarted": True, "expired_input": True, **({} if expired() else {"withdrawn": True})}, True


def left_messages(events: Iterable[SessionEvent], messages: Iterable[SessionMessage]) -> list[str]:
    """Those of a page's accepted messages that were left without an answer."""
    records = list(events)
    replied = {event.key for event in records if event.kind == "message.replied"}
    resolved = [
        event.data.get("message_id")
        for event in records
        if event.kind == "interactive.abandoned"
        or (
            event.kind == "message.accepted"
            and never_answered(event)
            and interactive_turn_id(str(event.data.get("message_id"))) not in replied
        )
    ]
    return [item.id for item in messages if item.role == "user" and item.id in resolved]


def queue_head(events: list[SessionEvent], owner: str) -> SessionEvent | None:
    """Find the earliest unfinished acceptance independently of the current message page.

    Raises:
        HeinzelError: If an accepted message has an invalid identity.
    """
    replies = {e.key for e in events if e.kind == "message.replied"}
    starts: dict[str | None, list[SessionEvent]] = defaultdict(list)
    resolutions: dict[str | None, list[SessionEvent]] = defaultdict(list)
    for event in events:
        if event.kind == "interactive.started":
            starts[event.key].append(event)
        elif event.kind == "interactive.abandoned":
            resolutions[event.key].append(event)
    for accepted in (e for e in events if e.kind == "message.accepted" and not never_answered(e)):
        message_id = accepted.data.get("message_id")
        if not isinstance(message_id, str):
            msg = "An accepted message has an invalid identity"
            raise HeinzelError(msg)
        turn = interactive_turn_id(message_id)
        settled = _settles(accepted, message_id, owner, starts.get(turn, []), resolutions.get(turn, []))
        if turn not in replies and not settled:
            return accepted
    return None


def _settles(
    accepted: SessionEvent,
    message_id: str,
    owner: str,
    starts: list[SessionEvent],
    resolutions: list[SessionEvent],
) -> bool:
    """Check that one owner-bound resolution can advance this accepted message."""
    if len(resolutions) != 1:
        return False
    resolution = resolutions[0]
    if (
        resolution.data.get("message_id") != message_id
        or resolution.data.get("owner") != owner
        or resolution.data.get("origin") not in HEADS
    ):
        return False
    if starts:
        return (
            len(starts) == 1
            and resolution.data.get("unstarted") is not True
            and starts[0].data.get("message_id") == message_id
            and starts[0].seq < resolution.seq
        )
    origin = accepted.data.get("origin")
    return (
        (origin == "daemon" or (origin in HEADS and resolution.data.get("expired_input") is True))
        and resolution.data.get("unstarted") is True
        and accepted.seq < resolution.seq
    )
