"""Whether nothing a Heinzel wrote can hold what it had read before (ADR 0193), told from its records alone.

`Changes.written_after_a_read` reads every text there ever was of its name, its role and its jobs, to see whose words
are left. Where no record carries the mark there is nothing to look for, and most Heinzels have none. This answers yes
only when that is certain; at any doubt every text is read, as before.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel import SessionEvent

_MARK: Final = "after_reading"


def nothing_was_read_before(events: "Sequence[SessionEvent]") -> bool:
    """Whether these are all records of a journal, from the first one on, and none was written after a read.

    No when one is missing, and when one says of the mark anything but no. How old a record is does not matter: reading
    every text goes by the marks alone too, so of one from before there were any it says the same.
    """
    return bool(events) and all(
        event.seq == number and ((said := event.data.get(_MARK)) is None or said is False)
        for number, event in enumerate(events, 1)
    )


__all__ = ["nothing_was_read_before"]
