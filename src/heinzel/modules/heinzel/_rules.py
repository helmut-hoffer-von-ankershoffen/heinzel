"""Looks at what the rules of the Heinzels ask, without any AI, and notes when an outcome turns (ADR 0264).

Only a change of the outcome wakes a Heinzel, once. The first look sets the memory and wakes nobody, and so does the
first one after a pause. What isn't known leaves the outcome as it was. A crossing that a phone tells late counts at
its own time, before what is so now, with the clock and the light of that time.

What a run of the Heinzel itself changes, like a line in its own file, is read after the run and wakes nobody: else a
Heinzel that writes into the file it watches would wake itself for ever.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._message_models",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._own_models",
    "heinzel.modules.heinzel._own_records",
    "heinzel.modules.heinzel._own_times",
    "heinzel.modules.heinzel._rule_known",
    "heinzel.modules.heinzel._rule_memory",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._rule_places",
    "heinzel.modules.heinzel._rule_properties",
    "heinzel.modules.heinzel._rule_sources",
    "heinzel.modules.heinzel._rule_words",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._two_places",
]

import contextlib
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from itertools import groupby
from typing import TYPE_CHECKING, Any, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_records import ENDED, STARTED, facts_of
from heinzel.modules.heinzel._message_models import A_TURN
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._own_models import A_DAY
from heinzel.modules.heinzel._own_records import own_facts
from heinzel.modules.heinzel._own_times import Kept
from heinzel.modules.heinzel._rule_known import by_id
from heinzel.modules.heinzel._rule_memory import Because, Change, Memory, PartSeen, SessionSeen, TaskSeen, of_day
from heinzel.modules.heinzel._rule_models import Comparison, Part, Rule, comparisons, counts, holds, truth
from heinzel.modules.heinzel._rule_places import places_of
from heinzel.modules.heinzel._rule_properties import runs_low
from heinzel.modules.heinzel._rule_sources import Look, Source, Told, Value, found, rhythm, source_of
from heinzel.modules.heinzel._rule_words import asked
from heinzel.modules.heinzel._session_crud import is_retired
from heinzel.modules.heinzel._two_places import answering

if TYPE_CHECKING:
    from heinzel import Kernel, SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud

A_RULE_A_DAY: Final = 12
"""How often one rule wakes its Heinzel in a day at most."""
AGAIN: Final = timedelta(minutes=15)
"""How long after a run that failed its changes are told once more."""
_BEGINS: Final = timedelta(minutes=5)
"""So long after it heard of its changes a run may still not stand in the records; one that never came has failed."""
_AT_ONCE: Final = 12
_WEATHER_BACKLOG: Final = 7 * 24 * 4  # one week of observations at the fastest weather polling rate
"""How many changes one run hears."""


@dataclass(frozen=True, slots=True)
class Ruled:
    """One task that runs on a trigger."""

    task: str
    title: str
    rule: Rule
    stands: str
    """Since when it stands as it does; other after a pause."""
    rests: bool
    """Whether it is paused, over or out of times: then nobody looks."""
    own: Kept | None = None
    """The entry of the Heinzel's own schedule; None for a job."""


@dataclass(slots=True)
class Known:
    """What one process has found a moment ago, for all Heinzels it looks after."""

    kept: dict[str, tuple[datetime, Value]] = field(default_factory=dict)  # pyright: ignore[reportUnknownVariableType]
    weather: dict[str, tuple[datetime, Any]] = field(default_factory=dict[str, tuple[datetime, Any]])
    answers: dict[str, tuple[datetime, Any]] = field(default_factory=dict[str, tuple[datetime, Any]])


def ruled(crud: "SessionCrud", session: str, now: datetime, events: "list[SessionEvent] | None" = None) -> list[Ruled]:
    """The tasks of a Heinzel that run on a trigger, its jobs and what it set itself, also those that rest."""
    events = events if events is not None else crud.repository.control_read(session).events
    journal, facts, gone = OwnJournal(crud), facts_of(events), is_retired(events)
    tasks = [
        Ruled(each.job.job_id, each.job.title, rule, f"{facts.since.get(each.job.job_id)}", rests=each.paused or gone)
        for each in journal.jobs(session, events)
        if (rule := getattr(each.job.when, "rule", None)) is not None
    ]
    for kept in journal.kept(session, own_facts(events)):
        if (rule := getattr(kept.entry.when, "rule", None)) is None:
            continue
        pause = kept.entry.pause
        stands = f"{kept.standing.since} {pause.until if pause is not None else ''}"
        rests = gone or kept.entry.rests(now) or kept.over(now)
        tasks.append(Ruled(kept.entry.entry_id, kept.entry.what, rule, stands, rests=rests, own=kept))
    return tasks


