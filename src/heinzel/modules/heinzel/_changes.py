"""What changed about a Heinzel, read from the records that made it so, and Undo (ADR 0194).

There is no second list of changes that could say something else than what counts: a job, a role, a name and a look each
stand in a record of the control journal, and the record before it is what was there before. An Undo writes such a
record too, with the old words in it, so it is a change like any other and can be undone. It brings back only what that
change made different; later changes of the same words go with it whole, and the press must name each of them.

So one thing always holds: the changes that are not undone, one after the other, make what counts today.

What a Heinzel may use is no part of this: its records are neither listed nor written here, so no Undo gives any of it
back. A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_fields",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._personal_profile",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
]

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent, SessionWriter
from heinzel.modules.heinzel._change_models import (
    Author,
    ChangePart,
    ChangeRef,
    HeinzelChange,
    HeinzelChanges,
    UndoOffer,
    What,
)
from heinzel.modules.heinzel._job_fields import as_read
from heinzel.modules.heinzel._job_journal import MAX_JOBS, JobJournal
from heinzel.modules.heinzel._job_models import HeinzelJob
from heinzel.modules.heinzel._job_records import PAUSED, REMOVED, RESUMED, ROLE, SAVED, Facts, apply
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._personal_profile import PersonalProfile
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_models import HeinzelAppearance

PROFILE: Final = "profile.updated"
TOGETHER: Final = timedelta(minutes=5)
"""The app saves while a person types: what they write within this time of the last word is one change."""
_JOB_KINDS: Final = frozenset({SAVED, PAUSED, RESUMED, REMOVED})
_SHORT: Final = 120
_LONG: Final = 4
"""A word of so many letters is also found inside another one: “dinner” in “dinners”."""
_WIDE: Final = "\u2e80"
"""From here on a sign is a word or nearly one, as in Chinese or Japanese, and no blank stands between them."""

type Thing = tuple[Literal["role", "profile", "job"], str]
"""What a record is about; a job with its id."""
type Fields = "dict[What, tuple[Any, str]]"
"""Each thing that can be different: as it is kept, and in words."""


@dataclass(frozen=True, slots=True)
class _State:
    """How one thing stood: the record that holds its words, and for a job whether it was paused."""

    saved: SessionEvent | None
    paused: bool = False

    def same(self, other: "_State") -> bool:
        return self.saved is other.saved and self.paused == other.paused


@dataclass(frozen=True, slots=True)
class _Step:
    """One change, from the records alone; several records of one hand, one after the other, are one."""

    thing: Thing
    before: _State
    after: _State
    events: tuple[SessionEvent, ...]
    """Its records, the oldest first."""

    @property
    def event(self) -> SessionEvent:
        """The last record of it, which gives it its id."""
        return self.events[-1]

    def marked(self, name: str) -> bool:
        """Whether one of its records says so of itself."""
        return any(event.data.get(name) is True for event in self.events)

    @property
    def change_id(self) -> str:
        return f"change-{self.event.seq}"

    @property
    def undoes(self) -> list[str]:
        found = self.event.data.get("undoes")
        return [str(each) for each in found] if isinstance(found, list) else []

    @property
    def by(self) -> Literal["person", "heinzel"]:
        return "heinzel" if self.event.data.get("by") == "heinzel" else "person"

    @property
    def kind(self) -> Literal["changed", "made", "removed"]:
        if self.thing[0] != "job" or (self.before.saved is not None and self.after.saved is not None):
            return "changed"
        return "made" if self.before.saved is None else "removed"


def _thing(event: SessionEvent) -> Thing | None:
    if event.kind == ROLE:
        return "role", ""
    if event.kind == PROFILE:
        return "profile", ""
    job = event.data.get("job_id")
    return ("job", job) if event.kind in _JOB_KINDS and isinstance(job, str) else None


def _belongs(last: _Step, step: _Step) -> bool:
    """Whether `step` goes on with the change before it: the same turn of the Heinzel, or the person still writing."""
    if (
        not last.after.same(step.before)
        or (last.kind, step.kind) != ("changed", "changed")
        or last.undoes
        or step.undoes
        or last.by != step.by
    ):
        return False
    if step.by == "heinzel":
        return step.event.turn is not None and step.event.turn == last.event.turn
    words = step.event.kind == last.event.kind and step.event.kind not in {PAUSED, RESUMED}
    if step.marked("asked") or last.marked("asked"):
        return False  # a press on a card is a change of its own
    return words and step.event.ts - last.event.ts <= TOGETHER


def _steps(
    events: Iterable[SessionEvent], born: list[_Step] | None = None
) -> tuple[list[_Step], Callable[[Thing], _State]]:
    """Every change, the oldest first, and how each thing stands after all of them."""
    facts, profile, found, latest = Facts(), None, dict[str, _Step](), dict[Thing, _Step]()

    def state(thing: Thing) -> _State:
        if thing[0] == "job":
            return _State(facts.jobs.get(thing[1]), thing[1] in facts.paused)
        return _State(facts.role if thing[0] == "role" else profile)

    for event in events:
        thing = _thing(event)
        before = state(thing) if thing is not None else None
        if event.kind == PROFILE:
            profile = event
        else:
            apply(facts, event)
        if thing is None or before is None or before.same(after := state(thing)):
            continue
        step = _Step(thing, before, after, (event,))
        if event.data.get("birth") is True or (event.kind == PROFILE and before.saved is None):
            if born is not None:
                born.append(step)  # it came with the Heinzel, so it is no change
            continue
        last = latest.get(thing)
        if last is not None and _belongs(last, step):
            del found[last.change_id]
            step = _Step(thing, last.before, after, (*last.events, event))
        found[step.change_id] = latest[thing] = step
    return list(found.values()), state


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


def _still_there(words: set[str], text: str) -> set[str]:
    """Those of `words` that stand in `text`, also with a letter more or less.

    A long word is still there as long as one half of it is: so in a language without spaces, or in a title of one
    word, a sign put anywhere does not make it another text.
    """
    text = text.casefold()
    now = _words(text)

    if _LOST in words:  # nobody can tell which words it brought, so it may be any of them
        return now

    def there(word: str) -> bool:
        half = len(word) // 2
        least = 2 if any(each >= _WIDE for each in word) else 5
        return (
            word in now
            or (len(word) >= _LONG and word in text)
            or (half >= least and (word[:half] in text or word[half:] in text))
        )

    return {word for word in words if there(word)}


def _undone(steps: Sequence[_Step], more: Iterable[str] = ()) -> frozenset[str]:
    """The changes that were taken back, and `more`; an Undo that was itself taken back takes nothing back any more."""
    undone = set(more)
    for step in reversed(steps):
        if step.change_id not in undone:
            undone |= set(step.undoes)
    return frozenset(undone)


@dataclass(frozen=True, slots=True)
class _Read:
    """A change with its words; without them when a text can't be read any more."""

    step: _Step
    before: Fields
    after: Fields
    damaged: bool = False

    @property
    def differs(self) -> "list[What]":
        """What is different, in the order it is shown."""
        return [what for what in _SHOWN if self.before.get(what, _NOTHING)[0] != self.after.get(what, _NOTHING)[0]]


