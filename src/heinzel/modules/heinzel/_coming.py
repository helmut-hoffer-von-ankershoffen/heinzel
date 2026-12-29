"""What all Heinzels do by themselves in the next days: their jobs and their own schedules, by day and time.

One row for each thing and day: a job that comes every ten minutes is one row that says from when to when and how often.
A paused one stands where it would come, so that a person sees what they miss.

An entry that waits for something, such as rain, has no time to stand at: hz only looks every few minutes. It is
listed beside the days, in words.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._own_entries",
    "heinzel.modules.heinzel._own_page_models",
    "heinzel.modules.heinzel._own_reach",
    "heinzel.modules.heinzel._own_standing",
    "heinzel.modules.heinzel._own_times",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._rule_sides",
    "heinzel.modules.heinzel._user_chat",
]

from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from pydantic import Field
from rich.console import RenderableType
from rich.text import Text

from heinzel import CurrentUser, Kernel, Module
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_limit import limit_of
from heinzel.modules.heinzel._job_operations import HEADS
from heinzel.modules.heinzel._job_reader import is_the_owner
from heinzel.modules.heinzel._job_times import times_between, when_in_words, zone_name
from heinzel.modules.heinzel._other_heinzels import Living, Others
from heinzel.modules.heinzel._own_entries import entries_of
from heinzel.modules.heinzel._own_page_models import watches
from heinzel.modules.heinzel._own_reach import service_runs
from heinzel.modules.heinzel._own_standing import standing_entry
from heinzel.modules.heinzel._own_times import Kept, next_own, when_of
from heinzel.modules.heinzel._rule_models import rule_in
from heinzel.modules.heinzel._rule_sides import for_others
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.spec._model import BaseModel

MOST_DAYS = 14
_MOST = 24 * 60 // 5 * MOST_DAYS
"""More times than anything can have in these days."""

type ComingState = Literal["on", "paused", "waits"]


type _Slots = list[tuple[datetime, ComingState]]


class Coming(BaseModel):
    """One thing a Heinzel does by itself on one day."""

    session_id: SessionId = Field(description="The Heinzel.")
    name: str = Field(description="What it is called.")
    kind: Literal["job", "own"] = Field(description="A job, or an entry of its own schedule.")
    id: str = Field(description="The job, or the entry of its own schedule.")
    title: str = Field(description="What it does.")
    day: date = Field(description="The day, in the zone of the times.")
    first: datetime = Field(description="When it comes that day, or comes first.")
    last: datetime = Field(description="When it comes last that day; the same as `first` when it comes once.")
    times: int = Field(description="How often it comes that day.")
    state: ComingState = Field(
        description="`paused`: it would come then, and does not. `waits`: its jobs reached what they may cost, or its "
        "AI doesn't answer; its own page says which."
    )
    standing: bool = Field(description="Whether hz set it for every Heinzel, like thinking back on the day at night.")


class Watching(BaseModel):
    """One thing a Heinzel does when something is so, at a time nobody knows before."""

    session_id: SessionId = Field(description="The Heinzel.")
    name: str = Field(description="What it is called.")
    kind: Literal["job", "own"] = Field(default="own", description="A job, or an entry of its own schedule.")
    id: str = Field(description="The job, or the entry of its own schedule.")
    title: str = Field(description="What it does.")
    when: str = Field(description="What it waits for, in words, such as “when it rains, from 08:00 to 22:00”.")
    paused: bool = Field(description="Whether it rests now, so that it does not come.")


class ComingDays(BaseModel):
    """What all Heinzels do by themselves in the next days."""

    zone: str = Field(description="The zone of the times.")
    until: datetime = Field(description="Up to here it was looked.")
    service: bool = Field(description="Whether the background service runs, which starts all of it.")
    rows: list[Coming] = Field(default_factory=list[Coming], description="By time, the soonest first.")
    watching: list[Watching] = Field(
        default_factory=list[Watching], description="What comes when something is so, and so at no time known before."
    )


def _by_day(slots: _Slots) -> Iterable[tuple[date, ComingState, list[datetime]]]:
    days = dict[tuple[date, ComingState], list[datetime]]()
    for slot, state in slots:
        days.setdefault((slot.astimezone().date(), state), []).append(slot)
    return ((day, state, each) for (day, state), each in days.items())


def _own_slots(each: Kept, now: datetime, until: datetime) -> _Slots:
    """The times of an entry; one that is paused until somebody says is paused at all of them."""
    if each.over(now):
        return []
    pause, slots = each.entry.pause, list[tuple[datetime, ComingState]]()
    after, left = max(now, each.since), _MOST if each.left is None else each.left
    while len(slots) < _MOST and left > 0 and (slot := next_own(each.entry.when, after)) is not None and slot <= until:
        rests = pause is not None and (pause.until is None or slot < pause.until)
        slots.append((slot, "paused" if rests else "on"))
        after, left = slot, left if rests else left - 1
    return slots


def _what(kept: Kept, *, hears_all: bool) -> str:
    """What an entry does, for whoever may hear it."""
    hidden = (kept.entry.after_reading or rule_in(kept.entry.when) is not None) and not hears_all
    return "Left out here: it may repeat private data." if hidden else kept.entry.what


def _watching(crud: SessionCrud, one: Living, now: datetime, *, hears_all: bool) -> list[Watching]:
    found = [
        Watching(
            session_id=one.session,
            name=one.name,
            kind="job",
            id=job.job.job_id,
            title=job.job.title if hears_all else "Left out here: it runs on a trigger.",
            when=when_in_words(job.job.when) if hears_all else for_others(job.job.when, when_in_words),
            paused=job.paused,
        )
        for job in one.jobs
        if rule_in(job.job.when) is not None
    ]
    for kept in entries_of(crud, one.session, one.events, now):
        if (not watches(kept.entry.when) and rule_in(kept.entry.when) is None) or kept.over(now):
            continue
        title = _what(kept, hears_all=hears_all)
        found.append(
            Watching(
                session_id=one.session,
                name=one.name,
                id=kept.entry.entry_id,
                title=title[:1].upper() + title[1:],
                when=when_of(kept.entry.when, now)
                if hears_all
                else for_others(kept.entry.when, lambda when: when_of(when, now)),
                paused=kept.entry.rests(now),
            )
        )
    return found


def _of_one(  # noqa: PLR0913 - one Heinzel, which days, and what the caller knows
    crud: SessionCrud, one: Living, now: datetime, until: datetime, *, stuck: bool, hears_all: bool
) -> list[Coming]:
    held = until if stuck else limit_of(crud, one.session).until
    rows = list[Coming]()

    def add(kind: Literal["job", "own"], what: str, title: str, slots: _Slots, *, standing: bool = False) -> None:
        rows.extend(
            Coming(
                session_id=one.session,
                name=one.name,
                kind=kind,
                id=what,
                title=title[:1].upper() + title[1:],
                day=day,
                first=each[0],
                last=each[-1],
                times=len(each),
                state=state,
                standing=standing,
            )
            for day, state, each in _by_day(slots)
        )

    def stands(slot: datetime, *, paused: bool, until: datetime | None) -> ComingState:
        if paused and (until is None or slot < until):
            return "paused"
        return "waits" if held is not None and slot < held else "on"

    for job in one.jobs:
        times = times_between(job.job.when, now, until, _MOST)
        slots: _Slots = [(slot, stands(slot, paused=job.paused, until=job.until)) for slot in times]
        add("job", job.job.job_id, job.job.title, slots)
    for kept in entries_of(crud, one.session, one.events, now):
        if watches(kept.entry.when) or rule_in(kept.entry.when) is not None:
            continue
        title = _what(kept, hears_all=hears_all)
        standing = standing_entry(kept.entry.entry_id) is not None
        add("own", kept.entry.entry_id, title, _own_slots(kept, now, until), standing=standing)
    return rows


def coming_days(  # noqa: PLR0913 - how hz stands is asked by whoever calls
    crud: SessionCrud,
    days: int,
    *,
    stuck: Callable[[str], bool] = lambda _session: False,
    now: datetime | None = None,
    service: bool = True,
    hears_all: bool = True,
) -> ComingDays:
    """Every time in the next `days` days, today counted: up to the end of the last one.

    `stuck`: whether the AI of a Heinzel can't answer now.
    """
    now = now or datetime.now(UTC)
    midnight = now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    until = (midnight + timedelta(days=days)).astimezone() - timedelta(microseconds=1)
    living = Others(JobJournal(crud), "").living()
    rows = [
        row for one in living for row in _of_one(crud, one, now, until, stuck=stuck(one.session), hears_all=hears_all)
    ]
    rows.sort(key=lambda row: (row.first, row.name, row.title))
    watching = [each for one in living for each in _watching(crud, one, now, hears_all=hears_all)]
    watching.sort(key=lambda each: (each.name, each.title))
    return ComingDays(zone=zone_name(), until=until, service=service, rows=rows, watching=watching)


def render_coming(result: ComingDays) -> RenderableType:
    """The days with their rows, for the terminal."""
    if not result.rows and not result.watching:
        return Text("Your Heinzels do nothing by themselves in these days.")
    lines, day = list[str](), None
    for row in result.rows:
        if row.day != day:
            lines += ["", f"{row.day:%A, %d %B}"]
            day = row.day
        end = f" to {row.last.astimezone():%H:%M}, {row.times} times" if row.times > 1 else ""
        note = {"on": "", "paused": " (paused)", "waits": " (waits)"}[row.state]
        lines.append(f"  {row.first.astimezone():%H:%M}{end}  {row.name}: {row.title}{note}")
    if result.watching:
        lines += ["", "At no fixed time"]
        lines += [
            f"  {each.name}: {each.title}, {each.when}{' (paused)' if each.paused else ''}" for each in result.watching
        ]
    return Text("\n".join([*lines[1:], *([] if result.service else ["", "Nothing starts: the service is off."])]))


def register_coming_operations(module: Module) -> None:
    """Declare the reading."""

    @module.operation(private=True, heads=HEADS, audience="everyday", render=render_coming)
    def coming(
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        days: Annotated[int, Field(ge=1, le=MOST_DAYS, description="How many days, today counted.")] = 7,
    ) -> ComingDays:
        """Show what all your Heinzels do by themselves in the next days, by day and time."""
        chat = kernel.resolve(UserChatService)
        return coming_days(
            service,
            days,
            stuck=lambda session: bool(chat.access_problem(session)),
            service=service_runs(kernel) is True,
            hears_all=is_the_owner(current),
        )


__all__ = ["Coming", "ComingDays", "coming_days", "register_coming_operations", "render_coming"]
