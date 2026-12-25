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
from datetime import datetime
from typing import Final

from rich.console import Group, RenderableType
from rich.text import Text

from heinzel.modules.heinzel._data_journal import WORDS
from heinzel.modules.heinzel._job_commands import TOGETHER
from heinzel.modules.heinzel._job_models import HeinzelAsk, HeinzelJob, HeinzelJobs, JobRun, JobView, MayCommands
from heinzel.modules.heinzel._job_times import when_in_words

_TELLS: Final = {
    "needs-you": "when something needs you",
    "every-time": "every time",
    "never": "never",
}
_STATES: Final = {"waiting": "waits for your yes", "on": "on", "paused": "paused"}


def _local(moment: datetime) -> str:
    return f"{moment.astimezone():%a %d %b, %H:%M}"


def _job_lines(job: HeinzelJob, approved: HeinzelJob | None = None) -> list[str]:
    """Every word of a job; what the approved one may not do yet is marked."""
    lines = [
        f"  Task: {job.task}",
        f"  Runs: {when_in_words(job.when)}",
        f"  Tells you: {_TELLS[job.tell]}",
        f"  Longest turn: {job.minutes} min",
    ]
    if not job.may:
        lines.append("  May: only think and write its report")
    for may in job.may:
        mark = " (new)" if approved is not None and may not in approved.may else ""
        if isinstance(may, MayCommands):
            lines.append(f"  May{mark}: run these programs in {may.folder}, with your rights")
            for number, command in enumerate(may.commands, 1):
                lines.append(f"    {number}. {command.says}")
                lines.append(f"       {shlex.join(command.argv)}  (at most {command.timeout_seconds} s)")
                if command.codes != [0]:
                    codes = ", ".join(map(str, command.codes))
                    lines.append(f"       Exit codes that count as an answer: {codes}")
                if command.keep:
                    lines.append(f"       The Heinzel hears only: {', '.join(command.keep)}")
                if command.reading:
                    lines.append(f"       How to read it: {command.reading}")
        else:
            lines.append(f"  May{mark}: read your {WORDS[may.data]}, in this job")
    if any(isinstance(may, MayCommands) for may in job.may):
        lines.append(f"  All commands of one run together: at most {TOGETHER.total_seconds() / 60:.0f} minutes")
    return lines


def _ask_lines(ask: HeinzelAsk) -> list[str]:
    who = "The Heinzel asks" if ask.by == "heinzel" else "Asked by you"
    if ask.job is not None:
        lines = [f"{who}: {ask.job.title}", *_job_lines(ask.job, ask.approved)]
    elif ask.heinzel is not None:
        lines = [f"{who}: another Heinzel, {ask.heinzel.name}", f"  Role: {ask.heinzel.role}"]
        for job in ask.heinzel.jobs:
            lines += [f"  Job: {job.title}", *(f"  {line}" for line in _job_lines(job))]
    else:
        lines = [f"{who}: a move to the workspace {ask.move.workspace if ask.move is not None else ''}"]
    if ask.takes_over is not None:
        lines.append(f"  Does this today: {ask.takes_over.what} ({ask.takes_over.where})")
        lines.append(
            "  Both run for now." if ask.takes_over.beside else "  You switch the old one off; hz does not do it."
        )
    if ask.why:
        lines.append(f"  Its reason, in its own words: {ask.why}")
    return lines


def _answering(ask: HeinzelAsk) -> str:
    return f"  To answer: hz heinzel answer-ask {ask.session_id} {ask.ask_id} {ask.digest} yes   (or: no)"


def render_ask(ask: HeinzelAsk) -> RenderableType:
    """A question with every word of what is asked."""
    return Text("\n".join([*_ask_lines(ask), *([_answering(ask)] if ask.state == "open" else [])]))


def _run_line(run: JobRun) -> str:
    meant = f", meant for {_local(run.meant_for)}" if run.meant_for is not None else ", tried by you"
    reason = f": {run.reason}" if run.reason else ""
    return f"{_local(run.started_at)}{meant}  {run.outcome}{reason}  ({run.run_id})"


def _view_lines(view: JobView) -> list[str]:
    lines = [f"{view.job.title}: {_STATES[view.state]}  ({view.job.job_id})"]
    if view.state != "waiting":
        lines += _job_lines(view.job)
    if view.problem:
        lines.append(f"  Can't run now: {view.problem}")
    if view.next_run is not None:
        lines.append(f"  Next: {_local(view.next_run)}")
    if view.last_run is not None:
        lines.append(f"  Last: {_run_line(view.last_run)}")
    return lines


def render_jobs(result: HeinzelJobs) -> RenderableType:
    """The role, every job, and every open question with the command that answers it."""
    parts = [Text(f"Role: {result.role or 'none yet'}")]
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