_NOTHING: Final = (None, "")
_HAS: Final["dict[str, tuple[What, ...]]"] = {
    "role": ("role",),
    "profile": ("name", "look"),
    "job": ("title", "when", "task", "tell", "thinking", "today", "state"),
}
"""What there is of each thing, for a record whose words can't be read any more."""
_LOST: Final = ""
"""Stands for the words of a text that was written after a read and can't be read any more."""
_SHOWN: Final["tuple[What, ...]"] = ("role", "name", "look", *_HAS["job"])
_TELLS: Final = {
    "needs-you": "a notification when something needs you",
    "every-time": "a notification every time",
    "never": "no notifications",
}
_THINKS: Final = {
    None: "as deep as hz finds right for it",
    "quick": "quickly",
    "normal": "neither quickly nor for long",
    "thorough": "thoroughly",
}


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _SHORT else f"{text[: _SHORT - 1].rstrip()}…"


def _looks(look: "HeinzelAppearance", other: "HeinzelAppearance | None") -> str:
    """The look in words, only where it is not like `other`."""
    fields = look.model_dump(mode="json")
    beside = other.model_dump(mode="json") if other is not None else {}
    return ", ".join(
        f"{name}: {', '.join(cast('list[str]', value)) or 'none' if isinstance(value, list) else value or 'as in hz'}"
        for name, value in fields.items()
        if value != beside.get(name, ...)
    )


def _line(read: _Read) -> str:
    """The change in one line."""
    kind, title = read.step.kind, _title(read)
    if read.damaged:
        return _GONE
    if kind == "made":
        return f"A new job: “{title}”, {read.after['when'][1]}"
    if kind == "removed":
        return f"The job “{title}” was removed"
    return _changed(read, read.differs, title)


