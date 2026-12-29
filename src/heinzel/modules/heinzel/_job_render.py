"""How the terminal shows a Heinzel's jobs, its questions, its runs and what changed (ADR 0194).

The yes is a press in the app; here a question shows the same words. All of it is text, never markup: a Heinzel wrote
parts of it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_folder",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_setup",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._look_words",
    "heinzel.modules.heinzel._with_sound",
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
from heinzel.modules.heinzel._job_folder import agreed_to
from heinzel.modules.heinzel._job_limit import dollars
from heinzel.modules.heinzel._job_model import JobRunsOn, in_words, runs_words
from heinzel.modules.heinzel._job_models import (
    Access,
    HeinzelAsk,
    HeinzelJob,
    HeinzelJobs,
    JobRun,
    JobView,
    May,
    MayRead,
)
from heinzel.modules.heinzel._job_place_models import JobPlace, MayTools
from heinzel.modules.heinzel._job_setup import setup_lines, setup_of
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._job_unread import HEAD
from heinzel.modules.heinzel._look_words import look_words
from heinzel.modules.heinzel._other_models import NewState, OtherHeinzel
from heinzel.modules.heinzel._with_sound import WITH, rings

if TYPE_CHECKING:  # an hz of before there were reports on Today loads this file and knows neither
    from collections.abc import Sequence

    from heinzel.modules.heinzel._job_models import JobReport, JobReports
    from heinzel.modules.heinzel._model_names import TalkAsk
    from heinzel.modules.heinzel._own_ask_models import WakeAsk

_TELLS: Final = {
    "needs-you": "when something needs you",
    "every-time": "every time",
    "never": "never",
}
_NAMED: Final = 6
"""How many tools of a place a line names; the card in the app has them all."""
_THINKS: Final = {"quick": "quickly", "normal": "normally", "thorough": "thoroughly"}
"""Shown only when the person chose it; else hz does (ADR 0194)."""

_READ_BEFORE: Final = {
    "work-items": "your work items",
    "mail": "your mail",
    "calendar": "your calendar",
    "documents": "your documents",
    "messages": "your chat messages",
    "files": "a file you gave it",
    "web": "pages on the web",
    "heinzel": "what another Heinzel wrote",
    "server": "what a server you connected said",
    "plugin": "what came through a plugin",
    "elsewhere": "a message from another computer of yours",  # named by the hz that comes after this one
}
"""What was read before a question was written, in the words of the card in the app."""


def _local(moment: datetime) -> str:
    return f"{moment.astimezone():%a %d %b, %H:%M}"


def labelled(label: str, text: str, indent: str = "  ") -> list[str]:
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


def _job_lines(job: HeinzelJob, *, new: bool = True) -> list[str]:
    """What a job does and how; `new`: it may never have run, so that nobody knows the version of its model."""
    return [
        *labelled("What to do:", job.task),
        f"  Runs: {when_in_words(job.when)}",
        f"  Tells you: {_TELLS[job.tell]}{f', {WITH}' if rings(job) else ''}",
        *([f"  Thinks: {_THINKS[level]}"] if (level := getattr(job, "thinking", None)) is not None else []),
        *(
            [f"  Runs on: {in_words(chosen, version=new)}"]
            if (chosen := getattr(job, "runs_on", None)) is not None
            else []
        ),
        *(labelled("Why this one:", chosen.why) if chosen is not None and chosen.why else []),
        *([f"  Goes by the skill: {skill}"] if (skill := getattr(job, "skill", None)) else []),
        *(line for each in setup_lines(setup_of(job)) for line in labelled("Fixed for each run:", each)),
    ]


def _access_lines(access: Access, has: Access | None = None, servers: dict[str, list[str]] | None = None) -> list[str]:
    """What it may use; what it may not yet is marked, and what a yes takes away is named.

    `servers`: on a question, those of the folder's git.
    """
    if not access.may:
        lines = ["  May use: nothing of yours"]
    else:
        lines = [
            line
            for may in access.may
            for line in _entry_lines(may, new=has is not None and may not in has.may, servers=servers)
        ]
    gone = [may for may in has.may if may not in access.may] if has is not None else []
    for may in gone:
        lines += ["  No longer:", *(f"  {line}" for line in _entry_lines(may, new=False))]
    if sum(isinstance(may, MayTools) for may in access.may) > 1:
        lines.append("  What it finds at one of these places it may use at another.")
    return [*lines, "  Always waits for you: any spending, deleting for good, every email."]


def _named(words: list[str]) -> str:
    more = len(words) - _NAMED
    return ", ".join([*words[:_NAMED], *([f"and {more} more"] if more > 0 else [])])


def _place_lines(may: MayTools, mark: str) -> list[str]:
    its_word = may.place.startswith("mcp:") and bool(may.looks)
    named = "" if its_word else f" ({_named(may.looks)})"
    looks = f"look things up in {may.name}{named}" if may.looks else ""
    prepares = f"prepare changes in {may.name} ({_named(may.prepares)})" if may.prepares else ""
    waits = " Each change waits for your press." if may.changes else "" if its_word else " It changes nothing there."
    return [
        f"  May{mark}: {' and '.join(filter(None, (looks, prepares)))} by itself.{waits}",
        *([f"  {may.name} says these only read: {_named(may.looks)}. hz can't check that."] if its_word else []),
    ]


def _entry_lines(may: May, *, new: bool, servers: dict[str, list[str]] | None = None) -> list[str]:
    mark = " (new)" if new else ""
    if isinstance(may, MayRead):
        answers = " and write answers; each waits, whole, for your yes" if may.answers else ""
        return [f"  May{mark}: read your {WORDS[may.data]} by itself{answers}"]
    if isinstance(may, MayTools):
        return _place_lines(may, mark)
    how = "rehearse by itself in a copy of the folder" if may.rehearsal else "work by itself in the folder"
    return [*labelled(f"May{mark}: {how}", may.folder), *(f"  {line}" for line in agreed_to(may, servers))]


_NEW_STATE: Final[dict[NewState, str]] = {"pause": "pause", "resume": "go on", "retire": "retire"}


def _other_lines(who: str, ask: HeinzelAsk, other: OtherHeinzel) -> list[str]:
    """How another Heinzel would be, and how it is."""
    wish = f"would {_NEW_STATE[other.state]}" if other.state is not None else "would change"
    if other.until is not None:
        wish += f" until {_local(other.until)}"
    lines = labelled(f"{who}: another Heinzel {wish},", other.name, "")
    if other.job is not None:
        lines += [*labelled("Its job:", other.job.title), *_job_lines(other.job)]
    if other.job_is is not None:
        lines.append("  This job would be a new one." if other.job_is == "new" else "  This job would go:")
    if (new := other.itself) is not None:
        lines += labelled("Its new name:", new.name) if new.name is not None else []
        if new.look is not None:
            lines += labelled("Its new look:", new.looks or look_words(new.look, new.was_look or new.look))
        lines += labelled("There for:", new.role) if new.role is not None else []
        lines += labelled("Today it is there for:", ask.was_role) if ask.was_role else []
    if ask.touches and other.job_is is None:
        lines.append("  Today it is:")
    today = (line for job in ask.touches for line in [*labelled("Its job:", job.title), *_job_lines(job, new=False)])
    return [*lines, *(f"  {line}" for line in today)]


def _ask_lines(ask: HeinzelAsk) -> list[str]:
    who = "The Heinzel asks" if ask.by == "heinzel" else "Asked in your name"
    if ask.heinzel is not None:
        new = ask.heinzel
        lines = [
            *labelled(f"{who}: another Heinzel,", new.name, ""),
            *labelled("There for:", new.role),
            *(line for job in new.jobs for line in [*labelled("Its job:", job.title), *_job_lines(job)]),
            *_access_lines(new.access, servers=ask.servers),
        ]
    elif ask.job is not None:
        lines = labelled(f"{who}: its job would be another one,", ask.job.title, "")
        lines += _job_lines(ask.job)
        if ask.was is not None:
            lines += [
                "  Today it is:",
                *(f"  {line}" for line in [*labelled("Its job:", ask.was.title), *_job_lines(ask.was, new=False)]),
            ]
    elif ask.day is not None or ask.talk is not None or ask.wake is not None or ask.hears is not None:
        lines = _lines_beside(who, ask)
    elif ask.other is not None:
        lines = _other_lines(who, ask, ask.other)
    elif ask.role is not None:
        lines = labelled(f"{who}: to be there for something else:", ask.role.words, "")
        lines += labelled("Today it is there for:", ask.was_role) if ask.was_role else []
    else:
        lines = [f"{who}: what it may use in its jobs", *_access_lines(ask.access or Access(), ask.has, ask.servers)]
    lines += _marks(ask)
    return [*lines, "  You answer it with a press on the card in the app."] if ask.state == "open" else lines


def _marks(ask: HeinzelAsk) -> list[str]:
    """What stands below every question: who wanted it, what was read before, the reason, and what is in the way."""
    lines = list[str]()
    if ask.wanted_by:
        lines += labelled("An outside agent asked for this:", ask.wanted_by)
    if ask.after_reading:
        lines += _warning(getattr(ask, "heard", None))  # an hz in memory may hold a question that can't name it
    if ask.why:
        lines += labelled("The reason, in its own words:", ask.why)
    if ask.problem:
        lines += labelled("It could not work now:", ask.problem)
    return lines


def _warning(heard: "Sequence[str] | None") -> list[str]:
    """Whose words may be in a question, as the card says it: nothing where a yes sets only hz's own choices."""
    if heard is not None and not heard:
        return []
    named = [_READ_BEFORE.get(each, "") for each in heard or ()]
    what = "your data or something from outside"
    if named and all(named):
        what = " and ".join(filter(None, [", ".join(named[:-1]), named[-1]]))
    return [f"  Written after it read {what}; that may hold a stranger's words."]


