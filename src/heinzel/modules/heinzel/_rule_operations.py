"""What a person sees and changes of a task's trigger: the expression, the one toggle, and a run right now (ADR 0264).

No agent changes any of it, and one that looks hears only that there is a trigger: how it stands tells whether somebody
is at home. A Heinzel
shows the rule in a chat with its person through its own tools, from the same answer.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._rule_runs",
    "heinzel.modules.heinzel._rule_sides",
    "heinzel.modules.heinzel._rule_trial",
    "heinzel.modules.heinzel._rule_turn",
    "heinzel.modules.heinzel._rule_view",
    "heinzel.modules.heinzel._user_chat",
]

import json
from datetime import UTC, datetime
from typing import Annotated, Any, Final, Literal, cast

from pydantic import Field
from rich.console import RenderableType

from heinzel import CurrentUser, HeinzelError, JobInactive, Kernel, Module, NothingDue
from heinzel.modules.heinzel._change_models import THE_PERSON
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import JobRun, JobWhen
from heinzel.modules.heinzel._job_operations import Identity, owner_only
from heinzel.modules.heinzel._job_reader import is_the_owner
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._rule_models import Rule
from heinzel.modules.heinzel._rule_runs import RuleRuns, watch
from heinzel.modules.heinzel._rule_sides import rule_of
from heinzel.modules.heinzel._rule_trial import try_rule
from heinzel.modules.heinzel._rule_turn import to_schedule, to_trigger
from heinzel.modules.heinzel._rule_view import TaskRule, task_rule
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import RequestId
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.services.core import _jobs_changed
from heinzel.spec._model import BaseModel

HEADS: Final = frozenset({"cli", "web", "api-private"})
READS: Final = HEADS | {"mcp-stdio"}
"""An agent may look, too; it hears that there is a trigger, and nothing of what it asks or how it stands."""
TaskId = Annotated[RequestId, Field(description="The task: a job as `jobs` names it, or an entry of `own-schedule`.")]
_OWN: Final = "own-"


class RunsOn(BaseModel):
    """Which side of a task counts after a change."""

    session_id: str = Field(description="The Heinzel.")
    task_id: str = Field(description="The task.")
    runs_on: Literal["schedule", "trigger"] = Field(description="What it runs on now.")
    says: str = Field(default="", description="What became of its end; with a new rule, also what each part says now.")


def _render(result: TaskRule) -> RenderableType:
    from rich.text import Text  # noqa: PLC0415 - only a terminal needs it

    return Text(f"{result.title}: runs {result.sentence.en}\n{result.text}")


def _said(rule: str) -> dict[str, Any]:
    """The rule somebody wrote as JSON.

    Raises:
        HeinzelError: If it is none.
    """
    msg = 'A rule is JSON like {"when": {"of": "degrees", "at": "here", "less": 0}}'
    try:
        said: object = json.loads(rule)
    except ValueError:
        raise HeinzelError(msg) from None
    if not isinstance(said, dict):
        raise HeinzelError(msg)
    return cast("dict[str, Any]", said)


def register_rule_operations(module: Module) -> None:
    """Declare the look at a rule, the toggle, the run, and the job that looks at all rules."""

    @module.job(resident=True, name="rule-looks")
    def rule_looks(kernel: Kernel, service: SessionCrud) -> "JobInactive | NothingDue | None":
        """Look by itself at what the tasks on a trigger wait for, without any AI, and start those that turned."""
        return watch(kernel, service)

    @module.operation(name="task-rule", private=True, heads=READS, audience="everyday", render=_render)
    def show_rule(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, task_id: TaskId
    ) -> TaskRule:
        """Show the trigger of a task: its rule, what each part says now, and why it did or didn't run."""
        return task_rule(kernel, service, session_id, task_id, private=not is_the_owner(current))

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def task_runs_on(  # noqa: PLR0913, PLR0917 - which task, which side, and a new rule for it
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        task_id: TaskId,
        side: Annotated[Literal["schedule", "trigger"], Field(description="What it runs on from now on.")],
        rule: Annotated[
            str, Field(max_length=5000, description="With trigger: a new rule as JSON; empty: the one it had.")
        ] = "",
    ) -> RunsOn:
        """Let a task run on its schedule or on its trigger; the other side is kept for when you switch back.

        Raises:
            HeinzelError: If it never had that side, its times would never come, or the rule can't be watched.
        """
        owner_only(current)
        when, tried, now = _when(service, session_id, task_id), None, datetime.now(UTC)
        new, ends = when, ""  # it stays as it is when that side counts already
        if side == "schedule":
            new, ends = to_schedule(when, now) if when.rule is not None else (when, "")
        elif rule or when.rule is None:
            tried = try_rule(kernel, service, session_id, _said(rule), now) if rule else None
            if (its := tried.rule if tried is not None else rule_of(when)) is None:
                msg = "It never ran on a trigger; tell its Heinzel in the chat when it shall run"
                raise HeinzelError(msg)
            new, ends = to_trigger(when, Rule.model_validate(its.model_dump()), now)
        if new != when:
            _save(service, session_id, task_id, new)
            _jobs_changed.tell(kernel.settings.state_dir)
        says = [ends, tried.text if tried is not None else ""]
        return RunsOn(session_id=session_id, task_id=task_id, runs_on=side, says="\n".join(filter(None, says)))

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def run_own_entry_now(  # noqa: PLR0913, PLR0917 - which entry
        service: SessionCrud,
        kernel: Kernel,
        chat: UserChatService,
        current: CurrentUser,
        session_id: Identity,
        entry_id: TaskId,
    ) -> JobRun:
        """Run one entry of a Heinzel's own schedule now, whatever its times or its trigger say."""
        owner_only(current)
        return RuleRuns(kernel, service, chat).run_own(session_id, entry_id)


def _when(crud: SessionCrud, session: str, task: str) -> JobWhen:
    """When a task runs, whichever of the two kinds it is.

    Raises:
        HeinzelError: If there is none.
    """
    if task.startswith(_OWN):
        return OwnJournal(crud).one(session, task).entry.when
    found = next((each.job for each in JobJournal(crud).standing(session).jobs if each.job.job_id == task), None)
    if found is None:
        msg = "This Heinzel has no such task"
        raise HeinzelError(msg)
    return found.when


def _save(crud: SessionCrud, session: str, task: str, when: JobWhen) -> None:
    if not task.startswith(_OWN):
        JobJournal(crud).update(session, task, {"when": when.model_dump()}, THE_PERSON)
        return
    journal = OwnJournal(crud)
    journal.save_entry(session, journal.one(session, task).entry.model_copy(update={"when": when}))


__all__ = ["RunsOn", "register_rule_operations"]