def _changed(read: _Read, differs: "Iterable[What]", title: str) -> str:
    said = [_bit(what, read.after.get(what, _NOTHING)) for what in differs]
    return "; ".join(said) if read.step.thing[0] != "job" else f"“{title}”: {', '.join(said)}"


def _bit(what: What, now: tuple[Any, str]) -> str:
    there, words = bool(now[0]), now[1]
    said: dict[What, str] = {
        "role": f"There for: {_short(words)}" if there else "What it is there for was taken out",
        "name": f"Its name is {words}",
        "look": "Another look",
        "title": f"called “{words}”",
        "task": "other words for what to do",
        "when": f"runs {words}",
        "tell": words,
        "thinking": f"thinks {words}",
        "today": "stands on Today" if there else "not on Today any more",
        "state": "paused" if there else "goes on",
    }
    return said[what]


def _title(read: _Read) -> str:
    return (read.before or read.after).get("title", _NOTHING)[1]


class Changes:
    """Lists the changes of one Heinzel and takes one back. Who may do so is decided before (`_change_operations`)."""

    def __init__(self, crud: SessionCrud, session: str) -> None:
        """Keep the owner's session store, and which Heinzel it is about."""
        self._crud, self._journal, self._session = crud, JobJournal(crud), session
        self._bodies: dict[int, JsonValue] = {}
        self._reads: dict[str, _Read] = {}

    # What was there ---------------------------------------------------------------------------------------------------

    def _fields(self, thing: Thing, state: _State) -> Fields:
        """The words of one state.

        Raises:
            HeinzelError: If a text is damaged.
            FileNotFoundError: If a text is gone.
            ValidationError: If a text is not what it should be.
        """
        if state.saved is None:
            return {"role": ("", "")} if thing[0] == "role" else {}
        if (body := self._bodies.get(state.saved.seq)) is None:
            body = self._bodies[state.saved.seq] = self._crud.read_body(self._session, state.saved)
        match thing[0]:
            case "role":
                return {"role": (body, str(body))}
            case "profile":
                who = PersonalProfile.model_validate(body, strict=False)
                return {"name": (who.name, who.name), "look": (who.appearance, "")}
            case "job":
                job = HeinzelJob.model_validate(as_read(HeinzelJob, body, state.saved.data))
                level = getattr(job, "thinking", None)  # an hz in memory may know none yet
                return {
                    "title": (job.title, job.title),
                    "task": (job.task, job.task),
                    "when": (job.when, when_in_words(job.when)),
                    "tell": (job.tell, _TELLS[job.tell]),
                    "thinking": (level, _THINKS[level]),
                    "today": (job.today, "yes" if job.today else "no"),
                    "state": (state.paused, "paused" if state.paused else "on"),
                }

    def _read(self, step: _Step) -> _Read:
        if (read := self._reads.get(step.change_id)) is None:
            read = self._reads[step.change_id] = self._words(step)
        return read

    def _words(self, step: _Step) -> _Read:
        try:
            before, after = (self._fields(step.thing, state) for state in (step.before, step.after))
        except (HeinzelError, FileNotFoundError, ValidationError):
            return _Read(step, {}, {}, damaged=True)
        return _Read(step, before, after)

    def _now(self, thing: Thing, now: Callable[[Thing], _State]) -> Fields:
        """The words as they are today; none when the thing is gone, or can't be read."""
        try:
            return self._fields(thing, now(thing))
        except (HeinzelError, FileNotFoundError, ValidationError):
            return {}

    def seen(self, limit: int = 50) -> HeinzelChanges:
        """The latest changes, the newest first."""
        events = self._crud.repository.control_read(self._session).events
        steps, now = _steps(events)
        undone, retired = _undone(steps), is_retired(events)
        changes = [
            self._change(read, None if retired else self._plan(steps, at, undone, now))
            for at, step in enumerate(steps)
            if at >= len(steps) - limit
            and ((read := self._read(step)).differs or read.damaged)  # typed and taken away again within minutes
        ]
        undone_now = [each.model_copy(update={"undone": each.change_id in undone}) for each in reversed(changes)]
        return HeinzelChanges(session_id=self._session, changes=undone_now, more=len(steps) > limit)

    def taken_back(self, most: int = 5, hidden: frozenset[tuple[str, str]] = frozenset()) -> list[str]:
        """What the person took back of the Heinzel's own changes, one line each, the newest first.

        Its history still holds the wish such a change came from. Not what it changed again since, for then the person
        asked anew, or what is so again by now. And nothing that was written after a read, for it may be a stranger's:
        neither the change itself nor a name the job had then. `hidden`: the words this chat may not hear.
        """
        steps, now = _steps(self._crud.repository.control_read(self._session).events)
        if not (undone := _undone(steps)):
            return []
        latest = dict[tuple[Thing, What], str]()
        own = [step for step in steps if step.by == "heinzel" and step.kind == "changed"][-_LOOKED_AT:]
        for step in own:
            latest |= {(step.thing, what): step.change_id for what in self._read(step).differs}
        lines = list[str]()
        for step in reversed(own):
            read, today = self._read(step), self._now(step.thing, now)
            differs: list[What] = [
                what
                for what in read.differs
                if latest[step.thing, what] == step.change_id
                and what in today
                and today[what][0] != read.after.get(what, _NOTHING)[0]
            ]
            if differs and step.change_id in undone and not step.marked("after_reading"):
                title = "One of its jobs" if (step.thing[1], "title") in hidden else today.get("title", _NOTHING)[1]
                lines.append(_changed(read, differs, title))
        return lines[:most]

    def written_after_a_read(self, events: list[SessionEvent] | None = None) -> frozenset[tuple[Thing, What]]:
        """What stands today as the Heinzel wrote it after it had read something; `events`: its journal, if at hand.

        Also what a person has corrected since, as long as one of the words it brought is left: a letter more does not
        make a stranger's words theirs. A text that comes back just as it stood, by an Undo, is again what it was then.
        What is removed has no words, and gets back its own when it comes back.
        """
        born = list[_Step]()
        steps, _ = _steps(events or self._crud.repository.control_read(self._session).events, born)
        left, stood = dict[tuple[Thing, What], set[str]](), dict[tuple[Thing, What, str], set[str]]()
        # The name comes first, in a record of its own, so what was made with it says where it is from.
        strange = any(step.marked("after_reading") for step in born)
        for at, step in enumerate([*born, *steps]):
            read, named = self._read(step), strange and at < len(born) and step.thing[0] == "profile"
            # Where the text of before can't be read, that of after may still be; else what was marked stays so.
            after = self._now(step.thing, {step.thing: step.after}.__getitem__) if read.damaged else read.after
            for what in _HAS[step.thing[0]] if read.damaged else read.differs:
                key: tuple[Thing, What] = (step.thing, what)
                text, was = after.get(what, _NOTHING)[1], read.before.get(what, _NOTHING)[1]
                marked, brought = step.marked("after_reading") or (named and what == "name"), left.get(key, set())
                if what not in after and read.damaged:
                    left[key] = brought | ({_LOST} if marked and not after else set())
                    continue
                if not read.damaged:
                    stood[*key, was] = brought
                if (*key, text) not in stood:
                    now = _words(text)
                    stood[*key, text] = _still_there(brought, text) | ((now - _words(was) or now) if marked else set())
                left[key] = stood[*key, text]
            for what, (_, text) in after.items():
                # Also what is no difference: a job is born without a level of thinking, and that stands from then on.
                stood.setdefault((step.thing, what, text), left.get((step.thing, what), set()))
        gone = {thing for thing, after in {step.thing: step.after for step in steps}.items() if after.saved is None}
        return frozenset(key for key, words in left.items() if words and key[0] not in gone)

    def _change(self, read: _Read, plan: "_Plan | str | None") -> HeinzelChange:
        event, step = read.step.event, read.step
        return HeinzelChange(
            change_id=step.change_id,
            at=event.ts,
            by=step.by,
            asked=step.marked("asked"),
            after_reading=step.marked("after_reading"),
            why=" ".join(dict.fromkeys(why for each in step.events if (why := self._why(each)))),
            turn_id=event.turn,
            kind=step.kind,
            job_id=step.thing[1] or None,
            title=_title(read),
            line=_line(read),
            parts=_parts(read.before, read.after, read.differs),
            undoes=step.undoes,
            undo=plan.offer if isinstance(plan, _Plan) else None,
            no_undo=plan if isinstance(plan, str) else "",
        )

    def _why(self, event: SessionEvent) -> str:
        kept = event.data.get("why")
        if not isinstance(kept, dict):
            return ""
        try:
            why = self._crud.read_body(self._session, event.model_copy(update={"data": kept}))
        except (HeinzelError, FileNotFoundError):
            return ""
        return why if isinstance(why, str) else ""

    # Undo -------------------------------------------------------------------------------------------------------------

    def undo(self, change_id: str, also: Sequence[str], *, newest: str = "") -> HeinzelChanges:
        """Bring back what was there before one change; `also` names the later ones that go with it, as they were shown.

        Twice is once. `newest`: the newest change of all that was shown, so that a press sent again much later does
        not undo what the person has brought back since.

        Raises:
            HeinzelError: If there is no such change or no Undo for it, or others would go than the ones named.
        """
        with self._crud.repository.control_writer(self._session) as writer:
            events = self._crud.repository.control_read(self._session).events
            if is_retired(events):
                msg = "This Heinzel is retired; restore it first"
                raise HeinzelError(msg)
            steps, now = _steps(events)
            at = next((n for n, step in enumerate(steps) if step.change_id == change_id), None)
            if at is None:
                msg = "This change does not stand in the list any more; look at it again"
                raise HeinzelError(msg)
            undone = _undone(steps)
            if change_id not in undone:
                if newest and any(each.thing == steps[at].thing and _later(each, newest) for each in steps[at:]):
                    raise HeinzelError(_LOOK_AGAIN)
                plan = self._plan(steps, at, undone, now)
                if not isinstance(plan, _Plan):
                    raise HeinzelError(plan or "There is no Undo for this")
                offer = plan.offer
                if (going := [each.change_id for each in offer.also]) != sorted(set(also), key=_number, reverse=True):
                    more = "; ".join(each.line for each in offer.also) or "nothing else"
                    named = " ".join(f"--also {each}" for each in going)
                    msg = f"With it goes: {more}. Say so to undo it: {named}" if going else _LOOK_AGAIN
                    raise HeinzelError(msg)
                author = Author(undoes=(change_id, *going), after_reading=plan.read)
                self._write(writer, plan, self._now(steps[at].thing, now), author)
        return self.seen()

    def _plan(
        self, steps: Sequence[_Step], at: int, undone: frozenset[str], now: Callable[[Thing], _State]
    ) -> "_Plan | str | None":
        """What Undo of the change at `at` would do; why there is none, or None.

        Undo takes a change out of those that count, and Undo of an Undo puts back what that one took out. The words are
        then those of the changes that are left. A later change of the same words would hide that, so it goes along, and
        whole: what it did beside them must not stay when the list says it is undone. So a change after that one may
        have to go, too.
        """
        step = steps[at]
        if self._read(step).damaged:
            return _GONE
        if step.change_id in undone:
            return None
        own = [each for each in steps if each.thing == step.thing and not each.undoes]
        after = _undone(steps, [step.change_id])
        also, touched = list[_Read](), set[What]()
        for each in own:
            read = self._read(each)
            changed = set(_SHOWN if read.damaged else read.differs)  # nobody can tell: it may be any of them
            if (each.change_id in undone) != (each.change_id in after):
                touched |= changed
            elif each.change_id not in undone and touched & changed:
                also.append(read)
                touched |= changed
        gone = now(step.thing).saved is None and step.thing[0] == "job"
        if any(read.step.kind != "changed" for read in also) or (gone and step.kind == "changed"):
            what = step.thing[0]
            return f"This {what} was removed since; undo that first" if gone else f"This {what} is another one by now"
        left = [each for each in own if each.change_id not in after | {read.step.change_id for read in also}]
        return self._what_is_left(step, also, left, own[0], self._now(step.thing, now), touched)

    def _what_is_left(  # noqa: PLR0913, PLR0917 - what goes, what stays, and how it is today
        self, step: _Step, also: list[_Read], left: list[_Step], first: _Step, today: Fields, touched: "set[What]"
    ) -> "_Plan | str":
        """The words that the changes in `left` make, for all that is `touched`."""
        lives = next((each.after.saved is not None for each in reversed(left) if each.kind != "changed"), None)
        if not (first.before.saved is not None if lives is None else lives) and step.thing[0] == "job":
            return _Plan(step, also, None, [], today, read=False)
        old, last = dict(today), dict["What", _Step]()
        for what in touched if today else _SHOWN:
            made = (self._read(each) for each in reversed(left))
            source = next((read for read in made if read.damaged or what in read.differs), None)
            if (words := source or self._read(first)).damaged:
                return _GONE
            if (value := (words.after if source else words.before).get(what)) is not None:
                old[what] = value
            if source:
                last[what] = source.step
        differs: list[What] = [what for what in _SHOWN if what in old and old[what][0] != today.get(what, _NOTHING)[0]]
        if not differs:
            return "It is like before again already"
        read = any(last[what].marked("after_reading") for what in differs if what in last)
        return _Plan(step, also, old, differs, today, read=read)

    def _write(self, writer: SessionWriter, plan: "_Plan", today: Fields, author: Author) -> None:
        """Write the old words as a new record.

        Raises:
            HeinzelError: If the Heinzel has as many jobs as it can have.
        """
        marks = self._journal.marks(writer, author)
        kind, of = plan.step.thing
        if plan.old is None:
            writer.append(REMOVED, data={"job_id": of, **marks})
            return
        old = {what: value for what, (value, _) in plan.old.items()}
        if kind == "role":
            body = immutable_body(writer, "job-role", old["role"], control=True)
            writer.append(ROLE, data={**body.model_dump(mode="json"), **marks})
        elif kind == "profile":
            self._write_profile(writer, {what: old[what] for what in plan.differs}, marks)
        else:
            if not today:
                self._room()
            paused = bool(old.pop("state"))
            if plan.differs == ["state"]:
                writer.append(PAUSED if paused else RESUMED, data={"job_id": of, **marks})
                return
            job = HeinzelJob.model_validate({"job_id": of, **old})
            data: dict[str, JsonValue] = {**self._journal.words(writer, job), "job_id": of, **marks}
            data["new_times"] = "when" in plan.differs
            if "state" in plan.differs:
                data["paused"] = paused
            writer.append(SAVED, data=data)

    def _room(self) -> None:
        if len(self._journal.standing(self._session).jobs) >= MAX_JOBS:
            msg = f"A Heinzel can have {MAX_JOBS} jobs; remove one first"
            raise HeinzelError(msg)

    def _write_profile(self, writer: SessionWriter, old: "dict[What, Any]", marks: "dict[str, JsonValue]") -> None:
        events = self._crud.repository.control_read(self._session).events
        saved = next(event for event in reversed(events) if event.kind == PROFILE)
        profile = PersonalProfile.model_validate(self._crud.read_body(self._session, saved), strict=False)
        names = {"look": "appearance", "name": "name"}
        profile = profile.model_copy(update={names[what]: value for what, value in old.items()})
        body = immutable_body(writer, "profile", profile.model_dump(mode="json"), control=True)
        revision = cast("int", saved.data["revision"]) + 1
        data: dict[str, JsonValue] = {"revision": revision, **body.model_dump(mode="json"), **marks}
        writer.append(PROFILE, key=f"profile-undo-{revision}", data=data)


