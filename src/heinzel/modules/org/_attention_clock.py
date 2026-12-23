"""What the countdown remembers, read with today's clock: a time that lies ahead proves nothing.

While a clock is ahead (set by hand, or before the network time came) the meetings of later hours seem to begin and to
be missed, and a click is stamped with a time that has not come. Once the clock is right again, none of that happened:
those meetings are counted down to as if nobody had said anything. What the person chose without a time (muted,
skipped, which of two meetings) stays.
"""

from datetime import datetime, timedelta

from heinzel.modules.org._attention_store import Record, Store
from heinzel.services.core._attention import State
from heinzel.services.core._remembered import SLIP, remembered


def set_right(store: Store, now: datetime) -> None:
    """Forget in `store` whatever a clock that was ahead wrote; asked before anything else at every read."""
    instant = now.timestamp()
    for name, record in store.records.items():
        store.records[name] = _record(record, now)
    for meeting, given in store.answers.items():
        if remembered(given.at, instant) is None:  # else the calendar would not be believed before that time
            store.answers[meeting] = given.model_copy(update={"at": instant})
    for meeting, picked in store.picks.items():
        if picked.said is not None and remembered(picked.said, instant) is None:
            store.picks[meeting] = picked.model_copy(update={"said": None})


def _record(record: Record, now: datetime) -> Record:
    changes: dict[str, object] = {}
    if remembered(record.touched, now) is None:
        changes["touched"] = now
    if record.said is not None and remembered(record.said, now) is None:
        changes["said"] = None
    if (state := _state(record.state, now.timestamp())) is not record.state:
        changes["state"] = state
    return record.model_copy(update=changes) if changes else record


def _state(state: State, instant: float) -> State:
    """`state` without what has not happened yet, at a new revision; the same one when all of it has."""
    changes: dict[str, object] = {}
    # `missed` is worked out from the meeting's start and never noted before its time, not even by a second.
    ahead = -SLIP if state.done is not None and state.done.kind == "missed" else timedelta()
    if state.done is not None and remembered(state.done.at, instant, ahead) is None:
        changes |= {"done": None, "other": False}
    if state.since is not None and remembered(state.since, instant) is None:
        changes |= {"mode": None, "since": None, "pause": False}
    if state.saved is not None and remembered(state.saved.at, instant) is None:
        changes["saved"] = None
    if remembered(state.followed, instant) is None:
        changes |= {"followed": 0, "way": None}
    return state.model_copy(update={**changes, "rev": state.rev + 1}) if changes else state
