"""How this workspace looks after the others: hand over what waits, hear who is there, fetch changed notes (ADR 0219).

One visit asks `who`, hands over, and fetches the notes when their hash is another one. A workspace that does not answer
is asked again after a growing pause, and at once when it is heard again. What was asked and not answered counts as not
done, so everything here can be done twice without harm.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between_lets",
    "heinzel.modules.heinzel._move_models",
    "heinzel.modules.heinzel._move_offers",
    "heinzel.modules.heinzel._move_places",
    "heinzel.modules.heinzel._skill_records",
]

import contextlib
import fcntl
import logging
import os
import select
import sys
import threading
import time
from collections.abc import Callable, Generator, Sequence
from functools import partial
from http import HTTPStatus
from pathlib import Path
from typing import Final, Literal, Protocol, cast

from packaging.version import InvalidVersion, Version
from pydantic import JsonValue, ValidationError
from pydantic_core import from_json

from heinzel import HeinzelError, __version__
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.heinzel._between_call import Carrier, NotThereError
from heinzel.modules.heinzel._between_keys import Keys, Signer, answer_fits, sign_request
from heinzel.modules.heinzel._between_lets import lets_chats
from heinzel.modules.heinzel._between_models import (
    FARTHEST,
    MOST_BEHIND,
    MOST_PEOPLE,
    Behind,
    Hello,
    NoteName,
    NoteNames,
    NoteTexts,
    Nothing,
    Record,
    Taken,
    WantNotes,
    Who,
    Wire,
)
from heinzel.modules.heinzel._between_notes import Copies, digest, usable
from heinzel.modules.heinzel._between_skills import LinkedSkills, SkillPart, SkillStates, WantSkill
from heinzel.modules.heinzel._between_store import Connection, Store
from heinzel.modules.heinzel._move_between import Moving
from heinzel.modules.heinzel._move_models import MoveAsk, MoveWord
from heinzel.modules.heinzel._move_offers import There
from heinzel.modules.heinzel._move_places import DOOR as PLACES
from heinzel.modules.heinzel._move_places import NotNowError, PlacesAsk, PlacesWord
from heinzel.modules.heinzel._skill_between import MOST, Facts
from heinzel.modules.heinzel._skill_records import ChangedMeanwhileError
from heinzel.services.core._private_control import private_directory

_EVENTS = get_logger("heinzel.between")
EVERY: Final = 60.0
"""Seconds between two visits to a workspace that is there."""
LOOKS: Final = 2.0
"""Seconds between two looks whether another process of hz has something to send."""
GLANCES: Final = 0.2
"""The same where the system can't tell hz of it: one look at the time of one file, and nothing else."""
_UNKNOWN: Final = frozenset({HTTPStatus.UNAUTHORIZED, HTTPStatus.NOT_FOUND})
"""What the doors say to a connection they don't know; the second one where nothing is connected at all."""
SURE: Final = 300.0
"""Seconds of nothing but that answer until the person hears of it: hz may be starting there, or it may be back soon."""
NOTES: Final = 5.0
"""Seconds between two looks whether somebody changed a note by hand: an editor nudges nobody."""
AT_REST: Final = 30.0
"""The same while nobody is connected."""
_NUDGE: Final = "nudge"
_AT_ONCE: Final = 50
"""Notes asked for at once."""


class SaidNoError(HeinzelError):
    """The other workspace answered, and it was no."""

    def __init__(self, status: int, why: str) -> None:
        """`why`: in its words."""
        super().__init__(why)
        self.status = status


class Cargo(Protocol):
    """What is handed over: the messages have a journal of their own, which knows every id."""

    def waiting(self, connection: Connection) -> Sequence[Record]:
        """What still has to go there, the oldest first."""
        ...

    def took(self, connection: Connection, record: Record, taken: Taken) -> None:
        """The other side has it, or will never take it."""
        ...

    def delayed(self, connection: Connection, why: str) -> None:
        """It can't go now; whoever wrote it may know why."""
        ...

    def given_up(self, connection: Connection, why: str) -> None:
        """What waits never goes: the connection is cut."""
        ...

    def take(self, connection: Connection, record: Record) -> Taken:
        """Keep what came from there, once for each id."""
        ...


