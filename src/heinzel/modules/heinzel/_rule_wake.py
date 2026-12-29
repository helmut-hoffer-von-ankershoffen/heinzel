"""What `wake_me` and the tools of a job do with a rule: try it, keep the times beside it, say what it says now.

The two tools stand in files every published hz has loaded; what is new for a rule stands here (ADR 0180, 0264).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._rule_sides",
    "heinzel.modules.heinzel._rule_tool_words",
    "heinzel.modules.heinzel._rule_view",
    "heinzel.modules.heinzel._said_changes",
]

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._own_models import OwnWhen
from heinzel.modules.heinzel._rule_models import Rule, rule_in
from heinzel.modules.heinzel._rule_sides import on_trigger, times_of, with_rule_beside
from heinzel.modules.heinzel._rule_tool_words import SAME_RULE, rule_schema, tried
from heinzel.modules.heinzel._rule_view import rule_text
from heinzel.modules.heinzel._said_changes import runs_when

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_journal import StandingJob
    from heinzel.modules.heinzel._rule_trial import Tried
    from heinzel.modules.heinzel._session_crud import SessionCrud

_TIMES: Final = frozenset(
    "every_minutes from to at days one_day it_is once starts every_weeks of_month not_on".split()  # noqa: SIM905 - names
)
"""What says times, and so can't stand beside a rule."""


def by_rule(
    rule: Mapping[str, Any] | None, before: OwnWhen | None, named: set[str], ends: Mapping[str, Any]
) -> tuple[OwnWhen | None, OwnWhen | None]:
    """How an entry runs by a rule, with its times beside it; else None, and the times that a call changes.

    `named`: what the call says; `ends`: how often and until when.

    Raises:
        HeinzelError: If it says times, too.
    """
    if rule is None:
        return (None, before) if before is None or before.rule is None else _as_it_ran(before, before.rule, named, ends)
    if times := sorted(_TIMES & named):
        msg = (
            f"It runs on a schedule or on a trigger, never both: leave out {', '.join(times)}, or rule. A time of "
            "day or a weekday can stand inside the rule, as clock and weekday"
        )
        raise HeinzelError(msg)
    return on_trigger(OwnWhen, before, Rule.model_validate(rule), ends), None


def _as_it_ran(
    before: OwnWhen, rule: Rule, named: set[str], ends: Mapping[str, Any]
) -> tuple[OwnWhen | None, OwnWhen | None]:
    if not _TIMES & named:
        return on_trigger(OwnWhen, before, rule, ends), None
    times = times_of(before)
    return None, OwnWhen.model_validate(times) if times and "once" not in times else None


class TriesRules:
    """The rule of one call of `wake_me`, as hz tried it."""

    _tried: "Tried | None" = None

    def _try(
        self, kernel: Kernel | None, crud: "SessionCrud", session: str, rule: Mapping[str, Any] | None
    ) -> dict[str, Any]:
        """What to put into the call: the rule as hz keeps it; nothing without one.

        Raises:
            HeinzelError: If it can't be watched here.
        """
        self._tried = tried(kernel, crud, session, rule) if rule is not None else None
        return {"rule": self._tried.rule.model_dump(mode="json")} if self._tried is not None else {}

    def _as_tried(self) -> str:
        return f"{self._tried.text}\n" if self._tried is not None else ""


def with_rule_tried(  # noqa: PLR0913, PLR0917 - a call, and whose it is
    call: Callable[[str, dict[str, Any]], str],
    name: str,
    arguments: dict[str, Any],
    kernel: Kernel | None,
    crud: "SessionCrud",
    session: str,
) -> str:
    """The answer of a tool of jobs; a rule in it is tried first, and the answer says what it says now."""
    if name == "wake_me" or not isinstance(rule := arguments.get("rule"), dict):
        return call(name, arguments)  # that one tries it itself
    found = tried(kernel, crud, session, cast("dict[str, Any]", rule))
    return f"{call(name, {**arguments, 'rule': found.rule.model_dump(mode='json')})}\n{found.text}"


def as_listed(
    kernel: Kernel | None, crud: "SessionCrud", session: str, job: "StandingJob", left_out: str
) -> dict[str, Any]:
    """The job and when it runs, for a list, with its trigger in words.

    `left_out`: said instead where nobody may hear it.
    """
    said, shown = job.job.model_dump(mode="json"), dict[str, Any]()
    if job.job.when.rule is not None and kernel is not None:
        shown = {"trigger": left_out or rule_text(kernel, crud, session, job.job.job_id)}
    if left_out:
        said["when"] = {name: each for name, each in said["when"].items() if name not in {"rule", "aside"}}
    return {"job": said, **shown, "when": left_out if shown and left_out else runs_when(job.job.when)}


__all__ = [
    "SAME_RULE",
    "TriesRules",
    "as_listed",
    "by_rule",
    "rule_in",
    "rule_schema",
    "rule_text",
    "with_rule_beside",
    "with_rule_tried",
]
