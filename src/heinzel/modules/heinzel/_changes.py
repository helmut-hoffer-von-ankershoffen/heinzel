"""What changed about a Heinzel, read from the records that made it so, and Undo (ADR 0194).

There is no second list of changes that could say something else than what counts: a job, a role, a name and a
look each stand in a record of the control journal, and the record before it is what was there before. An Undo writes
such a record too, with the old words in it, so it is a change like any other and can be undone. It brings back only
what that change made different; later changes of the same words go with it, and the press must name each of them.

What a Heinzel may use is no part of this: its records are neither listed nor written here, so no Undo gives any of it
back. A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._personal_profile",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
]

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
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
    event: SessionEvent
    """The last record of it, which gives it its id."""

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
    return words and step.event.ts - last.event.ts <= TOGETHER


def _steps(events: Iterable[SessionEvent]) -> tuple[list[_Step], Callable[[Thing], _State]]:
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
        if event.data.get("birth") is True or (event.kind == PROFILE and before.saved is None):
            continue  # it came with the Heinzel
        step = _Step(thing, before, after, event)
        last = latest.get(thing)
        if last is not None and _belongs(last, step):
            del found[last.change_id]
            step = _Step(thing, last.before, after, event)
        found[step.change_id] = latest[thing] = step
    return list(found.values()), state


def _undone(steps: Sequence[_Step]) -> frozenset[str]:
    """The changes that were taken back; an Undo that was itself taken back takes nothing back any more."""
    undone = set[str]()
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
_SHOWN: "Final[tuple[What, ...]]" = ("role", "name", "look", "title", "when", "task", "tell", "today", "state")
_TELLS: Final = {
    "needs-you": "a notification when something needs you",
    "every-time": "a notification every time",
    "never": "no notifications",
}


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _SHORT else f"{text[: _SHORT - 1].rstrip()}…"


def _looks(look: "HeinzelAppearance", other: "HeinzelAppearance | None") -> str:
    """The look in words, only where it is not like `other`."""
    fields = look.model_dump(mode="json")
    beside = other.model_dump(mode="json") if other is not None else {}
    return ", ".join(
        f"{name}: {', '.join(value) or 'none' if isinstance(value, list) else value or 'as in hz'}"
        for name, value in fields.items()
        if value != beside.get(name, ...)
    )


def _line(read: _Read) -> str:
    """The change in one line."""
    kind, title = read.step.kind, _title(read)
    if read.damaged:
        return "Its words can't be read any more"
    if kind == "made":
        return f"A new job: “{title}”, {read.after['when'][1]}"
    if kind == "removed":
        return f"The job “{title}” was removed"
    said = [_bit(what, read.after.get(what, _NOTHING)) for what in read.differs]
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
                job = HeinzelJob.model_validate(body)
                return {
                    "title": (job.title, job.title),
                    "task": (job.task, job.task),
                    "when": (job.when, when_in_words(job.when)),
                    "tell": (job.tell, _TELLS[job.tell]),
                    "today": (job.today, "yes" if job.today else "no"),
                    "state": (state.paused, "paused" if state.paused else "on"),
                }

    def _read(self, step: _Step) -> _Read:
        try:
            before, after = (self._fields(step.thing, state) for state in (step.before, step.after))
        except (HeinzelError, FileNotFoundError, ValidationError):
            return _Read(step, {}, {}, damaged=True)
        return _Read(step, before, after)

    def seen(self, limit: int = 50) -> HeinzelChanges:
        """The latest changes, the newest first."""
        events = self._crud.repository.control_read(self._session).events
        steps, now = _steps(events)
        undone, retired = _undone(steps), is_retired(events)
        reads = [self._read(step) for step in steps[-limit:]]
        changes = [
            self._change(read, None if retired else _offer(reads[at:], undone, self._now(read, now)))
            for at, read in enumerate(reads)
            if read.differs or read.damaged  # typed and taken away again within the same minutes
        ]
        undone_now = [each.model_copy(update={"undone": each.change_id in undone}) for each in reversed(changes)]
        return HeinzelChanges(session_id=self._session, changes=undone_now, more=len(steps) > limit)

    def taken_back(self, most: int = 5) -> list[str]:
        """What the person took back of the Heinzel's own changes, one line each, the newest first.

        Its history still holds the wish such a change came from. Not one that it changed again since, for then the
        person asked anew; and not one written after a read, for its line may be a stranger's words.
        """
        steps, _ = _steps(self._crud.repository.control_read(self._session).events)
        undone = _undone(steps)
        newest = {step.thing: step for step in steps if step.by == "heinzel"}  # the last one of each thing wins
        lines = [
            _line(self._read(step))
            for step in newest.values()
            if step.change_id in undone and step.event.data.get("after_reading") is not True
        ]
        return lines[::-1][:most]

    def _now(self, read: _Read, now: Callable[[Thing], _State]) -> Fields:
        """The words as they are today."""
        return {} if read.damaged else self._read(_today(read.step, now)).after

    def _change(self, read: _Read, offer: UndoOffer | str | None) -> HeinzelChange:
        event, step = read.step.event, read.step
        return HeinzelChange(
            change_id=step.change_id,
            at=event.ts,
            by=step.by,
            asked=event.data.get("asked") is True,
            after_reading=event.data.get("after_reading") is True,
            why=self._why(event),
            turn_id=event.turn,
            kind=step.kind,
            job_id=step.thing[1] or None,
            title=_title(read),
            line=_line(read),
            parts=[_part(read, what) for what in read.differs],
            undoes=step.undoes,
            undo=offer if isinstance(offer, UndoOffer) else None,
            no_undo=offer if isinstance(offer, str) else "",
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

    def undo(self, change_id: str, also: Sequence[str]) -> HeinzelChanges:
        """Bring back what was there before one change; `also` names the later ones that go with it, as they were shown.

        Twice is once.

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
            undone, reads = _undone(steps), [self._read(step) for step in steps[at:]]
            if change_id not in undone:
                current = self._now(reads[0], now)
                offer = _offer(reads, undone, current)
                if not isinstance(offer, UndoOffer):
                    raise HeinzelError(offer or "There is no Undo for this")
                if (going := [each.change_id for each in offer.also]) != sorted(set(also), key=_number, reverse=True):
                    more = "; ".join(each.line for each in offer.also) or "nothing else"
                    named = " ".join(f"--also {each}" for each in going)
                    msg = f"With it goes: {more}. Say so to undo it: {named}" if going else _LOOK_AGAIN
                    raise HeinzelError(msg)
                self._write(writer, reads[0], current, Author(undoes=(change_id, *going)))
        return self.seen()

    def _write(self, writer: SessionWriter, read: _Read, current: Fields, author: Author) -> None:
        """Write the old words of `read` as a new record.

        Raises:
            HeinzelError: If the Heinzel has as many jobs as it can have.
        """
        step, old = read.step, {what: read.before[what][0] for what in read.differs if what in read.before}
        marks = self._journal.marks(writer, author)
        match step.thing:
            case ("role", _):
                body = immutable_body(writer, "job-role", old.get("role", ""), control=True)
                writer.append(ROLE, data={**body.model_dump(mode="json"), **marks})
            case ("profile", _):
                self._write_profile(writer, old, marks)
            case (_, job_id) if step.kind == "made":
                writer.append(REMOVED, data={"job_id": job_id, **marks})
            case (_, job_id):
                values = {what: value for what, (value, _) in current.items()} | old
                if step.kind == "removed":
                    self._room()
                paused = bool(values.pop("state"))
                if not set(old) - {"state"}:
                    writer.append(PAUSED if paused else RESUMED, data={"job_id": job_id, **marks})
                    return
                job = HeinzelJob.model_validate({"job_id": job_id, **values})
                body = immutable_body(writer, "job", job.model_dump(mode="json"), control=True)
                data: dict[str, JsonValue] = {**body.model_dump(mode="json"), "job_id": job_id, **marks}
                data["new_times"] = "when" in old
                if "state" in old:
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


