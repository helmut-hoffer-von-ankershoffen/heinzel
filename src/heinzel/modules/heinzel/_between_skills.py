"""How skills get from one Mac of a person to the others (ADR 0246, point 14).

Two doors: what each skill is like there, and one of them, in parts. No door writes. This Mac compares, fetches and
hands what came to the skills' own store (`_skill_between.py`), which alone writes the folder and decides whose yes
counts. A skill that waits for a yes here is named to nobody.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._skill_records",
    "heinzel.modules.heinzel._this_workspace",
]

import contextlib
import fcntl
import hashlib
import json
import os
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Annotated, Final

from pydantic import Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_models import Hash, Wire
from heinzel.modules.heinzel._between_store import Connection, Store
from heinzel.modules.heinzel._skill_between import (
    MOST,
    Facts,
    Going,
    SkillsBetween,
    WaitsForPressError,
    renamed,
)
from heinzel.modules.heinzel._skill_records import ChangedMeanwhileError, ThereAlreadyError
from heinzel.modules.heinzel._skill_states import (
    MOST_ASIDE,
    MOST_BEFORE,
    SkillLine,
    changed,
    newer,
    read_lines,
    second_name,
    set_aside,
    settled,
    write_lines,
)
from heinzel.modules.heinzel._this_workspace import as_folder
from heinzel.services.core._private_control import private_directory
from heinzel.spec._skill_declarations import SkillName

MOST_SKILLS: Final = 700
"""In one answer, deleted ones too; with their stamps they fit into it."""
PART: Final = 250_000
"""Letters of a skill in one answer."""
_AHEAD: Final = 600.0
"""Seconds that a clock may be ahead; two Macs further apart don't talk at all."""
_AGAIN: Final = 3_600.0
"""Seconds until a skill that can't be one here is fetched again."""
_SOME_MAC: Final = "another Mac"

Stamp = Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")]


class SkillState(Wire):
    """One skill as the other Mac has it, or that it is gone."""

    name: SkillName
    stamp: Stamp
    before: Annotated[list[Stamp], Field(max_length=MOST_BEFORE)] = Field(default_factory=list[str])
    aside: Annotated[list[Stamp], Field(max_length=MOST_ASIDE)] = Field(default_factory=list[str])
    print: Hash | None
    at: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    by: Annotated[str, Field(max_length=200)]


class SkillStates(Wire):
    """Every skill that goes to other Macs."""

    skills: Annotated[list[SkillState], Field(max_length=MOST_SKILLS)]


class WantSkill(Wire):
    """Which one, in which state, and from which letter on."""

    name: SkillName
    stamp: Stamp
    start: Annotated[int, Field(ge=0, le=MOST)] = 0


class SkillPart(Wire):
    """A part of its text, none of a deleted one; and what goes beside it, as its store wrote it."""

    facts: Annotated[str, Field(max_length=20_000)]
    text: Annotated[str, Field(max_length=PART)] | None
    more: bool = False


type Fetched = tuple[bytes | None, Facts]
type Fetch = Callable[[SkillLine], Fetched]


@dataclass(frozen=True, slots=True)
class Took:
    """What became of the skills of one visit."""

    whole: bool
    """Whether nothing is left for the next one."""
    problem: str = ""


