"""The commands of the Heinzels on this Mac: starting them, waiting, what runs, and ending them (ADR 0224).

Each command has a folder in hz's state folder. Its keeper (`_command_keeper`), a process of its own, starts it inside
its fence and writes down how it ended. So whoever asks later, in any process of hz, finds the same: what runs, what
it printed, how it ended. Who tells the Heinzel of an end takes the file `told` first, so nobody tells it twice.

What a command may use is decided here (`Commands.openings`), right before it starts:

- `Files` to change; the notes and its own earlier outputs to read; a folder its person gave, when the command begins
  in it. Never anything else, whoever asks.
- The network only when it is asked for, and then neither notes nor given folders: what it could send away is what
  lies in `Files`.
- What may hold a stranger's words is closed, unless it is asked for; then there is no network, and the turn counts as
  one that has read them.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._command_ending",
    "heinzel.modules.heinzel._command_mark",
    "heinzel.modules.heinzel._command_room",
    "heinzel.modules.heinzel._command_start",
    "heinzel.modules.heinzel._instruction_place",
    "heinzel.modules.heinzel._repository_copy",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._skill_closed",
]

import contextlib
import hashlib
import json
import os
import secrets
import select
import shutil
import sys
import time
from collections.abc import Callable, Collection, Generator, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final, NamedTuple

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _command_beside as beside
from heinzel.modules.heinzel import _command_fence as fence
from heinzel.modules.heinzel import _command_keeper as keeper
from heinzel.modules.heinzel import _command_kept as kept
from heinzel.modules.heinzel._command_beside import Mark, beside_all
from heinzel.modules.heinzel._command_ending import (
    BORN,
    FOLDER,
    KEEPER,
    STOPPING,
    alone,
    ask_to_end,
    cut_off,
    end,
    end_in,
    keeper_of,
)
from heinzel.modules.heinzel._command_mark import running
from heinzel.modules.heinzel._command_may import NeedsYesError, Turn, closed_notes, may_see, no_network, not_there
from heinzel.modules.heinzel._command_models import WAIT, Asked, Command, Ended
from heinzel.modules.heinzel._command_room import apart, meets, paths, room
from heinzel.modules.heinzel._command_start import keep, prove, service_of
from heinzel.modules.heinzel._given_folders import GivenTo, folders_of
from heinzel.modules.heinzel._instruction_place import Place
from heinzel.modules.heinzel._repository_copy import copies_of, copy_at
from heinzel.modules.heinzel._session_crud import is_retired
from heinzel.modules.heinzel._shared_space import FILES, NOTES, shared_folder
from heinzel.modules.heinzel._skill_closed import lay_for_a_command, skills_for_commands
from heinzel.modules.heinzel._space_record import GIVEN, NOBODY, RECORDS, STRANGER, Change, Runs, SpaceRecord, Whose
from heinzel.services.core._private_control import private_write
from heinzel.services.core._user_features import users_feature_enabled

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

FLAG: Final = "heinzel_hands"
NETWORK: Final = "heinzel_hands_network"
TOLD: Final = "told"
MORE: Final = 500
"""How many more programs than now may run while a command does."""
PRINTED: Final = 200 * 1024 * 1024
"""The most bytes one command prints."""
MEMORY: Final = min(8 << 30, os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 2)
"""The most bytes of memory one command holds with all it started; the keeper looks once a second."""
KEPT: Final = 7 * 86_400.0
"""Seconds the output of a command stays."""
_ALPHABET: Final = "0123456789abcdefghjkmnpqrstvwxyz"
_PROGRAMS: Final = ("bash", "rg", "git", "python3", "node")


class Reach(NamedTuple):
    """What one command may use, and what that makes of what it prints and writes."""

    openings: fence.Openings
    outside: int
    read: bool


@dataclass(slots=True)
class Running:
    """A command that has been started, or why it was not."""

    asked: Asked
    about: Command | None = None
    problem: str = ""
    asks: bool = False
    """Whether it was not started because its person has to say yes first."""
    pipe: int = -1
    ended: Ended | None = None
    changes: list[Change] = field(default_factory=list[Change])
    hidden: int = 0
    """How many places stayed closed to it because they may hold a stranger's words."""


