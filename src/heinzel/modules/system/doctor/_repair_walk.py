"""`hz system doctor fix`: walk the repairable checks one at a time, fix what is wrong, and look again.

In a terminal it is a guided repair: for each finding it says in plain words what is wrong and what the fix does,
asks before the change (Enter is yes), runs it and looks again before the next check. Where only the person can act
(a switch in System Settings, a policy of their organization) it says where to click, opens the pane when it can,
waits for Enter and looks again. With `--yes` it applies only the automatic fixes (those that remove doubt, never
change software) and reports the rest. Without a terminal and without `--yes` nobody said yes, so it changes nothing
and says how to; `--dry-run` only says what it would do.
"""

import platform
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import Field

from heinzel import HeinzelError, __version__
from heinzel._adapter_system import SYSTEM_RUNNER
from heinzel.kernel import Prompter
from heinzel.kernel._lifecycle_repair import LifecycleRepair, NeedsPersonError, PersonAction, RepairFinding
from heinzel.spec._model import BaseModel

ROUNDS = 8
"""Looks per check: fixes, a person's steps (each wait resets the "still wrong" guard) and the looks after them."""
Outcome = Literal["healthy", "fixed", "planned", "declined", "waiting", "needs-you", "failed", "blocked-by"]
UNFINISHED = frozenset({"declined", "needs-you", "failed", "blocked-by"})
DONE = frozenset({"healthy", "fixed"})
FIX_COMMAND = "hz system doctor fix"
UNCONFIRMED = f"confirm it at a terminal: run `{FIX_COMMAND}`"
UNASKED = f"nobody could be asked, so nothing was changed: run `{FIX_COMMAND}` in a terminal, or `{FIX_COMMAND} --yes`"


class FixStep(BaseModel):
    """What one check found and what was done about it."""

    check: str = Field(description="The check: installation continuity, daemon or web launcher.")
    outcome: Outcome = Field(
        description="healthy: nothing was wrong; fixed: it was, and the look after the fix found it healthy; "
        "planned: --dry-run, nothing changed; declined: you said no; waiting: nothing is broken, Heinzel is at work "
        "on it and goes on by itself (detail says until when); needs-you: only you can do it, or it needs "
        "your confirmation in a terminal; failed: the fix did not work; blocked-by: an earlier check it needs is "
        "not fixed (named in detail), so it was not looked at."
    )
    found: str = Field(default="", description="What was wrong, in plain words.")
    action: str = Field(default="", description="What the fix does (or would do).")
    detail: str = Field(default="", description="What was done, or why not.")
    settings_page: str | None = Field(
        default=None, description="For a step only the person can take: the settings page where they act, if any."
    )