class SharedSkills:
    """The skills of this Mac beside those of the others."""

    def __init__(
        self,
        shelf: Callable[[], SkillsBetween],
        folder: Path,
        name: Callable[[], str],
        clock: Callable[[], float] = time.time,
    ) -> None:
        """`shelf`: the store of the skills; `folder`: where hz keeps what it last knew; `name`: of this Mac."""
        self._shelf, self._folder, self._name, self._clock = shelf, folder, name, clock
        self._refused = dict[tuple[str, str], tuple[float, str]]()

    @property
    def _file(self) -> Path:
        return self._folder / "skills.json"

    @contextlib.contextmanager
    def _alone(self) -> Generator[None]:
        """One at a time in any process: a skill that has just arrived must not look like a change made here.

        Yields:
            Nothing.

        Raises:
            HeinzelError: If that can't be made sure.
        """
        try:
            private_directory(self._folder)
            handle = os.open(self._folder / "skills.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        except OSError as exc:
            msg = "The skills can't be compared with your other Macs now"
            raise HeinzelError(msg) from exc
        try:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield
        finally:
            os.close(handle)

    # What stands here -------------------------------------------------------------------------------------------------

    def _look(self, shelf: SkillsBetween) -> tuple[dict[str, SkillLine], dict[str, Going]]:
        """Note what is different since the last time; only what stands here with a yes, or was deleted by hz."""
        lines, here = read_lines(self._file), {each.name: each for each in shelf.going()}
        new = dict[str, SkillLine]()
        for name, going in here.items():
            before = lines.get(name)
            if not self._is_new(going, before):
                continue
            try:
                facts = shelf.facts(name)
            except HeinzelError:
                continue  # it changed just now: the next look sees it
            at = min(facts.at.timestamp(), self._clock())
            kept = facts if going.gone else None
            text = None if going.gone else going.print
            now = SkillLine(name, "", (), text, at, self._name(), kept=going.kept, facts=kept)
            new[name] = changed(before, now)
        if new:
            lines |= new
            write_lines(self._file, lines)
        return lines, here

    @staticmethod
    def _is_new(going: Going, before: SkillLine | None) -> bool:
        if going.gone:
            return before is not None and before.print is not None  # what was never shared is deleted nowhere else
        if going.held or not going.print:
            return False
        return before is None or (before.print, before.kept) != (going.print, going.kept)

    def lines(self) -> list[SkillLine]:
        """What the other Macs may know of.

        Raises:
            HeinzelError: If it can't be read now.
        """
        with self._alone():
            return self._named(*self._look(self._shelf()))

    @staticmethod
    def _named(lines: Mapping[str, SkillLine], here: Mapping[str, Going]) -> list[SkillLine]:
        def goes(line: SkillLine) -> bool:
            going = here.get(line.name)
            if line.print is None:
                return going is None or going.gone or not going.print
            return going is not None and not going.held and going.print == line.print

        return [each for each in lines.values() if goes(each)]

    def digest(self) -> str:
        """The same in one hash.

        Raises:
            HeinzelError: If it can't be read now.
        """
        said = sorted((each.name, each.stamp, each.print or "") for each in self.lines())
        return hashlib.sha256(json.dumps(said).encode()).hexdigest()

    # The doors --------------------------------------------------------------------------------------------------------

    def states(self) -> SkillStates:
        """What the other Mac hears of them.

        Raises:
            HeinzelError: If it can't be read now, or there are more than one answer holds.
        """
        lines = self.lines()
        if len(lines) > MOST_SKILLS:
            msg = f"There are more than {MOST_SKILLS} skills, with the deleted ones"
            raise HeinzelError(msg)
        return SkillStates(
            skills=[
                SkillState(
                    name=each.name,
                    stamp=each.stamp,
                    before=list(each.before),
                    aside=list(each.aside),
                    print=each.print,
                    at=each.at,
                    by=each.by[:200],
                )
                for each in lines
            ]
        )

    def part(self, wanted: WantSkill) -> SkillPart:
        """A part of one that goes now, in the state that was asked for.

        Raises:
            HeinzelError: If it is not there like that any more.
        """
        shelf = self._shelf()
        with self._alone():
            lines = self._named(*self._look(shelf))
            line = next((each for each in lines if (each.name, each.stamp) == (wanted.name, wanted.stamp)), None)
            if line is None:
                msg = "It has changed since"
                raise HeinzelError(msg)
            if line.print is None:
                return SkillPart(facts=(line.facts or shelf.facts(line.name)).model_dump_json(), text=None)
            packed, facts = shelf.packed(line.name), shelf.facts(line.name)
        if _print(packed) != line.print:
            msg = "It has changed since"
            raise HeinzelError(msg)
        text, end = packed.decode(), wanted.start + PART
        return SkillPart(facts=facts.model_dump_json(), text=text[wanted.start : end], more=end < len(text))

    # What comes -------------------------------------------------------------------------------------------------------

    def take(self, mac: str, told: Sequence[SkillState], fetch: Fetch) -> Took:
        """Make the skills here what follows from those there; `mac`: how the person knows that one.

        Raises:
            HeinzelError: If the skills here can't be read now. One that can't be taken holds up no other.
        """
        with self._alone():
            shelf = self._shelf()
            mine, here = self._look(shelf)
            for state in told:
                if state.print is not None and (there := here.get(state.name)) and there.print == state.print:
                    shelf.both_have(state.name, state.print, mac=mac)
        whole, problems, plan = True, list[str](), list[SkillLine]()
        for state in told:
            line = _believed(state, self._clock())
            if line is None:
                problems.append(f"“{state.name}” comes from a time that is not here yet; look at the clocks")
            elif self._is_news(line, mine.get(line.name)):
                plan.append(line)
        leaving = sum(self._leaves(each, mine.get(each.name), here.get(each.name)) for each in plan)
        for line in plan:
            until, why = self._refused.get((mac, line.stamp), (0.0, ""))
            if self._clock() < until:
                problems.append(why)
                continue
            try:
                self._settle(mac, line, fetch, leaving)
            except (WaitsForPressError, ChangedMeanwhileError):
                whole = False  # the store told the person, or somebody writes just now
            except _NotTakenError as no:
                self._refused[mac, line.stamp] = self._clock() + _AGAIN, str(no)
                problems.append(str(no))
        return Took(whole and not problems, " ".join(problems[:3]))

    @staticmethod
    def _is_news(line: SkillLine, mine: SkillLine | None) -> bool:
        if mine is None:
            return line.print is not None  # what was never here can't be deleted here
        return mine.stamp != line.stamp and not newer(mine, line)

    @staticmethod
    def _leaves(line: SkillLine, mine: SkillLine | None, here: Going | None) -> bool:
        """Whether this one takes a skill away here."""
        return line.print is None and here is not None and bool(here.print) and settled(mine, line)[0].print is None

    def _settle(self, mac: str, theirs: SkillLine, fetch: Fetch, leaving: int) -> None:
        """Take one of them. What is needed is fetched first, then compared once more and written under one lock.

        Raises:
            ChangedMeanwhileError: If something else stands here by now.
            WaitsForPressError: If the person says it first.
            _NotTakenError: If it can't be a skill here.
        """
        shelf = self._shelf()
        with self._alone():
            before = self._look(shelf)[0].get(theirs.name)
            own = _facts_of(shelf, theirs.name)
        came = None
        if self._needs_text(before, theirs):
            came = fetch(theirs)
        elif theirs.print is not None:
            facts = fetch(theirs)  # the same text: only a stricter mark of the other Mac would change anything
            came = facts if _stricter(facts[1], own) else None
        with self._alone():
            lines, here = self._look(shelf)
            if lines.get(theirs.name) != before:
                raise ChangedMeanwhileError(theirs.name)
            try:
                self._write(_Way(shelf, mac, leaving, lines, here), theirs, came)
            except (WaitsForPressError, ChangedMeanwhileError):
                raise
            except HeinzelError as exc:
                msg = f"“{theirs.name}” can't be brought here: {exc}"
                raise _NotTakenError(msg) from exc

    @staticmethod
    def _needs_text(mine: SkillLine | None, theirs: SkillLine) -> bool:
        line, second = settled(mine, theirs)
        return second is not None or line.print != (mine.print if mine is not None else None)

    def _write(self, way: "_Way", theirs: SkillLine, came: Fetched | None) -> None:
        """Bring what stands here to what follows from the two; the second one is written first.

        Raises:
            HeinzelError: If the store takes it not, or not yet.
        """
        mine, stands = way.lines.get(theirs.name), way.here.get(theirs.name)
        line, second = settled(mine, theirs)
        if mine is None and stands is not None and stands.print and stands.print == theirs.print:
            self._note(way, theirs)  # the same text waits here for a yes of its own
        elif came is None or second is theirs:
            if came is not None and came[0] is not None:
                self._second(way, theirs, came[0], came[1])
            if mine is not None:
                line = replace(line, kept=mine.kept, facts=mine.facts or line.facts)
            self._note(way, line)
        else:
            self._put(way, theirs, came, line, second)

    def _put(self, way: "_Way", theirs: SkillLine, came: Fetched, line: SkillLine, second: SkillLine | None) -> None:
        """Let the store take what came. `line`: what counts from then on; `second`: what stands here and makes room.

        Raises:
            HeinzelError: If it takes it not, or not yet.
        """
        name, mine, stands = theirs.name, way.lines.get(theirs.name), way.here.get(theirs.name)
        was = stands.print or None if stands is not None and not stands.gone else None
        if mine is not None and mine.print is not None and mine.print == was and second is None:
            way.shelf.both_have(name, mine.print, mac=way.mac)  # that Mac made its state from the one that stands here
        aside = None if second is None or was is None else self._makes_room(way, second)
        try:
            way.shelf.arrived(
                name,
                came[0],
                came[1],
                mac=way.mac,
                was=was,
                together=way.leaving,
                beside=aside.name if aside is not None else "",
            )
        except ThereAlreadyError:
            if came[0] is not None:  # a deletion doesn't mean the skill that stands here
                self._second(way, theirs, came[0], came[1])
            return
        here = {each.name: each for each in way.shelf.going()}
        if aside is not None and aside.name in here and here[aside.name].print == aside.print:
            self._note(way, aside)
        kept = here[name].kept if name in here else 0
        self._note(way, replace(line, kept=kept, facts=came[1] if came[0] is None else None))

    @staticmethod
    def _makes_room(way: "_Way", mine: SkillLine) -> SkillLine | None:
        """What stands here under the first of a few second names that no other text has; None if it can't go."""
        try:
            packed = way.shelf.packed(mine.name)
        except HeinzelError:
            return None
        line = mine
        for _ in range(4):
            name = second_name(line)
            line = set_aside(line, name, _print(renamed(packed, name)))
            stands = way.here.get(name)
            if stands is None or stands.gone or stands.print == line.print:
                return line
        return None

    def _second(self, way: "_Way", line: SkillLine, packed: bytes, facts: Facts) -> None:
        """Put one that came under a second name, where it is a skill of its own.

        Raises:
            HeinzelError: If the store does not take it.
        """
        name = second_name(line)
        packed = renamed(packed, name)
        aside = set_aside(line, name, _print(packed))
        known = way.lines.get(name)
        if known is not None and (known.stamp == aside.stamp or newer(known, aside)):
            return
        way.here = {each.name: each for each in way.shelf.going()}
        self._write(way, aside, (packed, facts))

    def _note(self, way: "_Way", line: SkillLine) -> None:
        way.lines[line.name] = line
        write_lines(self._file, way.lines)


@dataclass(slots=True)
class _Way:
    """What one skill is settled with."""

    shelf: SkillsBetween
    mac: str
    leaving: int
    lines: dict[str, SkillLine]
    here: dict[str, Going]


class _NotTakenError(HeinzelError):
    """It can't be a skill here, in words for the person."""


class LinkedSkills:
    """The same for one connection: nothing goes either way unless the person shares the skills with it."""

    def __init__(
        self, shelf: SharedSkills | None, store: Store, as_owner: Callable[[str], AbstractContextManager[None]]
    ) -> None:
        """`as_owner`: reads and writes the owner's skills for a connection the owner made."""
        self._shelf, self._store, self._as_owner = shelf, store, as_owner
        self.unread = ""
        """Why the skills go nowhere now, for the person."""

    def _of(self, connection: Connection) -> SharedSkills | None:
        return self._shelf if self._store.shares_skills(connection) else None

    def digest(self, connection: Connection) -> str | None:
        """All skills in one hash; None when they are not shared with it, or can't be read now."""
        if (shelf := self._of(connection)) is None:
            return None
        try:
            with self._as_owner(connection.id):
                told = shelf.digest()
        except HeinzelError as exc:
            self.unread = str(exc)
            return None
        self.unread = ""
        return told

    def states(self, connection: Connection) -> SkillStates | None:
        """Every skill that goes there; None when they are not shared with it.

        Raises:
            HeinzelError: If they can't be read now.
        """
        if (shelf := self._of(connection)) is None:
            return None
        with self._as_owner(connection.id):
            return shelf.states()

    def part(self, connection: Connection, wanted: WantSkill) -> SkillPart | None:
        """A part of one of them; None when they are not shared with it.

        Raises:
            HeinzelError: If it is not there like that any more.
        """
        if (shelf := self._of(connection)) is None:
            return None
        with self._as_owner(connection.id):
            return shelf.part(wanted)

    def take(self, connection: Connection, told: Sequence[SkillState], fetch: Fetch) -> Took:
        """Make the skills here what follows from those there.

        Raises:
            HeinzelError: If the skills here can't be read now.
        """
        if (shelf := self._of(connection)) is None:
            return Took(whole=False)
        with self._as_owner(connection.id):
            return shelf.take(connection.name, told, fetch)


def _facts_of(shelf: SkillsBetween, name: str) -> Facts | None:
    with contextlib.suppress(HeinzelError):
        return shelf.facts(name)
    return None


def _stricter(theirs: Facts, mine: Facts | None) -> bool:
    """Whether the other Mac says something about the same text that asks for a new yes here."""
    return mine is not None and (
        (theirs.after_reading and not mine.after_reading) or bool(theirs.source and not mine.source)
    )


def _print(packed: bytes) -> str:
    return hashlib.sha256(packed).hexdigest()


def _believed(state: SkillState, now: float) -> SkillLine | None:
    """What the other Mac says of a skill; None when it is of a time that has not come."""
    if state.at > now + _AHEAD:
        return None
    return SkillLine(
        state.name,
        state.stamp,
        tuple(state.before),
        state.print,
        state.at,
        as_folder(state.by) or _SOME_MAC,
        tuple(state.aside),
    )


__all__ = [
    "MOST_SKILLS",
    "PART",
    "Fetch",
    "LinkedSkills",
    "SharedSkills",
    "SkillPart",
    "SkillState",
    "SkillStates",
    "Took",
    "WantSkill",
]
