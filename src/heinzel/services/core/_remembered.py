"""Times written down earlier, read with today's clock.

A clock can be wrong for a while: a computer without a battery, a time zone set by hand, a virtual machine that slept.
A time it wrote down while it was ahead lies in the future once it is right again, and whatever waits for it, or counts
from it, would stand still for just as long.
"""

from datetime import datetime, timedelta
from typing import Any, overload

SLIP = timedelta(minutes=5)
"""So far a time may lie ahead: a clock that is set right by the network now and then moves by seconds."""


@overload
def remembered(at: datetime | None, now: datetime, longest: timedelta = ...) -> datetime | None: ...
@overload
def remembered(at: float | None, now: float, longest: timedelta = ...) -> float | None: ...
def remembered(at: Any, now: Any, longest: timedelta = timedelta()) -> Any:
    """`at`, or None when the clock that wrote it was ahead: such a time counts as never.

    Something that happened can't lie in the future. A wait that was planned can, by `longest` at most. Seconds since
    1970 are read like a date.
    """
    if at is None:
        return None
    ahead = longest + SLIP
    return None if at - now > (ahead if isinstance(now, datetime) else ahead.total_seconds()) else at