def names_of(kernel: "Kernel", heinzel: str) -> dict[str, str]:
    """What the person calls each of their places, by the ids this Heinzel knows; empty where this hz has none."""
    return _named_now(kernel, heinzel) or {}


def _named_now(kernel: "Kernel", heinzel: str) -> dict[str, str] | None:
    """The same, but None where nobody can tell now: then nothing is taken for forgotten."""
    with contextlib.suppress(HeinzelError, OSError, NotImplementedError):
        if places_of(kernel) is not None:
            return {at: each.name for at, each in by_id(kernel, heinzel).items()}
    return None


def _places_in(rule: Rule, named: Collection[str]) -> list[str]:
    return sorted({str(each.at) for each in rule.comparisons if each.at in named})


def seen_of(kernel: "Kernel", heinzel: str, seen: SessionSeen, task: str, rule: Rule) -> TaskSeen | None:
    """What was seen for this very rule with the places there are now; None when it has to begin anew.

    What came of a place that is forgotten says when the person came and went, so it goes with that place.
    """
    its = seen.tasks.get(task)
    if its is None or its.of != rule.digest:
        return None
    named = _named_now(kernel, heinzel)
    return its if named is None or its.places == _places_in(rule, named) else None


def _stay(tasks: Mapping[str, TaskSeen], there: set[str], named: Mapping[str, str]) -> dict[str, TaskSeen]:
    return {task: each for task, each in tasks.items() if task in there and named.keys() >= {*each.places}}


def forget_gone(kernel: "Kernel", crud: "SessionCrud", now: datetime) -> None:
    """Take away what tasks have seen of a place that is forgotten by now, also those that rest or are gone."""
    for session in Memory.sessions(kernel):
        if (named := _named_now(kernel, session)) is None:
            continue
        with contextlib.suppress(HeinzelError, OSError):  # that file is damaged or in use: the next time does it
            there, memory = {each.task for each in ruled(crud, session, now)}, Memory(kernel, session)
            if not there:
                memory.forget()
            elif len(_stay(tasks := memory.read().tasks, there, named)) < len(tasks):
                with memory.held() as seen:
                    seen.tasks = _stay(seen.tasks, there, named)


