"""Two workspaces of one person in one process, and a wire between them that can be cut, watched and tampered with."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from heinzel import CallIdentity, CurrentUser, __version__
from heinzel.kernel import LocalWebRuntime
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._between_call import Answered, NotThereError
from heinzel.modules.heinzel._between_erased import NotesErasing
from heinzel.modules.heinzel._between_keys import Keys
from heinzel.modules.heinzel._between_models import Record, Taken
from heinzel.modules.heinzel._between_neighbours import Crew, Page
from heinzel.modules.heinzel._between_store import Connection
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._skill_between import SkillsBetween
from heinzel.modules.heinzel._this_workspace import name_workspace
from heinzel.modules.heinzel._workspace_facts import Facts
from heinzel.spec._between_chats import AUDIENCE

if TYPE_CHECKING:
    from heinzel.modules.heinzel._move_between import Moves
    from heinzel.modules.heinzel._move_operations import Removals

ALL = frozenset({"private:read", "private:write"})
START = 1_766_743_200.0


@dataclass
class Sent:
    """One request as it went over, and what came back."""

    to: str
    door: str
    headers: dict[str, str]
    body: bytes
    status: int = 0
    answer: bytes = b""


class Cable:
    """The way between the two: it knows every request, and loses what it is told to lose."""

    def __init__(self) -> None:
        self.at = dict[str, Between]()
        self.off = set[str]()
        self.sent = list[Sent]()
        self.loses_answers = 0
        self.forges: Callable[[Answered], Answered] = lambda answer: answer

    def ask(self, address: str, door: str, headers: Mapping[str, str], body: bytes) -> Answered:
        other = self.at.get(address)
        if other is None or address in self.off:
            raise NotThereError
        one = Sent(address, door, dict(headers), body)
        self.sent.append(one)
        lower = {name.lower(): value for name, value in headers.items()}
        answer = other.knock(door, lower, body)
        one.status, one.answer = answer.status, answer.body
        if self.loses_answers:
            self.loses_answers -= 1
            raise NotThereError
        signature = {name.lower(): value for name, value in answer.headers.items()}.get("heinzel-signature", "")
        return self.forges(Answered(answer.status, signature, answer.body))

    @property
    def doors(self) -> list[str]:
        return [each.door for each in self.sent]


@dataclass
class Crate:
    """Plain records with an id, in the place of the messages."""

    out: list[Record] = field(default_factory=list[Record])
    fates: list[tuple[str, str, str]] = field(default_factory=list[tuple[str, str, str]])
    late: list[str] = field(default_factory=list[str])
    over: list[str] = field(default_factory=list[str])
    came: dict[str, Record] = field(default_factory=dict[str, Record])
    takes: int = 0
    says_no: bool = False

    def waiting(self, connection: Connection) -> list[Record]:
        del connection
        done = {each for each, *_ in self.fates}
        return [each for each in self.out if each.id not in done]

    def took(self, connection: Connection, record: Record, taken: Taken) -> None:
        del connection
        self.fates.append((record.id, taken.fate, taken.why))

    def delayed(self, connection: Connection, why: str) -> None:
        del connection
        self.late.append(why)

    def given_up(self, connection: Connection, why: str) -> None:
        del connection
        self.over.append(why)

    def take(self, connection: Connection, record: Record) -> Taken:
        del connection
        self.takes += 1
        if self.says_no:
            return Taken(id=record.id, fate="refused", why="Nobody here is called so")
        self.came.setdefault(record.id, record)
        return Taken(id=record.id, fate="arrived")


class Notes(Crew):
    """What the notes say about the Heinzels."""

    def __init__(self) -> None:
        self.of, self.wants = list[Page](), dict[str, list[str]]()

    def pages(self) -> list[Page]:
        return self.of

    def follows(self, heinzel: str) -> list[str]:
        return self.wants.get(heinzel, [])


class Clock:
    """One clock for both, which goes only when it is told to."""

    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> float:
        return self.now

    def later(self, seconds: float) -> None:
        self.now += seconds


class Side:
    """One workspace."""

    def __init__(self, kernel, name: str, address: str, cable: Cable, clock: Clock) -> None:
        self.kernel, self.name, self.address, self.cable, self.clock = kernel, name, address, cable, clock
        self.state_dir: Path = kernel.settings.state_dir
        name_workspace(self.state_dir, name)
        self.user = kernel.resolve(CurrentUser)
        self.sessions = kernel.resolve(SessionCrud)
        self.crate, self.crew, self.told = Crate(), Notes(), list[tuple[str, str, str]]()
        self.own = Facts(runs=__version__)
        self.root = kernel.settings.data_dir / "Heinzel" / "Notes"
        (self.root / name).mkdir(parents=True)
        self.runtime: LocalWebRuntime | None = LocalWebRuntime(8957, frozenset({address}))
        self.moves: Moves | None = None
        self.removals: Removals | None = None
        self.start()

    def start(self) -> None:
        """Begin, or begin again with what is on the disk."""
        self.between = Between(
            self.state_dir,
            self.sessions,
            self.user,
            lambda folder: Keys(folder, None, None),
            lambda _: self.crate,
            notes=lambda: self.root,
            web=lambda: self.runtime,
            crew=self.crew,
            skills=lambda: SkillsBetween(self.kernel),
            erasing=NotesErasing(self.kernel),
            own=lambda: self.own,
            carrier=self.cable,
            moves=self.moves,
            tell=lambda *said: self.told.append(said),
            clock=self.clock,
        )
        self.cable.at[self.address] = self.between

    def heinzel(self, name: str, *jobs: HeinzelJob) -> str:
        with self.user.local("cli"):
            session = self.sessions.new_chat(f"make-{len(self.sessions.repository.heads())}", name).session_id
            for job in jobs:
                JobJournal(self.sessions).save(session, job, Author(birth=True))
        return session

    def note(self, path: str, text: str) -> Path:
        """Write a note as the owner of the folder does."""
        file = self.root / self.name / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return file

    def copy_of(self, other: "Side", path: str) -> str | None:
        file = self.root / other.name / path
        return file.read_text(encoding="utf-8") if file.exists() else None

    @property
    def connection(self) -> Connection:
        [one] = self.between.store.connections()
        return one

    def round(self) -> None:
        """What the web server's thread does at one look."""
        self.between.rounds.once()

    def names(self) -> list[str]:
        return [f"{each.name} on {each.workspace}" for each in self.between.neighbours()]