def _number(change_id: str) -> int:
    digits = change_id.removeprefix("change-")
    return int(digits) if digits.isdecimal() else 0


def _today(step: _Step, now: Callable[[Thing], _State]) -> _Step:
    return _Step(step.thing, step.before, now(step.thing), step.event)


def _part(read: _Read, what: What) -> ChangePart:
    was, now = (each.get(what, _NOTHING) for each in (read.before, read.after))
    if what == "look":
        return ChangePart(what=what, was=_looks(was[0], now[0]), now=_looks(now[0], was[0]))
    return ChangePart(what=what, was=was[1], now=now[1])


def _offer(reads: Sequence[_Read], undone: frozenset[str], current: Fields) -> UndoOffer | str | None:
    """What Undo of the first of `reads` would do, for the later ones after it; why there is none, or None."""
    first, step = reads[0], reads[0].step
    if first.damaged:
        return "Its words can't be read any more"
    if step.change_id in undone:
        return None
    later = [
        read
        for read in reads[1:]
        if read.step.thing == step.thing and not read.step.undoes and read.step.change_id not in undone
    ]
    if any(read.step.kind == "removed" for read in later):
        return "This job was removed since; undo that first"
    if (step.kind == "removed") == bool(current) or any(read.step.kind == "made" for read in later):
        return "This job was made anew since"
    differs = set(first.differs)
    old = {what: first.before.get(what, _NOTHING)[0] for what in differs}
    if step.kind == "changed" and all(current.get(what, _NOTHING)[0] == value for what, value in old.items()):
        return "It is like before again already"
    also = [read for read in later if read.damaged or step.kind != "changed" or differs & set(read.differs)]
    return UndoOffer(also=[ChangeRef(change_id=r.step.change_id, line=_line(r)) for r in reversed(also)])