class Rules:
    """The rules of one Heinzel: one look at them, and what waits for a run."""

    def __init__(self, kernel: "Kernel", crud: "SessionCrud", session: str, known: Known | None = None) -> None:
        """`known`: what this process found a moment ago."""
        self._kernel, self._crud, self._session = kernel, crud, session
        self._known = known if known is not None else Known()
        self.memory = Memory(kernel, session, there=self._there)

    def _there(self) -> bool:
        try:
            self._crud.repository.control_read(self._session)
        except HeinzelError:
            return False
        return True

    # One look ---------------------------------------------------------------------------------------------------------

    def look(self, now: datetime) -> bool:
        """Look at every rule that is due for it; whether a change now waits for a run that may begin."""
        with self.memory.held() as seen, answering(self._kernel, {}, now):
            # Read only now: a run that began while this look waited would seem to have failed. It takes no lock, and
            # whoever holds the one of the records never waits for this one, so nobody waits in a circle.
            events = self._crud.repository.control_read(self._session).events
            tasks = ruled(self._crud, self._session, now, events)
            named, before = _named_now(self._kernel, self._session), seen.tasks
            seen.tasks = {
                each.task: its
                for each in tasks
                if (its := before.get(each.task)) is not None
                and (named is None or its.of != each.rule.digest or its.places == _places_in(each.rule, named))
            }
            self._settle(seen, events, now)
            ran, goes_on = _runs_of(events)
            low, names = runs_low(), named or {}
            for each in tasks:
                if each.rests:
                    continue
                one = _OneRule(self._at(now, seen.used), each, low=low, names=names)
                task = seen.tasks[each.task] = one.begin(seen.tasks.get(each.task))
                if ran != seen.ran and seen.ran and not goes_on:
                    one.after_a_run(task)
                one.look(task, goes_on=goes_on)
            if not goes_on:
                seen.ran = ran
            seen.looked = now
            waits = bool(self._ready(seen, tasks, events, now))
        if not tasks:
            self.memory.forget()
        return waits

    def _at(self, now: datetime, used: dict[str, Any]) -> Look:
        known = self._known
        look = Look(self._kernel, self._crud, self._session, now, known.kept, known.weather)
        return replace(look, answers=known.answers, used=used)

    def _settle(self, seen: SessionSeen, events: "list[SessionEvent]", now: datetime) -> None:
        """Note how the runs that heard of changes came out; one that failed gives its changes back."""
        outcomes = {str(e.key): e.data for e in events if e.kind == ENDED and e.key}
        started = {str(e.key) for e in events if e.kind == STARTED and e.key}
        for task in seen.tasks.values():
            if not task.run or (task.run in started and task.run not in outcomes):
                continue
            if task.run not in started and task.woken and abs(now - task.woken[-1]) < _BEGINS:
                continue  # it has heard of its changes and is about to be recorded (`begun`)
            end = outcomes.get(task.run, {})
            weather = bool(task.given and task.given[0].observation)
            partly = end.get("partly") or end.get("outcome") == "partly"
            if end.get("outcome") in {"done", "partly"} and not (weather and partly):
                task.say(task.given, woken=True, why="")
                task.tried, task.again = 0, None
            else:
                pending = [*task.given, *task.waits]
                task.waits = pending if weather else pending[-_AT_ONCE:]
                task.tried += 1
                delay = timedelta(hours=6) if weather and task.tried > 1 else AGAIN
                task.again, task.rests = now + delay, task.tried > 1 and not weather
                task.say(task.given, woken=False, why="the run for it failed, so it is told once more")
            task.given, task.run = [], ""

    # What waits -------------------------------------------------------------------------------------------------------

    def ready(self, now: datetime) -> list[tuple[Ruled, TaskSeen]]:
        """The tasks for which a run may begin now, the one that waits longest first."""
        events = self._crud.repository.control_read(self._session).events
        return self._ready(self.memory.read(), ruled(self._crud, self._session, now, events), events, now)

    @staticmethod
    def _ready(
        seen: SessionSeen, tasks: Iterable[Ruled], events: "list[SessionEvent]", now: datetime
    ) -> list[tuple[Ruled, TaskSeen]]:
        found, whole = list[tuple[Ruled, TaskSeen]](), own_facts(events).woke_on(now)
        whole += sum(of_day(task.woken, now) for name, task in seen.tasks.items() if not name.startswith("own-"))
        for each in tasks:
            task = seen.tasks.get(each.task)
            if each.rests or task is None or task.of != each.rule.digest or not task.waits or task.run or task.rests:
                continue
            if task.again is not None and task.again > now:
                continue
            if of_day(task.woken, now) >= A_RULE_A_DAY or whole >= A_DAY:
                task.say(task.waits, woken=False, why="it woke as often today as it may; it is told tomorrow")
                continue
            found.append((each, task))
        return sorted(found, key=lambda one: one[1].waits[0].at)

    def begun(self, task: str, run: str, now: datetime) -> list[Change]:
        """A run hears of all that waits for this task; what comes meanwhile waits for the next one."""
        with self.memory.held() as seen:
            if (its := seen.tasks.get(task)) is None or not its.waits:
                return []  # a place in its rule was forgotten this very moment
            count = A_TURN if its.waits[0].observation else len(its.waits)
            its.given, its.waits, its.run = its.waits[:count], its.waits[count:], run
            its.woken = [*(each for each in its.woken if now - each < timedelta(days=2)), now]
            return its.given

    def begun_again(self, task: str, was: str, run: str, now: datetime) -> bool:
        """Another run hears what the one before it heard, which did nothing; whether there is something to hear."""
        with self.memory.held() as seen:
            if (its := seen.tasks.get(task)) is not None and its.run == was and its.given:
                its.run, its.woken = run, [*its.woken[:-1], now]
                return True
        return bool(self.begun(task, run, now))  # a look in between has given it back

    def not_begun(self, task: str) -> None:
        """The run did not begin after all: what it would have heard waits on."""
        with self.memory.held() as seen:
            if (its := seen.tasks.get(task)) is not None:
                its.waits, its.given, its.run, its.woken = [*its.given, *its.waits], [], "", its.woken[:-1]

    def taken(self, each: Ruled) -> None:
        """Tell the sources that a run hears of it: what was new is not new any more."""
        with self.memory.held() as seen:
            task = seen.tasks.get(each.task)
            if task is None or task.of != each.rule.digest:
                return  # the task got another rule while the run went on
            for part, comparison in zip(task.parts, each.rule.comparisons, strict=False):
                with contextlib.suppress(HeinzelError):
                    source_of(comparison)[1].taken(comparison, part.keep)


