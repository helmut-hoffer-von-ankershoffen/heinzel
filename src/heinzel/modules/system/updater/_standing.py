"""Says from the updater's saved plan whether its last automatic update failed (ADR 0265).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._schedule_plan",
]

import json
import os
from datetime import datetime
from pathlib import Path
from typing import override

from heinzel.modules.system.updater._schedule_plan import FILENAME, Plan, UpdateFailure
from heinzel.spec._update_standing import UpdateStanding


class PlanStanding(UpdateStanding):
    """Reads the plan that the web server keeps, and changes nothing."""

    def __init__(self, state_dir: Path) -> None:
        """`state_dir`: hz's state folder."""
        self._path = state_dir / "web" / FILENAME

    @override
    def failed_at(self) -> datetime | None:
        """When the last automatic update failed, as the Updates page says it; None without a plan that can be read."""
        try:
            with os.fdopen(os.open(self._path, os.O_RDONLY | os.O_NOFOLLOW), encoding="utf-8") as handle:
                plan = Plan.from_json(json.load(handle))
        except (OSError, ValueError):
            return None
        failure = UpdateFailure.of(plan.failed_at, plan.failed_reason)
        return failure.at if failure is not None else None


__all__ = ["PlanStanding"]
