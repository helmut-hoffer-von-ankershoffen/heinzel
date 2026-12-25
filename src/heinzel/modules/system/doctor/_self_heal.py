"""`hz system doctor heal`: the background repair the web server and the Mac app run at start and every 5 minutes.

The daemon can't heal itself while its service manager does not run it, so the watchers live outside it. Each run
looks at what the repair provider watches (`LifecycleRepair.watch`: the daemon registered, loaded and on the installed
hz; the web service ready and on the installed hz; no lifecycle journal left behind). When something is wrong it looks
once more after a short pause, so a change still in progress is left alone, then runs the automatic repairs of
`hz system doctor fix --yes` and looks again.

Runs are rate limited: one within `RECENT` of the last is skipped (both watchers ask), and after a repair that did not
work the next waits with exponential backoff. A repair that worked is kept as one quiet line for the daemon's status
item ("Background service repaired at 09:12"), never an instruction. Only where macOS or the organization blocks the
background item does it escalate, once per episode: the status item then shows one button to the exact settings page,
and every later run retries by itself, so the block ends as soon as the person allows Heinzel in the background.
"""

import fcntl
import logging
import os
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from heinzel import HeinzelError
from heinzel.kernel import private_directory, private_read, private_write
from heinzel.kernel._lifecycle_repair import LifecycleRepair
from heinzel.modules.system.doctor._repair_walk import DONE, FixStep
from heinzel.services.core._logging import log_event
from heinzel.spec._model import BaseModel

log = logging.getLogger(__name__)

STATE = "self-heal.json"
"""In the daemon's state folder, where its status reads the last repair and a block (`daemon/_heal_note.py`)."""
INTERVAL = timedelta(minutes=5)
"""How often the watchers ask."""
WATCHED = timedelta(minutes=15)
"""A watcher that has not asked for this long isn't running: a development checkout, or neither server nor app is up."""
RECENT = timedelta(seconds=60)
"""A run this soon after the last one is skipped: the web server and the Mac app both ask."""
SETTLE_SECONDS = 15.0
"""The pause before the second look: a change in progress (an update, a restart) ends its own states."""
BACKOFF = timedelta(minutes=5)
BACKOFF_LIMIT = timedelta(hours=6)
"""After the first repair that did not work the next try waits `BACKOFF`, doubling each time up to this."""

Outcome = Literal["healthy", "repaired", "waiting", "failed", "blocked", "busy", "recent"]


class HealState(BaseModel):
    """What the watchers keep between runs (`self-heal.json`)."""

    checked_at: datetime | None = None
    repaired_at: datetime | None = Field(default=None, description="When the last automatic repair worked.")
    repaired: str = Field(default="", description="What that repair did.")
    failures: int = Field(default=0, description="Repairs in a row that did not work.")
    retry_at: datetime | None = Field(default=None, description="No repair before this, after failures.")
    blocked: bool = Field(default=False, description="macOS or the organization blocks the background item.")
    settings_page: str | None = Field(default=None, description="Where the person allows it.")
    escalated_at: datetime | None = Field(default=None, description="When this block was first shown, once.")
    problems: list[str] = Field(default_factory=list[str], description="What the last look found wrong.")


class HealReport(BaseModel):
    """One run of the background repair."""

    outcome: Outcome = Field(
        description="healthy: nothing wrong; repaired: fixed, and the look after found it healthy; waiting: wrong, "
        "but the backoff after earlier failures holds the repair, or Heinzel is still at work on it (detail says until "
        "when); failed: the repair did not work; blocked: macOS or the organization blocks the background item; "
        "busy: another run holds the lock; recent: one ran moments ago."
    )
    problems: list[str] = Field(default_factory=list[str], description="What was wrong, in plain words.")
    escalated: bool = Field(default=False, description="This run showed the block to the person: once per block.")
    detail: str = Field(default="", description="What was repaired, or why not.")
    retry_at: datetime | None = Field(default=None, description="The earliest next repair after a failure.")


def next_look(folder: Path, now: datetime) -> datetime | None:
    """When the background repair looks again by itself; None when none has looked lately. `folder` is the daemon's."""
    state = _load(folder)
    if state.checked_at is None or not timedelta(0) <= now - state.checked_at <= WATCHED:
        return None
    return max(now, state.checked_at + INTERVAL, state.retry_at or now)