def _runs_of(events: "Collection[SessionEvent]") -> tuple[str, bool]:
    """The run of this Heinzel that ended last, and whether one goes on."""
    ended = [str(event.key) for event in events if event.kind == ENDED and event.key]
    started = {str(event.key) for event in events if event.kind == STARTED and event.key}
    return (ended[-1] if ended else "none"), bool(started - set(ended))


class _OneRule:
    """One look at one rule."""

    def __init__(self, look: Look, each: Ruled, *, low: bool, names: Mapping[str, str]) -> None:
        self._look, self._rule, self._stands, self._names = look, each.rule, each.stands, names
        self._tree: Part = each.rule.tree
        self._each = comparisons(self._tree)
        self._low = low
        self._sources: list[Source | None] = [_source(one) for one in self._each]
        self._quiet = ""
        """Why a change of this look wakes nobody; empty: it does."""

    def begin(self, task: TaskSeen | None) -> TaskSeen:
        """The memory of this rule as it stands; a new one when the rule is another one."""
        if task is None or task.of != self._rule.digest or len(task.parts) != len(self._each):
            return TaskSeen(
                of=self._rule.digest,
                stands=self._stands,
                places=_places_in(self._rule, self._names),
                began=self._look.now,
                parts=[PartSeen() for _ in self._each],
            )
        if task.stands != self._stands:
            task.stands, self._quiet = self._stands, "it turned while the task was paused"
        return task

    def after_a_run(self, task: TaskSeen) -> None:
        """Take what a run of this Heinzel may have changed itself as known, without waking it."""
        mine = [at for at in range(len(self._each)) if self._is_own(at)]
        if not mine:
            return
        before, look = self._quiet, self._look
        self._look = replace(look, kept={}, ended=True)
        for at in mine:
            self._ask(task, at)
        self._look, self._quiet = look, self._quiet or "a run of this Heinzel changed it itself"
        self._outcome(task, self._look.now)
        self._quiet = before

    def look(self, task: TaskSeen, *, goes_on: bool) -> None:
        """Take what was told late, then what is so now."""
        if len(task.given) + len(task.waits) >= _WEATHER_BACKLOG and task.waits and task.waits[0].observation:
            task.rests = False  # the queue must drain before weather polling can resume
            return
        self._late(task)
        last = list[int]()
        for at, source in enumerate(self._sources):
            if source is None:
                task.parts[at].known, task.parts[at].why = False, "this hz doesn't know it"
            elif source.last:
                last.append(at)
            elif not (goes_on and self._is_own(at)) and self._is_due(task.parts[at], at, source):
                self._ask(task, at)
        if last:
            self._ask_last(task, [at for at in last if not (goes_on and self._is_own(at))], last)
        self._outcome(task, self._look.now)

    def _is_own(self, at: int) -> bool:
        source = self._sources[at]
        return source is not None and source.by_own_work(self._each[at])

    def _is_due(self, part: PartSeen, at: int, source: Source) -> bool:
        every, now = rhythm(self._each[at], source, low=self._low), self._look.now
        return part.looked is None or not timedelta(0) <= now - part.looked < every - every / 10

    def _ask(self, task: TaskSeen, at: int) -> None:
        part, each = task.parts[at], self._each[at]
        value, before = found(self._look, each, part.keep), part.holds
        self._set(part, each, value, self._look.now)
        part.looked = self._look.now
        if value.anew != part.anew:
            part.anew = value.anew
            if before is not None and part.holds is not before:
                part.since, self._quiet = None, self._quiet or "hz only learned how it is; nothing happened then"

    def _ask_last(self, task: TaskSeen, now: list[int], last: list[int]) -> None:
        """Ask the slow sources only when the rule hangs on them; else what is new for them is let go by."""
        for at in now:
            values = [None if one in last else value for one, value in enumerate(self._values(task, self._look.now))]
            source, part, each = self._sources[at], task.parts[at], self._each[at]
            if source is None:
                continue
            if truth(self._tree, values) is None:
                if self._is_due(part, at, source):
                    self._ask(task, at)
            else:
                part.known, part.why = False, "not asked: the rest decides it now"
                source.passed_over(self._look, each, part.keep)

    def _late(self, task: TaskSeen) -> None:
        """Let what a source heard late count at its own time, the oldest first."""
        crossed = list[tuple[Told, int]]()
        for at, (each, source) in enumerate(zip(self._each, self._sources, strict=True)):
            if source is None:
                continue
            with contextlib.suppress(HeinzelError, NotImplementedError, OSError):  # then only what is so now counts
                crossed += [(told, at) for told in source.told(self._look, each, task.began)]
        new = [one for one in crossed if one[0].at >= task.began and not task.knows(f"{one[1]} {one[0].id}")]
        for moment, together in groupby(sorted(new, key=lambda one: one[0].at), key=lambda one: one[0].at):
            when, late = min(moment, self._look.now), False
            for told, at in together:  # one crossing can turn several parts: they turn at once
                self._set(task.parts[at], self._each[at], told.value, when)
                late = late or told.late
            self._outcome(task, when, late=late, then=True)

    @staticmethod
    def _set(part: PartSeen, each: Comparison, value: Value, at: datetime) -> None:
        so = holds(each, value.value, part.holds) if value.value is not None else None
        part.known = so is not None
        part.why = "" if part.known else value.why or "its value can't be compared with that"
        if so is None:
            return
        if each.way == "changes":
            # Remember the last known observation through missing samples and restarts.
            so = part.value is not None and part.value != value.value
            if so:
                part.since = at
                value = replace(value, shown=f"{part.value} → {value.value}")
        elif part.holds is not None and so != part.holds:
            part.since = at
        part.holds = so
        part.value = list(value.value) if isinstance(value.value, tuple) else value.value
        part.shown, part.outside = value.shown, value.outside

    def _values(self, task: TaskSeen, at: datetime) -> list[bool | None]:
        return [
            counts(each, so=part.holds if part.known else None, since=part.since, now=at)
            for each, part in zip(self._each, task.parts, strict=True)
        ]

    def _outcome(self, task: TaskSeen, at: datetime, *, late: bool = False, then: bool = False) -> None:
        """Note whether the whole rule turned at `at`. `then`: the clock and the light are those of that moment."""
        parts = self._as_then(task, at) if then else task.parts
        values = [
            counts(each, so=part.holds if part.known else None, since=part.since, now=at)
            for each, part in zip(self._each, parts, strict=True)
        ]
        outcome = truth(self._tree, values)
        if outcome is None:
            return
        previous, task.outcome = task.outcome, outcome
        if isinstance(self._tree, Comparison) and self._tree.way == "changes":
            # Two consecutive samples can both be events. A cached sample is never another one.
            if not outcome or parts[0].looked != at or task.since == at:
                return
        elif previous is None or outcome == previous:
            return
        task.since = at
        change = Change(at=at, became=outcome, late=late, because=self._because(parts, at))
        if isinstance(self._tree, Comparison) and self._tree.way == "changes":
            change.observation = parts[0].shown
        wanted = self._rule.wake == "both" or outcome is (self._rule.wake == "true")
        change.why = self._quiet or ("" if wanted else f"it runs only when this becomes {self._rule.wake}")
        task.add(change)
        if not change.why:
            change.why = "a run for it comes next"
            task.waits.append(change.model_copy(deep=True))
            if not change.observation:
                task.waits = task.waits[-_AT_ONCE:]
            task.rests, task.again = False, None

    def _as_then(self, task: TaskSeen, at: datetime) -> list[PartSeen]:
        """The parts with those worked out anew that know their value at any moment."""
        parts = list[PartSeen]()
        look = replace(self._look, now=at, kept={})
        for each, source, part in zip(self._each, self._sources, task.parts, strict=True):
            if source is not None and source.by_time:
                part = part.model_copy()  # noqa: PLW2901 - the memory itself keeps what is so now
                self._set(part, each, found(look, each, {}), at)
            parts.append(part)
        return parts

    def _because(self, parts: list[PartSeen], at: datetime) -> list[Because]:
        """How each part stood at the change; the one that made it says so, else a leaving names no place."""
        return [
            Because(text=f"{asked(each, self._names)}: {stood(part, at)}", outside=part.outside)
            for each, part in zip(self._each, parts, strict=True)
        ]


def stood(part: PartSeen, at: datetime) -> str:
    """What one comparison said at a change: its value, or that nobody knew it, and whether it turned right then."""
    if not part.known:
        return "not known"
    return (part.shown or in_plain(part.value)) + (" (turned now)" if part.since == at else "")


def in_plain(value: object) -> str:
    """A value as a person reads it."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ", ".join(str(each) for each in value)  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]
    return f"{value:g}" if isinstance(value, int | float) else str(value)


def _source(each: Comparison) -> Source | None:
    try:
        return source_of(each)[1]
    except HeinzelError:
        return None


__all__ = ["A_RULE_A_DAY", "Known", "Ruled", "Rules", "forget_gone", "in_plain", "names_of", "ruled", "seen_of"]
