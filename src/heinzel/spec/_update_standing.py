"""Whether the last automatic update of this hz failed: one fact of the updater for the rest of hz (ADR 0265).

`system` provides it. The updater's own plan stays its own; nobody else reads its file.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from datetime import datetime


class UpdateStanding:
    """What the updater knows of its last try."""

    def failed_at(self) -> datetime | None:
        """When the last automatic update failed; None once one worked, and when nothing is known.

        Raises:
            NotImplementedError: Always; the updater knows.
        """
        raise NotImplementedError


__all__ = ["UpdateStanding"]
