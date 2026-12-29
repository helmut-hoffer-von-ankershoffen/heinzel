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
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._artifact_undo",
    "heinzel.modules.heinzel._job_fields",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._job_setup",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._own_records",
    "heinzel.modules.heinzel._own_undo",
    "heinzel.modules.heinzel._personal_profile",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._talk_model",
    "heinzel.modules.heinzel._unmarked",
    "heinzel.modules.heinzel._with_sound",
    "heinzel.modules.heinzel._word_traces",
]

import contextlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent, SessionWriter
from heinzel.modules.heinzel._artifact_journal import ARTIFACT_REMOVED, ARTIFACT_SAVED
from heinzel.modules.heinzel._artifact_undo import words_of_artifact, write_artifact_back
from heinzel.modules.heinzel._change_models import (
    THE_PERSON,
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
from heinzel.modules.heinzel._job_model import in_words
from heinzel.modules.heinzel._job_models import HeinzelJob
from heinzel.modules.heinzel._job_records import PAUSED, REMOVED, RESUMED, ROLE, SAVED, Facts, apply
from heinzel.modules.heinzel._job_setup import setup_lines, setup_of, undo_needs_a_press
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.modules.heinzel._own_records import OWN_DROPPED, OWN_SAVED
from heinzel.modules.heinzel._own_undo import words_of_entry, write_back
from heinzel.modules.heinzel._personal_profile import PersonalProfile
from heinzel.modules.heinzel._said_changes import paused_in_words
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.modules.heinzel._talk_model import CHOSEN, Wanted, said, wanted_in, words_of
from heinzel.modules.heinzel._unmarked import nothing_was_read_before
from heinzel.modules.heinzel._with_sound import WITH, WITHOUT
from heinzel.modules.heinzel._word_traces import LOST, still_there, word_set

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_models import HeinzelAppearance

PROFILE: Final = "profile.updated"
TOGETHER: Final = timedelta(minutes=5)
"""The app saves while a person types: what they write within this time of the last word is one change."""
_JOB_KINDS: Final = frozenset({SAVED, PAUSED, RESUMED, REMOVED})
_COMES_AND_GOES: Final = frozenset({"job", "entry", "artifact"})
_SHORT: Final = 120

type Thing = tuple[Literal["role", "profile", "job", "entry", "talk", "artifact"], str]
"""What a record is about; a job, an entry of its own schedule and an artifact with its id."""
type Fields = "dict[What, tuple[Any, str]]"
"""Each thing that can be different: as it is kept, and in words."""


@dataclass(frozen=True, slots=True)
class _State:
    """How one thing stood: the record that holds its words, and for a job whether it was paused."""

    saved: SessionEvent | None
    paused: bool = False
    until: datetime | None = None

    def same(self, other: "_State") -> bool:
        return self.saved is other.saved and (self.paused, self.until) == (other.paused, other.until)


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
    def said_to(self) -> tuple[str, str] | None:
        """The other Heinzel its person said this to, and the turn of that chat."""
        found = self.event.data.get("said_to")
        return (str(found.get("session")), str(found.get("turn"))) if isinstance(found, dict) else None

    @property
    def by(self) -> Literal["person", "heinzel"]:
        return "heinzel" if self.event.data.get("by") == "heinzel" else "person"

    @property
    def kind(self) -> Literal["changed", "made", "removed"]:
        if self.thing[0] not in _COMES_AND_GOES or (self.before.saved is not None and self.after.saved is not None):
            return "changed"
        return "made" if self.before.saved is None else "removed"


def _thing(event: SessionEvent) -> Thing | None:
    if event.kind == ROLE:
        return "role", ""
    if event.kind == PROFILE:
        return "profile", ""
    if event.kind == CHOSEN:
        return "talk", ""
    if event.kind in {OWN_SAVED, OWN_DROPPED}:
        return "entry", str(event.data.get("entry_id"))
    if event.kind in {ARTIFACT_SAVED, ARTIFACT_REMOVED} and isinstance(made := event.data.get("artifact_id"), str):
        return "artifact", made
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
    if step.said_to or last.said_to:
        return step.said_to == last.said_to
    words = step.event.kind == last.event.kind and step.event.kind not in {PAUSED, RESUMED, OWN_SAVED}
    if step.marked("asked") or last.marked("asked"):
        return False  # a press on a card is a change of its own
    return words and step.event.ts - last.event.ts <= TOGETHER


class _Stands:
    """How each thing stands while the records are gone through."""

    def __init__(self) -> None:
        self._facts, self._entries, self._made = Facts(), dict[str, SessionEvent](), dict[str, SessionEvent]()
        self._latest = dict[str, SessionEvent]()
        """The words of its profile and the choice for the talk, by the kind of the record."""

    def state(self, thing: Thing) -> _State:
        """How it stands."""
        facts, (kind, of) = self._facts, thing
        match kind:
            case "job":
                return _State(facts.jobs.get(of), of in facts.paused, facts.until.get(of))
            case "entry":
                return _State(self._entries.get(of))
            case "artifact":
                return _State(self._made.get(of))
            case "role":
                return _State(facts.role)
            case _:
                return _State(self._latest.get(CHOSEN if kind == "talk" else PROFILE))

    def take(self, event: SessionEvent) -> None:
        """Let one more record count."""
        if event.kind in {PROFILE, CHOSEN}:
            self._latest[event.kind] = event
        elif event.kind == OWN_SAVED:
            self._entries[str(event.data.get("entry_id"))] = event
        elif event.kind == OWN_DROPPED:
            self._entries.pop(str(event.data.get("entry_id")), None)
        elif event.kind == ARTIFACT_SAVED:
            self._made[str(event.data.get("artifact_id"))] = event
        elif event.kind == ARTIFACT_REMOVED:
            self._made.pop(str(event.data.get("artifact_id")), None)
        else:
            apply(self._facts, event)


def _steps(
    events: Iterable[SessionEvent], born: list[_Step] | None = None
) -> tuple[list[_Step], Callable[[Thing], _State]]:
    """Every change, the oldest first, and how each thing stands after all of them."""
    stands, found, latest = _Stands(), dict[str, _Step](), dict[Thing, _Step]()
    state = stands.state
    for event in events:
        thing = _thing(event)
        before = state(thing) if thing is not None else None
        stands.take(event)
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
    "job": ("title", "when", "task", "tell", "with_sound", "thinking", "runs_on", "skill", "setup", "today", "state"),
    "entry": ("title", "when", "task", "tell", "skill", "state"),
    "talk": ("model", "effort"),
    "artifact": ("called", "shows", "place", "size", "order", "every", "native"),
}
"""What there is of each thing, for a record whose words can't be read any more."""
_SHOWN: Final["tuple[What, ...]"] = ("role", "name", "look", *_HAS["job"], *_HAS["talk"], *_HAS["artifact"])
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
    said = list[str]()
    for name in type(look).model_fields:  # all of them: a part nobody chose is left out of a dump
        value = getattr(look, name)
        if other is None or value != getattr(other, name):
            words = ", ".join(cast("list[str]", value)) or "none" if isinstance(value, list) else value or "as in hz"
            said.append(f"{name.replace('_', ' ')}: {words}")
    return ", ".join(said)


