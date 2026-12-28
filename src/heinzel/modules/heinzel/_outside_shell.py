"""An outside agent that has only a shell gives a Heinzel a task and waits for it at no cost (ADR 0247).

`task_look` waits 50 seconds at most, so an agent that waits for an hour asks its AI again more than seventy times.
`hz heinzel task-wait` is one command that ends when the task is over or wants something. Each call goes to the hz that
runs here over the line of the small MCP server, with the same rights: this process does nothing itself.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import time
from typing import TYPE_CHECKING, Annotated, Any, Final

from pydantic import Field

from heinzel import Kernel, Module
from heinzel.services.session._outside_crew import NoAnswerError, ask
from heinzel.services.session._outside_tasks import LONGEST_LOOK, MAX_TASK, Task, Tasks

if TYPE_CHECKING:
    from pathlib import Path

    from rich.text import Text

AGAIN: Final = 5.0
"""So many seconds until it asks once more after hz did not answer, because it starts again."""
PAUSE: Final = 1.0
"""And between two looks, for one comes back at once when too many wait or the task has just begun."""
GONE: Final = 300.0
"""When hz has not answered for so long, it does not run."""
_GOES_ON: Final = frozenset({"waiting", "working"})
_WANTS: Final = frozenset({"asks-you", "needs-the-person"})
TIME_OVER: Final = 75
"""The exit code that says: not yet, ask again."""

AsName = Annotated[
    str, Field(description="What the agent is called, as in its MCP settings; it sees only the tasks of this name.")
]
Program = Annotated[
    str,
    Field(
        description="What its program calls itself, such as `claude-code`: a yes of the person is for that AI company."
    ),
]
TaskKey = Annotated[str, Field(pattern=r"^task-[0-9a-f]{32}$", description="The task's id, as task-give gave it.")]
Request = Annotated[
    str | None, Field(max_length=200, description="An id of your own: the same call sent again then does it once.")
]


def wait_for(state_dir: "Path", name: str, task: str, most: float, program: str = "") -> Task:
    """The task as soon as it is over or wants something, or as it stands after `most` seconds.

    Raises:
        HeinzelError: If hz refuses.
        NoAnswerError: If it has not answered for minutes.
    """
    until, silent, first = time.monotonic() + most, None, True
    while True:
        left = max(0.0, until - time.monotonic())
        try:
            # At first it only looks: what wants something already does not change by waiting.
            look = {"task": task, "wait": 0 if first else min(LONGEST_LOOK, int(left))}
            said = ask(state_dir, name, "task_look", look, program)
        except NoAnswerError:
            silent = silent or time.monotonic()
            if not left or time.monotonic() - silent > GONE:
                raise
            time.sleep(min(AGAIN, left))
            continue
        silent, first = None, False
        [told] = Tasks.model_validate(said).tasks
        if told.state not in _GOES_ON or time.monotonic() >= until:
            return told
        time.sleep(min(PAUSE, max(0.0, until - time.monotonic())))


def _asked(state_dir: "Path", who: tuple[str, str], tool: str, arguments: "dict[str, Any]") -> Task:
    given = {name: value for name, value in arguments.items() if value is not None}
    return Task.model_validate(ask(state_dir, who[0], tool, given, who[1]))


def code_of(task: Task) -> int:
    """How `task-wait` ends: 0 done, 1 not done, 2 it wants something, 75 it goes on."""
    if task.state == "done":
        return 0
    return TIME_OVER if task.state in _GOES_ON else 2 if task.state in _WANTS else 1


def render_task(task: Task) -> "Text":
    """How it stands, and what came out."""
    from rich.text import Text  # noqa: PLC0415 - only a terminal needs it

    said = [
        f"{task.to}: {task.state}",
        task.result.text if task.result is not None else task.question,
        task.held_back,
        task.why,
        *(each.what for each in task.waits_for),
        task.task,
    ]
    return Text("\n".join(filter(None, said)))


def register_outside_shell(module: Module) -> None:
    """Declare the commands of an agent that has only a shell."""

    @module.operation(private=True, read_only=False, heads={"cli"}, render=render_task)
    def task_give(  # noqa: PLR0913, PLR0917 - a task in plain words
        kernel: Kernel,
        task: Annotated[str, Field(min_length=1, max_length=MAX_TASK, description="What to do, with all it needs.")],
        named: AsName = "An agent",
        to: Annotated[
            str, Field(max_length=200, description="The Heinzel's name, or the id of its chat; left out: whoever fits.")
        ] = "",
        done_when: Annotated[str, Field(max_length=2_000, description="How one sees that it is done.")] = "",
        request: Request = None,
        program: Program = "",
    ) -> Task:
        """Give a Heinzel a task as an outside agent; it answers at once with the task's id."""
        words = {"task": task, "to": to, "done_when": done_when, "request": request}
        return _asked(kernel.settings.state_dir, (named, program), "task_give", words)

    @module.operation(private=True, read_only=False, heads={"cli"}, render=render_task)
    def task_say(  # noqa: PLR0913, PLR0917 - as above
        kernel: Kernel,
        task: TaskKey,
        text: Annotated[str, Field(min_length=1, max_length=MAX_TASK, description="Your answer, or what is new.")],
        named: AsName = "An agent",
        request: Request = None,
        program: Program = "",
    ) -> Task:
        """Answer a Heinzel's question about a task of an outside agent, or add something to the task."""
        words = {"task": task, "text": text, "request": request}
        return _asked(kernel.settings.state_dir, (named, program), "task_say", words)

    @module.operation(private=True, heads={"cli"}, render=render_task, exit_code=code_of)
    def task_wait(
        kernel: Kernel,
        task: TaskKey,
        named: AsName = "An agent",
        most: Annotated[int, Field(ge=0, le=86_400, description="Wait so many seconds at most.")] = 3_600,
        program: Program = "",
    ) -> Task:
        """Wait until a task of an outside agent is over or wants something.

        Ends with 0 when it is done, 1 when it is not, 2 when it wants something, and 75 when the time is over.

        Raises:
            HeinzelError: If hz refuses, or does not run.
        """
        return wait_for(kernel.settings.state_dir, named, task, most, program)


__all__ = ["code_of", "register_outside_shell", "render_task", "wait_for"]
