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
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final, NamedTuple

from pydantic import ValidationError

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _command_fence as fence
from heinzel.modules.heinzel import _command_keeper as keeper
from heinzel.modules.heinzel import _command_kept as kept
from heinzel.modules.heinzel._command_ending import (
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
from heinzel.modules.heinzel._command_models import OF_ALL, OF_ONE, WAIT, Asked, Command, Ended
from heinzel.modules.heinzel._given_folders import GivenTo, folders_of
from heinzel.modules.heinzel._repository_copy import copy_at
from heinzel.modules.heinzel._session_crud import is_retired
from heinzel.modules.heinzel._shared_space import FILES, NOTES, shared_folder
from heinzel.modules.heinzel._skill_closed import skills_for_commands, skills_place
from heinzel.modules.heinzel._space_record import GIVEN, RECORDS, STRANGER, Change, SpaceRecord, Whose
from heinzel.services.core._left_programs import born
from heinzel.services.core._private_control import private_read, private_write
from heinzel.services.core._user_features import users_feature_enabled

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

FLAG: Final = "heinzel_hands"
NETWORK: Final = "heinzel_hands_network"
ABOUT: Final = "about.json"
TOLD: Final = "told"
MORE: Final = 500
"""How many more programs than now may run while a command does."""
PRINTED: Final = 200 * 1024 * 1024
"""The most bytes one command prints."""
MEMORY: Final = min(8 << 30, os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 2)
"""The most bytes of memory one command holds with all it started; the keeper looks once a second."""
KEPT: Final = 7 * 86_400.0
"""Seconds the output of a command stays."""
_BORN: Final = 10.0
"""Seconds after which a command without a keeper never had one."""
_ALPHABET: Final = "0123456789abcdefghjkmnpqrstvwxyz"
_PROGRAMS: Final = ("bash", "rg", "git", "python3", "node")
_FOLDERS: Final = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin")
_proven: set[tuple[Path, int]] = set()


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
        """Whether Heinzels run commands here: the flag is on, this Mac has a fence, and it is its owner's hz."""
        return not fence.missing() and users_feature_enabled(FLAG) and Commands.its_owners(kernel, crud)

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
        path = ":".join([*_FOLDERS, os.environ.get("PATH", "")])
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

    def record(self, folder: Path | None = None) -> SpaceRecord:
        """What hz knows of the files in `Files`, or in a folder a person gave."""
        name = "files" if folder is None else hashlib.sha256(os.fsencode(folder)).hexdigest()[:24]
        return SpaceRecord(folder or self.files(), self._state / RECORDS / name)

    def _records(self, about: Command) -> list[SpaceRecord]:
        """Those of every folder this command may change."""
        return [self.record(), *([self.record(Path(about.given))] if about.given else [])]

    # Starting ---------------------------------------------------------------------------------------------------------

    def start(self, commands: Sequence[Asked], turn: Turn) -> list[Running]:
        """Start all of them side by side; one that can't start says why, and the others go on.

        Raises:
            HeinzelError: If this Heinzel was retired or its chat deleted, or no fence holds here.
        """
        self._prove()
        self._mine.mkdir(mode=0o700, parents=True, exist_ok=True)
        with alone(self._root):  # `forget` holds it too, so nothing starts in a chat that is being deleted
            self._still_there()
            self.settle()
            going = [each for each in self.everybodys() if each.ended is None]
            self._look(self.record(), going)
            started = list[Running]()
            for asked in commands:
                one = Running(asked)
                try:
                    if asked.background:
                        _room(going, started, self._session)
                    self._begin(
                        one, turn, [*going, *(Known(each.about, None, later=True) for each in started if each.about)]
                    )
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

    def _begin(self, one: Running, turn: Turn, going: Iterable[Known]) -> None:
        asked = one.asked
        at, given, called = self._place(asked.folder)
        openings, outside, read = self.reach(one, turn, given)
        outside = STRANGER if turn.agreed else outside
        self._apart(going, network=asked.network, private=outside > 0 or read)
        name = "c-" + "".join(secrets.choice(_ALPHABET) for _ in range(10))
        folder, out = self._mine / name, self._outputs(outside) / f"{name}.txt"
        home = folder / "home"
        (home / "bin").mkdir(mode=0o700, parents=True)
        env = self._environment(home, openings)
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
            outside=outside,
            read=read,
            given=str(given.path) if given is not None and given.path in openings.change else "",
            turn=turn.id,
        )
        if about.given:
            self._look(self.record(Path(about.given)), [])
        private_write(folder / ABOUT, about.model_dump_json())
        if asked.background:
            (folder / keeper.LATER).touch(mode=0o600)
        start = {
            "id": name,
            "argv": fence.around(name, openings, ["/bin/bash", "-c", asked.command]),
            "env": env,
            "cwd": str(at),
            "home": str(home),
            "out": str(out),
            "seconds": asked.minutes * 60,
            "most": PRINTED,
            "memory": MEMORY,
            "later": asked.background,
            "service": self._service(),
            "processes": running() + MORE,
            "after": [sys.executable, "-P", "-m", "heinzel.modules.heinzel._command_ended", self._session, name],
        }
        private_write(folder / keeper.START, json.dumps(start))
        one.pipe = self._keep(folder)
        one.about = about

    @staticmethod
    def _apart(going: Iterable[Known], *, network: bool, private: bool) -> None:
        """Never let one that reaches the network run beside one that may put private things into the shared folder.

        What a command must not see is settled when it starts, and the other one could write there after that.

        Raises:
            HeinzelError: If such a one runs.
        """
        for each in going:
            theirs = each.about
            if (network and not theirs.network and (theirs.outside or theirs.read)) or (
                theirs.network and not network and private
            ):
                has = "sees private or marked things" if network else "has the network"
                msg = (
                    f"“{theirs.name}” still runs and {has}, and the two may not run at the same time. Wait until it "
                    "has ended, and then run this one"
                )
                raise HeinzelError(msg)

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
        outside = STRANGER if asked.marked else max(turn.heard, GIVEN if given is not None else 0)
        known, not_these = skills_for_commands(self._kernel, self._session, outside, network=asked.network)
        if asked.network:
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
            look = [self._outputs(0), *known]
            apart = (*self._marked_files(one, 0), *not_these)
            return Reach(fence.Openings(home, (files,), tuple(look), closed=apart, network=True), STRANGER, read=False)
        may_see(asked, turn)
        if given is not None and not turn.uses_what_was_given:
            raise NeedsYesError(not_there(turn))
        closed, look = [*not_these], [*(self._outputs(level) for level in range(outside + 1)), *known]
        notes = shared_folder(self._kernel.settings) / NOTES
        if notes.is_dir():
            look.append(notes.resolve())
            if not asked.marked:
                apart = closed_notes(self._kernel, notes.resolve())
                one.hidden += sum(each.suffix == ".md" for each in apart)
                closed.extend(apart)
        if outside < STRANGER:
            closed += self._marked_files(one, outside)
        change = [files]
        if given is not None:
            (change if given.change else look).append(given.path)
        gave = (given.path,) if given is not None else ()
        openings = fence.Openings(home, tuple(change), tuple(look), given=gave, closed=tuple(closed))
        return Reach(openings, outside, read=given is not None or (asked.marked and notes.is_dir()))

    def _marked_files(self, one: Running, above: int) -> tuple[Path, ...]:
        """The files that may hold words of others than this command may see.

        Raises:
            HeinzelError: If there are too many to close each.
        """
        closed = self.record().closed(above)
        if closed is None:
            msg = (
                "Too many files in `Files` may hold a stranger's words for keeping them apart. Say `marked: true`, "
                "without `network`, or ask your person to tidy up"
            )
            raise HeinzelError(msg)
        one.hidden += len(closed)
        return closed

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

    def _environment(self, home: Path, openings: fence.Openings) -> dict[str, str]:
        """The whole of it; nothing hz holds, no key and no line to the person's ssh agent, is in there."""
        found = [folder for folder in _FOLDERS if Path(folder).is_dir()]
        return {
            "PATH": ":".join([str(home / "bin"), *found]),
            "HOME": str(home),
            "TMPDIR": str(home),
            "LANG": os.environ.get("LANG") or "en_US.UTF-8",
            "TERM": "dumb",
            "PAGER": "cat",
            "FILES": str(openings.change[0]),
            "NOTES": str((shared_folder(self._kernel.settings) / NOTES).resolve()),
            "SKILLS": str(place.resolve()) if (place := skills_place(self._kernel)) is not None else "",
            "GIT_PAGER": "cat",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "Heinzel",
            "GIT_AUTHOR_EMAIL": "heinzel@localhost",
            "GIT_COMMITTER_NAME": "Heinzel",
            "GIT_COMMITTER_EMAIL": "heinzel@localhost",
            **({"TZ": os.environ["TZ"]} if os.environ.get("TZ") else {}),
        }

    def _outputs(self, outside: int) -> Path:
        place = self._mine / f"printed-{outside}"
        place.mkdir(mode=0o700, parents=True, exist_ok=True)
        return place

    def _service(self) -> int:
        """The process with which every command ends; 0 at a terminal, where hz lives as long as one answer."""
        how = self._crud.repository.authentication
        if how == "daemon":
            return os.getppid()  # a run of a job is a child of the background service
        return os.getpid() if how in {"web-session", "web-device", "api-bearer", "self-chat"} else 0

    @staticmethod
    def _keep(folder: Path) -> int:
        """Start the keeper of a command; the pipe that closes when the command has ended.

        Raises:
            OSError: If it can't be started.
        """
        python = str(Path(getattr(sys, "_base_executable", "") or sys.executable).resolve())
        read, write = os.pipe()
        log = os.open(folder / "keeper.log", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            process = subprocess.Popen(  # noqa: S603 - this interpreter and hz's own file
                [python, "-I", "-S", "-B", str(Path(keeper.__file__).resolve()), str(folder), str(write)],
                cwd="/",
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                pass_fds=(write,),
                start_new_session=True,
            )
        except OSError:
            os.close(read)
            raise
        finally:
            os.close(write)
            os.close(log)
        private_write(folder / KEEPER, json.dumps({"pid": process.pid, "born": born(process.pid)}))
        # A server goes on beside it and must take its end away, or it would seem to be there for ever.
        threading.Thread(target=process.wait, name="hz-command-end", daemon=True).start()
        return read

    def _prove(self) -> None:
        """Try the fence once in each process of hz.

        Raises:
            HeinzelError: If it does not hold.
        """
        key = (self._root, os.getpid())
        if key in _proven:
            return
        home = self._root / f"proof-{secrets.token_hex(6)}"
        home.mkdir(mode=0o700, parents=True)
        try:
            fence.prove(home, [self._state, self._kernel.settings.data_dir.resolve()])
        finally:
            shutil.rmtree(home, ignore_errors=True)
        _proven.add(key)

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
            _room(going, [], self._session)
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

    def note(self, about: Command) -> list[Change]:
        """Note what is different in the folders of this command, which has ended."""
        others = [each for each in self.everybodys() if each.ended is None and each.about.id != about.id]
        mine = Whose(about.session, about.id, about.name)
        outside = max(about.outside, *(each.about.outside for each in others), 0)
        whose = [mine, *(_whose(each) for each in others)]
        found = [
            (record, each) for record in self._records(about) for each in record.look(whose, outside=outside).changes
        ]
        self._beside_the_answer(about, found)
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

    @contextlib.contextmanager
    def writing(
        self, name: str, folder: Path | None = None, *, outside: int = 0, read: bool = False
    ) -> Generator[None]:
        """Around what a tool of hz itself writes into the shared files: noted and restored as a command's changes are.

        `name`: what it does, as the person reads it. `outside`: whose words may be in it (`GIVEN`, `STRANGER`).
        `read`: whether something private may be in it. No command starts meanwhile.

        Yields:
            Nothing.

        Raises:
            HeinzelError: If a command with the network runs, which could send away something private that comes now.
        """
        self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with alone(self._root):
            going = [each for each in self.everybodys() if each.ended is None]
            self._apart(going, network=False, private=outside > 0 or read)
            record = self.record(folder)
            self._look(record, going)
            try:
                yield
            finally:
                level = max(outside, *(each.about.outside for each in going), 0)
                record.look([Whose(self._session, "", name), *map(_whose, going)], outside=level)

    @staticmethod
    def _look(record: SpaceRecord, going: Sequence[Known]) -> None:
        record.look([_whose(each) for each in going], outside=max((each.about.outside for each in going), default=0))

    # What runs, and what it printed -----------------------------------------------------------------------------------

    def all(self) -> list[Known]:
        """The commands of this Heinzel in the last week, the newest first."""
        return [each for each in self._in(self._mine) if not each.is_old()]

    def everybodys(self) -> list[Known]:
        """Those of all Heinzels on this Mac."""
        with contextlib.suppress(OSError):
            return [known for folder in self._root.iterdir() if folder.is_dir() for known in self._in(folder)]
        return []

    @staticmethod
    def _in(folder: Path) -> list[Known]:
        found = list[Known]()
        for place in folder.glob("c-*"):
            with contextlib.suppress(HeinzelError, OSError, ValidationError):
                about = Command.model_validate_json(private_read(place / ABOUT))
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

        That is what a keeper left that is gone, and whatever a Heinzel runs that was retired.
        """
        cut = list[Command]()
        for each in self.everybodys():
            if each.ended is None and self._is_retired(each.about.session):
                Commands(self._kernel, self._crud, each.about.session).stop(each.about.id, "retired")
                continue
            place = self._root / each.about.session / each.about.id
            age = (datetime.now(UTC) - each.about.started).total_seconds()
            if each.ended is None and not keeper_of(place) and (age > _BORN or (place / KEEPER).exists()):
                cut_off(place, "restarted")
                cut.append(each.about)
        return cut

    def pack(self) -> int:
        """Pack what ended more than a week ago; how many there were. It takes a while: only the service does it."""
        old = [each for each in self.everybodys() if each.is_old()]
        for each in old:
            if each.ended is not None:
                kept.pack(self._root / each.about.session, each.about, each.ended)
        return len(old)

    def _is_retired(self, session: str) -> bool:
        try:
            return is_retired(self._crud.repository.control_read(session).events)
        except (HeinzelError, OSError):
            return False


def _room(going: Iterable[Known], started: Iterable[Running], session: str) -> None:
    """Hold to the limits of the background.

    Raises:
        HeinzelError: If it is full.
    """
    of = [each.about.session for each in going if each.later and each.ended is None]
    of += [each.about.session for each in started if each.about is not None and each.asked.background]
    if of.count(session) >= OF_ONE:
        msg = f"{OF_ONE} of yours run in the background already, and that is the most; stop one first, or wait"
        raise HeinzelError(msg)
    if len(of) >= OF_ALL:
        msg = f"{OF_ALL} commands run in the background on this Mac already, and that is the most; try it later"
        raise HeinzelError(msg)


def _whose(known: Known) -> Whose:
    return Whose(known.about.session, known.about.id, known.about.name)


__all__ = ["FLAG", "Commands", "Known", "NeedsYesError", "Reach", "Running", "Turn"]