def _line(read: _Read) -> str:
    """The change in one line."""
    kind, title = read.step.kind, _title(read)
    if read.damaged:
        return _GONE
    if read.step.thing[0] == "entry" and kind != "changed":
        return f"Wakes itself: {title}, {read.after['when'][1]}" if kind == "made" else f"Wakes itself no more: {title}"
    if read.step.thing[0] == "artifact" and kind != "changed":
        called = (read.after or read.before)["called"][1]
        return f"A new widget: “{called}”" if kind == "made" else f"The widget “{called}” was taken away"
    if kind == "made":
        return f"A new job: “{title}”, {read.after['when'][1]}"
    if kind == "removed":
        return f"The job “{title}” was removed"
    return _changed(read, read.differs, title)


def _changed(read: _Read, differs: "Iterable[What]", title: str) -> str:
    said = [_bit(what, read.after.get(what, _NOTHING)) for what in differs]
    return f"“{title}”: {', '.join(said)}" if read.step.thing[0] in _COMES_AND_GOES else "; ".join(said)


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
        "with_sound": words,
        "thinking": f"thinks {words}",
        "skill": f"goes by the skill {words}" if there else "goes by no skill any more",
        "runs_on": f"runs on {words}",
        "setup": "other fixed words for its runs" if there else "no fixed words for its runs any more",
        "today": "stands on Today" if there else "not on Today any more",
        "state": words if there else "goes on",
        "model": f"Answers here with {words}",
        "effort": f"Effort of its answers here: {words.lower()}",
        "called": f"called “{words}”",
        "shows": f"shows {words}",
        "place": f"stands {words}",
        "size": f"{words} in size",
        "order": "another place on Today",
        "every": "how often it is new",
        "native": "another look on your devices",
    }
    return said[what]