class Healer:
    """The background repair of one installation's services, over the repair provider's checks."""

    def __init__(
        self,
        repair: LifecycleRepair,
        folder: Path,
        walk: Callable[[LifecycleRepair], list[FixStep]],
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """`folder` is the daemon's state folder; `walk` runs the automatic repairs (`Walk(automatic=True).run`)."""
        self.repair, self.folder, self.walk = repair, folder, walk
        self.clock, self.sleep = clock, sleep

    def run(self) -> HealReport:
        """Look, and repair what is wrong as far as the rate limit and backoff allow.

        Raises:
            HeinzelError: If the state folder is unsafe.
        """
        if self.repair.watch is None:
            return HealReport(outcome="healthy")
        private_directory(self.folder)
        with _try_lock(self.folder / "self-heal.lock") as held:
            if not held:
                return HealReport(outcome="busy")
            report = self._run(_load(self.folder))
        log_event(log, "doctor.heal", outcome=report.outcome, problems=len(report.problems), escalated=report.escalated)
        return report

    def _run(self, state: HealState) -> HealReport:
        now = self.clock()
        if state.checked_at is not None and timedelta(0) <= now - state.checked_at < RECENT:
            return HealReport(outcome="recent", problems=state.problems)
        found = self._look()
        if found:
            self.sleep(SETTLE_SECONDS)
            found = self._look()
        if not found:
            self._save(state.model_copy(update={"checked_at": now, "problems": list[str]()} | _CLEAR))
            return HealReport(outcome="healthy")
        if not state.blocked and state.retry_at is not None and now < state.retry_at:
            self._save(state.model_copy(update={"checked_at": now, "problems": found}))
            return HealReport(outcome="waiting", problems=found, retry_at=state.retry_at)
        steps = self.walk(self.repair)
        after = self._look()
        if not after:
            fixed = [step.detail for step in steps if step.outcome == "fixed" and step.detail]
            done = "; ".join(fixed or found)
            repaired: dict[str, object] = {"checked_at": now, "problems": list[str](), "repaired_at": now}
            self._save(state.model_copy(update=repaired | {"repaired": done} | _CLEAR))
            return HealReport(outcome="repaired", problems=found, detail=done)
        return self._not_repaired(state.model_copy(update={"checked_at": now, "problems": after}), now, steps)

    def _not_repaired(self, state: HealState, now: datetime, steps: list[FixStep]) -> HealReport:
        """What is still wrong after the walk: the person has to allow it, Heinzel is at work on it, or it failed."""
        after = state.problems
        why = "; ".join(f"{step.check}: {step.detail or step.found}" for step in steps if step.outcome != "healthy")
        page = next((step.settings_page for step in steps if step.outcome == "needs-you" and step.settings_page), None)
        if page is not None:
            escalated = state.escalated_at is None
            blocked: dict[str, object] = {
                "blocked": True,
                "settings_page": page,
                "escalated_at": now if escalated else state.escalated_at,
                "failures": 0,
                "retry_at": None,
            }
            self._save(state.model_copy(update=blocked))
            return HealReport(outcome="blocked", problems=after, escalated=escalated, detail=why)
        if {step.outcome for step in steps} - DONE == {"waiting"}:  # nothing failed, so the next look is not put off
            self._save(state.model_copy(update={"retry_at": None}))
            return HealReport(outcome="waiting", problems=after, detail=why)
        failures = state.failures + 1
        retry = now + min(BACKOFF * 2 ** (failures - 1), BACKOFF_LIMIT)
        failed: dict[str, object] = {"failures": failures, "retry_at": retry}
        self._save(state.model_copy(update=failed | {"blocked": False, "settings_page": None, "escalated_at": None}))
        return HealReport(outcome="failed", problems=after, detail=why, retry_at=retry)

    def _look(self) -> list[str]:
        watch = self.repair.watch
        try:
            return [] if watch is None else watch()
        except (HeinzelError, OSError) as exc:
            return [f"The background services can't be inspected: {exc}"]

    def _save(self, state: HealState) -> None:
        private_write(self.folder / STATE, state.model_dump_json(indent=2) + "\n")


def _load(folder: Path) -> HealState:
    try:
        return HealState.model_validate_json(private_read(folder / STATE))
    except (OSError, HeinzelError, ValidationError):
        return HealState()


_CLEAR: dict[str, object] = {
    "failures": 0,
    "retry_at": None,
    "blocked": False,
    "settings_page": None,
    "escalated_at": None,
}
"""A healthy look ends a backoff and a block."""


@contextmanager
def _try_lock(path: Path) -> Generator[bool]:
    """Hold an exclusive lock on `path` while the block runs.

    Yields:
        True while holding it; False, without waiting, while another run holds it.
    """
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(descriptor)