def _lines_beside(who: str, ask: HeinzelAsk) -> list[str]:
    """What a Heinzel asks about its schedule, the day of its jobs or its talk."""
    if ask.wake is not None:
        return _wake_lines(who, ask.wake)
    if (hears := ask.hears) is not None:
        firm = f"it says it belongs to {hears.company}" if hears.company else "its AI company is not known"
        whose = f"{hears.agent} ({firm})"
        return [
            *labelled(f"{who}: may this agent hear what it read of your data ({', '.join(hears.kinds)}):", whose, ""),
            *(labelled("It asked for:", hears.task) if hears.task else []),
            *(labelled("The answer that waits:", hears.answer) if hears.answer else []),
            *([f"  {hears.more} more answers for it wait and go out as well."] if hears.more else []),
            *(["  Any program on this computer can use this name."] if not hears.token else []),
        ]
    return [f"{who}: {_day_words(ask.day) if ask.day is not None else _talk_words(ask.talk)}"]


def _wake_lines(who: str, wake: "WakeAsk") -> list[str]:
    """What a Heinzel asks about its own schedule."""
    lines = labelled(f"{who}: to wake itself:", wake.line, "")
    lines += [*labelled("With these words:", wake.prompt), f"  Notification: {wake.tell}"]
    lines += labelled("Runs on:", wake.runs_on) if wake.runs_on else []
    if wake.today is not None:
        lines += [*labelled("Today:", wake.today.line), *labelled("With these words:", wake.today.prompt)]
    return lines