@dataclass(frozen=True, slots=True)
class Known:
    """One command as it stands now."""

    about: Command
    ended: Ended | None
    later: bool
    """Whether it runs in the background."""

    def is_old(self) -> bool:
        """Whether it ended more than a week ago; its output is packed then, and no list names it."""
        return self.ended is not None and datetime.now(UTC).timestamp() - self.ended.at > KEPT


class Commands:
    """The commands of one Heinzel; the limits count those of all."""

    def __init__(self, kernel: "Kernel", crud: "SessionCrud", session: str) -> None:
        """`crud`: opened by the person whose Heinzel it is."""
        self._kernel, self._crud, self._session = kernel, crud, session
        self._state = kernel.settings.state_dir.resolve()
        self._root = self._state / FOLDER
        self._mine = self._root / session

    # What there is ----------------------------------------------------------------------------------------------------

    @staticmethod
    def able(kernel: "Kernel | None", crud: "SessionCrud") -> bool:
        """Whether Heinzels run commands here: they are switched on, this Mac has a fence, and it is its owner's hz."""
        return kernel is not None and users_feature_enabled(FLAG) and Commands.possible(kernel, crud)

    @staticmethod
    def possible(kernel: "Kernel", crud: "SessionCrud") -> bool:
        """Whether they could once they are switched on."""
        return not fence.missing() and Commands.its_owners(kernel, crud)

    @staticmethod
    def its_owners(kernel: "Kernel | None", crud: "SessionCrud") -> bool:
        """Whether it is a Heinzel of the owner of this hz; files are made and brought back without commands too."""
        if kernel is None or not kernel.provides(CurrentUser):
            return False
        try:
            return crud.repository.principal_id == kernel.resolve(CurrentUser).owner().id
        except HeinzelError:
            return False  # nobody is signed in here

    @staticmethod
    def online() -> bool:
        """Whether a command may ask for the network at all."""
        return users_feature_enabled(NETWORK)

    @staticmethod
    def programs() -> dict[str, Path]:
        """What is here of the programs a Heinzel is told about."""
        path = ":".join([*fence.FOLDERS, os.environ.get("PATH", "")])
        found = {name: shutil.which(name, path=path) for name in _PROGRAMS}
        real = {name: Path(place) for name, place in found.items() if place}
        if not any(each.exists() for each in fence.toolchains() if "Developer" in str(each)):
            # Without Apple's tools these two only ask to install them.
            real = {
                name: at for name, at in real.items() if name not in {"git", "python3"} or at.parent != Path("/usr/bin")
            }
        return real

    def files(self) -> Path:
        """The shared folder where commands begin."""
        place = shared_folder(self._kernel.settings) / FILES
        place.mkdir(mode=0o700, parents=True, exist_ok=True)
        return place.resolve()

    def record(self, folder: Path | None = None, *, copies: bool = True) -> SpaceRecord:
        """What hz knows of the files in `Files`, or in a folder a person gave; `copies`: not where it only reads."""
        place = folder or self.files()
        return SpaceRecord(place, self._kept_of(folder), lambda: self._write_in(place), copies=copies)

    def _kept_of(self, folder: Path | None) -> Path:
        name = "files" if folder is None else hashlib.sha256(os.fsencode(folder)).hexdigest()[:24]
        return self._state / RECORDS / name

    def _known_around(self, file: Path) -> list[Path]:
        return [above for above in file.parents if (self._kept_of(above) / "space.sqlite").is_file()]

    def keeps_a_record(self, file: Path) -> bool:
        """Whether hz notes who changes what in a folder around this file, for a Heinzel worked there."""
        return any(self.record(above).looked() for above in self._known_around(file))

    def changed_last(self, file: Path) -> Change | None:
        """The change by a Heinzel that made this file what it is now, whichever folder around it was given for that."""
        found = (self.record(above).last(str(file.relative_to(above))) for above in self._known_around(file))
        return next((each for each in found if each is not None), None)

    def _write_in(self, folder: Path) -> list[Runs]:
        """The commands of all Heinzels that may have written in there since hz looked last."""
        return [
            Runs(_whose(about), self._heard_beside(about, folder), about.started.timestamp())
            for about in beside.unnoted(self._root)
            if about.lost or meets(folder, [self.files(), *paths(about.given)])
        ]

    def _reaches(self, about: Command, folder: Path) -> bool:
        """Whether it may read what comes into there."""
        return about.lost or meets(folder, [self.files(), *paths(about.given, about.looks)])

    def _heard_beside(self, about: Command, folder: Path) -> int:
        """Its mark with what has come by now to where else it reads: what it wrote into this folder may repeat that."""
        if about.outside == STRANGER or self._met_a_note(about):
            return STRANGER
        since = about.started.timestamp()
        places = (record for record in self._all_records(about) if record.folder != folder)
        return max([about.outside, *(record.comes(since) for record in places)])

    def _met_a_note(self, about: Command) -> bool:
        """Whether a note that is closed now was not when it began."""
        notes = shared_folder(self._kernel.settings) / NOTES
        if not notes.is_dir():
            return False
        return beside.came_since(self._root / about.session / about.id, closed_notes(self._kernel, notes.resolve()))

    def _records(self, about: Command) -> list[SpaceRecord]:
        """Those of every folder this command may change."""
        return [self.record(), *map(self.record, self._gave(about, change=True) or paths(about.given))]

    def _all_records(self, about: Command) -> list[SpaceRecord]:
        """Also those of what it may only read."""
        only_read = self._gave(about, change=False) or paths(about.looks)
        return [*self._records(about), *map(self._only_read, only_read)]

    def _only_read(self, folder: Path) -> SpaceRecord:
        """That of a folder one only reads. No copies, but while another one runs that may change what is in there."""
        changed = (path for each in beside.unnoted(self._root) for path in paths(each.given))
        return self.record(folder, copies=meets(folder, changed))

    def _gave(self, about: Command, *, change: bool) -> list[Path]:
        """For one of which hz can't read where it began: all folders its Heinzel has now."""
        if about.lost:
            with contextlib.suppress(HeinzelError, OSError):
                return [each.path for each in folders_of(self._crud, about.session) if each.change is change]
        return []

    # Starting ---------------------------------------------------------------------------------------------------------

    def start(self, commands: Sequence[Asked], turn: Turn) -> list[Running]:
        """Start all of them side by side; one that can't start says why, and the others go on.

        Raises:
            HeinzelError: If this Heinzel was retired or its chat deleted, or no fence holds here.
        """
        prove(self._root, [self._state, self._kernel.settings.data_dir.resolve()])
        self._mine.mkdir(mode=0o700, parents=True, exist_ok=True)
        with alone(self._root):  # `forget` holds it too, so nothing starts in a chat that is being deleted
            self._still_there()
            self.settle()
            going = self._going()
            self._look(self.record(), going)
            started, now = list[Running](), list(going)
            for asked in commands:
                one = Running(asked)
                try:
                    if asked.background:
                        room(going, started, self._session)
                    self._begin(one, turn, now)
                except HeinzelError as exc:
                    one.problem, one.asks = str(exc), isinstance(exc, NeedsYesError)
                except OSError as exc:
                    one.problem = f"It could not start: {exc.strerror}"
                started.append(one)
        return started

    def _still_there(self) -> None:
        """Start nothing for a Heinzel that is gone.

        Raises:
            HeinzelError: If it is.
        """
        try:
            gone = is_retired(self._crud.repository.control_read(self._session).events)
        except (HeinzelError, OSError):
            gone = True
        if gone:
            with contextlib.suppress(OSError):
                self._mine.rmdir()  # only when it is empty, as after `forget`
            msg = "This Heinzel was retired or its chat deleted, so it runs no commands"
            raise HeinzelError(msg)

    def _going(self) -> list[Known]:
        """Those of all Heinzels that run now; what the others changed is noted before anything else begins."""
        every = self.everybodys()
        for each in every:
            if each.ended is not None and not beside.is_noted(self._root / each.about.session / each.about.id):
                self._note(each.about)
        return [each for each in every if each.ended is None]

    def _meet(self, going: list[Known], mark: Mark) -> None:
        """Tell those that run what runs or is written beside them from now on."""
        going[:] = [Known(beside.raised(self._root, each.about, mark), None, each.later) for each in going]

    def _begin(self, one: Running, turn: Turn, going: list[Known]) -> None:
        asked = one.asked
        at, given, called = self._place(asked.folder)
        if given is not None:
            self._look(self.record(given.path) if given.change else self._only_read(given.path), going)
        openings, outside, read = self.reach(one, turn, given)
        skills = skills_for_commands(self._kernel, self._session, outside, network=asked.network)
        outside = STRANGER if turn.agreed else outside
        mark = Mark(outside, read, private=not asked.network and (outside > 0 or read))
        apart(going, network=asked.network, private=mark.private)
        mark = beside_all(mark, (each.about for each in going))
        name = "c-" + "".join(secrets.choice(_ALPHABET) for _ in range(10))
        folder, out = self._mine / name, self._outputs(mark.outside) / f"{name}.txt"
        home = folder / "home"
        folder.mkdir(mode=0o700)
        (home / "bin").mkdir(mode=0o700, parents=True)
        notes = shared_folder(self._kernel.settings) / NOTES
        env = fence.environment(home, openings, notes.resolve())
        try:
            lay_for_a_command(Path(env["SKILLS"]), skills)
        except (HeinzelError, OSError):
            shutil.rmtree(folder, ignore_errors=True)
            raise
        openings = self._with_programs(openings, home)
        about = Command(
            id=name,
            session=self._session,
            name=asked.name,
            command=asked.command,
            folder=called,
            started=datetime.now(UTC),
            minutes=asked.minutes,
            network=asked.network,
            outside=mark.outside,
            read=mark.read,
            private=mark.private,
            given=str(given.path) if given is not None and given.change else "",
            looks=str(given.path) if given is not None and not given.change else "",
            turn=turn.id,
        )
        beside.keep_closed(folder, closed_notes(self._kernel, notes.resolve()) if notes.is_dir() else ())
        self._meet(going, mark)
        beside.write_down(folder, about)
        if asked.background:
            (folder / keeper.LATER).touch(mode=0o600)
        start = {
            "id": name,
            "argv": fence.around(name, openings, ["/bin/bash", "-c", asked.command]),
            "env": env,
            "cwd": str(at),
            "home": str(home),
            "seconds": asked.minutes * 60,
            "most": PRINTED,
            "memory": MEMORY,
            "later": asked.background,
            "service": service_of(self._crud),
            "processes": running() + MORE,
            "after": [sys.executable, "-P", "-m", "heinzel.modules.heinzel._command_ended", self._session, name],
        }
        private_write(folder / keeper.START, json.dumps(start))
        one.pipe = keep(folder, out)
        one.about = about
        going.append(Known(about, None, asked.background))

    def reach(self, one: Running, turn: Turn, given: GivenTo | None) -> Reach:
        """What this command may use, by where it begins; `_in_a_copy` and `_in_the_space` say what they refuse."""
        begins = self._in_a_copy if given is not None and given.code else self._in_the_space
        return begins(one, turn, given)

    def _in_the_space(self, one: Running, turn: Turn, given: GivenTo | None) -> Reach:
        """What a command may use that begins in the shared files, or in a folder its person gave.

        Raises:
            HeinzelError: If it asks for what no command may.
            NeedsYesError: If it asks for more than this turn may.
        """
        asked, files = one.asked, self.files()
        home = self._mine  # its own is set with the programs
        level = STRANGER if asked.marked else max(turn.sees, GIVEN if given is not None else 0)
        outside = max(level, turn.heard)
        if asked.network:
            return self._online(one, turn, given)
        may_see(asked, turn)
        if given is not None and not turn.uses_what_was_given:
            raise NeedsYesError(not_there(turn))
        read = given is not None or asked.marked or turn.read
        read = read or (outside > 0 and any(each.about.read for each in self._in(self._mine)))  # what they printed
        closed, look = list[Path](), [self._outputs(each) for each in range(outside + 1)]
        notes = shared_folder(self._kernel.settings) / NOTES
        if notes.is_dir():
            look.append(notes.resolve())
            if not asked.marked:
                apart = closed_notes(self._kernel, notes.resolve())
                one.hidden += sum(each.suffix == ".md" for each in apart)
                closed.extend(apart)
        if level < STRANGER:
            clean = {each.about.id for each in self._in(self._mine) if not each.about.read}
            own = self.record().made_by(self._session, clean, turn.heard)
            closed += self._marked_files(one, level, own)
            if given is not None:  # as `file_read` would hear a stranger in such a file
                closed += self._marked_files(one, level, of=given)
        change = [files]
        if given is not None:
            (change if given.change else look).append(given.path)
        gave = (given.path,) if given is not None else ()
        openings = fence.Openings(home, tuple(change), tuple(look), given=gave, closed=tuple(closed))
        return Reach(openings, outside, read)

    def _online(self, one: Running, turn: Turn, given: GivenTo | None) -> Reach:
        """The same with the network.

        Raises:
            HeinzelError: If it asks for more beside the network, or there is none here.
            NeedsYesError: If this turn may not have the network.
        """
        asked = one.asked
        if not self.online():
            msg = "Commands have no network here. Use hz's own tools for the web if you have them"
            raise HeinzelError(msg)
        if given is not None or asked.marked:
            msg = (
                "With `network` a command sees `Files` alone, not what may hold a stranger's words: no notes, no "
                "folder your person gave you, and not `marked`. Do it in two steps"
            )
            raise HeinzelError(msg)
        if not turn.free:
            raise NeedsYesError(no_network(turn))
        closed = self._marked_files(one, 0)
        openings = fence.Openings(self._mine, (self.files(),), (self._outputs(0),), closed=closed, network=True)
        return Reach(openings, STRANGER, read=False)

    def _marked_files(
        self, one: Running, above: int, but: Collection[str] = (), of: GivenTo | None = None
    ) -> tuple[Path, ...]:
        """The files that may hold words of others than this command may see, except `but`.

        Raises:
            HeinzelError: If there are too many to close each.
        """
        closed = self.record(of.path if of is not None else None).closed(above, but)
        if closed is None:
            where = "this folder" if of is not None else "`Files`"
            msg = (
                f"Too many files in {where} may hold a stranger's words for keeping them apart. Say `marked: true`, "
                "without `network`, or ask your person to tidy up"
            )
            raise HeinzelError(msg)
        one.hidden += len(closed)
        return closed

    def begins_at(self, folder: str) -> Place | None:
        """The place in a folder of its person where such a command begins; None if it begins elsewhere.

        Raises:
            HeinzelError: If it may not begin there.
        """
        at, given, _ = self._place(folder)
        if given is None:
            return None
        return self._of_the_person(at, given.path) if given.code else Place(at)

    def _of_the_person(self, at: Path, copy: Path) -> Place | None:
        """The same place in the folder a copy of code was made from."""
        copies = copies_of(self._kernel.settings, self._crud, self._session)
        made = next((each for each in copies if each.place == copy), None)
        return Place(Path(made.folder, at.relative_to(copy)), at) if made is not None else None

    def _place(self, folder: str) -> tuple[Path, GivenTo | None, str]:
        """Where a command begins, the folder of its person that is in, and what to call it.

        Raises:
            HeinzelError: If it may not begin there.
        """
        files = self.files()
        if not folder or folder == FILES:
            return files, None, FILES
        named = Path(folder.removeprefix(f"{FILES}/"))
        at = Path(os.path.realpath(named if named.is_absolute() else files / named))
        if at.is_relative_to(files) and at.is_dir():
            return at, None, f"{FILES}/{at.relative_to(files)}".removesuffix("/.")
        notes = (shared_folder(self._kernel.settings) / NOTES).resolve()
        if at.is_relative_to(notes) and at.is_dir():
            return at, None, NOTES
        if at.is_dir() and (copy := copy_at(self._kernel.settings, self._crud, self._session, at)) is not None:
            return at, copy, copy.name
        given = [
            each for each in folders_of(self._crud, self._session) if not each.why and at.is_relative_to(each.path)
        ]
        if not at.is_dir() or not given:
            msg = (
                f"There is no folder “{folder}” you may use. A command begins in `Files`, in a folder in it that is "
                "there, or in a folder your person gave you with the + in this chat"
            )
            raise HeinzelError(msg)
        innermost = max(given, key=lambda each: len(each.path.parts))
        if any(part.startswith(".") for part in at.parts):
            msg = "hz opens no hidden folder to a command: keys and passwords are often there"
            raise HeinzelError(msg)
        return at, innermost, innermost.name

    def _in_a_copy(self, one: Running, turn: Turn, copy: GivenTo | None) -> Reach:
        """What a command may use that begins in the Heinzel's own copy of a code folder: that copy and nothing else.

        A stranger's words are no obstacle, for nothing of its person's can be changed from there and nothing gets out.
        They stay marked: as soon as one file in the copy may hold some, whatever is printed there may.

        Raises:
            HeinzelError: If it asks for the network.
            NeedsYesError: If nobody watches this turn.
        """
        if one.asked.network or copy is None:
            msg = "In a copy of code a command has no network. Fetch what you need into `Files` with one that has it"
            raise HeinzelError(msg)
        if turn.watched is not True:
            raise NeedsYesError(not_there(turn))
        strange = one.asked.marked or self.record(copy.path).closed(GIVEN) != ()
        outside = STRANGER if strange else max(turn.heard, GIVEN)
        printed = tuple(self._outputs(each) for each in range(outside + 1))
        return Reach(fence.Openings(self._mine, (copy.path,), printed, code=(copy.path,)), outside, read=True)

    def _with_programs(self, openings: fence.Openings, home: Path) -> fence.Openings:
        """The same with the private folder of the command, and with programs that lie outside of every open folder."""
        tools, apart = [*fence.toolchains(), *map(Path, ("/usr/bin", "/bin"))], list[Path]()
        for name, place in self.programs().items():
            real = place.resolve()
            if name == "rg" and not any(real.is_relative_to(each) for each in tools):
                (home / "bin" / name).symlink_to(real)
                apart.append(real)
        return fence.Openings(
            home,
            change=openings.change,
            look=openings.look,
            given=openings.given,
            closed=openings.closed,
            programs=tuple(apart),
            code=openings.code,
            network=openings.network,
        )

    def _outputs(self, outside: int) -> Path:
        place = self._mine / f"printed-{outside}"
        place.mkdir(mode=0o700, parents=True, exist_ok=True)
        return place

    # Waiting ----------------------------------------------------------------------------------------------------------

    def wait(self, started: Iterable[Running], stops: Callable[[], bool], seconds: float = WAIT) -> bool:
        """Wait for those in the foreground; whether the person stopped them. One that takes longer goes on alone."""
        waiting = {each.pipe: each for each in started if each.pipe >= 0 and not each.asked.background}
        until, stopped = time.monotonic() + seconds, False
        while waiting and time.monotonic() < until:
            ready = select.select(list(waiting), [], [], 0.2)[0]
            for pipe in ready:
                self._finished(waiting.pop(pipe))
            if not stopped and waiting and stops():
                stopped, until = True, time.monotonic() + STOPPING
                for each in waiting.values():
                    if each.about is not None:
                        ask_to_end(self._mine / each.about.id)
        going = [each for each in self.everybodys() if each.ended is None and each.later]
        for each in waiting.values():
            if stopped and each.about is not None:
                self.stop(each.about.id)
                self._finished(each)
            else:
                self._goes_on(each, going)
        for each in started:
            if each.pipe >= 0:
                os.close(each.pipe)
                each.pipe = -1
        return stopped

    def _goes_on(self, one: Running, going: list[Known]) -> None:
        """Let it run in the background, if there is room; its end then wakes the Heinzel."""
        about = one.about
        if about is None:
            return
        try:
            room(going, [], self._session)
        except HeinzelError as exc:
            self.stop(about.id)
            self._finished(one)
            one.problem = f"It took longer than {WAIT / 60:.0f} minutes and could not go on in the background: {exc}"
            return
        (self._mine / about.id / keeper.LATER).touch(mode=0o600)
        if self._ended(about.id) is not None and self.tell(about.id):
            self._finished(one)  # it ended at this very moment, and its keeper has not told of it
            return
        going.append(Known(about, None, later=True))

    def _finished(self, one: Running) -> None:
        if one.about is not None:
            one.ended = self._ended(one.about.id)
            self.tell(one.about.id)
            one.changes = self.note(one.about)
            one.about = beside.newest(self._root, one.about)

    def heard[T](self, known: Known, reads: Callable[[Path], T]) -> tuple[Known, Path, T]:
        """What `reads` makes of what a command printed, where that is, and the command with the mark that has by then.

        The mark is asked for after the reading, for the command may print something marked in between.
        """
        while True:
            place = self.printed(known.about)
            said, now = reads(place), self._marked_now(known)
            if self.printed(now.about) == place:
                return now, place, said
            known = now  # it lies somewhere else now, so read it there

    def _marked_now(self, known: Known) -> Known:
        if known.is_old():
            return known
        with alone(self._root):
            if known.ended is not None:
                self._note(known.about)
            else:
                going = [each for each in self.everybodys() if each.ended is None]
                for record in self._all_records(known.about):
                    self._look(record, going)
                self._since(known.about)
        return Known(beside.newest(self._root, known.about), known.ended, known.later)

    def _since(self, about: Command) -> None:
        """Raise its mark if something marked has come into its folders since it began."""
        came = max(record.worst_since(about.started.timestamp()) for record in self._all_records(about))
        mark = Mark(came, read=came > 0, private=came > 0)
        if about.outside < STRANGER and self._met_a_note(about):
            mark = Mark(STRANGER, read=True, private=True)
        beside.raised(self._root, about, mark)

    def note(self, about: Command) -> list[Change]:
        """Note what is different in the folders of this command, which has ended; the same whoever asks and when."""
        self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with alone(self._root):
            found = self._note(about)
        self._beside_the_answer(about, found)  # outside the lock: it writes into the chat
        return [change for _, change in found]

    def _beside_the_answer(self, about: Command, found: Sequence[tuple[SpaceRecord, Change]]) -> None:
        """Keep the files of a turn for its person; that they can't be kept never costs the Heinzel its command."""
        from heinzel.modules.heinzel._made_files import MadeThings  # noqa: PLC0415 - it needs the commands itself

        if not about.turn or not found:
            return
        shared = self.files()
        with contextlib.suppress(HeinzelError, OSError):
            MadeThings(self._crud, about.session).made(
                about.turn,
                about.id,
                [(at.folder, "" if at.folder == shared else str(at.folder), change) for at, change in found],
            )

    def _note(self, about: Command) -> list[tuple[SpaceRecord, Change]]:
        """Each change with the list it stands in."""
        place, records = self._root / about.session / about.id, self._records(about)
        if (done := beside.noted(place)) is not None:
            known = [(at, each) for at, record in enumerate(records) for each in record.changes(500)]
            return [(records[at], each) for at, each in known if (at, each.number) in done]
        about = beside.newest(self._root, about)
        there = place.is_dir()  # else its chat was deleted meanwhile, and no list names it again
        mine = _whose(about) if there else Whose(*NOBODY)
        found = [record.look([mine], outside=about.outside).changes for record in records]
        if there:
            for record in self._all_records(about)[len(records) :]:
                record.look()  # it changed nothing there, but may have read what came
            self._since(about)
            beside.note_down(place, found)
        return [(records[at], change) for at, changes in enumerate(found) for change in changes]

    @contextlib.contextmanager
    def safely(self, *, outside: int = 0, read: bool = False) -> Generator[list[Known]]:
        """Around one write into the shared files that is no command's, when its own looks note it.

        `outside`: whose words may be in it (`GIVEN`, `STRANGER`). `read`: whether something private may be in it. No
        command starts meanwhile, and those that run count as having read it.

        Yields:
            Those that run.

        Raises:
            HeinzelError: If a command with the network runs, which could send away something private that comes now.
        """
        self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
        private = outside > 0 or read
        with alone(self._root):
            going = self._going()
            apart(going, network=False, private=private)
            self._meet(going, Mark(outside, read, private))
            yield going

    @contextlib.contextmanager
    def writing(
        self, name: str, folder: Path | None = None, *, outside: int = 0, read: bool = False
    ) -> Generator[None]:
        """Around what a tool of hz itself writes into the shared files: noted and restored as a command's changes are.

        `name`: what it does, as the person reads it. The rest and what it refuses: `safely`.

        Yields:
            Nothing.
        """
        with self.safely(outside=outside, read=read) as going:
            record = self.record(folder)
            self._look(record, going)
            try:
                yield
            finally:
                record.look([Whose(self._session, "", name)], outside=outside)

    def restore(self, number: int, folder: Path | None = None) -> Change:
        """Bring back what a file was before this change, for its person or a tool of hz.

        Raises:
            HeinzelError: If that is not kept, or may be private while a command with the network runs.
        """
        record = self.record(folder)
        level = record.mark_before(number)
        with self.safely(outside=level, read=level > 0):
            return record.restore(number)

    def _look(self, record: SpaceRecord, going: list[Known]) -> None:
        """Note what is different by now, and tell those that run of what marked has come in since they began."""
        record.look()
        for at, each in enumerate(going):
            came = record.worst_since(each.about.started.timestamp()) if self._reaches(each.about, record.folder) else 0
            if came:
                about = beside.raised(self._root, each.about, Mark(came, read=True, private=True))
                going[at] = Known(about, None, each.later)

    # What runs, and what it printed -----------------------------------------------------------------------------------

    def all(self) -> list[Known]:
        """The commands of this Heinzel in the last week, the newest first."""
        return [each for each in self._in(self._mine) if not each.is_old()]

    def everybodys(self) -> list[Known]:
        """Those of all Heinzels on this Mac."""
        with contextlib.suppress(FileNotFoundError):
            return [known for folder in self._root.iterdir() if folder.is_dir() for known in self._in(folder)]
        return []

    @staticmethod
    def _in(folder: Path) -> list[Known]:
        found = list[Known]()
        for place in folder.glob("c-*"):
            if (about := beside.about_in(place)) is not None:
                found.append(Known(about, end_in(place), later=(place / keeper.LATER).exists()))
        return sorted(found, key=lambda each: each.about.started, reverse=True)

    def get(self, command: str) -> Known:
        """One of them.

        Raises:
            HeinzelError: If this Heinzel has no such command.
        """
        for each in self.all():
            if each.about.id == command:
                return each
        if (old := kept.old(self._mine, command)) is not None:
            return Known(old.about, old.ended, later=False)
        msg = f"You have no command {command}; `processes` without an id lists yours"
        raise HeinzelError(msg)

    def old(self) -> list[Known]:
        """Those of this Heinzel that ended long ago, from the first day on; `all` has the newer ones."""
        return [Known(each.about, each.ended, later=False) for each in kept.every(self._mine)]

    def printed(self, about: Command) -> Path:
        """The file with all it printed so far."""
        return kept.printed_in(self._mine, about)

    def _ended(self, command: str) -> Ended | None:
        return end_in(self._mine / command)

    def tell(self, command: str) -> bool:
        """Take it over to tell the Heinzel how this command ended; False when somebody else has."""
        try:
            os.close(os.open(self._mine / command / TOLD, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
        except FileExistsError:
            return False
        except OSError:
            return True
        return True

    # Ending -----------------------------------------------------------------------------------------------------------

    def stop(self, command: str, why: str = "stopped") -> Ended:
        """End a command with everything it started; how it ended. One that has ended stays as it is."""
        if (old := kept.old(self._mine, command)) is not None:
            return old.ended
        return end(self._mine / command, why)

    def end_all(self, why: str) -> list[Command]:
        """End all of this Heinzel's commands, because it is `retired` or `moved`; those that ran."""
        going = [each.about for each in self.all() if each.ended is None]
        for each in going:
            self.stop(each.id, why)
        return going

    def settle(self) -> list[Command]:
        """End what must not run any more; those that were cut off with their keeper.

        That is what a keeper left that is gone, whatever a Heinzel runs that was retired, and all once commands are
        switched off.
        """
        cut, off = list[Command](), not users_feature_enabled(FLAG)
        for each in self.everybodys():
            if each.ended is None and (off or self._is_retired(each.about.session)):
                its = Commands(self._kernel, self._crud, each.about.session)
                its.stop(each.about.id, "off" if off else "retired")
                continue
            place = self._root / each.about.session / each.about.id
            age = (datetime.now(UTC) - each.about.started).total_seconds()
            if each.ended is None and not keeper_of(place) and (age > BORN or (place / KEEPER).exists()):
                cut_off(place, "restarted")
                cut.append(each.about)
        return cut

    def pack(self) -> int:
        """Pack what ended more than a week ago; how many there were. It takes a while: only the service does it."""
        old = [each for each in self.everybodys() if each.is_old()]
        for each in old:
            if each.ended is not None:
                self.note(each.about)
                kept.pack(self._root / each.about.session, each.about, each.ended)
        return len(old)

    def _is_retired(self, session: str) -> bool:
        try:
            return is_retired(self._crud.repository.control_read(session).events)
        except (HeinzelError, OSError):
            return False


def _whose(about: Command) -> Whose:
    return Whose(about.session, about.id, about.name)


__all__ = ["FLAG", "Commands", "Known", "NeedsYesError", "Reach", "Running", "Turn"]
