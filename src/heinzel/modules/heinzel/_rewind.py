"""A person takes a talk back to before one of their messages, and that again (ADR 0242).

Nothing is erased: one line in the journal says from which message on the talk no longer counts, and a later one may
take that line back. Everything the AI hears, a search finds and a person reads goes by `still_told`; what the Heinzel
did stays done, and what it cost stays counted, for both go by the journal itself.

A summary stands for messages by their place in the journal. One that was written while a part counted that no longer
does, or the other way round, may repeat the wrong talk, so it is passed over (`_stale`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._beside",
    "heinzel.modules.heinzel._message_page",
    "heinzel.modules.heinzel._rewind_models",
    "heinzel.modules.heinzel._turn_activity",
]

import contextlib
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._beside import beside_key
from heinzel.modules.heinzel._message_page import INVALID_CURSOR, SearchJumpCursor, message_page
from heinzel.modules.heinzel._rewind_models import AwayTime, RewoundTalk
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._message_page import Around, Cursor, MessagePage
    from heinzel.modules.heinzel._session_crud import SessionCrud

REWOUND: Final = "talk.rewound"
"""From the message at `start` on the talk no longer counts, up to this line."""
BACK: Final = "talk.rewind-undone"
"""The line named by `rewind` no longer holds."""
KNEW: Final = "rewound"
"""Beside a summary: the lines that held when it was written."""
_SAID: Final = frozenset({"message.accepted", "message.replied", "agent.schedule-failed", "draft.workflow-message"})
_SUMMARY: Final = "interactive.summary"


@dataclass(frozen=True, slots=True)
class Rewind:
    """One line that holds."""

    key: str
    start: int
    """The place of the first message that no longer counts."""
    at: int
    """The place of the line itself: what came behind it counts."""
    keeps: frozenset[str] = frozenset()
    """Messages behind `start` that an answer before it had taken in; they belong to that one."""


def _rewind(event: SessionEvent) -> Rewind | None:
    start, keeps = event.data.get("start"), event.data.get("keeps")
    if event.key is None or type(start) is not int:
        return None
    return Rewind(event.key, start, event.seq, frozenset(map(str, keeps)) if isinstance(keeps, list) else frozenset())


def rewinds(events: Iterable[SessionEvent]) -> list[Rewind]:
    """Those that hold, the oldest first."""
    found = dict[str, Rewind]()
    for event in events:
        if event.kind == REWOUND and (one := _rewind(event)) is not None:
            found[one.key] = one
        elif event.kind == BACK:
            found.pop(str(event.data.get("rewind")), None)
    return list(found.values())


def gone(events: Sequence[SessionEvent]) -> frozenset[int]:
    """The places of the messages and answers that no longer count."""
    holds = rewinds(events)
    if not holds:
        return frozenset()
    found, asked = set[int](), dict[str, bool]()
    for event in events:
        if event.kind not in _SAID:
            continue
        message = str(event.data.get("message_id"))
        out = any(one.start <= event.seq < one.at and message not in one.keeps for one in holds)
        if event.kind == "message.accepted":
            asked[interactive_turn_id(message)] = out
        elif event.kind == "message.replied" and event.key is not None:
            out = asked.get(event.key, out)  # an answer goes with its question, wherever it was written down
        if out:
            found.add(event.seq)
    return frozenset(found)


def said_still(events: Sequence[SessionEvent]) -> Sequence[SessionEvent]:
    """The events without the messages and answers that no longer count, and without what hz said beside them."""
    if not any(event.kind == REWOUND for event in events):
        return events
    out = gone(events)
    beside = {beside_key(each.key or "") for each in events if each.seq in out and each.kind == "message.accepted"}
    return [each for each in events if each.seq not in out and (not beside or each.key not in beside)]


def page_still_said(
    session: str, events: Sequence[SessionEvent], kinds: Collection[str], place: "Cursor | Around | None", limit: int
) -> "MessagePage":
    """The page of what counts, of these `kinds`, that `place` leads to; without one its end.

    Raises:
        HeinzelError: If a search found the place before its person went back from it.
    """
    visible = [event for event in said_still(events) if event.kind in kinds]
    if isinstance(place, SearchJumpCursor) and all(event.seq != place.target for event in visible):
        raise HeinzelError(INVALID_CURSOR)
    return message_page(session, visible, place, limit)


def still_told(crud: "SessionCrud", session: str, events: list[SessionEvent]) -> list[SessionEvent]:
    """What of the journal counts for the next answer: `said_still`, and no summary that stands for another talk."""
    if not any(event.kind == REWOUND for event in events):
        return events
    starts = {one.key: one.start for event in events if event.kind == REWOUND and (one := _rewind(event)) is not None}
    holds = {one.key for one in rewinds(events)}
    return [
        event
        for event in said_still(events)
        if event.kind != _SUMMARY or not _stale(crud, session, event, starts, holds)
    ]


def _stale(crud: "SessionCrud", session: str, event: SessionEvent, starts: dict[str, int], holds: set[str]) -> bool:
    """Whether a summary reaches into a part that counted then and doesn't now, or the other way round."""
    knew = event.data.get(KNEW)
    first = min(
        (starts[key] for key in holds ^ set(map(str, knew if isinstance(knew, list) else [])) if key in starts),
        default=None,
    )
    if first is None or event.data.get("failed") is True:
        return False
    with contextlib.suppress(HeinzelError, OSError):
        through = cast("dict[str, Any]", crud.read_body(session, event)).get("through")
        return type(through) is not int or through >= first
    return False  # nobody can read it any more, so nobody goes by it


def known_by(events: Iterable[SessionEvent]) -> "dict[str, JsonValue]":
    """What a summary of these events says of the lines that hold; nothing when there is none."""
    holds: list[JsonValue] = [one.key for one in rewinds(events)]
    return {KNEW: holds} if holds else {}


def rewound_talk(events: Sequence[SessionEvent]) -> RewoundTalk | None:
    """What the page of a talk is told; None while all of it counts."""
    holds = rewinds(events)
    if not holds:
        return None
    when = {event.seq: event.ts for event in events}
    last = last_rewind(events)
    return RewoundTalk(
        rewind_id=last.key if last is not None else None,
        away=[AwayTime(since=when[one.start], until=when[one.at]) for one in holds if one.start in when],
    )


def last_rewind(events: Sequence[SessionEvent]) -> Rewind | None:
    """The line that can be taken back: the newest one, as long as its person has written nothing behind it."""
    last = max(rewinds(events), key=lambda one: one.at, default=None)
    if last is None:
        return None
    wrote = any(e.kind == "message.accepted" and e.data.get("origin") != "daemon" and e.seq > last.at for e in events)
    return None if wrote else last


__all__ = [
    "BACK",
    "KNEW",
    "REWOUND",
    "Rewind",
    "gone",
    "known_by",
    "last_rewind",
    "page_still_said",
    "rewinds",
    "rewound_talk",
    "said_still",
    "still_told",
]
