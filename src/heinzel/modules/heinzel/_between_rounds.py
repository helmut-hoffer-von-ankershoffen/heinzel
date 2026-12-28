"""How this workspace looks after the others: hand over what waits, hear who is there, fetch changed notes (ADR 0219).

One visit asks `who`, hands over, and fetches the notes when their hash is another one. A workspace that does not answer
is asked again after a growing pause, and at once when it is heard again. What was asked and not answered counts as not
done, so everything here can be done twice without harm.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._move_models",
]

import contextlib
import fcntl
import json
import logging
import os
import select
import sys
import threading
import time
from collections.abc import Callable, Generator, Sequence
from http import HTTPStatus
from pathlib import Path
from typing import Final, Protocol

from packaging.version import InvalidVersion, Version
from pydantic import ValidationError

from heinzel import HeinzelError, __version__
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.heinzel._between_call import Carrier, NotThereError
from heinzel.modules.heinzel._between_keys import Keys, Signer, answer_fits, sign_request
from heinzel.modules.heinzel._between_models import (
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
from heinzel.modules.heinzel._between_store import Connection, Store
from heinzel.modules.heinzel._move_between import Moving
from heinzel.modules.heinzel._move_models import MoveAsk, MoveWord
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
        theirs = ""
        with contextlib.suppress(ValueError, TypeError, AttributeError, RecursionError):
            said = json.loads(body).get("hz")
            theirs = said[:40] if isinstance(said, str) else ""  # a deep list takes seconds to write out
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


def _why(body: bytes) -> str:
    with contextlib.suppress(ValueError, KeyError, TypeError, RecursionError):
        said = json.loads(body)["error"]
        if isinstance(said, str):
            return said[:200]
    return "It said no"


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
        moves: Moving | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        """`notes`: all notes this side shares with a connection in one hash; `copies`: where that one's notes go.

        `moves`: goes on with the Heinzels that move there or come from there.
        """
        self._moves = moves
        self.take_heinzels = set[str]()
        """The workspaces that said a Heinzel can move there."""
        self._store, self._asking, self._cargo, self._clock = store, asking, cargo, clock
        self._digest, self._copies = notes, copies
        self._announced = dict[str, str]()
        """What each workspace said last that its notes are, in one hash."""
        self._told = dict[str, str | None]()
        """What this one said last that its own are."""
        self.problems = dict[str, str]()
        """What is wrong with a workspace that answers, for the person."""
        self._unknown = dict[str, float]()
        """Since when nothing but strangers answers where a workspace was."""

    @contextlib.contextmanager
    def _alone(self, connection: str) -> Generator[None]:
        """One visit to a workspace at a time, whichever process makes it.

        Yields:
            Nothing.
        """
        private_directory(self._store.folder)
        path = self._store.lock(connection)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def visit(self, connection: str, *, hello: bool = True) -> bool:
        """Do all there is to do with one workspace; whether it was there.

        `hello`: also say how this side stands and hear who is there. Without it this is the reaction to a hello from
        there, and must not be another one, or the two would greet each other for ever.
        """
        with self._alone(connection):
            now = self._store.connection(connection)
            if now is None or now.state not in {"asked", "joined"}:
                return False
            there = not hello  # then it spoke itself, just now
            try:
                if (greeted := self._greet(now) if hello else now) is None:
                    return True
                there = True
                self._unknown.pop(connection, None)
                self._hand_over(greeted)
                self._move(greeted)
                self._fetch(greeted)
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
        hello = Hello(state="joined" if now.joined else "asked", notes=mine, hz=__version__ if now.joined else "")
        who = self._asking.ask(now, "who", hello, Who)
        if who.state != "joined":
            return None
        if not now.joined:
            self._store.change(now.id, "asked", state="joined", until=None)
        self._store.people(now.id, who.people, self._clock(), who.nameless)
        (self.take_heinzels.add if who.moves else self.take_heinzels.discard)(now.id)
        greeted = self._store.connection(now.id)
        if greeted is not None and who.notes is not None:
            self._announced[now.id] = who.notes
        return greeted

    def _move(self, connection: Connection) -> None:
        """Go on with who moves. If something came of it, greet the other side again, so that it goes on, too."""
        if self._moves is None:
            return

        def ask(asked: MoveAsk) -> MoveWord:
            if asked.step == "offer" and connection.id not in self.take_heinzels:
                return MoveWord(word="never", why=f"Update hz on {connection.name}; no Heinzel can move there yet")
            return self._asking.ask(connection, "move", asked, MoveWord)

        if self._moves.visit(connection, ask):
            self._greet(connection)

    def moving(self, connection: str) -> bool:
        """Whether a Heinzel is on its way to there or from there: then hz looks after it every few seconds."""
        return self._moves is not None and self._moves.on_the_way(connection)

    def announce(self, connection: str, notes: str | None) -> None:
        """That workspace said by itself what its notes are now."""
        if notes is not None:
            self._announced[connection] = notes

    def changed(self, connection: Connection) -> bool:
        """Whether that workspace does not know yet what the notes here are."""
        mine = self._digest(connection)
        return mine is not None and mine != self._told.get(connection.id)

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

    def heard(self, connection: str, notes: str | None) -> None:
        """A workspace spoke by itself: hand over what waits for it, and fetch what is new there."""
        self._visits.announce(connection, notes)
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