class Walk:
    """One pass over the checks with one person (or none)."""

    def __init__(
        self,
        prompter: Prompter,
        *,
        dry_run: bool,
        guided: bool,
        automatic: bool = False,
        open_pane: Callable[[str], None] | None = None,
    ) -> None:
        """`guided`: a person answers at a terminal; `automatic`: the automatic fixes may run without a question.

        `open_pane` opens a System Settings pane for the person.
        """
        self.prompter, self.dry_run, self.guided, self.automatic = prompter, dry_run, guided, automatic
        self.open_pane = open_pane or _open_pane
        self.waited = False
        """Whether the person acted since the last look: the same finding then gets its fix once more."""

    def run(self, repair: LifecycleRepair) -> list[FixStep]:
        """Every check in order, each to its end; a check whose prerequisite did not end healthy is `blocked-by` it.

        With `--dry-run` nothing changes, so every check is looked at.
        """
        steps: dict[str, FixStep] = {}
        for name, look in repair.checks:
            blockers = [
                need for need in repair.needs.get(name, ()) if need in steps and steps[need].outcome not in DONE
            ]
            if any(steps[need].outcome == "waiting" for need in blockers) and not self.dry_run:
                steps[name] = FixStep(
                    check=name, outcome="waiting", detail=f"looked at once this is over: {', '.join(blockers)}"
                )
                continue
            if blockers and not self.dry_run:
                self.say(f"{name}: not looked at, because {', '.join(blockers)} is not fixed.")
                steps[name] = FixStep(check=name, outcome="blocked-by", detail=", ".join(blockers))
                continue
            steps[name] = self.check(name, look)
        return list(steps.values())

    def say(self, text: str) -> None:
        """Tell the person, when one is there."""
        if self.guided:
            self.prompter.say(text)

    def check(self, name: str, look: Callable[[], RepairFinding | None]) -> FixStep:
        """Look, fix and look again until the part is healthy, the person declines, or a fix fails."""
        done: list[str] = []
        previous: tuple[str, str] | None = None
        for _ in range(ROUNDS):
            try:
                finding = look()
            except (HeinzelError, OSError) as exc:
                return FixStep(check=name, outcome="failed", detail=f"could not be checked: {exc}")
            if finding is None:
                self.say(f"{name}: {'fixed' if done else 'healthy'}.")
                return FixStep(check=name, outcome="fixed" if done else "healthy", detail="; ".join(done))
            again, previous = (finding.problem, finding.action) == previous, (finding.problem, finding.action)
            if not again:
                self.say(f"{finding.check}: {finding.problem}")
            if finding.goes_on and (again or finding.apply is None):
                return self._waiting(finding)
            if again:
                return self._step(finding, "failed", f"Heinzel did this, and it is still wrong: {'; '.join(done)}")
            step = self._fix(finding, done)
            if step is not None:
                return step
            if self.waited:
                previous, self.waited = None, False
        return FixStep(check=name, outcome="failed", detail=f"still not healthy after {ROUNDS} looks")

    def _fix(self, finding: RepairFinding, done: list[str]) -> FixStep | None:
        """Fix one finding; None to look again, else how this check ends."""
        if self.dry_run:
            return self._step(finding, "planned", "nothing was changed (--dry-run)")
        if finding.person is not None:
            person = finding.person
            return (
                None if self._person(person) else self._step(finding, "needs-you", person.instructions, person.open_url)
            )
        if finding.apply is None:
            return self._step(finding, "needs-you", "")
        if not self.guided and not (finding.automatic and self.automatic):
            return self._step(finding, "needs-you", UNASKED if finding.automatic else UNCONFIRMED)
        if self.guided and not self.prompter.confirm(f"Fix: {finding.action}?", default=True):
            return self._step(finding, "declined", "you said no; nothing was changed")
        return self._apply(finding, done)

    def _apply(self, finding: RepairFinding, done: list[str]) -> FixStep | None:
        """Run the fix; None to look again, else how this check ends."""
        if finding.apply is None:
            return self._step(finding, "needs-you", "")
        try:
            done.append(finding.apply())
        except NeedsPersonError as exc:
            if not self._person(exc.person, str(exc)):
                return self._step(finding, "needs-you", f"{exc} {exc.person.instructions}", exc.person.open_url)
            return None
        except (HeinzelError, OSError) as exc:
            return self._waiting(finding) if finding.goes_on else self._step(finding, "failed", str(exc))
        self.say(f"Done: {done[-1]}. Looking again.")
        return None

    def _person(self, person: PersonAction, why: str = "") -> bool:
        """Show the person where to act, open the pane, and wait for Enter; False without a person."""
        if not self.guided:
            return False
        if why:
            self.prompter.say(why)
        self.prompter.say(f"Only you can do this: {person.instructions}")
        if person.open_url is not None and sys.platform == "darwin":
            self.open_pane(person.open_url)
            self.prompter.say("System Settings is open at that page.")
        self.prompter.text("Press Enter when you are done", default="")
        self.waited = True
        return True

    def _waiting(self, finding: RepairFinding) -> FixStep:
        """Heinzel itself is at work on it: that is no repair that failed."""
        self.say(finding.goes_on)
        return self._step(finding, "waiting", finding.goes_on)

    @staticmethod
    def _step(finding: RepairFinding, outcome: Outcome, detail: str, page: str | None = None) -> FixStep:
        return FixStep(
            check=finding.check,
            outcome=outcome,
            found=finding.problem,
            action=finding.action,
            detail=detail,
            settings_page=page,
        )


def _open_pane(url: str) -> None:
    """Open a System Settings pane; a failure only means the person opens it themselves."""
    try:
        SYSTEM_RUNNER.run(["/usr/bin/open", url], timeout=10)
    except OSError:
        return


def support_summary(steps: list[FixStep]) -> str | None:
    """One short text to paste to support when something is not fixed: versions and what failed, with its words.

    A refusal of the service manager carries its last line and exit status (`launchd refused ... (words, exit 5)`);
    the home folder is shown as `~`.
    """
    open_steps = [step for step in steps if step.outcome in UNFINISHED]
    if not open_steps:
        return None
    system = platform.mac_ver()[0] if sys.platform == "darwin" else platform.release()
    lines = [
        f"hz {__version__}, Python {platform.python_version()}, {platform.system()} {system} ({platform.machine()})",
        *(f"- {step.check}: {step.outcome}: {' '.join(filter(None, _words(step)))}" for step in open_steps),
    ]
    text, home = "\n".join(lines), str(Path.home())
    return text.replace(home, "~") if len(home) > 1 else text


def _words(step: FixStep) -> tuple[str, str]:
    """What was found and what was done; for a step only the person can take, its next step."""
    return step.found, step.detail or (step.action if step.outcome == "needs-you" else "")
