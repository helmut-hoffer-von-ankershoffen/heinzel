"""How the terminal shows a Heinzel's jobs, its questions and its runs (ADR 0194).

A yes at the terminal is given to what stands here, so a question shows every word of what is approved. All of it is
text, never markup: a Heinzel or a program wrote parts of it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_commands",
    "heinzel.modules.heinzel._job_times",
]

import shlex
import shutil
import textwrap
from datetime import datetime
from typing import Final

from rich.cells import cell_len, chop_cells
from rich.console import Group, RenderableType
from rich.text import Text

from heinzel.modules.heinzel._data_journal import WORDS
from heinzel.modules.heinzel._job_commands import TOGETHER
from heinzel.modules.heinzel._job_models import (
    HeinzelAsk,
    HeinzelJob,
    HeinzelJobs,
    JobRun,
    JobView,
    MayCommands,
    MayRead,
)
from heinzel.modules.heinzel._job_times import when_in_words

_TELLS: Final = {
    "needs-you": "when something needs you",
    "every-time": "every time",
    "never": "never",
}
_STATES: Final = {"waiting": "waits for your yes", "on": "on", "paused": "paused"}


def _local(moment: datetime) -> str:
    return f"{moment.astimezone():%a %d %b, %H:%M}"


def _said(label: str, text: str, indent: str = "  ") -> list[str]:
    """One text of the job behind its label, or, when it is longer than a line, below it with a bar before every line.

    Somebody else may have written it, so no part of it may begin a line the way hz's own lines do, also not because
    the terminal breaks a long one.
    """
    columns = max(40, min(100, shutil.get_terminal_size().columns))
    lines = [line.expandtabs(4) for line in text.splitlines()] or [""]
    if len(lines) == 1 and cell_len(f"{indent}{label} {lines[0]}") < columns:
        return [f"{indent}{label} {lines[0]}".rstrip()]
    room = columns - len(indent) - 5
    pieces = [piece for line in lines for piece in _wrapped(line, room)]
    return [f"{indent}{label}", *(f"{indent}  │ {piece}".rstrip() for piece in pieces)]


def _wrapped(line: str, room: int) -> list[str]:
    words = textwrap.wrap(line, room, replace_whitespace=False, drop_whitespace=False, break_on_hyphens=False)
    return [piece for each in words for piece in chop_cells(each, room)] or [""]


def _changed(label: str, now: str, before: str | None) -> list[str]:
    """A text of the job; a change of an approved one says so, with what stands until the yes."""
    if before is None or before == now:
        return _said(f"{label}:", now)
    return [*_said(f"{label} (changed):", now), *_said("Before:", before or "nothing", "    ")]


def _plain(job: HeinzelJob) -> list[tuple[str, str]]:
    return [
        ("Name", job.title),
        ("Task", job.task),
        ("Runs", when_in_words(job.when)),
        ("Tells you", _TELLS[job.tell]),
        ("Longest turn", f"{job.minutes} min"),
    ]


def _job_lines(job: HeinzelJob, approved: HeinzelJob | None = None) -> list[str]:
    """Every word of a job; what the approved one does not say is marked, and what the change takes away is named."""
    before = dict(_plain(approved)) if approved is not None else {}
    lines = [
        line
        for label, text in _plain(job)
        if label != "Name" or before.get(label, text) != text  # it stands above them
        for line in _changed(label, text, before.get(label))
    ]
    if not job.may:
        lines.append("  May: only think and write its report")
    for may in job.may:
        lines += _entry_lines(may, " (new)" if approved is not None and may not in approved.may else "")
    if any(isinstance(may, MayCommands) for may in job.may):
        lines += [
            f"  All commands of one run together: at most {TOGETHER.total_seconds() / 60:.0f} minutes",
            "  Always waits for you: any spending, deleting for good, every email.",
            "  hz can't see what a program does: say no to one that does any of these.",
        ]
    for may in approved.may if approved is not None else []:
        if may not in job.may:
            lines += ["  This change takes away:", *(f"  {line}" for line in _entry_lines(may, ""))]
    return lines


def _entry_lines(may: MayCommands | MayRead, mark: str) -> list[str]:
    if isinstance(may, MayRead):
        return [f"  May{mark}: read your {WORDS[may.data]}, in this job"]
    lines = _said(f"May{mark}: run these programs with your rights, in the folder", may.folder)
    for number, command in enumerate(may.commands, 1):
        lines += _said(f"{number}.", command.says, "    ")
        lines += _said("Runs:", shlex.join(command.argv), "       ")
        lines.append(f"       At most {command.timeout_seconds} s")
        if command.codes != [0]:
            lines.append(f"       Exit codes that count as an answer: {', '.join(map(str, command.codes))}")
        if command.keep:
            lines += _said("The Heinzel hears only:", ", ".join(command.keep), "       ")
        if command.reading:
            lines += _said("How to read it:", command.reading, "       ")
    return lines


def _ask_lines(ask: HeinzelAsk) -> list[str]:
    who = "The Heinzel asks" if ask.by == "heinzel" else "Asked in your name"
    if ask.job is not None:
        lines = [*_said(f"{who}:", ask.job.title, ""), *_job_lines(ask.job, ask.approved)]
    elif ask.heinzel is not None:
        lines = [*_said(f"{who}: another Heinzel,", ask.heinzel.name, ""), *_said("Role:", ask.heinzel.role)]
        for job in ask.heinzel.jobs:
            lines += [*_said("Job:", job.title), *(f"  {line}" for line in _job_lines(job))]
    else:
        lines = _said(f"{who}: a move to the workspace", ask.move.workspace if ask.move is not None else "", "")
    if ask.takes_over is not None:
        lines += [*_said("Does this today:", ask.takes_over.what), *_said("Where:", ask.takes_over.where)]
        lines.append(
            "  Both run for now." if ask.takes_over.beside else "  You switch the old one off; hz does not do it."
        )
    if ask.why:
        lines += _said("The reason, in its own words:", ask.why)
    return lines


def _answering(ask: HeinzelAsk) -> str:
    return f"  To answer: hz heinzel answer-ask {ask.session_id} {ask.ask_id} {ask.digest} yes   (or: no)"


def render_job(job: HeinzelJob) -> RenderableType:
    """A job as it is approved, before it runs again."""
    return Text("\n".join([*_said("Job:", job.title, ""), *_job_lines(job)]))


def render_ask(ask: HeinzelAsk) -> RenderableType:
    """A question with every word of what is asked."""
    return Text("\n".join([*_ask_lines(ask), *([_answering(ask)] if ask.state == "open" else [])]))


def _run_line(run: JobRun) -> str:
    meant = f", meant for {_local(run.meant_for)}" if run.meant_for is not None else ", tried by you"
    reason = f": {run.reason}" if run.reason else ""
    return f"{_local(run.started_at)}{meant}  {run.outcome}{reason}  ({run.run_id})"


def _view_lines(view: JobView) -> list[str]:
    lines = [*_said("Job:", view.job.title, ""), f"  Now: {_STATES[view.state]}  ({view.job.job_id})"]
    if view.state != "waiting":
        lines += _job_lines(view.job)
    if view.problem:
        lines += _said("Can't run now:", view.problem)
    if view.next_run is not None:
        lines.append(f"  Next: {_local(view.next_run)}")
    if view.last_run is not None:
        lines.append(f"  Last: {_run_line(view.last_run)}")
    return lines


def render_jobs(result: HeinzelJobs) -> RenderableType:
    """The role, every job, and every open question with the command that answers it."""
    parts = [Text("\n".join(_said("Role:", result.role or "none yet", "")))]
    parts += [Text("\n".join(["", *_view_lines(view)])) for view in result.jobs]
    if not result.jobs:
        parts.append(Text("\nNo jobs yet."))
    parts += [Text("\n".join(["", *_ask_lines(ask), _answering(ask)])) for ask in result.asks]
    if result.jobs and not result.service:
        parts.append(Text("\nThe background service does not run, so no job starts by itself."))
    return Group(*parts)


def render_runs(runs: list[JobRun]) -> RenderableType:
    """One line for each run, with its report."""
    if not runs:
        return Text("This job has not run yet.")
    return Text("\n\n".join("\n".join([_run_line(run), *([run.report] if run.report else [])]) for run in runs))


def render_run(run: JobRun) -> RenderableType:
    """The report, then what each command said."""
    lines = [_run_line(run), *([run.report] if run.report else [])]
    for answer in run.answers:
        code = f", exit code {answer.exit_code}" if answer.exit_code is not None else ""
        lines += ["", f"{answer.says}: {answer.outcome}{code}, {answer.seconds:.1f} s", f"$ {answer.command}"]
        lines += [answer.output] if answer.output else []
        lines += [f"({answer.note})"] if answer.note else []
    return Text("\n".join(lines))
