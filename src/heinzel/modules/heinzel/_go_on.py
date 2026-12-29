"""An answer goes on by itself after hz was cut off in it, as long as it had only looked (ADR 0157).

A turn that hz was cut off in has a start and no end. What it did before is in the record: every call of a tool, and
whether that tool only reads, as it declares about itself. When all of them only looked, nothing can happen twice, so
the turn is taken up where its last step was kept, at most five times. One call that may have changed something, or
that nobody knows the end of, and the person decides as before.

It goes on when a window of the person asks for the answer again, never without them: a turn reads and acts with the
rights of the person who asks.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._beside",
    "heinzel.modules.heinzel._came_through",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._engine",
    "heinzel.modules.heinzel._left_turns",
    "heinzel.modules.heinzel._turn_stop",
]

import contextlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final, cast

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._beside import as_said
from heinzel.modules.heinzel._came_through import is_from_elsewhere
from heinzel.modules.heinzel._data_journal import READ, STRANGER, place_in
from heinzel.modules.heinzel._engine import WITHOUT_PICTURE, EngineCheckpoint
from heinzel.modules.heinzel._left_turns import tools_called
from heinzel.modules.heinzel._turn_stop import stop_wanted
from heinzel.modules.heinzel._turn_talk import line

if TYPE_CHECKING:
    from pydantic_ai import Conversation

    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._private_data import DataRead

WENT_ON: Final = "interactive.went-on"
"""The control event that says that a turn was taken up again; `time` counts them."""
TIMES: Final = 5
"""How often one turn goes on by itself; an answer that ends hz itself must not do so for ever."""
WITHIN: Final = timedelta(days=1)
"""How long after its last step a turn still goes on: nobody waits for an answer from last week."""
_PAGES: Final = frozenset({"web-session", "web-device"})
"""From here a window waits that asks again as soon as hz is back."""
_ENDS: Final = frozenset({"message.replied", "interactive.abandoned"})
_AGAIN: Final = (
    "hz was restarted while you worked on this. You had only looked things up, so nothing was changed. Go on where you "
    "were; what was cut off you may look up again. Don't speak of the restart."
)
GOES_ON: Final = line({"role": "system", "text": _AGAIN})
"""What a turn hears first when it is taken up."""


def said_again(*heard: str | None) -> str:
    """All that such a turn hears first: that it goes on, and each of these lines that the copy does not keep."""
    return "\n".join([GOES_ON, *map(line, as_said([text for text in heard if text]))])


@dataclass(frozen=True, slots=True)
class Again:
    """How a turn is taken up again: the how-manieth time, and the last numbers its record already has."""

    time: int
    calls: int = 0
    direct: int = 0
    step: int = 0


def goes_on(events: Sequence[SessionEvent], turn: str, now: datetime | None = None) -> Again | None:
    """How `turn`, which nobody works on, is taken up again; None when that is the person's to decide."""
    own = [event for event in events if event.turn == turn]
    starts = [event for event in own if event.kind == "interactive.started"]
    if len(starts) != 1 or any(event.kind in _ENDS and event.key == turn for event in events):
        return None
    message = starts[0].data.get("message_id")
    accepted = next((e for e in events if e.kind == "message.accepted" and e.data.get("message_id") == message), None)
    times = sum(event.kind == WENT_ON for event in own)
    late = (now or datetime.now(UTC)) - own[-1].ts > WITHIN
    if accepted is None or accepted.data.get("origin") not in _PAGES or times >= TIMES or late:
        return None
    if tools_called(own, turn) or stop_wanted(own, turn):
        return None
    return Again(
        times + 1,
        _last(own, rf"{re.escape(turn)}-(\d+)-", but="interactive.checkpoint"),
        _last(own, rf"{re.escape(turn)}-direct-(\d+)-"),
        _last(own, rf"{re.escape(turn)}-(\d+)$", only="interactive.checkpoint"),
    )


def slots_of(turn: str, again: Again | None) -> str:
    """Under which name `turn` takes its slots of the subscription: what it had sent before the restart keeps its."""
    return f"{turn}-{again.time}" if again is not None else turn


def next_time(events: Sequence[SessionEvent], turn: str) -> int | None:
    """Which time it would be that `turn` goes on by itself; None when it doesn't."""
    again = goes_on(events, turn)
    return again.time if again is not None else None


def waits_for_hz(events: Sequence[SessionEvent], turn: str) -> bool:
    """Whether a turn that ends because hz ends keeps silent: a window waits for it, and it goes on afterwards."""
    return goes_on(events, turn) is not None


def _last(events: Sequence[SessionEvent], key: str, *, only: str = "", but: str = "") -> int:
    """The highest number in the keys of these events; nothing that comes after may take one of them again."""
    found = (
        re.match(key, event.key or "")
        for event in events
        if (not only or event.kind == only) and (not but or event.kind != but)
    )
    return max((int(each.group(1)) for each in found if each), default=0)


def kept(crud: "SessionCrud", session: str, events: Sequence[SessionEvent], turn: str) -> "Conversation | None":
    """What the turn had heard and said up to its last kept step; None when it has to begin at its beginning.

    A copy leaves pictures out, and a turn that holds a text of the person keeps none.
    """
    last = next((e for e in reversed(events) if e.kind == "interactive.checkpoint" and e.turn == turn), None)
    if last is None:
        return None
    with contextlib.suppress(HeinzelError, OSError, ValidationError):
        body = crud.read_body(session, last)
        if WITHOUT_PICTURE not in json.dumps(body, ensure_ascii=False):
            return EngineCheckpoint.from_body(body).conversation
    return None


def know_again(rights: "TurnDataRights", events: Sequence[SessionEvent], turn: str) -> None:
    """The turn is bound by what it had read before, for that stands in what it takes up."""
    for event in (event for event in events if event.turn == turn):
        if event.kind == READ:
            if event.data["kind"] == "place":
                rights.note_place(place_in(event))
            else:
                rights.note_read(cast("DataRead", event.data["kind"]))
        elif event.kind == STRANGER and not is_from_elsewhere(event):  # the turn finds that in its talk again
            rights.note_stranger(str(event.data["where"]))


def begins(events: Sequence[SessionEvent], turn: str) -> Again | None:
    """How `turn` is taken up again; None for one that begins for the first time.

    Raises:
        HeinzelError: If the person set it aside, or hz was cut off in it and nobody knows what of it was done.
    """
    if any(event.kind == "interactive.abandoned" and event.key == turn for event in events):
        msg = "This turn was set aside and will not be retried"
        raise HeinzelError(msg)
    if not any(event.kind == "interactive.started" and event.key == turn for event in events):
        return None
    if (again := goes_on(events, turn)) is None:
        msg = "This interrupted turn has an uncertain outcome and cannot be retried automatically"
        raise HeinzelError(msg)
    return again