class Two:
    """Larch and birch."""

    def __init__(self, larch: Side, birch: Side) -> None:
        self.larch, self.birch, self.cable, self.clock = larch, birch, larch.cable, larch.clock

    def connect(
        self, shares: str = "everything", also: str = "everything", *, skills: tuple[bool, bool] = (True, True)
    ) -> None:
        """Both presses; `skills`: which of the two leaves the switch for them on, from the first moment."""
        code = self.larch.between.invite(shares).code
        self.birch.between.join(code, also)
        asks = self.larch.connection
        [shown] = self.larch.between.view().connections
        for side, on in zip((self.larch, self.birch), skills, strict=True):
            side.between.store.allow(side.connection.id, "skills", on=on)
        self.larch.between.accept(asks.id, shown.shown)
        self.rounds()

    def rounds(self, times: int = 2) -> None:
        for _ in range(times):
            self.clock.later(61)
            for side in (self.larch, self.birch):
                if side.address not in self.cable.off:  # one that is off visits nobody either
                    side.round()

    def off(self, side: Side) -> None:
        self.cable.off.add(side.address)

    def on(self, side: Side) -> None:
        self.cable.off.discard(side.address)


def invoke(side: Side, name: str, /, way: str = "web-session", caller: str = "person", **arguments):
    """Call an operation of hz as somebody."""
    [let] = [let for record, let in side.kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)]
    identity = CallIdentity(side.user.owner(), way, "someone", "hz", ALL)
    with side.user.using(identity), calling(Caller(caller, way, attended=True)):
        return side.kernel.invoke(let, **arguments)


def elsewhere(user: CurrentUser):
    """The person, in a chat that is open at another computer of theirs."""
    return user.using(CallIdentity(user.owner(), "web-device", "ws-" + "1" * 32, AUDIENCE, ALL))


def record(number: int = 1, **body) -> Record:
    return Record(id=f"message-{number:032x}", kind="message", made=START, body=body or {"text": "Hello"})


@pytest.fixture
def two(make_kernel, settings, tmp_path, monkeypatch) -> Two:
    """Larch and birch, not connected yet; their keys lie in their own folders."""
    monkeypatch.setenv("HZ_BETWEEN_KEYS", "folder")
    cable, clock = Cable(), Clock()

    def side(name: str) -> Side:
        folder = tmp_path / name
        monkeypatch.setenv("HZ_STATE_DIR", str(folder / "state"))  # the owner and their Heinzels go by this alone
        own = settings.model_copy(update={"state_dir": folder / "state", "data_dir": folder / "data"})
        return Side(make_kernel(builtins=True, settings_=own), name, f"https://{name}.example.ts.net", cable, clock)

    larch, birch = side("larch"), side("birch")
    assert larch.user.directory != birch.user.directory, "two workspaces, not one seen twice"
    return Two(larch, birch)


HOURLY = JobWhen(every_minutes=60)
__all__ = [
    "HOURLY",
    "START",
    "Cable",
    "Clock",
    "Crate",
    "Page",
    "Side",
    "Two",
    "elsewhere",
    "invoke",
    "record",
    "two",
]
