"""The hands of a Heinzel: `run` starts commands on this Mac, `processes` looks at them and stops them (ADR 0224).

Every turn has them unless `heinzel_hands` is switched off, a run of a job as well. What a command may use, the person's
wishes and what the turn has read so far decide (`_commands`). What a command prints may be a stranger's words: then the
turn is marked before the model hears it, as after a page or a file (ADR 0193).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._came_through",
    "heinzel.modules.heinzel._command_kept",
    "heinzel.modules.heinzel._command_others",
    "heinzel.modules.heinzel._command_start",
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._connected_heard",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._done_work",
    "heinzel.modules.heinzel._instruction_place",
    "heinzel.modules.heinzel._space_record",
    "heinzel.modules.heinzel._turn_stop",
    "heinzel.modules.heinzel._two_places",
]

import contextlib
from collections.abc import Callable, Iterator
from functools import partial
from typing import TYPE_CHECKING, Any, Final, Literal, override

from pydantic import Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel import _command_card as card
from heinzel.modules.heinzel import _command_words as words
from heinzel.modules.heinzel._came_through import is_from_elsewhere
from heinzel.modules.heinzel._command_kept import is_packed
from heinzel.modules.heinzel._command_models import (
    AT_ONCE,
    MINUTES,
    MOST_MINUTES,
    OF_ONE,
    WAIT,
    Asked,
    Row,
    spent,
)
from heinzel.modules.heinzel._command_others import BEGINS, others, stop_other
from heinzel.modules.heinzel._command_start import programs
from heinzel.modules.heinzel._commands import Commands, Known, Running, Turn
from heinzel.modules.heinzel._connected_heard import FROM_FILES
from heinzel.modules.heinzel._data_journal import READ, note_read, note_stranger
from heinzel.modules.heinzel._data_journal import STRANGER as OUTSIDE
from heinzel.modules.heinzel._done_work import state_of
from heinzel.modules.heinzel._instruction_place import Place
from heinzel.modules.heinzel._message_tools import TalkTools
from heinzel.modules.heinzel._space_record import GIVEN, STRANGER
from heinzel.modules.heinzel._turn_stop import StopWatch
from heinzel.modules.heinzel._two_places import theirs
from heinzel.spec._model import BaseModel
from heinzel.spec._untrusted import framed

if TYPE_CHECKING:
    from collections.abc import Mapping

    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

RUN: Final = "run"
PROCESSES: Final = "processes"
_PRINTED: Final = "command"
_LINES: Final = 400
"""The most lines of one look into an output."""


_OFF: Final = (
    "Commands are switched off on this Mac. Say so in a sentence when you are asked for one, and also when one "
    "would do at once what you can't or what takes you many steps, such as counting or changing something in all notes "
    "or files. Say then where your person can switch them on: in hz's Settings, page “Heinzels”, the switch “Commands "
    "on this Mac”; and offer what you can do without. Only they switch it on: never offer to do it, and don't send "
    "them to a terminal instead. "
)


class _Run(BaseModel):
    commands: list[Asked] = Field(min_length=1, max_length=AT_ONCE)


class _Processes(BaseModel):
    do: Literal["look", "stop"] = "look"
    id: str = Field(default="", max_length=20)
    from_line: int = Field(default=0, ge=0)


class HandTools(TalkTools):
    """The tools of a turn with the two for commands, where a Heinzel has them."""

    def __init__(self, crud: "SessionCrud", session: str, kernel: "Kernel | None", *args: Any, **kwargs: Any) -> None:  # noqa: ANN401 - what `TalkTools` takes
        """The same as for `JobTools`."""
        super().__init__(crud, session, kernel, *args, **kwargs)
        self._hands: Commands | None = None
        self.changed: list[str] = []
        """The files that are different since the last call of `run`, for the record of the turn."""
        self.went: dict[str, JsonValue] = {}
        """How that call went, for the same record: how many failed, never began or were stopped, and what waits."""
        self.says = ""
        """What the turn is told about commands beside its tools: only where the person could switch them on."""
        self._mac = kernel
        self._helpers = partial(others, kernel, session) if kernel is not None else list[Row]
        if kernel is not None and Commands.able(kernel, crud):
            self._hands = Commands(kernel, crud, session)
        elif kernel is not None and Commands.possible(kernel, crud):
            self.says = _OFF

    def written_elsewhere(self) -> None:
        """The message of this turn was written at another computer (ADR 0243): it has no commands."""
        self._hands = None

    @property
    def hands(self) -> Commands | None:
        """The commands of this turn, with what `sets` gave them; None where it runs none."""
        return self._hands

    def sets(self, words: "Mapping[str, str]") -> None:
        """Give every command of this turn these words of the environment: those of a job, in its runs."""
        if self._hands is not None and self._mac is not None:
            self._hands = Commands(self._mac, self._journal.crud, self._session, words)

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        return super().names | (frozenset({RUN, PROCESSES}) if self._hands is not None else frozenset[str]())

    @override
    def schemas(self) -> "list[dict[str, JsonValue]]":
        """How the model sees them."""
        if self._hands is None:
            return super().schemas()
        return [*super().schemas(), *_schemas(sorted(programs()), online=Commands.online())]

    @override
    def _do(self, name: str, arguments: "dict[str, JsonValue]") -> str:
        if self._hands is None or name not in {RUN, PROCESSES}:
            return super()._do(name, arguments)
        if name == RUN:
            return self._start(self._hands, _Run.model_validate(arguments).commands)
        return self._look(self._hands, _Processes.model_validate(arguments))

    # run --------------------------------------------------------------------------------------------------------------

    def _begins_in(self, arguments: "dict[str, JsonValue]") -> Iterator[Place]:
        """Where in folders of its person the commands of this call begin.

        Yields:
            Each such place; one where a command may not begin the call itself refuses.
        """
        if self._hands is None or self._as_it_stands().watched is not True:
            return  # a folder of the person's is closed to it
        for each in _Run.model_validate(arguments).commands:
            with contextlib.suppress(HeinzelError):
                if (place := self._hands.places.begins_at(each.folder)) is not None:
                    yield place

    def _start(self, hands: Commands, asked: list[Asked]) -> str:
        self.changed, self.went = [], {}
        started, cards = hands.start(asked, self._as_it_stands()), 0
        for each in started:
            if each.asks and not self._run and self._mac is not None:
                with contextlib.suppress(HeinzelError):  # without a card it hears why it may not
                    each.problem = card.leave(self._mac, self._session, each.asked)
                    cards += 1
        stopped = hands.wait(started, self._stops())
        if wrong := sum(_went_wrong(each) for each in started) - cards:
            self.went["wrong"] = wrong
        if missing := sum(each.about is None for each in started) - cards:
            self.went["not_begun"] = missing
        if halted := sum(each.ended is not None and state_of(each.ended) == "stopped" for each in started):
            self.went["stopped"] = halted
        if cards == len(started):
            self.went["proposed"] = True
        self.changed = list(dict.fromkeys(change.path for each in started for change in each.changes))
        self._mark([each for each in started if each.about is not None and each.ended is not None])
        room = words.HEARD // max(1, len(started))
        said = [self._told(hands, each, room) for each in started]
        if stopped:
            said.insert(0, "Your person pressed Stop, so hz ended the commands this answer waited for.")
        if files := words.changed([change for each in started for change in each.changes]):
            said.append(files)
        if hidden := max((each.hidden for each in started), default=0):
            said.append(
                f"{hidden} files or notes that may hold a stranger's words, or your person's private data, were closed "
                "to these commands. If you need them, run it again with `marked: true`."
            )
        return "\n\n".join(said)

    @staticmethod
    def _told(hands: Commands, one: Running, room: int) -> str:
        about = one.about
        if about is None:
            return f"“{one.asked.name}”: {'' if one.problem.startswith('Not run') else 'not started. '}{one.problem}."
        if one.ended is not None:
            said = words.ended(about, one.ended, hands.printed(about), room)
            return f"{said}\n{one.problem}." if one.problem else said
        why = "" if one.asked.background else f"It takes longer than {spent(WAIT)}, so it goes on without you waiting. "
        return (
            f"“{about.name}” ({about.id}): runs in the background, at most {spent(about.minutes * 60)}. {why}hz wakes "
            "you in this chat when it ends. Don't wait for it and don't look again and again: finish your answer now "
            "and say that you will write when it is done."
        )

    def _stops(self) -> Callable[[], bool]:
        """Whether the person ended this answer meanwhile; nobody can in a run of a job."""
        if self._run or not self._turn:
            return lambda: False
        return StopWatch(self._journal.crud.repository, self._session, self._turn).wanted

    # What the turn has read -------------------------------------------------------------------------------------------

    def _as_it_stands(self) -> Turn:
        watched = not self._run and self._rights is not None and self._rights.attended
        heard = 0 if not self._heard_others() else GIVEN if self._only_what_was_given() else STRANGER
        return Turn(self._turn or "", watched=watched, heard=heard, read=self._read_data(), waits=self.from_elsewhere)

    def _only_what_was_given(self) -> bool:
        """Whether every foreign word of this chat came in a file or folder its person gave it."""
        try:
            events = self._journal.crud.repository.control_read(self._session).events
        except (HeinzelError, OSError):
            return False
        read = {str(event.data.get("kind")) for event in events if event.kind == READ}
        heard = {
            str(event.data.get("where")) for event in events if event.kind == OUTSIDE and not is_from_elsewhere(event)
        }
        return bool(read | heard) and read <= {"documents", "heard"} and heard <= {FROM_FILES, "heard"}

    def _mark(self, ended: "list[Running] | list[Known]") -> None:
        """Mark this turn for what the model hears next, if a stranger may have written it."""
        abouts = [each.about for each in ended if each.about is not None and each.about.outside]
        if not abouts:
            return
        self._heard(FROM_FILES if all(about.outside == GIVEN for about in abouts) else _PRINTED)
        if any(about.read for about in abouts):
            if self._rights is not None:
                self._rights.note_read("documents")
            elif self._turn:
                note_read(self._journal.crud.repository, self._session, self._turn, "documents")

    def _heard(self, where: str) -> None:
        self.hears_a_stranger()
        if self._rights is not None:
            self._rights.note_stranger(where)
        elif self._turn:
            note_stranger(self._journal.crud.repository, self._session, self._turn, where)

    # processes --------------------------------------------------------------------------------------------------------

    def _look(self, hands: Commands, wanted: _Processes) -> str:
        if wanted.do == "stop":
            return self._stop(hands, wanted.id)
        if wanted.id:
            return self._one(hands, wanted)
        hands.settle()
        rows = [
            (each.about.started, each.ended is None, each.about.name, each.about.id, each.ended and each.ended.words())
            for each in hands.all()
        ]
        helpers = self._helpers()
        if any(row.outside for row in helpers):
            self._heard(_PRINTED)
        rows += [(row.started, row.state == "running", row.name, row.id, row.words) for row in helpers]
        if not rows:
            return "You have run no command in the last seven days."
        rows.sort(key=lambda row: (row[1], row[0]), reverse=True)
        going = sum(runs for _, runs, *_ in rows)
        said = [f"{going} of yours run now." if going else "None of yours runs now."]
        said += [
            f"- “{name}” ({which}), begun {theirs(began):%d %b %H:%M}: {'runs' if runs else ended}"
            for began, runs, name, which, ended in rows[:20]
        ]
        return "\n".join(said)

    def _one(self, hands: Commands, wanted: _Processes) -> str:
        if wanted.id.startswith(BEGINS):
            return self._helper(wanted.id)
        known, place, (text, first, more) = hands.heard(
            hands.get(wanted.id), lambda place: words.lines_of(place, wanted.from_line, _LINES, words.HEARD)
        )
        self._mark([known])
        if known.ended is not None:
            hands.tell(known.about.id)  # it hears of the end now, and need not be woken for it
        state = known.ended.words() if known.ended is not None else "still runs"
        said = [f"“{known.about.name}” ({known.about.id}): {state}."]
        if text.strip():
            said += [f"From line {first} on:", framed(text, "command-output")]
            said += ["More lines follow; go on with `from_line`."] if more else []
        else:
            said.append("It has printed nothing there.")
        said.append(f"All of it is in {place}{', packed: search it with rg -z' if is_packed(place) else ''}.")
        return "\n".join(said)

    def _helper(self, name: str) -> str:
        row = next((each for each in self._helpers() if each.id == name), None)
        if row is None:
            msg = f"You have no helper {name}; `processes` without an id lists yours"
            raise HeinzelError(msg)
        if row.outside:
            self._heard(_PRINTED)
        said = f"“{row.name}” ({row.id}): {row.words or 'still works'}."
        return f"{said}\nThe last it said:\n{framed(row.last, 'helper-said')}" if row.last else said

    def _ends_helper(self, name: str) -> str:
        return stop_other(self._mac, self._session, name) if self._mac is not None else "is not here"

    def _stop(self, hands: Commands, command: str) -> str:
        helpers = [row for row in self._helpers() if row.state == "running" and command in {"", row.id}]
        said = [f"“{row.name}” ({row.id}): {self._ends_helper(row.id)}." for row in helpers]
        if command.startswith(BEGINS):
            return said[0] if said else self._helper(command)
        going = [each for each in hands.all() if each.ended is None and command in {"", each.about.id}]
        if command and not going:
            known = hands.get(command)
            return f"“{known.about.name}” had ended before: {known.ended.words() if known.ended else 'over'}."
        if not going and not said:
            return "None of your commands runs, so there was nothing to stop."
        for each in going:
            hands.tell(each.about.id)  # this answer says it
            said.append(f"“{each.about.name}” ({each.about.id}): {hands.stop(each.about.id).words()}.")
        said.append(words.changed([change for each in going for change in hands.note(each.about)]))
        return "\n".join(filter(None, said))


def _went_wrong(one: Running) -> bool:
    """Whether it did not start, or ended badly; one its person stopped did not."""
    return one.about is None or (one.ended is not None and state_of(one.ended) not in {"done", "stopped"})


def _schemas(programs: list[str], *, online: bool) -> "list[dict[str, JsonValue]]":
    def some(kind: str, said: str, **more: JsonValue) -> JsonValue:
        return {"type": kind, "description": said, **more}

    takes: dict[str, JsonValue] = {
        "name": some("string", "What it does, in a few plain words your person sees.", maxLength=80),
        "command": some("string", "The line for bash."),
        "folder": some(
            "string",
            "Where it begins: empty for `Files`, a folder in it, or a folder your person gave you with its whole "
            "path. Only a command that begins in a given folder can use that folder.",
        ),
        "background": some("boolean", "true: don't wait for it; hz wakes you when it ends."),
        "marked": some(
            "boolean",
            "true: it also sees files and notes that may hold a stranger's words or private data.",
        ),
        "minutes": some(
            "integer",
            f"How long it may take at most; {MINUTES} if you say nothing.",
            minimum=1,
            maximum=MOST_MINUTES,
        ),
    }
    if online:
        takes["network"] = some(
            "boolean",
            "true: it reaches web servers, and no notes, no given folder, nothing `marked`. Else it has none.",
        )
    command = _object(takes, "name", "command")
    many: JsonValue = {"type": "array", "minItems": 1, "maxItems": AT_ONCE, "items": command}
    return [
        {
            "name": RUN,
            "description": (
                f"Run commands on this Mac: bash with {', '.join(programs)}. Put everything that need not wait for "
                f"something else into one call, up to {AT_ONCE} commands: they run side by side, and each gets its own "
                f"answer. A command begins in $FILES, the folder all Heinzels share with their person; it may change "
                "what is there and read the notes in $NOTES, and sees nothing else of this Mac"
                f"{'' if online else ' and no network'}. For what takes longer "
                f"than a minute say `background: true` and finish your answer; at most {OF_ONE} of yours run there. "
                "Change notes with their own tools, never with a command."
            ),
            "schema": _object({"commands": many}, "commands"),
        },
        {
            "name": PROCESSES,
            "description": (
                "Look at your commands: without an id all of them, with an id what that one has printed. Or stop one, "
                "or without an id all that still run, with everything they started."
            ),
            "schema": _object(
                {
                    "do": {"type": "string", "enum": ["look", "stop"]},
                    "id": some("string", "Such as c-7k2m9q4d1x; empty: all of yours."),
                    "from_line": some("integer", "With an id: from which line on; 0 for the newest lines.", minimum=0),
                }
            ),
        },
    ]


def _object(properties: dict[str, JsonValue], *required: str) -> JsonValue:
    said: dict[str, JsonValue] = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        said["required"] = [*required]
    return said


__all__ = ["PROCESSES", "RUN", "HandTools"]