class Asking:
    """One question to one workspace, signed there and back."""

    def __init__(self, store: Store, keys: Keys, carrier: Carrier, clock: Callable[[], float] = time.time) -> None:
        """Keep what a question needs."""
        self._store, self._keys, self._carrier, self._clock = store, keys, carrier, clock

    def ask[T: Wire](self, connection: Connection, door: str, told: Wire, kind: type[T]) -> T:
        """Knock at a door and read the answer.

        Raises:
            NotThereError: If nobody answers, or somebody who can't sign for that workspace.
            SaidNoError: If it answered no, or one of the two can't read the other.
        """
        if (key := self._keys.get(connection.id)) is None:
            raise NotThereError
        return self._ask(key, connection, door, told, kind)

    def last_word(self, connection: Connection, key: Signer) -> None:
        """Tell a workspace that the connection is cut, with a key that is kept nowhere any more.

        Raises:
            NotThereError: If it is not there; then it finds out when it asks.
            SaidNoError: If it does not know the connection any more either.
        """
        self._ask(key, connection, "cut", Nothing(), Nothing)

    def _ask[T: Wire](self, key: Signer, connection: Connection, door: str, told: Wire, kind: type[T]) -> T:
        body = told.model_dump_json().encode()
        asked = sign_request(key, connection.id, door, body, self._clock())
        answer = self._carrier.ask(connection.address, door, asked.headers, body)
        if not answer_fits(
            connection.peer_key, answer.signature, connection.id, door, asked.nonce, answer.status, answer.body
        ):
            raise NotKnownThereError if answer.status in _UNKNOWN else NotThereError
        self._store.heard(connection.id, self._clock())
        if answer.status == HTTPStatus.UNPROCESSABLE_ENTITY:
            raise UnreadableError(connection.name, answer.body)
        if answer.status != HTTPStatus.OK:
            raise SaidNoError(answer.status, _why(answer.body) if connection.shares == "everything" else "It said no")
        try:
            return kind.model_validate_json(answer.body)
        except ValidationError:
            raise UnreadableError(connection.name, answer.body) from None


class NotKnownThereError(NotThereError):
    """Somebody answers there who doesn't know this connection. No signature says so: it is a hint, and ends nothing."""


class UnreadableError(SaidNoError):
    """The two don't understand each other: one of them needs a newer hz."""

    def __init__(self, name: str, body: bytes) -> None:
        """`body`: the answer, which may still say which hz wrote it."""
        theirs = (_answer_text(body, "hz") or "")[:40]
        super().__init__(HTTPStatus.UNPROCESSABLE_ENTITY, which_to_update(name, theirs))


def which_to_update(name: str, theirs: str, ours: str = __version__) -> str:
    """What the person has to do when two workspaces don't understand each other; `theirs`: the version there."""
    try:
        there, here = Version(theirs), Version(ours)
    except InvalidVersion:
        return f"Update hz here and on {name}"
    if there == here:
        return f"Update hz here and on {name}"
    return f"Update hz on {name}" if there < here else f"Update hz here; {name} has a newer one"


def _answer_text(body: bytes, field: str) -> str | None:
    # Use the same nesting limit as the wire models, even when only reading a diagnostic.
    try:
        answer: object = from_json(body)
    except ValueError:
        return None
    if isinstance(answer, dict) and isinstance(said := cast("dict[str, object]", answer).get(field), str):
        return said
    return None


def _why(body: bytes) -> str:
    said = _answer_text(body, "error")
    return "It said no" if said is None else said[:200]