def _talk_words(talk: "TalkAsk | None") -> str:
    """What a Heinzel asks about the model and effort of the talk."""
    if talk is None:
        return ""
    return f"to answer you with {talk.would.title}{f', {talk.would.effort_title}' if talk.would.effort_title else ''}"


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
    on = f", on {runs_words(run.ran_on)}" if run.ran_on is not None else ""
    return f"{_local(run.started_at)}{meant}  {run.outcome}{on}{reason}  ({run.run_id})"


def runs_on_lines(on: JobRunsOn) -> list[str]:
    """What a job runs on, by name, what was chosen for it, and why it is something else."""
    another = on.chosen if on.instead else ""
    return [
        *labelled("Runs on:", on.words),
        *(labelled("Chosen for it:", another) if another else []),
        *(labelled("Why this one:", on.why) if on.why else []),
        *([f"  {on.instead}"] if on.instead else []),
        *(labelled("It could not run now:", on.problem) if on.problem else []),
    ]


def _view_lines(view: JobView) -> list[str]:
    lines = [*labelled("Job:", view.job.title, ""), f"  Now: {view.state}  ({view.job.job_id})"]
    on: JobRunsOn | None = view.runs_on
    lines += _job_lines(view.job if on is None else view.job.model_copy(update={"runs_on": None}))
    lines += runs_on_lines(on) if on is not None else []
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
    parts = [Text("\n".join(labelled("There for:", result.role or "nothing said yet", "")))]
    if result.problem:
        parts.append(Text("\n".join(["", *labelled("It can't work now, its jobs wait:", result.problem, "")])))
    parts += [Text("\n".join(["", *_view_lines(view)])) for view in result.jobs]
    if not result.jobs:
        parts.append(Text("\nNo jobs yet."))
    else:
        parts.append(Text(f"\n{_limit_line(result.limit, result.session_id)}"))
    missing = [f"  {said}" for each in result.sources if (said := each.problem or each.partly)]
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
    lines = labelled(f"{each.name}, {made}:", each.title, "")
    if each.problem and each.failed_at is not None:
        lines += labelled(f"The run of {_local(each.failed_at)} did not get done:", each.problem)
    if each.running:
        lines.append("  It is being written now.")
    return [*lines, *_unread_lines(each.unread), *([each.report] if each.report else [])]


