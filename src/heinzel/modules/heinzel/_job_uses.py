"""What a Heinzel asks to use by itself: kinds of data and places, how a tool of the chat takes it, what hz finds there.

It names the tools a job needs at a place, and hz looks whether they are there before a card promises anything
(ADR 0197).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_answers",
    "heinzel.modules.heinzel._job_person",
    "heinzel.modules.heinzel._job_places",
    "heinzel.modules.heinzel._job_reads",
]

from typing import TYPE_CHECKING, Final, get_args

from pydantic import ConfigDict, Field, JsonValue

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._job_answers import MAIL_ANSWERS, can_answer
from heinzel.modules.heinzel._job_models import Access, DataWord, May, MayFolder, MayRead
from heinzel.modules.heinzel._job_person import folders_here
from heinzel.modules.heinzel._job_place_models import MayTools, PlaceId
from heinzel.modules.heinzel._job_places import HZ, places, tool_words
from heinzel.modules.heinzel._job_reads import readable
from heinzel.spec._model import BaseModel
from heinzel.spec._untrusted import framed

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from heinzel.modules.heinzel._job_journal import JobJournal
    from heinzel.modules.heinzel._session_crud import SessionCrud

_FOUND: Final = 6000
_NAMED_PLACES: Final = 60
"""How many places a tool's schema names; `job_list` names every one."""
_BY_ITSELF: Final = (
    " A run has some tools by itself. They need no yes, so leave them out here and say in the job's task what to do: "
    "message_send, to a topic like #choir or another Heinzel, once the task names it; note_read and note_search, once "
    "there are notes; web_search and web_fetch, where this app has them."
)
FILLED_IN: Final = {"looks", "prepares", "stamp", "behind", "known"}
"""What hz writes on a card about a place, which its Heinzel need not hear of."""


_FOLDER: Final[dict[str, JsonValue]] = {
    "folder": {
        "type": "string",
        "description": "Only for work in one folder of this Mac: there it changes files, runs any command, reaches "
        "web servers and uses git with the person's sign-in, and asks nobody. The whole path, or one from `~/` on. If "
        "they mean a folder and you can't tell which, ask. With a folder it uses nothing else: leave out reads and "
        "tools.",
    },
    "rehearsal": {
        "type": "boolean",
        "description": "With a folder. true if they want to see first what it would do: each run then works in a copy, "
        "without network, and the folder stays as it is.",
    },
}


class _Place(BaseModel):
    model_config = ConfigDict(extra="forbid")

    place: PlaceId
    changes: bool = False
    uses: list[str] = Field(default_factory=list[str], max_length=20)
    """The tools the job needs there, as the model names them; `_only_what_is_there` looks whether they are."""


class Uses(BaseModel):
    """What the model names, as the arguments of a tool."""

    model_config = ConfigDict(extra="forbid")

    reads: list[DataWord] = Field(default_factory=list[DataWord])
    answers: bool = False
    tools: list[_Place] = Field(default_factory=list[_Place])
    folder: str = ""
    rehearsal: bool = False

    def access(self) -> list[May]:
        """The entries it names."""
        reads = dict.fromkeys(self.reads)
        if self.answers:
            reads["mail"] = None
        return [
            *(MayRead(data=kind, answers=self.answers and kind == "mail") for kind in reads),
            *(MayTools(place=each.place, changes=each.changes) for each in self.tools),
            *([MayFolder(folder=self.folder, rehearsal=self.rehearsal)] if self.folder else []),
        ]

    def needs(self) -> "dict[str, list[str]]":
        """The tools each place must have for it."""
        return {each.place: each.uses for each in self.tools}


def _places(here: "list[str]") -> JsonValue:
    """How a tool asks for the tools of a place: the places here by name, so that a job that needs one gets it."""
    named: dict[str, JsonValue] = {"type": "string"}
    more = ""
    if len(here) <= _NAMED_PLACES:
        named["enum"] = list(here)
    else:
        more = " job_list names them."
    changes: JsonValue = {
        "type": "boolean",
        "description": "true if it must also prepare changes there, like a reservation; each waits for their press.",
    }
    uses: JsonValue = {
        "type": "array",
        "items": {"type": "string"},
        "minItems": 1,
        "maxItems": 20,
        "description": "The tools of that place the job needs, by their names, like find_book. hz checks that they are "
        "there. If you don't know them, name the one you hope for, and hz answers with what there is.",
    }
    return {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {"place": named, "changes": changes, "uses": uses},
            "required": ["place", "uses"],
            "additionalProperties": False,
        },
        "description": "The places it must use by itself: hz, a plugin, or a server the person has set up. In its runs "
        "it reaches nothing else, no website and no app, and at a place it does only what a tool of that place does. "
        "Name each place the job needs; when none has a tool for it, make no card, and tell the person what can't be "
        "done and what can. What every run has by itself needs no place: writing to a topic or a Heinzel that the task "
        f"names, and reading notes.{more}",
    }


def _there(may: MayTools) -> str:
    """What a place can do, in one line; the names are its own words."""
    prepares = f" It changes: {', '.join(may.prepares) or 'nothing'}." if may.changes else ""
    return f"{may.name} looks up: {', '.join(may.looks) or 'nothing'}.{prepares}"


def found(access: Access) -> str:
    """What hz found at the places on a card, for the Heinzel that wrote it: it may have promised more."""
    here = [_there(may) for may in access.may if isinstance(may, MayTools)]
    if not here:
        return ""
    return (
        " This is all it can do at the places on the card. If the job needs more than that, say in your answer plainly "
        f"what it will not be able to do.\n{framed(chr(10).join(here)[:_FOUND])}"
    )