@contextlib.contextmanager
def delivery_lock(store: Store, connection: str, *, wait: bool = True) -> Generator[None]:
    """Serialize a visit and stopping a queued message across processes.

    Yields:
        Nothing.

    Raises:
        HeinzelError: If the message may already be on its way.
    """
    private_directory(store.folder)
    path = store.lock(connection)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            msg = "This Mac is sending now. Check delivery again in a moment."
            raise HeinzelError(msg) from exc
        yield


class Visits:
    """What one workspace does with each of the others."""

    def __init__(  # noqa: PLR0913 - what a visit needs
        self,
        store: Store,
        asking: Asking,
        cargo: Cargo,
        *,
        notes: Callable[[Connection], str | None],
        copies: Callable[[Connection], Copies],
        skills: LinkedSkills,
        moves: Moving | None = None,
        news: "Callable[[Connection, list[str]], None] | None" = None,
        clock: Callable[[], float] = time.time,
        kept: Callable[[Connection], None] = lambda _connection: None,
        facts: Callable[[str, str, JsonValue], None] = lambda _connection, _hz, _said: None,
    ) -> None:
        """`notes`: all notes this side shares with a connection in one hash; `copies`: where that one's notes go.

        `skills`: those of this side, for each connection that shares them; `moves`: goes on with the Heinzels that
        move there or come from there; `news`: hears which Macs get the skills by a connection for the first
        time; `kept`: hands over what the person wrote to Heinzels there while it was away; `facts`: keeps how that
        workspace says it is, with its version.
        """
        self._facts, self._moves = facts, moves
        self.take_heinzels = set[str]()
        """The workspaces that said a Heinzel can move there."""
        self._there = dict[str, There]()
        """What each said of itself in its last greeting that a Heinzel which moves there needs."""
        self._store, self._asking, self._cargo, self._clock = store, asking, cargo, clock
        self._digest, self._copies, self._kept = notes, copies, kept
        self._announced = dict[str, str]()
        """What each workspace said last that its notes are, in one hash."""
        self._told = dict[str, str | None]()
        """What this one said last that its own are."""
        self._skills = skills
        self.skills_there = dict[str, str | None]()
        """What each said last that its skills are; None while it does not share them."""
        self.behind = dict[str, dict[str, int]]()
        """The Macs that get the skills by way of each one, and how far they are."""
        self._news = news
        self._took = dict[str, str]()
        """Of that, what was taken to the end."""
        self._told_skills = dict[str, str | None]()
        self.problems = dict[str, str]()
        """What is wrong with a workspace that answers, for the person."""
        self._unknown = dict[str, float]()
        """Since when nothing but strangers answers where a workspace was."""
        self.skill_problems = dict[str, str]()
        """Which skills of it can't be brought here, and why."""

    def visit(self, connection: str, *, hello: bool = True) -> bool:
        """Do all there is to do with one workspace; whether it was there.

        `hello`: also say how this side stands and hear who is there. Without it this is the reaction to a hello from
        there, and must not be another one, or the two would greet each other for ever.
        """
        with delivery_lock(self._store, connection):
            now = self._store.connection(connection)
            if now is None or now.state not in {"asked", "joined"}:
                return False
            there = not hello  # then it spoke itself, just now
            try:
                if (greeted := self._greet(now) if hello else now) is None:
                    return True
                there = True
                self._kept(greeted)
                self._unknown.pop(connection, None)
                self._hand_over(greeted)
                self._move(greeted, hello=hello)
                self._fetch(greeted)
                self._fetch_skills(greeted)
            except NotThereError as nobody:
                self.problems.pop(connection, None)
                if not now.joined or not isinstance(nobody, NotKnownThereError):
                    self._unknown.pop(connection, None)
                elif self._clock() - self._unknown.setdefault(connection, self._clock()) >= SURE:
                    self.problems[connection] = (
                        f"Where {now.name} was, somebody answers who doesn't know this connection. If it was cut "
                        "there, cut it here too and connect the two again"
                    )
                self._store.silent(connection, self._clock())
                self._cargo.delayed(now, f"{now.name} is not there now; it goes there when it is back")
                if self._moves is not None:
                    self._moves.silent(now)
                return False
            except SaidNoError as no:
                self._unknown.pop(connection, None)
                if not there:  # with one that only refuses a note or a message the rest goes on
                    self._store.silent(connection, self._clock())
                    self._store.no_facts(connection, "unreadable" if isinstance(no, UnreadableError) else "refuses")
                why = str(no) if isinstance(no, UnreadableError) else f"{now.name} says: {no}"
                self.problems[connection] = why
                self._cargo.delayed(now, why)
                return False
            self.problems.pop(connection, None)
            return True

    def _greet(self, now: Connection) -> Connection | None:
        """Say how it stands here and hear how it stands there; None while a press is missing."""
        mine = self._digest(now) if now.joined else None
        self._told[now.id] = mine
        skills = self._told_skills[now.id] = self._skills.digest(now) if now.joined else None
        version = __version__ if now.joined else ""
        state: Literal["asked", "joined"] = "joined" if now.joined else "asked"
        behind = self.told_behind(now)
        chats = lets_chats(now, self._store.chats(now.id))
        hello = Hello(state=state, notes=mine, hz=version, skills=skills, behind=behind, chats=chats)
        who = self._asking.ask(now, "who", hello, Who)
        if who.state != "joined":
            return None
        if not now.joined:
            self._store.change(now.id, "asked", state="joined", until=None)
        self._store.people(now.id, who.people, self._clock(), who.nameless)
        self._store.set_chats(now.id, there=who.chats)
        (self.take_heinzels.add if who.moves else self.take_heinzels.discard)(now.id)
        people = [*(each.id for each in who.people or []), *who.nameless]
        whole = who.people is not None and len(people) < MOST_PEOPLE
        self._there[now.id] = There(who.places, who.moves, frozenset(people), whole)
        self._facts(now.id, who.hz, who.facts)
        greeted = self._store.connection(now.id)
        if greeted is not None and who.notes is not None:
            self._announced[now.id] = who.notes
        self.skills_there[now.id] = who.skills
        self._hears_behind(now.id, who.behind)
        return greeted

    def told_behind(self, to: Connection) -> list[Behind]:
        """The Macs that get the skills of this one, beside the one that hears it."""
        if not self._store.shares_skills(to):
            return []
        found = dict[str, int]()
        for each in self._store.connections():
            if each.id != to.id and self._goes_both_ways(each):
                farther = {name: away + 1 for name, away in self.behind.get(each.id, {}).items()}
                for name, away in {**farther, each.name: 1}.items():
                    found[name] = min(away, found.get(name, away))
        found.pop(to.name, None)
        near = [Behind(name=name, away=away) for name, away in sorted(found.items()) if away <= FARTHEST]
        return near[:MOST_BEHIND]

    def _goes_both_ways(self, connection: Connection) -> bool:
        return self._store.shares_skills(connection) and self.skills_there.get(connection.id) is not None

    def _hears_behind(self, connection: str, told: Sequence[Behind]) -> None:
        """Keep who is behind that one, and let the person hear of each that is new."""
        self.behind[connection] = {each.name: each.away for each in told}
        now = self._store.connection(connection)
        if now is None or not self._goes_both_ways(now):
            self.behind.pop(connection, None)
        elif (new := self._store.new_macs(now.id, [now.name, *self.behind[connection]])) and self._news is not None:
            self._news(now, new)

    def _move(self, connection: Connection, *, hello: bool) -> None:
        """Go on with who moves. If something came of it, greet the other side again, so that it goes on, too.

        `hello`: this side may greet by itself.
        """
        if self._moves is None:
            return

        def ask(asked: MoveAsk) -> MoveWord:
            # Only the first question is held back: what began goes on until it lives in one place.
            if asked.step == "offer" and not self._store.allows(connection, "heinzels"):
                return MoveWord(word="never", why=f"It is switched off here that Heinzels move to {connection.name}")
            if asked.step == "offer" and connection.id not in self.take_heinzels:
                return MoveWord(word="never", why=f"{connection.name} takes no Heinzels now")
            return self._asking.ask(connection, "move", asked, MoveWord)

        if self._moves.visit(connection, ask):
            self._greet(connection)
        elif not hello:
            return
        self._offer_places(self._moves, connection)

    def _offer_places(self, moves: Moving, connection: Connection) -> None:
        """Offer the places of those who went there; what it says of itself right before counts."""
        if not moves.places_wait(connection.id):
            return
        with contextlib.suppress(NotThereError, HeinzelError):  # the rest of the visit finds out by itself
            if self._greet(connection) is not None:
                moves.offer_places(connection, self._there[connection.id], partial(self._hand, connection))

    def _hand(self, connection: Connection, asked: PlacesAsk) -> PlacesWord | None:
        """Give that workspace places; None when it refuses them for good.

        Raises:
            NotNowError: If it can't take them now.
        """
        try:
            return self._asking.ask(connection, PLACES, asked, PlacesWord)
        except SaidNoError as no:
            if no.status == HTTPStatus.SERVICE_UNAVAILABLE:
                raise NotNowError(str(no)) from no
            return None  # it lives there all the same, and its person hears which places are missing

    def moving(self, connection: str) -> bool:
        """Whether a Heinzel is on its way to there or from there: then hz looks after it every few seconds."""
        return self._moves is not None and self._moves.on_the_way(connection)

    def announce(self, connection: str, hello: Hello) -> None:
        """That workspace said by itself what its notes and skills are now."""
        if hello.notes is not None:
            self._announced[connection] = hello.notes
        self.skills_there[connection] = hello.skills
        self._hears_behind(connection, hello.behind)

    def changed(self, connection: Connection) -> bool:
        """Whether that workspace does not know yet what the notes and skills here are."""
        mine, skills = self._digest(connection), self._skills.digest(connection)
        return (mine is not None and mine != self._told.get(connection.id)) or (
            skills != self._told_skills.get(connection.id)
        )

    def _hand_over(self, connection: Connection) -> None:
        aside = self._store.aside(connection.id)
        for record in self._cargo.waiting(connection):
            if record.id in aside:
                continue
            taken = self._asking.ask(connection, "message", record, Taken)
            if taken.id != record.id:
                raise SaidNoError(HTTPStatus.BAD_GATEWAY, "Its answer is about something else")
            if taken.fate == "refused" and record.kind != "erased":  # that is asked until it is done
                self._store.set_aside(connection.id, record.id, self._clock())
            self._cargo.took(connection, record, taken)

    def _fetch(self, connection: Connection) -> None:
        """Make the copies here what the notes are there, if anything changed."""
        said = self._announced.get(connection.id)
        if said is None or said == connection.notes:
            return
        told = self._asking.ask(connection, "notes", Nothing(), NoteNames).notes
        there, copies, known = usable(told), self._copies(connection), self._store.copies(connection.id)
        if not connection.notes and not known:
            copies.begin()
        # First what is gone: a note with a new name in other letters is the same file on most Macs. What somebody else
        # put there goes, too: the folder is trusted because it holds what that workspace has, and nothing else.
        lies = copies.names() if copies.folder.is_dir() else dict[str, NoteName]()
        for path in (known.keys() | lies.keys()) - there.keys():
            copies.drop(path)
            self._store.uncopied(connection.id, path)
        here = copies.names() if copies.folder.is_dir() else dict[str, NoteName]()
        for path, note in there.items():
            if path not in known and path in here and here[path].sha256 == note.sha256:
                self._store.copied(connection.id, note)
        wanted = dict[str, list[NoteName]]()
        for path, note in there.items():
            if path not in here or here[path].sha256 != note.sha256:
                wanted.setdefault(note.sha256, []).append(note)
        if self._bring(connection, copies, wanted):
            self._store.change(connection.id, "joined", notes=digest(told))

    def _bring(self, connection: Connection, copies: Copies, wanted: dict[str, list[NoteName]]) -> bool:
        """Fetch these notes, by their hash; whether all of them are here now."""
        while wanted:
            asked = WantNotes(want=list(wanted)[:_AT_ONCE])
            came = self._asking.ask(connection, "note", asked, NoteTexts).notes
            known = [each for each in came if each.sha256 in wanted]
            for each in known:
                for note in wanted.pop(each.sha256, []):
                    copies.put(note, each.text)
                    self._store.copied(connection.id, note)
            if not known:
                return False  # they were changed there meanwhile: the next visit hears of it
        return True

    def _fetch_skills(self, connection: Connection) -> None:
        """Take what is new of the skills there, while both sides share them. It holds up nothing else.

        Raises:
            NotThereError: If that workspace went away meanwhile.
        """
        said = self.skills_there.get(connection.id)
        if said is None or self._skills.digest(connection) is None:
            self.skill_problems.pop(connection.id, None)
            return
        if said == self._took.get(connection.id):
            return
        try:
            told = self._asking.ask(connection, "skills", Nothing(), SkillStates).skills
            took = self._skills.take(connection, told, lambda line: self._skill(connection, line.name, line.stamp))
        except NotThereError:
            raise
        except HeinzelError as exc:
            self.skill_problems[connection.id] = f"Its skills can't be brought here now: {exc}"
            return
        self.skill_problems[connection.id] = took.problem
        if took.whole:
            self._took[connection.id] = said

    def _skill(self, connection: Connection, name: str, stamp: str) -> tuple[bytes | None, Facts]:
        """All parts of one skill, and what goes beside it.

        Raises:
            ChangedMeanwhileError: If it is not like that there any more; the next visit hears of it.
            NotThereError: If that workspace went away meanwhile.
        """
        text = ""
        while True:
            try:
                part = self._asking.ask(
                    connection, "skill", WantSkill(name=name, stamp=stamp, start=len(text)), SkillPart
                )
                facts = Facts.model_validate_json(part.facts)
            except (SaidNoError, ValidationError):
                raise ChangedMeanwhileError(name) from None
            if part.text is None:
                return None, facts
            text += part.text
            if not part.more:
                return text.encode(errors="replace"), facts
            if not part.text or len(text) > MOST:
                raise ChangedMeanwhileError(name)


