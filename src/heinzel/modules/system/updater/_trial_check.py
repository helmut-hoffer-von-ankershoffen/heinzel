"""Doctor: why the last automatic update was put back when its trial start didn't work (ADR 0116)."""

__lazy_modules__ = [
    "heinzel.modules.system._trial_start",
    "heinzel.modules.system.updater._schedule_plan",
    "heinzel.modules.system.updater._schedule_slow",
    "heinzel.modules.system.updater._trial",
]

import json
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from heinzel.kernel import Check, Status
from heinzel.modules.system._trial_start import TrialStart
from heinzel.modules.system.updater._schedule_plan import FILENAME, Plan
from heinzel.modules.system.updater._schedule_slow import SLOW_TRIES
from heinzel.modules.system.updater._trial import trial_reason

NAME = "automatic update"
CAUSE = "The last update didn't start, so Heinzel went back to the version before"
_LIMIT = 1024 * 1024


def update_trial_checks(state_dir: Path) -> list[Check]:
    """How the trial start of the last automatic update went, when it was put back for it; else nothing."""
    try:
        with (state_dir / "web" / FILENAME).open("rb") as file:
            plan = Plan.from_json(json.loads(file.read(_LIMIT)))
        kept = dict(plan.trial or {})
        version, at = str(kept.pop("version")), datetime.fromisoformat(str(kept.pop("at")))
        trial = TrialStart.model_validate(kept)
    except (OSError, ValueError, KeyError, ValidationError):
        return []
    detail = f"{at.astimezone():%Y-%m-%d %H:%M}: {trial_reason(version, trial)}"
    if trial.prepare_seconds:
        detail += f"; {round(trial.prepare_seconds)} seconds of that prepared its folders"
    if trial.where:
        detail += f"; it was at {', '.join(trial.where)}"
    if trial.broken:
        fix = "It is not tried again; a newer release is"
        by_itself = "Heinzel skips it and takes the next one by itself"
        return [Check(name=NAME, status=Status.DEGRADED, detail=detail, fix=fix, cause=CAUSE, by_itself=by_itself)]
    if plan.slow_starts < SLOW_TRIES:
        return [Check(name=NAME, status=Status.UP, detail=f"{detail}; it is tried again")]
    detail += f"; {plan.slow_starts} times in a row, so it is tried once a day"
    by_itself = "Heinzel tries it again by itself once a day"
    fix = "hz system update"
    return [Check(name=NAME, status=Status.DEGRADED, detail=detail, fix=fix, cause=CAUSE, by_itself=by_itself)]
