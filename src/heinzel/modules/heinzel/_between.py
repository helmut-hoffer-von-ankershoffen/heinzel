"""Two workspaces of one person, connected: made by a press on each side, and what each may see of the other (ADR 0219).

The person makes a code here and puts it into the other workspace; both sides show the other's name before they connect.
From then on each can hand over messages, ask who is there and fetch changed notes. It can do nothing else, and either
side ends it alone.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._between_chats",
    "heinzel.modules.heinzel._between_code",
    "heinzel.modules.heinzel._between_doors",
    "heinzel.modules.heinzel._between_neighbours",
    "heinzel.modules.heinzel._between_rounds",
    "heinzel.modules.heinzel._between_skills",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._mood_journal",
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._own_view",
    "heinzel.modules.heinzel._this_workspace",
    "heinzel.modules.heinzel._turn_done",
    "heinzel.modules.heinzel._turn_talk",
    "heinzel.modules.heinzel._workspace_known",
]

import contextlib
import hashlib
import json
import re
import secrets
import time
from collections.abc import Callable, Generator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, override

from pydantic import ValidationError

from heinzel import CallIdentity, CurrentUser, HeinzelError, __version__
from heinzel.kernel import PRIVATE_WRITE, LocalWebRuntime
from heinzel.modules.heinzel._about_itself import LEFT_OUT, withheld, without_words
from heinzel.modules.heinzel._between_call import Carrier, Direct, NotThereError, Opener, place
from heinzel.modules.heinzel._between_chats import Chats
from heinzel.modules.heinzel._between_code import CODE_LASTS, PREFIX, read_code
from heinzel.modules.heinzel._between_doors import ANSWER_PRESS, Doors, narrower
from heinzel.modules.heinzel._between_erased import ERASED, Erasing, WithErased
from heinzel.modules.heinzel._between_keys import Keys, b64, new_key, prove, public, seed
from heinzel.modules.heinzel._between_models import (
    MOST_PEOPLE,
    MOST_TAGS,
    Behind,
    Code,
    Connect,
    Handed,
    Hello,
    Invitation,
    Job,
    Neighbour,
    NoteName,
    Offer,
    Person,
    Record,
    Shares,
    Taken,
    Together,
    Who,
    Workspaces,
    WorkspaceView,
)
from heinzel.modules.heinzel._between_neighbours import living_there, moment, neighbour
from heinzel.modules.heinzel._between_notes import Copies, NoteFiles, digest
from heinzel.modules.heinzel._between_pages import Crew, Page
from heinzel.modules.heinzel._between_reach import Here
from heinzel.modules.heinzel._between_rounds import Asking, Cargo, Rounds, SaidNoError, Visits
from heinzel.modules.heinzel._between_skills import LinkedSkills, SharedSkills
from heinzel.modules.heinzel._between_store import Connection, Store, opens_chats
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._mood_journal import mood_words
from heinzel.modules.heinzel._move_between import AsOwner, Moving
from heinzel.modules.heinzel._move_marks import leaves_by
from heinzel.modules.heinzel._move_models import MoveAsk, MoveWord
from heinzel.modules.heinzel._other_heinzels import Living, Others
from heinzel.modules.heinzel._own_view import own_times
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._this_workspace import as_folder, name_workspace, same_name, workspace_name
from heinzel.modules.heinzel._turn_done import in_words
from heinzel.modules.heinzel._turn_talk import moment_said
from heinzel.modules.heinzel._workspace_facts import Facts
from heinzel.modules.heinzel._workspace_known import KnownFacts
from heinzel.services.core._identity import PRIVATE_READ
from heinzel.spec._between import DoorAnswer, WorkspaceDoors

if TYPE_CHECKING:
    from heinzel.modules.heinzel._skill_between import SkillsBetween

_AUDIENCE: Final = "hz-between"
SHOWN_ANEW: Final = "This has changed since it was shown. Look at it again, then press"
GONE: Final = "This connection is not there any more"


def _from_elsewhere(origin: str) -> bool:
    """Whether another computer can ask at this address."""
    try:
        return place(origin).secure
    except HeinzelError:
        return False


class Between(WorkspaceDoors):
    """This workspace and the ones it is connected to."""

    def __init__(  # noqa: PLR0913 - what a connection touches here
        self,
        state_dir: Path,
        sessions: SessionCrud,
        user: CurrentUser,
        keys: Callable[[Path], Keys],
        cargo: "Callable[[Between], Cargo]",
        *,
        notes: Callable[[], Path],
        web: Callable[[], LocalWebRuntime | None],
        crew: Crew | None = None,
        skills: "Callable[[], SkillsBetween] | None" = None,
        erasing: Erasing | None = None,
        carrier: Carrier | None = None,
        opener: Opener | None = None,
        here: Here | None = None,
        moves: Moving | None = None,
        tell: Callable[[str, str, str], None] | None = None,
        own: Callable[[], Facts] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        """`notes`: the folder of all notes; `web`: where this workspace is reached, in the process that serves it.

        `crew`: what the notes say about the Heinzels; `erasing`: which of them were deleted for good; `moves`: those
        that move, without it none can; `skills`: the store of the skills; `tell`: one line for the person, a title, a
        text and a key; `here`: what this workspace knows of its cards, without it none can be pressed from elsewhere;
        `own`: how this workspace is, for its Heinzels and the workspaces it is connected to.
        """
        self._crew, self._tell = crew or Crew(), tell
        self._state_dir, self.sessions, self._user = state_dir, sessions, user
        self._notes_root, self._web, self._clock = notes, web, clock
        self.store = Store(state_dir)
        self._keys = keys(self.store.folder)
        self.known = KnownFacts(self.store, lambda: self.name, own or (lambda: Facts(runs=__version__)), clock)
        self._erased = WithErased(cargo(self), erasing or Erasing(), self.store, self.as_owner)
        self._cargo: Cargo = self._erased
        self._own: NoteFiles | None = None
        self._unread = ""
        """Why the notes of this workspace go nowhere now, for its own person."""
        self._asking = Asking(self.store, self._keys, carrier or Direct(), clock)
        self._moves = AsOwner(moves, self.as_owner) if moves is not None else None
        shelf = SharedSkills(skills, self.store.folder, lambda: self.name, clock) if skills else None
        self.skills = LinkedSkills(shelf, self.store, self.as_owner)
        self.moves = self._moves
        self._visits = Visits(
            self.store,
            self._asking,
            self._cargo,
            notes=self.all_notes,
            copies=self._copies,
            moves=self._moves,
            skills=self.skills,
            news=self._new_macs,
            clock=clock,
            kept=self._deliver,
            facts=self.known.heard,
        )
        self.rounds = Rounds(self.store, self._visits, self._lapse, clock)
        self.doors = Doors(self.store, self._keys, self, clock)
        self.chats = Chats(
            self.store,
            self._keys,
            self.doors,
            opener or Direct(),
            here=here or Here(cards=lambda _: {}),
            lives_here=self.lives_here,
            lives_there=self.lives_there,
            as_owner=self.as_owner,
            nudge=self.rounds.nudge,
            clock=clock,
        )

    # The doors, for the web server ------------------------------------------------------------------------------------

    @override
    def has(self, door: str) -> bool:
        """Whether another workspace can ask for this now."""
        return self.doors.has(door)

    @override
    def knock(self, door: str, headers: Mapping[str, str], body: bytes) -> DoorAnswer:
        """Answer one request of another workspace."""
        return self.doors.knock(door, headers, body)

    @override
    def visit_until(self, stopped: Callable[[], bool]) -> None:
        """Look after the other workspaces until `stopped`."""
        self.rounds.run(stopped)

    @override
    def wake(self) -> None:
        """Let `visit_until` look whether it is over."""
        self.rounds.stop()

    # What the person sees and does ------------------------------------------------------------------------------------

    @property
    def name(self) -> str:
        """What this workspace is called."""
        return workspace_name(self._state_dir)

    def _address(self) -> tuple[str, bool]:
        """Where others reach this workspace, and whether only this computer does; empty when nobody can."""
        runtime = self._web()
        if runtime is None or runtime.port is None:
            return "", True
        if shared := sorted(filter(_from_elsewhere, runtime.loaded_origins), key=lambda origin: (len(origin), origin)):
            return shared[0], False
        return f"http://127.0.0.1:{runtime.port}", True

    def view(self) -> Workspaces:
        """How everything stands."""
        self._lapse()
        address, only_here = self._address()
        return Workspaces(
            name=self.name,
            address=address,
            only_here=only_here,
            problem=self._keys.problem(),
            connections=[self._view(each) for each in self.store.connections()],
            facts=self.known.own(),
        )

    def _view(self, each: Connection) -> WorkspaceView:
        joined, chats = each.joined, self.store.chats(each.id)
        return WorkspaceView(
            id=each.id,
            name=each.name,
            address=each.address,
            shares=each.shares,
            state=each.state,
            there=each.there,
            heard=moment(each.heard),
            waiting=sum(record.kind != ERASED for record in self._cargo.waiting(each)) if joined else 0,
            heinzels=len(each.people or []),
            notes=len(self.store.copies(each.id)) if joined else 0,
            until=moment(each.until),
            problem=self._visits.problems.get(each.id, "")
            or self._erased.problem(each)
            or (self._unread if joined else "")
            or (self.skills.unread if joined else "")
            or self._visits.skill_problems.get(each.id, ""),
            shares_skills=self.store.shares_skills(each),
            moves_heinzels=self.store.allows(each, "heinzels"),
            skills_there=joined and self._visits.skills_there.get(each.id) is not None,
            skills_also=sorted(self._visits.behind.get(each.id, {}).keys() - {self.name}) if joined else [],
            handed_heinzels=sorted(self.store.handed(each.id, "heinzel")),
            handed_notes=sorted(self.store.handed(each.id, "note")),
            shown=_shown(each),
            lets_chats=joined and chats.lets,
            chats_used=moment(chats.used),
            chats="closed" if not (joined and chats.there) else "shut" if chats.shut else "open",
            kept=sum(not one.why for one in self.store.kept(each.id)),
            facts=self.known.of(each) if joined else None,
        )

    def _lapse(self) -> None:
        for gone in self.store.lapse(self._clock()):
            self._keys.drop(gone)

    def rename(self, name: str) -> str:
        """Call this workspace something else, with the folder of its notes.

        Raises:
            HeinzelError: While it is connected, for the others know it and its notes by its name.
        """
        self._lapse()
        if self.store.connections():
            msg = "This workspace is connected under its name. Cut its connections first, then rename it"
            raise HeinzelError(msg)
        before, wanted, root = self.name, as_folder(name), self._notes_root()
        if wanted and wanted != before and (root / before).is_dir():
            if (root / wanted).exists() and not (root / wanted).samefile(root / before):
                msg = f"There is a folder “{wanted}” beside the notes already; choose another name"
                raise HeinzelError(msg)
            try:
                (root / before).rename(root / wanted)
            except OSError as exc:
                msg = f"The folder of the notes can't be renamed: {exc.strerror or type(exc).__name__}"
                raise HeinzelError(msg) from exc
            self._own = None
        return name_workspace(self._state_dir, name)

    def invite(self, shares: Shares) -> Invitation:
        """Make a code for one other workspace; an earlier one that nobody used ends.

        Raises:
            HeinzelError: If no key can be kept here, or nobody could reach this workspace.
        """
        self._ready()
        for each in self.store.connections():
            if each.state == "invited":
                self._forget(each)
        address, _ = self._address()
        connection, key, once = f"ws-{secrets.token_hex(16)}", new_key(), new_key()
        now = self._clock()
        self._keys.keep(connection, key)
        self.store.add(
            connection,
            "invited",
            name="",
            address="",
            shares=shares,
            made=now,
            until=now + CODE_LASTS,
            code_key=public(once),
        )
        code = Code(id=connection, name=self.name, address=address, key=public(key), seed=seed(once), shares=shares)
        text = PREFIX + b64(code.model_dump_json().encode())
        return Invitation(id=connection, code=text, until=datetime.fromtimestamp(now + CODE_LASTS, UTC))

    def _ready(self) -> None:
        """Whether a connection can be made at all.

        Raises:
            HeinzelError: If not, in words.
        """
        self._lapse()
        if problem := self._keys.problem():
            raise HeinzelError(problem)
        if not self._address()[0]:
            msg = "Connect workspaces in the app: hz has to know where the other one reaches it"
            raise HeinzelError(msg)

    def look(self, text: str) -> Offer:
        """What a code says. Nothing is sent.

        Raises:
            HeinzelError: If it is none, or this workspace made it.
        """
        code = read_code(text)
        if self.store.connection(code.id) is not None:
            msg = "This code was made or used in this very workspace. Put it into the other one"
            raise HeinzelError(msg)
        return Offer(name=as_folder(code.name), address=code.address, shares=code.shares)

    def _free(self, name: str, connection: str = "") -> str:
        """The folder for the notes of a workspace of this name.

        Raises:
            HeinzelError: If this workspace or another one is called so.
        """
        taken = {same_name(self.name)} | {
            same_name(each.folder) for each in self.store.connections() if each.id != connection and each.folder
        }
        if same_name(name) in taken:
            msg = f"There would be two workspaces called “{name}”. Give one of them another name first"
            raise HeinzelError(msg)
        return name

    def join(self, text: str, shares: Shares) -> WorkspaceView:
        """Connect to the workspace that made this code; it still needs the press there.

        Raises:
            HeinzelError: If that is not possible, in words that never repeat the code.
        """
        self._ready()
        offer, code, now = self.look(text), read_code(text), self._clock()
        address, only_here = self._address()
        if only_here and not place(code.address).here:
            msg = f"{offer.name} can't reach this workspace yet. Switch on sharing on your private network here first"
            raise HeinzelError(msg)
        folder, agreed, key = self._free(offer.name), narrower(code.shares, shares), new_key()
        self._keys.keep(code.id, key)
        self.store.add(
            code.id,
            "asked",
            name=offer.name,
            address=code.address,
            shares=agreed,
            made=now,
            until=now + ANSWER_PRESS,
            peer_key=code.key,
            folder=folder,
        )
        made = self._one(code.id)
        told = (public(key), self.name, address, agreed)
        asks = Connect(
            key=told[0], name=told[1], address=address, shares=agreed, proof=prove(code.seed, code.id, *told)
        )
        try:
            self._asking.ask(made, "connect", asks, Who)
        except (NotThereError, SaidNoError):
            self._forget(made)
            msg = (
                f"{offer.name} did not take this code. It works once and for ten minutes, and {offer.name} has to be "
                f"on and in reach at {code.address}. Make a new one there"
            )
            raise HeinzelError(msg) from None
        self.rounds.nudge()
        return self._view(self._one(code.id))

    def accept(self, connection: str, shown: str) -> WorkspaceView:
        """The press at the side that made the code; `shown`: what the person saw when they pressed.

        Raises:
            HeinzelError: If something else would be connected than was shown.
        """
        self._lapse()
        asks = self._one(connection)
        if asks.state != "asks" or _shown(asks) != shown:
            raise HeinzelError(SHOWN_ANEW)
        folder = self._free(asks.name, connection)
        if not self.store.change(connection, "asks", state="joined", until=None, folder=folder):
            raise HeinzelError(SHOWN_ANEW)
        self.rounds.nudge()
        return self._view(self._one(connection))

    def _one(self, connection: str) -> Connection:
        """A connection.

        Raises:
            HeinzelError: If there is none.
        """
        if (found := self.store.connection(connection)) is None:
            raise HeinzelError(GONE)
        return found

    def cut(self, connection: str) -> None:
        """End a connection from this side. The key goes first; then the other side is told, if it is there."""
        ends = self._one(connection)
        key = self._keys.get(connection) if ends.peer_key and ends.state != "ended" else None
        self._cargo.given_up(ends, f"The connection to {ends.name} was cut")
        if self._moves is not None:
            self._moves.cut(ends.id)
        if ends.joined and self.store.can_have_copies(ends):
            self.store.part(ends, self._clock())
        self._forget(ends)
        if key is not None:
            with contextlib.suppress(NotThereError, HeinzelError):
                self._asking.last_word(ends, key)

    def _forget(self, connection: Connection) -> None:
        self._keys.drop(connection.id)
        self.store.forget(connection.id)
        with contextlib.suppress(OSError):
            self.store.lock(connection.id).unlink(missing_ok=True)

    def _deliver(self, to: Connection) -> None:
        self.chats.deliver(to)

    def let_chats(self, connection: str, shown: str, *, on: bool) -> WorkspaceView:
        """The press that opens the chats of this workspace to another one, or ends that; `shown`: what was seen.

        Raises:
            HeinzelError: If something else would be opened than was shown.
        """
        one = self._one(connection)
        if on and _shown(one) != shown:
            raise HeinzelError(SHOWN_ANEW)
        self.chats.let(one, on=on)
        return self._view(self._one(connection))

    def show_chats(self, connection: str, *, on: bool) -> WorkspaceView:
        """Open the chats of another workspace here, or not."""
        self.chats.show(self._one(connection), on=on)
        return self._view(self._one(connection))

    def hand_over(self, connection: str, kind: Handed, what: str, *, on: bool) -> None:
        """Hand a note or a Heinzel over to a workspace that gets only what is handed over, or stop doing so.

        Raises:
            HeinzelError: If there is no such note or Heinzel here.
        """
        to = self._one(connection)
        known = self._all_own() if kind == "note" else {each.session for each in self._living()}
        if on and what not in known:
            msg = "There is no such note here" if kind == "note" else "There is no such Heinzel here"
            raise HeinzelError(msg)
        self.store.hand_over(to.id, kind, what, on=on)
        self.rounds.nudge()

    def allow(self, connection: str, what: Together, *, on: bool) -> WorkspaceView:
        """Let the skills be the same there, or Heinzels move, or stop it; both only while the other side does it, too.

        Raises:
            HeinzelError: If it is not connected, or gets only what is handed over.
        """
        to = self._one(connection)
        if not to.joined or to.shares != "everything":
            msg = f"This goes only to a workspace that shares everything; {to.name or 'this one'} does not"
            raise HeinzelError(msg)
        self.store.allow(to.id, what, on=on)
        self.rounds.nudge()
        return self._view(self._one(connection))

    # What was deleted for good ----------------------------------------------------------------------------------------

    def erase_waits(self, since: datetime) -> list[str]:
        """The workspaces that still have a copy of a note deleted for good at `since` or later, as far as is known.

        Raises:
            HeinzelError: If the list of those notes can't be read now.
        """
        joined = [each for each in self.store.connections() if each.joined]
        return [each.name for each in joined if any(at >= since for at in self._erased.open_there(each).values())]

    def cut_with_copies(self) -> list[str]:
        """The workspaces that were cut and may still have copies of notes: nothing deleted here reaches them."""
        return self.store.parted()

    # Who lives in the others ------------------------------------------------------------------------------------------

    def neighbours(self) -> list[Neighbour]:
        """Every Heinzel of the other workspaces as it was heard of last. It never waits for a network.

        Whoever lives here, or did, is nobody else's, whatever another workspace says: what its person writes to it
        stays here. The same holds between two others: the first that named it has it.
        """
        joined = [each for each in self.store.connections() if each.joined]
        if not joined:
            return []
        pages = {(each.workspace, each.session): each for each in self._crew.pages()}
        crew = {each.folder for each in joined if self.of_the_crew(each.folder)}
        opens = {each.id for each in joined if opens_chats(each, self.store.chats(each.id))}
        return [
            neighbour(
                there, each, pages.get((there.folder, each.id)), believed=there.folder in crew, chats=there.id in opens
            )
            for there, each in self._living_there(joined)
        ]

    def _living_there(self, joined: list[Connection]) -> list[tuple[Connection, Person]]:
        with self.as_owner("neighbours"):
            return list(living_there(joined, self.sessions))

    def lives_there(self, connection: str, heinzel: str) -> bool:
        """Whether this Heinzel lives in that workspace, and neither here nor in another one."""
        return any((each.connection, each.id) == (connection, heinzel) for each in self.neighbours())

    def told(self, about: str = "") -> list[dict[str, Any]]:
        """Who lives in the other workspaces, in a few words for the model of a chat here; `about`: only whom it fits.

        A workspace that gets only what is handed over tells names alone, and here no more of it is said either.
        """
        words = re.findall(r"\w{3,}", about.casefold()) or [each for each in [about.strip().casefold()] if each]
        crew = {each.id for each in self.store.connections() if each.shares == "everything"}
        said = list[dict[str, Any]]()
        for each in self.neighbours():
            jobs = " ".join(f"{job.title} {job.runs}" for job in each.jobs)
            text = f"{each.name} {each.workspace} {each.role} {' '.join([*each.tags, *each.wakes])} {jobs}".casefold()
            if words and not any(word in text for word in words):
                continue
            entry: dict[str, Any] = {"name": each.name, "workspace": each.workspace}
            if each.connection in crew:
                more = {"mood": each.mood, "tags": each.tags, "there_for": " ".join(each.role.split())[:200]}
                entry |= {name: value for name, value in more.items() if value}
                entry["jobs"] = [{"title": job.title, "runs": job.runs} for job in each.jobs]
                entry |= {"wakes_itself": each.wakes} if each.wakes else {}
            if not each.there:
                entry["its_computer"] = f"is off now; this is how it was {moment_said(each.as_of)}"
            said.append(entry)
        return said

    def of_the_crew(self, workspace: str) -> bool:
        """Whether the copies in this folder count as written by the person's own Heinzels, with the marks they have.

        Only while it is connected and shares everything, and once its folder here was made exactly what that workspace
        has. A workspace that gets only what is handed over is at work: what comes from there stays a stranger's, and
        so does what is left of a connection that was cut, also when one of the same name is connected later.
        """
        return any(
            each.joined and each.shares == "everything" and each.folder == workspace and bool(each.notes)
            for each in self.store.connections()
        )

    # What the doors may see (`_between_doors.Inside`) -----------------------------------------------------------------

    @contextlib.contextmanager
    def as_owner(self, connection: str) -> Generator[None]:
        """Read and write the owner's records for a connection the owner made.

        Yields:
            Nothing. No press can come from here: the way in says that it was another workspace.
        """
        permissions = frozenset({PRIVATE_READ, PRIVATE_WRITE})
        with self._user.using(CallIdentity(self._user.owner(), "daemon", connection, _AUDIENCE, permissions)):
            yield

    def follow_here(self) -> list[tuple[str, str, list[str]]]:
        """Every Heinzel of this workspace with its name and the tags it follows."""
        living = self._living()
        follows = self._crew.all_follow(each.session for each in living)
        return [(each.session, each.name, follows[each.session]) for each in living]

    def _living(self) -> list[Living]:
        return Others(JobJournal(self.sessions), "", hears_all=False).living()

    def people(self, connection: Connection) -> list[Person]:
        """The Heinzels a connection may know of; with their names alone when only they were handed over."""
        by_name = connection.shares != "everything"
        with self.as_owner(connection.id):
            known = self._known_to(connection)
            follows = {} if by_name else self._crew.all_follow(each.session for each in known)
            told = [self._told(each, None if by_name else follows[each.session]) for each in known]
        return [each for each in told if each is not None]

    def _known_to(self, connection: Connection) -> list[Living]:
        handed = None if connection.shares == "everything" else self.store.handed(connection.id, "heinzel")
        return [each for each in self._living() if handed is None or each.session in handed][:MOST_PEOPLE]

    def nameless(self, connection: Connection) -> list[str]:
        """The ids of those among them whose names were written after a read, so that they can still be answered."""
        with self.as_owner(connection.id):
            return [
                each.session
                for each in self._known_to(connection)
                if ("", "name") in withheld(self.sessions, each.session, each.events)
            ]

    def _told(self, one: Living, follows: list[str] | None) -> Person | None:
        """One Heinzel without what was written after a read; None when its very name was.

        `follows`: the tags it follows; None for its name and its look alone.
        """
        hidden = withheld(self.sessions, one.session, one.events)
        if ("", "name") in hidden:
            return None
        look = one.profile.appearance.model_dump(mode="json")
        if follows is None:
            return Person(id=one.session, name=one.name, look=look)
        role = "" if ("", "role") in hidden else JobJournal(self.sessions).role(one.session, one.events)
        jobs = [
            Job(title=each.job.title[:200], runs="paused" if each.paused else when_in_words(each.job.when)[:300])
            for each in (without_words(each, hidden) for each in one.jobs[:50])
        ]
        mood = mood_words(self.sessions, one.session)[:300]
        return Person(
            id=one.session,
            name=one.name,
            role=role[:2_000],
            jobs=jobs,
            look=look,
            mood=mood,
            follows=follows[:MOST_TAGS],
            wakes=self._wakes(one.session),
        )

    def _wakes(self, heinzel: str) -> list[str]:
        """When it wakes itself; without the words that were written after a read, and what hz set for every one."""
        try:
            entries = own_times(self.sessions, heinzel).entries
        except (HeinzelError, OSError, ValidationError):
            return []  # its page says what is damaged
        told = [each for each in entries if not each.standing][:50]
        return [LEFT_OUT if each.after_reading else each.line[:300] for each in told]

    def may_be_written_to(self, connection: Connection, heinzel: str) -> bool:
        """Whether a message from there may go to this Heinzel."""
        if connection.shares != "everything" and heinzel not in self.store.handed(connection.id, "heinzel"):
            return False
        return self.lives_here(heinzel)

    def lives_here(self, heinzel: str) -> bool:
        """Whether this Heinzel lives in this workspace and has not retired."""
        heads = self.sessions.repository.heads()
        if not any(each.session == heinzel and not each.problem for each in heads):
            return False
        # Asked for each message that comes: only this one is read, not everybody (`Others.living`).
        return Others(JobJournal(self.sessions), "", hears_all=False).one(heinzel) is not None

    def moved_away(self, heinzel: str) -> bool:
        """Whether this Heinzel lived here and is on its way to another workspace, or lives there."""
        repository = self.sessions.repository
        if heinzel not in repository.reserved_session_ids():
            return False
        return leaves_by(repository.control_read(heinzel).events) is not None

    def _all_own(self) -> dict[str, NoteName]:
        """Every note of this workspace.

        Raises:
            HeinzelError: If the folder is not there or can't be read.
        """
        if self._own is None:
            self._own = NoteFiles(self._notes_root() / self.name)
        return self._own.names()

    def notes(self, connection: Connection) -> dict[str, NoteName]:
        """The notes a connection shares.

        Raises:
            HeinzelError: If they can't be read now.
        """
        own = self._all_own()
        if connection.shares == "everything":
            return own
        handed = self.store.handed(connection.id, "note")
        for missing in handed - own.keys():
            # Another note may get this name some day; that one nobody has handed over.
            if self._own is not None and self._own.gone(missing):
                self.store.hand_over(connection.id, "note", missing, on=False)
        return {path: note for path, note in own.items() if path in handed}

    def all_notes(self, connection: Connection) -> str | None:
        """The same in one hash; None when they can't be read now."""
        try:
            told = digest(self.notes(connection).values())
        except HeinzelError as exc:
            self._unread = str(exc)
            return None
        self._unread = ""
        return told

    def text(self, note: NoteName) -> str | None:
        """What stands in one of them."""
        return self._own.text(note) if self._own is not None else None

    def _copies(self, connection: Connection) -> Copies:
        return Copies(self._notes_root(), connection.folder)

    def take(self, connection: Connection, record: Record) -> Taken:
        """Keep a record from there, once for each id."""
        with self.as_owner(connection.id):
            return self._cargo.take(connection, record)

    def move(self, connection: Connection, asked: MoveAsk) -> MoveWord:
        """What this workspace says about a Heinzel that moves; whoever wants to come is fetched at once."""
        if self._moves is None:
            return MoveWord(word="never", why="No Heinzel can move here")
        if not self.store.allows(connection, "heinzels"):  # what began before still ends
            no = MoveWord(word="never", why=f"On {self.name} it is switched off that Heinzels move there")
            if asked.step == "offer":
                return no
            if asked.step == "settle" and not self._moves.knows(asked.move):
                self._moves.answer(connection, asked.model_copy(update={"step": "end"}))  # that word lasts
                return no
        word = self._moves.answer(connection, asked)
        if asked.step == "offer" and word.word == "wait":
            self.rounds.heard(connection.id, None)
        return word

    def can_move_to(self, connection: str) -> bool:
        """Whether that workspace said that a Heinzel can move there."""
        return connection in self._visits.take_heinzels

    def lets_move(self, connection: Connection) -> bool:
        """Whether a Heinzel can move between this workspace and that one, as far as this side says."""
        return self._moves is not None and self.store.allows(connection, "heinzels")

    def behind(self, connection: Connection) -> list[Behind]:
        """The other Macs that get the skills of this one."""
        return self._visits.told_behind(connection)

    def _new_macs(self, connection: Connection, new: list[str]) -> None:
        """One line for the person: which Macs have the same skills from now on."""
        others = [name for name in new if name != self.name]
        if not others or self._tell is None:
            return
        with self.as_owner(connection.id):
            self._tell(
                f"Skills are the same on {in_words([self.name, *others[:-1]])} and {others[-1]}",
                "One that arrives is off until your yes on that computer. Settings, Workspaces has the switch.",
                f"skills-with-{connection.id}-{'-'.join(others)}",
            )

    def visited(self, connection: Connection, hello: Hello) -> None:
        """That workspace spoke by itself."""
        self.rounds.heard(connection.id, hello)

    def ended(self, connection: Connection) -> None:
        """The other side cut it: here it stands as ended until the person has seen it."""
        self._keys.drop(connection.id)
        if connection.joined and self.store.can_have_copies(connection):
            self.store.part(connection, self._clock())
        self.store.change(connection.id, "asks", "asked", "joined", state="ended", there=0, until=None)
        self.store.kept_no_more(connection.id)  # what waited for it never goes
        with self.as_owner(connection.id):
            self._cargo.given_up(connection, f"{connection.name} cut the connection")
        if self._moves is not None:
            self._moves.cut(connection.id)


def _shown(connection: Connection) -> str:
    """Names what a press on this connection means."""
    one = connection
    told = [one.id, one.state, one.name, one.address, one.shares, one.peer_key]
    return hashlib.sha256(json.dumps(told).encode()).hexdigest()[:32]


__all__ = ["Between", "Crew", "Page", "read_code"]