_LOOK_AGAIN: Final = "This is not what you saw; look at the changes again before you undo one"
_GONE: Final = "Its words can't be read any more"
_LOOKED_AT: Final = 50
"""How many of the Heinzel's own changes are gone through for each answer."""


@dataclass(frozen=True, slots=True)
class _Plan:
    """What one press on Undo does."""

    step: _Step
    also: list[_Read]
    """The later changes that go too, the oldest first."""
    old: Fields | None
    """All its words as they are then; None when a job goes."""
    differs: "list[What]"
    """What of it is not so today."""
    today: Fields
    read: bool = field(kw_only=True)
    """Whether something of it was written after the Heinzel had read something."""

    @property
    def offer(self) -> UndoOffer:
        also = [ChangeRef(change_id=r.step.change_id, line=_line(r)) for r in reversed(self.also)]
        return UndoOffer(also=also, result=_parts(self.today, self.old or {}, self.differs if self.today else []))


def _later(step: _Step, change_id: str) -> bool:
    return _number(step.change_id) > _number(change_id)


def _number(change_id: str) -> int:
    digits = change_id.removeprefix("change-")
    return int(digits) if digits.isdecimal() else 0


def _parts(before: Fields, after: Fields, whats: "Iterable[What]") -> list[ChangePart]:
    return [_part(before, after, what) for what in _SHOWN if what in whats]


def _part(before: Fields, after: Fields, what: What) -> ChangePart:
    was, now = (each.get(what, _NOTHING) for each in (before, after))
    if what == "look":
        return ChangePart(what=what, was=_looks(was[0], now[0]), now=_looks(now[0], was[0]))
    return ChangePart(what=what, was=was[1], now=now[1])
