"""How a Heinzel stands in the list: awake, paused, proposed or retired.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Literal

from heinzel.modules.heinzel._session_models import WakeScheduleView


def _session_state(
    schedule: WakeScheduleView | None, *, retired: bool = False
) -> Literal["proposed", "awake", "paused", "retired"]:
    """Project a retired Heinzel as retired, and an unapproved schedule as proposed, not as one the person paused."""
    if retired:
        return "retired"
    if schedule is None or schedule.status == "proposed":
        return "proposed"
    return "awake" if schedule.status == "active" else "paused"
