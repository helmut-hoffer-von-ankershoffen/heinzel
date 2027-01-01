"""Normal child admission for the resident scheduler (ADR 0169)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from heinzel.modules.system.daemon._scheduler import Running


BASE_CHILDREN = 4
SCHEDULED_SLOTS = 2
AUTO_LISTENERS = 6


def full(running: Mapping[str, Sequence[Running]], limit: int | None, *, resident: bool) -> bool:
    """An explicit cap covers all children. Otherwise only active listeners can grow the four-child budget."""
    total = sum(len(runs) for runs in running.values())
    if limit is not None:
        return total >= limit
    if total < BASE_CHILDREN:
        return False
    listeners = sum(run.slot is None for runs in running.values() for run in runs)
    if resident:
        if listeners >= AUTO_LISTENERS:
            return True
        listeners += 1  # include the listener asking for admission
    return total >= max(BASE_CHILDREN, min(listeners, AUTO_LISTENERS) + SCHEDULED_SLOTS)