class Rounds:
    """The visits in the background of the web server: it runs whenever somebody can reach this workspace at all."""

    def __init__(
        self, store: Store, visits: Visits, lapse: Callable[[], None], clock: Callable[[], float] = time.time
    ) -> None:
        """Nothing runs before `run`; `lapse`: forgets what was not pressed in time, with its key."""
        self._store, self._visits, self._lapse, self._clock = store, visits, lapse, clock
        self._wake, self._lock = threading.Event(), threading.Lock()
        self._heard = set[str]()
        self._last = dict[str, float]()
        self._looked = 0.0
        self._seen = self._nudged()

    @property
    def _file(self) -> Path:
        return self._store.folder / _NUDGE

    def _nudged(self) -> int | None:
        try:
            return self._file.lstat().st_mtime_ns
        except OSError:
            return None

    def _listen(self, ended: threading.Event) -> None:
        """Wake the visits as soon as another process of hz nudges; until `ended`."""
        told = self._nudged()
        while not ended.is_set():
            try:
                self._until_touched(told, ended)
            except OSError:  # the file is not there before the first nudge, or somebody removed it
                ended.wait(LOOKS)
            now = self._nudged()
            if now != told:
                told = now
                self._wake.set()

    def _until_touched(self, told: int | None, ended: threading.Event) -> None:
        """Return once the file has another time than `told`, or it is over; now and then also without a reason.

        Raises:
            OSError: If there is no such file.
        """
        if sys.platform == "darwin" and hasattr(select, "kqueue"):
            watched = os.open(self._file, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                with contextlib.closing(select.kqueue()) as queue:
                    kinds = select.KQ_NOTE_ATTRIB | select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME
                    event = select.kevent(watched, select.KQ_FILTER_VNODE, select.KQ_EV_ADD | select.KQ_EV_CLEAR, kinds)
                    queue.control([event], 0)
                    if self._nudged() == told:  # else it came before hz listened
                        queue.control(None, 1, LOOKS)
            finally:
                os.close(watched)
            return
        while not ended.wait(GLANCES) and self._file.lstat().st_mtime_ns == told:
            pass

    def nudge(self) -> None:
        """There is something to send, or something changed here: go now. Returns at once, in any process of hz."""
        if not self._store.begun:
            return
        with contextlib.suppress(OSError):
            opened = os.open(self._file, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            try:
                os.utime(opened)
            finally:
                os.close(opened)
        self._wake.set()

    def heard(self, connection: str, hello: Hello | None) -> None:
        """A workspace spoke by itself: hand over what waits for it, and fetch what is new there.

        `hello`: how it stands there, if it said so.
        """
        if hello is not None:
            self._visits.announce(connection, hello)
        with self._lock:
            self._heard.add(connection)
        self._wake.set()

    def stop(self) -> None:
        """Let `run` end soon."""
        self._wake.set()

    def run(self, stopped: Callable[[], bool]) -> None:
        """Visit until `stopped`."""
        ended = threading.Event()
        threading.Thread(target=self._listen, args=(ended,), name="between-nudge", daemon=True).start()
        try:
            while not stopped():
                pause = AT_REST
                try:
                    pause = LOOKS if self.once() else AT_REST
                except (HeinzelError, OSError) as exc:
                    log_event(_EVENTS, "between.failed", level=logging.WARNING, problem=type(exc).__name__)
                self._wake.wait(pause)
                self._wake.clear()
        finally:
            ended.set()

    def once(self) -> bool:
        """Do what is due now; whether anybody is connected."""
        self._lapse()
        nudged, self._seen = self._seen, self._nudged()
        with self._lock:
            heard, self._heard = self._heard, set[str]()
        # Read after that: who was heard just now stands in it as it is since then.
        connections = [each for each in self._store.connections() if each.state in {"asked", "joined"}]
        looks = self._clock() - self._looked >= NOTES
        self._looked = self._clock() if looks else self._looked
        for each in connections:
            now, last = self._clock(), self._last.get(each.id, 0.0)
            # At its start hz greets everybody: whoever tried in vain meanwhile hears that it is back.
            due = each.id not in self._last or (now - last >= EVERY if each.there else now >= each.next_try)
            # Somebody waits for an answer now: also one that was off a moment ago is asked at once.
            going = each.joined and each.there and self._visits.moving(each.id)
            if (
                nudged != self._seen
                or due
                or going
                or (looks and each.joined and each.there and self._visits.changed(each))
            ):
                self._one(each, hello=True)
            elif each.id in heard and each.joined:
                # Without the list of who lives there, the press there came just now: it is asked for once.
                self._one(each, hello=each.people_at is None)
        return bool(connections)

    def _one(self, connection: Connection, *, hello: bool) -> None:
        try:
            self._visits.visit(connection.id, hello=hello)
        except Exception as exc:  # noqa: BLE001 - whatever one of them says, the others are visited all the same
            # Something here, not there: a full disk, a damaged journal. The next visit tries again.
            log_event(_EVENTS, "between.visit.failed", level=logging.WARNING, problem=type(exc).__name__)
            self._store.later(connection.id, self._clock() + EVERY)
        if hello:
            self._last[connection.id] = self._clock()


__all__ = ["Asking", "Cargo", "Rounds", "SaidNoError", "Visits"]
