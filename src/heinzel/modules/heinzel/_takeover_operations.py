"""Lists the scheduled tasks of Claude, shows what a Heinzel would need for one, and takes it over (ADR 0250).

Reading and proposing is for agents too: over MCP on this Mac and at a terminal. The press is the person's in the app,
and so is the comparison, for a report may hold what a Heinzel read of the person's data.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_runs",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._takeover_models",
    "heinzel.modules.heinzel._takeovers",
]

from typing import Annotated, Any, Final

from pydantic import Field, StringConstraints
from rich.console import RenderableType

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._job_models import OneLine
from heinzel.modules.heinzel._job_operations import HEADS, owner_only, press_only
from heinzel.modules.heinzel._job_runs import JobRuns
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._takeover_models import (
    MAX_PROMPT,
    MAX_TITLE,
    ClaudeTask,
    Compared,
    ScheduledTask,
    ScheduledTasks,
    TakenOver,
    TakeoverPlan,
    TaskKey,
    ToolUsed,
)
from heinzel.modules.heinzel._takeovers import Takeovers

WITH_AGENTS: Final = HEADS | {"mcp-stdio"}
AgentName = Annotated[str, OneLine, Field(min_length=1, max_length=60, description="What the agent is called.")]


def _render(name: str) -> Any:  # noqa: ANN401 - one lazy renderer for each kind of result
    def render(result: object) -> RenderableType:
        from heinzel.modules.heinzel import _takeover_render  # noqa: PLC0415 - only a terminal shows it so

        shown: RenderableType = getattr(_takeover_render, name)(result)
        return shown

    return render


def _for_the_owner(current: CurrentUser) -> None:
    """Keep the owner's tasks from other people of this hz; an agent the owner started may see them.

    Raises:
        HeinzelError: If somebody else asks.
    """
    if current.context().principal != current.owner():
        msg = "Only the owner of this hz sees the scheduled tasks on this Mac"
        raise HeinzelError(msg)


def register_takeover_operations(module: Module) -> None:
    """Declare what a person and an agent do with the scheduled tasks of Claude."""
    _register_looking(module)
    _register_proposing(module)
    _register_deciding(module)


def _register_looking(module: Module) -> None:
    @module.operation(private=True, heads=WITH_AGENTS, audience="everyday", render=_render("render_tasks"))
    def claude_tasks(service: SessionCrud, kernel: Kernel, current: CurrentUser) -> ScheduledTasks:
        """List the scheduled tasks of Claude on this Mac and how far a Heinzel is with each."""
        _for_the_owner(current)
        return Takeovers(kernel, service).all()

    @module.operation(private=True, heads=WITH_AGENTS, audience="everyday", render=_render("render_plan"))
    def claude_task(service: SessionCrud, kernel: Kernel, current: CurrentUser, key: TaskKey) -> TakeoverPlan:
        """Show what a scheduled task does, when, what it needs, and which of that a Heinzel has."""
        _for_the_owner(current)
        return Takeovers(kernel, service).plan(key)

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render("render_compared"))
    def compare_takeover(service: SessionCrud, kernel: Kernel, current: CurrentUser, key: TaskKey) -> Compared:
        """Show the latest results of a scheduled task and of the Heinzel that does it too."""
        owner_only(current)
        return Takeovers(kernel, service).compared(key)


def _register_proposing(module: Module) -> None:
    @module.operation(
        private=True,
        read_only=False,
        heads=WITH_AGENTS,
        audience="everyday",
        agents="direct",
        render=_render("render_task"),
    )
    def propose_takeover(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, key: TaskKey, agent: AgentName
    ) -> ScheduledTask:
        """Suggest that a Heinzel takes over a scheduled task of the list; the person reads it and presses."""
        _for_the_owner(current)
        return Takeovers(kernel, service).propose(key, agent)

    @module.operation(
        private=True,
        read_only=False,
        heads=WITH_AGENTS,
        audience="everyday",
        agents="direct",
        render=_render("render_task"),
    )
    def offer_scheduled_task(  # noqa: PLR0913, PLR0917 - a task in plain fields, so that nobody writes JSON for it
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        agent: AgentName,
        title: Annotated[
            str,
            StringConstraints(strip_whitespace=True),
            OneLine,
            Field(min_length=1, max_length=MAX_TITLE, description="Its name."),
        ],
        prompt: Annotated[str, Field(min_length=1, max_length=MAX_PROMPT, description="The whole prompt.")],
        cron: Annotated[
            str, Field(max_length=200, description="Its times as a cron line of five fields in local time; or empty.")
        ] = "",
        tools: Annotated[
            list[str] | None, Field(max_length=100, description="The tools it uses, by Claude's names, like Bash.")
        ] = None,
        folders: Annotated[
            list[str] | None, Field(max_length=20, description="The folders it works in, as full paths.")
        ] = None,
        changes: Annotated[bool, Field(description="Whether it changes files in them.")] = False,
    ) -> ScheduledTask:
        """Describe a scheduled task hz can't see, such as one in a cloud, for a Heinzel to take over."""
        _for_the_owner(current)
        task = ClaudeTask(
            key="0" * 16,
            source="told",
            title=title,
            prompt=prompt.strip(),
            cron=cron.strip(),
            tools=[ToolUsed(name=each[:256]) for each in tools or []],
            folders=folders or [],
            changes=changes,
        )
        return Takeovers(kernel, service).offer(task, agent)


def _register_deciding(module: Module) -> None:
    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_taken")
    )
    def take_over(  # noqa: PLR0913, PLR0917 - the task, and the plan that was read
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        runs: JobRuns,
        key: TaskKey,
        digest: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$", description="The digest of the plan you read.")],
    ) -> TakenOver:
        """Make a Heinzel that does this scheduled task too, by a press in the app; the old one stays as it is."""
        press_only(current)
        return Takeovers(kernel, service).take(key, digest, runs)

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_tasks")
    )
    def put_away_takeover(service: SessionCrud, kernel: Kernel, current: CurrentUser, key: TaskKey) -> ScheduledTasks:
        """Put an agent's suggestion about a scheduled task away."""
        owner_only(current)
        them = Takeovers(kernel, service)
        them.put_away(key)
        return them.all()

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_task")
    )
    def old_task_is_off(service: SessionCrud, kernel: Kernel, current: CurrentUser, key: TaskKey) -> ScheduledTask:
        """Say that you switched the old task off, where hz can't see it; hz switches nothing off at Claude."""
        owner_only(current)
        return Takeovers(kernel, service).is_off(key)


__all__ = ["register_takeover_operations"]