def render_places(result: list[JobPlace]) -> RenderableType:
    """One line for each place."""
    return Text("\n".join(f"{each.name}  ({each.place})" for each in result) or "No place offers a Heinzel anything.")


def render_run(run: JobRun) -> RenderableType:
    """How it went, and the report."""
    return Text("\n".join(_whole_run(run)))


# What changed ---------------------------------------------------------------------------------------------------------

_LABELS: Final[dict[What, str]] = {
    "role": "There for",
    "name": "Name",
    "look": "Look",
    "tags": "Tags",
    "title": "Name",
    "task": "What to do",
    "when": "Runs",
    "tell": "Tells you",
    "with_sound": "Sound",
    "thinking": "Thinks",
    "skill": "Goes by the skill",
    "runs_on": "Runs on",
    "setup": "Fixed for its runs",
    "today": "On Today",
    "state": "State",
    "model": "Answers here with",
    "effort": "Effort here",
    "called": "Name",
    "shows": "Shows",
    "place": "Stands",
    "size": "Size",
    "order": "Place on Today",
    "every": "How often it is new",
    "native": "On your devices",
    "reach": "Near is",
    "where": "Where",
}


def _who(change: HeinzelChange) -> str:
    if change.undoes:
        return "You took a change back"
    if change.by == "person":
        return "You"
    read = " after it had read your data or something from outside" if change.after_reading else ""
    return f"The Heinzel{read}{', with your yes' if change.asked else ''}"


def _part_lines(part: ChangePart) -> list[str]:
    now = labelled(f"{_LABELS[part.what]}:", part.now or "nothing")
    return [*now, *labelled("Before:", part.was, "    ")] if part.was else now


def _undo_lines(change: HeinzelChange, session: str, newest: str) -> list[str]:
    if change.undone:
        return ["  Undone."]
    if change.undo is None:
        return [f"  No Undo: {change.no_undo}."] if change.no_undo else []
    also = "".join(f" --also {each.change_id}" for each in change.undo.also)
    return [
        *(line for each in change.undo.also for line in labelled("Undo takes back too:", each.line)),
        f"  Undo: hz heinzel undo-change {session} {change.change_id}{also} --newest {newest}",
    ]


def _change_lines(change: HeinzelChange, session: str, newest: str) -> list[str]:
    return [
        *labelled(f"{_local(change.at)}  {_who(change)}:", change.line, ""),
        *(labelled("Why, in its own words:", change.why) if change.why else []),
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
