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
IN_APP = "under Settings, Updates"
_LIMIT = 1024 * 1024


def update_trial_checks(state_dir: Path, *, automatic: bool = True) -> list[Check]:
    """How the trial start of the last automatic update went, when it was put back for it; else nothing.

    `automatic`: automatic updates are on. Off, nothing is tried again or taken by itself.
    """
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
        if not automatic:
            fix = "Automatic updates are off: a newer release installs with `hz system update`"
            remedy = f"Take the next one {IN_APP}"
            return [Check(name=NAME, status=Status.DEGRADED, detail=detail, fix=fix, cause=CAUSE, remedy=remedy)]
        fix = "It is not tried again; a newer release is"
        by_itself = "Heinzel skips it and takes the next one by itself"
        return [Check(name=NAME, status=Status.DEGRADED, detail=detail, fix=fix, cause=CAUSE, by_itself=by_itself)]
    if plan.slow_starts < SLOW_TRIES:
        detail += "; it is tried again" if automatic else ""
        return [Check(name=NAME, status=Status.UP, detail=detail)]
    # Tried once a day from here on, but what failed three times in a row doesn't mend itself.
    detail += f"; {plan.slow_starts} times in a row{', so it is tried once a day' if automatic else ''}"
    remedy = f"Try it again {IN_APP}"
    fix = "hz system update"
    return [Check(name=NAME, status=Status.DEGRADED, detail=detail, fix=fix, cause=CAUSE, remedy=remedy)]