def _called(name: str) -> set[str]:
    """A tool's name in words, also without its place: a chat says mcp__library__find_book, place_tools find_book."""
    return {*tool_words([name, name.split("__", 2)[-1], name.rpartition("__")[2]])}


def by_itself(kernel: Kernel, crud: "SessionCrud", session: str, about: str) -> frozenset[str]:
    """The tools a run has without any yes, when its job says `about`: it is asked itself, so nothing is said twice."""
    from heinzel.modules.heinzel._skill_tools import RunSkillTools  # noqa: PLC0415 - it holds the tools of a whole run

    run = RunSkillTools(crud, session, kernel, run=True, turn="run", about=about)
    run.about = about
    return run.names


def needing_a_yes[U: Uses](
    asked: U, kernel: Kernel | None, journal: "JobJournal", session: str, about: str | None = None
) -> U:
    """`asked` without the tools of hz that a run has by itself: they are no right to give, and stand on no card.

    A job that named message_send was refused, and its person heard that no Heinzel can write to a topic.
    `about`: what a new job says; None for the jobs there are.

    Raises:
        HeinzelError: If the Heinzel asks for more and every run of its jobs has all of that.
    """
    if kernel is None or not any(each.place == HZ for each in asked.tools):
        return asked
    now = journal.standing(session)
    says = " ".join([now.role, *(f"{each.job.title} {each.job.task}" for each in now.jobs)]) if about is None else about
    own = {*tool_words(by_itself(kernel, journal.crud, session, says))}
    tools = list[_Place]()
    for each in asked.tools:
        left = [name for name in each.uses if not _called(name) & own] if each.place == HZ else each.uses
        if left or not each.uses:
            tools.append(each.model_copy(update={"uses": left}))
    needs = asked.model_copy(update={"tools": tools})
    if about is None and not needs.access():
        msg = "No card was made, for none is needed: every run of your job has that by itself. Say so in plain words"
        raise HeinzelError(msg)
    return needs


def only_what_is_there(access: Access, needs: "Mapping[str, Sequence[str]]") -> None:
    """See that each place has the tools the job needs, before a card promises anything.

    Raises:
        HeinzelError: If one has not, or changes are asked for and none of the tools changes anything.
    """
    for may in access.may:
        if not isinstance(may, MayTools) or may.place not in needs:
            continue
        wanted = [_called(name) for name in needs[may.place]]
        if not wanted or any(not each & {*may.looks, *may.prepares} for each in wanted):
            changing = "" if may.changes else " A tool that changes something is only there with `changes`."
            msg = (
                f"No card was made: name the tools the job needs at {may.place} in `uses`, and only such as are there."
                f"{changing} If none of them does what the job needs, propose nothing; tell the person what can't be "
                f"done, and what can.{_BY_ITSELF if may.place == HZ else ''}\n{framed(_there(may)[:_FOUND])}"
            )
            raise HeinzelError(msg)
        if may.changes and not any(each & {*may.prepares} for each in wanted):
            msg = f"No card was made: what you named at {may.place} only looks things up, so ask without `changes`."
            raise HeinzelError(msg)


def access_schema(kernel: Kernel | None) -> "dict[str, JsonValue]":
    """How a tool asks for access: only for what is here, when hz can tell.

    A folder is offered where a run can work in one and the person themself can be asked for it (ADR 0199).
    """
    return _data_and_places(kernel) | (_FOLDER if kernel is not None and folders_here(kernel) else {})


def _data_and_places(kernel: Kernel | None) -> "dict[str, JsonValue]":
    kinds = readable(kernel) if kernel is not None else None
    tools = {"tools": _places([each.place for each in places(kernel)] if kernel is not None else [HZ])}
    every = list(get_args(DataWord))
    here = every if kinds is None else [kind for kind in every if kind in kinds]
    missing = [kind for kind in every if kind not in here]
    if not here:
        return tools
    said = "Kinds of the person's data it must read by itself. Leave it out if it needs none."
    if missing:
        said += f" Nothing here can read {', '.join(missing)}: if they want that, say so in your answer."
    reads: JsonValue = {"type": "array", "items": {"type": "string", "enum": list(here)}, "description": said}
    if kernel is None or not can_answer(kernel):
        return {"reads": reads, **tools}
    answers: JsonValue = {
        "type": "boolean",
        "description": "true if it must write answers to their mails, like “draft an answer to every enquiry”. None is "
        "sent by itself: each waits with its whole text until they approve it.",
    }
    return {"reads": reads, "answers": answers, **tools}


def with_more(now: Access, asked: list[May]) -> Access:
    """What it may use `now` and what is `asked` for, with one entry for each kind of data and each place."""
    again = {may.place for may in asked if isinstance(may, MayTools)}
    both = {may.place for may in now.may if isinstance(may, MayTools) and may.changes}
    kept = [may for may in now.may if not (isinstance(may, MayTools) and may.place in again)]
    if MAIL_ANSWERS in asked:  # one entry for the mail, with what it may do beside reading it
        kept = [may for may in kept if may != MayRead(data="mail")]
    elif MAIL_ANSWERS in now.may:
        asked = [may for may in asked if may != MayRead(data="mail")]
    new = [
        may.model_copy(update={"changes": True}) if isinstance(may, MayTools) and may.place in both else may
        for may in asked
        if may not in kept
    ]
    return Access(may=[*kept, *new])
