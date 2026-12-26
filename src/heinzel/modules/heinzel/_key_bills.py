"""What a key paid for, as two lines for each request in a Heinzel's journal (ADR 0202).

Before a request goes out hz writes down the most it can cost; when the answer comes, its price takes that place. The
limits of a key (`_key_limit`) and the day of a Heinzel's jobs (`_job_limit`) add up the same lines.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Iterable
from datetime import datetime
from typing import Final

from heinzel import SessionEvent

ASKED: Final = "ai.asked"
"""A request a key pays for: `usd` is the most it can cost, in the turn the record names.

`job`: nobody wrote for it, a job's time had come; `run_id` says which run it was.
"""
BILLED: Final = "ai.billed"
"""What the request with the same key did cost, at list prices."""


def billed(events: Iterable[SessionEvent], *, turn: str | None = None, since: datetime | None = None) -> float:
    """What a key paid for: in one `turn`, or `since` a moment.

    A request whose price never came counts as the most it can have cost.
    """
    kept = [event for event in events if event.kind in {ASKED, BILLED}]
    priced = {event.key for event in kept if event.kind == BILLED}
    return sum(
        float(usd)
        for event in kept
        if (event.kind == BILLED or event.key not in priced)
        and (turn is None or event.turn == turn)
        and (since is None or event.ts >= since)
        and isinstance(usd := event.data.get("usd"), int | float)
    )
