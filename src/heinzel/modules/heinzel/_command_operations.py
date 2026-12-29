"""What a person sees of the commands of their Heinzels, and stops; who changed which shared file, and undoing it.

Only the person uses these, never an agent (ADR 0224). A command, its name and what it prints are a model's and a
program's words: the page shows them as plain text.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._command_others",
    "heinzel.modules.heinzel._command_switch",
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._done_work",
    "heinzel.modules.heinzel._helper_record",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._space_record",
]

from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Final, Literal

from pydantic import Field

from heinzel import CatchUp, CurrentUser, HeinzelError, JobLet, Kernel, Module
from heinzel.modules.heinzel._command_models import MINUTES, MOST_MINUTES, Asked, Ended, How, Row, State
from heinzel.modules.heinzel._command_others import BEGINS, others, stop_other
from heinzel.modules.heinzel._command_switch import switched_off
from heinzel.modules.heinzel._commands import FLAG, Commands, Known, Turn
from heinzel.modules.heinzel._done_hidden import hidden
from heinzel.modules.heinzel._done_work import last_lines, newest_line
from heinzel.modules.heinzel._helper_record import helpers_in
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._space_record import YOU, Change
from heinzel.services.core._heinzel_news import tell as told
from heinzel.spec._model import BaseModel

HEADS: Final = frozenset({"web"})
Whose = Annotated[SessionId | None, Field(description="Which Heinzel; empty: all of yours.")]
One = Annotated[SessionId, Field(description="Which Heinzel.")]
_STATES: Final[dict[How, State]] = {
    "time": "ended-by-hz",
    "too-much": "ended-by-hz",
    "full": "ended-by-hz",
    "memory": "ended-by-hz",
    "stopped": "stopped",
    "retired": "stopped",
    "moved": "stopped",
    "off": "stopped",
    "offline": "stopped",
    "restarted": "cut-off",
}
_NEWEST: Final = 20
_LINE: Final = 300
_NONE: Final = "Heinzels run no commands here"
_OFF: Final = "Commands are switched off; you switch them on in Settings, Heinzels"
_UNREAD: Final = "hz can't read its settings, so it starts no command until you have corrected them"


class CommandView(BaseModel):
    """One command of a Heinzel, or a helper it has sent."""

    kind: Literal["command", "helper"] = Field(
        default="command", description="A command, or a helper the Heinzel has sent."
    )
    id: str = Field(description="Its number, to stop it or to read what it printed.")
    session_id: str = Field(description="The Heinzel it belongs to.")
    heinzel: str = Field(description="What you call this Heinzel.")
    name: str = Field(description="What it does, in the Heinzel's words.")
    command: str = Field(default="", description="The line itself; empty for a helper.")
    folder: str = Field(default="", description="Where it began.")
    state: State = Field(description="Whether it runs, and else how it ended.")
    background: bool = Field(default=True, description="Whether no answer waits for it.")
    network: bool = Field(default=False, description="Whether it may use the network.")
    started: datetime = Field(description="When it began.")
    until: datetime = Field(description="When hz ends it at the latest.")
    ended: datetime | None = Field(default=None, description="When it ended; none while it runs.")
    words: str = Field(default="", description="How it ended, in one line.")
    last: str = Field(default="", description="The last line it printed.")


class CommandList(BaseModel):
    """What runs, and what ran in the last seven days."""

    able: bool = Field(description="Whether Heinzels run commands here.")
    why: str = Field(default="", description="Why not.")
    running: list[CommandView] = Field(default_factory=list[CommandView], description="What runs now.")
    ended: list[CommandView] = Field(default_factory=list[CommandView], description="What has ended, the newest first.")


class CommandPrinted(BaseModel):
    """The newest lines a command has printed."""

    id: str = Field(description="The command.")
    text: str = Field(description="What it printed.")
    whole: bool = Field(description="Whether that is all.")
    outside: bool = Field(description="Whether it may hold a stranger's words.")


class ChangedBy(BaseModel):
    """The command that may have changed a file."""

    session_id: str = Field(description="The Heinzel.")
    heinzel: str = Field(description="What the Heinzel is called.")
    command: str = Field(description="What the command is called.")


class SpaceChange(BaseModel):
    """One file in the shared folder that became another one."""

    number: int = Field(description="The number of the change, to bring back what was before it.")
    at: datetime = Field(description="When.")
    what: Literal["made", "changed", "removed"] = Field(description="What happened to the file.")
    path: str = Field(description="Where the file is, seen from the folder.")
    size: int | None = Field(description="How many bytes it has now; none when it is gone.")
    who: list[ChangedBy] = Field(description="The Heinzels at work then; empty: you, or another program.")
    can_restore: bool = Field(description="Whether what was before can be brought back.")
    outside: bool = Field(description="Whether it may hold a stranger's words.")


class SpaceChanges(BaseModel):
    """What was changed in the shared folder, the newest first; what a file was before is kept for 30 days."""

    folder: str = Field(description="The shared folder.")
    changes: list[SpaceChange] = Field(description="The changes, the newest first.")


class _Names:
    """What the person calls each Heinzel, looked up once."""

    def __init__(self, crud: SessionCrud) -> None:
        self._crud, self._known = crud, dict[str, str]()

    def __call__(self, session: str) -> str:
        if not session:
            return "A Heinzel whose chat was deleted"
        if session not in self._known:
            try:
                self._known[session] = self._crud.snapshot(session, limit=1).name
            except HeinzelError:
                self._known[session] = "A Heinzel"
        return self._known[session]


def _hands(kernel: Kernel, crud: SessionCrud, current: CurrentUser, session: str, *, starts: bool = False) -> Commands:
    """The commands of one Heinzel, for its person. What ran is seen and ended also when they are switched off.

    Raises:
        HeinzelError: If somebody else asks, or there are no commands here.
    """
    _person_only(current)
    if not (Commands.able(kernel, crud) if starts else Commands.its_owners(kernel, crud)):
        raise HeinzelError(_why_none(kernel, crud))
    return Commands(kernel, crud, session)


def _why_none(kernel: Kernel, crud: SessionCrud) -> str:
    """Why no command runs here: only where one could, the switch is named."""
    if not Commands.possible(kernel, crud):
        return _NONE
    return _OFF if switched_off(FLAG) else _UNREAD


def _person_only(current: CurrentUser) -> None:
    from heinzel.modules.heinzel._job_operations import owner_only  # noqa: PLC0415 - an hz in the middle of its update lacks it

    try:
        owner_only(current)
    except HeinzelError:
        msg = "Only you see and stop what your Heinzels run, and no agent does it for you"
        raise HeinzelError(msg) from None


def _state(ended: Ended | None) -> State:
    if ended is None:
        return "running"
    return _STATES.get(ended.how, "done" if ended.well else "failed")


def _view(hands: Commands, known: Known, name: str) -> CommandView:
    about, ended = known.about, known.ended
    return CommandView(
        id=about.id,
        session_id=about.session,
        heinzel=name,
        name=hidden(about.name),
        command=hidden(about.command),
        folder=about.folder,
        state=_state(ended),
        background=known.later,
        network=about.network,
        started=about.started,
        until=about.started + timedelta(minutes=about.minutes),
        ended=datetime.fromtimestamp(ended.at, UTC) if ended is not None else None,
        words=ended.words() if ended is not None else "",
        last=newest_line(hands.printed(about))[:_LINE],
    )


def _helper(row: Row, name: str, waited: frozenset[str]) -> CommandView:
    return CommandView(
        kind="helper",
        id=row.id,
        session_id=row.session,
        heinzel=name,
        name=hidden(row.name),
        state=row.state,
        background=row.id not in waited,
        started=row.started,
        until=row.until,
        ended=row.ended,
        words=row.words,
        last=hidden(row.last)[:_LINE],
    )


def _waited(crud: SessionCrud, rows: Collection[Row]) -> frozenset[str]:
    """Those of the helpers at work that an answer waits for."""
    read = crud.repository.control_read
    at_work = {row.session for row in rows if row.state == "running"}
    return frozenset(
        helper.id for each in at_work for helper in helpers_in(read(each).events, each).values() if helper.wait
    )


def _listed(kernel: Kernel, crud: SessionCrud, session: str | None) -> CommandList:
    able, names = Commands.able(kernel, crud), _Names(crud)
    anybody = Commands(kernel, crud, session or "")
    seen = Commands.its_owners(kernel, crud)
    if seen:
        anybody.settle()  # that also ends what still runs when commands were switched off
    known = (anybody.all() if session else anybody.everybodys()) if seen else []
    known = [each for each in known if not each.is_old()]
    known = sorted(known, key=lambda each: each.about.started, reverse=True)
    over = [each for each in known if each.ended is not None][:_NEWEST]
    helpers = others(kernel, session)
    waited = _waited(crud, helpers)
    views = [
        *(
            _view(Commands(kernel, crud, each.about.session), each, names(each.about.session))
            for each in [*(each for each in known if each.ended is None), *over]
        ),
        *(_helper(row, names(row.session), waited) for row in helpers),
    ]
    views.sort(key=lambda each: each.started, reverse=True)
    return CommandList(
        able=able,
        why="" if able else f"{_why_none(kernel, crud)}.",
        running=[each for each in views if each.state == "running"],
        ended=[each for each in views if each.state != "running"][:_NEWEST],
    )


def changes_kept(kernel: Kernel, crud: SessionCrud) -> bool:
    """Whether hz keeps here what Heinzels did to files; also while commands and files are switched off."""
    return Commands.its_owners(kernel, crud)


def given_place(hands: Commands, folder: str, made: Collection[str] = ()) -> Path:
    """A folder of its person in which this Heinzel could change something; `made`: those hz's own tools changed.

    Raises:
        HeinzelError: If there is none of that name: hz makes no path from what a page sends.
    """
    for each in [*hands.all(), *hands.old()]:
        if each.about.given and each.about.given == folder:
            return Path(each.about.given)
    if folder in made:
        return Path(folder)
    msg = "This Heinzel has changed nothing in such a folder"
    raise HeinzelError(msg)


def _restore(kernel: Kernel, crud: SessionCrud, session: str, number: int, folder: str | None) -> None:
    """Bring back what a file was before a change, also one that hz's own tools made.

    Raises:
        HeinzelError: If hz notes no changes here, or this Heinzel has changed nothing in that folder.
    """
    from heinzel.modules.heinzel._made_files import MadeThings  # noqa: PLC0415 - as above

    if not changes_kept(kernel, crud):
        raise HeinzelError(_NONE)
    hands, place = Commands(kernel, crud, session), None
    if folder:
        lines = MadeThings(crud, session).lines().values() if session else ()
        place = given_place(hands, folder, {each.line.folder for its in lines for each in its})
    hands.restore(number, place)


def _stop(hands: Commands, kernel: Kernel, session: str, which: str) -> None:
    """End one of what a Heinzel runs, or all: its commands and its helpers."""
    for each in hands.all():
        if each.ended is None and which in {"", each.about.id}:
            hands.stop(each.about.id)
    if not which or which.startswith(BEGINS):
        for row in others(kernel, session):
            if row.state == "running" and which in {"", row.id}:
                stop_other(kernel, session, row.id)


def _changes(kernel: Kernel, crud: SessionCrud, session: str | None, limit: int) -> SpaceChanges:
    hands, names = Commands(kernel, crud, session or ""), _Names(crud)

    def shown(change: Change) -> SpaceChange:
        return SpaceChange(
            number=change.number,
            at=datetime.fromtimestamp(change.at, UTC),
            what=change.what,
            path=change.path,
            size=change.size,
            who=[
                ChangedBy(session_id=by.session, heinzel=names(by.session), command=by.name)
                for by in change.whose
                if by.session != YOU
            ],
            can_restore=change.before,
            outside=change.outside > 0,
        )

    found = hands.record().changes(limit if session is None else 500)
    mine = [each for each in found if session is None or any(by.session == session for by in each.whose)]
    return SpaceChanges(folder=str(hands.files()), changes=[shown(each) for each in mine[:limit]])


def register_command_operations(module: Module) -> None:
    """Declare what a person sees of the commands, and what they can undo."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def commands(kernel: Kernel, service: SessionCrud, current: CurrentUser, session_id: Whose = None) -> CommandList:
        """List what your Heinzels run on this Mac now, and what they ran in the last seven days."""
        _person_only(current)
        return _listed(kernel, service, session_id)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def command_stop(
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        session_id: One,
        command: Annotated[str, Field(max_length=20, description="Which one; empty: all it runs.")] = "",
    ) -> CommandList:
        """Stop a command of a Heinzel with everything it started, or all of them."""
        if command.startswith(BEGINS):  # a helper runs where commands are off as well
            _person_only(current)
            stop_other(kernel, session_id, command)
            return _listed(kernel, service, session_id)
        _stop(_hands(kernel, service, current, session_id), kernel, session_id, command)
        return _listed(kernel, service, session_id)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def run_command(  # noqa: PLR0913, PLR0917 - all that stands on the card, and nothing else, decides what runs
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        session_id: One,
        name: Annotated[str, Field(min_length=1, max_length=80, description="What it is for.")],
        command: Annotated[str, Field(min_length=1, max_length=20_000, description="The command, for bash.")],
        folder: Annotated[str, Field(max_length=1000, description="Where it begins; empty: the shared files.")] = "",
        minutes: Annotated[int, Field(ge=1, le=MOST_MINUTES, description="When hz ends it at the latest.")] = MINUTES,
        network: Annotated[bool, Field(description="Whether it has the network.")] = False,
        marked: Annotated[bool, Field(description="Whether it sees what may hold a stranger's words.")] = False,
    ) -> str:
        """Run a command on this Mac in the background; its Heinzel hears what comes out.

        Raises:
            HeinzelError: If it can't start.
        """
        asked = Asked(
            name=name,
            command=command,
            folder=folder,
            minutes=minutes,
            network=network,
            marked=marked,
            background=True,
        )
        [one] = _hands(kernel, service, current, session_id, starts=True).start(
            [asked], Turn(watched=True, agreed=True)
        )
        if one.about is None:
            raise HeinzelError(one.problem)
        return one.about.id

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def command_printed(
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        session_id: One,
        command: Annotated[str, Field(max_length=20, description="Which one.")],
    ) -> CommandPrinted:
        """Show the newest lines a command of a Heinzel has printed."""
        hands = _hands(kernel, service, current, session_id)
        about = hands.get(command).about
        text, first = last_lines(hands.printed(about))
        return CommandPrinted(id=about.id, text=text, whole=first == 1, outside=about.outside > 0)

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def space_changes(
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        session_id: Whose = None,
        limit: Annotated[int, Field(ge=1, le=500, description="How many at most.")] = 100,
    ) -> SpaceChanges:
        """List which files in the shared folder were changed, when and by which Heinzel, since the first day."""
        _hands(kernel, service, current, session_id or "")
        return _changes(kernel, service, session_id, limit)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def space_restore(  # noqa: PLR0913, PLR0917 - which change, and in which folder
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        number: Annotated[int, Field(ge=1, description="Which change, as `space-changes` numbers it.")],
        session_id: Whose = None,
        folder: Annotated[
            str | None, Field(max_length=2000, description="A folder you gave this Heinzel, for a file in there.")
        ] = None,
    ) -> SpaceChanges:
        """Bring back what a shared file was before a change; what is there now is kept as well."""
        _person_only(current)
        _restore(kernel, service, session_id or "", number, folder)
        told(current.directory.parent, "", "notes")  # a file of the shared folder may be one of them
        return _changes(kernel, service, None, 100)


def command_jobs(kernel: Kernel, crud: SessionCrud) -> list[JobLet]:
    """The look at what was left behind, every minute while a command runs, waits to be told or is to be packed."""
    if not Commands.its_owners(kernel, crud):
        return []  # else also while they are switched off: what still runs then is ended
    if all(each.ended and not each.is_old() for each in Commands(kernel, crud, "").everybodys()):
        from heinzel.modules.heinzel._command_ended import untold  # noqa: PLC0415 - only once all have ended

        if not untold(kernel, crud):
            return []

    def tidy() -> dict[str, int]:
        from heinzel.modules.heinzel._command_ended import tell_cut_off  # noqa: PLC0415 - only for those cut off

        hands = Commands(kernel, crud, "")
        cut = hands.settle()
        tell_cut_off(kernel, crud, cut)
        return {"cut_off": len(cut), "packed": hands.pack()}

    return [
        JobLet(
            name="commands-tidy",
            func=tidy,
            summary="End what a Heinzel's command left behind, and pack what old ones printed",
            schedule="* * * * *",
            timeout=timedelta(minutes=5),
            retries=0,
            catch_up=CatchUp.LATEST,
        )
    ]


__all__ = ["command_jobs", "given_place", "register_command_operations"]
