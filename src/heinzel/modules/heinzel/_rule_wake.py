"""What `wake_me` and the tools of a job do with a rule: try it, keep the times beside it, say what it says now.

The two tools stand in files every published hz has loaded; what is new for a rule stands here (ADR 0180, 0264).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._rule_sides",
    "heinzel.modules.heinzel._rule_sources",
    "heinzel.modules.heinzel._rule_tool_words",
    "heinzel.modules.heinzel._rule_values",
    "heinzel.modules.heinzel._rule_view",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._turn_mark",
]

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._data_journal import note_read
from heinzel.modules.heinzel._own_models import OwnWhen
from heinzel.modules.heinzel._rule_models import Rule, rule_in
from heinzel.modules.heinzel._rule_sides import on_trigger, times_of, with_rule_beside
from heinzel.modules.heinzel._rule_sources import source_of
from heinzel.modules.heinzel._rule_tool_words import SAME_RULE, rule_schema, tried
from heinzel.modules.heinzel._rule_values import NothingThereError
from heinzel.modules.heinzel._rule_view import rule_text
from heinzel.modules.heinzel._said_changes import runs_when
from heinzel.modules.heinzel._turn_mark import repeated

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_journal import StandingJob
    from heinzel.modules.heinzel._rule_trial import Tried
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._private_data import DataRights

_TIMES: Final = frozenset(
    "every_minutes from to at days one_day it_is once starts every_weeks of_month not_on".split()  # noqa: SIM905 - names
)
"""What says times, and so can't stand beside a rule."""


_NO_FILES: Final = (
    "A run of a job has only what its card names, so none that writes text files. A task that keeps a file, like a "
    "list of when your person comes and goes, is an entry of your own schedule: wake_me."
)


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

    rights: "DataRights | None" = None
    """Those of the turn, for its mark: the value of a rule may be the person's own, or a stranger's words."""
    _tried: "Tried | None" = None
    _crud: "SessionCrud"
    _session: str
    _kernel: Kernel | None
    _turn: str | None
    _repeats: Callable[[], None]

    def _try(
        self, kernel: Kernel | None, crud: "SessionCrud", session: str, rule: Mapping[str, Any] | None
    ) -> dict[str, Any]:
        """What to put into the call: the rule as hz keeps it; nothing without one.

        Raises:
            HeinzelError: If it can't be watched here.
            NothingThereError: If what it names isn't there.
        """
        try:
            self._tried = tried(kernel, crud, session, rule) if rule is not None else None
        except NothingThereError as exc:  # it names what is there instead
            self._heard_values(private=True, strange=exc.strange)
            raise
        return {"rule": self._tried.rule.model_dump(mode="json")} if self._tried is not None else {}

    def _as_tried(self) -> str:
        """What it says now. The turn is marked only here, when all is decided: its own trial makes no card of it."""
        if (tried_ := self._tried) is None:
            return ""
        known = [value for value in tried_.values if value.value is not None]
        private = any(source_of(each)[1].private for each in tried_.rule.comparisons)
        strange = any(value.outside if value.strange is None else value.strange for value in known)
        self._heard_values(private=private and bool(known), strange=strange)
        return f"{tried_.text}\n"

    def _heard_values(self, *, private: bool, strange: bool) -> None:
        """Mark the turn.

        A private value of a trial is no stranger's word, so what follows in the same answer counts at once all the
        same. The answer may repeat it, so nothing of it leaves hz.
        """
        repository = self._crud.repository
        if private and self.rights is not None:
            getattr(self.rights, "note_tried", self.rights.note_read)("documents")
        elif private and self._turn:
            note_read(repository, self._session, self._turn, "documents")
        if strange:
            self._repeats()
            repeated(self.rights, repository, self._session, self._turn)

    def with_rule_tried(self, call: Callable[[str, dict[str, Any]], str], name: str, arguments: dict[str, Any]) -> str:
        """The answer of a tool of jobs; a rule in it is tried first, and the answer says what it says now."""
        if name == "wake_me" or not isinstance(rule := arguments.get("rule"), dict):
            return call(name, arguments)  # that one tries it itself
        kept = self._try(self._kernel, self._crud, self._session, cast("dict[str, Any]", rule))
        return f"{call(name, {**arguments, **kept})}\n{self._as_tried().rstrip()}\n{_NO_FILES}"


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
]
