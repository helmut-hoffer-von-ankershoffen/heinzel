"""The records of a Heinzel as the changes that they are, one after the other (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._own_records",
    "heinzel.modules.heinzel._place_undo",
    "heinzel.modules.heinzel._tag_undo",
    "heinzel.modules.heinzel._talk_model",
]

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, Literal

from heinzel import SessionEvent
from heinzel.modules.heinzel._artifact_journal import ARTIFACT_REMOVED, ARTIFACT_SAVED
from heinzel.modules.heinzel._job_records import PAUSED, REMOVED, RESUMED, ROLE, SAVED, Facts, apply
from heinzel.modules.heinzel._own_records import OWN_DROPPED, OWN_SAVED
from heinzel.modules.heinzel._place_undo import PLACE_FORGOTTEN, PLACE_SET
from heinzel.modules.heinzel._tag_undo import TAGGED
from heinzel.modules.heinzel._talk_model import CHOSEN

if TYPE_CHECKING:
    from heinzel.modules.heinzel._change_models import What

PROFILE: Final = "profile.updated"
TOGETHER: Final = timedelta(minutes=5)
"""The app saves while a person types: what they write within this time of the last word is one change."""
PART: Final = "undoes_part"
"""A record that puts back one part of a change and leaves the rest of it: which change, and which parts."""
_JOB_KINDS: Final = frozenset({SAVED, PAUSED, RESUMED, REMOVED})
COMES_AND_GOES: Final = frozenset({"job", "entry", "artifact", "named"})

type Thing = tuple[Literal["role", "profile", "job", "entry", "talk", "artifact", "tags", "named"], str]
"""What a record is about; a job, an entry of its own schedule, an artifact and a place with its id."""
type Fields = "dict[What, tuple[Any, str]]"
"""Each thing that can be different: as it is kept, and in words."""


@dataclass(frozen=True, slots=True)
class State:
    """How one thing stood: the record that holds its words, and for a job whether it was paused."""

    saved: SessionEvent | None
    paused: bool = False
    until: datetime | None = None

    def same(self, other: "State") -> bool:
        return self.saved is other.saved and (self.paused, self.until) == (other.paused, other.until)


@dataclass(frozen=True, slots=True)
class Step:
    """One change, from the records alone; several records of one hand, one after the other, are one."""

    thing: Thing
    before: State
    after: State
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
    def takes_back(self) -> bool:
        """Whether it is an Undo, of a whole change or of one part of it."""
        return bool(self.undoes) or PART in self.event.data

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
        if self.thing[0] not in COMES_AND_GOES or (self.before.saved is not None and self.after.saved is not None):
            return "changed"
        return "made" if self.before.saved is None else "removed"


def thing_of(event: SessionEvent) -> Thing | None:
    alone: dict[str, Thing] = {
        ROLE: ("role", ""),
        PROFILE: ("profile", ""),
        CHOSEN: ("talk", ""),
        TAGGED: ("tags", ""),
    }
    if event.kind in alone:
        return alone[event.kind]
    if event.kind in {OWN_SAVED, OWN_DROPPED}:
        return "entry", str(event.data.get("entry_id"))
    if event.kind in {ARTIFACT_SAVED, ARTIFACT_REMOVED} and isinstance(made := event.data.get("artifact_id"), str):
        return "artifact", made
    if event.kind in {PLACE_SET, PLACE_FORGOTTEN}:
        return "named", str(event.data.get("place_id"))
    job = event.data.get("job_id")
    return ("job", job) if event.kind in _JOB_KINDS and isinstance(job, str) else None


def _belongs(last: Step, step: Step) -> bool:
    """Whether `step` goes on with the change before it: the same turn of the Heinzel, or the person still writing."""
    if (
        not last.after.same(step.before)
        or (last.kind, step.kind) != ("changed", "changed")
        or last.takes_back
        or step.takes_back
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


class Stands:
    """How each thing stands while the records are gone through."""

    def __init__(self) -> None:
        self._facts, self._entries, self._made = Facts(), dict[str, SessionEvent](), dict[str, SessionEvent]()
        self._latest = dict[str, SessionEvent]()
        """The words of its profile, the choice for the talk and its tags, by the kind of the record."""

    def state(self, thing: Thing) -> State:
        """How it stands."""
        facts, (kind, of) = self._facts, thing
        match kind:
            case "job":
                return State(facts.jobs.get(of), of in facts.paused, facts.until.get(of))
            case "entry":
                return State(self._entries.get(of))
            case "artifact" | "named":
                return State(self._made.get(of))
            case "role":
                return State(facts.role)
            case _:
                return State(self._latest.get({"talk": CHOSEN, "tags": TAGGED}.get(kind, PROFILE)))

    def take(self, event: SessionEvent) -> None:
        """Let one more record count."""
        if event.kind in {PROFILE, CHOSEN, TAGGED}:
            self._latest[event.kind] = event
        elif event.kind == OWN_SAVED:
            self._entries[str(event.data.get("entry_id"))] = event
        elif event.kind == OWN_DROPPED:
            self._entries.pop(str(event.data.get("entry_id")), None)
        elif event.kind == ARTIFACT_SAVED:
            self._made[str(event.data.get("artifact_id"))] = event
        elif event.kind == ARTIFACT_REMOVED:
            self._made.pop(str(event.data.get("artifact_id")), None)
        elif event.kind in {PLACE_SET, PLACE_FORGOTTEN}:  # their ids begin with `place-`, so they are no artifact's
            self._made.pop(place := str(event.data.get("place_id")), None)
            self._made |= {place: event} if event.kind == PLACE_SET else {}
        else:
            apply(self._facts, event)


def steps_of(
    events: Iterable[SessionEvent], born: list[Step] | None = None
) -> tuple[list[Step], Callable[[Thing], State]]:
    """Every change, the oldest first, and how each thing stands after all of them."""
    stands, found, latest = Stands(), dict[str, Step](), dict[Thing, Step]()
    state = stands.state
    for event in events:
        thing = thing_of(event)
        before = state(thing) if thing is not None else None
        stands.take(event)
        if thing is None or before is None or before.same(after := state(thing)):
            continue
        step = Step(thing, before, after, (event,))
        if event.data.get("birth") is True or (event.kind == PROFILE and before.saved is None):
            if born is not None:
                born.append(step)  # it came with the Heinzel, so it is no change
            continue
        last = latest.get(thing)
        if last is not None and _belongs(last, step):
            del found[last.change_id]
            step = Step(thing, last.before, after, (*last.events, event))
        found[step.change_id] = latest[thing] = step
    return list(found.values()), state


def undone_by(steps: Sequence[Step], more: Iterable[str] = ()) -> frozenset[str]:
    """The changes that were taken back, and `more`; an Undo that was itself taken back takes nothing back any more."""
    undone = set(more)
    for step in reversed(steps):
        if step.change_id not in undone:
            undone |= set(step.undoes)
    return frozenset(undone)


def later(step: Step, change_id: str) -> bool:
    return number(step.change_id) > number(change_id)


def number(change_id: str) -> int:
    digits = change_id.removeprefix("change-")
    return int(digits) if digits.isdecimal() else 0


__all__ = [
    "COMES_AND_GOES",
    "PART",
    "PROFILE",
    "TOGETHER",
    "Fields",
    "Stands",
    "State",
    "Step",
    "Thing",
    "later",
    "number",
    "steps_of",
    "undone_by",
]