def _title(read: _Read) -> str:
    words = read.before or read.after
    return words.get("title", words.get("called", _NOTHING))[1]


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
        if thing[0] == "talk":  # it has no words of its own: they stand in the record itself
            chose = wanted_in(state.saved)
            model, effort = words_of(chose.model, chose.effort)
            return {"model": ((chose.model, chose.access), model), "effort": (chose.effort, effort)}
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
            case "entry" | "artifact" as kind:
                return cast("Fields", words_of_entry(body, _TELLS) if kind == "entry" else words_of_artifact(body))
            case "job":
                job = HeinzelJob.model_validate(as_read(HeinzelJob, body, state.saved.data))
                level = getattr(job, "thinking", None)  # an hz in memory may know none yet
                return {
                    "title": (job.title, job.title),
                    "task": (job.task, job.task),
                    "when": (job.when, when_in_words(job.when)),
                    "tell": (job.tell, _TELLS[job.tell]),
                    "with_sound": (True, WITH) if getattr(job, "with_sound", False) is True else (None, WITHOUT),
                    "thinking": (level, _THINKS[level]),
                    "skill": (skill := getattr(job, "skill", None), skill or ""),
                    "runs_on": (on := getattr(job, "runs_on", None), in_words(on)),
                    "setup": (setup := setup_of(job), "\n".join(setup_lines(setup))),
                    "today": (job.today, "yes" if job.today else "no"),
                    "state": (state.until or state.paused, paused_in_words(state.until) if state.paused else "on"),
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

    def taken_back(
        self, most: int = 5, hidden: frozenset[tuple[str, str]] = frozenset(), *, said_to: str = ""
    ) -> list[str]:
        """What the person took back of the Heinzel's own changes, one line each, the newest first.

        Its history still holds the wish such a change came from. Not what it changed again since, for then the person
        asked anew, or what is so again by now. And nothing that was written after a read, for it may be a stranger's:
        neither the change itself nor a name the job had then. `hidden`: the words this chat may not hear. `said_to`:
        instead of its own changes those its person said to that other Heinzel, whose history holds the wish (ADR 0220).
        """
        steps, now = _steps(self._crud.repository.control_read(self._session).events)
        if not (undone := _undone(steps)):
            return []
        latest = dict[tuple[Thing, What], str]()
        own = [
            step
            for step in steps
            if step.kind == "changed" and ((step.said_to or ("",))[0] == said_to if said_to else step.by == "heinzel")
        ][-_LOOKED_AT:]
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
                kind, of = step.thing
                named: What = "called" if kind == "artifact" else "title"
                instead = {"artifact": "One of its widgets", "entry": "Part of its schedule"}.get(
                    kind, "One of its jobs"
                )
                # A chat hears the words of its schedule only when it asks for them, for they may be private.
                title = instead if kind == "entry" or (of, named) in hidden else today.get(named, _NOTHING)[1]
                lines.append(_changed(read, differs, title))
        return lines[:most]

    def before(self, change_id: str) -> list[SessionEvent]:
        """The journal as it was right before one change, which may be several records."""
        events = self._crud.repository.control_read(self._session).events
        first = next(step.events[0].seq for step in _steps(events)[0] if step.change_id == change_id)
        return [event for event in events if event.seq < first]

    def written_after_a_read(self, events: list[SessionEvent] | None = None) -> frozenset[tuple[Thing, What]]:
        """What stands today as the Heinzel wrote it after it had read something; `events`: its journal, if at hand.

        Also what a person has corrected since, as long as one of the words it brought is left: a letter more does not
        make a stranger's words theirs. A text that comes back just as it stood, by an Undo, is again what it was then.
        What is removed has no words, and gets back its own when it comes back.
        """
        events = self._crud.repository.control_read(self._session).events if events is None else events
        if nothing_was_read_before(events):
            return frozenset()
        steps, _ = _steps(events, born := list[_Step]())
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
                    left[key] = brought | ({LOST} if marked and not after else set())
                    continue
                if not read.damaged:
                    stood[*key, was] = brought
                if (*key, text) not in stood:
                    now = word_set(text)
                    stood[*key, text] = still_there(brought, text) | ((now - word_set(was) or now) if marked else set())
                left[key] = stood[*key, text]
            for what, (_, text) in after.items():
                # Also what is no difference: a job is born without a level of thinking, and that stands from then on.
                stood.setdefault((step.thing, what, text), left.get((step.thing, what), set()))
        gone = {thing for thing, after in {step.thing: step.after for step in steps}.items() if after.saved is None}
        # An entry of its own schedule keeps its own mark, and a chat hears its words only when it asks for them.
        return frozenset(key for key, words in left.items() if words and key[0] not in gone and key[0][0] != "entry")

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
            through=self._through(step),
            kind=step.kind,
            job_id=step.thing[1] if step.thing[0] == "job" else None,
            entry_id=step.thing[1] if step.thing[0] == "entry" else None,
            title=_title(read),
            line=_line(read),
            parts=_parts(read.before, read.after, read.differs),
            undoes=step.undoes,
            undo=plan.offer if isinstance(plan, _Plan) else None,
            no_undo=plan if isinstance(plan, str) else "",
        )

    def _through(self, step: _Step) -> str:
        """The name of the Heinzel its person said it to; it may be called something else by now."""
        if step.said_to is None:
            return ""
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            return profile_of(self._crud, step.said_to[0]).name
        return "another Heinzel"

    def said_in(self, turn: str) -> list[str]:
        """The changes that an answer in another Heinzel's chat made, by that turn; the oldest first."""
        steps, _ = _steps(self._crud.repository.control_read(self._session).events)
        return [step.change_id for step in steps if step.said_to is not None and step.said_to[1] == turn]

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

    def undo(
        self, change_id: str, also: Sequence[str], *, newest: str = "", by: Author | None = None
    ) -> HeinzelChanges:
        """Bring back what was there before one change; `also` names the later ones that go with it, as they were shown.

        Twice is once. `newest`: the newest change of all that was shown, so that a press sent again much later does
        not undo what the person has brought back since. `by`: in which chat and turn they said it, if not with a press.
        What stands fixed for the runs of a job comes back by a press alone.

        Raises:
            HeinzelError: If there is no such change or no Undo for it, others would go than the ones named, or only a
                press may do it.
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
                same = (each for each in steps[at:] if each.thing == steps[at].thing)
                if newest and any(_number(each.change_id) > _number(newest) for each in same):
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
                self._pressed_if_fixed(steps, plan, said=by is not None)
                author = replace(by or THE_PERSON, undoes=(change_id, *going), after_reading=plan.read)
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
        gone = now(step.thing).saved is None and step.thing[0] in _COMES_AND_GOES
        if any(read.step.kind != "changed" for read in also) or (gone and step.kind == "changed"):
            what = {"entry": "part of its schedule", "artifact": "widget"}.get(step.thing[0], step.thing[0])
            return f"This {what} was removed since; undo that first" if gone else f"This {what} is another one by now"
        left = [each for each in own if each.change_id not in after | {read.step.change_id for read in also}]
        return self._what_is_left(step, also, left, own[0], self._now(step.thing, now), touched)

    def _what_is_left(  # noqa: PLR0913, PLR0917 - what goes, what stays, and how it is today
        self, step: _Step, also: list[_Read], left: list[_Step], first: _Step, today: Fields, touched: "set[What]"
    ) -> "_Plan | str":
        """The words that the changes in `left` make, for all that is `touched`."""
        lives = next((each.after.saved is not None for each in reversed(left) if each.kind != "changed"), None)
        if not (first.before.saved is not None if lives is None else lives) and step.thing[0] in _COMES_AND_GOES:
            return _Plan(step, also, None, [], today, read=False)
        old, last = dict(today), dict["What", _Step]()
        for what in touched if today else _SHOWN:
            made = (self._read(each) for each in reversed(left))
            source = next(
                (read for read in made if read.damaged or what in read.differs or read.step.kind == "made"), None
            )
            if (words := source or self._read(first)).damaged:
                return _GONE
            # Of a job that was made with nothing chosen, that stands in no change: it is how the job began.
            if (value := (words.after if source or not words.before else words.before).get(what)) is not None:
                old[what] = value
            if source and what in source.differs:
                last[what] = source.step
        differs: list[What] = [what for what in _SHOWN if what in old and old[what][0] != today.get(what, _NOTHING)[0]]
        if not differs:
            return "It is like before again already"
        read = any(last[what].marked("after_reading") for what in differs if what in last)
        return _Plan(step, also, old, differs, today, read=read)

    def _pressed_if_fixed(self, steps: Sequence[_Step], plan: "_Plan", *, said: bool) -> None:
        """Hold an Undo that would leave other fixed words for the runs of a job than stand, or stood when it went."""
        if plan.step.thing[0] != "job" or plan.old is None:
            return
        last = next(each for each in reversed(steps) if each.thing == plan.step.thing)
        stood = self._now(last.thing, lambda _: last.after if last.after.saved is not None else last.before)
        way = "" if said else self._crud.repository.authentication
        same = "setup" in stood and stood["setup"][0] == plan.old.get("setup", _NOTHING)[0]
        undo_needs_a_press(way, same=same)

    def _write(self, writer: SessionWriter, plan: "_Plan", today: Fields, author: Author) -> None:
        """Write the old words as a new record.

        Raises:
            HeinzelError: If the Heinzel has as many jobs as it can have.
        """
        marks = self._journal.marks(writer, author)
        kind, of = plan.step.thing
        if kind in {"entry", "artifact"}:
            words = {what: value for what, (value, _) in plan.old.items()} if plan.old is not None else None
            write = write_back if kind == "entry" else write_artifact_back
            write(self._crud, writer, self._session, of, words, marks)
            return
        if plan.old is None:
            writer.append(REMOVED, turn=author.turn, data={"job_id": of, **marks})
            return
        old: dict[What, Any] = {what: value for what, (value, _) in plan.old.items()}
        if kind == "role":
            body = immutable_body(writer, "job-role", old["role"], control=True)
            writer.append(ROLE, turn=author.turn, data={**body.model_dump(mode="json"), **marks})
        elif kind == "talk":
            model, access = old["model"]
            writer.append(CHOSEN, turn=author.turn, data={**said(Wanted(model, old["effort"], access)), **marks})
        elif kind == "profile":
            self._write_profile(writer, {what: old[what] for what in plan.differs}, marks, author.turn)
        else:
            if not today:
                self._room()
            until = old.pop("state")
            paused = bool(until)
            ends: dict[str, JsonValue] = {"until": until.isoformat()} if isinstance(until, datetime) else {}
            if plan.differs == ["state"]:
                writer.append(PAUSED if paused else RESUMED, turn=author.turn, data={"job_id": of, **marks, **ends})
                return
            loud = {"with_sound": True} if old.pop("with_sound", None) else {}  # an hz in memory may know none yet
            job = HeinzelJob.model_validate({"job_id": of, **old, **loud})
            data: dict[str, JsonValue] = {**self._journal.words(writer, job), "job_id": of, **marks}
            data["new_times"] = "when" in plan.differs
            if "state" in plan.differs:
                data |= {"paused": paused, **ends}
            writer.append(SAVED, turn=author.turn, data=data)

    def _room(self) -> None:
        if len(self._journal.standing(self._session).jobs) >= MAX_JOBS:
            msg = f"A Heinzel can have {MAX_JOBS} jobs; remove one first"
            raise HeinzelError(msg)

    def _write_profile(
        self, writer: SessionWriter, old: "dict[What, Any]", marks: "dict[str, JsonValue]", turn: str | None
    ) -> None:
        events = self._crud.repository.control_read(self._session).events
        saved = next(event for event in reversed(events) if event.kind == PROFILE)
        profile = PersonalProfile.model_validate(self._crud.read_body(self._session, saved), strict=False)
        names = {"look": "appearance", "name": "name"}
        profile = profile.model_copy(update={names[what]: value for what, value in old.items()})
        body = immutable_body(writer, "profile", profile.model_dump(mode="json"), control=True)
        revision = cast("int", saved.data["revision"]) + 1
        data: dict[str, JsonValue] = {"revision": revision, **body.model_dump(mode="json"), **marks}
        writer.append(PROFILE, key=f"profile-undo-{revision}", turn=turn, data=data)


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
