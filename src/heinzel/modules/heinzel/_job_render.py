"""How the terminal shows a Heinzel's jobs, its questions, its runs and what changed (ADR 0194).

The yes is a press in the app; here a question shows the same words. All of it is text, never markup: a Heinzel wrote
parts of it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_unread",
]

import shutil
import textwrap
from datetime import datetime
from typing import TYPE_CHECKING, Final

from rich.cells import cell_len, chop_cells
from rich.console import Group, RenderableType
from rich.text import Text

from heinzel.modules.heinzel._change_models import ChangePart, HeinzelChange, HeinzelChanges, What
from heinzel.modules.heinzel._data_journal import WORDS
from heinzel.modules.heinzel._job_day import DayAsk, DayLimit
from heinzel.modules.heinzel._job_limit import dollars
from heinzel.modules.heinzel._job_models import (
    Access,
    HeinzelAsk,
    HeinzelJob,
    HeinzelJobs,
    JobRun,
    JobView,
    MayFolder,
    MayRead,
)
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._job_unread import HEAD
from heinzel.modules.heinzel._other_models import NewState, OtherHeinzel

if TYPE_CHECKING:  # an hz of before there were reports on Today loads this file and knows neither
    from heinzel.modules.heinzel._job_models import JobReport, JobReports

_TELLS: Final = {
    "needs-you": "when something needs you",
    "every-time": "every time",
    "never": "never",
}
_THINKS: Final = {"quick": "quickly", "normal": "normally", "thorough": "thoroughly"}
"""Shown only when the person chose it; else hz does (ADR 0194)."""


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


def _job_lines(job: HeinzelJob) -> list[str]:
    return [
        *_said("What to do:", job.task),
        f"  Runs: {when_in_words(job.when)}",
        f"  Tells you: {_TELLS[job.tell]}",
        *([f"  Thinks: {_THINKS[level]}"] if (level := getattr(job, "thinking", None)) is not None else []),
    ]


def _access_lines(access: Access, has: Access | None = None) -> list[str]:
    """What it may use; what it may not yet is marked, and what a yes takes away is named."""
    if not access.may:
        lines = ["  May use: nothing of yours"]
    else:
        lines = [line for may in access.may for line in _entry_lines(may, new=has is not None and may not in has.may)]
    gone = [may for may in has.may if may not in access.may] if has is not None else []
    for may in gone:
        lines += ["  No longer:", *(f"  {line}" for line in _entry_lines(may, new=False))]
    return [*lines, "  Always waits for you: any spending, deleting for good, every email."]


def _entry_lines(may: MayFolder | MayRead, *, new: bool) -> list[str]:
    mark = " (new)" if new else ""
    if isinstance(may, MayRead):
        return [f"  May{mark}: read your {WORDS[may.data]} by itself"]
    return [
        *_said(f"May{mark}: work by itself, with your rights, in the folder", may.folder),
        "  With files, any command and the network. hz can't see what a program does.",
    ]


_NEW_STATE: Final[dict[NewState, str]] = {"pause": "pause", "resume": "go on", "retire": "retire"}


def _other_lines(who: str, ask: HeinzelAsk, other: OtherHeinzel) -> list[str]:
    """How another Heinzel would be, and how it is."""
    wish = f"would {_NEW_STATE[other.state]}" if other.state is not None else "would change"
    lines = _said(f"{who}: another Heinzel {wish},", other.name, "")
    if other.job is not None:
        lines += [*_said("Its job:", other.job.title), *_job_lines(other.job)]
    if ask.touches:
        lines.append("  Today it is:")
    today = (line for job in ask.touches for line in [*_said("Its job:", job.title), *_job_lines(job)])
    return [*lines, *(f"  {line}" for line in today)]


def _ask_lines(ask: HeinzelAsk) -> list[str]:
    who = "The Heinzel asks" if ask.by == "heinzel" else "Asked in your name"
    if ask.heinzel is not None:
        new = ask.heinzel
        lines = [
            *_said(f"{who}: another Heinzel,", new.name, ""),
            *_said("There for:", new.role),
            *(line for job in new.jobs for line in [*_said("Its job:", job.title), *_job_lines(job)]),
            *_access_lines(new.access),
        ]
    elif ask.job is not None:
        lines = _said(f"{who}: its job would be another one,", ask.job.title, "")
        lines += _job_lines(ask.job)
        if ask.was is not None:
            lines += [
                "  Today it is:",
                *(f"  {line}" for line in [*_said("Its job:", ask.was.title), *_job_lines(ask.was)]),
            ]
    elif ask.day is not None:
        lines = [f"{who}: {_day_words(ask.day)}"]
    elif ask.other is not None:
        lines = _other_lines(who, ask, ask.other)
    elif ask.role is not None:
        lines = _said(f"{who}: to be there for something else:", ask.role.words, "")
        lines += _said("Today it is there for:", ask.was_role) if ask.was_role else []
    else:
        lines = [f"{who}: what it may use in its jobs", *_access_lines(ask.access or Access(), ask.has)]
    if ask.after_reading:
        lines.append("  Written after it read your data or something from outside; that may hold a stranger's words.")
    if ask.why:
        lines += _said("The reason, in its own words:", ask.why)
    if ask.problem:
        lines += _said("It could not work now:", ask.problem)
    return [*lines, "  You answer it with a press on the card in the app."] if ask.state == "open" else lines


def _day_words(day: DayAsk) -> str:
    """What a Heinzel asks about the limit of its jobs."""
    if day.no_limit:
        return "no limit for its jobs any more, today included"
    if day.usd is None:
        return "its jobs go on today, for as much as the limit of a day once more"
    more = f"its jobs may use {dollars(day.usd)} a day"
    return f"{more}, and today up to {dollars(day.usd)} on top of what they have used" if day.go_on else more


def render_ask(ask: HeinzelAsk) -> RenderableType:
    """A question with every word of what is asked."""
    return Text("\n".join(_ask_lines(ask)))


def _run_line(run: JobRun) -> str:
    meant = f", meant for {_local(run.meant_for)}" if run.meant_for is not None else ""
    reason = f": {run.reason}" if run.reason else ""
    return f"{_local(run.started_at)}{meant}  {run.outcome}{reason}  ({run.run_id})"


def _view_lines(view: JobView) -> list[str]:
    lines = [*_said("Job:", view.job.title, ""), f"  Now: {view.state}  ({view.job.job_id})"]
    lines += _job_lines(view.job)
    if view.next_run is not None:
        lines.append(f"  Next: {_local(view.next_run)}")
    if view.last_run is not None:
        lines.append(f"  Last: {_run_line(view.last_run)}")
    return lines


def _limit_line(limit: DayLimit, session: str) -> str:
    """What the jobs may use in a day, and whether they wait for the next one."""
    used = f"about {dollars(limit.used_usd)} used today at list prices"
    if limit.until is not None:
        return f"Paused until tomorrow: {used}, the limit of a day. To go on today: hz heinzel go-on {session}"
    most = f"{dollars(limit.usd)} at most" if limit.usd is not None else "no limit"
    if limit.unpriced:
        return f"A day: {most}, but hz knows no price for the AI of its latest run, so the limit can't hold its jobs"
    finished = "; a run that has begun is finished" if limit.usd is not None else ""
    return f"A day: {most}, {used}{'; you let them go on' if limit.went_on else ''}{finished}"


def render_jobs(result: HeinzelJobs) -> RenderableType:
    """What it is there for, every job, what it may use, and every open question."""
    parts = [Text("\n".join(_said("There for:", result.role or "nothing said yet", "")))]
    if result.problem:
        parts.append(Text("\n".join(["", *_said("It can't work now, its jobs wait:", result.problem, "")])))
    parts += [Text("\n".join(["", *_view_lines(view)])) for view in result.jobs]
    if not result.jobs:
        parts.append(Text("\nNo jobs yet."))
    else:
        parts.append(Text(f"\n{_limit_line(result.limit, result.session_id)}"))
    missing = [f"  {each.problem}" for each in result.sources if each.problem]
    parts.append(Text("\n".join(["", "In its jobs:", *_access_lines(result.access), *missing])))
    parts += [Text("\n".join(["", *_ask_lines(ask)])) for ask in result.asks]
    if result.jobs and not result.service:
        parts.append(
            Text("\nThe background service is off, so no job starts by itself. Switch it on: hz system daemon install")
        )
    return Group(*parts)


def _whole_run(run: JobRun) -> list[str]:
    return [_run_line(run), *_unread_lines(run.unread), *([run.report] if run.report else [])]


def _unread_lines(unread: list[str]) -> list[str]:
    return [HEAD, *(f"  {each}" for each in unread)] if unread else []


def render_runs(runs: list[JobRun]) -> RenderableType:
    """One line for each run, with its report."""
    if not runs:
        return Text("This job has not run yet.")
    return Text("\n\n".join("\n".join(_whole_run(run)) for run in runs))


def render_reports(result: "JobReports") -> RenderableType:
    """Each report under its job, with the time it was made."""
    if not result.reports:
        return Text("No job stands on Today.")
    return Text("\n\n".join("\n".join(_report_lines(each)) for each in result.reports))


def _report_lines(each: "JobReport") -> list[str]:
    made = f"made {_local(each.made_at)}" if each.made_at is not None else "no report yet"
    lines = _said(f"{each.name}, {made}:", each.title, "")
    if each.problem and each.failed_at is not None:
        lines += _said(f"The run of {_local(each.failed_at)} did not get done:", each.problem)
    if each.running:
        lines.append("  It is being written now.")
    return [*lines, *_unread_lines(each.unread), *([each.report] if each.report else [])]


def render_run(run: JobRun) -> RenderableType:
    """How it went, and the report."""
    return Text("\n".join(_whole_run(run)))


# What changed ---------------------------------------------------------------------------------------------------------

_LABELS: Final[dict[What, str]] = {
    "role": "There for",
    "name": "Name",
    "look": "Look",
    "title": "Name",
    "task": "What to do",
    "when": "Runs",
    "tell": "Tells you",
    "today": "On Today",
    "state": "State",
}


def _who(change: HeinzelChange) -> str:
    if change.undoes:
        return "You took a change back"
    if change.by == "person":
        return "You"
    read = " after it had read your data or something from outside" if change.after_reading else ""
    return f"The Heinzel{read}{', with your yes' if change.asked else ''}"


def _part_lines(part: ChangePart) -> list[str]:
    now = _said(f"{_LABELS[part.what]}:", part.now or "nothing")
    return [*now, *_said("Before:", part.was, "    ")] if part.was else now


def _undo_lines(change: HeinzelChange, session: str, newest: str) -> list[str]:
    if change.undone:
        return ["  Undone."]
    if change.undo is None:
        return [f"  No Undo: {change.no_undo}."] if change.no_undo else []
    also = "".join(f" --also {each.change_id}" for each in change.undo.also)
    return [
        *(line for each in change.undo.also for line in _said("Undo takes back too:", each.line)),
        f"  Undo: hz heinzel undo-change {session} {change.change_id}{also} --newest {newest}",
    ]


def _change_lines(change: HeinzelChange, session: str, newest: str) -> list[str]:
    return [
        *_said(f"{_local(change.at)}  {_who(change)}:", change.line, ""),
        *(_said("Why, in its own words:", change.why) if change.why else []),
        *(line for part in change.parts if change.kind == "changed" for line in _part_lines(part)),
        *_undo_lines(change, session, newest),
    ]


def render_changes(result: HeinzelChanges) -> RenderableType:
    """Each change with what was there before, and how to take it back."""
    if not result.changes:
        return Text("Nothing has changed yet.")
    newest = result.changes[0].change_id
    parts = ["\n".join(_change_lines(each, result.session_id, newest)) for each in result.changes]
    return Text("\n\n".join([*parts, *(["There are older ones: --limit 200"] if result.more else [])]))
